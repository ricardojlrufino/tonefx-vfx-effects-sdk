# SPDX-License-Identifier: MIT
"""Builds an effect with the web service of the Dubshift SDK (https://github.com/dubshift-firmware/dubshift-sdk), for who has no SHARC+
compiler. THE SOURCE OF THE EFFECT IS SENT to https://dubshift.dev, which keeps it for 90 days.

    translate(job)   the VFX source -> one file with the service's API (fx.h), the whole effect as one module
    submit(source)   -> the .sfx of the Ampero II Stomp, whose DSP is the one of the Stage
    link(sfx, job)   service_adapter.json + the module -> (image, relocations, entries), what pack.py makes of its own links

The layout of the module's code and arguments was read from what the service returns; it is not documented. What is not recognised is refused.

    python dubshift.py            compiles service_adapter.c again into service_adapter.json; needs $SELACHE
"""
import importlib.util
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
SERVICE = 'https://dubshift.dev/api/fxbuild'
WAIT = 600                              # seconds for a build; one takes about a minute
SHOWN, MAXP = 12, 16
MODEST, LARGEST = 0x30000, 0x40000      # buffer the service accepts: for both its pedals, for the Stomp
MAX_SOURCE = 512 << 10                  # a limit of ours: the small effects a slot holds are far below it
MAX_STATE = 16384 - 256 - 64
DEADLINE = 0x3C6FE                      # cycles, as the service compiles it
ADAPTER_CYCLES = 1200                   # per block, a generous estimate of service_adapter.c
MARK = struct.pack('<2I', 0x41584656, 0x5AFE0000)


class Refused(ValueError):
    """the effect cannot go through the service"""


# ---------------------------------------------------------------- the source

STUBS = {
    'stdint.h': '#pragma once\n#define UINT32_MAX 0xffffffffu\n#define INT32_MAX 0x7fffffff\n#define INT32_MIN (-0x7fffffff - 1)\n'
                '#define UINT16_MAX 0xffff\n#define INT16_MAX 0x7fff\n#define INT16_MIN (-0x8000)\n#define UINT8_MAX 0xff\n#define INT8_MAX 0x7f\n'
                '#define INT8_MIN (-0x80)\n#define UINT32_C(x) x##u\n#define INT32_C(x) x\n',
    'stddef.h': '#pragma once\n#define NULL ((void *)0)\n#define offsetof(t, m) __builtin_offsetof(t, m)\ntypedef unsigned long size_t;\n',
    'stdbool.h': '#pragma once\n#define bool _Bool\n#define true 1\n#define false 0\n',
    'string.h': '''#pragma once
#include <stddef.h>
static inline void *memset(void *d, int v, size_t n) { uint8_t *p = d; for (size_t i = 0; i < n; i++) p[i] = (uint8_t)v; return d; }
static inline void *memcpy(void *d, const void *s, size_t n) { uint8_t *p = d; const uint8_t *q = s; for (size_t i = 0; i < n; i++) p[i] = q[i]; return d; }
static inline void *memmove(void *d, const void *s, size_t n)
{
    uint8_t *p = d; const uint8_t *q = s;
    if (p < q) for (size_t i = 0; i < n; i++) p[i] = q[i]; else for (size_t i = n; i > 0; i--) p[i - 1] = q[i - 1];
    return d;
}
''',
}
KEEP = set('''auto break case char const continue default do double else enum extern float for goto if inline int long register restrict return
short signed sizeof static struct switch typedef union unsigned void volatile while _Bool _Static_assert _Generic _Alignas _Alignof
int8_t uint8_t int16_t uint16_t int32_t uint32_t int64_t uint64_t intptr_t uintptr_t'''.split())
TYPES = set('char double float int long short signed unsigned void const volatile struct union enum _Bool'.split()) | {k for k in KEEP if k.endswith('_t')}
typedefs = set()                        # of the effect being translated
TOKEN = re.compile(r'''(?P<space>\s+)|(?P<string>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|(?P<number>\.?\d(?:[eEpP][+-]|[\w.])*)|(?P<word>[A-Za-z_]\w*)
|(?P<op>\.\.\.|<<=|>>=|->|\+\+|--|<<|>>|<=|>=|==|!=|&&|\|\||[-+*/%&|^]=|[-+*/%&|^~!<>=?:;,.(){}\[\]])''', re.X)
OPEN, CLOSE = {'(': ')', '[': ']', '{': '}'}, {')': '(', ']': '[', '}': '{'}


def tokens(text):
    """C after the preprocessor -> its tokens, without spaces"""
    out, at = [], 0
    while at < len(text):
        m = TOKEN.match(text, at)
        if not m:
            raise Refused('the service takes no "%s" in the source' % text[at:at + 20].split('\n')[0])
        if m.lastgroup != 'space':
            out.append(m.group())
        at = m.end()
    return out


def _word(t):
    return bool(re.match(r'[A-Za-z_]', t))


def _match(t, i):
    """the partner of the bracket at i"""
    step, same, other = (1, OPEN, CLOSE) if t[i] in OPEN else (-1, CLOSE, OPEN)
    depth = 0
    while 0 <= i < len(t):
        depth += (t[i] in same) - (t[i] in other)
        if not depth:
            return i
        i += step
    raise Refused('unbalanced brackets in the source')


def _postfix_start(t, end):
    """the first token of the postfix expression that ends at `end`: s->a[i], f(x), (x)"""
    i = end
    while t[i] in ('++', '--'):
        i -= 1
    while True:
        if t[i] in (')', ']'):
            i = _match(t, i)
            if t[i] == '[' or (i and ((_word(t[i - 1]) and t[i - 1] not in KEEP) or t[i - 1] in (')', ']'))) and not _is_cast(t, i - 1):
                i -= 1
                continue
        if i and t[i - 1] in ('.', '->'):
            i -= 2
            continue
        return i


def _is_type(word):
    return word in TYPES or word in typedefs


def _is_cast(t, end):
    """is the ")" at `end` the end of a cast (or of a sizeof, which then is no operand of its own)?"""
    return t[end] == ')' and _is_type(t[_match(t, end) + 1])


def _ends_operand(t, i):
    """a sign after this token is between two operands"""
    if t[i] == ')':
        at = _match(t, i)
        return not _is_cast(t, i) or at > 0 and t[at - 1] == 'sizeof'
    return t[i] in (']', '++', '--') or bool(re.match(r'\.?\d|["\']', t[i])) or _word(t[i]) and t[i] not in ('return', 'case', 'else', 'do', 'sizeof')


def _unary_start(t, end):
    """the signs and casts before an operand belong to it; a "-" after an operand is a subtraction"""
    i = _postfix_start(t, end)
    while i:
        p = t[i - 1]
        if p in ('!', '~', 'sizeof', '++', '--'):
            i -= 1
        elif p in ('-', '+', '*', '&') and (i == 1 or not _ends_operand(t, i - 2)):
            i -= 1
        elif p == ')' and _is_cast(t, i - 1):
            i = _match(t, i - 1)
        else:
            return i
    return i


def _left(t, op):
    """where the left operand of the "/" at `op` starts: a * b / c divides the whole product"""
    i = _unary_start(t, op - 1)
    while i and t[i - 1] in ('*', '/', '%'):
        i = _unary_start(t, i - 2)
    return i


def _right(t, op):
    """the token after the right operand: signs, casts and one postfix expression"""
    i = op + 1
    while t[i] in ('-', '+', '!', '~', '*', '&', '++', '--') or t[i] == '(' and _is_type(t[i + 1]):
        i = _match(t, i) + 1 if t[i] == '(' else i + 1
    if t[i] == 'sizeof':
        return _match(t, i + 1) + 1 if t[i + 1] == '(' else i + 2
    i = _match(t, i) + 1 if t[i] == '(' else i + 1
    while i < len(t) and t[i] in ('(', '[', '.', '->', '++', '--'):
        i = _match(t, i) + 1 if t[i] in OPEN else i + (1 if t[i] in ('++', '--') else 2)
    return i


def _number(part):
    return all(re.match(r'\.?\d', x) or x in ('-', '+', '*', '/', '(', ')', 'float') for x in part)


def divisions(t):
    """a / b -> VFX_DIV(a, b): the DSP has no exact divide, and the service wants its own for float. Constants stay: the compiler
    works them out. Applied to one function body"""
    t, done = list(t), 0
    while True:
        at = next((i for i in range(done, len(t)) if t[i] in ('/', '/=')), None)
        if at is None:
            return t
        if t[at] == '/=':
            start, end, depth = _unary_start(t, at - 1), at + 1, 0
            if any(x in ('++', '--') or x == '(' and i and _word(t[start + i - 1]) for i, x in enumerate(t[start:at])):
                raise Refused('write "a /= b" without a call or "++" on its left: %s' % ' '.join(t[start:at + 2]))
            while depth or t[end] not in (';', ',', ')'):
                depth += (t[end] in OPEN) - (t[end] in CLOSE)
                end += 1
            left = t[start:at]
            t[start:end] = [*left, '=', 'VFX_DIV', '(', *left, ',', '(', *t[at + 1:end], ')', ')']
            done = start
            continue
        start, end = _left(t, at), _right(t, at)
        left, right = t[start:at], t[at + 1:end]
        if _number(left) and _number(right):
            done = at + 1
            continue
        t[start:end] = ['VFX_DIV', '(', *left, ',', *right, ')']
        done = start


def _top(t):
    """the tokens -> the definitions and declarations of the file"""
    out, start, i = [], 0, 0
    while i < len(t):
        if t[i] in OPEN:
            body = t[i] == '{' and i > start and t[i - 1] == ')'
            i = _match(t, i)
            if body:
                out.append((True, t[start:i + 1]))
                start = i + 1
        elif t[i] == ';':
            if i > start:
                out.append((False, t[start:i + 1]))
            start = i + 1
        i += 1
    if start < len(t):
        raise Refused('the source ends inside a declaration')
    return out


def _preprocessed(job):
    spec = os.path.dirname(os.path.dirname(os.path.abspath(__import__('vfxhost').__file__)))
    stubs = os.path.join(job.outdir, 'stubs')
    os.makedirs(stubs, exist_ok=True)
    for name, text in STUBS.items():
        with open(os.path.join(stubs, name), 'w') as f:
            f.write(text)
    whole = os.path.join(job.outdir, 'whole.c')
    with open(whole, 'w', encoding='utf-8') as f:
        f.write(''.join('#include "%s"\n' % os.path.abspath(s).replace('\\', '/') for s in job.sources))
    r = subprocess.run([job.zig, 'cc', '-E', '-P', '-std=c11', '-nostdinc', '-I', stubs, '-I', os.path.join(spec, 'include'), *job.cflags, whole],
                       capture_output=True, text=True, errors='replace')
    if r.returncode:
        raise ValueError('the source could not be preprocessed:\n' + r.stderr[-2000:])
    return r.stdout


def _f(v):
    text = '%.9g' % v
    return text + ('f' if '.' in text or 'e' in text else '.0f')


def buffer_declared(descriptor, granted):
    """the buffer the service tests the effect with. The pedal may give more, and says so"""
    least = descriptor['buffer_min'] or descriptor['buffer_size']
    if not granted:
        return 0
    if granted <= MODEST or least <= MODEST:
        return min(granted, MODEST) & ~7 if descriptor['buffer_min'] else granted
    if least <= LARGEST:
        return min(granted, LARGEST)
    raise Refused('the effect needs a buffer of %d bytes, the service tests up to %d (buffer_min may help)' % (least, LARGEST))


def translate(job):
    """-> the source to send. All names of the effect get a prefix, so that none meets one of the service's"""
    d, params = job.descriptor, job.manifest['params']
    if d['state_size'] > MAX_STATE:
        raise Refused('the state takes %d bytes, the service %d: move part of it to the buffer' % (d['state_size'], MAX_STATE))
    found, kept = None, []
    top = _top(tokens(_preprocessed(job)))
    typedefs.clear()
    typedefs.update(t[-2] for function, t in top if t[0] == 'typedef' and _word(t[-2]))
    for function, t in top:
        if not function and t[:4] == ['const', 'struct', 'vfx_effect', 'vfx_plugin'] and t[4] == '=':
            found = {t[i + 1]: t[i + 3] for i in range(len(t) - 4) if t[i] == '.' and t[i + 2] == '=' and t[i + 4] in (',', '}')}
        elif t[0] != 'extern':
            kept.append((function, t))
    if not found or not _word(found.get('init', '')) or not _word(found.get('process', '')):
        raise Refused('the service needs VFX_EFFECT with .init and .process as plain function names')
    # the knob table serves the descriptor only, and has addresses, which a module may not
    used = [x for function, t in kept for x in (t if function or 'vfx_param' not in t else [])]
    kept = [(f, t) for f, t in kept if f or not ('vfx_param' in t and '=' in t and t[t.index('vfx_param') + 1] not in used)]

    def own(x):
        return 'v_' + x if _word(x) and x not in KEEP and x != 'VFX_DIV' and not x.startswith('__') else x
    body = []
    for function, t in kept:
        if function:
            at = t.index('{')
            t = t[:at] + divisions(t[at:])
        body.append(' '.join(map(own, t)))
    if '__attribute__' in ' '.join(body):
        raise Refused('the service takes no __attribute__')
    text = re.sub(r'([;{}]) (?=\S)', r'\1\n', '\n'.join(body))
    n, size = len(params), buffer_declared(d, job.memory['buffer_bytes'])
    place = {k: p for k, p in zip((p['idx'] for p in params), range(n))}
    knobs = ['FX_P(c, %d)' % place[k] if k is not None else _f(p['default']) for k, p in zip(job.knobs, d['params'])]
    rows = ['P(K%d, "K%d", FX_U_NONE, %s, %s, %s, FX_LIN)' % (i, i, *map(_f, _range(job, p))) for i, p in enumerate(params)]
    rows += ['P(K_ON, "On", FX_U_NONE, 0.0f, 1.0f, 1.0f, FX_BOOL)', 'P(K_BEAT, "Beat", FX_U_MS, 100.0f, 3000.0f, 500.0f, FX_INT)',
             'P(K_ROOM, "Room", FX_U_NONE, 0.0f, 1.0f, 0.0f, FX_LIN)']
    return SOURCE % dict(text=text, rows=' \\\n    '.join(rows), names=', '.join(['K%d' % i for i in range(n)] + ['K_ON', 'K_BEAT', 'K_ROOM']),
                         size=size, words=(d['state_size'] + 3) // 4 or 1, count=len(knobs) or 1,
                         knobs='\n    '.join('k[%d] = %s;' % x for x in enumerate(knobs)), init=found['init'], process=found['process'])


SOURCE = '''/* made by the VFX SDK from a VFX effect */
#define FX_FLAGS (FXF_STEREO_IN | FXF_STEREO_OUT)
#include "fx.h"
#define VFX_DIV(a, b) _Generic((a) / (b), float: fx_div((float)(a), (float)(b)), default: (a) / (b))

%(text)s

enum { %(names)s };
#define PARAMS(P) \\
    %(rows)s
typedef struct { void *bad; uint32_t state[%(words)d]; } vfx_st;

static void vfx_knobs(fx_ctx *c, float *k)
{
    %(knobs)s
}
static void vfxeffect_init(fx_ctx *c)
{
    vfx_st *s = FX_ST(vfx_st, c);
    struct v_vfx_env e;
    float k[%(count)d];
    vfx_knobs(c, k);
    e.v_api = 1u; e.v_rate = 44100.0f; e.v_max_frames = 32;
    /* the pedal says how much it gave; 0..1 = what is declared below */
    e.v_buffer_bytes = FX_P(c, K_ROOM) > 1.0f ? (uint32_t)(int32_t)FX_P(c, K_ROOM) : %(size)du;
    s->bad = v_%(init)s(s->state, c->ext, &e, k) ? c->st : 0;
}
static void vfxeffect_proc(fx_ctx *c)
{
    vfx_st *s = FX_ST(vfx_st, c);
    struct v_vfx_io io;
    float k[%(count)d], b[64];
    if (s->bad) return;
    vfx_knobs(c, k);
    io.v_io = b; io.v_dry = 0; io.v_knobs = k;
    io.v_beat_ms = (uint32_t)(int32_t)FX_P(c, K_BEAT);
    io.v_enabled = FX_P(c, K_ON) > 0.5f;
    for (int at = 0; at < c->n; at += 32) {
        int n = c->n - at < 32 ? c->n - at : 32;
        /* a sample that is not finite becomes 0: the service tests with them, and refuses an effect that turns one into an index */
        for (int i = 0; i < n; i++) { b[2 * i] = fx_finite(FX_L(c)[at + i]); b[2 * i + 1] = FX_R(c) ? fx_finite(FX_R(c)[at + i]) : b[2 * i]; }
        io.v_frames = (uint16_t)n;
        v_%(process)s(s->state, &io);
        for (int i = 0; i < n; i++) { FX_L(c)[at + i] = b[2 * i]; if (FX_R(c)) FX_R(c)[at + i] = b[2 * i + 1]; }
    }
}
FX_MODULE_INIT(vfxeffect, "VFX", "VFX", FX_CAT_FX, 1, "VFX", PARAMS, vfx_st, %(size)d)
'''


def _range(job, p):
    """(min, max, default) of a knob"""
    return p['min'], p['max'], p['default']


# ---------------------------------------------------------------- the service

def _call(url, data=None):
    req = urllib.request.Request(url, data=data, headers={'Content-Type': 'text/plain; charset=utf-8', 'User-Agent': 'vfx-sdk'})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
        except (urllib.error.URLError, OSError) as e:
            if attempt == 3:
                raise ValueError('the Dubshift service did not answer: %s' % e)
            time.sleep(2 + 3 * attempt)                     # the same source is the same job there: asking again is harmless


def _json(code, body):
    try:
        out = json.loads(body)
    except ValueError:
        out = None
    if not isinstance(out, dict):
        raise ValueError('the Dubshift service answered %d, without a report' % code)
    return out


def submit(source, wait=WAIT):
    """-> the Stomp's .sfx. The service tests the effect with any value of every knob and loud input, and may refuse it"""
    if len(source) > MAX_SOURCE:
        raise Refused('%d KB of source once the macros are expanded: too much for the service, mostly tables made by macros' % (len(source) >> 10))
    code, body = _call(SERVICE, source.encode())
    job = _json(code, body)
    if code == 400:
        raise Refused('the Dubshift service refuses the source: ' + '; '.join(map(str, job.get('problems', []))))
    if code not in (200, 202) or not re.fullmatch(r'\w{1,64}', str(job.get('id', ''))):
        raise ValueError('the Dubshift service: %s' % job.get('error', code))
    ident, end = job['id'], time.time() + wait
    while job.get('status') != 'done':
        if time.time() > end:
            raise ValueError('the Dubshift service is still at it (%s): build again later, it goes on from there' % job.get('status'))
        time.sleep(3)
        job = _json(*_call('%s/%s' % (SERVICE, ident)))
    report = job.get('report') or {}
    mine = (report.get('targets') or {}).get('stomp') or {}
    if not mine.get('ok'):
        bad = [s for s in report.get('steps', []) if s.get('ok') is False]
        raise Refused('the Dubshift service did not build it: %s\n%s' % (mine.get('why', ''), '\n'.join(
            '%s:\n%s' % (s.get('step'), '\n'.join(str(s.get('log', '')).strip().splitlines()[-25:])) for s in bad)))
    code, blob = _call('%s/%s/stomp.sfx' % (SERVICE, ident))
    if code != 200 or __import__('hashlib').sha256(blob).hexdigest() != mine.get('sha256'):
        raise ValueError('the .sfx of the Dubshift service does not match its report')
    return blob


# ---------------------------------------------------------------- the module

def read_sfx(d):
    """the Stomp's .sfx -> its parts. Relocations: section, what it points to (1 data, 2 code), width, place"""
    if len(d) < 64 or d[:4] != b'SFX1':
        raise ValueError('not a .sfx')
    _, abi, arch, kind, _, _, _, _, np, nr, code, data, arena, ext, cost, init, ctl, process, crc, _ = struct.unpack_from('<IHBBIHBBHHIIIIIIIII8s', d)
    if (abi, arch, kind) != (1, 1, 0):
        raise ValueError('not an effect for the Stomp, ABI 1: arch %d, kind %d, ABI %d' % (arch, kind, abi))
    at = 64 + 32 * np + 8
    if zlib.crc32(d[:52] + d[56:]) != crc or len(d) != at + code + data + 13 + 6 * nr:
        raise ValueError('a damaged .sfx')
    code_at, data_at, _, form = struct.unpack_from('<IIIB', d, at + code + data)
    if form != 2:
        raise ValueError('code of an unknown form (%d)' % form)
    relocations = []
    for i in range(nr):
        section, to, zero, width, place = struct.unpack_from('<4BH', d, at + code + data + 13 + 6 * i)
        if (section, width) not in ((0, 0x18), (1, 0x20)) or to not in (1, 2) or zero:
            raise ValueError('an unknown relocation')
        relocations.append((section, to, place))
    return dict(code=d[at:at + code], data=d[at + code:at + code + data], code_at=code_at, data_at=data_at, relocations=relocations,
                arena=arena, ext=ext, cost=cost, init=init, process=process, params=np)


def patient_init(m):
    """the code, without the deadline (service_adapter.c) in the function that creates the effect: clearing a large buffer takes longer than
    that, and no block of audio waits for it. The deadline of the audio stays"""
    code = bytearray(m['code'])
    begin, end = (2 * (h << 16 | l) - m['code_at'] for h, l in (struct.unpack_from('<2H', code, m[k] + 2) for k in ('init', 'process')))
    if not 0 <= begin < end <= min(m['init'], m['process']):        # both entries start by loading the address of their function
        raise ValueError('the module does not start as expected: the service has changed')
    moved = {2 * place + 2 for section, _, place in m['relocations'] if not section}
    for at in range(begin, end - 3, 2):
        if at not in moved and struct.unpack_from('<2H', code, at) == (DEADLINE >> 16, DEADLINE & 0xFFFF):
            struct.pack_into('<2H', code, at, 0x7FFF, 0xFFFF)
    return bytes(code)


def _adapter():
    with open(os.path.join(HERE, 'service_adapter.json'), encoding='utf-8') as f:
        return json.load(f)


def _syncs(job):
    """the knobs that follow the tempo, as adapter.c gets them from pack.py"""
    params = job.manifest['params']
    timed = [(i, p) for i, p in enumerate(params) if 'sync' in p]
    if len(timed) > 2 or len({p['sync'] for _, p in timed}) != len(timed):
        raise ValueError('this pedal takes two knobs tied to the tempo, each with a switch of its own')
    source, out = {p['name']: p for p in job.descriptor['params']}, []
    for i, p in timed:
        if p.get('unit') not in ('ms', 'hz'):
            raise ValueError('knob "%s": only times in ms and rates in Hz follow the tempo on this pedal' % p['name'])
        out.append((i, [q['name'] for q in params].index(p['sync']), int(p['unit'] == 'hz'), source[p['name']]['max']))
    return out + [(-1, 0, 0, 1.0)] * (2 - len(out))


def link(pack, m, job):
    """-> (image linked at pack.LINK_AT, relocations, entries), in the form of pack._compiled"""
    a, params = _adapter(), job.manifest['params']
    if m['params'] != len(params) + 3:
        raise ValueError('the module has %d knobs, not %d' % (m['params'], len(params) + 3))
    image, relocations = bytearray.fromhex(a['image']), list(a['relocations'])
    image += bytes(-len(image) % 8)
    code = len(image)
    image += patient_init(m) + bytes(-len(m['code']) % 8)
    data = len(image)
    image += m['data'] + bytes(-len(m['data']) % 4)
    if len(image) > pack.WINDOW:
        raise ValueError('%d bytes of code and data, the pedal takes %d' % (len(image), pack.WINDOW))
    code_word = pack._word(pack.LINK_AT + code)
    for section, to, place in m['relocations']:
        # in code the value is the last two parcels of a 48-bit instruction, high first; in data a little-endian word
        at, hi, lo = (code // 2 + place + 1, 0, 1) if section == 0 else ((data + 4 * place) // 2, 1, 0)
        h = list(struct.unpack_from('<2H', image, 2 * at))
        v = h[hi] << 16 | h[lo]
        first, size, new = (m['data_at'], len(m['data']), pack.LINK_AT + data) if to == 1 else (m['code_at'] // 2, len(m['code']) // 2, code_word)
        top = v & 0xFF000000 if section == 0 and to == 2 else 0         # a jump holds 24 bits of address, the rest is the instruction
        if not first <= v - top <= first + size:
            raise ValueError('a relocation that points outside the module')
        v += new - first
        h[hi], h[lo] = v >> 16, v & 0xFFFF
        struct.pack_into('<2H', image, 2 * at, *h)
        relocations.append(at | (0x2000 if section else 0) | (0x4000 if to == 1 else 0))
    # the guard of service_adapter.c: the last of five words, which the code reads and writes
    guard = data + len(m['data']) - 4
    known = sum(1 for r in relocations if not r & 0x2000 and r & 0x4000 and 2 * (r & 0x1FFF) >= code
                and (lambda h: h[0] << 16 | h[1])(struct.unpack_from('<2H', image, 2 * (r & 0x1FFF))) == pack.LINK_AT + guard)
    if len(m['data']) % 4 or struct.unpack_from('<5I', image, guard - 16) != (1, 1, 1, 0, 0) or known < 2:
        raise ValueError('the module does not end as expected: the service has changed')
    table = bytes(image).index(MARK)
    entries = [code_word + x // 2 for x in (m['init'], m['process'])]
    ranges = [_range(job, p) for p in params]
    source = {p['name']: p for p in job.descriptor['params']}         # init gets the effect's own defaults, as from adapter.c
    ranges = [(lo, hi, source[p['name']]['default'] if p['name'] in source else v) for p, (lo, hi, v) in zip(params, ranges)]
    columns = [v for k in range(3) for v in [float(r[k]) for r in ranges] + [0.0] * (SHOWN - len(params))]
    struct.pack_into('<7I%df' % (3 * SHOWN), image, table, 1, *entries, pack.LINK_AT + guard, (m['arena'] + 7) & ~7, job.memory['buffer_bytes'], len(params), *columns)
    for i, s in enumerate(_syncs(job)):
        struct.pack_into('<3if', image, table + 28 + 12 * SHOWN + 16 * i, *s)
    relocations += [(table + 4) // 2 | 0x2000, (table + 8) // 2 | 0x2000, (table + 12) // 2 | 0x6000]
    places = [r & 0x1FFF for r in relocations]
    if len(set(places)) != len(places) or max(places) * 2 + 4 > len(image):
        raise ValueError('relocations that overlap')
    return bytes(image), sorted(relocations, key=lambda r: r & 0x1FFF), dict(zip(pack.ENTRIES, (pack._word(pack.LINK_AT) + e for e in a['entries'])))


def _pack():
    spec = importlib.util.spec_from_file_location('vfx_ampero2_pack', os.path.join(HERE, 'pack.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def compiled_adapter(pack):
    """service_adapter.c -> what service_adapter.json holds"""
    tool = pack.Selache()
    with tempfile.TemporaryDirectory() as work:
        objects = [tool.compile(work, os.path.join(HERE, 'service_adapter.c'), 'adapter.doj')]
        image, relocations, entries = pack.linked(tool, work, objects)
    if image.count(MARK) != 1:
        raise ValueError('the table of service_adapter.c was not found')
    return dict(image=image.hex(), relocations=relocations, entries=[entries[n] - pack._word(pack.LINK_AT) for n in pack.ENTRIES], source=source_sum())


def source_sum():
    with open(os.path.join(HERE, 'service_adapter.c'), 'rb') as f:
        return zlib.crc32(f.read().replace(b'\r\n', b'\n'))


if __name__ == '__main__':
    with open(os.path.join(HERE, 'service_adapter.json'), 'w', encoding='utf-8') as out:
        json.dump(compiled_adapter(_pack()), out)
        out.write('\n')
    sys.exit(0)
