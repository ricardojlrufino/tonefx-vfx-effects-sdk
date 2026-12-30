# SPDX-License-Identifier: MIT
"""The packer of the gp200 target: record(job) -> a library entry of the GP-200 family (record format, ABI 1).

Same module as the gp150 (code linked at the block's windows, the vfx1 adapter), so its linker is used; the metadata
differs: no DSP cost, the number of knobs is a whole word, and the display codes are this family's own.
"""
import importlib.util
from pathlib import Path
import struct

_spec = importlib.util.spec_from_file_location('gp200_shared_binding', Path(__file__).parent.parent / 'gp150' / 'pack.py')
_shared = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_shared)

HEADER, META = 0x34, 0x18
# the firmware's display codes (f3), read and run in the three images: (no decimals, with decimals)
_shared.DISPLAY = {'percent': (163, 30), 'db': (39, 57), 'ms': (25, 63), 'hz': (35, 34), 's': (183, 183),
                   'degrees': (164, 164), 'pan': (117, 117)}
SNAPTONE = 0x0F                             # DST and AMP: the firmware takes identifiers 0x0Fxxxxxx for captures


def entry(manifest, code, init, process, base):
    """the library entry (offsets relative to its start)"""
    params = manifest['params']
    name, category = manifest['name'], manifest.get('category') or 'Effect'
    if not name.startswith('@'):            # the mark that tells a VFX apart in the pedal's lists, as on the gp150
        name = '@' + name
    for what, text, limit in ([('name', name, _shared.NAME_LEN), ('category', category, _shared.CATEGORY_LEN)]
                              + [('knob', p['name'], _shared.PARAM_LEN) for p in params]):
        if len(text) > limit:
            raise ValueError('%s "%s" is longer than the %d characters this pedal shows' % (what, text, limit))
    params_at = HEADER + META
    strings_at = params_at + 24 * len(params)
    strings, offsets = bytearray(), {}
    for text in [name, category] + [p['name'] for p in params]:
        if text not in offsets:
            offsets[text] = strings_at + len(strings)
            strings += text.encode('latin1') + b'\0'
    names = [p['name'] for p in params]
    records = b''
    for i, p in enumerate(params):
        f2 = p.get('f2', 0)
        if p.get('sync'):                   # a synced knob names its switch, the switch names the knob back
            f2 = 0x10 | names.index(p['sync'])
        else:
            back = [n for n, q in enumerate(params) if q.get('sync') == p['name']]
            if back:
                f2 = 0x20 | back[0]
        records += struct.pack('<I4f4B', offsets[p['name']], p['min'], p['max'], p['step'], p['default'], p['idx'],
                               p.get('f1', 0xFF), f2, _shared.display(p))
    strings += bytes(-len(strings) % 4)
    code += bytes(-len(code) % 4)
    code_at = strings_at + len(strings)
    fxid = int(manifest['id'], 16)
    header = struct.pack('<5I', 0, code_at + len(code), code_at, len(code), HEADER)
    header += struct.pack('<5I', fxid, base, init, process, _shared.MAGIC) + _shared.STUB
    meta = struct.pack('<IIIiII', fxid, offsets[name], offsets[category], -1, len(params), params_at)
    return header + meta + records + bytes(strings) + code


def record(job):
    if job.block in ('drive', 'amp') and int(job.manifest['id'], 16) >> 24 == SNAPTONE:
        raise ValueError('in DST and AMP this pedal takes identifiers 0x0Fxxxxxx for SnapTone captures: use another one')
    code, init, process = _shared.link(job)
    return entry(job.manifest, code, init, process, int(job.profile['blocks'][job.block]['link']['code'][0], 16))
