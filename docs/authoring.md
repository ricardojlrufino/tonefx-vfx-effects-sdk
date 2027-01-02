# Writing an effect

An effect is one C source that defines a descriptor (name, block, knobs, memory) and two functions, `init` and `process`.
The complete reference is [`src/spec/include/vfx_effect.h`](../src/spec/include/vfx_effect.h); start from a template
(`src/templates/`), the one closest to your effect:

| `--template` | Effect | Block | What it shows |
|---|---|---|---|
| `blank` | My Effect | pre | the skeleton |
| `gain` | Gain | pre | one knob, smoothed |
| `boost` | LabBoost | pre | gain in dB, a one pole filter |
| `wah` | LabWah | wah | an envelope follower that moves a state-variable filter |
| `drive` | LabDrive | drive | soft clipping, tone, level |
| `amp` | LabAmp | amp | two clipping stages, five knobs smoothed together |
| `gate` | LabGate | gate | threshold with hysteresis, attack and release |
| `eq` | LabEQ | eq | biquads designed again only while a knob moves |
| `tremolo` | LabTremolo | mod | an oscillator, named options |
| `ringmod` | LabRing | mod | constant tables; larger than 8 KB, so some pedals store it in several slots |
| `delay` | LabEcho | delay | a buffer that adapts to the memory granted, a tail |
| `reverb` | LabReverb | reverb | eight delay lines in the large memory (128 KB) |

They build for `gp150`, `gp200`, `matribox2pro` and `vfx-*`. `gp50` has no wah, no memory for `reverb` and no room for `ringmod`;
`pocketmaster` takes only `boost`, `gate`, `tremolo`, `ringmod` and `delay` (and `blank`, `gain`).

## The rules (`vfx-sdk check` verifies them)

1. Use the rate you are given, never a fixed one: pedals run at 44.1 or 48 kHz. Write it `VFX_RATE(env->rate)`
   ([below](#the-sample-rate-at-no-cost)).
2. Keep everything in the `state` and `buffer` you receive: no static variables that change. Both arrive with any content.
3. No `double` (unless declared with `VFX_NEEDS_DOUBLE`, which some pedals refuse). Write `1.0f`.
4. Only the math of `vfx_math.h`: there is no libc and no libm.
5. Bypass (`io->enabled == 0`) must give the input back, after at most one block. Fade, do not jump. A delay or a reverb
   that keeps sounding declares `VFX_HAS_TAIL` and follows [the tail rules](https://github.com/tonefx-hub/vfx-guitar-plugin-spec/blob/main/spec/03-tail.md).
6. Order knobs by importance: a pedal with fewer keeps the first ones and holds the rest at the default.

Audio is stereo, interleaved, full scale 1.0, processed in place, at most 64 frames per call. Smooth the knobs over the
block, or turning them clicks. Names: effect up to 15 characters (what pedals show), knob and category up to 11.

## The sample rate, at no cost

Each pedal has one rate, known when the effect is built for it. `VFX_RATE(r)` is that constant in a pedal's build, and `r` on
this computer, where `check` runs the same build at both rates. So always pass the real rate, which only `init` receives: keep it
in the state. Do not use `VFX_RATE_HZ` itself: it does not exist in every build. The macro needs SDK 0.2.0.

```c
s->rate = env->rate;                                                /* init */

const float attack = vfx_pole(5.0f, VFX_RATE(s->rate));             /* process, before the loop: a constant on a pedal */
```

- **Depends only on the rate** (a fixed filter, an envelope time): compute it as above, before the sample loop.
- **Depends on a knob too**: compute it again only when the knob moves (the `eq` template does).
- **In the sample loop**: no division, `vfx_exp2f`, `vfx_sin01` or `vfx_log2f` that can be done once per block.

Measured on the gp150 emulator with four fixed biquads per channel: 6% fewer instructions and a third of the code, against the same
coefficients kept in the state.

## Tempo sync

A Rate or Time knob can follow the pedal's tempo while a switch is on. Declare the link on the knob:

```c
enum { K_RATE, K_SYNC };
static const struct vfx_param params[] = {
    { .name = "Rate", .min = 0.2f, .max = 12.0f, .step = 0.1f, .def = 4.0f, .unit = VFX_HZ,
      .flags = VFX_TEMPO_SYNCED, .sync_param = K_SYNC },
    { .name = "Sync", .min = 0, .max = 1, .step = 1, .def = 0, .flags = VFX_SWITCH, .options = "Off\0On\0" },
};
```

**The host does not convert the value: the effect does.** `io->beat_ms` is the beat, and while the switch is on the
synced knob does not hold Hz or ms: it holds the index of a note figure.

| Index | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Figure | 1/1 | 1/2 | 1/2 dotted | 1/2 triplet | 1/4 | 1/4 dotted | 1/4 triplet | 1/8 | 1/8 dotted | 1/8 triplet | 1/16 |
| Beats | 4 | 2 | 3 | 4/3 | 1 | 3/2 | 2/3 | 1/2 | 3/4 | 1/3 | 1/4 |

```c
static const float beats[11] = { 4.0f, 2.0f, 3.0f, 4.0f / 3.0f, 1.0f, 1.5f, 2.0f / 3.0f, 0.5f, 0.75f, 1.0f / 3.0f, 0.25f };

float hz = io->knobs[K_RATE];
if (io->knobs[K_SYNC] >= 0.5f) {
    int i = (int)vfx_clampf(io->knobs[K_RATE] + 0.5f, 0.0f, 10.0f);
    hz = 1000.0f / vfx_maxf((float)io->beat_ms * beats[i], 1.0f);     /* a delay takes the period, in ms */
}
```

- Clamp the index, and the result to what the effect can do (a long figure at a slow tempo may not fit a delay line).
- This sets the period only. The effect is not told where the beat falls, so it cannot lock its phase to it.
- A pedal that drops the switch (fewer knobs, or `"hidden": true`) drops the link: the knob is then a plain one.
- **Pedals differ**: read "Tempo sync" in [targets](targets/) before relying on it.
- `vfx-sdk check` and `test` run at the defaults and at the extremes, not at each figure. With the switch off by
  default, listen to it with `vfx-sdk preview <name> --set Sync=1 --set Rate=7` (the beat is 500 ms).

The table is the one of the delays and modulations of [waveod](https://github.com/zxmarcos/waveod).

## The manifest

```json
{"manifest": 2, "sources": ["effect.c"], "id": "0x7F12AB34",
 "targets": {"gp150": {}, "matribox2pro": {}}}
```

- `id`: what presets store. `vfx-sdk new` draws one in the provisional range; never change it after publishing.
- `targets`: only these are built. Per pedal you may give `"cost"` (gp150: measured when absent), `"blocks"` (alternative
  blocks, in order), and `"params"` (changes by knob name, `{"Time": {"default": 200}}`, `"hidden": true`).
- `cflags`: for example `["-Os"]` when the effect is too big for a slot.

The fields are described in the [specification](https://github.com/tonefx-hub/vfx-guitar-plugin-spec/blob/main/spec/04-manifest.md).

## Memory and cost

`state_size` goes to fast memory, `buffer_size` to large memory, and both depend on the block and the pedal
([targets](targets/)). `buffer_min` with `VFX_BUFFER_LIMITED` on a knob lets a delay shorten instead of being refused.
A pedal refuses a preset whose effects cost more than 100 together: keep a drive or a modulation under 20.
