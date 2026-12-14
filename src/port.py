# SPDX-License-Identifier: MIT
"""Somebody's published open-source effect, brought to this computer and sent back built for one more pedal (a PORT).

    download  an open source is public (the listing and effect.c): no sign-in. A private one only for an account with
              `fwdev`, which reads it from the author's approved submission (the rules decide, not this file)
    pack      the same publication and version, the same source byte for byte, one build for a target it does not have

A port never changes the effect: the author, the price, the licence and the other builds stay as they are, and only an
administrator publishes it. A changed source is not a port: it is a new publication of whoever changed it, linked to the
original (`derivedFrom`, see derived_from). In the effect folder, port.json says which publication it came from.
"""
import base64
import hashlib
import json
import os
import re
import shutil
import urllib.error
import urllib.parse

from . import SdkError, build as builds, marketplace, package, workspace as ws

FILE = 'port.json'
SOURCE_MAX = 1024 * 1024
PREVIEW_MAX = 8 * 1024 * 1024
PUBID = re.compile(r'^[a-z0-9][a-z0-9-]{0,63}$')
_PART = re.compile(r'^/\* ==== (.*?) ==== \*/\n', re.M)
_SOURCE_NAME = re.compile(r'^[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}\.[ch]$')


def _document(settings, path):
    return '%sprojects/%s/databases/(default)/documents/%s' % (settings.firestore, settings.project, path)


def listings(settings, private=False):
    """the open-source publications; with `private` (for `fwdev`), all of them"""
    out, page = [], ''
    while True:
        try:
            found = marketplace.request(_document(settings, 'effects') + '?pageSize=300' + page)
        except urllib.error.HTTPError as e:
            raise SdkError('the marketplace refused the list (%d)' % e.code)
        for d in found.get('documents', []):
            e = dict(marketplace.decode(d), id=d['name'].rsplit('/', 1)[1])
            if e.get('openSource') or private:
                out.append(e)
        if not found.get('nextPageToken'):
            return sorted(out, key=lambda e: e['id'])
        page = '&pageToken=' + urllib.parse.quote(found['nextPageToken'], safe='')


def listing(settings, pubid):
    if not PUBID.match(pubid):
        raise SdkError('not a publication id: %r (see "vfx-sdk download")' % pubid)
    try:
        e = marketplace.decode(marketplace.request(_document(settings, 'effects/' + pubid)))
    except urllib.error.HTTPError as x:
        if x.code == 404:
            raise SdkError('nothing is published as %s' % pubid)
        raise SdkError('the marketplace refused it (%d)' % x.code)
    return dict(e, id=pubid)


def targets_of(e):
    return e.get('targets') or [e['target']]


def _published(settings, e, name, limit):
    path = 'published/%s/v%d/%s' % (e['id'], int(e['version']), name)
    try:
        data = marketplace.request('%s/%s?alt=media' % (settings.storage, urllib.parse.quote(path, safe='')), raw=True)
    except urllib.error.HTTPError as x:
        raise SdkError('%s could not be downloaded (%d)' % (path, x.code))
    if len(data) > limit:
        raise SdkError('%s is too large' % path)
    return data


def source_of(settings, e, session=None):
    """effect.c of the listed version. `session`: who is signed in, needed for a private source"""
    if e.get('openSource') and (e.get('files') or {}).get('source'):
        return _published(settings, e, 'effect.c', SOURCE_MAX)
    if not session or not session.fwdev:
        raise SdkError('%s does not publish its source: only an account with `fwdev` reads it: '
                       '"vfx-sdk login", or ask for it with "Solicitar Acesso" on the marketplace' % e['id'])
    fb = session.fb
    for s in fb.query('submissions', pubId=e['id'], status='approved'):
        if not s.get('port') and s.get('version') == e['version'] and s.get('authorId') == e.get('authorId'):
            path = urllib.parse.quote('submissions/%s/%s/effect.c' % (s['authorId'], s['id']), safe='')
            try:
                return fb.call('%s/%s?alt=media' % (fb.s.storage, path), scheme='Firebase', raw=True)
            except urllib.error.HTTPError as x:
                raise SdkError('the source of %s could not be downloaded (%d)' % (e['id'], x.code))
    raise SdkError('the source of %s is not on the marketplace any more' % e['id'])


def split_sources(text):
    """the inverse of package.source_text -> {file name: content}. The names come from somebody else: only plain C names"""
    marks = list(_PART.finditer(text))
    if not marks or marks[0].start() != 0:
        return {'effect.c': text}
    out = {}
    for n, m in enumerate(marks):
        end = marks[n + 1].start() if n + 1 < len(marks) else len(text)
        name = m.group(1)
        if not _SOURCE_NAME.match(name) or name in out:
            raise SdkError('the published source names a file this tool does not write: %r' % name)
        out[name] = text[m.end():end][:-1]                              # source_text adds one newline to each
    return out


def download(settings, work, pubid, name=None, session=None):
    """-> (folder of the new effect, the listing)"""
    e = listing(settings, pubid)
    files = split_sources(source_of(settings, e, session).decode('utf-8'))
    name = name or re.sub(r'-[0-9a-f]{6}$', '', pubid)[:40].strip('-')
    if not ws.NAME.match(name):
        raise SdkError('a name is up to 40 of a-z, 0-9 and "-": give one with --name')
    folder = os.path.join(work.effects, name)
    if os.path.exists(folder):
        raise SdkError('%s already exists: give another --name' % folder)
    known = builds.targets()
    manifest = {'manifest': 2, 'sources': [n for n in files if n.endswith('.c')], 'id': e['fxid'], 'name': e['name'],
                'targets': {t: {} for t in targets_of(e) if t in known}}
    os.makedirs(folder)
    for filename, text in files.items():
        with open(os.path.join(folder, filename), 'w', encoding='utf-8', newline='') as f:
            f.write(text)
    package._write_json(os.path.join(folder, 'manifest.json'), manifest)
    if not e.get('openSource'):                                         # somebody's private code stays out of git
        with open(os.path.join(folder, '.gitignore'), 'w', encoding='utf-8') as f:
            f.write('*\n')
    package._write_json(os.path.join(folder, FILE), {
        'pubId': pubid, 'version': int(e['version']), 'name': e['name'], 'author': e.get('author'), 'license': e.get('license')})
    return folder, e


def origin(effect_dir):
    """port.json of a downloaded effect, or None"""
    return package._json(os.path.join(effect_dir, FILE))


def _same_source(effect_dir, published):
    theirs = split_sources(published.decode('utf-8'))
    mine = {n for n in os.listdir(effect_dir) if n.endswith(('.c', '.h'))}
    changed = sorted(mine.symmetric_difference(theirs))
    for name in sorted(mine & set(theirs)):
        with open(os.path.join(effect_dir, name), 'rb') as f:
            if os.path.islink(os.path.join(effect_dir, name)) or f.read() != theirs[name].encode('utf-8'):
                changed.append(name)
    if changed:
        raise SdkError('a port keeps the published source as it is, and these differ: %s. With changed code it is a new '
                       'publication of yours, linked to this one: "vfx-sdk publish --derived"' % ', '.join(changed))


COPYLEFT = ('GPL', 'LGPL', 'AGPL', 'MPL')


def derived_from(settings, effect_dir):
    """the link of a new publication to the open-source one it was made from, after what makes it new is checked"""
    came = origin(effect_dir)
    if not came:
        raise SdkError('--derived is for an effect brought by "download" (no %s)' % FILE)
    e = listing(settings, came['pubId'])
    if not e.get('openSource'):
        raise SdkError('%s has a private source: it can be ported as it is, not republished as another effect' % e['id'])
    try:
        _same_source(effect_dir, source_of(settings, e))
    except SdkError:
        pass
    else:
        raise SdkError('the source is the published one: that is a port ("vfx-sdk publish --target <pedal>")')
    mine = builds.authoring(effect_dir).get('id')
    if int(mine, 16) == int(e['fxid'], 16):
        raise SdkError('a new publication has its own id: change "id" in manifest.json (for example "%s"), build and '
                       'preview again' % ws.new_id())
    return {'pubId': e['id'], 'version': came['version'], 'name': e['name'], 'author': e.get('author'),
            'authorId': e.get('authorId'), 'license': e['license']}


def licence_for(link, asked):
    """the licence of a derived publication: the original's unless another is given, which copyleft does not allow"""
    if link['license'].startswith(COPYLEFT) and asked not in (None, link['license']):
        raise SdkError('%s is %s: what is made from it keeps that licence' % (link['name'], link['license']))
    return asked or link['license']


def _same_knobs(listed, built):
    """a smaller pedal may drop the last knobs and lower a maximum; anything else is another effect"""
    theirs = {p['name']: p for p in listed}
    for p in built:
        q = theirs.get(p['name'])
        if (q is None or p['min'] != q['min'] or p['max'] > q['max']
                or p['default'] != min(q['default'], p['max'])):
            raise SdkError('the knob "%s" is not the published one (%s): adjust "params" of this target in manifest.json'
                           % (p['name'], ', '.join('%s %g..%g = %g' % (k['name'], k['min'], k['max'], k['default'])
                                                   for k in listed)))


def pack(settings, effect_dir, out_dir, target=None, tested=False, session=None):
    """-> (meta, {file name: bytes}), also written to out_dir. Nothing of the author's listing is taken from this computer"""
    effect_dir = os.path.abspath(effect_dir)
    came = origin(effect_dir)
    if not came:
        raise SdkError('this effect was not downloaded from the marketplace (no %s)' % FILE)
    e = listing(settings, came['pubId'])
    if int(e['version']) != came['version']:
        raise SdkError('the author published version %d and this folder has version %d: download it again'
                       % (int(e['version']), came['version']))
    have, wanted = targets_of(e), list(builds.authoring(effect_dir).get('targets', {}))
    missing = [t for t in wanted if t not in have]
    if target is None:
        if len(missing) != 1:
            raise SdkError('give --target: one that manifest.json has and the publication does not (%s)'
                           % (', '.join(missing) or 'none yet: add it to "targets"'))
        target = missing[0]
    if target in have:
        raise SdkError('%s already has a build for %s' % (came['pubId'], target))
    if target not in builds.targets():
        raise SdkError('unknown target: %s' % target)
    source = source_of(settings, e, session)
    _same_source(effect_dir, source)

    shutil.rmtree(out_dir, ignore_errors=True)
    os.makedirs(out_dir)
    out = builds.build(effect_dir, out_dir, [target])
    if not out['file']:
        raise SdkError('it does not build for the %s: %s' % (target, out['targets'][0]['message']))
    manifest, raw = builds.container(out['file'], target)
    with open(out['file'], 'rb') as f:
        vfx = f.read()
    os.remove(out['file'])
    if int(manifest['id'], 16) != int(e['fxid'], 16):
        raise SdkError('the id must stay %s, the published one (manifest.json)' % e['fxid'])
    _same_knobs(e.get('params') or [], manifest['params'])
    shown = {k: v for k, v in json.loads(vfx).items() if k != 'builds'}
    files = {'vfx': target + '.vfx', 'preview': 'preview.mp3', 'manifest': 'manifest.json', 'source': 'effect.c'}
    data = {files['vfx']: vfx, 'effect.c': source,
            'preview.mp3': _published(settings, e, e['files']['preview'], PREVIEW_MAX),       # the listing's own sound
            'manifest.json': json.dumps(shown, indent=2, ensure_ascii=False).encode('utf-8')}
    flags = [] if tested else [package.UNTESTED]
    profile = builds.targets()[target]
    meta = {k: e.get(k) for k in ('name', 'slot', 'fxid', 'description', 'price', 'openSource', 'license', 'knobs',
                                  'params', 'di')}
    meta.update({
        'pubId': came['pubId'], 'target': target, 'targets': [target],
        'port': {'target': target, 'author': e.get('author'), 'authorId': e.get('authorId')},
        'dsp': manifest.get('cost'), 'flashKB': round(len(raw) / 1024, 2), 'ramKB': None,
        'preview': e.get('previewInfo'), 'sha256': hashlib.sha256(raw).hexdigest(), 'files': files, 'flags': flags,
        'pedals': [p['model'] for p in profile['firmware']],
    })
    for filename, content in data.items():
        with open(os.path.join(out_dir, filename), 'wb') as f:
            f.write(content)
    package._write_json(os.path.join(out_dir, 'meta.json'), meta)
    return meta, data
