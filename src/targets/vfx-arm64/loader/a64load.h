/* SPDX-License-Identifier: MIT */
/* The reference loader of the vfx-arm64 target: a record (pack.py describes it) in memory -> an effect that runs in this
 * process, which must be aarch64 Linux. No ELF, no dlopen: it maps the image, relocates it and calls Init and Process.
 * An effect is native code: it has all the rights of the process. Load only what the user installed.
 * The copy in waveod-tvbox (src/platform/linux/a64load.[ch]) is this file's. */
#ifndef A64LOAD_H
#define A64LOAD_H

#include <stdint.h>

#define A64_KNOBS     15
#define A64_MAX_IMAGE (64u << 20)       /* memsz, the most a record may ask for */

struct a64_knob {
    float min, max, step, def;
    char name[24];
    uint8_t idx;                        /* its place in the array of knobs the effect reads */
    uint8_t unit;                       /* enum vfx_unit */
    uint8_t flags;                      /* VFX_TEMPO_SYNCED 1, VFX_SWITCH 2, VFX_BUFFER_LIMITED 4 */
    uint8_t sync;                       /* index of the switch the knob follows when flags & 1; else 0xff */
    uint32_t options;                   /* where the names of the values are, from the start of the record: "A\0B\0" and one more
                                           zero; 0 = the knob has none. Checked: it ends inside the record */
    char suffix[8];
};

struct a64_info {
    uint32_t id;
    uint8_t block;                      /* enum vfx_block */
    uint8_t nknobs;
    uint8_t cost;                       /* percent of a block's time, 1 to 100 */
    uint8_t dry;                        /* reads the chain's input: a64_process keeps a copy of the block for it */
    char name[24], category[12];
    struct a64_knob knob[A64_KNOBS];
    uint32_t memsz;
};

struct a64_module;

/* looks at a record without running anything: 0 = well made, and `info` is filled; else a short reason */
const char *a64_check(const uint8_t *rec, uint32_t len, struct a64_info *info);
/* maps, copies and relocates a record that a64_check accepted; the record may go away after. 0 = no memory */
struct a64_module *a64_load(const uint8_t *rec, uint32_t len);
/* `knobs` is the array the effect reads (A64_KNOBS floats, by idx) */
void a64_init(struct a64_module *m, const float *knobs, uint32_t beat_ms);
/* `frames` (up to 64) stereo frames, interleaved, in place */
void a64_process(struct a64_module *m, float *io, int frames, const float *knobs, int enabled, uint32_t beat_ms);
void a64_free(struct a64_module *m);

#endif
