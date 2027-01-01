/* SPDX-License-Identifier: MIT */
/* VFX adapter for the module ABI of the Ampero II Stage (V1.7.0), both SHARC+ cores. The image holds no firmware address:
 * the loader passes the allocator. Based on target/ampero2-stage of leoguimaraes19/firmware-ampero2stage (MIT).
 *
 * The packer defines: VFX_BUFFER_GRANTED (bytes), VFX_KNOB_MAP (per knob of the effect: its position, or -1 = held at its
 * default), and per knob that follows the tempo (at most two) VFX_SYNC_<n> (position), _SWITCH (position), _KNOB (index) and _HZ. */
#include "vfx_effect.h"

#define FRAMES 32                       /* the audio loop's block */
#define RATE   44100.0f

struct host { void *(*alloc)(unsigned int); void (*release)(void *); const void *config; };
struct inst { void *state, *buffer; };

/* not zero: the image must have no cleared data */
static void *(*host_alloc)(unsigned int) = (void *(*)(unsigned int))1;
static void (*host_release)(void *) = (void (*)(void *))1;
static const signed char knob_map[VFX_MAX_PARAMS + 1] = { VFX_KNOB_MAP };

int slot_create(void **out, const void *arg)
{
    const struct host *h = arg;
    const struct vfx_effect *d = &VFX_DESCRIPTOR;
    float knobs[VFX_MAX_PARAMS];
    struct vfx_env env;
    struct inst *p;
    int i;
    host_alloc = h->alloc;
    host_release = h->release;
    p = host_alloc(sizeof *p);
    if (!p) return 0;
    p->state = d->state_size ? host_alloc(d->state_size) : 0;
    p->buffer = VFX_BUFFER_GRANTED ? host_alloc(VFX_BUFFER_GRANTED) : 0;
    for (i = 0; i < d->nparams; i++) knobs[i] = d->params[i].def;
    env.api = VFX_API;
    env.rate = RATE;
    env.max_frames = FRAMES;
    env.buffer_bytes = VFX_BUFFER_GRANTED;
    if ((d->state_size && !p->state) || (VFX_BUFFER_GRANTED && !p->buffer) || d->init(p->state, p->buffer, &env, knobs)) {
        if (p->buffer) host_release(p->buffer);
        if (p->state) host_release(p->state);
        host_release(p);
        return 0;
    }
    *out = p;
    return 1;
}

void vfx_destroy(void *instance)
{
    struct inst *p = instance;
    if (p->buffer) host_release(p->buffer);
    if (p->state) host_release(p->state);
    host_release(p);
}

#if defined(VFX_SYNC_1) || defined(VFX_SYNC_2)
/* with the switch on, the screen sends the index of the note (0 = 1/1, 1/2, 1/2D, 1/2T, 1/4 ... 10 = 1/16), in twelfths of a beat here */
static const unsigned char note12[16] = { 48, 24, 36, 16, 12, 18, 8, 6, 9, 4, 3, 3, 3, 3, 3, 3 };
static float synced(float note, int beat, float top, int hz)
{
    float v = (float)(note12[(int)note & 15] * beat) * (1.0f / 12.0f);
    if (hz) v = 1000.0f / v;            /* one cycle per note */
    while (v > top) v *= 0.5f;          /* past the knob's range: half keeps the rhythm */
    return v;
}
#endif

/* desc: [0] 32 interleaved stereo frames, in place; [4] the knobs, in their own units; [5] low half: on or off;
 * [6] -> milliseconds per beat */
void vfx_process(void *instance, void *const *desc)
{
    struct inst *p = instance;
    const struct vfx_effect *d = &VFX_DESCRIPTOR;
    const float *panel = desc[4];
    int i, k, beat = desc[6] ? *(const int *)desc[6] : 500;
    float knobs[VFX_MAX_PARAMS];
    struct vfx_io io;
    if (beat < 100 || beat > 3000) beat = 500;
    for (i = 0; i < d->nparams; i++) {
        float lo = d->params[i].min, hi = d->params[i].max, v = d->params[i].def;
        k = knob_map[i];
        if (k >= 0) { v = panel[k]; if (!(v >= lo)) v = lo; if (v > hi) v = hi; }
        knobs[i] = v;
    }
#ifdef VFX_SYNC_1
    if (panel[VFX_SYNC_1_SWITCH] >= 0.5f) knobs[VFX_SYNC_1_KNOB] = synced(panel[VFX_SYNC_1], beat, d->params[VFX_SYNC_1_KNOB].max, VFX_SYNC_1_HZ);
#endif
#ifdef VFX_SYNC_2
    if (panel[VFX_SYNC_2_SWITCH] >= 0.5f) knobs[VFX_SYNC_2_KNOB] = synced(panel[VFX_SYNC_2], beat, d->params[VFX_SYNC_2_KNOB].max, VFX_SYNC_2_HZ);
#endif
    io.io = desc[0];
    io.dry = 0;
    io.knobs = knobs;
    io.beat_ms = (uint32_t)beat;
    io.frames = FRAMES;
    io.enabled = ((unsigned int)desc[5] & 0xffffu) != 0;    /* the module is still called while the block is off */
    VFX_DESCRIPTOR.process(p->state, &io);
}
