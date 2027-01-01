# ampero2-stage: Hotone Ampero II Stage (V1.7.0 with the VFX patch)

Experimental. **Nothing was run on a pedal.** The factory firmware cannot receive an effect: the pedal needs the custom firmware of
[firmware-ampero2stage](https://github.com/leoguimaraes19/firmware-ampero2stage) with its `patch_vfx_spec.py`. Not the Ampero II or the
Ampero II Stomp: those are other firmwares.

| | |
|---|---|
| Processor, audio | ADSP-21573, two SHARC+ cores running the same record; 44.1 kHz, blocks of 32 stereo frames |
| Compiler | [selache](https://github.com/js216/selache), not zig (below) |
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

```sh
git clone https://github.com/js216/selache && cd selache && cargo build --release
export SELACHE=$PWD          # SELACHE_BIN if the programs are elsewhere
```

Checked with commit `b5766fe`. selache is GPL-3.0 and runs as a separate program; its run-time library, which may be linked into the
effect, is MIT. `vfx-sdk` still uses zig for the conformance check.

Code is large: of the SDK's templates, `ringmod` does not fit (11968 bytes) and `amp` has no block. Sharing functions and avoiding tables helps.

## Limits to know

- Options start at 0 and go up by 1. Names and options together take at most 768 bytes.
- **Tempo sync:** up to two knobs in ms or Hz, each with a switch of its own. With the switch on, the knob shows a note, 1/1 to 1/16. The
  adapter halves a time that passes the knob's range.
- **Cost:** `"cost": "auto"` counts instructions in selache's simulator and converts them with the pedal's own meter (27.2 % for a module
  measured at 52825 cycles a block). It is an estimate, never checked on the pedal. Large effects cannot be measured: give the cost in the manifest.
- No `dry`, no `double`, no background work.

## What was checked

`vfx-sdk test` skips this target: there is no emulator that runs without the manufacturer's firmware. With the firmware at hand, the
tests of the firmware repository were run on ten templates and a tempo-synced effect (the screen: one effect per block):

- **Transport and menus**, the pedal's own ARM code in Unicorn: commands `0x1000`, `0x1001` and `0x1003` with the specification's tools,
  every refusal, the menus, the knobs, the preset message.
- **Screen**, in a screen emulator: effect picked in each of the eight blocks, knobs turned, preset saved, power cycle, effect removed and installed in another slot.
- **Audio**, the firmware's own loader and module factory in a patched open-sharc-sim, on both cores: output identical to this
  computer, sample for sample; factory effects unchanged.

**Not checked:** a real pedal, USB and SPI timing, the real load, noise when an effect is changed, the manufacturer's editor with a VFX effect in the preset.
