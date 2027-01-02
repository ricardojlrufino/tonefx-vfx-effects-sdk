# ampero-sharc: Hotone Ampero II Stage (V1.7.0) and Ampero II Stomp (V2.5.0), with the VFX patch

Experimental. **Nothing was run on a pedal.** The factory firmwares cannot receive an effect. The Stage needs the custom firmware of
[firmware-ampero2stage](https://github.com/leoguimaraes19/firmware-ampero2stage) with its `patch_vfx_spec.py`; the Stomp needs the port of that patch
to V2.5.0, not published yet. Not the Ampero II: that is another firmware. One `.vfx` serves both pedals.

This target was called `ampero2-stage`. A `.vfx` made with that name has to be built again, and the pedal needs the firmware
`UI-QUAD-v29-SLOT-v2-VFX-SHARC`: the earlier ones accept only the former name.

| | |
|---|---|
| Processor, audio | ADSP-21573, two SHARC+ cores running the same record; 44.1 kHz, blocks of 32 stereo frames |
| Compiler | CCES if it is installed, otherwise [selache](https://github.com/js216/selache), otherwise the web service of the Dubshift SDK; not zig (below) |
| Knobs | 12; the effect needs at least one |
| Size | 8704 bytes, one effect per slot, 30 slots |
| Memory | one heap, about 700000 bytes per effect, state and buffer together. The slots are not reserved memory: a heavy chain can refuse the effect, and the sound then passes unchanged |

| Block | Menu | | Block | Menu |
|---|---|---|---|---|
| gate | DYN | | eq | EQ |
| pre | FREQ | | mod | MOD |
| wah | WAH | | delay | DLY |
| drive | DRV | | reverb | RVB |

`amp` is not accepted. An installed effect is in its own block, in a group "VFX" after the factory groups, at once: there is no restart
command and none is needed. The pedal stores the container in a Sound Clone slot; that is storage only. The preset keeps the effect's
identifier, so the effect may move to another slot. A preset whose effect is missing shows "VFX not found" and passes the sound.

## Compiler

Any of three ways makes the same form of `.vfx`. Nothing has to be chosen:

1. **CCES** (CrossCore Embedded Studio, Analog Devices, commercial) is used when it is found: in `$CCES`, in `C:\analog\cces\*`
   or `/opt/analog/cces/*` (the newest version), or in the `PATH`. Its code is smaller and faster (below).
   It compiles for speed (`-O`), and for size (`-Os`) only when the result does not fit the pedal.
2. **selache** (open) is used otherwise, and a warning says that CCES was not found. It is also used, with a warning, when CCES fails,
   for instance with an expired licence.
3. **The Dubshift service** builds the effect when neither is installed. **It sends the source of the effect to dubshift.dev** (below).

`vfx-sdk doctor` shows which were found. `AMPERO2_COMPILER=cces`, `selache` or `dubshift` takes only that one.

```sh
git clone https://github.com/js216/selache && cd selache && cargo build --release
export SELACHE=$PWD          # SELACHE_BIN if the programs are elsewhere
```

selache was checked with commit `b5766fe`. It is GPL-3.0 and runs as a separate program; its run-time library, which may be linked into the
effect, is MIT. `vfx-sdk` still uses zig for the conformance check.

CCES was checked with version 2.12.1 for Linux and its SHARC command-line tools, which are a separate download, in the simulator only. It needs
a licence of Analog Devices (the evaluation one is temporary), and its agreement has terms for distributing what contains its run-time
library: read it before publishing an effect built with it. The automatic tests run against a stand-in, so they need no licence.

### Without a compiler: the Dubshift service

The [Dubshift SDK](https://github.com/dubshift-firmware/dubshift-sdk) has a free web service, without login, that compiles effects for the Ampero II
Stomp, whose DSP is the one of the Stage. `vfx-sdk build` turns the effect into one of its modules, sends it, and links what returns with an
adapter that is already compiled (`service_adapter.json`). The effect needs no change.

- **Privacy:** the whole source, without comments, goes to `https://dubshift.dev/api/fxbuild`, which keeps it for 90 days. Nothing else is sent.
  A warning says so before. It is never sent when `$SELACHE` or `$CCES` is set, or when an installed compiler fails: set
  `AMPERO2_COMPILER=selache` to be sure.
- A build takes one or two minutes, up to seven when several wait, and needs the service to be up. It belongs to other people, who made it for their own firmware.
- The service tests the effect with every knob anywhere in its range and loud input, and refuses one that gives a value that is not finite.
- A block that takes more than about 247000 cycles (3/4 of its time) is cut short: the sound then passes unchanged for 46 ms and the effect goes on. The DSP is
  not blocked.
- State up to 16064 bytes. The buffer is tested with up to 256 KB; the effect still gets what the pedal grants.
- No global variable that changes, no compiler attribute, no assembly, and no library function but `memcpy`, `memmove` and `memset`.
- The cost is the service's own figure plus an allowance for the adapter, so `"cost": "auto"` needs no selache.
- Its float division may differ in the last bit from this computer's, so the output is not always identical: see below.
- A sample that is not finite enters the effect as 0.
- The form of its files was read from what it returns. A change there may stop this way; what is not recognised is refused.

With selache, of the SDK's templates, `ringmod` does not fit (11968 bytes). `amp` has no block. Sharing functions and avoiding tables helps.

## Limits to know

- Options start at 0 and go up by 1. Names and options together take at most 768 bytes.
- **Tempo sync:** up to two knobs in ms or Hz, each with a switch of its own. With the switch on, the knob shows a note, 1/1 to 1/16. The
  adapter halves a time that passes the knob's range.
- **Cost:** `"cost": "auto"` counts instructions in selache's simulator and converts them with the pedal's own meter (27.2 % for a module
  measured at 52825 cycles a block). It is an estimate, never checked on the pedal. Large effects cannot be measured: give the cost in the manifest. It is always measured with selache, whose code is slower than CCES's; with CCES alone, the manifest must give the cost.
- No `dry`, no `double`, no background work.

## What was checked

`vfx-sdk test` skips this target: there is no emulator that runs without the manufacturer's firmware. With the firmware at hand, the
tests of the firmware repository were run on ten templates and a tempo-synced effect (the screen: one effect per block):

- **Transport and menus**, the pedal's own ARM code in Unicorn: commands `0x1000`, `0x1001` and `0x1003` with the specification's tools,
  every refusal, the menus, the knobs, the preset message.
- **Screen**, in a screen emulator: effect picked in each of the eight blocks, knobs turned, preset saved, power cycle, effect removed and installed in another slot.
- **Audio**, the firmware's own loader and module factory in a patched open-sharc-sim, on both cores: output identical to this
  computer, sample for sample; factory effects unchanged.

**Builds of the Dubshift service** had the audio test only, and five were installed in the screen emulator. All templates but `amp` and `ringmod`
build. Identical to this computer on both cores: gain, boost, blank, delay, gate, tremolo, and the tempo-synced effect. The others differ
by what one wrong bit in each division gives here too: drive and wah 1e-7, eq 3e-4, reverb 4e-3 (on a loud ramp).

**Builds of CCES** had the audio test only. All templates but `amp` and `ringmod` (10532 bytes) build, and the output is identical to this
computer's on both cores, except wah in one of its two runs (1e-7, cause not found).

The three compilers, in the simulator with its instruction and data caches on (128 Kbit each, DDR timing, one effect alone, core 1), in cycles per block:

| Template | Bytes, CCES | selache | service | Cycles, CCES | selache | service |
|---|---|---|---|---|---|---|
| gain | 1984 | 3012 | 5176 | 637 | 2101 | 2669 |
| boost | 2408 | 3508 | 5948 | 1699 | 4765 | 6396 |
| tremolo | 2400 | 3520 | 5804 | 2819 | 10298 | 4847 |
| gate | 2992 | 3984 | 6620 | 1892 | 5226 | 4324 |
| drive | 2636 | 3980 | 6320 | 3895 | 11765 | 7784 |
| wah | 3408 | 5432 | 7664 | 4063 | 10689 | 9854 |
| eq | 3652 | 6216 | 8064 | 4113 | 11655 | 17193 |
| delay | 2932 | 4368 | 6748 | 3645 | 10512 | 9342 |
| reverb | 3512 | 6308 | 7332 | 56042 | 78796 | 73728 |

The service's slowest block took 81000 cycles; its deadline is at 247000. A real pedal was not measured.

**Ampero II Stomp:** the four effects gain, tremolo, delay and reverb only. Installed and listed in the screen emulator, kept in a preset after a
power cycle, and identical to this computer on both simulated cores.

**Not checked:** a real pedal, USB and SPI timing, the real load, noise when an effect is changed, the manufacturer's editor with a VFX effect in the preset.
