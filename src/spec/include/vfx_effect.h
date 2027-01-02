/* SPDX-License-Identifier: MIT */
/* VFX portable effect interface (spec/01-source-api.md).
 *
 * An effect is one C source that defines a descriptor:
 *
 *     VFX_EFFECT = { VFX_HEADER, .name = "Gain", ... };
 *
 * It depends on this header and vfx_math.h only. What a firmware expects of an effect is the business of a target's
 * adapter, which is compiled together with the effect; the effect never sees it.
 */
#ifndef VFX_EFFECT_H
#define VFX_EFFECT_H

#include <stddef.h>
#include <stdint.h>

#define VFX_MAGIC         0x32584656u   /* "VFX2" */
#define VFX_API           1u

#define VFX_MAX_FRAMES    64            /* a block never has more frames */
#define VFX_MIN_RATE      44100
#define VFX_MAX_RATE      48000         /* size buffers for this rate */
#define VFX_MAX_PARAMS    15
#define VFX_NAME_LEN      23            /* characters; a target may accept fewer and ask for a shorter name */
#define VFX_CATEGORY_LEN  11
#define VFX_PARAM_LEN     11
#define VFX_SUFFIX_LEN    7

/* the kind of block the effect goes into; a target maps these to its own lists */
enum vfx_block {
    VFX_GATE, VFX_PRE, VFX_WAH, VFX_DRIVE, VFX_AMP, VFX_EQ, VFX_MOD, VFX_DELAY, VFX_REVERB,
    VFX_BLOCKS
};

/* what a value means, for the display */
enum vfx_unit {
    VFX_NONE, VFX_PERCENT, VFX_DB, VFX_MS, VFX_HZ, VFX_DEGREES,
    VFX_PAN,                            /* -100 left .. 0 centre .. +100 right */
    VFX_KHZ, VFX_S,
    VFX_UNITS
};

/* the rates an effect accepts (vfx_effect.rates); 0 = any rate from VFX_MIN_RATE to VFX_MAX_RATE */
#define VFX_RATE_44100    0x0001
#define VFX_RATE_48000    0x0002

/* the rate to compute with: VFX_RATE(env->rate), or VFX_RATE(s->rate) for a copy kept in the state. A build for a target
 * with one fixed rate defines VFX_RATE_HZ, and what depends only on the rate becomes a constant; any other build (the
 * conformance check runs one at both rates) uses the value given. Always pass the real rate */
#ifdef VFX_RATE_HZ
#define VFX_RATE(r)       VFX_RATE_HZ
#else
#define VFX_RATE(r)       (r)
#endif

/* parameter flags */
#define VFX_TEMPO_SYNCED  0x01          /* follows the tempo while the parameter `sync_param` is on */
#define VFX_SWITCH        0x02          /* 0 / 1 */
#define VFX_BUFFER_LIMITED 0x04         /* the usable maximum shrinks with the buffer granted (spec/02-memory.md) */

#define VFX_TAIL_SWITCH   0x08          /* with VFX_SWITCH: turns the tail on and off (VFX_HAS_TAIL) */

/* what the effect does beyond the basics (vfx_effect.traits) */
#define VFX_HAS_TAIL          0x0001    /* may keep sounding after it is bypassed (spec/03-tail.md) */

/* what the effect needs beyond the basics; a target without it refuses the effect */
#define VFX_NEEDS_DRY         0x0001    /* reads vfx_io.dry */
#define VFX_NEEDS_BACKGROUND  0x0002    /* defines background() */
#define VFX_NEEDS_DOUBLE      0x0004    /* uses double precision arithmetic */
#define VFX_STATE_FAST_ONLY   0x0008    /* the state must be in fast memory: a target may not move it to large memory */

struct vfx_param {
    const char *name;
    float min, max, step, def;
    uint8_t unit;                       /* enum vfx_unit */
    uint8_t flags;
    uint8_t sync_param;                 /* index of the switch, when VFX_TEMPO_SYNCED */
    uint8_t reserved;                   /* zero */
    const char *options;                /* named values "Sine\0Triangle\0" for min, min + 1, ... max; or NULL */
    const char *suffix;                 /* a unit the list lacks, shown after the value (":1", "ct"); with VFX_NONE */
};

struct vfx_env {
    uint32_t api;                       /* VFX_API of the host */
    float rate;                         /* VFX_MIN_RATE .. VFX_MAX_RATE */
    uint16_t max_frames;                /* the largest block process() will get, up to VFX_MAX_FRAMES */
    uint32_t buffer_bytes;              /* the buffer granted: buffer_size, or from buffer_min up to it */
};

struct vfx_io {
    float *io;                          /* `frames` stereo frames, interleaved L R, full scale 1.0, in place */
    const float *dry;                   /* the chain's input, same layout; NULL unless VFX_NEEDS_DRY */
    const float *knobs;                 /* knobs[i] is the value of parameter i; may change between blocks */
    uint32_t beat_ms;                   /* milliseconds per beat */
    uint16_t frames;
    uint8_t enabled;                    /* 0 = bypassed */
};

struct vfx_effect {
    uint32_t magic;                     /* VFX_MAGIC */
    uint32_t api;                       /* VFX_API */
    const char *name, *category;
    uint8_t block;                      /* enum vfx_block */
    uint8_t nparams;                    /* most important first: a target with fewer knobs fixes the last at default */
    uint16_t needs;                     /* VFX_NEEDS_* */
    uint16_t traits;                    /* VFX_HAS_TAIL */
    uint16_t rates;                     /* VFX_RATE_*; 0 = any. Prefer 0 and env->rate */
    const struct vfx_param *params;
    uint32_t state_size;                /* bytes per instance, fast memory if it fits there */
    uint32_t buffer_size;               /* bytes per instance the effect would like, large memory; may be 0 */
    uint32_t buffer_min;                /* the fewest it works with; 0 = it needs exactly buffer_size */
    /* set up. state and buffer arrive with any content and are 8-byte aligned. 0 = ready; otherwise the host passes
       the signal and never calls process() */
    int (*init)(void *state, void *buffer, const struct vfx_env *env, const float *knobs);
    /* one block, on the audio path */
    void (*process)(void *state, const struct vfx_io *io);
    /* optional (VFX_NEEDS_BACKGROUND): work too slow for the audio path; may be interrupted by process().
       returns 1 if it did something */
    int (*background)(void *state, const float *knobs);
};

#ifndef VFX_DESCRIPTOR
#define VFX_DESCRIPTOR vfx_plugin       /* a build may rename it, to link several effects together */
#endif

#define VFX_EFFECT  const struct vfx_effect VFX_DESCRIPTOR
#define VFX_HEADER  .magic = VFX_MAGIC, .api = VFX_API
#define VFX_COUNT(a) ((uint8_t)(sizeof (a) / sizeof (a)[0]))

extern VFX_EFFECT;

#endif
