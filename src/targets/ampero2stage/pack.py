# SPDX-License-Identifier: MIT
"""The packer of the ampero2stage target (Hotone Ampero II Stage, SHARC+ DSP): record(job) -> the record of the effect.

The effect blocks of this pedal run on its two SHARC+ cores, not on an Arm core, so Zig cannot build them. The packer
compiles with cc21k, the C compiler of Analog Devices CrossCore Embedded Studio (CCES), which is not part of this SDK:
point CCES_ROOT (the folder that holds cc21k) or CCES_CC21K (the program itself) at it, or put it on PATH.

Nothing is linked at a fixed address: no address of the firmware is known to be free, and the DSP-side loader is
not written yet. The record carries the relocatable objects (ELF), for that loader to place and relocate. Proposed
layout, all little-endian:

    'AMPX', u16 version 1, u16 number of objects, u32 offset of the metadata from the start of the record
    per object: u32 size, the object, zero padding to 4 bytes
    the metadata: u32 identifier, u8 knobs, 3 x 0, u16 name, u16 category, 24 bytes per knob, strings

    knob: u16 name, u8 index in the effect, u8 kind (0 number, 1 switch, 2 options), f32 min, max, step, default,
          u16 unit, u16 options (NUL-separated, ending in an empty string)

String fields are offsets into the strings that end the metadata. The objects must not call anything outside
themselves: the effect, this adapter and the runtime of the specification are the whole module.
"""
import json
import os
import shutil
import struct
import subprocess

MAGIC, VERSION = b'AMPX', 1
TEXT_LEN = 31
KIND_NUMBER, KIND_SWITCH, KIND_OPTIONS = 0, 1, 2


def compiler(profile, environ=None):
    """the path of cc21k, or ValueError saying how to provide it"""
    environ = os.environ if environ is None else environ
    tool = profile['cpu'].get('tool', 'cc21k')
    exe = tool + ('.exe' if os.name == 'nt' else '')
    if environ.get('CCES_CC21K'):
        if os.path.isfile(environ['CCES_CC21K']):
            return environ['CCES_CC21K']
    if environ.get('CCES_ROOT'):
        path = os.path.join(environ['CCES_ROOT'], exe)
        if os.path.isfile(path):
            return path
    found = shutil.which(tool, path=environ.get('PATH'))
    if found:
        return found
    raise ValueError('the SHARC compiler %s (Analog Devices CrossCore Embedded Studio) was not found: this pedal runs its '
                     'effects on a SHARC+ DSP, which Zig does not build for. Install CCES and set CCES_ROOT to the folder '
                     'that holds %s' % (tool, exe))


def _run(cmd, what):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise ValueError('%s failed:\n%s%s' % (what, r.stdout, r.stderr))


def elf_symbols(data):
    """ELF32 relocatable object -> (defined global names, undefined names)"""
    if data[:4] != b'\x7fELF' or data[4] != 1:
        raise ValueError('not an ELF32 object')
    end = '<' if data[5] == 1 else '>'
    shoff, = struct.unpack_from(end + 'I', data, 32)
    shentsize, shnum = struct.unpack_from(end + 'HH', data, 46)
    secs = [struct.unpack_from(end + '10I', data, shoff + shentsize * i) for i in range(shnum)]
    defined, undefined = set(), set()
    for s in secs:
        if s[1] != 2:                                   # SHT_SYMTAB
            continue
        strtab = secs[s[6]]
        for k in range(1, s[5] // 16):
            name, _value, _size, info, _other, shndx = struct.unpack_from(end + 'IIIBBH', data, s[4] + 16 * k)
            if not name:
                continue
            at = strtab[4] + name
            text = data[at:data.index(b'\0', at)].decode('latin1')
            if shndx == 0:
                undefined.add(text)
            elif info >> 4 in (1, 2):                   # global, weak
                defined.add(text)
    return defined, undefined


def _provided():
    """runtime symbols the firmware host resolves (target.json "provides"), e.g. the SHARC runtime
    helper the compiler emits for float division. The DSP firmware links the Analog Devices runtime,
    so these exist there; the host loader binds them when it loads an effect."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'target.json')
    with open(path, encoding='utf-8') as f:
        return set(json.load(f).get('provides', []))


def check_closed(objects):
    """ValueError unless every symbol an object uses is defined by one of them or provided by the host,
    and Init and Process exist"""
    defined, used = set(), set()
    for data in objects:
        d, u = elf_symbols(data)
        defined |= d
        used |= u
    base = lambda n: n[:-1] if n.endswith('.') else n       # the SHARC compilers may decorate C names
    provided = _provided()
    outside = sorted(n for n in (used - defined) if base(n) not in provided)
    if outside:
        raise ValueError('the effect calls what the module does not contain (a library?): %s' % ', '.join(outside))
    for fn in ('Init', 'Process'):                      # the SHARC compilers may decorate C names
        if not {fn, '_' + fn, fn + '.'} & defined:
            raise ValueError('the module has no %s' % fn)


def compile_objects(job):
    """-> the bytes of each relocatable object: effect sources, the adapter and the runtime"""
    cc = compiler(job.profile)
    d = job.descriptor
    spec_root = os.path.dirname(os.path.dirname(os.path.abspath(__import__('vfxhost').__file__)))
    knob_map = ''.join('%d,' % (-1 if k is None else k) for k in job.knobs)
    defines = ['-DVFX_STATE_BYTES=%d' % d['state_size'], '-DVFX_BUFFER_BYTES=%d' % job.memory['buffer_bytes'],
               '-DVFX_NPARAMS=%d' % len(job.knobs), '-DVFX_KNOB_MAP=%s' % knob_map,
               '-DVFX_RATE_HZ=%d.0f' % job.profile['audio']['rate'], '-DVFX_HAS_DRY=0']
    if job.memory.get('state') == 'large':
        defines.append('-DVFX_STATE_LARGE')
    flags = job.profile['cpu']['flags'] + ['-I', os.path.join(spec_root, 'include')] + defines + job.cflags
    sources = [*job.sources, os.path.join(job.target_dir, job.profile['binding']['adapter']),
               os.path.join(spec_root, 'runtime', 'vfx_rt.c')]
    out = []
    for n, s in enumerate(sources):
        o = os.path.join(job.outdir, '%d.doj' % n)
        _run([cc, *flags, '-c', s, '-o', o], 'compile of ' + s)
        with open(o, 'rb') as f:
            out.append(f.read())
    return out


def kind(p):
    if p.get('switch') or [o.lower() for o in p.get('options', [])] == ['off', 'on']:
        return KIND_SWITCH
    return KIND_OPTIONS if 'options' in p else KIND_NUMBER


def metadata(manifest):
    params = manifest['params']
    for what, text in ([('name', manifest['name']), ('category', manifest.get('category', ''))]
                       + [('knob', p['name']) for p in params]):
        if len(text) > TEXT_LEN:
            raise ValueError('%s "%s" is longer than %d characters' % (what, text, TEXT_LEN))
    strings, seen = bytearray(), {}

    def s(t):
        if t not in seen:
            seen[t] = len(strings)
            strings.extend(t.encode('latin1') + b'\0')
        return seen[t]
    name, category = s(manifest['name']), s(manifest.get('category', 'Effect'))
    out = bytearray(struct.pack('<IB3xHH', int(manifest['id'], 16), len(params), name, category))
    for p in params:
        options = s('\0'.join(p['options']) + '\0') if 'options' in p else 0xffff
        out += struct.pack('<HBB4fHH', s(p['name']), p['idx'], kind(p), p['min'], p['max'], p['step'], p['default'],
                           s(p.get('unit', '')), options)
    out += strings
    return bytes(out) + bytes(-len(out) % 4)


def pack(objects, manifest):
    """the record, from the objects and the resolved manifest"""
    check_closed(objects)
    body = bytearray()
    for data in objects:
        body += struct.pack('<I', len(data)) + data + bytes(-len(data) % 4)
    head = MAGIC + struct.pack('<HHI', VERSION, len(objects), 12 + len(body))
    return head + bytes(body) + metadata(manifest)


def record(job):
    return pack(compile_objects(job), job.manifest)
