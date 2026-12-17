"""The command line: every command answers in plain words, never a stack trace."""

import contextlib
import io
import json
import smtplib
import sys
from pathlib import Path
from unittest import mock

from fuck_data_brokers import cli, mcp_server, outbound, person, replies, roster, storage, tracker

from .support import FdbCase


class CliTests(FdbCase):
    def test_help_explains_how_to_choose_the_output_folder(self):
        with contextlib.redirect_stdout(io.StringIO()) as shown, self.assertRaises(SystemExit) as stop:
            cli.main(['--help'])
        self.assertEqual(stop.exception.code, 0)
        self.assertIn('FDB_HOME', shown.getvalue())
        self.assertIn('~/.fuck_data_brokers', shown.getvalue())

    def test_inbox_help_says_how_to_read_other_folders(self):
        # Issue 174: replies filed into a folder by a mail rule are read once FDB_IMAP_FOLDERS names it.
        with contextlib.redirect_stdout(io.StringIO()) as shown, self.assertRaises(SystemExit):
            cli.main(['inbox', '--help'])
        self.assertIn('read the brokers\' replies', shown.getvalue())
        self.assertIn('FDB_IMAP_FOLDERS', shown.getvalue())

    def test_nothing_ends_in_a_stack_trace(self):
        def run(argv, typed=()):
            answers, shown = iter(typed), io.StringIO()

            def typing(prompt=''):
                try:
                    return next(answers)
                except StopIteration:
                    raise EOFError
            with mock.patch('builtins.input', typing), contextlib.redirect_stdout(shown):
                code = cli.main(argv)
            return code, shown.getvalue()

        self.assertEqual(run([], ['9', 'x'])[0], None, 'the menu ends quietly when input ends')
        code, shown = run(['setup'], ['Avery Exampleton'])
        self.assertEqual(code, 130)
        self.assertIn('Stopped. Nothing was lost.', shown)
        self.assertEqual(run(['letters'])[0], 1, 'a command before setup explains itself')
        self.assertIn('app password, not your normal one', outbound.explain(smtplib.SMTPAuthenticationError(535, b'no')))

    def test_a_console_that_cannot_print_a_broker_name_does_not_crash(self):
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', '', '', '', 'other')
        roster.add_broker(self.state, 'Caf\u00e9 Data \u2019Broker\u2019', 'privacy@broker.example.com')
        tracker.accept_letters_warning(self.state)
        storage.save(self.state)
        plain = io.TextIOWrapper(io.BytesIO(), encoding='ascii')
        with mock.patch.object(sys, 'stdout', plain):
            self.assertEqual(cli.main(['letters']), 0)

    def test_the_new_choices_work_from_the_command_line_and_for_an_ai(self):
        self.person()
        tracker.accept_letters_warning(self.state)
        storage.save(self.state)
        with contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(cli.main(['find', 'broker 7']), 0)
            self.assertEqual(cli.main(['skip', 'broker 7']), 0)
            self.assertEqual(cli.main(['letters', '--limit', '50', '--match', 'broker']), 0)
            self.assertEqual(cli.main(['skip', 'broker 7', '--undo']), 0)
        text = shown.getvalue()
        self.assertIn('Example Broker 7  <privacy@broker7.example.com>  not asked yet', text)
        self.assertIn('Skipping 1 brokers: Example Broker 7', text)
        self.assertIn('Wrote 29 letters', text)
        self.assertIn('any second email, locality, region and country or territory you supplied', text)
        result = mcp_server.mcp_reply({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'fdb_find_brokers', 'arguments': {'text': 'broker 7'}}})['result']
        self.assertFalse(result['isError'])
        self.assertEqual(json.loads(result['content'][0]['text'])['brokers'][0]['status'], 'not asked yet')
        result = mcp_server.mcp_reply({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'fdb_form_demands_id', 'arguments': {'ref': 'req-nope'}}})['result']
        self.assertTrue(result['isError'])

    def test_cli_forms_supports_match(self):
        self.person('california')
        for key, name in (('form-a', 'Alpha Forms Inc'), ('form-b', 'Beta Lookup LLC'), ('form-c', 'Gamma Forms Ltd')):
            self.state['brokers'][key] = {'name': name, 'email': '', 'website': 'https://' + key + '.example.com'}
        storage.save(self.state)
        with contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(cli.main(['forms', '--match', 'nobody']), 0)
        self.assertIn('matching "nobody"', shown.getvalue())
        with contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(cli.main(['forms', '--match', 'beta']), 0)
        self.assertIn('1 broker insists on their own form', shown.getvalue())
        loaded = storage.load()
        self.assertEqual([loaded['brokers'][r['broker']]['name'] for r in loaded['requests'].values()], ['Beta Lookup LLC'])
        page = Path(storage.home(), 'outbox', 'forms.html').read_text(encoding='utf-8')
        self.assertIn('Beta Lookup LLC', page)
        self.assertNotIn('Alpha Forms Inc', page)
        self.assertNotIn('Gamma Forms Ltd', page)

    def test_form_sheets_are_never_advertised_as_unsent_email(self):
        self.person()
        self.state['brokers'] = {'me-form': {'name': 'Form Only', 'email': '', 'website': 'https://form.example.com'}}
        sheet = tracker.prepare_forms(self.state)[0]
        storage.save(self.state)

        def run(*args):
            with contextlib.redirect_stdout(io.StringIO()) as shown:
                self.assertEqual(cli.main(args), 0)
            return shown.getvalue()

        for command in ('list', 'find', 'status'):
            shown = run(command)
            self.assertIn('form sheet written, not submitted', shown)
            self.assertNotIn('letter written, not sent', shown)
        with mock.patch('builtins.input', side_effect=AssertionError), mock.patch.object(outbound, 'smtp_send') as send:
            for command in ('letters', 'send'):
                self.assertIn('forms --limit 0', run(command))
            self.assertEqual(tracker.send_all(self.state), [])
            send.assert_not_called()
        run('sent', 'all')
        self.assertIn('form sheet written', run('list'))
        run('sent', sheet['ref'])
        self.assertIn('sent, waiting', run('list'))
        self.assertNotIn('forms --limit 0', run('send'))

    def test_cli_list_shows_every_request_with_the_brokers_own_number_and_hides_the_companies_to_share(self):
        # Issue 115: one line per request, the broker's number beside ours; --hide leaves the companies out of a list to share.
        request = self.sent_request('california')
        ref, broker = request['ref'], self.state['brokers'][request['broker']]
        draft = tracker.prepare(self.state, 1)[0]
        replies.read_reply(self.state, ref, 'Re: ' + request['subject'] + '\n\nWe have received your request. Your request ID is DSR-10447.')
        storage.save(self.state)

        def run(*argv, code=0):
            with contextlib.redirect_stdout(io.StringIO()) as shown:
                self.assertEqual(cli.main(['list', *argv]), code)
            return shown.getvalue()
        shown = run()
        line = next(line for line in shown.splitlines() if ref in line)
        self.assertTrue(all(part in line for part in ('DSR-10447', broker['name'], 'they said "received"')), line)
        self.assertIn(draft['ref'] + '  not sent', shown)
        self.assertIn('2 requests.', shown)
        hidden = run('--hide')
        self.assertNotIn(broker['name'], hidden)
        self.assertNotIn('DSR-10447', hidden)
        self.assertIn('on record', hidden)
        self.assertIn('company 1', hidden)
        # The same list as a page in the outbox; hidden, it carries no company, number or note.
        page = storage.outbox('status.html')
        self.assertIn('status.html', run('--html'))
        self.assertTrue(all(part in page.read_text() for part in (broker['name'], 'DSR-10447', ref, 'not sent')))
        self.assertIn('status-shared.html', run('--html', '--hide'))
        self.assertEqual([part for part in (broker['name'], 'DSR-10447', 'Their reference') if part in storage.outbox('status-shared.html').read_text()], [])
        self.assertIn(broker['name'], page.read_text())
        self.assertIn('No requests to a company whose name contains', run('no company is called this'))
        self.assertIn('Noted: ' + ref + ' is CASE 4411 to them.', run('--theirs', ref, 'CASE 4411'))
        self.assertEqual(storage.load()['requests'][ref]['their_ref'], 'CASE 4411')
        self.assertIn('No request with reference req-00000000', run('--theirs', 'req-00000000', '1', code=1))
        with contextlib.redirect_stdout(io.StringIO()) as shown:
            cli.main(['find', broker['name']])
        self.assertIn('their number CASE 4411', shown.getvalue())
        # Fifty to a page; a page past the last shows the last.
        state = storage.load()
        self.assertEqual([tracker.listing(state, size=1, page=page)['page'] for page in (1, 2, 99)], [1, 2, 2])
        self.assertEqual(tracker.listing(state, size=1)['pages'], 2)

    def test_cli_reply_offers_the_requests_a_reply_without_its_reference_may_answer(self):
        # Issue 115: the broker rewrote the subject line. "find" shows each letter's reference, and "reply" offers the
        # requests to the company the reply names, by number.
        request = self.sent_request('california')
        broker = self.state['brokers'][request['broker']]
        storage.save(self.state)
        with contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(cli.main(['find', broker['name']]), 0)
        self.assertIn('\n      ' + request['ref'] + '  sent ', shown.getvalue())
        reply = Path(self.folder.name, 'reply.txt')
        reply.write_text('From: privacy@' + broker['email'].split('@')[1] + '\nSubject: Your privacy request\n\nYour information has been deleted.', encoding='utf-8')
        with mock.patch('builtins.input', lambda prompt='': '1'), contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(cli.main(['reply', str(reply)]), 0)
        self.assertIn('  1. ' + request['ref'] + '  ' + broker['name'] + '  sent ', shown.getvalue())
        self.assertEqual(storage.load()['requests'][request['ref']]['state'], 'done')

    def test_cli_sent_all_records_and_reports_queued_follow_up_mail(self):
        request = self.sent_request('california')
        ref = request['ref']
        replies.read_reply(self.state, ref, 'Please send a copy of your passport.')
        self.assertEqual([m['label'] for m in self.state['mail']], ['answer-wants_id'])
        storage.save(self.state)
        with contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(cli.main(['sent', 'all']), 0)
        output = shown.getvalue()
        self.assertIn('Marked as sent: ' + ref + ' (answer-wants_id)', output)
        self.assertNotIn('nothing', output)
        reloaded = storage.load()
        self.assertEqual(reloaded['mail'], [])
        self.assertTrue(any('Answer wants id sent.' in entry for entry in reloaded['requests'][ref]['log']))

    def test_cli_sent_with_a_mistyped_reference_says_so_and_records_nothing(self):
        self.person()
        draft = tracker.prepare(self.state, 1)[0]
        storage.save(self.state)
        with contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(cli.main(['sent', draft['ref'], 'req-nope']), 1)
        self.assertIn('No request with reference req-nope. Nothing was changed.', shown.getvalue())
        self.assertNotIn('Marked as sent', shown.getvalue())
        self.assertEqual(storage.load()['requests'][draft['ref']]['state'], 'draft')
