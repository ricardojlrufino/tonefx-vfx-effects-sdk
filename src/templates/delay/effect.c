/* SPDX-License-Identifier: MIT */
/* LabEcho: an effect with a buffer that adapts to the memory it gets. It would like room for MAX_MS at the highest rate
 * and works with less: the longest delay is then whatever fits. The delay is kept in milliseconds and turned into
 * samples with the rate the host gives.
 *
 * It has a tail (spec/03-tail.md). Bypassed with Tail on, the input leaves the line over one block and the repeats ring
 * over the dry signal until they fall below the floor; then the effect rests. With Tail off the repeats fade out over
 * one block. Instead of clearing the line, `valid` counts what was written since the last rest: older audio is never
 * read, so neither init nor the switch ever has to wipe a long buffer. */
#include "vfx_effect.h"
#include "vfx_math.h"

#define MAX_MS  900
#define MIN_MS  10
#define FRAME   (2 * sizeof(float))
#define FLOOR   3.0e-5f         /* about -90 dB of full scale */
#define LEN     (VFX_MAX_RATE * MAX_MS / 1000 + 1)         /* frames wanted */
#define MIN_LEN (VFX_MAX_RATE * MIN_MS / 1000 + 1)         /* frames needed */

static const struct vfx_param params[] = {
    { .name = "Mix",    .min = 0,  .max = 100,    .step = 1, .def = 40,  .unit = VFX_PERCENT },
    { .name = "Repeat", .min = 0,  .max = 90,     .step = 1, .def = 35,  .unit = VFX_PERCENT },
    { .name = "Time",   .min = MIN_MS, .max = MAX_MS, .step = 1, .def = 300, .unit = VFX_MS,
      .flags = VFX_BUFFER_LIMITED },
    { .name = "Tail",   .min = 0,  .max = 1,      .step = 1, .def = 1,
      .flags = VFX_SWITCH | VFX_TAIL_SWITCH, .options = "Off\0On\0" },
};

struct state {
    float *line;                    /* the buffer, interleaved stereo */
    float rate;
    uint32_t len, pos;              /* frames in the line, write position */
    uint32_t valid, quiet;          /* frames that may be read; frames in a row written below the floor */
    float take, wet;                /* gain of what enters the line and of the repeats; < 0: not set yet */
    uint8_t resting;                /* bypassed and nothing left to sound */
};

static int init(void *state, void *buffer, const struct vfx_env *env, const float *knobs)
{
    struct state *s = state;
    s->line = buffer;
    s->rate = env->rate;
    s->len = env->buffer_bytes / FRAME;
    if (s->len < MIN_LEN)
        return 1;
    s->pos = s->valid = s->quiet = 0;
    s->take = s->wet = -1.0f;
    s->resting = 0;
    return 0;
}

static void process(void *state, const struct vfx_io *io)
{
    struct state *s = state;
    if (!io->enabled && s->resting)
        return;                     /* the input, untouched */
    s->resting = 0;
    float *line = s->line;
    float mix = io->knobs[0] * 0.01f, fb = io->knobs[1] * 0.01f;
    int tail = io->knobs[3] >= 0.5f;
    uint32_t delay = (uint32_t)(vfx_clampf(io->knobs[2], MIN_MS, MAX_MS) * s->rate * 0.001f);
    if (delay > s->len)             /* the buffer holds no more than this */
        delay = s->len;
    float take_to = io->enabled ? 1.0f : 0.0f, wet_to = io->enabled || tail ? 1.0f : 0.0f;
    if (s->take < 0.0f) {           /* the first block: nothing to fade from */
        s->take = take_to;
        s->wet = wet_to;
    }
    float take = s->take, wet = s->wet;
    float take_step = (take_to - take) / (float)io->frames, wet_step = (wet_to - wet) / (float)io->frames;
    for (uint32_t i = 0; i < io->frames; i++) {
        uint32_t rd = s->pos >= delay ? s->pos - delay : s->pos + s->len - delay;
        int loud = 0;
        take += take_step;
        wet += wet_step;
        for (int c = 0; c < 2; c++) {
            float y = delay <= s->valid ? line[2 * rd + c] : 0.0f;
            float v = io->io[2 * i + c] * take + y * fb;
            line[2 * s->pos + c] = v;
            loud |= vfx_absf(v) >= FLOOR;
            io->io[2 * i + c] += y * mix * wet;
        }
        s->quiet = loud ? 0 : s->quiet + 1;
        if (s->valid < s->len)
            s->valid++;
        if (++s->pos >= s->len)
            s->pos = 0;
    }
    s->take = take_to;
    s->wet = wet_to;
    /* rest at once without a tail; with one, when everything in the line is below the floor */
    if (!io->enabled && (!tail || s->quiet >= s->len)) {
        s->resting = 1;
        s->valid = 0;
        s->quiet = 0;
        s->take = s->wet = 0.0f;    /* coming back fades in */
    }
}

VFX_EFFECT = {
    VFX_HEADER,
    .name = "LabEcho", .category = "Delay", .block = VFX_DELAY,
    .params = params, .nparams = VFX_COUNT(params), .traits = VFX_HAS_TAIL,
    .state_size = sizeof(struct state), .buffer_size = LEN * FRAME, .buffer_min = MIN_LEN * FRAME,
    .init = init, .process = process,
};
