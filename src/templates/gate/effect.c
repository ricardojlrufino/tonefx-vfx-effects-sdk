/* SPDX-License-Identifier: MIT */
/* LabGate: closes when the guitar stops. It opens at the threshold and closes 6 dB below it, so a fading note does not chatter. */
#include "vfx_effect.h"
#include "vfx_math.h"

static const struct vfx_param params[] = {
    { .name = "Threshold", .min = -80, .max = -20,  .step = 1,  .def = -45, .unit = VFX_DB },
    { .name = "Release",   .min = 10,  .max = 1000, .step = 10, .def = 80,  .unit = VFX_MS },
    { .name = "Depth",     .min = 0,   .max = 80,   .step = 1,  .def = 60,  .unit = VFX_DB },
};

struct state {
    float rate, attack, fall, env, gain;
    uint8_t open;
};

static int init(void *state, void *buffer, const struct vfx_env *env, const float *knobs)
{
    struct state *s = state;
    s->rate = env->rate;
    s->attack = vfx_pole(1.0f, env->rate);
    s->fall = vfx_pole(20.0f, env->rate);
    s->env = 0.0f;
    s->gain = 1.0f;
    s->open = 1;
    return 0;
}

static void process(void *state, const struct vfx_io *io)
{
    struct state *s = state;
    float on = vfx_db_to_gain(io->knobs[0]), off = 0.5f * on, release = vfx_pole(io->knobs[1], s->rate);
    float shut = vfx_db_to_gain(-io->knobs[2]);
    if (!io->enabled && s->gain > 0.9999f)
        return;
    for (uint32_t i = 0; i < io->frames; i++) {
        float *x = io->io + 2 * i, level = vfx_maxf(vfx_absf(x[0]), vfx_absf(x[1]));
        s->env = level > s->env ? level : level + (s->env - level) * s->fall;
        if (s->env > on)
            s->open = 1;
        else if (s->env < off)
            s->open = 0;
        float to = s->open || !io->enabled ? 1.0f : shut;
        s->gain = to + (s->gain - to) * (to > s->gain ? s->attack : release);
        x[0] *= s->gain;
        x[1] *= s->gain;
    }
}

VFX_EFFECT = {
    VFX_HEADER,
    .name = "LabGate", .category = "Gate", .block = VFX_GATE,
    .params = params, .nparams = VFX_COUNT(params),
    .state_size = sizeof(struct state),
    .init = init, .process = process,
};
