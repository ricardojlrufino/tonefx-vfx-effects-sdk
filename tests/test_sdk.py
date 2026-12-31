# SPDX-License-Identifier: MIT
"""The SDK end to end: a workspace, every template built for the full targets and run in their emulators."""
import json
import os

import pytest

from tonefx_vfx import SdkError, build as builds, test as emulate, workspace


@pytest.fixture(scope='module')
def work(tmp_path_factory):
    root = tmp_path_factory.mktemp('ws')
    workspace.init(str(root))
    return workspace.Workspace.find(str(root))


def test_init_writes_the_guide(work):
    assert os.path.isfile(os.path.join(work.root, 'vfx-sdk.json'))
    assert os.path.isfile(os.path.join(work.root, 'CLAUDE.md'))


def test_templates_have_identifiers_of_their_own():
    """built straight from src/templates, without `vfx-sdk new`, they can be on a pedal together"""
    found = []
    for t in workspace.templates():
        with open(os.path.join(workspace.TEMPLATES, t, 'manifest.json'), encoding='utf-8') as f:
            found.append(int(json.load(f)['id'], 16))
    assert len(set(found)) == len(found) and all(0x7F000000 < i <= 0x7FFFFFFF for i in found)


@pytest.mark.parametrize('template', workspace.templates())
def test_template_builds_and_runs_as_on_this_computer(work, template):
    folder = workspace.new(work, 'fx-' + template, template)
    out = builds.build(folder, work.dist)
    assert out['file'] and all(t['ok'] for t in out['targets']), out
    result = emulate.test(folder)
    assert result['ok'], result


def test_new_refuses_bad_names_and_repeats(work):
    with pytest.raises(SdkError):
        workspace.new(work, '../out')
    workspace.new(work, 'twice')
    with pytest.raises(SdkError):
        workspace.new(work, 'twice')


def test_unknown_target(work):
    folder = workspace.new(work, 'elsewhere')
    with pytest.raises(SdkError):
        builds.build(folder, work.dist, ['nope'])


def test_left_out_says_which_targets_a_publication_lacks_and_why(work):
    folder = workspace.new(work, 'partial')
    path = os.path.join(folder, 'manifest.json')
    with open(path, encoding='utf-8') as f:
        manifest = json.load(f)
    manifest['targets'] = {'gp150': {}, 'gp200': {'blocks': ['nowhere']}}
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(manifest, f)
    report = builds.build(folder, work.dist)
    left = {t['target']: t['why'] for t in builds.left_out(report)}
    assert set(left) == set(builds.targets()) - {'gp150'}
    assert left['gp50'] == 'not in "targets" of manifest.json'
    assert left['gp200'] == next(t['message'] for t in report['targets'] if t['target'] == 'gp200')


def test_ids_are_provisional():
    assert all(0x7F000000 <= int(workspace.new_id(), 16) <= 0x7FFFFFFF for _ in range(50))


def test_install_restart(work, monkeypatch, capsys):
    import subprocess

    from tonefx_vfx import cli
    calls = []

    def run(args, **kw):
        calls.append(args[2:])
        return subprocess.CompletedProcess(args, 0, 'ok', '')
    monkeypatch.setattr(cli.subprocess, 'run', run)
    monkeypatch.chdir(work.root)
    os.makedirs(work.dist, exist_ok=True)
    open(os.path.join(work.dist, 'x.vfx'), 'wb').close()
    assert cli.main(['install', '--restart', '--json']) == 1 and not calls          # not confirmed
    assert cli.main(['install', '--restart', '--yes']) == 0 and calls[-1][-1] == '--restart'
    calls.clear()
    assert cli.main(['install', 'x', '--slot', '35', '--restart', '--yes']) == 0
    assert '--slot' in calls[0] and calls[1][-1] == '--restart'
    calls.clear()
    assert cli.main(['install', '--target', 'pocketmaster', '--restart', '--yes']) == 1 and not calls
    monkeypatch.setattr(cli.subprocess, 'run', lambda args, **kw: calls.append(args) or subprocess.CompletedProcess(args, 1, '', 'no'))
    assert cli.main(['install', 'x', '--slot', '35', '--restart', '--yes']) == 1 and len(calls) == 1
