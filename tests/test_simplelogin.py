"""The recipient changes only on the wire. No network calls or real API keys."""

import contextlib
import io
import json
import os
from pathlib import Path
from unittest import mock

from fuck_data_brokers import cli, commands, errors, mailapi, mcp_server, pages, records, simplelogin, storage, tracker

from .support import FdbCase


class SimpleLoginTests(FdbCase):
    def setUp(self):
        super().setUp()
        self.person()
        self.state['profile'].update(email2='old@example.org', reply_only=True)
        self.letter = tracker.prepare(self.state, 1)[0]
        self.broker = self.state['brokers'][self.letter['broker']]
        self.alias = {'id': 13, 'email': 'alias@example.net', 'enabled': True, 'mailboxes': [{'email': 'avery@example.com'}]}
        self.contact = {'contact': self.broker['email'], 'reverse_alias_address': 'reply+contact@example.net', 'block_forward': False}
        storage.save(self.state)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(['setup', '--simplelogin', 'auto']), 0)
        self.state = storage.load()
        self.letter = self.state['requests'][self.letter['ref']]
        self.broker = self.state['brokers'][self.letter['broker']]
        env = mock.patch.dict(os.environ, {'FDB_SMTP_HOST': 'mail.example.com', 'FDB_SIMPLELOGIN_API_KEY': 'only-in-memory'})
        env.start()
        self.addCleanup(env.stop)

    def test_review_instructions_keep_aliases_on(self):
        with contextlib.redirect_stdout(io.StringIO()) as shown:
            commands.do_letters(self.state, 1, match='')
        result = mcp_server.call_tool('fdb_write_letters', {'limit': 1})
        for instructions in (shown.getvalue(), result['next']):
            self.assertIn('SimpleLogin', instructions)
            self.assertNotIn('click one button', instructions)

    def test_reuses_a_broker_alias_and_records_each_acceptance(self):
        page = Path(pages.write_send_page(self.state)).read_text(encoding='utf-8')
        self.assertNotIn('mailto:', page)
        self.assertIn('SimpleLogin', page)
        seen, server, no_wait = self.mail_server()
        with server, no_wait, mock.patch.object(mailapi, 'request', side_effect=[self.alias, self.contact, self.alias, self.contact]) as api:
            tracker.send_all(self.state, password='app-password-for-test')
            self.letter['due_at'] = 1
            tracker.chase(self.state)
            tracker.send_all(self.state, password='app-password-for-test')
            self.assertEqual([call.args[1] for call in api.call_args_list],
                             ['/api/alias/random/new', '/api/aliases/13/contacts', '/api/aliases/13', '/api/aliases/13/contacts'])
            self.assertEqual(json.loads(api.call_args_list[1].args[3]), {'contact': self.broker['email']})
        self.assertEqual(len(seen['messages']), 2)
        for message in seen['messages']:
            self.assertEqual(message['To'], self.contact['reverse_alias_address'])
            self.assertEqual(message['From'], 'avery@example.com')
            self.assertIsNone(message['Bcc'])
            self.assertNotIn('avery@example.com', message.get_content())
        first = seen['messages'][0].get_content()
        self.assertIn('alias@example.net', first)
        self.assertIn('old@example.org', first)
        self.assertNotIn('only-in-memory', json.dumps(storage.load()))
        self.assertEqual(self.broker['email'], self.contact['contact'])
        self.assertFalse(records.unsent(self.state))

    def test_failure_never_sends_directly_or_marks_an_address_dead(self):
        seen, server, no_wait = self.mail_server(refuse=[self.contact['reverse_alias_address']])
        with server, no_wait:
            for contact in (dict(self.contact, block_forward=True), dict(self.contact, contact='other@example.com'),
                            dict(self.contact, reverse_alias_address='a@example.com, b@example.com'), self.contact):
                with mock.patch.object(simplelogin, 'api', side_effect=[self.alias, contact]), self.assertRaises(errors.Oops):
                    tracker.send_all(self.state, password='app-password-for-test')
                self.assertEqual(self.letter['state'], 'draft')
                self.assertEqual(len(records.unsent(self.state)), 1)
            self.assertEqual(storage.load()['simplelogin_aliases'][self.letter['broker']]['id'], 13)
            with mock.patch.dict(os.environ, {'FDB_SIMPLELOGIN_API_KEY': ''}), self.assertRaises(errors.Oops):
                tracker.send_all(self.state, password='app-password-for-test')
        self.assertFalse(seen['messages'])

    def test_fixed_alias_checks_its_identity_and_owning_mailbox(self):
        with contextlib.redirect_stdout(io.StringIO()):
            simplelogin.configure(self.state, '13')
        for alias in (dict(self.alias, id=14), dict(self.alias, enabled=False), dict(self.alias, mailboxes=[{'email': 'other@example.com'}])):
            with mock.patch.object(simplelogin, 'api', return_value=alias) as api, self.assertRaises(errors.Oops):
                simplelogin.route(self.state, records.unsent(self.state)[0])
            api.assert_called_once_with('aliases/13')
        with self.assertRaises(errors.Oops):
            simplelogin.configure(self.state, '../1')
        queued = records.unsent(self.state)[0]
        self.state['profile']['email'] = 'other@example.com'
        self.assertFalse(records.unsent(self.state))
        with self.assertRaises(errors.Oops):
            simplelogin.route(self.state, queued)

    def test_api_does_not_follow_redirects_or_echo_credentials(self):
        with mock.patch('http.client.HTTPSConnection') as connect:
            response = connect.return_value.getresponse.return_value
            response.status = 307
            response.read.return_value = b'{"error":"only-in-memory"}'
            with self.assertRaises(errors.Oops) as problem:
                simplelogin.api('aliases/13')
            self.assertNotIn('only-in-memory', str(problem.exception))
            self.assertEqual(connect.call_count, 1)
            connect.return_value.close.assert_called_once()
