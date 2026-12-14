# SPDX-License-Identifier: MIT
"""login -> preview -> publish -> status -> withdraw -> logout against the local Firebase emulators, loaded with the
marketplace's own rules. Skipped unless they run (auth, firestore, storage, project demo-fxstudio) and
VFX_SDK_EMULATOR=1; see docs/publishing.md. The form post of the sign-in page is sent here the same way."""
import json
import os
import urllib.parse
import urllib.request
import uuid

import pytest

pytestmark = pytest.mark.skipif(os.environ.get('VFX_SDK_EMULATOR') != '1', reason='needs the Firebase emulators')

PROJECT = os.environ.get('VFX_SDK_PROJECT', 'demo-fxstudio')


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv('VFX_SDK_PROJECT', PROJECT)
    monkeypatch.setenv('VFX_SDK_CONFIG_DIR', str(tmp_path / 'config'))
    monkeypatch.delenv('VFX_SDK_REFRESH_TOKEN', raising=False)
    from tonefx_vfx import marketplace
    return marketplace.Settings()


def person(s, features):
    """an account of the emulator with these features -> (uid, refresh token)"""
    from tonefx_vfx import marketplace
    body = {'email': uuid.uuid4().hex + '@x.com', 'password': 'secret123', 'returnSecureToken': True}
    r = marketplace.request('%s/accounts:signUp?key=x' % s.auth, json.dumps(body).encode())
    url = '%sprojects/%s/databases/(default)/documents/access/%s' % (s.firestore, PROJECT, r['localId'])
    fields = {'features': marketplace.encode(features)}
    marketplace.request(url, json.dumps({'fields': fields}).encode(), headers={'Authorization': 'Bearer owner'}, method='PATCH')
    return r['localId'], r['refreshToken']


def press_confirm(s, ask_url, token, origin=None, state=None):
    """the form post of cloud/CliLogin.tsx -> HTTP status"""
    import urllib.error
    import urllib.parse
    q = urllib.parse.parse_qs(ask_url.split('?', 1)[1])
    form = urllib.parse.urlencode({'state': state or q['state'][0], 'token': token}).encode()
    head = {'Origin': origin or s.site, 'Content-Type': 'application/x-www-form-urlencoded'}
    req = urllib.request.Request('http://127.0.0.1:%s/callback' % q['port'][0], data=form, headers=head)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def browser(monkeypatch, s, token, statuses):
    """stands for the person's browser: a forged post from another site and one with another state first"""
    import threading
    import webbrowser

    def click(url):
        statuses.append(press_confirm(s, url, token, origin='https://evil.example'))
        statuses.append(press_confirm(s, url, token, state='x' * 32))
        statuses.append(press_confirm(s, url, token, origin='null'))       # what a real browser sends here
    monkeypatch.setattr(webbrowser, 'open', lambda url: threading.Thread(target=click, args=(url,)).start())


def run(capsys, *args):
    from tonefx_vfx.cli import main
    code = main([*args, '--json'])
    return code, json.loads(capsys.readouterr().out)


def test_publish_flow(env, tmp_path, monkeypatch, capsys):
    uid, token = person(env, ['publish'])
    assert run(capsys, 'init', str(tmp_path / 'ws'))[0] == 0
    monkeypatch.chdir(tmp_path / 'ws')
    assert run(capsys, 'new', 'my-drive', '--template', 'drive')[0] == 0

    code, out = run(capsys, 'whoami')
    assert code == 1 and 'vfx-sdk login' in out['error']
    statuses = []
    browser(monkeypatch, env, token, statuses)
    code, me = run(capsys, 'login', '--wait', '30')
    assert code == 0 and me['owner'] == uid and me['canPublish'], me
    assert statuses == [403, 403, 200]
    saved = tmp_path / 'config' / 'credentials.json'
    assert os.name == 'nt' or saved.stat().st_mode & 0o77 == 0
    assert run(capsys, 'whoami')[1]['owner'] == uid

    what = ['publish', 'my-drive', '--description', 'A soft overdrive for testing.', '--price', '0', '--license', 'MIT']
    code, out = run(capsys, *what)
    assert code == 1 and 'preview' in out['error']            # nothing is sent that was not heard
    assert run(capsys, 'preview', 'my-drive')[0] == 0
    code, out = run(capsys, *what)
    assert code == 1 and '--yes' in out['error']              # nor without a yes
    assert run(capsys, 'status')[1]['submissions'] == []
    code, out = run(capsys, *what, '--yes')
    assert code == 0 and out['result'] == 'sent version 1 for review', out
    assert out['submission']['flags'] == ['not tested on the pedal (as declared by the author)']
    code, out = run(capsys, *what, '--yes')
    assert code == 0 and out['result'].startswith('nothing to send')
    code, out = run(capsys, 'publish', 'my-drive', '--description', 'A soft overdrive, second text.', '--yes')
    assert code == 0 and out['result'] == 'sent version 2 for review', out
    rows = run(capsys, 'status')[1]['submissions']
    assert [r['status'] for r in rows] == ['withdrawn', 'pending']
    assert run(capsys, 'withdraw', rows[1]['id'], '--yes')[0] == 0

    # an effect that changed after the preview is held back
    path = tmp_path / 'ws' / 'effects' / 'my-drive' / 'effect.c'
    path.write_text(path.read_text().replace('.def = 40.0f', '.def = 41.0f'))
    code, out = run(capsys, *what, '--yes')
    assert code == 1 and 'changed since the preview' in out['error']

    assert run(capsys, 'logout')[1]['removed']
    assert not saved.exists() and run(capsys, 'status')[0] == 1


def test_without_publish_access_nothing_is_sent(env, tmp_path, monkeypatch, capsys):
    _, token = person(env, [])
    run(capsys, 'init', str(tmp_path / 'ws'))
    monkeypatch.chdir(tmp_path / 'ws')
    run(capsys, 'new', 'my-drive', '--template', 'drive')
    browser(monkeypatch, env, token, [])
    code, me = run(capsys, 'login', '--wait', '30')
    assert code == 0 and not me['canPublish']
    assert run(capsys, 'preview', 'my-drive')[0] == 0
    code, out = run(capsys, 'publish', 'my-drive', '--description', 'A soft overdrive for testing.', '--yes')
    assert code == 1 and 'publishing access' in out['error'], out


def test_login_gives_up(env, capsys):
    code, out = run(capsys, 'login', '--wait', '1', '--no-browser')
    assert code == 1 and 'in time' in out['error']


def test_a_source_outside_c_files_is_refused(tmp_path):
    from tonefx_vfx import SdkError, package
    (tmp_path / 'secret.json').write_text('{}')
    (tmp_path / 'fx').mkdir()
    with pytest.raises(SdkError):
        package.source_text(str(tmp_path / 'fx'), ['../secret.json'])


def test_fwdev_ports_a_private_effect(env, tmp_path, monkeypatch, capsys):
    """the author sends, the effect is put on the shelf as an admin would, a `fwdev` downloads and sends the port"""
    from tonefx_vfx import marketplace
    author, author_token = person(env, ['publish'])
    _, dev_token = person(env, ['fwdev'])
    assert run(capsys, 'init', str(tmp_path / 'ws'))[0] == 0
    monkeypatch.chdir(tmp_path / 'ws')
    name = 'fx-' + uuid.uuid4().hex[:8]
    assert run(capsys, 'new', name, '--template', 'drive')[0] == 0
    monkeypatch.setenv('VFX_SDK_REFRESH_TOKEN', author_token)
    assert run(capsys, 'preview', name)[0] == 0
    code, out = run(capsys, 'publish', name, '--description', 'A private drive for testing.', '--yes')
    assert code == 0, out

    fb = marketplace.Firebase(env, author_token)
    sent, = fb.query('submissions', authorId=author)
    owner = {'Authorization': 'Bearer owner'}

    def admin(path, fields):
        marketplace.request('%sprojects/%s/databases/(default)/documents/%s' % (env.firestore, PROJECT, path),
                            json.dumps({'fields': {k: marketplace.encode(v) for k, v in fields.items()}}).encode(),
                            headers=owner, method='PATCH')
    listed = {k: sent[k] for k in ('name', 'slot', 'fxid', 'description', 'price', 'license', 'openSource', 'knobs',
                                   'params', 'target', 'version', 'authorId')}
    admin('effects/' + sent['pubId'], dict(listed, author=sent['authorName'], targets=['gp150'], di=sent['di'],
                                           previewInfo=sent['preview'],
                                           files={'vfx': 'gp150.vfx', 'preview': 'preview.mp3', 'source': None}))
    admin('submissions/' + sent['id'], dict(sent, status='approved'))
    path = urllib.parse.quote('published/%s/v1/preview.mp3' % sent['pubId'], safe='')
    marketplace.request('%s?name=%s' % (env.storage, path), b'mp3', 'audio/mpeg', owner)

    monkeypatch.setenv('VFX_SDK_REFRESH_TOKEN', dev_token)
    code, out = run(capsys, 'download', sent['pubId'], '--name', 'ported')
    assert code == 0 and not out['openSource'], out
    manifest = tmp_path / 'ws' / 'effects' / 'ported' / 'manifest.json'
    m = json.loads(manifest.read_text())
    m['targets']['pocketmaster'] = {'blocks': ['pre']}
    manifest.write_text(json.dumps(m))
    code, out = run(capsys, 'publish', 'ported', '--target', 'pocketmaster', '--yes')
    assert code == 0 and out['result'].startswith('sent the pocketmaster port'), out
    code, out = run(capsys, 'publish', 'ported', '--target', 'pocketmaster', '--yes')
    assert code == 0 and out['result'].startswith('nothing to send'), out


def test_changed_code_is_sent_as_a_derived_publication(env, tmp_path, monkeypatch, capsys):
    from tonefx_vfx import marketplace, workspace
    _, token = person(env, ['publish'])
    assert run(capsys, 'init', str(tmp_path / 'ws'))[0] == 0
    monkeypatch.chdir(tmp_path / 'ws')
    monkeypatch.setenv('VFX_SDK_REFRESH_TOKEN', token)
    name, orig = 'fx-' + uuid.uuid4().hex[:8], 'orig-' + uuid.uuid4().hex[:6]
    assert run(capsys, 'new', name, '--template', 'drive')[0] == 0
    folder = tmp_path / 'ws' / 'effects' / name
    source = (folder / 'effect.c').read_bytes()
    owner = {'Authorization': 'Bearer owner'}
    listed = {'name': 'Orig', 'author': 'Ana', 'authorId': 'ana', 'fxid': '0x7f000001', 'version': 1, 'openSource': True,
              'license': 'GPL-3.0-only', 'target': 'gp150', 'files': {'source': 'effect.c'}}
    marketplace.request('%sprojects/%s/databases/(default)/documents/effects/%s' % (env.firestore, PROJECT, orig),
                        json.dumps({'fields': {k: marketplace.encode(v) for k, v in listed.items()}}).encode(),
                        headers=owner, method='PATCH')
    path = urllib.parse.quote('published/%s/v1/effect.c' % orig, safe='')
    marketplace.request('%s?name=%s' % (env.storage, path), source, 'text/plain', owner)
    (folder / 'port.json').write_text(json.dumps({'pubId': orig, 'version': 1}))
    (folder / 'effect.c').write_bytes(source + b'// adapted\n')
    m = json.loads((folder / 'manifest.json').read_text())
    m['targets']['pocketmaster'] = {'blocks': ['pre']}
    (folder / 'manifest.json').write_text(json.dumps(m))

    what = ['publish', name, '--derived', '--target', 'pocketmaster', '--description', 'Adapted drive for testing.', '--yes']
    assert run(capsys, 'preview', name)[0] == 0
    code, out = run(capsys, *what)
    assert code == 1 and '--target pocketmaster' in out['error'], out
    assert run(capsys, 'preview', name, '--target', 'pocketmaster')[0] == 0
    code, out = run(capsys, *what)
    assert code == 0 and out['result'] == 'sent version 1 for review', out
    fb = marketplace.Firebase(env, token)
    sent, = fb.query('submissions', authorId=fb.uid)
    assert sent['derivedFrom']['pubId'] == orig and sent['license'] == 'GPL-3.0-only'
    assert sent['target'] == 'pocketmaster' and sent['files']['vfx'] == 'pocketmaster.vfx'
