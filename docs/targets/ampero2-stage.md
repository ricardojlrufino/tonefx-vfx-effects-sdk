# ampero2-stage: Hotone Ampero II Stage (V1.7.0 with the VFX patch)

Experimental. **Nothing was run on a pedal.** The factory firmware cannot receive an effect: the pedal needs the custom firmware of
[firmware-ampero2stage](https://github.com/leoguimaraes19/firmware-ampero2stage) with its `patch_vfx_spec.py`. Not the Ampero II or the
Ampero II Stomp: those are other firmwares.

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
   or `/opt/analog/cces/*` (the newest version), or in the `PATH`. Its code is smaller, so larger effects fit.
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

**CCES was not tried here.** The calls follow the packer that made the effects already heard on the pedal (CCES 3.1.0, in the firmware
repository), and the tests run them against a stand-in. Compare the sound of a first CCES build with the selache one.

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

Against selache, in the simulator with its instruction and data caches on (128 Kbit each, DDR timing, one effect alone, core 1), in cycles per block:

| Template | Bytes, service | Bytes, selache | Cycles, service | Cycles, selache |
|---|---|---|---|---|
| gain | 5176 | 3012 | 2669 | 2101 |
| boost | 5948 | 3508 | 6396 | 4765 |
| tremolo | 5804 | 3520 | 4847 | 10298 |
| gate | 6620 | 3984 | 4324 | 5226 |
| drive | 6320 | 3980 | 7784 | 11765 |
| wah | 7664 | 5432 | 9854 | 10689 |
| eq | 8064 | 6216 | 17193 | 11655 |
| delay | 6748 | 4368 | 9342 | 10512 |
| reverb | 7332 | 6308 | 73728 | 78796 |

The slowest block took 81000 cycles; the service's deadline is at 247000. A real pedal was not measured.

**Not checked:** a real pedal, USB and SPI timing, the real load, noise when an effect is changed, the manufacturer's editor with a VFX effect in the preset.
