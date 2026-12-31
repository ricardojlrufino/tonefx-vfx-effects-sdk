# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import struct

import pytest
from tonefx_vfx import build as builds, test as emulate, use_spec, workspace

BLOCKS = ['gate', 'pre', 'wah', 'drive', 'amp', 'eq', 'mod', 'delay', 'reverb']


def effect(tmp_path, template='gain', block=None, **fields):
    work = workspace.Workspace.find(str(tmp_path))
    folder = workspace.new(work, 'gp200-' + template, template)
    path = Path(folder) / 'manifest.json'
    manifest = json.loads(path.read_text())
    manifest.update(fields, targets={'gp200': {'blocks': [block]} if block else {}})
    path.write_text(json.dumps(manifest))
    return folder, work


def built(folder, work):
    out = builds.build(folder, work.dist, ['gp200'])
    assert out['targets'][0]['ok'], out
    use_spec()
    import vfxfile
    manifest, container = builds.container(out['file'], 'gp200')
    return manifest, vfxfile.parse_container(container)['record']


@pytest.mark.parametrize('template', workspace.templates())
def test_templates_match_host(tmp_path, template):
    folder, _ = effect(tmp_path, template)
    result = emulate.test(folder, ['gp200'])
    assert result['ok'], result


@pytest.mark.parametrize('block', BLOCKS)
def test_every_block_runs_and_stays_in_its_windows(tmp_path, block):
    folder, work = effect(tmp_path, block=block)
    manifest, raw = built(folder, work)
    profile = builds.targets()['gp200']
    total, code_at, code_size, meta, hid, base, init, process, magic = struct.unpack_from('<9I', raw, 4)
    link = profile['blocks'][block]['link']
    assert (total, meta, magic, base) == (len(raw), 0x34, 0xFFAA55AA, int(link['code'][0], 16))
    assert code_at % 4 == 0 and code_at + code_size == total        # nothing for the loader's second copy
    assert struct.unpack_from('<iI', raw, meta + 12) == (-1, len(manifest['params']))
    emu = emulate._load('gp200', 'emulator')
    pedal = emu.Runner(raw, manifest, profile, None)
    assert pedal.says
    uc, w = pedal.pedal.uc, pedal.window
    around = [(at - 256, 256) for at in (w.code, w.iram, w.sram)] + [(w.iram + w.iram_size, 256), (w.sram + w.sram_size, 256)]
    around = [(a, n) for a, n in around if not any(lo < a + n and a < lo + size for lo, size in
                                                  ((w.code, len(raw)), (w.iram, w.iram_size), (w.sram, w.sram_size)))]
    before = [bytes(uc.mem_read(*r)) for r in around]
    x = emulate.signal(0, 44100)
    pedal.set(manifest['params'][0]['name'], manifest['params'][0]['max'])
    y = [pedal.block(x, True) for _ in range(20)][-1]
    assert max(map(abs, y)) > max(map(abs, x))
    assert [bytes(uc.mem_read(*r)) for r in around] == before


def test_windows_do_not_overlap():
    spans = []
    for name, b in builds.targets()['gp200']['blocks'].items():
        link, memory = b['link'], b['memory']
        spans += [(int(link['code'][0], 16), link['code'][1], name), (int(link['fast'], 16), memory['fast'], name),
                  (int(link['large'], 16), memory['large'], name)]
    spans = sorted(s for s in spans if s[1])
    assert all(a[0] + a[1] <= b[0] for a, b in zip(spans, spans[1:])), spans


def test_snaptone_identifiers_refused_in_dst_and_amp(tmp_path):
    folder, work = effect(tmp_path, block='drive', id='0x0F020901')
    out = builds.build(folder, work.dist, ['gp200'])
    assert not out['targets'][0]['ok'] and 'SnapTone' in out['targets'][0]['message']


def test_snaptone_identifiers_accepted_elsewhere(tmp_path):
    folder, work = effect(tmp_path, block='mod', id='0x0F020901')
    assert built(folder, work)[0]['id'].upper() == '0X0F020901'
