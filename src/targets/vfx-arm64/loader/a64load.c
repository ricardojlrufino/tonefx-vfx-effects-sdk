/* SPDX-License-Identifier: MIT */
#include "a64load.h"

#include <stddef.h>
#include <string.h>
#ifdef _WIN32
#include <windows.h>
#else
#include <sys/mman.h>
#endif

/* the x86-64 images (target vfx-x86_64) are built for the System V convention, whatever the host's is */
#ifdef __x86_64__
#define IMAGE_ABI __attribute__((sysv_abi))
#else
#define IMAGE_ABI
#endif

/* memsz bytes of zeros that can be written and run; 0 = none */
static void *image_map(size_t size)
{
#ifdef _WIN32
    return VirtualAlloc(0, size, MEM_RESERVE | MEM_COMMIT, PAGE_EXECUTE_READWRITE);
#else
    void *p = mmap(0, size, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    return p == MAP_FAILED ? 0 : p;
#endif
}

static void image_unmap(void *p, size_t size)
{
#ifdef _WIN32
    (void)size;
    VirtualFree(p, 0, MEM_RELEASE);
#else
    munmap(p, size);
#endif
}

enum { H_LEN = 8, H_IMAGE = 12, H_ISIZE = 16, H_MEMSZ = 20, H_INIT = 24, H_PROCESS = 28, H_NREL = 32, H_REL = 36,
       H_META = 40, H_COST = 44, H_FLAGS = 48, HEAD = 52 };
enum { M_ID = 0, M_N = 4, M_BLOCK = 5, M_NAME = 8, M_CATEGORY = 10, M_KNOBS = 12, KNOB = 28 };

struct a64_module {
    uint8_t *base;
    size_t size;
    int dry;
    void (IMAGE_ABI *init)(const float *knobs, const uint32_t *beat_ms);
    void (IMAGE_ABI *process)(float *io, uint16_t nframes, const float *knobs, float *aux, const uint8_t *enabled,
                    const uint32_t *beat_ms, void *extra);
};

static uint32_t u32(const uint8_t *p) { return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24; }
static uint32_t u16(const uint8_t *p) { return (uint32_t)p[0] | (uint32_t)p[1] << 8; }
static float f32(const uint8_t *p) { float f; uint32_t v = u32(p); memcpy(&f, &v, 4); return f; }

/* a zero ended text at `at` of the strings (`end` = where they stop), copied in at most `max` - 1 bytes; 0 = does not end */
static int text(char *to, size_t max, const uint8_t *s, uint32_t at, uint32_t end)
{
    uint32_t n = 0;
    if (at >= end)
        return 0;
    while (at + n < end && s[at + n])
        n++;
    if (at + n >= end)
        return 0;
    if (n >= max)
        n = (uint32_t)max - 1;
    memcpy(to, s + at, n);
    to[n] = 0;
    return 1;
}

const char *a64_check(const uint8_t *rec, uint32_t len, struct a64_info *info)
{
    if (len < HEAD || memcmp(rec, "VA64", 4))
        return "not a vfx-arm64 record";
    if (u32(rec + 4) != 1)
        return "a record version this loader does not know";
    uint32_t total = u32(rec + H_LEN), image = u32(rec + H_IMAGE), isize = u32(rec + H_ISIZE), memsz = u32(rec + H_MEMSZ);
    uint32_t init = u32(rec + H_INIT), process = u32(rec + H_PROCESS), nrel = u32(rec + H_NREL), rel = u32(rec + H_REL);
    uint32_t meta = u32(rec + H_META), cost = u32(rec + H_COST);
    if (total != len || (total & 3u))
        return "the length is not the record's";
    if (image > len || isize > len - image || (image & 15u) || !isize || isize > memsz || memsz > A64_MAX_IMAGE ||
        (memsz & 15u))
        return "the image is outside the record";
#ifdef __aarch64__
    const uint32_t align = 3u;                                  /* instructions are words */
#else
    const uint32_t align = 0;                                   /* x86-64: a function starts at any byte */
#endif
    if (init >= isize || process >= isize || ((init | process) & align))
        return "Init or Process is outside the image";
    if (nrel > isize / 8 || rel > len || 4u * nrel > len - rel || (rel & 3u))
        return "the relocations are outside the record";
    for (uint32_t i = 0; i < nrel; i++) {
        uint32_t at = u32(rec + rel + 4u * i);
        if ((at & 7u) || at > isize - 8u || u32(rec + image + at + 4) || u32(rec + image + at) >= memsz)
            return "a relocation that is not an offset inside the image";
    }
    if (meta > len || len - meta < M_KNOBS || (meta & 3u))
        return "the metadata is outside the record";
    uint32_t n = rec[meta + M_N];
    if (n > A64_KNOBS || len - meta - M_KNOBS < KNOB * n)
        return "too many knobs";
    const uint8_t *strings = rec + meta + M_KNOBS + KNOB * n;
    uint32_t end = len - (meta + M_KNOBS + KNOB * n);
    if (!cost || cost > 100)
        return "a cost outside 1 to 100";
    if (!info)
        return 0;
    memset(info, 0, sizeof *info);
    info->id = u32(rec + meta + M_ID);
    info->block = rec[meta + M_BLOCK];
    info->nknobs = (uint8_t)n;
    info->cost = (uint8_t)cost;
    info->dry = u32(rec + H_FLAGS) & 1u;
    info->memsz = memsz;
    if (info->block > 8 || !text(info->name, sizeof info->name, strings, u16(rec + meta + M_NAME), end) ||
        !text(info->category, sizeof info->category, strings, u16(rec + meta + M_CATEGORY), end))
        return "the name is not in the strings";
    for (uint32_t i = 0; i < n; i++) {
        const uint8_t *k = rec + meta + M_KNOBS + KNOB * i;
        struct a64_knob *o = &info->knob[i];
        o->min = f32(k);
        o->max = f32(k + 4);
        o->step = f32(k + 8);
        o->def = f32(k + 12);
        o->idx = k[18];
        o->unit = k[19];
        o->flags = k[20];
        o->sync = k[21];
        if (!(o->min > -1e6f && o->max < 1e6f && o->min <= o->max) || !(o->step > 0.0f && (o->max - o->min) / o->step < 1e6f) ||
            !(o->def >= o->min && o->def <= o->max) || o->idx >= A64_KNOBS || !text(o->name, sizeof o->name, strings, u16(k + 16), end))
            return "a knob that cannot be shown";
        uint32_t options = u16(k + 22), suffix = u16(k + 24);
        if (options != 0xffffu) {                               /* names, each zero ended, then one more zero */
            uint32_t at = options;
            while (at < end && strings[at]) {
                while (at < end && strings[at])
                    at++;
                if (at < end)
                    at++;
            }
            if (at >= end)
                return "the names of the options do not end";
            o->options = (uint32_t)(strings - rec) + options;
        }
        if (suffix != 0xffffu && !text(o->suffix, sizeof o->suffix, strings, suffix, end))
            return "a suffix is not in the strings";
    }
    return 0;
}

struct a64_module *a64_load(const uint8_t *rec, uint32_t len)
{
    if (a64_check(rec, len, 0))
        return 0;
    uint32_t image = u32(rec + H_IMAGE), isize = u32(rec + H_ISIZE), memsz = u32(rec + H_MEMSZ), nrel = u32(rec + H_NREL);
    uint32_t rel = u32(rec + H_REL);
    struct a64_module *m = (struct a64_module *)__builtin_malloc(sizeof *m);
    if (!m)
        return 0;
    void *p = image_map(memsz);
    if (!p) {
        __builtin_free(m);
        return 0;
    }
    m->base = p;
    m->dry = (int)(u32(rec + H_FLAGS) & 1u);
    m->size = memsz;
    memcpy(m->base, rec + image, isize);                        /* the rest is zeros, from the system */
    for (uint32_t i = 0; i < nrel; i++) {
        uint64_t *slot = (uint64_t *)(m->base + u32(rec + rel + 4u * i));
        *slot += (uint64_t)(uintptr_t)m->base;
    }
    __builtin___clear_cache((char *)m->base, (char *)m->base + memsz);
    m->init = (void (IMAGE_ABI *)(const float *, const uint32_t *))(m->base + u32(rec + H_INIT));
    m->process = (void (IMAGE_ABI *)(float *, uint16_t, const float *, float *, const uint8_t *, const uint32_t *, void *))
        (m->base + u32(rec + H_PROCESS));
    return m;
}

void a64_init(struct a64_module *m, const float *knobs, uint32_t beat_ms)
{
    m->init(knobs, &beat_ms);
}

void a64_process(struct a64_module *m, float *io, int frames, const float *knobs, int enabled, uint32_t beat_ms)
{
    const uint8_t on = enabled ? 1 : 0;
    float dry[128];
    if (m->dry && frames > 0 && frames <= 64)
        memcpy(dry, io, (size_t)frames * 2 * sizeof *io);
    m->process(io, (uint16_t)frames, knobs, m->dry ? dry : 0, &on, &beat_ms, 0);
}

void a64_free(struct a64_module *m)
{
    if (!m)
        return;
    image_unmap(m->base, m->size);
    __builtin_free(m);
}
