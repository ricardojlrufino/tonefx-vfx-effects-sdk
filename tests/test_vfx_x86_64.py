# SPDX-License-Identifier: MIT
"""The vfx-x86_64 target: its output against this computer's, bit for bit, loaded by the reference loader on Linux and,
with wine, by the Windows build of the same loader."""
import json
import os
import platform
import shutil

import pytest

from tonefx_vfx import build as builds, test as emulate, workspace

X86 = platform.machine().lower() in ('x86_64', 'amd64')


@pytest.fixture(scope='module')
def work(tmp_path_factory):
    root = tmp_path_factory.mktemp('ws')
    workspace.init(str(root))
    return workspace.Workspace.find(str(root))


@pytest.fixture(scope='module')
def wine_prefix(tmp_path_factory):
    """a 64-bit prefix of its own: the user's default one may be 32-bit"""
    return str(tmp_path_factory.mktemp('wine') / 'prefix')


def _effect(work, name, template):
    folder = workspace.new(work, name, template)
    path = os.path.join(folder, 'manifest.json')
    with open(path, encoding='utf-8') as f:
        manifest = json.load(f)
    manifest['targets']['vfx-x86_64'] = {}
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(manifest, f)
    return folder


@pytest.mark.parametrize('template', ['gain', 'delay', 'tremolo', 'drive'])
def test_builds(work, template):
    out = builds.build(_effect(work, 'x86-' + template, template), work.dist, ['vfx-x86_64'])
    assert out['targets'][0]['ok'], out


@pytest.mark.skipif(not X86, reason='needs an x86-64 computer')
@pytest.mark.parametrize('system', ['native', pytest.param('wine', marks=pytest.mark.skipif(
    not shutil.which('wine'), reason='needs wine'))])
@pytest.mark.parametrize('template', ['gain', 'delay', 'tremolo', 'drive'])
def test_output_is_this_computers_bit_for_bit(work, template, system, monkeypatch, request):
    if system == 'wine':
        monkeypatch.setenv('VFX_WINE', '1')
        monkeypatch.setenv('WINEPREFIX', request.getfixturevalue('wine_prefix'))
        monkeypatch.setenv('WINEARCH', 'win64')
        monkeypatch.setenv('WINEDEBUG', '-all')
    result = emulate.test(_effect(work, 'x86r-%s-%s' % (system, template), template), ['vfx-x86_64'])
    assert result['ok'], result
