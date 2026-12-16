"""A web app: the whole tool in your browser, one account per email address or user ID.

Each account gets its own folder (its own state, drafts and pages), so several people can share one computer or
server without their letters ever mixing. By default it listens on 127.0.0.1 only; served on a network (--host) it
answers only to the names in FDB_UI_ALLOWED_HOSTS. The first visit sets the app's password (kept hashed in
ui-auth.json), unless FDB_UI_PASSWORD gives it. Passwords for mail are never saved."""

import hashlib
import hmac
import shutil
import time
import urllib.parse
from http.cookies import SimpleCookie

import html
import json
import os
import re
import secrets
import smtplib
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from . import VERSION, commands, errors, formcheck, inbound, laws, outbound, pages, person, records, replies, roster, storage, tracker, webgmail

UI = Path(__file__).resolve().parent / 'ui.html'
EMAIL = re.compile(r'[a-z0-9._%+-]+@[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}')
USER_ID = re.compile(r'[a-z0-9][a-z0-9_-]{0,39}')
BASE = None  # the folder chosen at launch: FDB_HOME, or ~/.fuck_data_brokers


def account_id(value):
    """An account is named by an email address or a short user ID (letters, digits, - and _)."""
    uid = str(value or '').strip().lower()
    if not (EMAIL.fullmatch(uid) or USER_ID.fullmatch(uid)) or '..' in uid:
        raise errors.Oops('An account ID is an email address, or a user ID of up to 40 letters, digits, - and _.')
    return uid


def legacy_email():
    """A state made before accounts existed lives in the base folder itself, and keeps its place."""
    return (((read_state(BASE / 'state.json') or {}).get('profile') or {}).get('email') or '').lower()


def profile_home(uid):
    uid = account_id(uid)
    return BASE if uid == legacy_email() else BASE / 'profiles' / uid


def read_state(file):
    try:
        return json.loads(file.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def list_accounts():
    found = [{'id': legacy_email(), 'legacy': True}] if legacy_email() else []
    found += [{'id': folder.name, 'legacy': False} for folder in sorted((BASE / 'profiles').glob('*')) if folder.is_dir()]
    for account in found:
        profile = (read_state(profile_home(account['id']) / 'state.json') or {}).get('profile') or {}
        account.update(email=profile.get('email', ''), name=profile.get('name', ''), ready=bool(profile))
    return found


def add_account(a):
    uid = account_id(a.get('id'))
    if any(account['id'] == uid for account in list_accounts()):
        raise errors.Oops('There is already an account ' + uid + '.')
    storage.private_folder(BASE / 'profiles' / uid)
    return {'id': uid}


def delete_account(a):
    """Everything of one account goes: its record of what was sent, its drafts and pages. There is no undo."""
    uid = account_id(a.get('id'))
    if str(a.get('confirm', '')).strip().lower() != uid:
        raise errors.Oops('Type the account ID to confirm. Nothing was deleted.')
    if profile_home(uid) == BASE:
        raise errors.Oops('This account was made before accounts existed and lives in the main data folder. Move or delete that folder by hand.')
    folder = BASE / 'profiles' / uid
    if not folder.is_dir():
        raise errors.Oops('No account ' + uid + '.')
    shutil.rmtree(folder)
    return {'deleted': uid}


def queue_items(state):
    out = []
    for item in records.unsent(state):
        link, paste = pages.mail_link(item['to'], item['subject'], item['body'])
        out.append(dict(item, mailto=link, too_long=paste, gmail=pages.gmail_link(item['to'], item['subject'], item['body'])))
    return out


def form_items(state):
    profile = person.need_profile(state)
    return [{'ref': r['ref'], 'broker': state['brokers'][r['broker']]['name'], 'form_page': formcheck.request_form(state, r), 'body': r['body'],
             'what_it_asks': (r.get('form_check') or {}).get('meaning', ''),
             'enter': {'name': profile['name'], 'emails': person.lookup_emails(profile), **{k: profile[k] for k in ('city', 'region', 'country') if profile.get(k)}}}
            for r in state['requests'].values() if records.form_waiting(r)]


def request_detail(state, ref):
    request = state['requests'].get(str(ref).strip())
    if not request:
        raise errors.Oops('No request with reference ' + str(ref) + '.')
    broker = state['brokers'].get(request['broker']) or {}
    return {'ref': request['ref'], 'broker': broker.get('name', request['broker']), 'to': broker.get('email', ''), 'state': tracker.STATE_WORDS.get(request['state'], request['state']),
            'subject': request['subject'], 'body': request['body'], 'log': request.get('log', []), 'their_ref': request.get('their_ref', ''),
            'form': formcheck.request_form(state, request) if records.form_waiting(request) else '', 'waiting': [m for m in state.get('mail', []) if m['ref'] == request['ref']]}


def with_smtp_host(host, action):
    """A provider the tool does not know needs its server named. Kept for this one call only."""
    if not host:
        return action()
    os.environ['FDB_SMTP_HOST'] = host
    try:
        return action()
    finally:
        os.environ.pop('FDB_SMTP_HOST', None)


def yes(value):
    return str(value).strip().lower() in ('yes', 'true', '1', 'on')


def set_up(state, a, uid):
    old = state.get('profile') or {}
    email = str(a.get('email') or uid).strip()
    if EMAIL.fullmatch(uid) and email.lower() != uid:
        raise errors.Oops('This account is its email address. To use another address, add a new account.')
    saved = person.set_profile(state, a.get('name', ''), email, a.get('city', ''), a.get('region', ''), a.get('country', ''), a.get('place', ''),
                               a.get('email2', ''), yes(a.get('reply_only', '')), a.get('alias_domain', old.get('alias_domain', '')))
    out = {'profile': saved, 'rewritten': tracker.redraft(state)}
    if saved['place'] == 'california':
        out['tip'] = person.DROP_TIP
    return out


def write_letters(state, a, uid=None):
    person.need_profile(state)
    if not state['brokers']:  # no list yet: get it first, as the menu does
        roster.load_brokers(state)
    made = tracker.prepare(state, int(a.get('limit') or 20), a.get('match', ''), everything=yes(a.get('everything', '')))
    return {'written': len(made), 'letters': [{'ref': r['ref'], 'broker': state['brokers'][r['broker']]['name']} for r in made]}


def google_client_file():
    return BASE / 'google-client.json'


def google_client(a=None):
    """Settings: the Google OAuth client for \"Connect Gmail\". Saved when id and secret are given; the environment wins."""
    a = a or {}
    if a.get('id') or a.get('secret'):
        if os.environ.get('FDB_GOOGLE_CLIENT_ID'):
            raise errors.Oops('The Google client is set by FDB_GOOGLE_CLIENT_ID. Change it there.')
        cid, secret = str(a.get('id', '')).strip(), str(a.get('secret', '')).strip()
        if not cid.endswith('.apps.googleusercontent.com') or len(secret) < 10:
            raise errors.Oops('Paste the Client ID (it ends in .apps.googleusercontent.com) and the Client secret from Google Cloud.')
        with storage.private_output(google_client_file()) as out:
            out.write(json.dumps({'id': cid, 'secret': secret}).encode('utf-8'))
    if a.get('forget'):
        google_client_file().unlink(missing_ok=True)
    cid, _ = webgmail.client(read_state(google_client_file()))
    return {'ready': bool(cid), 'from_env': bool(os.environ.get('FDB_GOOGLE_CLIENT_ID')), 'id': cid}


def mail_status(state, a, uid):
    shared = outbound.relay()
    return {'gmail': webgmail.connected(), 'gmail_ready': bool(webgmail.client(read_state(google_client_file()))[0]),
            'shared': shared['from'] if shared else None, 'left_today': outbound.daily_left() if shared else None,
            'email': (state.get('profile') or {}).get('email'), 'host': outbound.smtp_host(state['profile']) if state.get('profile') else ''}


def gmail_disconnect(state, a, uid):
    webgmail.disconnect()
    return {'ok': True}


def send(state, a):
    profile = person.need_profile(state)
    limit, how = int(a.get('limit') or 20), a.get('how') or ''

    def report(done):
        held = tracker.held(state)
        return {'sent': done, **({'not_sent': sorted(set(held.values())), 'why': tracker.HELD} if held else {})}
    if how == 'gmail':
        cid, secret = webgmail.client(read_state(google_client_file()))
        sender = webgmail.connected()
        if not cid or not sender:
            raise errors.Oops('Connect Gmail first: the button is just above.')
        return report(tracker.send_all(state, limit, deliver=webgmail.deliver(webgmail.access_token(cid, secret)), gmail_from=sender))
    if how == 'shared':
        if not outbound.relay():
            raise errors.Oops('No shared sending server is set up for this app.')
        return report(tracker.send_all(state, limit, shared=outbound.relay()))
    outbound.check_sign_in(profile)

    def go():
        if not outbound.smtp_host(profile):
            raise errors.Oops('This tool does not know the sending (SMTP) server for your provider. Enter it from your provider\'s help pages, or use the Open buttons instead.')
        if not a.get('password'):
            raise errors.Oops('Enter the app password for ' + profile['email'] + '. It is used for this send only and never saved.')
        return report(tracker.send_all(state, limit, a['password']))
    return with_smtp_host(a.get('smtp_host', '').strip(), go)


def inbox(state, a):
    person.need_profile(state)
    outbound.check_sign_in(state['profile'])
    missing = []
    found = with_smtp_host(a.get('smtp_host', '').strip(), lambda: inbound.inbox(state, a.get('password') or None, missing=missing))
    return {'replies': found, **({'folders_not_found': missing} if missing else {})}


def leaked(a):
    if not a.get('password'):
        raise errors.Oops('Enter a password to check.')
    return {'verdict': commands.verdict(commands.times_leaked(a['password']))}


# Actions that need no profile.
OPEN = {
    'accounts': lambda a: {'accounts': list_accounts(), 'version': VERSION},
    'account_add': add_account,
    'account_delete': delete_account,
    'places': lambda a: {'places': {key: value[0] for key, value in laws.PLACES.items()}, 'kinds': [k for k in replies.MEANING if k != 'unclear']},
    'password': leaked,
    'google_client': google_client,
}

# Actions on one profile's state: (state, args, uid) -> result.
ACTIONS = {
    'status': lambda s, a, u: {'profile': s['profile'], 'status': tracker.status(s), 'list': tracker.listing(s, a.get('text', ''), a.get('page', 1), size=500),
                               'queued': len(records.unsent(s)), 'forms': sum(1 for r in s['requests'].values() if records.form_waiting(r))},
    'setup': set_up,
    'mail': mail_status,
    'gmail_disconnect': gmail_disconnect,
    'import': lambda s, a, u: roster.load_brokers(s),
    'find': lambda s, a, u: roster.find_brokers(s, a.get('text', ''), limit=200),
    'add': lambda s, a, u: {'added': roster.add_broker(s, a.get('name', ''), a.get('email', ''), a.get('website', ''))},
    'skip': lambda s, a, u: roster.skip_brokers(s, a.get('text', ''), yes(a.get('undo', ''))),
    'letters': write_letters,
    'queue': lambda s, a, u: {'items': queue_items(s), 'held': tracker.held(s)},
    'sent': lambda s, a, u: {'marked_sent': tracker.record_sent(s, a.get('refs') or [])},
    'send': lambda s, a, u: send(s, a),
    'forms': lambda s, a, u: (tracker.prepare_forms(s, int(a.get('limit') or 10), a.get('match', '')) if yes(a.get('write', '')) else None, {'forms': form_items(s)})[1],
    'checkform': lambda s, a, u: formcheck.form_check(s, a.get('ref', ''), a.get('url', '')),
    'noid': lambda s, a, u: tracker.form_demands_id(s, a.get('ref', '')),
    'reply': lambda s, a, u: replies.read_reply(s, a.get('ref', '').strip(), a.get('text', '')),
    'inbox': lambda s, a, u: inbox(s, a),
    'chase': lambda s, a, u: tracker.chase(s),
    'routine': lambda s, a, u: tracker.routine(s, int(a.get('limit') or 20)),
    'more': lambda s, a, u: {'steps': person.more(s)},
    'apps': lambda s, a, u: {**roster.app_policy(s, None if a.get('avoid') in (None, '') else yes(a['avoid'])), 'platforms': roster.apps(s, a.get('text', ''))},
    'business': lambda s, a, u: roster.business(s, None if a.get('on') in (None, '') else yes(a['on'])),
    'teach': lambda s, a, u: replies.teach(s, a.get('kind', ''), a.get('phrase', '')),
    'theirs': lambda s, a, u: {'ref': tracker.set_their_ref(s, a.get('ref', ''), a.get('number', ''))['ref']},
    'request': lambda s, a, u: request_detail(s, a.get('ref', '')),
}


def run_action(name, args):
    if name in OPEN:
        return OPEN[name](args)
    if name not in ACTIONS:
        raise errors.Oops('Unknown action: ' + name)
    uid = account_id(args.get('profile'))
    home = profile_home(uid)
    if not home.is_dir():
        raise errors.Oops('No account ' + uid + '. Add it under Settings first.')
    # One process-wide FDB_HOME, safe because HTTPServer handles one request at a time; per-call home if it ever goes threaded
    os.environ['FDB_HOME'] = str(home)
    with storage.one_at_a_time():  # a scheduled "auto" for this profile and the app never save over each other
        state = storage.load()
        if state.get('profile') is None and name not in ('setup', 'status'):
            raise errors.Oops('Set up this account first: enter your name and where you live.')
        if name not in ('import', 'routine'):
            roster.keep_current(state)
        out = ACTIONS[name](state, args, uid)
        storage.save(state)
        return out


# The app's own password: set on the first visit, or given by FDB_UI_PASSWORD (which then wins).
MIN_PASSWORD = 10
SESSION_DAYS = 30
COOKIE = 'fdb_session'


def auth_file():
    return BASE / 'ui-auth.json'


def stored_auth():
    return read_state(auth_file())


def has_password():
    return bool(os.environ.get('FDB_UI_PASSWORD') or (stored_auth() or {}).get('hash'))


def hashed(password, salt):
    return hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), bytes.fromhex(salt), 200_000).hex()


def set_password(password, user=None):
    if os.environ.get('FDB_UI_PASSWORD'):
        raise errors.Oops('This app\'s password is set by FDB_UI_PASSWORD. Change it there.')
    if len(str(password or '')) < MIN_PASSWORD:
        raise errors.Oops('Use a password of at least ' + str(MIN_PASSWORD) + ' characters.')
    salt = secrets.token_hex(16)
    # A new signing key with every new password: every session from before it ends.
    # The user name is only there so password managers (Bitwarden, iOS) save and fill the pair; it is checked too.
    user = str(user if user is not None else (stored_auth() or {}).get('user') or 'admin').strip().lower()[:64] or 'admin'
    record = {'user': user, 'salt': salt, 'hash': hashed(password, salt), 'key': secrets.token_hex(32)}
    with storage.private_output(auth_file()) as out:
        out.write(json.dumps(record).encode('utf-8'))


def password_ok(password, user=None):
    given = str(password or '')
    wanted = (stored_auth() or {}).get('user') if not os.environ.get('FDB_UI_PASSWORD') else os.environ.get('FDB_UI_USER', '').lower()
    if user is not None and wanted and str(user).strip().lower() != wanted:
        hashed(given, '00')  # the same work either way: no timing hint that the name was wrong
        return False
    if os.environ.get('FDB_UI_PASSWORD'):
        return hmac.compare_digest(given.encode('utf-8'), os.environ['FDB_UI_PASSWORD'].encode('utf-8'))
    record = stored_auth() or {}
    return bool(record.get('hash')) and hmac.compare_digest(hashed(given, record['salt']), record['hash'])


def signing_key():
    if os.environ.get('FDB_UI_PASSWORD'):
        return hashlib.sha256(b'fdb-session:' + os.environ['FDB_UI_PASSWORD'].encode('utf-8')).digest()
    return bytes.fromhex((stored_auth() or {}).get('key') or '00')


def new_session():
    until = str(int(time.time()) + SESSION_DAYS * 86400)
    return until + '.' + hmac.new(signing_key(), until.encode(), hashlib.sha256).hexdigest()


def session_ok(value):
    until, _, mac = str(value or '').partition('.')
    if not until.isdigit() or int(until) < time.time() or not has_password():
        return False
    return hmac.compare_digest(mac, hmac.new(signing_key(), until.encode(), hashlib.sha256).hexdigest())


class Handler(BaseHTTPRequestHandler):
    timeout = 30  # one slow or stalled client must not hold the single-threaded server forever
    token = ''
    port = 0
    hosts = ()  # names it answers to besides 127.0.0.1 and localhost

    def log_message(self, *args):  # the console stays quiet; nothing about you goes in a log
        pass

    def allowed_host(self):
        # A web page elsewhere cannot point a name of its own at this port and read the answers (DNS rebinding).
        # Any port: a container publishes the app on whatever port the person picks.
        return self.headers.get('Host', '').rsplit(':', 1)[0].lower() in ('127.0.0.1', 'localhost') + self.hosts

    def signed_in(self):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get('Cookie', ''))
        except Exception:  # a malformed cookie is no session
            return False
        return COOKIE in cookie and session_ok(cookie[COOKIE].value)

    def session_cookie(self, value, age):
        secure = '; Secure' if self.headers.get('X-Forwarded-Proto', '').lower() == 'https' else ''
        return COOKIE + '=' + value + '; Path=/; Max-Age=' + str(age) + '; HttpOnly; SameSite=Strict' + secure

    def auth_action(self, name, args):
        """Signing in and out, and the first visit's password. Returns (code, body, cookie or None)."""
        if name == 'auth_setup':
            if has_password():
                return 403, {'error': 'The password is already set. Sign in.'}, None
            set_password(args.get('password'), args.get('username') or 'admin')
        elif name == 'login':
            if not password_ok(args.get('password'), args.get('username', '')):
                time.sleep(1)  # Slows guessing to 1/s for everyone (single-threaded); a per-client lockout if it is ever exposed beyond the LAN
                return 401, {'error': 'Wrong user name or password.'}, None
        elif name == 'logout':
            return 200, {'ok': True}, self.session_cookie('', 0)
        elif name == 'auth_change':
            if not self.signed_in() or not password_ok(args.get('old')):
                time.sleep(1)
                return 401, {'error': 'The current password is wrong.'}, None
            set_password(args.get('new'))
        return 200, {'ok': True}, self.session_cookie(new_session(), SESSION_DAYS * 86400)

    def redirect_uri(self):
        proto = 'https' if self.headers.get('X-Forwarded-Proto', '').lower() == 'https' else 'http'
        return proto + '://' + self.headers.get('Host', '') + '/oauth/google'

    def oauth_state(self, uid, until):
        return hmac.new(signing_key(), ('gmail:' + uid + ':' + until).encode(), hashlib.sha256).hexdigest()

    def google(self, path, query):
        """Connect Gmail. /oauth/google/start sends a signed-in person to Google; Google sends them back to
        /oauth/google with a code. The state carries the account and is signed, so it cannot be forged or replayed late."""
        cid, secret = webgmail.client(read_state(google_client_file()))
        first = lambda key: (query.get(key) or [''])[0]
        if path == '/oauth/google/start':
            if not self.signed_in():
                return self.reply(401, '{"error":"Sign in first."}')
            uid = account_id(first('profile'))
            if not cid or not profile_home(uid).is_dir():
                return self.reply(400, '{"error":"Set up the Google client in Settings first."}')
            until = str(int(time.time()) + 600)
            state = uid + '|' + until + '|' + self.oauth_state(uid, until)
            self.send_response(302)
            self.send_header('Location', webgmail.auth_url(cid, self.redirect_uri(), state))
            self.send_header('Content-Length', '0')
            return self.end_headers()
        # Back from Google: a cross-site arrival, so the SameSite=Strict session cookie is not sent. The signed state is the proof.
        uid, _, rest = first('state').partition('|')
        until, _, mac = rest.partition('|')
        note = 'Gmail connected.'
        try:
            if not until.isdigit() or int(until) < time.time() or not hmac.compare_digest(mac, self.oauth_state(uid, until)):
                raise errors.Oops('That sign-in link ran out. Press "Connect Gmail" again.')
            if first('error'):
                raise errors.Oops('Google said: ' + first('error') + '. Nothing was connected.')
            os.environ['FDB_HOME'] = str(profile_home(uid))
            note = 'Gmail connected: letters now go out from ' + webgmail.connect(cid, secret, first('code'), self.redirect_uri()) + '.'
        except (errors.Oops, webgmail.GoogleSaid, OSError) as problem:
            note = str(problem)
        # A page of our own moves on to the app, so the next request is same-site and carries the session again.
        page = '<!doctype html><meta charset=utf-8><title>Gmail</title><p>' + html.escape(note) + '</p><script>sessionStorage.setItem("fdb-note",' + json.dumps(note).replace('<', '\\u003c') + ');location.replace("/")</script>'
        self.reply(200, page, 'text/html')

    def reply(self, code, body, kind='application/json', cookie=None):
        data = body.encode('utf-8') if isinstance(body, str) else body
        self.send_response(code)
        if cookie:
            self.send_header('Set-Cookie', cookie)
        self.send_header('Content-Type', kind + '; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Content-Security-Policy', "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == '/healthz':  # for a container's health checks: says nothing but that it is up
            return self.reply(200, '{"ok":true}')
        if not self.allowed_host():
            return self.reply(403, '{"error":"Wrong host."}')
        path, _, query = self.path.partition('?')
        if path.startswith('/oauth/google'):
            return self.google(path, urllib.parse.parse_qs(query))
        if path not in ('/', '/index.html'):
            return self.reply(404, '{"error":"Not found."}')
        # The page itself holds nothing personal: without a session it shows only the sign-in or first-password screen.
        auth = 'setup' if not has_password() else 'ok' if self.signed_in() else 'login'
        page = UI.read_text(encoding='utf-8').replace('__TOKEN__', self.token).replace('__VERSION__', html.escape(VERSION)).replace('__AUTH__', auth)
        self.reply(200, page, 'text/html')

    def do_POST(self):
        # The token lives only in the page this server sent: another site cannot read it, nor send a header without it.
        if not self.allowed_host() or not secrets.compare_digest(self.headers.get('X-FDB-Token', ''), self.token) or not self.path.startswith('/api/'):
            return self.reply(403, '{"error":"Not allowed."}')
        name = self.path[5:]
        try:
            size = int(self.headers.get('Content-Length') or 0)
            args = json.loads(self.rfile.read(min(size, 2_000_000)) or b'{}')
            if not isinstance(args, dict):
                raise ValueError
        except ValueError:
            return self.reply(400, '{"error":"That was not JSON."}')
        if name in ('auth_setup', 'login', 'logout', 'auth_change'):
            try:
                code, out, cookie = self.auth_action(name, args)
            except errors.Oops as problem:
                code, out, cookie = 400, {'error': str(problem)}, None
            return self.reply(code, json.dumps(out), cookie=cookie)
        if not self.signed_in():
            return self.reply(401, '{"error":"Sign in first."}')
        try:
            out, code = run_action(name, args), 200
        except errors.Oops as problem:
            out, code = {'error': str(problem)}, 400
        except (OSError, smtplib.SMTPException) as problem:
            out, code = {'error': outbound.explain(problem)}, 400
        except Exception as problem:  # the app gets the reason, the server stays up
            out, code = {'error': 'It failed: ' + str(problem)}, 500
        self.reply(code, json.dumps(out, ensure_ascii=False))


def serve(port=8765, open_browser=True, host='127.0.0.1'):
    global BASE
    BASE = storage.home()
    Handler.token, Handler.port = secrets.token_urlsafe(24), port
    Handler.hosts = tuple(h.strip().lower() for h in os.environ.get('FDB_UI_ALLOWED_HOSTS', '').split(',') if h.strip())
    outbound.DAILY_FILE = lambda: BASE / 'mail-today.json'  # one count for every account: the shared server has one limit
    if 0 < len(os.environ.get('FDB_UI_PASSWORD', '')) < MIN_PASSWORD:
        raise errors.Oops('FDB_UI_PASSWORD is too short: use at least ' + str(MIN_PASSWORD) + ' characters.')
    local = host in ('127.0.0.1', 'localhost', '::1')
    server = HTTPServer((host, port), Handler)
    url = 'http://' + ('127.0.0.1' if local else host) + ':' + str(port) + '/'
    print('The app is running at ' + url + ('\nOnly this computer can open it.' if local else '') + ('' if has_password() else '\nOpen it now to set its password.') + ' Press Ctrl+C to stop.', flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\nStopped.')
    finally:
        server.server_close()
    return 0
