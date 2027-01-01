# SPDX-License-Identifier: MIT
"""vfx-sdk: the command line of the SDK. Every command takes --json, for an agent or another program."""
import argparse
import contextlib
import json
import os
import subprocess
import sys
import urllib.error

from . import SPEC_TOOLS, SdkError, __version__, build as builds, use_spec, workspace as ws, zig

INSTALL = 'pip install "tonefx-vfx-sdk[%s]"'


NO_RESTART = ('pocketmaster', 'gp50', 'ampero2-stage')         # firmwares without the optional command 0x1002


class Refused(SdkError):
    """an action on a pedal or on the marketplace that the person has not confirmed"""


def _confirm(a, question):
    """--yes, or the person answering at a terminal; an agent must ask them and then pass --yes"""
    if a.yes:
        return
    if not a.json and sys.stdin.isatty() and input(question + ' [y/N] ').strip().lower() in ('y', 'yes', 's', 'sim'):
        return
    raise Refused(question + ' Nothing was done: ask the person, and run again with --yes')


def _has(module):
    try:
        __import__(module)
        return True
    except ImportError:
        return False


def cmd_doctor(a):
    checks = []

    def add(name, ok, detail, need='required'):
        checks.append({'name': name, 'ok': ok, 'detail': detail, 'need': need})
    add('Python 3.10+', sys.version_info >= (3, 10), sys.version.split()[0])
    try:
        v = subprocess.run([zig(), 'version'], capture_output=True, text=True).stdout.strip()
        add('Zig 0.14', v.startswith('0.14'), v)
    except (SdkError, OSError, urllib.error.HTTPError) as e:
        add('Zig 0.14', False, str(e))
    pedal = [('mido', 'mido', 'pedal', 'install on a pedal'), ('python-rtmidi', 'rtmidi', 'pedal', 'install on a pedal')]
    if sys.platform == 'win32':
        add('MIDI', True, "install on a pedal: Windows' own, nothing to install", 'optional')
        pedal = []
    for name, module, extra, use in (('unicorn', 'unicorn', 'emu', 'pedal emulators (test, cost of a gp150 effect)'),
                                     ('numpy', 'numpy', 'preview', 'preview'),
                                     ('soundfile', 'soundfile', 'preview', 'preview'), *pedal):
        ok = _has(module)
        add(name, ok, use if ok else '%s: %s' % (use, INSTALL % extra), 'optional')
    for name, found, detail in builds.compilers():
        add(name, found, detail, 'optional')
    for name, profile in builds.targets().items():
        add('target ' + name, True, ', '.join('%s %s' % (p['model'], p['version']) for p in profile['firmware']), 'info')
    ok = all(c['ok'] for c in checks if c['need'] == 'required')
    return {'ok': ok, 'checks': checks}, '\n'.join(
        '  %-4s %-22s %s' % ('ok' if c['ok'] else ('FAIL' if c['need'] == 'required' else '-'), c['name'], c['detail'])
        for c in checks)


def cmd_init(a):
    written = ws.init(a.folder)
    return {'ok': True, 'folder': os.path.abspath(a.folder), 'written': written}, \
        'workspace at %s (%s)' % (os.path.abspath(a.folder), ', '.join(written) or 'nothing new')


def cmd_new(a):
    folder = ws.new(ws.Workspace.find(), a.name, a.template)
    return {'ok': True, 'folder': folder}, 'new effect in %s: edit effect.c, then "vfx-sdk build %s"' % (folder, a.name)


def _effects(work, names):
    found = [work.effect_dir(n) for n in names] if names else work.all_effects()
    if not found:
        raise SdkError('no effect: give a name, or create one with "vfx-sdk new"')
    return found


def cmd_check(a):
    use_spec()
    import tempfile
    import check as conformance
    work = ws.Workspace.find()
    out = []
    for folder in _effects(work, a.effects):
        builds.prebuild(work)
        sources = [os.path.join(folder, s) for s in builds.authoring(folder).get('sources', [])]
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            results = [{'name': n, 'ok': ok, 'detail': d} for n, ok, d in conformance.check(sources, tmp)]
        out.append({'effect': os.path.basename(folder), 'ok': all(r['ok'] for r in results), 'checks': results})
    text = []
    for e in out:
        text.append(e['effect'])
        text += ['  %-4s %s  %s' % ('ok' if r['ok'] else 'FAIL', r['name'], r['detail']) for r in e['checks']]
    return {'ok': all(e['ok'] for e in out), 'effects': out}, '\n'.join(text)


def cmd_build(a):
    work = ws.Workspace.find()
    builds.prebuild(work)
    out = []
    for folder in _effects(work, a.effects):
        try:
            out.append(builds.build(folder, a.out or work.dist, a.target, not a.no_check))
        except SdkError as e:                       # one effect failing leaves the others
            out.append({'effect': os.path.basename(folder), 'file': None, 'targets': [], 'error': str(e)})
    text = ['%-24s %-14s %-4s %s' % (e['effect'], t['target'], 'ok' if t['ok'] else 'FAIL', t['message'])
            for e in out for t in e['targets']]
    text += ['error: ' + e['error'] for e in out if 'error' in e]
    text += ['wrote ' + e['file'] for e in out if e['file']]
    # a target that does not take an effect is a fact of that pedal, not a failure of the command
    return {'ok': all(e['file'] for e in out), 'effects': out}, '\n'.join(text)


def cmd_info(a):
    use_spec()
    import vfxfile
    with open(a.file, 'rb') as f:
        doc = vfxfile.load(f.read())
    shown = dict(doc, builds=[{k: v for k, v in b.items() if k != 'binary'} for b in doc['builds']])
    return {'ok': True, 'vfx': shown}, json.dumps(shown, indent=2, ensure_ascii=False)


def cmd_test(a):
    from . import test
    work = ws.Workspace.find()
    builds.prebuild(work)
    out = [test.test(folder, a.target, not a.no_check) for folder in _effects(work, a.effects)]
    text = []
    for e in out:
        for target, results in e['targets'].items():
            text.append('%s on %s' % (e['effect'], target))
            text += ['  %-4s %s  %s' % ('ok' if r['ok'] else 'FAIL', r['name'], r['detail']) for r in results]
        text += ['  skip %s: %s' % (s['target'], s['why']) for s in e['skipped']]
    return {'ok': all(e['ok'] for e in out), 'effects': out}, '\n'.join(text)


def cmd_preview(a):
    from . import preview
    work = ws.Workspace.find()
    builds.prebuild(work)
    knobs = {}
    for item in a.set or []:
        name, sep, value = item.partition('=')
        try:
            knobs[name] = float(value)
        except ValueError:
            raise SdkError('--set takes NAME=NUMBER, not %r' % item)
    out = preview.render(work.effect_dir(a.effect), os.path.join(work.build, 'preview'), a.clip, knobs, target=a.target,
                         seconds=a.seconds)
    return dict(out, ok=True), 'listen to %s (%s, %s s)' % (out['mp3'], out['info']['di']['alias'].split(':')[-1],
                                                          out['info']['preview']['seconds'])


def cmd_install(a):
    use_spec()
    profile = builds.targets()[a.target]
    midi = profile['midi']
    base = ['--port', a.port or midi['port'], '--length-bytes', str(midi.get('length_bytes', 3))]
    if midi.get('open_command'):
        base += ['--open', midi['open_command']]
    if a.restart and a.target in NO_RESTART:
        raise SdkError('the %s firmware has no restart command: turn the pedal off and on' % a.target)
    if a.target == 'gp50' and a.overwrite:
        raise SdkError('GP-50 overwrite is disabled: erasing an occupied slot hangs the pedal')
    lost = 'Unsaved preset changes are lost.'
    steps = []
    if a.list:
        if a.restart:
            raise SdkError('--list only reads: give --restart without it')
        steps.append(['--list'])
    elif a.effect or a.slot is not None or not a.restart:
        if not a.effect or a.slot is None:
            raise SdkError('give an effect and --slot N (see "vfx-sdk install --list")')
        work = ws.Workspace.find()
        path = a.effect if a.effect.endswith('.vfx') else os.path.join(work.dist, a.effect + '.vfx')
        if not os.path.isfile(path):
            raise SdkError('%s does not exist: build the effect first' % path)
        question = 'Write %s to slot %s of the pedal%s' % (os.path.basename(path), a.slot,
                                                           ', replacing what it holds' if a.overwrite else '')
        _confirm(a, question + (', then restart it? ' + lost if a.restart else '?'))
        steps.append([path, '--slot', a.slot] + (['--yes'] if a.overwrite else []))
    else:
        _confirm(a, 'Restart the pedal? ' + lost)
    if a.restart:
        steps.append(['--restart'])
    ok, out = True, []
    uploader = (os.path.join(builds.TARGETS, 'gp50', 'upload.py') if a.target == 'gp50'
                else os.path.join(SPEC_TOOLS, 'upload.py'))
    for step in steps:                              # a failed write does not restart the pedal
        r = subprocess.run([sys.executable, uploader, *base, *step], capture_output=True, text=True)
        out.append((r.stdout + r.stderr).strip())
        ok = r.returncode == 0
        if not ok:
            break
    text = '\n'.join(out)
    return {'ok': ok, 'output': text}, text


def cmd_login(a):
    from . import login

    def say(text):
        print(text, file=sys.stderr, flush=True)
    s = login.login(say, a.wait, not a.no_browser, a.port)
    return {'ok': True, **s.as_dict()}, 'signed in: publishing as %s%s' % (
        s.name, '' if s.publish or s.verified else ' (this account cannot publish yet: ask for access on the marketplace)')


def cmd_whoami(a):
    from . import login
    s = login.session()
    return {'ok': True, **s.as_dict()}, 'signed in as %s%s' % (s.name, '' if s.publish or s.verified else ' (cannot publish yet)')


def cmd_logout(a):
    from . import login
    had = login.logout()
    return {'ok': True, 'removed': had}, 'signed out of this computer' if had else 'there was no sign-in'


def cmd_download(a):
    from . import marketplace, port
    settings = marketplace.Settings()
    if not a.publication:
        rows = [{'id': e['id'], 'name': e['name'], 'author': e.get('author'), 'version': e['version'], 'slot': e['slot'],
                 'license': e.get('license') if e.get('openSource') else 'private', 'targets': port.targets_of(e)}
                for e in port.listings(settings)]
        return {'ok': True, 'effects': rows}, '\n'.join(
            '%-44s %-16s by %-20s %-18s %s' % (r['id'], r['name'], r['author'], r['license'], ', '.join(r['targets']))
            for r in rows) or 'no open-source effect is published'
    folder, e = port.download(settings, ws.Workspace.find(), a.publication, a.name)
    terms = e.get('license')
    return ({'ok': True, 'folder': folder, 'author': e.get('author'), 'license': e.get('license'),
             'openSource': bool(e.get('openSource')), 'targets': port.targets_of(e)},
            '%s by %s (%s, version %d) in %s\nbuilt for: %s\nThis is somebody else\'s code: read it before you build it, '
            'building runs it on this computer.\nTo port it: add the pedal to "targets" in manifest.json, build, try it, then '
            '"vfx-sdk publish %s --target <pedal>"' % (e['name'], e.get('author'), terms, e['version'], folder,
                                                       ', '.join(port.targets_of(e)), os.path.basename(folder)))


def cmd_port(a, work, folder):
    """publish of a downloaded effect: one more pedal for the same version of somebody's publication"""
    from . import login, marketplace, port
    if a.description is not None or a.price is not None or a.license is not None:
        raise SdkError('a port keeps the description, the price and the licence of the publication')
    session = login.session()
    if not (session.publish or session.fwdev):
        raise SdkError('this account cannot publish yet: it needs publishing access (%s)' % marketplace.ACCESS_HELP)
    meta, data = port.pack(session.fb.s, folder, os.path.join(work.build, 'publish', os.path.basename(folder)),
                           a.target, a.tested_on_device)
    summary = dict({k: meta[k] for k in ('pubId', 'name', 'slot', 'fxid', 'license', 'dsp', 'flags')}, port=meta['port'])
    shown = 'PORT to %s of %s (%s) by %s\n  same version and same source; only this build is added\n  sent by %s%s' % (
        meta['port']['target'], meta['name'], meta['pubId'], meta['port']['author'], session.name,
        ''.join('\n  flag: ' + f for f in meta['flags']))
    if a.dry_run:
        done = marketplace.submit_port(session.fb, session.owner, session.name, meta, data, dry=True)
    else:
        print(shown, file=sys.stderr)
        _confirm(a, 'Send this port for review on the marketplace, in the name of %s?' % session.name)
        try:
            done = marketplace.submit_port(session.fb, session.owner, session.name, meta, data)
        except urllib.error.HTTPError as e:
            raise SdkError('the marketplace refused it (%d): the account needs publishing access (%s), has 10 submissions '
                           'waiting already, or the publication changed' % (e.code, marketplace.ACCESS_HELP))
    return {'ok': True, 'result': done, 'submission': summary}, shown + '\n' + done


def cmd_publish(a):
    from . import login, marketplace, package, port
    work = ws.Workspace.find()
    builds.prebuild(work)
    folder = work.effect_dir(a.effect)
    name = os.path.basename(folder)
    link = None
    if a.derived:
        link = port.derived_from(marketplace.Settings(), folder)
        saved = package._json(os.path.join(folder, 'publish.json'), {})
        a.license = port.licence_for(link, a.license if a.license is not None else saved.get('license'))
    elif port.origin(folder):
        return cmd_port(a, work, folder)
    elif a.target:
        raise SdkError('--target is for a port or a --derived effect; yours takes its targets from manifest.json')
    meta, data = package.pack(folder, work.build, os.path.join(work.build, 'publish', name), a.tested_on_device,
                              target=a.target, derived=link, description=a.description, price=a.price, license=a.license)
    summary = {k: meta[k] for k in ('pubId', 'name', 'slot', 'fxid', 'description', 'price', 'license', 'dsp', 'flags')}
    session = login.session()
    listed = marketplace.listing_of(session.fb, meta['pubId'])
    verifying = a.channel == 'verified' and bool(listed) and listed.get('channel') == 'community'
    if (a.channel == 'community' or verifying) and not session.publish:
        raise SdkError('this account cannot publish yet: it needs publishing access (%s)' % marketplace.ACCESS_HELP)
    # an effect verified from the Community takes new versions with `publish` alone (the rules know which, not this tool)
    if a.channel == 'verified' and not (verifying or session.verified or listed):
        raise SdkError('a new Verified effect needs the "Verified" access (%s); or publish it in the Community first and '
                       'then ask for its verification' % marketplace.ACCESS_HELP)
    if (a.channel == 'community' or verifying) and not session.fb.confirmed:
        raise SdkError('confirm the e-mail of the account first: %s/#/account/effects' % session.fb.s.site)
    targets = list(dict.fromkeys([meta['target'], *builds.authoring(folder).get('targets', {})]))
    left = []
    if a.channel == 'community':
        built = builds.build(folder, os.path.join(work.build, 'publish', name), None)
        targets = [t['target'] for t in built['targets'] if t['ok']]
        left = builds.left_out(built)
        if meta['target'] not in targets:
            raise SdkError('it does not build for the %s' % meta['target'])
        with open(built['file'], 'rb') as f:
            data[meta['files']['vfx']] = f.read()          # every pedal of manifest.json: there is no reviewer to add one
        os.remove(built['file'])
    shown = ('%(name)s (%(slot)s), price %(price)s, source %(src)s\n  "%(description)s"\n  as %(who)s%(flags)s' % dict(
        summary, src=meta['license'] or 'private', who=session.name,
        flags=''.join('\n  flag: ' + f for f in meta['flags'])))
    if link:
        shown += '\n  made from %(name)s (%(pubId)s) by %(author)s; yours, linked to it' % link
    if a.channel == 'community':
        shown += '\n  targets: ' + ', '.join(targets)
        if left:
            shown += '\n  left out:' + ''.join('\n    %(target)s: %(why)s' % t for t in left)
        question = ('Publish this effect NOW in the Community, without review, for %s, in the name of %s?'
                    % (', '.join(targets), session.name))
        send = lambda dry: marketplace.publish_community(session.fb, session.owner, session.name, meta, data, targets, dry)
    elif verifying:
        question = 'Ask for the verification of this effect, in the name of %s?' % session.name
        send = lambda dry: marketplace.request_verification(session.fb, session.owner, session.name, meta, data, dry)
    else:
        question = 'Send this effect for review on the marketplace, in the name of %s?' % session.name
        send = lambda dry: marketplace.submit(session.fb, session.owner, session.name, meta, data, dry)
    if a.dry_run:
        done = send(True)
    else:
        print(shown, file=sys.stderr)
        _confirm(a, question)
        try:
            done = send(False)
        except urllib.error.HTTPError as e:
            raise SdkError('the marketplace refused it (%d): 10 submissions may be waiting already, or this effect belongs to '
                           'another account' % e.code)
    out = {'ok': True, 'result': done, 'submission': summary}
    if a.channel == 'community':
        out.update(targets=targets, leftOut=left)
    return out, shown + '\n' + done


def cmd_status(a):
    from . import login, marketplace
    s = login.session()
    rows = [{k: r.get(k) for k in ('id', 'name', 'status', 'reason', 'createdAt')}
            for r in marketplace.submissions(s.fb, s.owner)]
    return {'ok': True, 'submissions': rows}, '\n'.join('%-44s %-10s %s' % (r['id'], r['status'], r['reason'] or '')
                                                         for r in rows) or 'no submission yet'


def cmd_withdraw(a):
    from . import login, marketplace
    s = login.session()
    _confirm(a, 'Withdraw the submission %s?' % a.submission)
    try:
        marketplace.withdraw(s.fb, s.owner, a.submission)
    except urllib.error.HTTPError as e:
        raise SdkError('not withdrawn (%d): only a pending submission of yours can be' % e.code)
    return {'ok': True}, 'withdrawn'


def parser():
    ap = argparse.ArgumentParser(prog='vfx-sdk', description=__doc__)
    ap.add_argument('--version', action='version', version=__version__)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--json', action='store_true', help='print the result as JSON')
    sub = ap.add_subparsers(dest='command', required=True)

    def command(name, fn, help):
        p = sub.add_parser(name, help=help, parents=[common])
        p.set_defaults(fn=fn)
        return p

    command('doctor', cmd_doctor, 'what is installed and what is missing')
    command('init', cmd_init, 'make a folder a workspace of effects').add_argument('folder', nargs='?', default='.')
    p = command('new', cmd_new, 'create an effect from a template')
    p.add_argument('name')
    p.add_argument('--template', default='blank', help='one of: %s' % ', '.join(ws.templates()))
    p = command('check', cmd_check, 'conformance of an effect, on this computer')
    p.add_argument('effects', nargs='*')
    p = command('build', cmd_build, 'effects -> .vfx, for every target of their manifest')
    p.add_argument('effects', nargs='*')
    p.add_argument('--target', action='append')
    p.add_argument('-o', '--out')
    p.add_argument('--no-check', action='store_true', help='skip the conformance check')
    command('info', cmd_info, 'what a .vfx holds').add_argument('file')
    p = command('test', cmd_test, "the pedals' emulators against this computer, bit for bit")
    p.add_argument('effects', nargs='*')
    p.add_argument('--target', action='append')
    p.add_argument('--no-check', action='store_true', help='skip the conformance check')

    p = command('preview', cmd_preview, 'render the effect over a guitar clip, to listen to')
    p.add_argument('effect')
    p.add_argument('--clip', help='cream, lunar, metalcore, pluck, stroke, or a 48 kHz WAV of yours')
    p.add_argument('--set', action='append', metavar='KNOB=VALUE')
    p.add_argument('--target', help='the pedal of the build to publish (default: gp150, or the manifest\'s first)')
    p.add_argument('--seconds', type=float, help='how long the preview may be, tail included (default 30; at most 240)')
    p = command('install', cmd_install, 'write an effect to a slot of the pedal (asks first)')
    p.add_argument('effect', nargs='?', help='an effect of this workspace, or a .vfx file')
    p.add_argument('--slot')
    p.add_argument('--list', action='store_true', help='what the slots hold')
    p.add_argument('--restart', action='store_true', help='restart the pedal (after the write, or alone): the new effect is listed')
    p.add_argument('--port', help="the MIDI port (default: the target's)")
    p.add_argument('--target', default='gp150', choices=('gp150', 'pocketmaster', 'gp50', 'ampero2-stage'))
    p.add_argument('--yes', action='store_true', help='the person confirmed the write or the restart')
    p.add_argument('--overwrite', action='store_true', help='the person confirmed replacing what the slot holds')
    p = command('login', cmd_login, 'sign in with your marketplace account (in the browser)')
    p.add_argument('--wait', type=int, default=600, help='seconds to wait for the confirmation')
    p.add_argument('--no-browser', action='store_true')
    p.add_argument('--port', type=int, default=0, help='the local port (for an SSH tunnel)')
    command('whoami', cmd_whoami, 'the account this tool publishes with')
    command('logout', cmd_logout, 'sign out of this computer')
    p = command('publish', cmd_publish, 'publish an effect on the marketplace (asks first)')
    p.add_argument('effect')
    p.add_argument('--target', help='the pedal of a port or of a --derived effect')
    p.add_argument('--derived', action='store_true',
                   help='a downloaded effect whose code you changed: a new publication of yours, linked to the original')
    p.add_argument('--description')
    p.add_argument('--price', type=float)
    p.add_argument('--channel', choices=('community', 'verified'), default='community',
                   help='community (default): on the shelf at once, no review; verified: reviewed first')
    p.add_argument('--license', help='publish the source under this licence; "" keeps it private')
    p.add_argument('--tested-on-device', action='store_true', help='the person says they heard it on the pedal')
    p.add_argument('--dry-run', action='store_true')
    p.add_argument('--yes', action='store_true', help='the person confirmed the submission')
    p = command('download', cmd_download, "an effect of the marketplace, to port it; without an id, the list")
    p.add_argument('publication', nargs='?')
    p.add_argument('--name', help='the folder under effects/')
    command('status', cmd_status, 'your submissions and what was decided')
    p = command('withdraw', cmd_withdraw, 'take back a pending submission')
    p.add_argument('submission')
    p.add_argument('--yes', action='store_true')
    return ap


def main(argv=None):
    a = parser().parse_args(argv)
    try:
        if a.json:                                  # only the result goes to stdout
            with contextlib.redirect_stdout(sys.stderr):
                data, text = a.fn(a)
        else:
            data, text = a.fn(a)
    except (SdkError, OSError, urllib.error.HTTPError) as e:
        if a.json:
            print(json.dumps({'ok': False, 'error': str(e)}))
        else:
            print('error: %s' % e, file=sys.stderr)
        return 1
    print(json.dumps(data, indent=2, ensure_ascii=False) if a.json else text)
    return 0 if data.get('ok') else 1
