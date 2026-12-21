# SPDX-License-Identifier: MIT
"""The vfx-arm64 target: the record it builds, what its loader refuses, and (with qemu-user or on an aarch64 computer) its
output against this computer's, bit for bit."""
import json
import os
import platform
import shutil

import pytest

from tonefx_vfx import SdkError, TARGETS, build as builds, test as emulate, use_spec, workspace

CAN_RUN = platform.machine() in ('aarch64', 'arm64') or shutil.which('qemu-aarch64-static') or shutil.which('qemu-aarch64')


@pytest.fixture(scope='module')
def work(tmp_path_factory):
    root = tmp_path_factory.mktemp('ws')
    workspace.init(str(root))
    return workspace.Workspace.find(str(root))


def _effect(work, name, template):
    folder = workspace.new(work, name, template)
    path = os.path.join(folder, 'manifest.json')
    with open(path, encoding='utf-8') as f:
        manifest = json.load(f)
    manifest['targets']['vfx-arm64'] = {}
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(manifest, f)
    return folder


def _record(out):
    use_spec()
    import vfxfile
    manifest, raw = builds.container(out['file'], 'vfx-arm64')
    pack = __import__('importlib.util').util.spec_from_file_location('a64pack', os.path.join(TARGETS, 'vfx-arm64', 'pack.py'))
    module = __import__('importlib.util').util.module_from_spec(pack)
    pack.loader.exec_module(module)
    return manifest, module, vfxfile.parse_container(raw)['record']


@pytest.mark.parametrize('template', ['gain', 'delay', 'tremolo', 'drive'])
def test_record_says_what_the_manifest_says(work, template):
    folder = _effect(work, 'a64-' + template, template)
    out = builds.build(folder, work.dist, ['vfx-arm64'])
    assert out['targets'][0]['ok'], out
    manifest, pack, record = _record(out)
    info = pack.parse(record)
    assert info['id'] == int(manifest['id'], 16) and info['name'] == manifest['name']
    assert [(k['name'], k['idx']) for k in info['knobs']] == [(p['name'], p['idx']) for p in manifest['params']]
    assert info['memsz'] % 16 == 0 and len(info['image']) <= info['memsz']
    assert all(r % 8 == 0 and r + 8 <= len(info['image']) for r in info['relocs'])
    assert record[0x34:0x38] == bytes.fromhex('%08x' % info['id'])[::-1], 'waveod\'s vfx.c reads the identifier at 0x34'


def test_a_buffer_costs_the_container_nothing(work):
    folder = _effect(work, 'a64-big', 'delay')
    out = builds.build(folder, work.dist, ['vfx-arm64'])
    _, pack, record = _record(out)
    info = pack.parse(record)
    assert info['memsz'] > len(info['image']) + 1000, 'the buffer is in the memory the host gives, not in the file'


@pytest.mark.skipif(not CAN_RUN, reason='needs qemu-aarch64-static, or an aarch64 computer')
@pytest.mark.parametrize('template', ['gain', 'delay', 'tremolo', 'drive'])
def test_output_is_this_computers_bit_for_bit(work, template):
    folder = _effect(work, 'a64r-' + template, template)
    result = emulate.test(folder, ['vfx-arm64'])
    assert result['ok'], result
