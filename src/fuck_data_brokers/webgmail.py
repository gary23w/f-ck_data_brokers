"""Sending through Gmail with "Sign in with Google": no app password, no mail server to name.

Whoever runs the app registers it once with Google (a free OAuth client: client ID and secret) and gives them through
FDB_GOOGLE_CLIENT_ID and FDB_GOOGLE_CLIENT_SECRET, or in the app's Settings. Each account then presses "Connect Gmail",
agrees on Google's own page, and its letters go out from its own Gmail, filed in its Sent folder like any other mail.
The only permission asked is to send (gmail.send): the app can never read the mailbox. What Google returns is kept in
the account's own folder, readable by nobody else, and "Disconnect" deletes it and tells Google to forget it."""

import base64
import json
import os
import urllib.error
import urllib.parse
import urllib.request

from . import errors, storage

SCOPE = 'https://www.googleapis.com/auth/gmail.send openid email'
AUTH = 'https://accounts.google.com/o/oauth2/v2/auth'
TOKEN = 'https://oauth2.googleapis.com/token'
REVOKE = 'https://oauth2.googleapis.com/revoke'
SEND = 'https://gmail.googleapis.com/gmail/v1/users/me/messages/send'


def client(saved=None):
    """(client ID, secret): the environment first, then what Settings saved."""
    saved = saved or {}
    return (os.environ.get('FDB_GOOGLE_CLIENT_ID') or saved.get('id', ''), os.environ.get('FDB_GOOGLE_CLIENT_SECRET') or saved.get('secret', ''))


def token_file():
    return storage.home() / 'gmail.json'


def connected():
    """The Gmail address this account sends from, or None."""
    try:
        return json.loads(token_file().read_text(encoding='utf-8')).get('email')
    except (OSError, ValueError):
        return None


def auth_url(client_id, redirect, state):
    return AUTH + '?' + urllib.parse.urlencode({'client_id': client_id, 'redirect_uri': redirect, 'response_type': 'code', 'scope': SCOPE,
                                                'access_type': 'offline', 'prompt': 'consent', 'state': state, 'include_granted_scopes': 'true'})


def post(url, fields=None, body=None, bearer=None):
    data = body if body is not None else urllib.parse.urlencode(fields or {}).encode()
    request = urllib.request.Request(url, data=data, method='POST')
    request.add_header('Content-Type', 'application/json' if body is not None else 'application/x-www-form-urlencoded')
    if bearer:
        request.add_header('Authorization', 'Bearer ' + bearer)
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:
            return json.loads(answer.read() or b'{}')
    except urllib.error.HTTPError as problem:
        said = problem.read().decode('utf-8', 'replace')[:400]
        raise GoogleSaid(problem.code, said) from None


class GoogleSaid(Exception):
    def __init__(self, code, text):
        super().__init__('Google answered ' + str(code) + ': ' + text)
        self.code, self.text = code, text


def connect(client_id, secret, code, redirect):
    """Swap the code Google sent back for a lasting permission, and keep it in this account's folder."""
    got = post(TOKEN, {'code': code, 'client_id': client_id, 'client_secret': secret, 'redirect_uri': redirect, 'grant_type': 'authorization_code'})
    if not got.get('refresh_token'):
        raise errors.Oops('Google did not give lasting permission. Press "Connect Gmail" again and allow sending.')
    # The ID token came straight from Google over TLS in this same answer, so its payload is read without checking the signature.
    payload = got.get('id_token', '..').split('.')[1]
    claims = json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)) or b'{}')
    record = {'email': claims.get('email', ''), 'refresh_token': got['refresh_token']}
    with storage.private_output(token_file()) as out:
        out.write(json.dumps(record).encode('utf-8'))
    return record['email']


def disconnect():
    try:
        record = json.loads(token_file().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return
    try:
        post(REVOKE, {'token': record.get('refresh_token', '')})
    except (GoogleSaid, OSError):
        pass  # already revoked or offline: forgetting it here is what matters
    token_file().unlink(missing_ok=True)


def access_token(client_id, secret):
    try:
        record = json.loads(token_file().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        raise errors.Oops('Gmail is not connected for this account. Press "Connect Gmail" in Letters & sending.') from None
    try:
        return post(TOKEN, {'refresh_token': record['refresh_token'], 'client_id': client_id, 'client_secret': secret, 'grant_type': 'refresh_token'})['access_token']
    except GoogleSaid as problem:
        if problem.code in (400, 401):
            raise errors.Oops('Google no longer lets this app send for ' + record.get('email', 'this account') + ' (the permission was removed or ran out). Press "Connect Gmail" again.') from None
        raise


def deliver(token):
    """A function that sends one email message through Gmail and returns the addresses it refused (none: Gmail bounces later, by mail)."""
    def send(message):
        raw = base64.urlsafe_b64encode(bytes(message)).decode()
        try:
            post(SEND, body=json.dumps({'raw': raw}).encode(), bearer=token)
        except GoogleSaid as problem:
            if problem.code == 429 or 'rateLimitExceeded' in problem.text or 'quota' in problem.text.lower():
                from .outbound import SendingLimit
                raise SendingLimit(421, ('Gmail sending limit: ' + problem.text).encode()) from None
            raise errors.Oops('Gmail refused to send: ' + problem.text) from None
        return {}
    return send
