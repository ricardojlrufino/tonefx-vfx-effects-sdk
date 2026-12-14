# SPDX-License-Identifier: MIT
"""The package of a submission: <target>.vfx, preview.mp3, manifest.json, effect.c and what is said about them.

Packing builds and runs the effect's code; sending (marketplace.submit) only reads these files.

In the effect folder:
    publish.json       what the author says: {"description", "price", "license" (null = the source stays private)}
    publication.json   the id of the listing, written once: keep it with the effect, every new version uses it
    cover.webp         optional picture of the pedal (at most 100 KB)
"""
import base64
import hashlib
import json
import os
import re
import secrets
import shutil

from . import SdkError, build as builds, preview

PRICE_MAX = 999.99
# the licences the marketplace lists (fx-studio, package.py)
LICENSES = ('MIT', 'Apache-2.0', 'BSD-2-Clause', 'BSD-3-Clause', 'ISC', 'MPL-2.0', 'GPL-2.0-or-later', 'GPL-3.0-or-later',
            'LGPL-3.0-or-later', 'AGPL-3.0-or-later', 'CC0-1.0', 'Unlicense',
            'GPL-2.0-only', 'GPL-3.0-only', 'LGPL-3.0-only', 'AGPL-3.0-only')      # published ones carry these too
DESC_MIN, DESC_MAX = 10, 1000
COVER, COVER_MAX = 'cover.webp', 100 * 1024
# characters that make code read differently from what it is (bidi overrides) or hide it; the reviewer must see them flagged
_SUSPECT = re.compile('[‪-‮⁦-⁩​-‏⁠﻿\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')
UNTESTED = 'not tested on the pedal (as declared by the author)'


def _json(path, default=None):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def _write_json(path, data):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write('\n')


def details(effect_dir, description=None, price=None, license=None):
    """publish.json of the effect, updated with what was given and checked. license '' = private source"""
    path = os.path.join(effect_dir, 'publish.json')
    d = dict({'description': '', 'price': 0, 'license': None}, **(_json(path) or {}))
    before = dict(d)
    if description is not None:
        d['description'] = description
    if price is not None:
        d['price'] = price
    if license is not None:
        d['license'] = license or None
    d['description'] = ' '.join(str(d['description']).split())
    if not DESC_MIN <= len(d['description']) <= DESC_MAX:
        raise SdkError('give a description of %d to %d characters (--description)' % (DESC_MIN, DESC_MAX))
    if not isinstance(d['price'], (int, float)) or not 0 <= d['price'] <= PRICE_MAX:
        raise SdkError('the price goes from 0 to %.2f' % PRICE_MAX)
    d['price'] = round(d['price'], 2)
    if d['license'] is not None and d['license'] not in LICENSES:
        raise SdkError('a licence is one of %s' % ', '.join(LICENSES))
    if d != before or not os.path.isfile(path):
        _write_json(path, d)
    return d


def publication_id(effect_dir, name):
    path = os.path.join(effect_dir, 'publication.json')
    found = _json(path)
    if found:
        return found['id']
    slug = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')[:40] or 'efeito'
    pubid = '%s-%s' % (slug, secrets.token_hex(3))
    _write_json(path, {'id': pubid})
    return pubid


def source_text(effect_dir, sources):
    """what the reviewer reads (and the public, when the source is open): every C file that makes the effect"""
    paths = [os.path.normpath(os.path.join(effect_dir, s)) for s in sources]
    paths += [os.path.join(effect_dir, n) for n in sorted(os.listdir(effect_dir)) if n.endswith(('.c', '.h'))]
    out, seen = [], set()
    for path in paths:
        if path in seen:
            continue
        seen.add(path)
        # only C sources: a manifest must not be able to put another file of this computer into a submission
        if not path.endswith(('.c', '.h')) or os.path.islink(path):
            raise SdkError('%s: a source is a .c or .h file, not a link' % path)
        with open(path, encoding='utf-8', errors='replace') as f:
            out.append((os.path.basename(path), f.read()))
    return out[0][1] if len(out) == 1 else ''.join('/* ==== %s ==== */\n%s\n' % x for x in out)


def pack(effect_dir, workspace_build, out_dir, tested=False, target=None, derived=None, **said):
    """-> (meta, {file name: bytes}), also written to out_dir. `tested`: the author says they heard it on the pedal.
    The pedal is the one previewed; `derived`: the publication this one was made from (port.derived_from)"""
    effect_dir = os.path.abspath(effect_dir)
    name = os.path.basename(effect_dir)
    d = details(effect_dir, **said)
    heard = os.path.join(workspace_build, 'preview')
    info, mp3 = _json(os.path.join(heard, name + '.json')), os.path.join(heard, name + '.mp3')
    stale = 'run "vfx-sdk preview %s" and let the author listen to it first' % name
    if not info or not os.path.isfile(mp3):
        raise SdkError(stale)
    shutil.rmtree(out_dir, ignore_errors=True)
    os.makedirs(out_dir)
    heard_on = info.get('target', preview.TARGET)
    if target and target != heard_on:
        raise SdkError('the preview was made for %s: run "vfx-sdk preview %s --target %s" and listen to it'
                       % (heard_on, name, target))
    target = heard_on
    path, manifest, raw = preview.built(effect_dir, out_dir, target)
    sha = hashlib.sha256(raw).hexdigest()
    if info['sha256'] != sha:
        raise SdkError('the effect changed since the preview: ' + stale)
    with open(path, 'rb') as f:
        vfx = f.read()
    doc = json.loads(vfx)
    os.remove(path)
    text = source_text(effect_dir, builds.authoring(effect_dir)['sources'])
    profile = builds.targets()[target]
    files = {'vfx': target + '.vfx', 'preview': 'preview.mp3', 'manifest': 'manifest.json', 'source': 'effect.c'}
    with open(mp3, 'rb') as f:
        sound = f.read()
    shown = {k: v for k, v in doc.items() if k != 'builds'}
    data = {files['vfx']: vfx, 'preview.mp3': sound, 'effect.c': text.encode('utf-8'),
            'manifest.json': json.dumps(shown, indent=2, ensure_ascii=False).encode('utf-8')}
    flags = [] if tested else [UNTESTED]
    if _SUSPECT.search(text + d['description']):
        flags.append('invisible characters in the code or in the description')
    params = [{k: p.get(k) for k in ('name', 'min', 'max', 'default')} for p in manifest['params']]
    meta = {
        'pubId': publication_id(effect_dir, manifest['name']), 'name': manifest['name'], 'slot': manifest['menu'],
        'fxid': '0x%08x' % int(manifest['id'], 16), 'target': target, 'description': d['description'],
        'price': d['price'], 'openSource': bool(d['license']), 'license': d['license'],
        'knobs': [p['name'] for p in params], 'params': params, 'dsp': manifest.get('cost'),
        'flashKB': round(len(raw) / 1024, 2), 'ramKB': round(info['bufferBytes'] / 1024, 2) if info['bufferBytes'] else None,
        'sha256': sha, 'preview': info['preview'], 'di': info['di'], 'files': files, 'flags': flags,
        'pedals': [p['model'] for p in profile['firmware']],
    }
    if derived:
        meta['derivedFrom'] = derived
    cover = os.path.join(effect_dir, COVER)
    if os.path.isfile(cover):
        with open(cover, 'rb') as f:
            picture = f.read(COVER_MAX + 1)
        if len(picture) > COVER_MAX:
            raise SdkError('cover.webp is over %d KB' % (COVER_MAX // 1024))
        files['cover'], data[COVER] = COVER, picture
        meta['coverSha256'] = hashlib.sha256(picture).hexdigest()
    for filename, content in data.items():
        with open(os.path.join(out_dir, filename), 'wb') as f:
            f.write(content)
    _write_json(os.path.join(out_dir, 'meta.json'), meta)
    return meta, data
