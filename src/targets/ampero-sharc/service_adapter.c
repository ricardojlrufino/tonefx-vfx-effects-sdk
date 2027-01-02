/* SPDX-License-Identifier: MIT */
/* Adapter between the module ABI of the Ampero II Stage and an effect built by the Dubshift service (dubshift.py). It does what
 * adapter.c does, with the values that adapter.c gets as definitions in a table, which the packer fills: this file is compiled once,
 * into service_adapter.json (python dubshift.py, with $SELACHE), and who builds an effect needs no compiler.
 *
 * The module takes (arena, args); the arena starts with 256 bytes of its own and must be zero before init.
 *
 * The service puts a deadline in every loop it cannot bound: after about 247000 cycles in one call (3/4 of a block) the call ends and a word
 * at the end of the module's data, `guard`, is set. From then on the module would do nothing and WASTE that time in every block, for its own
 * pedal to notice. So this adapter clears the word after each call, passes the sound for REST blocks and tries again. */
#define FRAMES 32
#define SHOWN  12                       /* knobs on the pedal */
#define MAXP   16
#define REST   64                       /* 46 ms */
#define UNSET  0x5AFE0000u

struct args { float *io; const float *p, *dp; void *ext; unsigned int now; float spb; unsigned int first; };
typedef void (*entry)(void *arena, const struct args *a);
struct sync { int at, on, hz; float top; };            /* at: the knob, -1 = none; on: its switch */
struct table {
    unsigned int mark, init, process, guard, arena, buffer, n;
    float lo[SHOWN], hi[SHOWN], def[SHOWN];
    struct sync sync[2];
};
/* volatile: the values exist only after the packer */
static const volatile struct table mod = { 0x41584656u, UNSET, UNSET, UNSET, 1, 1, 1, { 1.0f }, { 1.0f }, { 1.0f }, { { 1, 1, 1, 1.0f }, { 1, 1, 1, 1.0f } } };

struct host { void *(*alloc)(unsigned int); void (*release)(void *); const void *config; };
struct inst { void *arena, *buffer; unsigned int now, first, rest; float p[MAXP], dp[MAXP]; };

static void (*host_release)(void *) = (void (*)(void *))1;      /* not zero: the image must have no cleared data */

/* 1 = the last call went past its deadline */
static int late(void)
{
    volatile unsigned int *guard = (volatile unsigned int *)mod.guard;
    unsigned int was = *guard;
    *guard = 0;
    return was != 0;
}

int slot_create(void **out, const void *arg)
{
    const struct host *h = arg;
    struct inst *s;
    struct args a;
    float quiet[2 * FRAMES];
    unsigned int i, n = mod.n, words = mod.arena >> 2;
    host_release = h->release;
    s = h->alloc(sizeof *s);
    if (!s) return 0;
    s->arena = h->alloc(mod.arena);
    s->buffer = mod.buffer ? h->alloc(mod.buffer) : 0;
    if (!s->arena || (mod.buffer && !s->buffer)) goto refuse;
    for (i = 0; i < words; i++) ((volatile unsigned int *)s->arena)[i] = 0;
    for (i = 0; i < MAXP; i++) s->p[i] = s->dp[i] = 0.0f;
    for (i = 0; i < n; i++) s->p[i] = mod.def[i];
    for (i = 0; i < 2 * FRAMES; i++) quiet[i] = 0.0f;
    s->p[n] = 1.0f;                     /* after the knobs: on, ms per beat, bytes of the buffer */
    s->p[n + 1] = 500.0f;
    s->p[n + 2] = (float)(int)mod.buffer;
    s->now = 0;
    s->first = 1;
    s->rest = 0;
    a.io = quiet; a.p = s->p; a.dp = s->dp; a.ext = s->buffer; a.now = 0; a.spb = 22050.0f; a.first = 1;
    ((entry)mod.init)(s->arena, &a);
    if (late()) goto refuse;
    *out = s;
    return 1;
refuse:
    if (s->buffer) host_release(s->buffer);
    if (s->arena) host_release(s->arena);
    host_release(s);
    return 0;
}

void vfx_destroy(void *instance)
{
    struct inst *s = instance;
    if (s->buffer) host_release(s->buffer);
    host_release(s->arena);
    host_release(s);
}

/* with the switch on, the screen sends the index of the note (0 = 1/1, 1/2, 1/2D, 1/2T, 1/4 ... 10 = 1/16), in twelfths of a beat here */
static const unsigned char note12[16] = { 48, 24, 36, 16, 12, 18, 8, 6, 9, 4, 3, 3, 3, 3, 3, 3 };

/* desc: [0] 32 interleaved stereo frames, in place; [4] the knobs, in their own units; [5] low half: on or off;
 * [6] -> milliseconds per beat */
void vfx_process(void *instance, void *const *desc)
{
    struct inst *s = instance;
    const float *panel = desc[4];
    int i, n = mod.n, beat = desc[6] ? *(const int *)desc[6] : 500;
    struct args a;
    if (s->rest) { s->rest--; s->now += FRAMES; return; }
    if (beat < 100 || beat > 3000) beat = 500;
    for (i = 0; i < n; i++) {
        float lo = mod.lo[i], hi = mod.hi[i], v = panel[i];
        if (!(v >= lo)) v = lo;
        if (v > hi) v = hi;
        s->p[i] = v;
    }
    for (i = 0; i < 2; i++) {
        int at = mod.sync[i].at;
        if (at >= 0 && panel[mod.sync[i].on] >= 0.5f) {
            float top = mod.sync[i].top, v = (float)(note12[(int)panel[at] & 15] * beat) * (1.0f / 12.0f);
            if (mod.sync[i].hz) v = 1000.0f / v;            /* one cycle per note */
            while (v > top) v *= 0.5f;                      /* past the knob's range: half keeps the rhythm */
            s->p[at] = v;
        }
    }
    s->p[n] = ((unsigned int)desc[5] & 0xffffu) ? 1.0f : 0.0f;      /* the module is still called while the block is off */
    s->p[n + 1] = (float)beat;
    a.io = desc[0]; a.p = s->p; a.dp = s->dp; a.ext = s->buffer; a.now = s->now; a.spb = (float)beat * 44.1f; a.first = s->first;
    s->now += FRAMES;
    s->first = 0;
    ((entry)mod.process)(s->arena, &a);
    if (late()) s->rest = REST;
}
