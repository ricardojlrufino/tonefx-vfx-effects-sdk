# SPDX-License-Identifier: MIT
import json
import os
from pathlib import Path
import struct

import pytest
from tonefx_vfx import build as builds, cli, test as emulate, use_spec, workspace

TARGET = 'ampero2-stage'
pack = emulate._load(TARGET, 'pack')
compiler = pytest.mark.skipif(not os.environ.get('SELACHE'), reason='needs the selache compiler (SELACHE)')
SYNCED = [dict(name='Time', min=20, max=1000, step=1, default=400, unit='ms', sync='Sync', idx=0),
          dict(name='Sync', min=0, max=1, step=1, default=0, switch=True, options=['Off', 'On'], idx=1),
          dict(name='Wave', min=0, max=2, step=1, default=1, options=['Sine', 'Saw', 'Square'], idx=2)]


def built(tmp_path, template, **fields):
    work = workspace.Workspace.find(str(tmp_path))
    folder = workspace.new(work, 'a2-' + template, template)
    path = Path(folder) / 'manifest.json'
    path.write_text(json.dumps(dict(json.loads(path.read_text()), targets={TARGET: fields})))
    return builds.build(folder, work.dist, [TARGET])


def test_profile():
    profile = builds.targets()[TARGET]
    assert list(profile['blocks']) == [b for b in pack.BLOCKS if b != 'amp']
    assert all(v == 'build' for v in profile['firmware'][0]['proof'].values())      # 'device' only after it was heard on one
    assert TARGET in cli.NO_RESTART


def test_description():
    raw = pack.describe(dict(params=SYNCED, cost=7, category='Echo', tail=True))
    magic, size, count, zero, total = struct.unpack_from('<4sHBBI', raw)
    assert (magic, count, zero) == (b'KNB1', 3, 0)
    check = 0
    for c in raw[12:size]:
        check = (check * 31 + c) & 0xFFFFFFFF
    assert check == total and raw[size - 1] == 0
    knobs = [struct.unpack_from('<16s4f8sBBH', raw, 12 + 44 * i) for i in range(3)]
    assert [(k[0].rstrip(b'\0'), k[6], k[7]) for k in knobs] == [(b'Time', pack.TIME, 1), (b'Sync', pack.ON_OFF, 0), (b'Wave', pack.LIST, 0)]
    assert raw[knobs[2][8]:].startswith(b'Sine\0Saw\0Square\0')
    extra = raw[size:]
    assert extra[:8] == b'DSC1' + bytes([1, 7, 3, 0]) and extra[8:12] == b'Echo'
    assert extra[20:26] == bytes([3, pack.TEMPO, 0, pack.SWITCH | pack.NAMED, 0, 0])


@pytest.mark.parametrize('params, why', [
    ([], 'at least one knob'),
    ([dict(SYNCED[2], min=1)], 'start at 0'),
    ([dict(SYNCED[2], max=20, options=['a long name for an option %02d, and more' % i for i in range(21)])], 'shorten'),
])
def test_description_refuses(params, why):
    with pytest.raises(ValueError, match=why):
        pack.describe(dict(params=params, cost=1))


def test_relocations_are_what_the_linker_changes():
    at, step = pack.LINK_AT, pack.STEP

    def image(base):                    # a code word (high half first), a byte address and a short-word address in data
        sw = pack._word(base)
        return struct.pack('<HHHH', 0x063E, sw >> 16, sw & 0xFFFF, 1) + struct.pack('<II', base + 8, sw + 4)
    relocations = pack._relocations(image(at), image(at + step), [(0, 8)])
    assert relocations == [1, 4 | 0x2000 | 0x4000, 6 | 0x2000]
    assert pack.relocate(image(at), relocations, at + 0x24000) == image(at + 0x24000)
    with pytest.raises(ValueError, match='relocation'):
        pack._relocations(image(at), image(at + 2 * step), [(0, 8)])


def test_says_what_is_missing(tmp_path, monkeypatch):
    monkeypatch.delenv('SELACHE', raising=False)
    monkeypatch.delenv('SELACHE_BIN', raising=False)
    out = built(tmp_path, 'gain')
    assert not out['targets'][0]['ok'] and 'selache' in out['targets'][0]['message']


@compiler
@pytest.mark.parametrize('template', [t for t in workspace.templates() if t not in ('amp', 'ringmod')])
def test_record(tmp_path, template):
    out = built(tmp_path, template)
    assert out['targets'][0]['ok'], out
    use_spec()
    import vfxfile
    manifest, raw = builds.container(out['file'], TARGET)
    record = vfxfile.parse_container(raw)['record']
    eid, block, at, size, count, *entries = struct.unpack_from('<8I', record)
    assert (eid, pack.BLOCKS[block], at) == (int(manifest['id'], 16), manifest['block'], pack.LINK_AT)
    assert size % 4 == 0 and len(raw) <= 8704 and all(0 <= e < size // 2 for e in entries) and len(set(entries)) == 3
    words = struct.unpack_from('<%dH' % count, record, 32 + size)
    assert all(2 * (w & 0x1FFF) + 4 <= size for w in words)
    assert record[(32 + size + 2 * count + 3) & ~3:] == pack.describe(manifest)
    assert 1 <= manifest['cost'] <= 100


@compiler
def test_too_large_is_refused(tmp_path):
    out = built(tmp_path, 'ringmod')
    assert not out['targets'][0]['ok'] and '8704' in out['targets'][0]['message']
