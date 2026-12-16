"""The browser app: accounts by email address or user ID, kept apart, and only the app's own page may use it."""

import base64
import email
import json
import os
import threading
import urllib.error
import urllib.request
from http.server import HTTPServer
from unittest import mock

from fuck_data_brokers import errors, storage, web

from .support import FdbCase


class WebTests(FdbCase):
    def setUp(self):
        super().setUp()
        web.BASE = storage.home()
        self.addCleanup(setattr, web.Handler, 'hosts', ())

    def account(self, uid, name, email=None):
        web.run_action('account_add', {'id': uid})
        return web.run_action('setup', {'profile': uid, 'name': name, 'email': email or uid, 'place': 'canada_other'})

    def test_each_account_is_its_own_and_they_never_mix(self):
        self.account('avery@example.com', 'Avery Exampleton')
        self.account('blake', 'Blake Sample', 'blake@example.com')
        listed = {a['id']: a for a in web.run_action('accounts', {})['accounts']}
        self.assertEqual(set(listed), {'avery@example.com', 'blake'})
        self.assertEqual(listed['blake']['email'], 'blake@example.com')
        web.run_action('add', {'profile': 'avery@example.com', 'name': 'Example Broker', 'email': 'privacy@broker.example.com'})
        self.assertEqual(web.run_action('letters', {'profile': 'avery@example.com', 'limit': 5})['written'], 1)
        queue = web.run_action('queue', {'profile': 'avery@example.com'})['items']
        self.assertEqual(len(queue), 1)
        self.assertTrue(queue[0]['mailto'].startswith('mailto:'))
        self.assertEqual(web.run_action('queue', {'profile': 'blake'})['items'], [])
        self.assertEqual(web.run_action('sent', {'profile': 'avery@example.com', 'refs': ['all']})['marked_sent'], [queue[0]['ref']])
        self.assertEqual(web.run_action('status', {'profile': 'avery@example.com'})['status']['requests'], 1)
        self.assertEqual(web.run_action('status', {'profile': 'blake'})['status']['requests'], 0)

    def test_accounts_are_checked_before_anything_is_done(self):
        self.account('avery@example.com', 'Avery Exampleton')
        for bad in [('setup', {'profile': 'avery@example.com', 'name': 'Avery', 'email': 'other@example.com', 'place': 'canada_other'}),  # an email account keeps its address
                    ('status', {'profile': 'nobody@example.com'}), ('status', {'profile': '../../escape'}), ('account_add', {'id': '..'}),
                    ('account_add', {'id': 'avery@example.com'}), ('account_add', {'id': 'a/b'})]:
            with self.subTest(bad=bad), self.assertRaises(errors.Oops):
                web.run_action(*bad)
        web.run_action('account_add', {'id': 'sam'})
        with self.assertRaises(errors.Oops):  # not set up yet
            web.run_action('letters', {'profile': 'sam'})
        self.assertIsNone(web.run_action('status', {'profile': 'sam'})['profile'])

    def test_deleting_an_account_takes_its_id_typed_again(self):
        self.account('sam', 'Sam Sample', 'sam@example.com')
        with self.assertRaises(errors.Oops):
            web.run_action('account_delete', {'id': 'sam', 'confirm': 'yes'})
        self.assertTrue((web.BASE / 'profiles' / 'sam').is_dir())
        web.run_action('account_delete', {'id': 'sam', 'confirm': 'SAM'})
        self.assertFalse((web.BASE / 'profiles' / 'sam').exists())
        self.assertEqual(web.run_action('accounts', {})['accounts'], [])

    def test_a_state_from_before_accounts_keeps_its_place(self):
        state = storage.load()
        state['profile'] = {'name': 'Old Timer', 'email': 'old@example.com', 'place': 'uk'}
        storage.save(state)
        self.assertEqual(web.run_action('accounts', {})['accounts'][0]['id'], 'old@example.com')
        self.assertEqual(web.run_action('status', {'profile': 'old@example.com'})['profile']['name'], 'Old Timer')
        with self.assertRaises(errors.Oops):
            web.run_action('account_delete', {'id': 'old@example.com', 'confirm': 'old@example.com'})

    def test_a_short_password_from_the_environment_is_refused(self):
        with mock.patch.dict(os.environ, {'FDB_UI_PASSWORD': 'short'}), self.assertRaises(errors.Oops):
            web.serve(0, False, '0.0.0.0')

    def serve(self, hosts=()):
        web.Handler.token, web.Handler.hosts = 'secret-token', hosts
        server = HTTPServer(('127.0.0.1', 0), web.Handler)
        web.Handler.port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return 'http://127.0.0.1:' + str(web.Handler.port)

    def call(self, url, headers, body=b'{}'):
        """(status, body, Set-Cookie) of one request."""
        request = urllib.request.Request(url, data=body, headers=headers, method='POST' if body is not None else 'GET')
        try:
            with urllib.request.urlopen(request) as answer:
                return answer.status, answer.read().decode('utf-8'), answer.headers.get('Set-Cookie', '')
        except urllib.error.HTTPError as problem:
            return problem.code, '', problem.headers.get('Set-Cookie', '')

    def api(self, url, action, args=None, cookie='', **headers):
        return self.call(url + '/api/' + action, {'X-FDB-Token': 'secret-token', 'Cookie': cookie, **headers}, json.dumps(args or {}).encode())

    def test_only_the_apps_own_page_may_call_it(self):
        url = self.serve()
        self.assertEqual(self.call(url + '/api/accounts', {})[0], 403)
        self.assertEqual(self.call(url + '/api/accounts', {'X-FDB-Token': 'wrong'})[0], 403)
        self.assertEqual(self.api(url, 'accounts', Host='evil.example:' + str(web.Handler.port))[0], 403)
        self.assertEqual(self.call(url + '/', {'Host': 'evil.example'}, None)[0], 403)
        self.assertIn('secret-token', self.call(url + '/', {}, None)[1])

    def test_the_first_visit_sets_the_password_and_then_it_asks_for_it(self):
        url = self.serve(('fdb.example.com',))
        self.assertEqual(self.call(url + '/healthz', {'Host': 'pod.internal:1'}, None)[:2], (200, '{"ok":true}'))
        self.assertIn("AUTH = 'setup'", self.call(url + '/', {}, None)[1])
        self.assertEqual(self.api(url, 'accounts')[0], 401)  # nothing works before the password is set
        self.assertEqual(self.api(url, 'auth_setup', {'password': 'short'})[0], 400)
        status, _, cookie = self.api(url, 'auth_setup', {'username': 'Me', 'password': 'correct horse battery'})
        self.assertEqual(status, 200)
        self.assertIn('HttpOnly', cookie)
        self.assertIn('SameSite=Strict', cookie)
        session = cookie.split(';')[0]
        self.assertNotIn('correct horse', (web.BASE / 'ui-auth.json').read_text())
        self.assertEqual(self.api(url, 'auth_setup', {'password': 'someone else now'})[0], 403)  # a second visitor cannot take it over
        self.assertEqual(self.api(url, 'accounts', cookie=session)[0], 200)
        self.assertIn("AUTH = 'ok'", self.call(url + '/', {'Cookie': session}, None)[1])
        self.assertIn("AUTH = 'login'", self.call(url + '/', {}, None)[1])
        self.assertEqual(self.api(url, 'accounts', cookie='fdb_session=9999999999.forged')[0], 401)
        with mock.patch.object(web.time, 'sleep', lambda seconds: None):
            self.assertEqual(self.api(url, 'login', {'username': 'me', 'password': 'wrong one'})[0], 401)
            self.assertEqual(self.api(url, 'login', {'username': 'someone', 'password': 'correct horse battery'})[0], 401)  # the name counts too
        status, _, cookie = self.api(url, 'login', {'username': 'me', 'password': 'correct horse battery'}, **{'X-Forwarded-Proto': 'https'})
        self.assertEqual(status, 200)
        self.assertIn('Secure', cookie)
        self.assertEqual(self.api(url, 'auth_change', {'old': 'correct horse battery', 'new': 'a brand new password'}, cookie=session)[0], 200)
        self.assertEqual(self.api(url, 'accounts', cookie=session)[0], 401)  # a new password ends old sessions
        self.assertEqual(self.api(url, 'login', {'username': 'me', 'password': 'a brand new password'})[0], 200)


class SendingWaysTests(FdbCase):
    """The ways the app sends by itself: the shared server set up for everyone, and Gmail's own sign-in."""

    def setUp(self):
        super().setUp()
        web.BASE = storage.home()
        web.outbound.DAILY_FILE = lambda: web.BASE / 'mail-today.json'
        self.addCleanup(setattr, web.outbound, 'DAILY_FILE', lambda: storage.home() / 'mail-today.json')
        web.run_action('account_add', {'id': 'casey'})
        web.run_action('setup', {'profile': 'casey', 'name': 'Casey Sample', 'email': 'casey@home.example.com', 'place': 'canada_other'})
        web.run_action('add', {'profile': 'casey', 'name': 'Alpha Data', 'email': 'privacy@alpha.example.com'})
        web.run_action('add', {'profile': 'casey', 'name': 'Beta Data', 'email': 'privacy@beta.example.com'})
        web.run_action('letters', {'profile': 'casey', 'match': 'data'})

    RELAY = {'FDB_RELAY_HOST': 'smtp.relay.example', 'FDB_RELAY_PORT': '587', 'FDB_RELAY_USER': 'relay', 'FDB_RELAY_PASS': 'relay-secret', 'FDB_RELAY_FROM': 'privacy@relay.example'}

    def test_the_shared_server_sends_in_your_name_with_replies_to_you(self):
        seen, server, no_wait = self.mail_server()
        with server, no_wait, mock.patch.dict(os.environ, self.RELAY):
            self.assertEqual(web.run_action('mail', {'profile': 'casey'})['shared'], 'privacy@relay.example')
            out = web.run_action('send', {'profile': 'casey', 'how': 'shared'})
        self.assertEqual(len(out['sent']), 2)
        self.assertEqual(seen['login'], ('relay', 'relay-secret'))  # the server's own login, never the person's mailbox
        first = seen['messages'][0]
        self.assertEqual(first['From'], 'Casey Sample <privacy@relay.example>')
        self.assertEqual(first['Reply-To'], 'casey@home.example.com')
        self.assertEqual(first['Bcc'], 'casey@home.example.com')
        self.assertTrue(first['Message-ID'].endswith('@relay.example>'))
        self.assertEqual(web.run_action('queue', {'profile': 'casey'})['items'], [])

    def test_the_shared_server_stops_at_its_daily_limit_and_records_what_went(self):
        seen, server, no_wait = self.mail_server()
        with server, no_wait, mock.patch.dict(os.environ, {**self.RELAY, 'FDB_RELAY_DAILY_LIMIT': '1'}), self.assertRaises(errors.Oops) as said:
            web.run_action('send', {'profile': 'casey', 'how': 'shared'})
        self.assertIn('1 sent and recorded', str(said.exception))
        self.assertEqual(len(seen['messages']), 1)
        self.assertEqual(len(web.run_action('queue', {'profile': 'casey'})['items']), 1)  # the other waits for tomorrow
        with mock.patch.dict(os.environ, {**self.RELAY, 'FDB_RELAY_DAILY_LIMIT': '1'}):
            self.assertEqual(web.run_action('mail', {'profile': 'casey'})['left_today'], 0)

    def test_gmail_sends_through_its_api_and_never_keeps_a_password(self):
        os.environ.pop('FDB_GOOGLE_CLIENT_ID', None)
        with self.assertRaises(errors.Oops):  # not a Google client ID
            web.run_action('google_client', {'id': 'nope', 'secret': 'x' * 20})
        self.assertTrue(web.run_action('google_client', {'id': '123-abc.apps.googleusercontent.com', 'secret': 'GOCSPX-' + 'x' * 20})['ready'])
        self.assertNotIn('secret', web.run_action('google_client', {}))  # the secret is never sent back to the page
        calls = []

        def google(url, fields=None, body=None, bearer=None):
            calls.append((url, fields, body, bearer))
            if url == web.webgmail.TOKEN and fields.get('grant_type') == 'authorization_code':
                claims = base64.urlsafe_b64encode(json.dumps({'email': 'casey.sample@mail.example.com'}).encode()).decode().rstrip('=')
                return {'refresh_token': 'refresh-1', 'id_token': 'h.' + claims + '.s'}
            if url == web.webgmail.TOKEN:
                return {'access_token': 'access-1'}
            return {'id': 'sent'}
        with mock.patch.object(web.webgmail, 'post', google), mock.patch.object(web.outbound.time, 'sleep', lambda s: None):
            os.environ['FDB_HOME'] = str(web.profile_home('casey'))
            self.assertEqual(web.webgmail.connect('123-abc.apps.googleusercontent.com', 'GOCSPX-' + 'x' * 20, 'code-1', 'https://fdb.example/oauth/google'), 'casey.sample@mail.example.com')
            self.assertEqual(web.run_action('mail', {'profile': 'casey'})['gmail'], 'casey.sample@mail.example.com')
            out = web.run_action('send', {'profile': 'casey', 'how': 'gmail'})
        self.assertEqual(len(out['sent']), 2)
        sends = [c for c in calls if c[0] == web.webgmail.SEND]
        self.assertEqual(len(sends), 2)
        self.assertEqual(sends[0][3], 'access-1')
        message = email.message_from_bytes(base64.urlsafe_b64decode(json.loads(sends[0][2])['raw']))
        self.assertEqual(message['Reply-To'], 'casey@home.example.com')  # Gmail sends as itself; replies go where brokers know you
        self.assertIsNone(message['Bcc'])  # Gmail files it in Sent already
        self.assertNotIn('refresh-1', json.dumps(web.run_action('mail', {'profile': 'casey'})))
        with mock.patch.object(web.webgmail, 'post', lambda *a, **k: {}):
            web.run_action('gmail_disconnect', {'profile': 'casey'})
        self.assertIsNone(web.run_action('mail', {'profile': 'casey'})['gmail'])

    def test_a_forged_or_late_google_answer_connects_nothing(self):
        handler = web.Handler.__new__(web.Handler)
        handler.headers = {'Host': '127.0.0.1:1'}
        web.set_password('a long enough password')
        replies = []
        handler.reply = lambda code, body, kind=None, cookie=None: replies.append(body)
        with mock.patch.object(web.webgmail, 'connect', side_effect=AssertionError('must not be called')):
            handler.google('/oauth/google', {'state': ['casey|9999999999|forged'], 'code': ['c']})
            late = str(int(web.time.time()) - 1)
            handler.google('/oauth/google', {'state': ['casey|' + late + '|' + handler.oauth_state('casey', late)], 'code': ['c']})
        self.assertTrue(all('ran out' in r for r in replies))
        until = str(int(web.time.time()) + 60)  # a genuine state, but Google's answer carries markup
        handler.google('/oauth/google', {'state': ['casey|' + until + '|' + handler.oauth_state('casey', until)], 'error': ['</script><script>alert(1)//']})
        self.assertNotIn('</script><script>alert', replies[-1])
        self.assertNotIn('<script>alert', replies[-1].split('<script>', 1)[0])

    def test_a_stalled_client_cannot_hold_the_server(self):
        self.assertTrue(0 < web.Handler.timeout <= 60)
