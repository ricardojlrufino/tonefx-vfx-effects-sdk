# ampero2stage: Hotone Ampero II Stage (planned)

Planned. There is no VFX firmware for this pedal yet: an effect built for it cannot be installed or run. The target
exists so that the shape of an effect for this pedal is fixed early and the firmware work has something to load.
Add `"ampero2stage": {}` to a manifest's `targets` to try it.

| | |
|---|---|
| Processor, audio | the effect blocks run on the pedal's DSP, two **SHARC+** cores (ADSP-2158x / SC58x family); the Cortex-M7 (i.MX RT1052) drives the screen, presets and USB, and has no audio path of its own |
| Rate, block | 48 kHz and up to 64 frames are assumed, **not measured** |
| Knobs | 15 (the pedal sends 25 values per block to the DSP; the specification allows 15) |
| Blocks | DYN (gate), FREQ (pre), WAH, DRV, AMP, EQ, MOD, DLY, RVB: the pedal's own categories |
| Memory | state in L1 (`vfx_fast`), buffer in DDR (`vfx_large`); the sizes in `target.json` are what the loader is meant to grant, not measured |
| Record | relocatable ELF objects plus metadata (layout in `src/targets/ampero2stage/pack.py`); the DSP-side loader places and relocates them |

**Toolchain:** Zig cannot build for SHARC. The packer uses `cc21k` from Analog Devices CrossCore Embedded Studio
(CCES), which is not part of this SDK and has its own licence. Set `CCES_ROOT` to the folder that holds `cc21k`
(or `CCES_CC21K` to the program, or put it on `PATH`). Without it the target reports `FAIL` with that message; other
targets still build. The flags in `target.json` (`-proc ADSP-21584`, `-char-size-8`, `-double-size-32`) now build
with `cc21k` 9.1.0; `-proc ADSP-21584` is assumed (only the SHARC+ core is confirmed, not the exact part).

The packer refuses a module that calls anything outside itself, since the loader links nothing else in — **except**
the runtime helpers listed in `target.json` `provides`, which the host resolves against the firmware's Analog Devices
runtime. The compiler emits one of these for float division (`__lib_fdiv`); the starter templates divide, so this
entry is what lets them pack. Add a helper here only when it is one the firmware actually provides.

**Proof: build only.** The target compiles with `cc21k` and packs a `.vfx` for all five starter templates — `blank`,
`gain`, `drive`, `tremolo` and `delay` — each landing in its block (FREQ, DRV, MOD, DLY); the `delay` one also
exercises the DDR work-buffer path. No emulator, nothing on a pedal. The unit tests check the profile, the record
layout and the refusals with synthetic objects (6 passed).

## What the firmware still needs

From the analysis of firmware V1.7.0 (reading the image only):

- the update file is an `HTFW` container with one LZO1X stream; its header checksum is not understood yet, so no
  modified image can be built;
- the DSP firmware is two ADI LDR boot streams, one per SHARC+ core. A VFX loader has to live there: it must read
  the slots, relocate the objects, add the effects to the DSP's own module list and call `Init` / `Process` from the
  block that selects them;
- the Arm side builds the chain (12 positions, one module and 25 values each) and sends it to the DSP. It has to list
  the installed effects in the screen and the editor, and carry the VFX commands `0x1000`..`0x1003`;
- the USB MIDI port name (`Ampero II Stage` in `target.json`) is a guess.

Until the loader exists, there is no address and no firmware byte in this repository.

## See also

- [VFX host module — specification (draft)](ampero2stage-host-module.md): how an effect built with this target would run on the pedal via a firmware host module (SHARC+ module ABI, `[init, reset, process]`, transport).
