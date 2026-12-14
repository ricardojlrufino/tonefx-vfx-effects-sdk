# SPDX-License-Identifier: MIT
"""The ToneFX marketplace (Firebase, no server of its own) as the SDK talks to it: the same documents and files the
web pages send. firestore.rules and storage.rules decide what is allowed; nothing here is trusted by anybody.

Security: the values below are the PUBLIC web configuration of the project (every visitor of the site gets them); on
their own they allow nothing. This SDK holds no key of the marketplace and never receives a password: it uses the
sign-in of the person who publishes, which they hand over in their browser (login.py).

For tests, VFX_SDK_EMULATOR=1 points everything to the local Firebase emulators
(VFX_SDK_EMULATOR_PORTS="auth,firestore,storage", default 9099,8080,9199; VFX_SDK_PROJECT; VFX_SDK_SITE).
"""
import hashlib
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request

from . import SdkError

API_KEY = 'AIzaSyAEEsAi3PvrRhMwhXBlhtB845_dA-RLVJs'
PROJECT = 'tonefx-marketplace'
SITE = 'https://tonefx-marketplace.web.app'
ACCESS_HELP = 'ask for publishing access with the "Solicitar Acesso" button of the marketplace'


class Settings:
    def __init__(self):
        self.emulator = os.environ.get('VFX_SDK_EMULATOR') == '1'
        self.project = os.environ.get('VFX_SDK_PROJECT') or PROJECT
        self.site = (os.environ.get('VFX_SDK_SITE') or SITE).rstrip('/')
        self.bucket = self.project + '.firebasestorage.app'
        self.api_key = 'emulator' if self.emulator else API_KEY
        ports = [int(x) for x in os.environ.get('VFX_SDK_EMULATOR_PORTS', '9099,8080,9199').split(',')]

        def host(port, real):
            return 'http://127.0.0.1:%d/%s' % (port, real) if self.emulator else 'https://' + real
        self.auth = host(ports[0], 'identitytoolkit.googleapis.com') + '/v1'
        self.token = host(ports[0], 'securetoken.googleapis.com') + '/v1/token'
        self.firestore = ('http://127.0.0.1:%d' % ports[1] if self.emulator else 'https://firestore.googleapis.com') + '/v1/'
        self.storage = (('http://127.0.0.1:%d' % ports[2] if self.emulator else 'https://firebasestorage.googleapis.com')
                        + '/v0/b/%s/o' % self.bucket)


def request(url, data=None, kind='application/json', headers=None, method=None, raw=False):
    """-> the JSON reply (or the bytes); HTTPError goes to the caller, no connection is an SdkError"""
    head = dict(headers or {}, **({'Content-Type': kind} if data is not None else {}))
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=head, method=method), timeout=60) as r:
            body = r.read()
    except urllib.error.HTTPError:
        raise
    except urllib.error.URLError as e:
        raise SdkError('no connection to the marketplace: %s' % e.reason)
    return body if raw else json.loads(body or b'{}')


class Firebase:
    def __init__(self, settings, refresh_token):
        self.s = settings
        self.docs = 'projects/%s/databases/(default)/documents' % settings.project
        body = urllib.parse.urlencode({'grant_type': 'refresh_token', 'refresh_token': refresh_token}).encode()
        try:
            token = request('%s?key=%s' % (settings.token, settings.api_key), body, 'application/x-www-form-urlencoded')
        except urllib.error.HTTPError as e:
            raise SdkError('the saved sign-in is no longer valid (%d): run "vfx-sdk logout" and "vfx-sdk login"' % e.code)
        self.token, self.uid = token['id_token'], token['user_id']

    def call(self, url, data=None, kind='application/json', method=None, scheme='Bearer', raw=False, extra=None):
        return request(url, data, kind, dict(extra or {}, Authorization='%s %s' % (scheme, self.token)), method, raw)

    def get(self, path):
        """the fields of a document, None when there is none"""
        try:
            return decode(self.call(self.s.firestore + self.docs + '/' + path))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise

    def query(self, collection, **equal):
        filters = [{'fieldFilter': {'field': {'fieldPath': k}, 'op': 'EQUAL', 'value': encode(v)}} for k, v in equal.items()]
        where = filters[0] if len(filters) == 1 else {'compositeFilter': {'op': 'AND', 'filters': filters}}
        body = {'structuredQuery': {'from': [{'collectionId': collection}], 'where': where}}
        rows = self.call(self.s.firestore + self.docs + ':runQuery', json.dumps(body).encode())
        return [decode(r['document']) for r in rows if 'document' in r]

    def commit(self, *writes):
        """writes: (path, fields, only these fields or None to set the whole document), all or nothing"""
        out = []
        for path, fields, only in writes:
            w = {'update': {'name': '%s/%s' % (self.docs, path), 'fields': {k: encode(v) for k, v in fields.items()}}}
            if only:
                w['updateMask'] = {'fieldPaths': only}
            out.append(w)
        self.call(self.s.firestore + self.docs + ':commit', json.dumps({'writes': out}).encode())

    def upload(self, path, data, kind):
        """a new file only (storage.rules): one already there from an earlier try must hold the same bytes"""
        name = urllib.parse.quote(path, safe='')
        edge = 'vfx-' + hashlib.sha256(data).hexdigest()[:32]           # the multipart request of the web SDK
        meta = json.dumps({'name': path, 'contentType': kind})
        body = ('--%s\r\nContent-Type: application/json; charset=utf-8\r\n\r\n%s\r\n--%s\r\nContent-Type: %s\r\n\r\n'
                % (edge, meta, edge, kind)).encode() + data + ('\r\n--%s--' % edge).encode()
        try:
            self.call('%s?name=%s' % (self.s.storage, name), body, 'multipart/related; boundary=' + edge, scheme='Firebase',
                      extra={'X-Goog-Upload-Protocol': 'multipart'})
        except urllib.error.HTTPError as e:
            if e.code != 403:
                raise
            try:
                same = self.call('%s/%s?alt=media' % (self.s.storage, name), scheme='Firebase', raw=True) == data
            except urllib.error.HTTPError:
                same = False
            if not same:
                raise SdkError('the upload of %s was refused: no permission to publish, or the file exists with other content' % path)


def encode(v):
    if v is None:
        return {'nullValue': None}
    if isinstance(v, bool):
        return {'booleanValue': v}
    if isinstance(v, int):
        return {'integerValue': str(v)}
    if isinstance(v, float):
        return {'doubleValue': v}
    if isinstance(v, str):
        return {'stringValue': v}
    if isinstance(v, list):
        return {'arrayValue': {'values': [encode(x) for x in v]}}
    return {'mapValue': {'fields': {k: encode(x) for k, x in v.items()}}}


def decode(document):
    """the fields of a REST document; a timestamp stays as its text"""
    def value(v):
        (kind, x), = v.items()
        if kind == 'integerValue':
            return int(x)
        if kind == 'arrayValue':
            return [value(i) for i in x.get('values', [])]
        if kind == 'mapValue':
            return {k: value(i) for k, i in x.get('fields', {}).items()}
        return x
    return {k: value(v) for k, v in document.get('fields', {}).items()}


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%S+00:00', time.gmtime())


# ---- submissions (the same documents as fx-studio, frontend/src/cloud/publish.ts) --------------------------------

KINDS = (('vfx', 'application/json'), ('preview', 'audio/mpeg'), ('manifest', 'application/json'),
         ('source', 'text/plain'), ('cover', 'image/webp'))


def pending_of(fb, owner):
    return int((fb.get('quota/' + owner) or {}).get('pending', 0))


def submissions(fb, owner, pubid=None):
    found = fb.query('submissions', authorId=owner, **({'pubId': pubid} if pubid else {}))
    return sorted(found, key=lambda s: (s['pubId'], s['version']))


def withdraw(fb, owner, sid):
    """a pending submission, and the queue counter with it"""
    writes = [('submissions/' + sid, {'status': 'withdrawn', 'reviewedAt': now()}, ['status', 'reviewedAt'])]
    pending = pending_of(fb, owner)
    if pending > 0:
        writes.append(('quota/' + owner, {'pending': pending - 1, 'last': sid}, None))
    fb.commit(*writes)


def submit(fb, owner, author, meta, data, dry=False):
    """one package (meta, {file name: bytes}) into the review queue of `owner` -> what was done, in words"""
    pubid, files = meta['pubId'], meta['files']
    mine = [s for s in submissions(fb, owner, pubid) if not s.get('port')]
    last = next((s for s in reversed(mine) if s['status'] != 'withdrawn'), None)

    def same(s):
        return s['sha256'], s['description'], (s.get('di') or {}).get('alias'), s.get('coverSha256')
    if last and same(last) == same(meta):
        return 'nothing to send: unchanged since v%d (%s)' % (last['version'], last['status'])
    held = fb.get('fxids/%s-%08x' % (meta['slot'].lower(), int(meta['fxid'], 16)))
    if held and held['pubId'] != pubid:
        raise SdkError('the id %s of %s belongs to "%s": change "id" in manifest.json, build and listen again'
                       % (meta['fxid'], meta['slot'], held.get('name')))
    version = 1 + max([s['version'] for s in mine], default=0)
    if dry:
        return 'would send version %d' % version
    for s in mine:
        if s['status'] == 'pending':                                    # the new one replaces it
            withdraw(fb, owner, s['id'])
    sid = '%s.v%d' % (pubid, version)
    for key, kind in KINDS:
        if files.get(key):
            fb.upload('submissions/%s/%s/%s' % (owner, sid, files[key]), data[files[key]], kind)
    doc = dict(meta, id=sid, version=version, status='pending', reason=None, authorId=owner, authorName=author, createdAt=now())
    fb.commit(('submissions/' + sid, doc, None), ('quota/' + owner, {'pending': pending_of(fb, owner) + 1, 'last': sid}, None))
    return 'sent version %d for review' % version


def submit_port(fb, owner, author, meta, data, dry=False):
    """a build for one more pedal of somebody's publication: same version, its own place in the queue"""
    pubid, target, files = meta['pubId'], meta['port']['target'], meta['files']
    version = int(fb.get('effects/' + pubid)['version'])
    mine = [s for s in submissions(fb, owner, pubid) if (s.get('port') or {}).get('target') == target]
    pending = [s for s in mine if s['status'] == 'pending']
    if any(s['sha256'] == meta['sha256'] and s['version'] == version for s in pending):
        return 'nothing to send: this port is already waiting for review'
    if dry:
        return 'would send the %s port of version %d' % (target, version)
    for s in pending:
        withdraw(fb, owner, s['id'])
    sid = '%s.v%d.%s.%s' % (pubid, version, target, secrets.token_hex(4))        # a refused try keeps its own
    for key, kind in KINDS:
        if files.get(key):
            fb.upload('submissions/%s/%s/%s' % (owner, sid, files[key]), data[files[key]], kind)
    doc = dict(meta, id=sid, version=version, status='pending', reason=None, authorId=owner, authorName=author, createdAt=now())
    fb.commit(('submissions/' + sid, doc, None), ('quota/' + owner, {'pending': pending_of(fb, owner) + 1, 'last': sid}, None))
    return 'sent the %s port of version %d for review' % (target, version)
