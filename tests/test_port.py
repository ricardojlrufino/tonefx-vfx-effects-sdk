# SPDX-License-Identifier: MIT
"""download -> add a target -> pack of a port, with the marketplace's public reads answered from memory."""
import json
import urllib.parse

import pytest

from tonefx_vfx import SdkError, build as builds, marketplace, package, port, workspace as ws


@pytest.fixture
def shop(tmp_path, monkeypatch):
    """an open-source publication made from the drive template -> (workspace, its source text, the listing)"""
    mine = ws.Workspace(str(tmp_path / 'author'), {})
    theirs = ws.new(mine, 'soft-drive', 'drive')
    source = package.source_text(theirs, ['effect.c'])
    built = builds.build(theirs, str(tmp_path / 'out'), ['gp150'])
    manifest, _ = builds.container(built['file'], 'gp150')
    listed = {'name': manifest['name'], 'slot': manifest['menu'], 'fxid': manifest['id'], 'version': 3, 'target': 'gp150',
              'targets': ['gp150'], 'author': 'Ana', 'authorId': 'ana', 'openSource': True, 'license': 'MIT', 'price': 0,
              'description': 'A soft overdrive.', 'knobs': [p['name'] for p in manifest['params']],
              'params': [{k: p[k] for k in ('name', 'min', 'max', 'default')} for p in manifest['params']],
              'files': {'vfx': 'gp150.vfx', 'preview': 'preview.mp3', 'source': 'effect.c'}}

    def request(url, data=None, kind=None, headers=None, method=None, raw=False):
        if raw:
            name = urllib.parse.unquote(url).split('?')[0].rsplit('/', 1)[1]
            assert listed['openSource'] or name != 'effect.c', 'a private source is not on the shelf'
            return {'effect.c': source.encode(), 'preview.mp3': b'mp3'}[name]
        return {'fields': {k: marketplace.encode(v) for k, v in listed.items()}}
    monkeypatch.setattr(marketplace, 'request', request)
    return ws.Workspace(str(tmp_path / 'porter'), {}), source, listed


def add_pocketmaster(folder):
    path = folder + '/manifest.json'
    with open(path) as f:
        m = json.load(f)
    m['targets']['pocketmaster'] = {'blocks': ['pre']}
    with open(path, 'w') as f:
        json.dump(m, f)


def test_download_then_port(shop, tmp_path):
    work, source, listed = shop
    settings = marketplace.Settings()
    folder, _ = port.download(settings, work, 'soft-drive-abc123')
    assert folder.endswith('soft-drive')
    with pytest.raises(SdkError, match='add it to'):
        port.pack(settings, folder, str(tmp_path / 'p'))
    add_pocketmaster(folder)
    meta, data = port.pack(settings, folder, str(tmp_path / 'p'))
    assert meta['port'] == {'target': 'pocketmaster', 'author': 'Ana', 'authorId': 'ana'}
    assert data['effect.c'] == source.encode() and meta['fxid'] == listed['fxid']
    assert [b['target'] for b in json.loads(data['pocketmaster.vfx'])['builds']] == ['pocketmaster']


def test_a_port_changes_nothing(shop, tmp_path):
    work, _, listed = shop
    settings = marketplace.Settings()
    folder, _ = port.download(settings, work, 'soft-drive-abc123')
    add_pocketmaster(folder)
    with pytest.raises(SdkError, match='already has'):
        port.pack(settings, folder, str(tmp_path / 'p'), 'gp150')
    with open(folder + '/effect.c', 'a') as f:
        f.write('// changed\n')
    with pytest.raises(SdkError, match='effect.c'):
        port.pack(settings, folder, str(tmp_path / 'p'))
    listed['version'] = 4
    with pytest.raises(SdkError, match='download it again'):
        port.pack(settings, folder, str(tmp_path / 'p'))


def test_sources_of_several_files_come_back_apart(tmp_path):
    (tmp_path / 'effect.c').write_text('#include "a.h"\n')
    (tmp_path / 'a.h').write_text('#define A 1\n')
    text = package.source_text(str(tmp_path), ['effect.c'])
    assert port.split_sources(text) == {'effect.c': '#include "a.h"\n', 'a.h': '#define A 1\n'}
    with pytest.raises(SdkError):
        port.split_sources('/* ==== ../x.c ==== */\nint x;\n\n')


def test_a_private_source_needs_fwdev(shop, tmp_path):
    work, source, listed = shop
    listed.update(openSource=False, license=None, files={'vfx': 'gp150.vfx', 'preview': 'preview.mp3', 'source': None})
    settings = marketplace.Settings()
    with pytest.raises(SdkError, match='fwdev'):
        port.download(settings, work, 'soft-drive-abc123')

    class fb:
        s = settings

        def query(collection, **equal):
            return [{'id': 'soft-drive-abc123.v3', 'version': 3, 'authorId': 'ana', 'status': 'approved'}]

        def call(url, **kw):
            return source.encode()
    session = type('S', (), {'fwdev': True, 'fb': fb})
    folder, _ = port.download(settings, work, 'soft-drive-abc123', session=session)
    with open(folder + '/.gitignore') as f:
        assert f.read() == '*\n'
    add_pocketmaster(folder)
    meta, data = port.pack(settings, folder, str(tmp_path / 'p'), session=session)
    assert meta['openSource'] is False and data['effect.c'] == source.encode()


def test_changed_code_is_a_derived_publication(shop, tmp_path):
    work, _, listed = shop
    listed.update(license='GPL-3.0-only')
    settings = marketplace.Settings()
    folder, _ = port.download(settings, work, 'soft-drive-abc123')
    with pytest.raises(SdkError, match='that is a port'):
        port.derived_from(settings, folder)
    with open(folder + '/effect.c', 'a') as f:
        f.write('// adapted\n')
    with pytest.raises(SdkError, match='its own id'):
        port.derived_from(settings, folder)
    add_pocketmaster(folder)
    with open(folder + '/manifest.json') as f:
        m = json.load(f)
    m['id'] = ws.new_id()
    with open(folder + '/manifest.json', 'w') as f:
        json.dump(m, f)
    link = port.derived_from(settings, folder)
    assert link['pubId'] == 'soft-drive-abc123' and link['authorId'] == 'ana'
    assert port.licence_for(link, None) == 'GPL-3.0-only'
    with pytest.raises(SdkError, match='keeps that licence'):
        port.licence_for(link, 'MIT')
    listed.update(openSource=False)
    with pytest.raises(SdkError, match='private source'):
        port.derived_from(settings, folder)
