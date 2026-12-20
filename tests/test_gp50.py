# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import struct

import pytest
from tonefx_vfx import build as builds, test as emulate, use_spec, workspace


def effect(tmp_path, template='gain', block=None):
    work = workspace.Workspace.find(str(tmp_path))
    folder = workspace.new(work, 'gp50-' + template, template)
    path = Path(folder) / 'manifest.json'
    manifest = json.loads(path.read_text())
    manifest['targets'] = {'gp50': {'blocks': [block]} if block else {}}
    path.write_text(json.dumps(manifest))
    return folder, work


@pytest.mark.parametrize('template', ['blank', 'gain', 'delay', 'tremolo', 'drive'])
def test_templates_match_host(tmp_path, template):
    folder, _ = effect(tmp_path, template)
    result = emulate.test(folder, ['gp50'])
    assert result['ok'], result


@pytest.mark.parametrize('block', ['gate', 'pre', 'drive', 'amp', 'eq', 'mod', 'delay', 'reverb'])
def test_all_windows_and_record(tmp_path, block):
    folder, work = effect(tmp_path, block=block)
    out = builds.build(folder, work.dist, ['gp50'])
    assert out['targets'][0]['ok'], out
    use_spec()
    import transport
    import vfxfile
    manifest, container = builds.container(out['file'], 'gp50')
    raw = vfxfile.parse_container(container)['record']
    fb, ao, alen, mo, mlen, do, dlen = struct.unpack_from('<B3x6I', raw)
    profile = builds.targets()['gp50']['blocks'][block]
    assert fb == profile['index']
    assert alen <= 480 and dlen <= 496
    assert (ao | mo) % 4 == 0
    desc = transport.parse_query(struct.pack('<BBHHH', vfxfile.BLOCKS.index(block), 1, 0, 1, 0) + raw[do:do+dlen], 'gp50')
    assert desc['manifest']['name'] == manifest['name']
    co, cs, data, ds, init, process = struct.unpack_from('<6I', raw, mo)
    origin = int(profile['link']['window'][0], 16)
    assert co == 32 and ds == 0 and data == co + cs
    assert mlen == co + cs
    assert all(fn & 1 and origin <= (fn & ~1) < origin + cs for fn in (init, process))


def test_reserved_ids_refused(tmp_path):
    folder, work = effect(tmp_path)
    path = Path(folder) / 'manifest.json'
    manifest = json.loads(path.read_text())
    manifest['id'] = '0x00000001'
    path.write_text(json.dumps(manifest))
    out = builds.build(folder, work.dist, ['gp50'])
    assert not out['targets'][0]['ok'] and 'identifiers' in out['targets'][0]['message']


def test_wah_refused(tmp_path):
    folder, work = effect(tmp_path, block='wah')
    out = builds.build(folder, work.dist, ['gp50'])
    assert not out['targets'][0]['ok']


def test_state_larger_than_window_refused(tmp_path):
    folder, work = effect(tmp_path, block='gate')
    source = Path(folder) / 'effect.c'
    text = source.read_text().replace('.state_size = sizeof(struct state)', '.state_size = 4096')
    source.write_text(text)
    out = builds.build(folder, work.dist, ['gp50'])
    assert not out['targets'][0]['ok'], out


def test_cli_uses_gp50_transport_and_refuses_restart_overwrite(tmp_path, monkeypatch):
    import subprocess
    from tonefx_vfx import cli
    calls = []
    monkeypatch.setattr(cli.subprocess, 'run', lambda args, **kw: calls.append(args) or subprocess.CompletedProcess(args, 0, 'ok', ''))
    monkeypatch.chdir(tmp_path)
    assert cli.main(['install', '--target', 'gp50', '--list']) == 0
    assert calls[0][1].endswith('gp50/upload.py')
    assert calls[0][calls[0].index('--length-bytes') + 1] == '3'
    assert '--open' not in calls[0]
    calls.clear()
    assert cli.main(['install', '--target', 'gp50', '--restart', '--yes']) == 1
    assert cli.main(['install', '--target', 'gp50', '--overwrite', '--list']) == 1
    assert not calls


@pytest.mark.parametrize('slot,block,empty,size', [(2, 'mod', True, 100), (1, 'pre', True, 100),
                                                   (1, 'mod', False, 100), (1, 'mod', True, 4097)])
def test_installer_refuses_unproven_writes(monkeypatch, slot, block, empty, size):
    use_spec()
    import vfxfile
    uploader = emulate._load('gp50', 'upload')
    class Link:
        def info(self):
            return {'target': 'gp50', 'abi': 1, 'slots': [{'slot': 1, 'empty': empty, 'max_bytes': 65536}]}
        def ask(self, *args):
            pytest.fail('must refuse before a write')
    monkeypatch.setattr(vfxfile, 'select', lambda *args: ({'block': block}, bytes(size)))
    with pytest.raises(RuntimeError):
        uploader.install(Link(), {}, slot)


def test_transport_chunks_and_retry(monkeypatch):
    use_spec()
    import transport
    import upload
    uploader = emulate._load('gp50', 'upload')
    calls = []
    original_chunk = transport.CHUNK
    def ask(self, msg, cmd):
        calls.append(1)
        frames = transport.packetize(msg, 1, 3)
        assert all(len(f) <= 44 for f in frames)
        if len(calls) < 3:
            raise RuntimeError('the pedal did not acknowledge command')
        return b'ok'
    monkeypatch.setattr(upload.Link, 'ask', ask)
    assert uploader.Link(None).ask(bytes(200), 0x1003) == b'ok'
    assert len(calls) == 3 and transport.CHUNK == original_chunk


def test_installer_writes_empty_mod_slot(monkeypatch, capsys):
    use_spec()
    import transport
    import vfxfile
    uploader = emulate._load('gp50', 'upload')
    calls = []
    class Link:
        def info(self):
            return {'target': 'gp50', 'abi': 1, 'slots': [{'slot': 1, 'empty': True, 'max_bytes': 65536}]}
        def ask(self, message, cmd):
            calls.append((message, cmd))
            return struct.pack('<HH', 0, 1)
    monkeypatch.setattr(vfxfile, 'select', lambda *args: ({'block': 'mod', 'name': 'Trem'}, vfxfile.pack_container('gp50', 1, 'mod', 0x7F000001, 'Trem', bytes(36))))
    uploader.install(Link(), {}, 1)
    assert len(calls) == 1 and calls[0][1] == transport.CMD_WRITE
    assert 'power the pedal off and on' in capsys.readouterr().out
