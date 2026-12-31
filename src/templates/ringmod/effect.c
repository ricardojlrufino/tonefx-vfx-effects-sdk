/* SPDX-License-Identifier: MIT */
/* LabRing: multiplies the guitar by a tone. Its waves are tables of 8 KB in all, on purpose: with them the effect is larger than one slot of some
 * pedals and is installed in parts (spec/06-container.md). */
#include "vfx_effect.h"
#include "vfx_math.h"

#define SIZE 1024

static const struct vfx_param params[] = {
    { .name = "Freq", .min = 20, .max = 2000, .step = 5, .def = 220, .unit = VFX_HZ },
    { .name = "Mix",  .min = 0,  .max = 100,  .step = 1, .def = 60,  .unit = VFX_PERCENT },
    { .name = "Wave", .min = 0,  .max = 1,    .step = 1, .def = 0,   .options = "Sine\0Soft Square\0" },
};

/* one turn of each wave, worked out by the compiler */
#define T(i)     ((float)((i) & (SIZE / 2 - 1)) / (SIZE / 2))                     /* 0..1 in each half */
#define SIGN(i)  ((i) & (SIZE / 2) ? -1.0f : 1.0f)
#define HUMP(t)  (4.0f * (t) * (1.0f - (t)))                                      /* a parabola, close to half a sine */
#define SINE(i)  (SIGN(i) * HUMP(T(i)) * (0.775f + 0.225f * HUMP(T(i))))
#define POW4(u)  ((u) * (u) * (u) * (u))
#define SOFT(i)  (SIGN(i) * (1.0f - POW4(1.0f - HUMP(T(i)))))
#define X4(M, i)    M(i), M((i) + 1), M((i) + 2), M((i) + 3)
#define X16(M, i)   X4(M, i), X4(M, (i) + 4), X4(M, (i) + 8), X4(M, (i) + 12)
#define X64(M, i)   X16(M, i), X16(M, (i) + 16), X16(M, (i) + 32), X16(M, (i) + 48)
#define X256(M, i)  X64(M, i), X64(M, (i) + 64), X64(M, (i) + 128), X64(M, (i) + 192)
#define X1024(M)    X256(M, 0), X256(M, 256), X256(M, 512), X256(M, 768)
static const float WAVES[2][SIZE] = { { X1024(SINE) }, { X1024(SOFT) } };

struct state {
    float rate, phase, freq, mix;
};

static int init(void *state, void *buffer, const struct vfx_env *env, const float *knobs)
{
    struct state *s = state;
    s->rate = env->rate;
    s->phase = s->mix = 0.0f;
    s->freq = knobs[0];
    return 0;
}

static void process(void *state, const struct vfx_io *io)
{
    struct state *s = state;
    const float *wave = WAVES[io->knobs[2] >= 0.5f];
    float mix = io->enabled ? io->knobs[1] * 0.01f : 0.0f, n = (float)io->frames;
    float mix_step = (mix - s->mix) / n, freq_step = (io->knobs[0] - s->freq) / n;
    for (uint32_t i = 0; i < io->frames; i++) {
        s->mix += mix_step;
        s->freq += freq_step;
        uint32_t at = (uint32_t)s->phase;
        float f = s->phase - (float)at, a = wave[at & (SIZE - 1)], b = wave[(at + 1) & (SIZE - 1)];
        float g = 1.0f + s->mix * (a + f * (b - a) - 1.0f);
        io->io[2 * i] *= g;
        io->io[2 * i + 1] *= g;
        s->phase += s->freq * SIZE / s->rate;
        if (s->phase >= SIZE)
            s->phase -= SIZE;
    }
    s->mix = mix;
    s->freq = io->knobs[0];
}

VFX_EFFECT = {
    VFX_HEADER,
    .name = "LabRing", .category = "Ring", .block = VFX_MOD,
    .params = params, .nparams = VFX_COUNT(params),
    .state_size = sizeof(struct state),
    .init = init, .process = process,
};
