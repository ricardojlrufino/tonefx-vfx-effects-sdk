# SPDX-License-Identifier: MIT
"""The packer of the matribox2pro target: record(job) -> the library entry waveod keeps (ABI 1).

The record is one entry of waveod's library (fw/library.h, fw/wv_library.h): a header with the name, category and
parameter records, strings, and the module, an ELF in the loader's form (module.py) whose first bytes are the header
of sdk/wvfx_module.c pointing at a `struct wvfx_desc`. The firmware copies the entry into its library as it is: the
metadata is made here, from the resolved manifest, the way waveod Studio's wvlib.py makes it from the descriptor.
adapter.c builds the descriptor around the portable effect.
"""
import os
import struct
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import module                                                           # noqa: E402

# enum wvfx_menu (sdk/wvfx.h) by the target's menu names
MENUS = {'DYN': 0, 'FX': 1, 'WAH': 2, 'DRV': 3, 'AMP': 4, 'CAB': 5, 'IR': 6, 'EQ': 7, 'MOD': 8, 'DLY': 9, 'RVB': 10}
NAME_LEN, CATEGORY_LEN, PARAM_LEN = 23, 11, 11
NO_STRING, P_OPTIONS, P_UNIT = 0xFFFF, 0x40, 0x80
VFX_MARK = 0x56                  # byte 19 of an entry: installed from a container (the firmware numbers these slots)
WVFX_FMT_DEGREES, FMT_PAN = 0xF1, 0x75
# the display template of a unit: with and without decimals
UNITS = {'percent': ('%.0f%%', '%.1f%%'), 'db': ('%.0f dB', '%.1f dB'), 'ms': ('%.0f ms', '%.1f ms'),
         'hz': ('%.0f Hz', '%.2f Hz'), 'khz': ('%.1f kHz', '%.2f kHz'), 's': ('%.1f s', '%.2f s')}


def _run(cmd, what):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise ValueError('%s failed:\n%s%s' % (what, r.stdout, r.stderr))


def _f(v):
    return repr(float(v)) + 'f'


def _c(text):
    return '"' + text.replace('\\', '\\\\').replace('"', '\\"') + '"'


def _decimals(p):
    values = [p[k] for k in ('min', 'max', 'step', 'default')]
    return next((n for n in (0, 1) if all(abs(v - round(v, n)) < 1e-6 for v in values)), 2)


def param_table(manifest):
    """the C text of `wparams`: the wvfx_param of every knob the target shows (knob word = position)"""
    params = manifest['params']
    word = {p['name']: p['idx'] for p in params}
    rows = []
    for p in params:
        if len(p['name']) > PARAM_LEN:
            raise ValueError('knob "%s" is longer than the %d characters this pedal shows' % (p['name'], PARAM_LEN))
        fmt, sync, options, unit = 0, 0, '0', '0'
        if p.get('switch'):
            sync = 0x20
        elif p.get('sync') in word:
            sync = 0x10 | word[p['sync']]
        if 'options' in p:
            options = _c(''.join(o + '\\0' for o in p['options']))      # "A\0B\0", the literal adds the last zero
        elif p.get('unit') == 'degrees':
            fmt = WVFX_FMT_DEGREES
        elif p.get('unit') == 'pan':
            fmt = FMT_PAN
        elif p.get('unit') in UNITS:
            unit = _c(UNITS[p['unit']][_decimals(p) > 0])
        elif p.get('suffix'):
            unit = _c('%%.%df%s' % (_decimals(p), p['suffix']))
        rows.append('    { %s, %s, %s, %s, %s, %d, 0x%02X, 0x%02X, 0, %s, %s },' % (
            _c(p['name']), _f(p['min']), _f(p['max']), _f(p['step']), _f(p['default']), p['idx'], fmt, sync, options, unit))
    return 'static const struct wvfx_param wparams[] = {\n%s\n};\n' % '\n'.join(rows)


def entry(manifest, category, elf):
    """the library entry of a module: the layout of wvlib.Library.pack()"""
    strings = bytearray()

    def text(t):
        o = len(strings)
        strings.extend(t.encode('latin-1') + b'\0')
        return o
    name, cat = text(manifest['name']), text(category)
    recs = bytearray()
    for p in manifest['params']:
        extra, f1, fmt, sync = NO_STRING, 0, 0xFF, 0
        if p.get('switch'):
            sync = 0x20
        elif p.get('sync') in {q['name'] for q in manifest['params']}:
            sync = 0x10 | next(q['idx'] for q in manifest['params'] if q['name'] == p['sync'])
        if 'options' in p:
            extra, f1 = len(strings), P_OPTIONS
            strings.extend(b''.join(o.encode('latin-1') + b'\0' for o in p['options']) + b'\0')
        elif p.get('unit') == 'degrees':
            fmt = WVFX_FMT_DEGREES
        elif p.get('unit') == 'pan':
            fmt = FMT_PAN
        elif p.get('unit') in UNITS:
            extra, f1 = text(UNITS[p['unit']][_decimals(p) > 0]), P_UNIT
        elif p.get('suffix'):
            extra, f1 = text('%%.%df%s' % (_decimals(p), p['suffix'])), P_UNIT
        recs += struct.pack('<HH4fBBBB', extra, text(p['name']), p['min'], p['max'], p['step'], p['default'], p['idx'],
                            f1, sync, fmt)
    head = bytearray(struct.pack('<IIIiBBBBHH', 0, 0, int(manifest['id'], 16), -1, len(manifest['params']), 0, 0,
                                 VFX_MARK, name, cat))
    head += recs + strings
    while len(head) % 8:
        head.append(0xFF)
    blob = head + elf
    while len(blob) % 8:
        blob.append(0xFF)
    struct.pack_into('<II', blob, 0, len(blob), len(head))
    return bytes(blob)


def elf_of(record):
    """the module inside a record"""
    return record[struct.unpack_from('<I', record, 4)[0]:]


def record(job):
    profile, manifest, d = job.profile, job.manifest, job.descriptor
    if len(manifest['name']) > NAME_LEN:
        raise ValueError('name "%s" is longer than the %d characters this pedal shows' % (manifest['name'], NAME_LEN))
    category = manifest.get('category', '')
    if len(category) > CATEGORY_LEN:
        raise ValueError('category "%s" is longer than %d characters' % (category, CATEGORY_LEN))
    menu = MENUS[profile['blocks'][job.block]['menu']]
    spec_root = os.path.dirname(os.path.dirname(os.path.abspath(__import__('vfxhost').__file__)))
    own = os.path.join(job.target_dir, 'waveod')                # waveod's SDK headers (MIT, waveod/LICENSE)
    os.makedirs(job.outdir, exist_ok=True)
    with open(os.path.join(job.outdir, 'params.h'), 'w') as f:
        f.write(param_table(manifest))
    knob_map = ''.join('%d,' % (-1 if k is None else k) for k in job.knobs)
    defines = ['-DVFX_STATE_BYTES=%d' % d['state_size'], '-DVFX_BUFFER_BYTES=%d' % job.memory['buffer_bytes'],
               '-DVFX_NPARAMS=%d' % len(job.knobs), '-DVFX_KNOB_MAP=%s' % knob_map,
               '-DVFX_HAS_DRY=%d' % bool(d['needs'] & 1), '-DVFX_HAS_BG=%d' % bool(d['needs'] & 2),
               '-DVFX_RATE_HZ=%d.0f' % profile['audio']['rate'],
               '-DVFX_ID=0x%08Xu' % int(manifest['id'], 16),
               '-DVFX_MENU=%d' % menu, '-DVFX_NAME=%s' % _c(manifest['name']), '-DVFX_CATEGORY=%s' % _c(category),
               '-DVFX_BLOCK=vfx_block', '-DWVFX_DESC=vfx_block']
    flags = profile['cpu']['flags'] + ['-I', os.path.join(spec_root, 'include'), '-I', own, '-I', job.outdir] \
        + defines + job.cflags
    sources = [*job.sources, os.path.join(job.target_dir, profile['binding']['adapter']),
               os.path.join(own, 'sdk', 'wvfx_module.c'), os.path.join(spec_root, 'runtime', 'vfx_rt.c')]
    objects = []
    for n, s in enumerate(sources):
        o = os.path.join(job.outdir, '%d.o' % n)
        _run([job.zig, 'cc', *flags, '-c', s, '-o', o], 'compile of ' + s)
        objects.append(o)
    linked = os.path.join(job.outdir, 'linked.elf')
    _run([job.zig, 'ld.lld', '-T', os.path.join(own, 'sdk', 'wvfx.ld'), '--emit-relocs', '--gc-sections', '-static',
          '-o', linked, *objects], 'link')
    with open(linked, 'rb') as f:
        data, sizes, _ = module.convert(f.read())
    return entry(manifest, category, data)
