/* SPDX-License-Identifier: MIT */
/* LabBoost: gain, and a treble lift above 2 kHz that keeps palm mutes clear. The simplest example: no buffer, no filter design. */
#include "vfx_effect.h"
#include "vfx_math.h"

static const struct vfx_param params[] = {
    { .name = "Gain",   .min = 0, .max = 24,  .step = 0.5f, .def = 8,  .unit = VFX_DB },
    { .name = "Bright", .min = 0, .max = 100, .step = 1,    .def = 30, .unit = VFX_PERCENT },
};

struct state {
    float gain, bright, pole, low[2];
};

static int init(void *state, void *buffer, const struct vfx_env *env, const float *knobs)
{
    struct state *s = state;
    s->gain = 1.0f;
    s->bright = 0.0f;
    s->pole = 1.0f - vfx_exp2f(-9.0647f * 2000.0f / env->rate);       /* 1 - e^(-2 pi f / rate) */
    s->low[0] = s->low[1] = 0.0f;
    return 0;
}

static void process(void *state, const struct vfx_io *io)
{
    struct state *s = state;
    float gain = io->enabled ? vfx_db_to_gain(io->knobs[0]) : 1.0f, bright = io->enabled ? io->knobs[1] * 0.01f : 0.0f;
    float gain_step = (gain - s->gain) / (float)io->frames, bright_step = (bright - s->bright) / (float)io->frames;
    for (uint32_t i = 0; i < io->frames; i++) {
        s->gain += gain_step;
        s->bright += bright_step;
        for (int c = 0; c < 2; c++) {
            float x = io->io[2 * i + c];
            s->low[c] += s->pole * (x - s->low[c]);
            io->io[2 * i + c] = s->gain * (x + s->bright * (x - s->low[c]));
        }
    }
    s->gain = gain;
    s->bright = bright;
}

VFX_EFFECT = {
    VFX_HEADER,
    .name = "LabBoost", .category = "Boost", .block = VFX_PRE,
    .params = params, .nparams = VFX_COUNT(params),
    .state_size = sizeof(struct state),
    .init = init, .process = process,
};
