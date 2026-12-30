/* SPDX-License-Identifier: MIT */
/* LabWah: a band-pass filter that opens with the picking. An envelope follower drives a state-variable filter, whose frequency is
 * worked out every 8 samples. */
#include "vfx_effect.h"
#include "vfx_math.h"

#define EVERY 8

static const struct vfx_param params[] = {
    { .name = "Sens",  .min = 0,   .max = 100, .step = 1, .def = 60, .unit = VFX_PERCENT },
    { .name = "Peak",  .min = 0,   .max = 100, .step = 1, .def = 60, .unit = VFX_PERCENT },
    { .name = "Decay", .min = 20,  .max = 500, .step = 5, .def = 150, .unit = VFX_MS },
    { .name = "Mix",   .min = 0,   .max = 100, .step = 1, .def = 100, .unit = VFX_PERCENT },
};

struct state {
    float rate, attack, env, mix;
    float g, a1, k;                 /* the filter's coefficients */
    float z1[2], z2[2];
    uint32_t count;
};

static int init(void *state, void *buffer, const struct vfx_env *env, const float *knobs)
{
    struct state *s = state;
    s->rate = env->rate;
    s->attack = vfx_pole(4.0f, env->rate);
    s->env = s->mix = s->g = s->a1 = s->k = 0.0f;
    s->z1[0] = s->z1[1] = s->z2[0] = s->z2[1] = 0.0f;
    s->count = 0;
    return 0;
}

static void process(void *state, const struct vfx_io *io)
{
    struct state *s = state;
    float sens = 0.5f * vfx_exp2f(io->knobs[0] * 0.05f), k = 1.0f - 0.0088f * io->knobs[1], release = vfx_pole(io->knobs[2], s->rate);
    float mix = io->enabled ? io->knobs[3] * 0.01f : 0.0f, step = (mix - s->mix) / (float)io->frames;
    for (uint32_t i = 0; i < io->frames; i++) {
        float *x = io->io + 2 * i, level = vfx_maxf(vfx_absf(x[0]), vfx_absf(x[1]));
        s->env = level + (s->env - level) * (level > s->env ? s->attack : release);
        if (s->count++ % EVERY == 0) {
            float open = vfx_minf(1.0f, s->env * sens);
            float t = 0.5f * 350.0f * vfx_exp2f(2.8f * open) / s->rate;             /* 350 Hz to 2.4 kHz */
            s->g = vfx_sin01(t) / vfx_cos01(t);                                     /* tan(pi f / rate) */
            s->k = k;
            s->a1 = 1.0f / (1.0f + s->g * (s->g + k));
        }
        s->mix += step;
        for (int c = 0; c < 2; c++) {
            float band = s->a1 * (s->z1[c] + s->g * (x[c] - s->z2[c])), low = s->z2[c] + s->g * band;
            s->z1[c] = 2.0f * band - s->z1[c];
            s->z2[c] = 2.0f * low - s->z2[c];
            x[c] += s->mix * (1.4f * band - x[c]);
        }
    }
    s->mix = mix;
}

VFX_EFFECT = {
    VFX_HEADER,
    .name = "LabWah", .category = "Wah", .block = VFX_WAH,
    .params = params, .nparams = VFX_COUNT(params),
    .state_size = sizeof(struct state),
    .init = init, .process = process,
};
