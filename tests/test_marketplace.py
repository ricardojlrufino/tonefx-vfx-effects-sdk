# SPDX-License-Identifier: MIT
"""login -> preview -> publish -> status -> withdraw -> logout against the local Firebase emulators, loaded with the
marketplace's own rules. Skipped unless they run (auth, firestore, storage, project demo-fxstudio) and
VFX_SDK_EMULATOR=1; see docs/publishing.md. The form post of the sign-in page is sent here the same way."""
import json
import os
import urllib.error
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


def person(s, features, confirmed=True):
    """an account of the emulator with these features -> (uid, refresh token)"""
    from tonefx_vfx import marketplace
    body = {'email': uuid.uuid4().hex + '@x.com', 'password': 'secret123', 'returnSecureToken': True}
    r = marketplace.request('%s/accounts:signUp?key=x' % s.auth, json.dumps(body).encode())
    if confirmed:
        marketplace.request('%s/projects/%s/accounts:update' % (s.auth, PROJECT),
                            json.dumps({'localId': r['localId'], 'emailVerified': True}).encode(),
                            headers={'Authorization': 'Bearer owner'})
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
    uid, token = person(env, ['publish', 'verified'])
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

    what = ['publish', 'my-drive', '--channel', 'verified', '--description', 'A soft overdrive for testing.', '--price', '0',
            '--license', 'MIT']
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
    code, out = run(capsys, 'publish', 'my-drive', '--channel', 'verified', '--description', 'A soft overdrive, second text.',
                    '--yes')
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
    what = ['publish', 'my-drive', '--description', 'A soft overdrive for testing.', '--yes']
    code, out = run(capsys, *what)
    assert code == 1 and 'publishing access' in out['error'], out
    code, out = run(capsys, *what, '--channel', 'verified')
    assert code == 1 and '"Verified" access' in out['error'], out


def test_login_gives_up(env, capsys):
    code, out = run(capsys, 'login', '--wait', '1', '--no-browser')
    assert code == 1 and 'in time' in out['error']


def test_a_source_outside_c_files_is_refused(tmp_path):
    from tonefx_vfx import SdkError, package
    (tmp_path / 'secret.json').write_text('{}')
    (tmp_path / 'fx').mkdir()
    with pytest.raises(SdkError):
        package.source_text(str(tmp_path / 'fx'), ['../secret.json'])


def test_community_then_verification(env, tmp_path, monkeypatch, capsys):
    """with `publish` alone: on the shelf at once, a new version, the private source out of reach, then the request to verify"""
    from tonefx_vfx import marketplace
    uid, token = person(env, ['publish'])
    assert run(capsys, 'init', str(tmp_path / 'ws'))[0] == 0
    monkeypatch.chdir(tmp_path / 'ws')
    monkeypatch.setenv('VFX_SDK_REFRESH_TOKEN', token)
    name = 'fx-' + uuid.uuid4().hex[:8]
    assert run(capsys, 'new', name, '--template', 'drive')[0] == 0
    path = tmp_path / 'ws' / 'effects' / name / 'manifest.json'
    m = json.loads(path.read_text())
    m['id'] = '0x7f%06x' % (uuid.uuid4().int & 0xffffff)
    path.write_text(json.dumps(m))
    assert run(capsys, 'preview', name)[0] == 0
    what = ['publish', name, '--description', 'A community drive for testing.', '--price', '5', '--yes']
    code, out = run(capsys, *what)
    assert code == 0 and out['result'] == 'published version 1 in the Community', out
    listed = set(m['targets'])
    assert set(out['targets']) == listed and 'gp50' in {t['target'] for t in out['leftOut']} and not listed & {t['target'] for t in out['leftOut']}, out
    code, out = run(capsys, *what)
    assert code == 0 and out['result'].startswith('nothing to send'), out
    what[3] = 'A community drive, second text.'
    code, out = run(capsys, *what)
    assert code == 0 and out['result'] == 'published version 2 in the Community', out

    fb = marketplace.Firebase(env, token)
    pubid, = fb.get('community/' + uid)['effects']
    listed = fb.get('effects/' + pubid)
    assert listed['channel'] == 'community' and listed['files']['source'] == 'private.c' and listed['price'] == 5
    other = marketplace.Firebase(env, person(env, ['fwdev'])[1])
    private = urllib.parse.quote('community/%s/%s/v2/private.c' % (uid, pubid), safe='')
    assert fb.call('%s/%s?alt=media' % (env.storage, private), scheme='Firebase', raw=True)
    with pytest.raises(urllib.error.HTTPError):
        other.call('%s/%s?alt=media' % (env.storage, private), scheme='Firebase', raw=True)

    code, out = run(capsys, *what[:-1], '--channel', 'verified', '--yes')
    assert code == 0 and out['result'] == 'asked for the verification of version 2', out
    sent, = fb.query('submissions', authorId=uid)
    assert sent['status'] == 'pending' and sent['version'] == 2
    code, out = run(capsys, *what[:-1], '--channel', 'verified', '--yes')
    assert code == 0 and out['result'].startswith('nothing to send'), out
    assert run(capsys, 'withdraw', sent['id'], '--yes')[0] == 0
    code, out = run(capsys, *what[:-1], '--channel', 'verified', '--yes')
    assert code == 0 and out['result'].startswith('asked for'), out


def test_without_a_confirmed_email_nothing_is_published(env, tmp_path, monkeypatch, capsys):
    _, token = person(env, ['publish'], confirmed=False)
    assert run(capsys, 'init', str(tmp_path / 'ws'))[0] == 0
    monkeypatch.chdir(tmp_path / 'ws')
    monkeypatch.setenv('VFX_SDK_REFRESH_TOKEN', token)
    assert run(capsys, 'new', 'my-drive', '--template', 'drive')[0] == 0
    assert run(capsys, 'preview', 'my-drive')[0] == 0
    code, out = run(capsys, 'publish', 'my-drive', '--description', 'A soft overdrive for testing.', '--yes')
    assert code == 1 and 'confirm the e-mail' in out['error'], out


def test_an_open_community_effect_is_ported_and_a_private_one_is_not(env, tmp_path, monkeypatch, capsys):
    from tonefx_vfx import marketplace
    _, author = person(env, ['publish'])
    _, dev = person(env, ['fwdev'])
    assert run(capsys, 'init', str(tmp_path / 'ws'))[0] == 0
    monkeypatch.chdir(tmp_path / 'ws')
    ids = {}
    for kind, terms in (('open', ['--license', 'MIT']), ('private', [])):
        monkeypatch.setenv('VFX_SDK_REFRESH_TOKEN', author)
        name = 'fx-' + uuid.uuid4().hex[:8]
        assert run(capsys, 'new', name, '--template', 'drive')[0] == 0
        path = tmp_path / 'ws' / 'effects' / name / 'manifest.json'
        m = json.loads(path.read_text())
        m['id'] = '0x7f%06x' % (uuid.uuid4().int & 0xffffff)
        path.write_text(json.dumps(m))
        assert run(capsys, 'preview', name)[0] == 0
        code, out = run(capsys, 'publish', name, '--description', 'A drive to be ported.', '--yes', *terms)
        assert code == 0, out
        ids[kind] = out['submission']['pubId']
    monkeypatch.setenv('VFX_SDK_REFRESH_TOKEN', dev)
    code, out = run(capsys, 'download', ids['private'], '--name', 'no')
    assert code == 1 and 'does not publish its source' in out['error'], out
    code, out = run(capsys, 'download', ids['open'], '--name', 'ported')
    assert code == 0, out
    manifest = tmp_path / 'ws' / 'effects' / 'ported' / 'manifest.json'
    m = json.loads(manifest.read_text())
    m['targets']['pocketmaster'] = {'blocks': ['pre']}
    manifest.write_text(json.dumps(m))
    code, out = run(capsys, 'publish', 'ported', '--target', 'pocketmaster', '--yes')
    assert code == 0 and out['result'].startswith('sent the pocketmaster port'), out


def test_changed_code_is_sent_as_a_derived_publication(env, tmp_path, monkeypatch, capsys):
    from tonefx_vfx import marketplace, workspace
    _, token = person(env, ['publish', 'verified'])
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

    what = ['publish', name, '--channel', 'verified', '--derived', '--target', 'pocketmaster', '--description', 'Adapted drive for testing.', '--yes']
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
