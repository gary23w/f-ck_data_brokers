"""The warning before writing to companies that may not hold you yet: asked once, remembered, and never waited for on a schedule."""

import contextlib
import io
import os
from unittest import mock

from fuck_data_brokers import cli, commands, mailsettings, mcp_server, person, prompts, replies, roster, storage, tracker

from .support import FdbCase, REGISTRY


class LettersWarningTests(FdbCase):
    def test_first_batch_warns_once_and_remembers_yes(self):
        self.person()
        storage.save(self.state)

        with mock.patch('builtins.input', return_value='n'), contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(cli.main(['letters', '--limit', '2']), 0)
        self.assertIn(tracker.LETTERS_WARNING, shown.getvalue())
        self.assertEqual(storage.load()['requests'], {})
        self.assertFalse(storage.load().get('letters_warning_accepted'))

        with mock.patch('builtins.input', return_value='y'), contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(cli.main(['letters', '--limit', '2']), 0)
        self.assertIn(tracker.LETTERS_WARNING, shown.getvalue())
        state = storage.load()
        self.assertTrue(state['letters_warning_accepted'])
        self.assertEqual(len(state['requests']), 2)

        with mock.patch('builtins.input', side_effect=AssertionError('not asked again')), contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(cli.main(['letters', '--limit', '2']), 0)
        self.assertNotIn(tracker.LETTERS_WARNING, shown.getvalue())
        self.assertEqual(len(storage.load()['requests']), 4)

    def test_send_holds_first_letters_until_the_warning_is_answered(self):
        self.person()
        made = tracker.prepare(self.state, 1)

        with mock.patch.object(prompts, 'can_ask', return_value=True), \
                mock.patch('builtins.input', return_value='n'), contextlib.redirect_stdout(io.StringIO()) as shown:
            commands.do_send(self.state)
        self.assertIn(tracker.LETTERS_WARNING, shown.getvalue())
        self.assertIn('Nothing was sent', shown.getvalue())
        self.assertFalse(self.state.get('letters_warning_accepted'))
        self.assertEqual(self.state['requests'][made[0]['ref']]['state'], 'draft')

        with mock.patch.object(prompts, 'can_ask', return_value=True), \
                mock.patch('builtins.input', return_value='y'), \
                mock.patch.object(mailsettings, 'load', return_value={'transport': 'graph'}), \
                mock.patch.object(tracker, 'send_all', return_value=[]) as send, \
                contextlib.redirect_stdout(io.StringIO()):
            commands.do_send(self.state)
        self.assertTrue(self.state['letters_warning_accepted'])
        send.assert_called_once_with(self.state, 20, interactive=True, first_letters=True)

    def test_follow_ups_still_send_without_the_saved_answer(self):
        self.person()
        first = tracker.prepare(self.state, 1)[0]
        tracker.mark_sent(self.state, [first['ref']])
        replies.read_reply(self.state, first['ref'], 'Please send a copy of your passport.')
        tracker.prepare(self.state, 1)
        self.assertEqual(len(tracker.send_queue(self.state, 20)), 2)
        follow_ups = tracker.send_queue(self.state, 20, first_letters=False)
        self.assertEqual([item['label'] for item in follow_ups], ['answer-wants_id'])

    def test_auto_writing_letters_mentions_the_warning_without_asking(self):
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california')
        roster.import_registry(self.state, REGISTRY)
        with mock.patch.object(roster, 'load_brokers', return_value={'new': 0}), \
                mock.patch('builtins.input', side_effect=AssertionError('not asked')):
            done = tracker.routine(self.state, 2)
        self.assertEqual(done['letters_written'], 2)
        self.assertTrue(any(tracker.LETTERS_WARNING in note for note in done['notes']), done['notes'])
        self.assertTrue(any('Run "send"' in note for note in done['notes']), done['notes'])
        self.assertFalse(self.state.get('letters_warning_accepted'))

    def test_an_existing_user_with_a_sent_letter_is_not_asked_again(self):
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california')
        roster.import_registry(self.state, REGISTRY)
        first = tracker.prepare(self.state, 1)[0]
        tracker.mark_sent(self.state, [first['ref']])
        self.assertFalse(tracker.needs_letters_warning(self.state))

        seen, server, no_wait = self.mail_server()
        env = {'FDB_SMTP_HOST': 'mail.example.com', 'FDB_SMTP_PASS': 'app-password-for-test'}
        with mock.patch.object(roster, 'load_brokers', return_value={'new': 0}), server, no_wait, \
                mock.patch.dict(os.environ, env), mock.patch('builtins.input', side_effect=AssertionError('not asked')):
            done = tracker.routine(self.state, 2, send=True)
        self.assertEqual(len(done['sent']), 2)
        self.assertEqual(len(seen['messages']), 2)

    def test_send_without_a_terminal_does_not_read_the_password_as_an_answer(self):
        self.person()
        made = tracker.prepare(self.state, 1)
        with mock.patch('sys.stdin', io.StringIO('app-password-for-test\n')), \
                mock.patch('builtins.input', side_effect=AssertionError('asked for an answer')), \
                contextlib.redirect_stdout(io.StringIO()) as shown:
            commands.do_send(self.state)
        self.assertIn(tracker.LETTERS_WARNING, shown.getvalue())
        self.assertIn('New first letters were not sent', shown.getvalue())
        self.assertFalse(self.state.get('letters_warning_accepted'))
        self.assertEqual(self.state['requests'][made[0]['ref']]['state'], 'draft')

    def test_a_saved_yes_lets_a_piped_password_send(self):
        self.person()
        tracker.prepare(self.state, 1)
        tracker.accept_letters_warning(self.state)
        seen, server, no_wait = self.mail_server()
        with server, no_wait, mock.patch.dict(os.environ, {'FDB_SMTP_HOST': 'mail.example.com'}), \
                mock.patch('sys.stdin', io.StringIO('app-password-for-test\n')), \
                mock.patch.object(prompts, 'ask', side_effect=AssertionError('asked for an answer')), \
                contextlib.redirect_stdout(io.StringIO()):
            commands.do_send(self.state)
        self.assertEqual(len(seen['messages']), 1)
        self.assertEqual(seen['login'], ('avery@example.com', 'app-password-for-test'))

    def test_scheduled_auto_send_follows_the_saved_answer_and_never_waits(self):
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california')
        roster.import_registry(self.state, REGISTRY)
        seen, server, no_wait = self.mail_server()
        env = {'FDB_SMTP_HOST': 'mail.example.com', 'FDB_SMTP_PASS': 'app-password-for-test'}
        offline = mock.patch.object(roster, 'load_brokers', return_value={'new': 0})
        with offline, server, no_wait, mock.patch.dict(os.environ, env), mock.patch('builtins.input', side_effect=AssertionError):
            first = tracker.routine(self.state, 2, send=True)
        self.assertEqual(first['letters_written'], 2)
        self.assertEqual(first['sent'], [])
        self.assertEqual(seen['messages'], [])
        self.assertTrue(any('New letters were not sent' in note for note in first['notes']))
        self.assertEqual({r['state'] for r in self.state['requests'].values()}, {'draft'})

        tracker.accept_letters_warning(self.state)
        with mock.patch.object(roster, 'load_brokers', return_value={'new': 0}), server, no_wait, \
                mock.patch.dict(os.environ, env), mock.patch('builtins.input', side_effect=AssertionError):
            second = tracker.routine(self.state, 0, send=True)
        self.assertEqual(len(second['sent']), 2)
        self.assertEqual(len(seen['messages']), 2)

    def test_mcp_send_holds_new_letters_until_the_person_agrees(self):
        self.person()
        storage.save(self.state)
        written = mcp_server.call_tool('fdb_write_letters', {'limit': 1})
        self.assertEqual(written['written'], 1)
        self.assertEqual(written['warning'], tracker.LETTERS_WARNING)
        self.assertIn('accept_warning', written['next'])

        seen, server, no_wait = self.mail_server()
        env = {'FDB_SMTP_HOST': 'mail.example.com', 'FDB_SMTP_PASS': 'app-password-for-test'}
        with server, no_wait, mock.patch.dict(os.environ, env):
            held = mcp_server.call_tool('fdb_send', {})
        self.assertEqual(held['sent'], [])
        self.assertEqual(seen['messages'], [])
        self.assertIn('warning', held)
        self.assertIn('new_letters_held', held)

        with server, no_wait, mock.patch.dict(os.environ, env):
            sent = mcp_server.call_tool('fdb_send', {'accept_warning': 'yes'})
        self.assertEqual(len(sent['sent']), 1)
        self.assertEqual(len(seen['messages']), 1)
        self.assertTrue(storage.load()['letters_warning_accepted'])
