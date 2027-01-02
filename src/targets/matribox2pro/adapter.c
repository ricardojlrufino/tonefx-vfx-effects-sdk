/* SPDX-License-Identifier: MIT */
/* A portable effect (vfx_effect.h) as a block of waveod (sdk/wvfx.h), built as a module of waveod's library.
 *
 * pack.py compiles it next to the effect with:
 *   VFX_STATE_BYTES, VFX_BUFFER_BYTES   the state, and the buffer granted
 *   VFX_NPARAMS, VFX_KNOB_MAP           per knob of the effect, the knob word of the block, or -1 (held at its default)
 *   VFX_RATE_HZ                         the sample rate, for the effect's VFX_RATE(); the same waveod gives in env->rate
 *   VFX_ID, VFX_MENU, VFX_NAME, VFX_CATEGORY, VFX_HAS_DRY, VFX_HAS_BG (the effect's background() is the block's poll())
 * and "params.h" (generated): the block's wvfx_param table.
 * waveod calls init and process with the knob words of the slot; the effect gets its own numbering.
 */
#include "sdk/wvfx.h"
#include "vfx_effect.h"

extern const struct vfx_effect VFX_DESCRIPTOR;

#include "params.h"

static void map_knobs(const float *words, float *out)
{
    static const int8_t map[] = { VFX_KNOB_MAP -1 };
    for (int i = 0; i < VFX_NPARAMS; i++)
        out[i] = map[i] >= 0 ? words[map[i]] : VFX_DESCRIPTOR.params[i].def;
}

static int block_init(void *state, void *buffer, const struct wvfx_env *env, const float *knobs)
{
    float v[VFX_MAX_PARAMS];
    const struct vfx_env e = { VFX_API, env->rate, env->max_frames < VFX_MAX_FRAMES ? env->max_frames : VFX_MAX_FRAMES,
                               VFX_BUFFER_BYTES };
    map_knobs(knobs, v);
    return VFX_DESCRIPTOR.init(state, buffer, &e, v);
}

static void block_process(void *state, const struct wvfx_io *io)
{
    float v[VFX_MAX_PARAMS];
    map_knobs(io->knobs, v);
    const struct vfx_io call = { io->io, VFX_HAS_DRY ? io->aux : 0, v, io->beat_ms, io->frames, io->enabled };
    VFX_DESCRIPTOR.process(state, &call);
}

#if VFX_HAS_BG
static int block_poll(void *state, const float *knobs)
{
    float v[VFX_MAX_PARAMS];
    map_knobs(knobs, v);
    return VFX_DESCRIPTOR.background(state, v);
}
#endif

const struct wvfx_desc VFX_BLOCK = {
    .magic = WVFX_MAGIC,
    .abi = WVFX_ABI,
    .id = VFX_ID,
    .menu = VFX_MENU,
    .nparams = sizeof wparams / sizeof wparams[0],
    .flags = 0,
    .name = VFX_NAME,
    .category = VFX_CATEGORY,
    .params = wparams,
    .state_size = VFX_STATE_BYTES,
    .buffer_size = VFX_BUFFER_BYTES,
    .init = block_init,
    .process = block_process,
#if VFX_HAS_BG
    .poll = block_poll,
#else
    .poll = 0,
#endif
};
