/* SPDX-License-Identifier: MIT */
/* LabReverb: a reverb of eight delay lines that feed each other through a Hadamard matrix. Each line loses the high end a little faster than the
 * rest. Uses the large memory; the state is only the positions and filters. */
#include "vfx_effect.h"
#include "vfx_math.h"

#define LINES 8
#define LEN   4096                  /* samples of each line, a power of two */

static const struct vfx_param params[] = {
    { .name = "Mix",   .min = 0,    .max = 100, .step = 1,    .def = 35, .unit = VFX_PERCENT },
    { .name = "Decay", .min = 0.3f, .max = 8,   .step = 0.1f, .def = 2.2f, .unit = VFX_S },
    { .name = "Damp",  .min = 0,    .max = 100, .step = 1,    .def = 40, .unit = VFX_PERCENT },
};
static const uint16_t TAKES[LINES] = {1031, 1327, 1523, 1801, 2081, 2411, 2797, 3271};      /* at 44.1 kHz; primes, so echoes do not pile up */

struct state {
    float (*line)[LEN];
    float rate, mix, send, low[LINES];
    uint32_t pos, delay[LINES];
};

static int init(void *state, void *buffer, const struct vfx_env *env, const float *knobs)
{
    struct state *s = state;
    s->line = buffer;
    s->rate = env->rate;
    s->mix = s->send = 0.0f;
    s->pos = 0;
    for (int n = 0; n < LINES; n++) {
        s->low[n] = 0.0f;
        s->delay[n] = (uint32_t)((float)TAKES[n] * env->rate / 44100.0f);
        for (int i = 0; i < LEN; i++)
            s->line[n][i] = 0.0f;
    }
    return 0;
}

static void process(void *state, const struct vfx_io *io)
{
    struct state *s = state;
    float keep[LINES], damp = 0.008f * io->knobs[2];
    float mix = io->knobs[0] * 0.01f, on = io->enabled ? 1.0f : 0.0f, n = (float)io->frames;
    mix *= on;
    float mix_step = (mix - s->mix) / n, send_step = (on - s->send) / n;
    for (int k = 0; k < LINES; k++)                                   /* 60 dB down after the decay time */
        keep[k] = 0.35355339f * vfx_exp2f(-9.9658f * (float)s->delay[k] / (io->knobs[1] * s->rate));
    for (uint32_t i = 0; i < io->frames; i++) {
        float v[LINES], *x = io->io + 2 * i;
        s->mix += mix_step;
        s->send += send_step;
        for (int k = 0; k < LINES; k++) {
            float y = s->line[k][(s->pos - s->delay[k]) & (LEN - 1)];
            s->low[k] = y + (s->low[k] - y) * damp + 1e-18f;           /* the constant keeps silence out of the slow tiny numbers */
            v[k] = s->low[k];
        }
        float left = 0.5f * (v[0] + v[2] - v[4] + v[6]), right = 0.5f * (v[1] - v[3] + v[5] + v[7]);
        for (int half = LINES / 2; half; half >>= 1)
            for (int a = 0; a < LINES; a++)
                if (!(a & half)) {
                    float p = v[a], q = v[a + half];
                    v[a] = p + q;
                    v[a + half] = p - q;
                }
        for (int k = 0; k < LINES; k++)
            s->line[k][s->pos & (LEN - 1)] = v[k] * keep[k] + 0.5f * s->send * x[k & 1];
        s->pos++;
        x[0] += s->mix * (left - x[0]);
        x[1] += s->mix * (right - x[1]);
    }
    s->mix = mix;
    s->send = on;
}

VFX_EFFECT = {
    VFX_HEADER,
    .name = "LabReverb", .category = "Reverb", .block = VFX_REVERB,
    .params = params, .nparams = VFX_COUNT(params),
    .state_size = sizeof(struct state), .buffer_size = LINES * LEN * sizeof(float),
    .init = init, .process = process,
};
