/* SPDX-License-Identifier: MIT */
/* LabEQ: low shelf, a bell whose frequency can be moved, high shelf. The filters are designed again only while a knob moves. */
#include "vfx_effect.h"
#include "vfx_math.h"

static const struct vfx_param params[] = {
    { .name = "Low",    .min = -15, .max = 15,   .step = 0.5f, .def = 4,   .unit = VFX_DB },
    { .name = "Mid",    .min = -15, .max = 15,   .step = 0.5f, .def = -4,  .unit = VFX_DB },
    { .name = "High",   .min = -15, .max = 15,   .step = 0.5f, .def = 3,   .unit = VFX_DB },
    { .name = "Freq",   .min = 200, .max = 4000, .step = 10,   .def = 700, .unit = VFX_HZ },
};

struct biquad { float b0, b1, b2, a1, a2, z[2][2]; };
struct state {
    float rate, mix, now[4];
    uint8_t ready;
    struct biquad f[3];
};

enum { LOW, BELL, HIGH };

/* the well-known "cookbook" formulas of Robert Bristow-Johnson */
static void design(struct biquad *f, int kind, float hz, float q, float db, float rate)
{
    float a = vfx_db_to_gain(0.5f * db), c = vfx_cos01(hz / rate), alpha = vfx_sin01(hz / rate) / (2.0f * q), k;
    if (kind == BELL) {
        k = 1.0f / (1.0f + alpha / a);
        f->b0 = k * (1.0f + alpha * a);
        f->b1 = f->a1 = k * -2.0f * c;
        f->b2 = k * (1.0f - alpha * a);
        f->a2 = k * (1.0f - alpha / a);
        return;
    }
    float r = 2.0f * vfx_sqrtf(a) * alpha, p = a + 1.0f, m = a - 1.0f, s = kind == LOW ? 1.0f : -1.0f;
    k = 1.0f / (p + s * m * c + r);
    f->b0 = k * a * (p - s * m * c + r);
    f->b1 = k * s * 2.0f * a * (m - s * p * c);
    f->b2 = k * a * (p - s * m * c - r);
    f->a1 = k * s * -2.0f * (m + s * p * c);
    f->a2 = k * (p + s * m * c - r);
}

static int init(void *state, void *buffer, const struct vfx_env *env, const float *knobs)
{
    struct state *s = state;
    s->rate = env->rate;
    s->ready = 0;
    s->mix = 0.0f;
    for (int i = 0; i < 4; i++)
        s->now[i] = i == 3 ? knobs[3] : 0.0f;
    for (int i = 0; i < 3; i++)
        s->f[i].z[0][0] = s->f[i].z[0][1] = s->f[i].z[1][0] = s->f[i].z[1][1] = 0.0f;
    return 0;
}

static void process(void *state, const struct vfx_io *io)
{
    struct state *s = state;
    int moved = !s->ready;
    float mix = io->enabled ? 1.0f : 0.0f, step = (mix - s->mix) / (float)io->frames;
    for (int i = 0; i < 4; i++) {                   /* the knobs glide */
        float to = io->knobs[i], d = to - s->now[i], near = i < 3 ? 0.02f : 1.0f;
        if (d != 0.0f)
            moved = 1;
        s->now[i] = vfx_absf(d) < near ? to : s->now[i] + 0.25f * d;
    }
    if (moved) {
        design(&s->f[0], LOW, 130.0f, 0.7f, s->now[0], s->rate);
        design(&s->f[1], BELL, s->now[3], 0.8f, s->now[1], s->rate);
        design(&s->f[2], HIGH, 3500.0f, 0.7f, s->now[2], s->rate);
        s->ready = 1;
    }
    for (uint32_t i = 0; i < io->frames; i++) {
        s->mix += step;
        for (int c = 0; c < 2; c++) {
            float x = io->io[2 * i + c];
            for (int n = 0; n < 3; n++) {
                struct biquad *f = &s->f[n];
                float y = f->b0 * x + f->z[c][0];
                f->z[c][0] = f->b1 * x - f->a1 * y + f->z[c][1];
                f->z[c][1] = f->b2 * x - f->a2 * y;
                x = y;
            }
            io->io[2 * i + c] += s->mix * (x - io->io[2 * i + c]);
        }
    }
    s->mix = mix;
}

VFX_EFFECT = {
    VFX_HEADER,
    .name = "LabEQ", .category = "EQ", .block = VFX_EQ,
    .params = params, .nparams = VFX_COUNT(params),
    .state_size = sizeof(struct state),
    .init = init, .process = process,
};
