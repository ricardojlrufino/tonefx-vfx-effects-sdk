# vfx-arm64: waveOD on a TV box (aarch64)

Add `"vfx-arm64": {}` to a manifest's `targets` to build for it.

| | |
|---|---|
| Processor, audio | aarch64 (Cortex-A35 on the Amlogic S905W2 box), 48 kHz, up to 64 stereo frames |
| Knobs | 15 (the screen of the panel lists 12) |
| Blocks | all nine; the menus are those of the GP-150 (NR, PRE, WAH, DST, AMP, EQ, MOD, DLY, RVB) |
| Memory | the host maps the image and its zeros; 2 MB for a block, 4 for PRE and MOD, 8 for RVB, 16 for DLY (the profile's `shared`) |
| Provides | `dry` (a copy of the block as it came), `double`. Not `background` |
| Container | 32000 bytes at most: the panel sends it in parts of up to 7980 bytes, as it does for the GP-150 |

**Toolchain:** Zig. **Proof:** `vfx-sdk test` loads the record with the reference loader in an aarch64 program (run by
`qemu-aarch64-static`, or directly on an aarch64 computer) and compares its output with this computer's, bit for bit, as for the
other targets. On the box: the effects of tonefx-vfx-oss-effects load and run; the sound has not been compared by ear.

## What runs

An effect is native aarch64 code, loaded into the memory of waveod-og (the TV box's engine) and called from its audio thread. It has
all the rights of that process: **install only what you trust**. The effect, the vfx1 adapter and the runtime are linked as one
position independent image; it may hold no import and no relocation but `R_AARCH64_RELATIVE` (the packer refuses the rest).

## The record

Documented at the top of `src/targets/vfx-arm64/pack.py`: a header, the metadata (name, knobs, units, options), the relocations,
the image. The loader is `src/targets/vfx-arm64/loader/a64load.[ch]` (MIT); waveod-tvbox keeps a copy in
`src/platform/linux/`. The container around it is the specification's, with the target `vfx-arm64` and ABI 1, so the
panel's installer and the commands `0x1000` to `0x1003` are those of the GP-150.

## Cost

The manifest's `"cost"` for this target (percent of a block's time, 1 to 100) tells the panel what the effect takes of the box's
DSP; without it, 10. waveod-og measures the real one: `WAVEOD_VFX_BENCH=1 waveod-og --store FILE --import` prints the mean
and the worst time of each installed effect for a 1333 us block.

## Tempo sync

As on the gp150: the link is in the record; the box hands the effect the tempo of the preset.
