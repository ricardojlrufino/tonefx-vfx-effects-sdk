# VFX host module — specification (draft)

This document specifies how a VFX effect built with the `ampero2stage` SDK target would run on the
Ampero II Stage, by adding a single **host module** to the DSP firmware instead of registering one
native module per effect. It ties the SDK side (the relocatable effect container) to the firmware
side (the SHARC+ module ABI mapped by static analysis).

Status tags: `analysis` = established by reading the firmware image; `assumed` = a working assumption
not yet measured; `open` = not resolved. No value here was observed on the device. Nothing has been
written to the pedal.

> The firmware reverse-engineering that backs this spec (memory map, module ABI, disassembly) was
> done against the owner's own Ampero II Stage firmware and is kept in that firmware project, not in this SDK.

## 1. Why a host module (not static registration)

Two ways to make an effect selectable on the DSP:

1. **Static registration** — add one more column to every parallel method array in DDR and one more
   descriptor entry. This changes the DSP image, so it needs the DSP image repacked (LZO + LDR block
   checksums) and the HTFW container checksum, which lives in the bootloader / PC app, not in this
   image. High risk (full reflash).
2. **Host module** *(recommended)* — a single native module, registered once like any other, that at
   runtime loads a VFX effect (code + parameters) from a user **slot** and calls the effect's entry
   points. The effect itself is user data delivered through the existing file-install channel
   (IR / NAM / ToneCatch style; exact DSP opcode unverified — see note in section 5), so no reflash and no container checksum is
   needed for each effect. This matches the VFX spec slot model (`0x1000`–`0x1003`).

The rest of this document specifies option 2.

## 2. Firmware-side module ABI (`analysis`)

Mapped from the running audio path and the module-registration code (see the firmware project's reverse-engineering notes for
addresses and disassembly):

- **Dispatch table**: a runtime (BSS) descriptor table at DM `0x2c3a80` (= system `0x282c3a80`),
  **8 words per module**, indexed by module id. It is zero in the image and filled at boot.
- **Descriptor word 3 = `process`**: called once per slot per audio block from the chain loop.
  Calling convention: instance pointer in `r8`, argument/context block built on the stack from the
  slot structure, frame switched (`i6`/`i7`) before the call.
- **Method set per module = a triple `[init, reset, process]`**, gathered at registration from
  parallel DDR arrays indexed by module id:
  - `init` — allocates the module state (size in words) via the runtime allocator, sets defaults
    (e.g. a gain field to `1.0f`) and clears its work buffers.
  - `reset` — a thin wrapper onto a shared reset routine (clears state between uses).
  - `process` — the per-block function; its pointer becomes descriptor word 3.
- **Reusable runtime routines** (same for every module): an allocator (size passed in a register), a
  clear/memset, and a shared reset. The host module reuses these.
- **Descriptor words 0–2** are dispatch bookkeeping/flags; **words 4–7** are `open` (filled at
  runtime; not in the static image).

### Audio format (`assumed`)
- Sample rate 48 kHz, block size 64 samples, 32-bit float samples. Not measured on the device; the
  SDK target carries these as the effect's declared rate and must be corrected if the pedal reports
  otherwise (VFX effects use the rate the host passes in, so this is a `target.json` change, not code).

## 3. Host module design

The host module occupies one `[init, reset, process]` triple and one 8-word descriptor entry.

### 3.1 `host_init(instance)`
1. Allocate the host state with the firmware allocator. The state holds: the loaded effect's code
   buffer pointer, its relocated entry points (`Init`, `Process`), the effect's own state buffer
   pointer, and the knob values.
2. Resolve which VFX slot this module instance is bound to (slot index comes from the preset /
   the `0x1000`–`0x1003` install commands — `open`, exact field TBD).
3. Load the effect container (the `AMPX` file the SDK produced) from the slot's storage into DSP
   memory: copy the relocatable code into a code region and apply relocations against its load
   address; place the effect state and work buffer.
4. Call the effect's `Init` with the sample rate and block size.
5. On any failure (no slot, bad container, no memory) fall back to pass-through (copy in→out) so the
   chain never produces garbage.

### 3.2 `host_reset(instance)`
- Clear the effect's state buffer (via the shared reset routine) and re-run the effect's `Init`
  reset path. Must not free/reallocate (reset can be called on the audio thread).

### 3.3 `host_process(instance, ctx)` → descriptor word 3
- Read the per-block input buffer and knob values from `ctx`.
- Push current knob values into the effect's parameter slots (per the `VFX_KNOB_MAP`).
- Call the effect's `Process(state, in, out, nframes)`.
- Write the result to the per-block output buffer.
- Must not allocate, block, or call anything outside the module (same constraint the SDK packer
  already enforces on the effect: no external library calls).

### 3.4 Memory placement (`open`)
- The effect code + state must live in DSP memory the host can use. Candidate: a gap between the
  loaded DDR ranges (e.g. around `0x80bfbb8c..0x80d00000`). **A gap is not proven free** — prove with
  a device canary before using it (LESSONS: "a region with no references is not a free region").

## 4. SDK side — the `ampero2stage` target

Already in the SDK branch (`ampero2stage-target`, PR #1):

- Compiles with CCES `cc21k` for SHARC+ (`-proc ADSP-21584`, `assumed` part number). **CCES is
  installed on the build machine but unlicensed**, so builds currently FAIL with a clear message; the
  other pedals keep building.
- Produces a **relocatable** `AMPX` container (no fixed load address, since no firmware address is
  proven free). The packer refuses effects that call outside their own module.
- The effect exposes the `vfx1` shape (`Init` / `Process`), which the host module calls.

### Contract the SDK must guarantee for the host
- Entry points discoverable from the container header (offsets to `Init`, `Process`).
- State size and work-buffer size declared in the header, so `host_init` can allocate them.
- Position-independent code, or relocations the host can apply at its chosen load address.
- `Process(state, in, out, nframes)` signature with float buffers at the host's rate.
- Runtime helpers the compiler emits but the effect does not contain (listed in `target.json` `provides`, e.g.
  `__lib_fdiv` for float division): the host resolves these against the firmware's Analog Devices runtime at load
  time. A real build confirmed `__lib_fdiv` is the one the starter templates need; the packer rejects any other
  unresolved symbol.

## 5. Transport (`analysis` + `open`)

- The effect reaches the DSP the same way IR/NAM/ToneCatch do: uploaded over USB / the
  `uploadSpecialFile` network API, stored in the FlexSPI filesystem (`FileSys.c`) as a new
  "special file" type, and handed to the DSP the same way. The ARM side must list installed
  VFX effects and accept the `0x1000`–`0x1003` commands.
- `analysis`: the existing per-type records are **fixed-size and small** — user IRs are 30 slots of
  `0x2020` (8224 B) at FlexSPI base `0x5a0000`; NAM is 30 slots of `0x1f44` (8004 B). The send loop tags the
  file type in the top byte of the slot word and copies the fixed record to the DSP. A packed `.vfx` for this
  target is ~11–18 KB, so it does **not** fit an IR/NAM slot: VFX needs its own FileSys region with a larger
  slot (or a multi-record transfer).
- `open`: the exact Arm->DSP wire framing (the `0x5100` label is not present as a literal in the firmware; the
  disassembled handoff is a FlexSPI NOR-flash read of a fixed record), the new file-type id, and the VFX region's
  slot size.

## 6. Open items before anything runs on the pedal

| Item | State |
|------|-------|
| CCES compiler license (to build the effect at all) | done — `cc21k` 9.1.0 builds all five templates |
| SHARC part number (21584 vs other 2158x) | `assumed` |
| Sample rate / block size | `assumed` |
| Descriptor words 4–7 (filled at runtime) | `open` — needs device/emulator trace |
| Slot index field + `0x1000`–`0x1003` wire format | `open` |
| Arm->DSP wire framing + FileSys slot layout | `open` (no `0x5100` literal in image) |
| Free DSP memory for effect code/state | `open` — device canary required |
| HTFW container checksum (only if static path is ever used) | `open` — in the PC app (`app.so`) |

## 7. Safety

- No write to the pedal without a verified full backup of the original firmware and a tested recovery
  path ready first.
- Power must be able to sustain any long write (LESSONS).
- First on-device step is read-only / canary, never a blind write.
