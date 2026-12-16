/* SPDX-License-Identifier: MIT */
/* A portable effect (vfx_effect.h) as an "Init / Process" module for the SHARC+ cores of the Ampero II Stage.
 *
 * The call shape is the vfx1 family's (src/targets/_abi/vfx1/adapter.c), so that the DSP-side loader, still to be
 * written, calls an installed effect the way the other VFX firmwares do:
 *
 *     void Init(const float *knobs, const uint32_t *beat_ms);
 *     void Process(float *io, uint16_t nframes, const float *knobs, float *aux,
 *                  const uint8_t *enabled, const uint32_t *beat_ms, void *extra);
 *
 * Unlike the vfx1 targets, nothing is linked at a fixed address: the packer keeps the objects relocatable and the
 * loader places them. State goes to section "vfx_fast" (meant for L1), the buffer to "vfx_large" (meant for DDR);
 * both are left uninitialised, which vfx_effect.h allows.
 *
 * The packer compiles it next to the effect with:
 *   VFX_STATE_BYTES, VFX_BUFFER_BYTES   the state, and the buffer granted
 *   VFX_STATE_LARGE                     defined when the state goes to large memory
 *   VFX_NPARAMS, VFX_KNOB_MAP           per knob of the effect, the firmware's knob word, or -1 (held at its default)
 *   VFX_RATE_HZ, VFX_HAS_DRY            the sample rate; whether aux is handed to the effect
 */
#include <stdint.h>
#include "vfx_effect.h"

#if defined(__ADSP21000__)
#define FAST_SECTION  _Pragma("align 8") _Pragma("section(\"vfx_fast\", NO_INIT)")
#define LARGE_SECTION _Pragma("align 8") _Pragma("section(\"vfx_large\", NO_INIT)")
#else                                           /* any other compiler: only to check that this file builds */
#define FAST_SECTION
#define LARGE_SECTION
#endif

#if VFX_STATE_BYTES
#ifdef VFX_STATE_LARGE
LARGE_SECTION
#else
FAST_SECTION
#endif
static uint8_t state[VFX_STATE_BYTES];
#define STATE state
#else
#define STATE ((void *)0)
#endif

#if VFX_BUFFER_BYTES
LARGE_SECTION
static uint8_t buffer[VFX_BUFFER_BYTES];
#define BUFFER buffer
#else
#define BUFFER ((void *)0)
#endif

static uint8_t ready;                           /* set by every Init, which runs before any Process */
static float values[VFX_MAX_PARAMS];            /* the knobs as the effect numbers them */

static void map_knobs(const float *knobs)
{
    static const int8_t map[] = { VFX_KNOB_MAP -1 };
    for (int i = 0; i < VFX_NPARAMS; i++)
        values[i] = map[i] >= 0 ? knobs[map[i]] : VFX_DESCRIPTOR.params[i].def;
}

void Init(const float *knobs, const uint32_t *beat_ms)
{
    const struct vfx_env env = { VFX_API, VFX_RATE_HZ, VFX_MAX_FRAMES, VFX_BUFFER_BYTES };
    (void)beat_ms;
    map_knobs(knobs);
    ready = VFX_DESCRIPTOR.init(STATE, BUFFER, &env, values) == 0;
}

void Process(float *io, uint16_t nframes, const float *knobs, float *aux,
             const uint8_t *enabled, const uint32_t *beat_ms, void *extra)
{
    (void)extra;
    if (!ready || nframes > VFX_MAX_FRAMES)
        return;
    map_knobs(knobs);
    const struct vfx_io call = { io, VFX_HAS_DRY ? aux : 0, values, *beat_ms, nframes, *enabled };
    VFX_DESCRIPTOR.process(STATE, &call);
}
