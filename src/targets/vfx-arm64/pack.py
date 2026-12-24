# SPDX-License-Identifier: MIT
"""The packer of the vfx-arm64 target: record(job) -> the record of the effect, ABI 1.

The effect, the vfx1 adapter and the runtime are linked as one position independent aarch64 image (an ELF shared object that
has no imports: its only relocations are R_AARCH64_RELATIVE). The image is flattened here, so the host that loads it needs no
ELF: it maps `memsz` bytes, copies `image`, adds its own base to every slot of `relocs` and calls Init and Process.

    off  size
      0     4  "VA64"
      4     4  record version, 1
      8     4  length of the record
     12     4  offset of the image                      (from the start of the record)
     16     4  size of the image: what is copied, from virtual address 0
     20     4  memsz: what is mapped (image, then zeros: the state and the buffer), a multiple of 16
     24     4  Init, offset in the image
     28     4  Process, offset in the image
     32     4  number of relocations
     36     4  offset of the relocations: u32 offsets in the image of 64-bit slots that hold an offset; the host adds its base
     40     4  offset of the metadata
     44     4  cost: the share of the DSP, in percent of a block's time, 1 to 100
     48     4  flags: 1 = the effect reads the chain's input (VFX_NEEDS_DRY): the host gives it a copy of the block as it came
     52 ...    the metadata, the relocations, the image (4-aligned, the image 16-aligned)

    metadata
      0     4  identifier
      4     1  number of knobs
      5     1  block, as enum vfx_block
      6     2  0
      8     2  offset of the name, from the start of the strings
     10     2  offset of the category
     12        the knobs, 28 bytes each: f32 min, max, step, default; u16 name; u8 idx (its place in the effect's own list, and
               in the array of knobs the effect reads); u8 unit (enum vfx_unit); u8 flags (VFX_*); u8 sync_param; u16 options
               (0xffff = none); u16 suffix (0xffff = none); u16 0
      then      the strings, zero ended; options as "A\0B\0" ended by one more zero

The image runs in the process of the host, with its rights: an effect is native code.
"""
import os
import struct
import subprocess

MAGIC, VERSION = b'VA64', 1
NAME_LEN, CATEGORY_LEN, PARAM_LEN = 23, 11, 11
# the adapter puts the state and the buffer in ".sram.bss", which the linker would write out as zeros: after .bss, not loaded
FRAGMENT = 'SECTIONS { .sram.bss (NOLOAD) : { *(.sram.bss*) } }\nINSERT AFTER .bss;\n'
R_RELATIVE = 1027                                   # R_AARCH64_RELATIVE
HEAD = struct.Struct('<4s12I')
KNOB = struct.Struct('<4f H 4B 2H H')
BLOCKS = ('gate', 'pre', 'wah', 'drive', 'amp', 'eq', 'mod', 'delay', 'reverb')
UNITS = {None: 0, 'percent': 1, 'db': 2, 'ms': 3, 'hz': 4, 'degrees': 5, 'pan': 6, 'khz': 7, 's': 8}


def _run(cmd, what):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise ValueError('%s failed:\n%s' % (what, r.stderr))


def read_elf(path):
    """ELF64 shared object -> (image bytes, memsz, {symbol: address}, [slot offsets]); only what this target links"""
    with open(path, 'rb') as f:
        e = f.read()
    if e[:4] != b'\x7fELF' or e[4] != 2 or e[5] != 1:
        raise ValueError('the link did not give an ELF64 little endian file')
    phoff, shoff = struct.unpack_from('<QQ', e, 32)
    phentsize, phnum, shentsize, shnum, shstr = struct.unpack_from('<HHHHH', e, 54)
    loads = []
    for i in range(phnum):
        t, flags, off, vaddr, _, filesz, memsz, _ = struct.unpack_from('<IIQQQQQQ', e, phoff + i * phentsize)
        if t == 1:
            loads.append((off, vaddr, filesz, memsz))
    if not loads:
        raise ValueError('no loadable segment')
    size = max(v + fs for _, v, fs, _ in loads)
    memsz = max(v + m for _, v, _, m in loads)
    image = bytearray(size)
    for off, vaddr, filesz, _ in loads:
        image[vaddr:vaddr + filesz] = e[off:off + filesz]
    secs = [struct.unpack_from('<IIQQQQIIQQ', e, shoff + i * shentsize) for i in range(shnum)]
    syms, slots = {}, []
    for name, typ, flags, addr, off, sz, link, info, align, entsize in secs:
        if typ == 11:                                           # .dynsym
            strtab = secs[link][4]
            for k in range(1, sz // 24):
                n, _, _, shndx, value, _ = struct.unpack_from('<IBBHQQ', e, off + 24 * k)
                if shndx:
                    at = strtab + n
                    syms[e[at:e.index(b'\0', at)].decode()] = value
        elif typ == 4:                                          # SHT_RELA
            for k in range(sz // 24):
                r_off, r_info, addend = struct.unpack_from('<QQq', e, off + 24 * k)
                if r_info != R_RELATIVE:
                    raise ValueError('relocation type %d: the image may only hold relative relocations '
                                     '(no imported symbol, no thread local storage)' % (r_info & 0xffffffff))
                if r_off & 7 or r_off + 8 > size:
                    raise ValueError('a relocation outside the image or not aligned')
                struct.pack_into('<Q', image, r_off, addend)
                slots.append(r_off)
    return bytes(image), (memsz + 15) & ~15, syms, sorted(slots)


def link(job):
    """-> (image, memsz, init, process, slots)"""
    d = job.descriptor
    knob_map = ''.join('%d,' % (-1 if k is None else k) for k in job.knobs)
    spec_root = os.path.dirname(os.path.dirname(os.path.abspath(__import__('vfxhost').__file__)))
    defines = ['-DVFX_STATE_BYTES=%d' % d['state_size'], '-DVFX_BUFFER_BYTES=%d' % job.memory['buffer_bytes'],
               '-DVFX_NPARAMS=%d' % len(job.knobs), '-DVFX_KNOB_MAP=%s' % knob_map,
               '-DVFX_RATE_HZ=%d.0f' % job.profile['audio']['rate'], '-DVFX_HAS_DRY=%d' % (d['needs'] & 1)]
    if job.memory['state'] == 'large':
        defines.append('-DVFX_STATE_LARGE')
    flags = job.profile['cpu']['flags'] + ['-I', os.path.join(spec_root, 'include')] + defines + job.cflags
    sources = [*job.sources, os.path.join(job.target_dir, job.profile['binding']['adapter']),
               os.path.join(spec_root, 'runtime', 'vfx_rt.c')]
    objects = []
    for n, s in enumerate(sources):
        o = os.path.join(job.outdir, '%d.o' % n)
        _run([job.zig, 'cc', *flags, '-c', s, '-o', o], 'compile of ' + s)
        objects.append(o)
    so, frag = os.path.join(job.outdir, 'module.so'), os.path.join(job.outdir, 'bss.ld')
    with open(frag, 'w') as f:
        f.write(FRAGMENT)
    _run([job.zig, 'ld.lld', '-shared', '-Bsymbolic', '-z', 'norelro', '-z', 'noseparate-code', '-z', 'max-page-size=16',
          '--no-rosegment', '--gc-sections', '-T', frag, '--undefined=Init', '--undefined=Process', '-o', so, *objects], 'link')
    image, memsz, syms, slots = read_elf(so)
    if 'Init' not in syms or 'Process' not in syms:
        raise ValueError('the image has no Init or Process')
    return image, memsz, syms['Init'], syms['Process'], slots


def display_unit(p):
    return UNITS.get(p.get('unit'), 0)


def metadata(manifest, block):
    params = manifest['params']
    for what, text, limit in ([('name', manifest['name'], NAME_LEN), ('category', manifest.get('category', ''), CATEGORY_LEN)]
                              + [('knob', p['name'], PARAM_LEN) for p in params]):
        if len(text) > limit:
            raise ValueError('%s "%s" is longer than the %d characters this target takes' % (what, text, limit))
    strings, seen = bytearray(), {}

    def s(t):
        if t not in seen:
            seen[t] = len(strings)
            strings.extend(t.encode('latin1') + b'\0')
        return seen[t]
    name, category = s(manifest['name']), s(manifest.get('category', 'Effect'))
    out = bytearray(struct.pack('<IBBHHH', int(manifest['id'], 16), len(params), BLOCKS.index(block), 0, name, category))
    names = [p['name'] for p in params]
    for p in params:
        sync = names.index(p['sync']) if 'sync' in p else 0xff
        options = 0xffff
        if p.get('options'):
            options = len(strings)
            strings.extend(b''.join(o.encode('latin1') + b'\0' for o in p['options']) + b'\0')
        suffix = s(p['suffix']) if p.get('suffix') else 0xffff
        flags = (0x01 if 'sync' in p else 0) | (0x02 if p.get('switch') else 0) | (0x04 if p.get('buffer_limited') else 0)
        out += KNOB.pack(p['min'], p['max'], p['step'], p['default'], s(p['name']), p['idx'], display_unit(p), flags,
                         sync, options, suffix, 0)
    out += strings
    return bytes(out) + b'\0' * (-len(out) % 4)


def record(job):
    image, memsz, init, process, slots = link(job)
    meta = metadata(job.manifest, job.block)
    cost = max(1, min(100, int(job.manifest.get('cost', 10))))
    meta_at = HEAD.size
    rel_at = meta_at + len(meta)
    image_at = (rel_at + 4 * len(slots) + 15) & ~15
    total = image_at + len(image)
    total += -total % 4
    head = HEAD.pack(MAGIC, VERSION, total, image_at, len(image), memsz, init, process, len(slots), rel_at, meta_at, cost,
                     job.descriptor['needs'] & 1)
    out = head + meta + b''.join(struct.pack('<I', x) for x in slots)
    out += bytes(image_at - len(out)) + image
    return out + bytes(total - len(out))


def parse(rec):
    """the record -> a dict, for the tests and for `vfx-sdk info`"""
    magic, version, total, image_at, image_size, memsz, init, process, nrel, rel_at, meta_at, cost, flags = HEAD.unpack_from(rec, 0)
    if magic != MAGIC or version != VERSION or total != len(rec):
        raise ValueError('not a vfx-arm64 record')
    ident, n, block, _, name, category = struct.unpack_from('<IBBHHH', rec, meta_at)
    knobs_at = meta_at + 12
    strings = knobs_at + KNOB.size * n

    def text(off):
        return rec[strings + off:rec.index(b'\0', strings + off)].decode('latin1')
    knobs = []
    for i in range(n):
        mn, mx, st, df, nm, idx, unit, flags, sync, opt, suf, _ = KNOB.unpack_from(rec, knobs_at + KNOB.size * i)
        knobs.append(dict(name=text(nm), min=mn, max=mx, step=st, default=df, idx=idx, unit=unit, flags=flags, sync=sync,
                          options=None if opt == 0xffff else text(opt), suffix=None if suf == 0xffff else text(suf)))
    return dict(id=ident, block=BLOCKS[block], name=text(name), category=text(category), cost=cost, dry=flags & 1, knobs=knobs, init=init,
                process=process, memsz=memsz, image=rec[image_at:image_at + image_size],
                relocs=list(struct.unpack_from('<%dI' % nrel, rec, rel_at)))
