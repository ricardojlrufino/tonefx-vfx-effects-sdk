/* SPDX-License-Identifier: MIT */
/* LabAmp: a small amplifier. Two clipping stages with the bass taken out before them, then three tone bands. It models no real one. */
#include "vfx_effect.h"
#include "vfx_math.h"

static const struct vfx_param params[] = {
    { .name = "Gain",   .min = 0,   .max = 100, .step = 1,    .def = 45, .unit = VFX_PERCENT },
    { .name = "Bass",   .min = -12, .max = 12,  .step = 0.5f, .def = 0,  .unit = VFX_DB },
    { .name = "Middle", .min = -12, .max = 12,  .step = 0.5f, .def = -2, .unit = VFX_DB },
    { .name = "Treble", .min = -12, .max = 12,  .step = 0.5f, .def = 2,  .unit = VFX_DB },
    { .name = "Volume", .min = -30, .max = 6,   .step = 0.5f, .def = -8, .unit = VFX_DB },
};
enum { NOW = 6 };                   /* gain, bass, middle, treble, volume, mix */

struct channel { float tight, dc, x1, low, high; };
struct state {
    float tight, dc, low, high;     /* one-pole coefficients */
    float now[NOW];
    struct channel ch[2];
};

static float pole(float hz, float rate) { return 1.0f - vfx_exp2f(-9.0647f * hz / rate); }

static int init(void *state, void *buffer, const struct vfx_env *env, const float *knobs)
{
    struct state *s = state;
    s->tight = pole(140.0f, env->rate);
    s->dc = pole(20.0f, env->rate);
    s->low = pole(300.0f, env->rate);
    s->high = pole(2200.0f, env->rate);
    for (int i = 0; i < NOW; i++)
        s->now[i] = i == NOW - 1 ? 0.0f : 1.0f;
    for (int c = 0; c < 2; c++)
        s->ch[c] = (struct channel){ 0 };
    return 0;
}

static void process(void *state, const struct vfx_io *io)
{
    struct state *s = state;
    float to[NOW], step[NOW], now[NOW];
    to[0] = vfx_exp2f(1.0f + 0.055f * io->knobs[0]);                  /* 6 to 39 dB */
    for (int i = 1; i < NOW - 1; i++)
        to[i] = vfx_db_to_gain(io->knobs[i]);
    to[NOW - 1] = io->enabled ? 1.0f : 0.0f;
    for (int i = 0; i < NOW; i++) {
        now[i] = s->now[i];
        step[i] = (to[i] - now[i]) / (float)io->frames;
        s->now[i] = to[i];
    }
    for (uint32_t i = 0; i < io->frames; i++) {
        for (int k = 0; k < NOW; k++)
            now[k] += step[k];
        for (int c = 0; c < 2; c++) {
            struct channel *h = &s->ch[c];
            float in = io->io[2 * i + c];
            h->tight += s->tight * (in - h->tight);
            float x = vfx_softclip(now[0] * (in - h->tight));
            x = vfx_softclip(2.0f * x + 0.25f) - 0.2454f;             /* off centre: even harmonics */
            h->dc += s->dc * (x - h->dc);
            x -= h->dc;
            float y = 0.5f * (x + h->x1);                             /* takes the edge off the top octave */
            h->x1 = x;
            h->low += s->low * (y - h->low);
            h->high += s->high * (y - h->high);
            y = now[1] * h->low + now[2] * (h->high - h->low) + now[3] * (y - h->high);
            io->io[2 * i + c] = in + now[5] * (now[4] * y - in);
        }
    }
}

VFX_EFFECT = {
    VFX_HEADER,
    .name = "LabAmp", .category = "Amp", .block = VFX_AMP,
    .params = params, .nparams = VFX_COUNT(params),
    .state_size = sizeof(struct state),
    .init = init, .process = process,
};
