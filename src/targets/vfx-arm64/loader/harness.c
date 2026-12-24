/* SPDX-License-Identifier: MIT */
/* What `vfx-sdk test` runs for the vfx-arm64 and vfx-x86_64 targets: loads a record and answers blocks. aarch64 Linux, run by
 * qemu-aarch64-static on other machines; x86-64 Linux or Windows. stdin: u32 length and the record; then, per block, u8 enabled, 15 float knobs, 128 float samples.
 * stdout: u8 status at the start (0 = loaded; else a64_check's text follows, zero ended); then 128 floats per block. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#ifdef _WIN32
#include <fcntl.h>
#endif
#include "a64load.h"

static int full(void *p, size_t n)
{
    uint8_t *b = p;
    while (n) {
        ssize_t r = read(0, b, n);
        if (r <= 0)
            return 0;
        b += r;
        n -= (size_t)r;
    }
    return 1;
}

static void put(const void *p, size_t n)
{
    const uint8_t *b = p;
    while (n) {
        ssize_t r = write(1, b, n);
        if (r <= 0)
            exit(2);
        b += r;
        n -= (size_t)r;
    }
}

int main(void)
{
#ifdef _WIN32
    _setmode(0, _O_BINARY);
    _setmode(1, _O_BINARY);
#endif
    uint32_t len;
    if (!full(&len, 4) || len > (1u << 20))
        return 1;
    uint8_t *rec = malloc(len);
    if (!rec || !full(rec, len))
        return 1;
    struct a64_info info;
    const char *why = a64_check(rec, len, &info);
    struct a64_module *m = why ? 0 : a64_load(rec, len);
    if (!m) {
        const uint8_t bad = 1;
        put(&bad, 1);
        why = why ? why : "no memory";
        put(why, strlen(why) + 1);
        return 0;
    }
    const uint8_t ok = 0;
    put(&ok, 1);
    uint8_t enabled;
    float knobs[A64_KNOBS], io[128];
    int started = 0;
    while (full(&enabled, 1) && full(knobs, sizeof knobs) && full(io, sizeof io)) {
        if (!started++)
            a64_init(m, knobs, 500);
        a64_process(m, io, 64, knobs, enabled, 500);
        put(io, sizeof io);
    }
    a64_free(m);
    return 0;
}
