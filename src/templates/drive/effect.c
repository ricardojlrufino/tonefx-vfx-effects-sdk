/* SPDX-License-Identifier: MIT */
/* LabDrive, a soft overdrive: gain into a smooth clipper, a one pole tone control and an output level. */
#include "vfx_effect.h"
#include "vfx_math.h"

static const struct vfx_param params[] = {
    { .name = "Drive", .min = 0.0f, .max = 100.0f, .step = 1.0f, .def = 40.0f, .unit = VFX_PERCENT },
    { .name = "Tone",  .min = 0.0f, .max = 100.0f, .step = 1.0f, .def = 60.0f, .unit = VFX_PERCENT },
    { .name = "Level", .min = -24.0f, .max = 12.0f, .step = 0.5f, .def = -6.0f, .unit = VFX_DB },
};

struct state {
    float rate, gain, level, mix, coeff;    /* smoothed controls; mix = 0 when bypassed */
    float low[2];                           /* tone filter, per channel */
};

static float clip(float x)
{
    x = vfx_clampf(x, -1.5f, 1.5f);
    return x - x * x * x * (4.0f / 27.0f);
}

static int init(void *state, void *buffer, const struct vfx_env *env, const float *knobs)
{
    struct state *s = state;
    s->rate = env->rate;
    s->gain = 1.0f;
    s->level = 1.0f;
    s->mix = 0.0f;
    s->coeff = 1.0f;
    s->low[0] = s->low[1] = 0.0f;
    return 0;
}

static void process(void *state, const struct vfx_io *io)
{
    struct state *s = state;
    float n = (float)io->frames;
    float gain = 1.0f + 0.3f * io->knobs[0];
    float level = vfx_db_to_gain(io->knobs[2]);
    /* the tone knob sweeps the low pass from 800 Hz to 8 kHz */
    float cutoff = 800.0f * vfx_exp2f(io->knobs[1] * 0.0332f);
    float coeff = vfx_clampf(VFX_TWO_PI * cutoff / s->rate, 0.0f, 1.0f);
    float mix = io->enabled ? 1.0f : 0.0f;
    float gain_step = (gain - s->gain) / n, level_step = (level - s->level) / n;
    float coeff_step = (coeff - s->coeff) / n, mix_step = (mix - s->mix) / n;
    for (uint32_t i = 0; i < io->frames; i++) {
        s->gain += gain_step;
        s->level += level_step;
        s->coeff += coeff_step;
        s->mix += mix_step;
        for (int c = 0; c < 2; c++) {
            float dry = io->io[2 * i + c];
            s->low[c] += s->coeff * (clip(dry * s->gain) - s->low[c]);
            io->io[2 * i + c] = dry + s->mix * (s->low[c] * s->level - dry);
        }
    }
    s->gain = gain;
    s->level = level;
    s->coeff = coeff;
    s->mix = mix;
}

VFX_EFFECT = {
    VFX_HEADER,
    .name = "LabDrive", .category = "Drive", .block = VFX_DRIVE,
    .params = params, .nparams = VFX_COUNT(params),
    .state_size = sizeof(struct state),
    .init = init, .process = process,
};
