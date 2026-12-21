# SPDX-License-Identifier: MIT
"""Signing this tool in with the person's marketplace account, and using that sign-in.

`login` listens on 127.0.0.1, opens the marketplace in the browser with the port and a one-time `state`, and the person
signs in there and confirms. The page posts their refresh token to this computer; no password is typed here and nobody
copies a token. It is a FULL sign-in of that account (the same access the person has), kept in credentials.json, which
only the user reads; `logout` deletes it.
"""
import hmac
import json
import os
import secrets
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

from . import SdkError
from .marketplace import Firebase, Settings

NOT_IN = 'not signed in: run "vfx-sdk login"'
MAX_BODY = 8192


def config_dir():
    return (os.environ.get('VFX_SDK_CONFIG_DIR')
            or os.path.join(os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config'), 'tonefx-vfx'))


def _path():
    return os.path.join(config_dir(), 'credentials.json')


def load(settings):
    try:
        with open(_path(), encoding='utf-8') as f:
            data = json.load(f)
    except (FileNotFoundError, ValueError):
        return None
    return data if data.get('project') == settings.project else None


def save(data):
    os.makedirs(config_dir(), mode=0o700, exist_ok=True)
    fd = os.open(_path(), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        json.dump(data, f)


class Session:
    def __init__(self, fb, name, publish, fwdev=False, verified=False):
        self.fb, self.owner, self.name, self.publish, self.fwdev = fb, fb.uid, name, publish, fwdev
        self.verified = verified

    def as_dict(self):
        return {'owner': self.owner, 'name': self.name, 'canPublish': self.publish, 'canVerified': self.verified,
                'fwDev': self.fwdev,
                'emailConfirmed': self.fb.confirmed}


def _session(fb):
    profile = fb.get('users/' + fb.uid) or {}
    access = fb.get('access/' + fb.uid) or {}
    return Session(fb, (profile.get('name') or 'Creator')[:60], 'publish' in access.get('features', []),
                   'fwdev' in access.get('features', []), 'verified' in access.get('features', []))


def session():
    """-> who publishes. VFX_SDK_REFRESH_TOKEN (an account of an automation) comes before the saved sign-in"""
    settings = Settings()
    token = os.environ.get('VFX_SDK_REFRESH_TOKEN')
    if not token:
        saved = load(settings)
        if not saved:
            raise SdkError(NOT_IN)
        token = saved['refresh_token']
    return _session(Firebase(settings, token))


def page(ok, text):
    """what the browser shows after the post: one centred card, green when signed in, red when refused"""
    title, _, detail = text.partition('. ' if ok else ': ')
    color, mark = ('#22c55e', '&#10003;') if ok else ('#ef4444', '&#10007;')
    return ('<!DOCTYPE html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            '<title>vfx-sdk</title><style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#0f1115;'
            'color:#e5e7eb;font:16px/1.5 system-ui,sans-serif}main{margin:16px;padding:40px 48px;max-width:420px;'
            'text-align:center;background:#171a21;border:1px solid %(color)s55;border-radius:16px}'
            'i{display:grid;place-items:center;width:72px;height:72px;margin:0 auto 20px;border-radius:50%%;'
            'background:%(color)s22;color:%(color)s;font:normal 40px/1 system-ui}h1{margin:0 0 8px;font-size:24px;'
            'color:%(color)s}p{margin:0}</style><main><i>%(mark)s</i><h1>%(title)s</h1><p>%(detail)s</p></main></html>'
            % {'color': color, 'mark': mark, 'title': title.rstrip('.'), 'detail': detail[:1].upper() + detail[1:]})


class _Callback(BaseHTTPRequestHandler):
    """the one request the marketplace page sends: a form post with `state` and `token`"""
    timeout = 10                                        # a connection that says nothing does not hold the login

    def do_POST(self):
        server = self.server
        try:
            length = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            length = 0
        if self.path != '/callback' or not 0 < length <= MAX_BODY:
            return self.answer(403, 'Request refused: it is not the sign-in form.')
        # from https to http://127.0.0.1 the browser sends "null" as Origin (the site's referrer policy), so what proves
        # the post comes from this login is `state`; another site's own origin is still turned away
        if self.headers.get('Origin') not in server.origins:
            return self.answer(403, 'Request refused: it does not come from the marketplace.')
        form = urllib.parse.parse_qs(self.rfile.read(length).decode('ascii', 'replace'))
        if not hmac.compare_digest(form.get('state', [''])[0].encode(), server.state.encode()):
            return self.answer(403, 'Request refused: this link is not the one of the sign-in in progress.')
        server.token = form.get('token', [''])[0] or None
        self.answer(200 if server.token else 400, 'Signed in. You can close this browser tab and go back to the terminal.' if server.token else 'Request refused: the sign-in is missing.')

    def answer(self, status, text):
        body = page(status == 200, text).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def login(say, wait=600, open_browser=True, port=0):
    """-> the Session. Blocks until the person confirms on the page, at most `wait` seconds"""
    settings = Settings()
    try:
        server = HTTPServer(('127.0.0.1', port), _Callback)
    except OSError as e:
        raise SdkError('cannot listen on 127.0.0.1:%d: %s' % (port, e))
    with server:
        origin = urllib.parse.urlsplit(settings.site)
        server.origins = {'%s://%s' % (origin.scheme, origin.netloc), 'null'}
        server.state, server.token = secrets.token_urlsafe(24), None
        url = '%s/#/cli-login?port=%d&state=%s' % (settings.site, server.server_address[1], server.state)
        say('To sign in, open this address on this computer, sign in and confirm:\n\n    %s\n' % url)
        if open_browser:
            webbrowser.open(url)
        end = time.monotonic() + wait
        while server.token is None:
            left = end - time.monotonic()
            if left <= 0:
                raise SdkError('nobody confirmed the sign-in in time: run "vfx-sdk login" again')
            server.timeout = min(left, 1.0)
            server.handle_request()
    fb = Firebase(settings, server.token)               # it must be a sign-in the marketplace accepts
    found = _session(fb)
    save({'project': settings.project, 'refresh_token': server.token})
    return found


def logout():
    """forget the sign-in kept on this computer -> True when there was one"""
    try:
        os.remove(_path())
    except FileNotFoundError:
        return False
    return True
