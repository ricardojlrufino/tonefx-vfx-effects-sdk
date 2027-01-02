# SPDX-License-Identifier: MIT
"""The packer of the ampero2-stage target: record(job) -> the record of the effect, ABI 1, little-endian:

    u32 identifier, u32 block, u32 address the image was linked at, u32 image size, u32 relocations,
    u32 create, u32 destroy, u32 process (16-bit words from the start of the image)
    the image as it sits in memory: SHARC+ VISA code and its data
    u16 per relocation: bits 0-12 the 16-bit word; bit 13 a data word (else an instruction, high half first); bit 14 a byte address
    the knobs: "KNB1" (names, ranges, display) and "DSC1" (category, cost, tail, and each knob's unit and flags for command 0x1001)

The two DSP cores run the same record, each from a window of its own, so the image is linked at two addresses and the differences are its
relocations.

Two compilers serve, and the record has the same form from either:
    CCES      CrossCore Embedded Studio, Analog Devices' own (commercial): smaller and faster code. Used when it is installed: $CCES, the usual folders or the PATH
    selache   https://github.com/js216/selache (GPL-3.0; its run-time library is MIT), a checkout in $SELACHE built with `cargo build --release`
CCES is never needed: without it, or when it fails (an expired licence), a warning is printed and selache compiles.
With neither installed, the effect is built by the web service of the Dubshift SDK (dubshift.py): a warning says that the source is sent.
A compiler that is there and fails never leads to the service.
$AMPERO2_COMPILER, "cces", "selache" or "dubshift", takes only that one.
"""
import glob
import importlib.util
import os
import re
import shutil
import struct
import subprocess
import sys

CPU = 'ADSP-21573'
BLOCKS = ('gate', 'pre', 'wah', 'drive', 'amp', 'eq', 'mod', 'delay', 'reverb')
LINK_AT, STEP, WINDOW = 0x80C10000, 0x21000, 0x4000
ENTRIES = ('slot_create', 'vfx_destroy', 'vfx_process')
UNITS = (None, 'percent', 'db', 'ms', 'hz', 'degrees', 'pan', 'khz', 's')
SHOWN = {'percent': '', 'db': ' dB', 'ms': ' ms', 'hz': ' Hz', 'degrees': ' deg', 'pan': '', 'khz': ' kHz', 's': ' s', None: ''}
NUMBER, LIST, ON_OFF, TIME = range(4)
SWITCH, TEMPO, BUFFER, TAIL, NAMED = 0x02, 0x01, 0x04, 0x08, 0x80
MAX_DESCRIPTION = 768
# the load: the pedal's own meter gives 27.2 % to a module measured at 52825 cycles a block; 1.25 cycles per instruction
CYCLES_PER_PERCENT, CYCLES_PER_INSTRUCTION = 52825 / 27.2, 1.25
RUNTIME = {'fdiv': 'support/fdiv.c', 'div32': 'support/div32.c', 'mod32': 'support/div32.c', 'sel_copy_up': 'string/copy.c',
           'sel_copy_down': 'string/copy.c', 'memset': 'string/memset.c', 'memcpy': 'string/memcpy.c', 'memmove': 'string/memmove.c'}
LINKER = '''ARCHITECTURE(%s)
$OBJECTS = $COMMAND_LINE_OBJECTS;
MEMORY { m { TYPE(BW RAM) START(0x%08x) END(0x%08x) WIDTH(8) } }
PROCESSOR p0 {
  OUTPUT($COMMAND_LINE_OUTPUT_FILE)
  ENTRY(slot_create)
  KEEP(slot_create, vfx_destroy, vfx_process)
  SECTIONS {
    code SW { INPUT_SECTION_ALIGN(2) INPUT_SECTIONS($OBJECTS(seg_l1_block0_swco seg_swco seg_swco_* seg_auto_swco.*)) } > m
    data BW { INPUT_SECTION_ALIGN(4) INPUT_SECTIONS($OBJECTS(seg_dmda seg_auto_data.* seg_auto_zero.*)) } > m
  }
}
'''


CCES_CPU = 'ADSP-SC589'                         # what the effects already heard on this pedal were compiled for
CCES_LINKER = '''ARCHITECTURE(%s)
$OBJECTS = $COMMAND_LINE_OBJECTS;
$LIBRARIES = libcc.dlb, libc.dlb, libdsp.dlb;
MEMORY { m { TYPE(BW RAM) START(0x%08x) END(0x%08x) WIDTH(8) } }
PROCESSOR p0 {
  KEEP(slot_create., vfx_destroy., vfx_process.)
  OUTPUT($COMMAND_LINE_OUTPUT_FILE)
  SECTIONS {
    code SW { INPUT_SECTIONS($OBJECTS(seg_swco) $LIBRARIES(seg_swco seg_int_code_sw seg_int_code)) } > m
    data BW { ___l2_uncached_start = .; ___l2_uncached_end = .;
              INPUT_SECTIONS($OBJECTS(seg_dmda) $LIBRARIES(seg_dmda seg_int_data)) } > m
  }
}
'''


class ToolFailed(ValueError):
    """a compiler or linker ended with an error"""


def _run(cwd, command, check=True, env=None):
    r = subprocess.run(command, cwd=cwd, capture_output=True, text=True, errors='replace', env=env)
    if r.returncode and check:
        raise ToolFailed('%s failed:\n%s' % (os.path.basename(command[0]), (r.stdout + r.stderr)[-3000:]))
    return r


_said = sys.__dict__.setdefault('_ampero2_said', set())        # this file is loaded again for every effect


def _warn(text):
    """once per run, to stderr: --json keeps stdout"""
    if text not in _said:
        _said.add(text)
        print('warning: ampero2-stage: ' + text, file=sys.stderr, flush=True)


class Selache:
    name = 'selache'

    def __init__(self):
        self.root = os.environ.get('SELACHE', '')
        self.bin = os.environ.get('SELACHE_BIN') or os.path.join(self.root, 'target', 'release')
        if not self.root or not shutil.which('selcc', path=self.bin):
            raise ValueError('selache was not found: clone https://github.com/js216/selache, run `cargo build --release` there and set '
                             'SELACHE to the folder')

    def run(self, cwd, tool, *args, check=True):
        # calls instead of inlined copies: a slot is small. An earlier setting by the person wins
        env = dict(os.environ, SELCC_NO=os.environ.get('SELCC_NO', 'inline_calls'))
        return _run(cwd, [shutil.which(tool, path=self.bin), *args], check, env)

    def compile(self, cwd, source, out, *flags):
        self.run(cwd, 'selcc', '-proc', CPU, '-char-size-8', *flags, '-I', os.path.join(self.root, 'libsel', 'include'), '-c', '-o', out, source)
        return out

    def link(self, cwd, objects, base):
        with open(os.path.join(cwd, 'slot.ldf'), 'w') as f:
            f.write(LINKER % (CPU, base, base + WINDOW - 1))
        self.run(cwd, 'seld', '-proc', CPU, '-T', 'slot.ldf', '-o', 'slot.dxe', *objects)

    def entries(self, cwd, symbols):
        return {n: symbols[n] for n in ENTRIES}

    def library(self, cwd, objects):
        return _runtime(self, cwd, objects)


def find_cces():
    """the folder of cc21k, or None: $CCES, then the usual places (the newest version), then the PATH"""
    def version(path):
        return [int(n) for n in re.findall(r'\d+', os.path.basename(path))]
    asked = os.environ.get('CCES')
    places = [asked] if asked else sorted(glob.glob(r'C:\analog\cces\*') + glob.glob('/opt/analog/cces/*'), key=version, reverse=True)
    for folder in places:
        if shutil.which('cc21k', path=folder):
            return folder
    found = None if asked else shutil.which('cc21k')
    return os.path.dirname(found) if found else None


class Cces:
    name = 'CCES'
    levels = ('-O', '-Os')                      # for speed; for size only when that does not fit
    level = levels[0]

    def __init__(self):
        self.root = find_cces()
        if not self.root:
            asked = os.environ.get('CCES')
            raise ValueError('CCES was not found' + (' in CCES=%s' % asked if asked else ''))

    def run(self, cwd, tool, *args):
        path = shutil.which(tool, path=self.root)
        if not path:
            raise ToolFailed('%s has no %s' % (self.root, tool))
        return _run(cwd, [path, *args])

    def compile(self, cwd, source, out, *flags):
        # the definitions go in a file: some hold commas. Without -no-fp-associative it reorders sums, and the output is not this computer's
        defines = [f[2:] for f in flags if f.startswith('-DVFX_')]
        wrapper = os.path.join(cwd, out[:-4] + '_in.c')
        with open(wrapper, 'w', encoding='utf-8') as f:
            f.write(''.join('#define %s %s\n' % tuple(d.split('=', 1)) for d in defines)
                    + '#include "%s"\n' % os.path.abspath(source).replace('\\', '/'))
        self.run(cwd, 'cc21k', *self.common(), self.level, '-no-fp-associative', '-c99', *[f for f in flags if not f.startswith('-DVFX_')],
                 '-I', os.path.dirname(os.path.abspath(source)), '-c', wrapper, '-o', out)
        return out

    def common(self):
        return ['-proc', CCES_CPU, '-si-revision', 'any', '-char-size-8']

    def link(self, cwd, objects, base):
        with open(os.path.join(cwd, 'slot.ldf'), 'w') as f:
            f.write(CCES_LINKER % (CCES_CPU, base, base + WINDOW - 1))
        self.run(cwd, 'cc21k', *self.common(), *objects, '-T', 'slot.ldf', '-o', 'slot.dxe')

    def entries(self, cwd, symbols):
        text = self.run(cwd, 'elfsyms', 'slot.dxe').stdout
        found = {n: re.search(r'(?m)^\s*%s\.\s*=\s*(0x[0-9A-Fa-f]+);' % n, text) for n in ENTRIES}
        if not all(found.values()):
            raise ToolFailed('elfsyms does not list %s' % ', '.join(n for n, m in found.items() if not m))
        return {n: int(m.group(1), 16) for n, m in found.items()}

    def library(self, cwd, objects):
        return []                               # its linker takes them from its own libraries


class Dubshift:
    """no compiler here: the web service of the Dubshift SDK"""
    name = 'the Dubshift service'

    def __init__(self):
        spec = importlib.util.spec_from_file_location('vfx_ampero2_dubshift', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'dubshift.py'))
        self.service = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.service)
        self.cycles = None

    def build(self, job):
        source = self.service.translate(job)
        with open(os.path.join(job.outdir, 'dubshift.c'), 'w', encoding='utf-8') as f:
            f.write(source)
        _warn('the source of the effect is sent to https://dubshift.dev, which keeps it for 90 days (AMPERO2_COMPILER=selache or cces never '
              'sends it). A build takes a minute or two')
        module = self.service.read_sfx(self.service.submit(source))
        self.cycles = module['cost'] + self.service.ADAPTER_CYCLES
        return self.service.link(_Here, module, job)

    def cost(self):
        percent = self.cycles / CYCLES_PER_PERCENT
        if percent > 100:
            raise ValueError('about %d %% of a DSP core: too heavy for this pedal' % percent)
        return max(1, int(percent + 0.999))


def compilers():
    """the ones to try, in order; what is missing is said"""
    wanted = os.environ.get('AMPERO2_COMPILER', '').lower()
    kinds = {'cces': Cces, 'selache': Selache, 'dubshift': Dubshift}
    if wanted and wanted not in kinds:
        raise ValueError('AMPERO2_COMPILER is "cces", "selache" or "dubshift", not "%s"' % wanted)
    if wanted:
        return [kinds[wanted]()]
    out, missing = [], []
    for kind in (Cces, Selache):
        try:
            out.append(kind())
        except ValueError as e:
            missing.append(str(e))
    if not out:
        if os.environ.get('SELACHE') or os.environ.get('CCES'):         # asked for a compiler of this computer: nothing is sent
            raise ValueError('this pedal needs a SHARC+ compiler. ' + '. '.join(missing))
        _warn('CCES and selache were not found: building with the Dubshift service')
        return [Dubshift()]
    if not isinstance(out[0], Cces):
        _warn(missing[0] + ': compiling with selache, whose code is larger')
    return out


class _Here:
    """what dubshift.py needs of this file, which is loaded by path and is not in sys.modules"""
    LINK_AT, WINDOW, ENTRIES = LINK_AT, WINDOW, ENTRIES

    @staticmethod
    def _word(b):
        return _word(b)


def _word(b):                                   # short-word address of a byte address
    return 0x800000 + (b - 0x80A00000) // 2


def _link(tool, work, objects, base):
    """-> (the image as it sits in memory, [code ranges in bytes], {entry: short-word address})"""
    tool.link(work, objects, base)
    with open(os.path.join(work, 'slot.dxe'), 'rb') as f:
        e = f.read()
    shoff, = struct.unpack_from('<I', e, 32)
    size, count, shstr = struct.unpack_from('<3H', e, 46)
    secs = [struct.unpack_from('<10I', e, shoff + i * size) for i in range(count)]

    def text(table, at):
        at += secs[table][4]
        return e[at:e.index(b'\0', at)].decode()
    image, code, syms = bytearray(), [], {}
    for s in secs:
        if s[1] == 2:
            for o in range(s[4], s[4] + s[5], 16):
                name, value = struct.unpack_from('<II', e, o)
                syms[text(s[6], name).rstrip('.')] = value
        if not (s[2] & 2 and s[5]):
            continue
        at, data = s[3], e[s[4]:s[4] + s[5]] if s[1] == 1 else bytes(s[5])
        if text(shstr, s[0]) == 'code':         # code: short-word addresses, 16-bit parcels high byte first in the file
            at = 0x80A00000 + (at - 0x800000) * 2
            data = b''.join(data[i:i + 2][::-1] for i in range(0, len(data), 2))
            code.append((at - base, at - base + len(data)))
        end = at - base + len(data)
        if at < base or end > WINDOW:
            raise ValueError('section %s is outside the window' % text(shstr, s[0]))
        image.extend(bytes(max(0, end - len(image))))
        image[at - base:end] = data
    image.extend(bytes(-len(image) % 4))
    return bytes(image), code, tool.entries(work, syms)


def _relocations(a, b, code):
    """the two links of one image -> the relocations; a difference the loader could not redo is an error"""
    ha, hb = (struct.unpack('<%dH' % (len(x) // 2), x) for x in (a, b))
    if len(ha) != len(hb):
        raise ValueError('the image changes size with its address')
    kinds, out, i = {STEP // 2: 0, STEP: 0x4000}, [], 0
    while i < len(ha):
        if ha[i] == hb[i]:
            i += 1
            continue
        if any(x <= 2 * i < y for x, y in code):
            hi, lo, kind = i, i + 1, 0
        else:
            hi, lo, kind = i + 1, i, 0x2000
        moved = ((hb[hi] << 16 | hb[lo]) - (ha[hi] << 16 | ha[lo])) & 0xFFFFFFFF
        if moved not in kinds or i > 0x1FFF or (kind and i % 2):
            raise ValueError('a relocation the loader cannot do, at byte %d' % (2 * i))
        out.append(i | kind | kinds[moved])
        i += 2
    return out


def relocate(image, relocations, base):
    """what the loader does with an image linked at LINK_AT, for a window at `base`"""
    h = list(struct.unpack('<%dH' % (len(image) // 2), image))
    for r in relocations:
        at, data = r & 0x1FFF, 1 if r & 0x2000 else 0
        d = base - LINK_AT if r & 0x4000 else (base - LINK_AT) // 2
        v = ((h[at + data] << 16 | h[at + 1 - data]) + d) & 0xFFFFFFFF
        h[at + data], h[at + 1 - data] = v >> 16, v & 0xFFFF
    return struct.pack('<%dH' % len(h), *h)


def _objects(sel, job):
    spec = os.path.dirname(os.path.dirname(os.path.abspath(__import__('vfxhost').__file__)))
    params, source = job.manifest['params'], [p['name'] for p in job.descriptor['params']]
    flags = ['-I', os.path.join(spec, 'include'), '-DVFX_BUFFER_GRANTED=%d' % job.memory['buffer_bytes'],
             '-DVFX_KNOB_MAP=%s' % ','.join([str(-1 if k is None else _order(params, k)) for k in job.knobs] + ['-1'])]
    timed = [(i, p) for i, p in enumerate(params) if 'sync' in p]
    if len(timed) > 2 or len({p['sync'] for _, p in timed}) != len(timed):
        raise ValueError('this pedal takes two knobs tied to the tempo, each with a switch of its own')
    for n, (i, p) in enumerate(timed, 1):
        if p.get('unit') not in ('ms', 'hz'):
            raise ValueError('knob "%s": only times in ms and rates in Hz follow the tempo on this pedal' % p['name'])
        flags += ['-DVFX_SYNC_%d=%d' % (n, i), '-DVFX_SYNC_%d_SWITCH=%d' % (n, [q['name'] for q in params].index(p['sync'])),
                  '-DVFX_SYNC_%d_KNOB=%d' % (n, source.index(p['name'])), '-DVFX_SYNC_%d_HZ=%d' % (n, p['unit'] == 'hz')]
    files = [*job.sources, os.path.join(job.target_dir, job.profile['binding']['adapter'])]
    return [sel.compile(job.outdir, s, '%d.doj' % n, *flags, *job.cflags) for n, s in enumerate(files)]


def _order(params, idx):
    """the pedal shows the knobs without gaps: a position of the manifest -> the place in the list"""
    return [p['idx'] for p in params].index(idx)


def _runtime(sel, work, objects):
    """the helpers the compiler calls and nothing defines yet, from selache's run-time library"""
    extra = []
    while True:
        with open(os.path.join(work, 'slot.ldf'), 'w') as f:
            f.write(LINKER % (CPU, LINK_AT, LINK_AT + 0xFFFF))
        r = sel.run(work, 'seld', '-proc', CPU, '-T', 'slot.ldf', '-o', 'try.dxe', *objects, *extra, check=False)
        names = {m.strip('`.').lstrip('_') for m in re.findall(r'unresolved symbol: (\S+)', r.stdout + r.stderr)}
        if not names:
            if r.returncode:
                raise ValueError('link failed:\n' + (r.stdout + r.stderr)[-2000:])
            return extra
        new = {RUNTIME[n] for n in names if n in RUNTIME}
        new = sorted(s for s in new if os.path.basename(s)[:-2] + '.doj' not in extra)
        if not new:
            raise ValueError('the effect calls %s, which this pedal does not have' % ', '.join(sorted(names)))
        for s in new:
            extra.append(sel.compile(work, os.path.join(sel.root, 'libsel', 'src', s), os.path.basename(s)[:-2] + '.doj'))


# ---------------------------------------------------------------- the knobs

def describe(manifest):
    """the manifest -> "KNB1" and "DSC1" """
    params = manifest['params']
    if not params:
        raise ValueError('this pedal needs an effect with at least one knob')
    names = [p['name'] for p in params]
    switches = {p['sync'] for p in params if 'sync' in p}
    texts, table, flags = b'', b'', b''
    first = 12 + 44 * len(params)
    for p in params:
        kind = link = at = 0
        options, f = p.get('options'), 0
        plain = [o.lower() for o in options or []] == ['off', 'on']
        unit = p.get('suffix') and ' ' + p['suffix'] or SHOWN[p.get('unit')]
        if 'sync' in p:
            kind, link, f = TIME, names.index(p['sync']), f | TEMPO
        elif (p['min'], p['max'], p['step']) == (0, 1, 1) and (plain or not options or p['name'] in switches):
            kind, f = ON_OFF, f | (NAMED if plain else 0)
        elif options:
            if p['min'] or p['step'] != 1:
                raise ValueError('knob "%s": on this pedal options start at 0, in steps of 1' % p['name'])
            kind, at = LIST, first + len(texts)
            texts += b''.join(o.encode('latin1') + b'\0' for o in options)
        for key, bit in (('switch', SWITCH), ('buffer_limited', BUFFER), ('tail_switch', TAIL)):
            f |= bit if p.get(key) else 0
        table += struct.pack('<16s4f8sBBH', p['name'].encode('latin1'), p['min'], p['max'], p['default'], p['step'],
                             unit.encode('latin1')[:7], kind, link, at)
        flags += bytes([UNITS.index(p.get('unit')), f])
    body = table + texts + b'\0'
    body += bytes(-len(body) % 4)
    total = 0
    for c in body:
        total = (total * 31 + c) & 0xFFFFFFFF
    out = struct.pack('<4sHBBI', b'KNB1', 12 + len(body), len(params), 0, total) + body
    out += struct.pack('<4s4B12s', b'DSC1', int(bool(manifest.get('tail'))), manifest['cost'], len(params), 0,
                       manifest.get('category', '').encode('latin1')) + flags
    if len(out) > MAX_DESCRIPTION:
        raise ValueError('names and options take %d bytes, the pedal %d: shorten the options' % (len(out), MAX_DESCRIPTION))
    return out + bytes(-len(out) % 4)


# ---------------------------------------------------------------- the cost

MEASURE = '''
int slot_create(void **out, const void *arg); void vfx_process(void *p, void *const *desc);
#pragma section("seg_l2_bss")
static unsigned long long heap[%(words)d];
static unsigned at; static float audio[64], knob[25] = { %(knobs)s };
static void *take(unsigned int n) { void *p = (char *)heap + at; at += (n + 7) & ~7u; return p; }
static void give(void *p) { (void)p; }
int main(void)
{
    struct { void *(*a)(unsigned int); void (*r)(void *); const void *c; } h = { take, give, 0 };
    void *p, *desc[16]; int i, b;
    if (!slot_create(&p, &h)) return 1;
    for (i = 0; i < 16; i++) desc[i] = 0;
    desc[0] = audio; desc[4] = knob; desc[5] = (void *)1;
    for (b = 0; b < BLOCKS; b++) { for (i = 0; i < 64; i++) audio[i] = 0.01f * (float)((i * 7 + b) & 31); vfx_process(p, desc); }
    return 0;
}
'''


def estimate_cost(sel, job, objects):
    """instructions per block in selache's simulator, at the defaults and with every knob at its top -> 1..100 %. An estimate: the load was
    never measured on the pedal"""
    work, worst = job.outdir, 0
    d = job.descriptor
    words = (d['state_size'] + job.memory['buffer_bytes']) // 8 + 64
    source = os.path.join(sel.root, 'libsel')
    if words * 8 > 900000:
        raise ValueError('"cost": "auto" cannot measure an effect this large: give the cost in the manifest')
    parts = []
    for s in ('support/bss.c', 'support/exit.c', 'support/errno.c', 'string/copy.c', *sorted(set(RUNTIME.values()) - {'string/copy.c'})):
        parts.append(sel.compile(work, os.path.join(source, 'src', s), 'm_' + os.path.basename(s)[:-2] + '.doj'))
    for s in ('runtime', 'startup'):
        sel.run(work, 'selas', '-proc', CPU, '-o', 'm_%s_s.doj' % s, os.path.join(source, 'src', 'support', s + '.s'))
        parts.append('m_%s_s.doj' % s)
    for key in ('default', 'max'):
        runs = []
        with open(os.path.join(work, 'measure.c'), 'w') as f:
            f.write(MEASURE % {'words': words, 'knobs': ', '.join('%.9gf' % p[key] if '.' in '%.9g' % p[key] or 'e' in '%.9g' % p[key] else '%.1ff' % p[key]
                                                                  for p in job.manifest['params'])})
        for blocks in (20, 60):
            sel.compile(work, 'measure.c', 'measure.doj', '-DBLOCKS=%d' % blocks)
            sel.run(work, 'seld', '-proc', CPU, '-T', os.path.join(source, 'link.ldf'), '-o', 'measure.dxe', 'measure.doj', *objects, *parts)
            r = sel.run(work, 'selsim', '-stats', '-max', '400000000', 'measure.dxe', check=False)
            m = re.search(r'(\d+) instructions', r.stderr)
            if r.returncode or not m:
                raise ValueError('the cost could not be measured (selsim: %s)' % r.stderr[-300:])
            runs.append(int(m.group(1)))
        worst = max(worst, (runs[1] - runs[0]) / 40)
    percent = worst * CYCLES_PER_INSTRUCTION / CYCLES_PER_PERCENT
    if percent > 100:
        raise ValueError('about %d %% of a DSP core: too heavy for this pedal' % percent)
    return max(1, int(percent + 0.999))


def _compiled(tool, job):
    """-> (image, relocations, {entry: short-word address})"""
    if isinstance(tool, Dubshift):
        return tool.build(job)
    if isinstance(tool, Cces):
        tool.level = tool.levels[0]
        try:
            out = linked(tool, job.outdir, _objects(tool, job))
            if _fits(job, *out):
                return out
        except (ToolFailed, ValueError):
            pass                                # the other level says what is wrong
        tool.level = tool.levels[1]
    return linked(tool, job.outdir, _objects(tool, job))


def _fits(job, image, relocations, entries):
    import vfxfile
    m = job.manifest
    record = _record(dict(m, cost=m.get('cost', 1)), image, relocations, entries)
    raw = vfxfile.pack_container(job.profile['id'], job.profile['abi'], m['block'], vfxfile.fxid(m['id']), m['name'], record)
    return len(raw) <= job.profile['container']['max_bytes']


def linked(tool, work, objects):
    """the same, from objects"""
    objects += tool.library(work, objects)
    image, code, entries = _link(tool, work, objects, LINK_AT)
    other, _, _ = _link(tool, work, objects, LINK_AT + STEP)
    relocations = _relocations(image, other, code)
    check = LINK_AT + 9 * WINDOW                # a third address: the relocations must give exactly what the linker gives
    if relocate(image, relocations, check) != _link(tool, work, objects, check)[0]:
        raise ValueError('the relocated image differs from the linked one')
    return image, relocations, entries


def _cost(job):
    """measured with selache's simulator, on selache's code whichever compiler made the record: CCES's is faster, so it errs on the safe side"""
    try:
        sel = Selache()
    except ValueError:
        raise ValueError('"cost": "auto" is measured with selache, which was not found: give the cost in the manifest, 1 to 100 (% of a DSP core)')
    return estimate_cost(sel, job, _objects(sel, job))


def record(job):
    m, tools = job.manifest, compilers()
    for n, tool in enumerate(tools):
        try:
            image, relocations, entries = _compiled(tool, job)
            break
        except ToolFailed as e:
            if n + 1 == len(tools):
                raise
            _warn('%s failed, compiling with %s instead: %s' % (tool.name, tools[n + 1].name, ' '.join(str(e).split())[:400]))
    if 'cost' not in m:
        m['cost'] = tool.cost() if isinstance(tool, Dubshift) else _cost(job)
    for i, p in enumerate(m['params']):         # no gaps in the positions: what the screen and command 0x1001 show
        p['idx'] = i
    return _record(m, image, relocations, entries)


def _record(m, image, relocations, entries):
    head = struct.pack('<8I', int(m['id'], 16), BLOCKS.index(m['block']), LINK_AT,
                       len(image), len(relocations), *[entries[n] - _word(LINK_AT) for n in ENTRIES])
    out = head + image + struct.pack('<%dH' % len(relocations), *relocations)
    return out + bytes(-len(out) % 4) + describe(m)

