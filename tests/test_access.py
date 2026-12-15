"""Access requests, using the same offline mailbox and mail server as deletion."""
import contextlib
import hashlib
import io
import os
import smtplib
from email.message import EmailMessage
from pathlib import Path
from unittest import mock

from fuck_data_brokers import (access, cli, clock, disclosures, errors, inbound, pages, records,
                               replies, roster, storage, tracker)

from . import test_inbox
from .support import FdbCase


class AccessTests(FdbCase):
    def setUp(self):
        super().setUp()
        self.person('eu')
        os.environ.update(FDB_SMTP_HOST='smtp.example.com', FDB_IMAP_HOST='imap.example.com')

    def start(self, mode=access.SEQUENTIAL):
        access.configure(self.state, mode)
        self.request = tracker.prepare(self.state, 1)[0]
        self.ref = self.request['ref']
        self.send()
        self.record = ('Complete disclosure. This is our entire record for you. Nothing is pending.\n'
                       'Marketing email: avery@example.com\nCollected directly on: 2020-03-01\n'
                       'Used only for marketing until unsubscribe. No recipients, transfers or automated decisions. '
                       'Rights include correction, erasure, restriction, objection and complaint to a supervisory authority.')

    def approve(self):
        access.confirm_review(self.request, self.request['responses'][-1]['digest'])
        return access.authorize(self.state, self.ref)

    def send(self):
        seen, server, fast = self.mail_server()
        with server, fast:
            tracker.send_all(self.state, 1, 'synthetic')
        return seen['messages']

    def message(self, body=None):
        msg = EmailMessage()
        msg['Subject'] = 'Re: ' + self.request['subject']
        msg['From'] = self.request['recipient']
        msg['In-Reply-To'] = self.request['sent_ids'][0]
        msg['Authentication-Results'] = 'mx.example.org; dmarc=pass header.from=' + self.request['recipient'].split('@')[1]
        msg.set_content(self.record if body is None else body)
        return msg

    def read(self, *messages):
        server, _ = test_inbox.InboxTests().imap_server({self.ref: {str(i).encode(): bytes(m) for i, m in enumerate(messages, 1)}})
        return inbound.inbox(self.state, 'app-password-for-test', server)

    def test_reviewed_record_queues_once_then_tracks_separate_deletion(self):
        self.start()
        self.read(self.message())
        self.assertNotIn('deletion', self.request)
        self.approve()
        child = self.state['requests'][self.request['deletion']]
        self.assertEqual(self.request['approval'], 'manual')
        self.assertIn(self.ref, child['body'])
        self.assertIn('Article 19', child['body'])
        self.assertEqual(child['due_at'], 0)
        self.assertFalse(self.read(self.message()))
        with mock.patch.object(clock, 'now', return_value=clock.now() + clock.DAY * 5):
            self.assertEqual(self.send()[0]['Subject'], child['subject'])
        self.assertGreater(child['due_at'], self.request['due_at'])
        self.assertFalse(self.send())
        replies.read_reply(self.state, child['ref'], 'We have deleted your data.')
        self.assertEqual(child['state'], 'done')
        self.assertEqual(self.request['state'], 'potential disclosure')
        self.assertEqual(len(self.state['requests']), 2)

    def test_access_alone_and_form_isolation(self):
        self.start('access')
        self.assertIn('Article 15', self.request['body'])
        self.assertIn('Article 22', self.request['body'])
        self.assertNotIn('delete', self.request['body'].lower())
        self.read(self.message())
        with self.assertRaises(errors.Oops):
            access.authorize(self.state, self.ref)
        with self.assertRaises(errors.Oops):
            tracker.prepare_forms(self.state)
        with self.assertRaises(errors.Oops):
            tracker.form_problem(self.state, self.ref, 'broken')
        self.assertFalse(records.unsent(self.state))

    def test_manual_approval_after_pasted_reply_and_later_opt_in(self):
        self.start()
        self.state['auto_delete'] = True
        with self.assertRaises(errors.Oops):
            access.authorize(self.state, self.ref)
        for _ in range(2):
            replies.read_reply(self.state, self.ref, self.record)
        self.assertEqual(len(self.request['responses']), 1)
        self.assertFalse(records.unsent(self.state))
        child = self.approve()
        self.assertEqual(access.authorize(self.state, self.ref), child)
        self.assertEqual(len(records.unsent(self.state)), 1)

    def test_no_free_text_can_authorize(self):
        self.start()
        for body in ('Received', 'We will send a copy', 'Download https://example.com', 'No matching data',
                     'Verify your identity', 'Partial disclosure', 'We refuse', 'Your data has been deleted.',
                     '> ' + self.record, self.record + '\nPending verification', self.record.replace('avery', 'another'),
                     self.record.replace('2020-03-01', '2020-02-31'), 'Unrelated'):
            with self.subTest(body=body):
                self.read(self.message(body))
                self.assertNotIn('deletion', self.request)
                self.assertFalse(any(e.get('evidence') for e in self.request['responses']))

    def test_only_exact_thread_sender_and_plain_body(self):
        self.start()
        for header, value in [('From', 'someone@example.org'), ('Subject', 'Other ' + self.ref),
                              ('In-Reply-To', '<other@example.com>')]:
            msg = self.message()
            msg.replace_header(header, value)
            self.read(msg)
            self.assertNotIn('deletion', self.request)
            self.assertNotIn('responses', self.request)
        for filename in ('../policy.pdf', 'protected.zip', 'unknown'):
            msg = self.message()
            msg.add_attachment(b'opaque', maintype='application', subtype='octet-stream', filename=filename)
            self.read(msg)
            self.assertFalse(any(e.get('evidence') for e in self.request['responses']))
        self.assertFalse((storage.home() / 'policy.pdf').exists())

    def test_conflict_in_one_batch(self):
        self.start()
        self.read(self.message(), self.message('We require verification.'))
        self.assertNotIn('deletion', self.request)

    def test_later_conflict_stops_delivery(self):
        self.start()
        self.read(self.message())
        self.assertNotIn('deletion', self.request)
        self.approve()
        self.read(self.message('Correction. This was partial.'))
        self.assertFalse(self.send())

    def test_disable_persists_across_reenable_manual_override(self):
        self.start()
        self.read(self.message())
        access.configure(self.state, access.SEQUENTIAL)
        self.state['auto_delete'] = True
        self.assertFalse(self.send())
        self.approve()
        self.assertEqual(len(self.send()), 1)

    def test_missing_or_changed_copy_blocks_delivery(self):
        self.start()
        self.read(self.message())
        self.assertNotIn('deletion', self.request)
        self.approve()
        path = disclosures.folder() / self.request['responses'][0]['copy']
        path.write_bytes(b'changed')
        self.assertFalse(self.send())
        path.unlink()
        self.assertFalse(self.send())

    def test_recipient_and_identity_are_bound(self):
        self.start()
        self.read(self.message())
        self.assertNotIn('deletion', self.request)
        self.approve()
        broker = self.state['brokers'][self.request['broker']]
        with mock.patch.dict(broker, email='changed@example.org'):
            self.assertFalse(self.send())
        with mock.patch.dict(self.state['profile'], name='Different Person'):
            tracker.redraft(self.state)
            self.assertFalse(self.send())
        roster.skip_brokers(self.state, broker['name'], False)
        self.assertFalse(self.send())

    def test_disconnect_holds_across_restart(self):
        self.start()
        self.read(self.message())
        self.assertNotIn('deletion', self.request)
        self.approve()
        _, server, fast = self.mail_server(fail_after=0)
        with server, fast, self.assertRaises(smtplib.SMTPServerDisconnected):
            tracker.send_all(self.state, 1, 'synthetic')
        self.state = storage.load()
        self.assertFalse(self.send())
        self.assertEqual(self.state['requests'][self.request['deletion']]['sent_at'], 0)

    def test_private_exclusive_bounded_storage(self):
        key = disclosures.retain(b'reply')
        path = disclosures.folder() / key
        self.assertEqual(path.read_bytes(), b'reply')
        self.assertFalse(disclosures.available('../state.json'))
        self.assertFalse(disclosures.retain(b'x' * (disclosures.LIMIT + 1)))
        if os.name == 'posix':
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
        path.write_bytes(b'different')
        self.assertFalse(disclosures.retain(b'reply'))
        self.assertEqual(path.read_bytes(), b'different')
        with mock.patch.object(os, 'fsync', side_effect=OSError):
            self.assertFalse(disclosures.retain(b'interrupted'))
        self.assertEqual(list(path.parent.iterdir()), [path])

    def test_link_cannot_substitute_copy(self):
        target = storage.home() / 'target'
        target.write_bytes(b'reply')
        key = hashlib.sha256(b'reply').hexdigest()
        try:
            (disclosures.folder() / key).symlink_to(target)
        except OSError:
            self.skipTest('No symlink permission')
        self.assertFalse(disclosures.retain(b'reply'))
        self.assertFalse(disclosures.available(key))

    def test_legacy_state_and_cli_override(self):
        old = tracker.prepare(self.state, 1)[0]
        self.state.update(custom='preserve', auto_delete=True)
        storage.save(self.state)
        with contextlib.redirect_stdout(io.StringIO()):
            for args in (['preferences', '--mode', access.SEQUENTIAL],
                         ['letters', '--mode', 'access', '--limit', '1'], ['preferences', '--mode', 'delete']):
                self.assertEqual(cli.run_cli(args), 0)
        saved = storage.load()
        self.assertEqual(saved['custom'], 'preserve')
        self.assertEqual(saved['requests'][old['ref']], old)
        self.assertEqual(list(saved['requests'].values())[-1]['mode'], 'access')
        self.assertFalse(saved.get('auto_delete'))

    def test_voluntary_reply_only_and_escaped_page(self):
        self.state['profile'].update(place='other', reply_only=True, email2='known@example.org', name='<Example>')
        request = tracker.prepare(self.state, 1, mode='access')[0]
        self.assertIn('voluntary', request['body'])
        self.assertIn('known@example.org', request['body'])
        self.assertIn('only for privacy requests', request['body'])
        self.assertNotIn('GDPR', request['body'])
        html = Path(pages.write_send_page(self.state)).read_text(encoding='utf-8')
        self.assertIn('&lt;Example&gt;', html)
        self.assertNotIn('<Example>', html)

    def test_calendar_month_and_reminder(self):
        with mock.patch.object(clock, 'now', return_value=1706659200):
            self.start()
        self.assertEqual(clock.day(self.request['due_at']), '2024-02-29')
        self.assertIn('copy', tracker.chase(self.state)['reminders'][0]['body'])
        self.assertFalse(tracker.chase(self.state)['reminders'])
        self.read(self.message('Verify your identity.'))
        self.assertFalse(records.unsent(self.state))

    def test_authentication_and_malformed_replies(self):
        self.start()
        for value in ('', 'mx.example.org; dmarc=pass header.from=other.example', 'mx.example.org; dmarc=fail'):
            message = self.message()
            message.replace_header('Authentication-Results', value)
            self.read(message)
            self.assertNotIn('deletion', self.request)
        message = self.message()
        message['Auto-Submitted'] = 'auto-replied'
        self.read(message)
        self.assertNotIn('deletion', self.request)

    def test_failed_scan_pauses_pending_deletion(self):
        self.start()
        self.read(self.message())
        self.assertNotIn('deletion', self.request)
        self.approve()
        with mock.patch.object(inbound, 'read_mail', side_effect=OSError), self.assertRaises(OSError):
            inbound.inbox(self.state)
        self.assertFalse(self.send())
        self.read(self.message())
        self.assertEqual(len(self.send()), 1)

    def test_reused_message_id_with_contradictory_body(self):
        self.start()
        first, second = self.message(), self.message('We have no matching data')
        first['Message-ID'] = second['Message-ID'] = '<same@example.org>'
        self.read(first, second)
        self.assertEqual(len(self.request['responses']), 2)
        self.assertNotIn('deletion', self.request)

    def test_scheduled_round_trip_and_limit(self):
        self.start()
        server, _ = test_inbox.InboxTests().imap_server({self.ref: {b'1': bytes(self.message())}})
        seen, smtp, fast = self.mail_server()
        self.state['brokers'] = {self.request['broker']: self.state['brokers'][self.request['broker']]}
        with mock.patch.object(roster, 'load_brokers', return_value={'new': 0}), smtp, fast, \
                mock.patch.dict(os.environ, {'FDB_SMTP_PASS': 'app-password-for-test'}), \
                mock.patch.object(inbound, 'reach', side_effect=lambda *args: server('imap.example.org')):
            first = tracker.routine(self.state, 0, send=True, read=True)
            self.assertFalse(first['sent'])
            self.assertEqual(first['letters_written'], 0)
            self.assertNotIn('deletion', self.request)
            self.approve()
            second = tracker.routine(self.state, 1, send=True, read=True)
            self.assertEqual(second['sent'], [self.request['deletion']])
            self.assertFalse(tracker.routine(self.state, 1, send=True, read=True)['sent'])
        self.assertEqual(len(seen['messages']), 1)

    def test_manual_cli_and_no_mcp_approval(self):
        from fuck_data_brokers import mcp_server
        self.start()
        self.read(self.message('Here is a copy of your information. Complete disclosure.\nEmail: avery@example.com'))
        storage.save(self.state)
        with self.assertRaises(errors.Oops):
            mcp_server.run_tool('approve-deletion', {'ref': self.ref})
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.run_cli(['review', self.ref]), 0)
            self.assertEqual(cli.run_cli(['approve-deletion', self.ref]), 1)
            with mock.patch('fuck_data_brokers.prompts.ask', return_value='REVIEWED'):
                self.assertEqual(cli.run_cli(['review', '--confirm', self.ref]), 0)
            self.assertEqual(cli.run_cli(['approve-deletion', self.ref]), 0)
        self.assertIn('disclosures', output.getvalue())
        self.assertNotIn('Here is a copy', output.getvalue())
        self.assertEqual(storage.load()['requests'][self.ref]['approval'], 'manual')

    def test_manual_approval_bound_to_retained_reply_across_channels(self):
        from fuck_data_brokers import mcp_server
        self.start()
        self.read(self.message('Here is your copy. ' + self.record))
        child = self.approve()
        path = disclosures.folder() / self.request['responses'][0]['copy']
        path.write_bytes(b'changed')
        storage.save(self.state)
        self.assertNotIn(child['ref'], Path(pages.write_send_page(self.state)).read_text(encoding='utf-8'))
        with mock.patch.dict(os.environ, {'FDB_SMTP_PASS': 'app-password-for-test'}), \
                mock.patch('fuck_data_brokers.outbound.smtp_send') as smtp:
            self.assertEqual(mcp_server.call_tool('fdb_send', {})['sent'], [])
            smtp.assert_not_called()
        self.assertFalse(self.send())
        with self.assertRaises(errors.Oops):
            access.authorize(self.state, self.ref)
        path.unlink()
        replies.read_reply(self.state, self.ref, 'Corrected copy. ' + self.record)
        self.assertFalse(self.send())
        self.assertEqual(self.approve(), child)
        self.assertEqual(len(self.send()), 1)

    def test_manual_approval_requires_retention(self):
        self.start()
        with mock.patch.object(disclosures, 'retain', return_value=''):
            replies.read_reply(self.state, self.ref, self.record)
        with self.assertRaises(errors.Oops):
            access.authorize(self.state, self.ref)
        self.rejected()
        replies.read_reply(self.state, self.ref, self.record)
        self.assertEqual(len(self.request['responses']), 1)
        self.approve()
        self.assertEqual(len(self.send()), 1)

    def test_ambiguous_staged_references_and_form_lookup(self):
        from fuck_data_brokers import formcheck
        self.start('access')
        msg = self.message()
        msg.replace_header('Subject', self.ref + ' req-aaaaaaaa req-bbbbbbbb')
        self.read(msg)
        self.assertNotIn('responses', self.request)
        with self.assertRaises(errors.Oops):
            replies.read_reply(self.state, '', msg['Subject'])
        with mock.patch.object(formcheck, 'check_form') as check, self.assertRaises(errors.Oops):
            formcheck.form_check(self.state, self.ref, 'https://example.org')
        check.assert_not_called()

    def test_real_transport_cannot_trust_message_headers_or_old_approval(self):
        self.start()
        self.read(self.message())
        child = self.approve()
        self.request.update(approval='automatic', automatic=True)
        self.state['auto_delete'] = True
        storage.save(self.state)
        self.assertFalse(self.send())
        self.assertNotIn(child['ref'], Path(pages.write_send_page(storage.load())).read_text(encoding='utf-8'))
        access.authorize(self.state, self.ref)
        self.assertEqual(len(self.send()), 1)

    def test_forged_pass_and_known_thread_never_authorize(self):
        self.start()
        self.state['auto_delete'] = self.request['automatic'] = True
        self.read(self.message())
        self.assertNotIn('deletion', self.request)
        self.assertNotIn('evidence', self.request['responses'][0])
        self.assertNotIn('auto_delete', tracker.status(self.state))
        self.assertNotIn('Complete disclosure.', tracker.prepare(self.state, 1)[0]['body'])

    def test_production_menu_and_scheduled_manual_send(self):
        from fuck_data_brokers import commands, prompts
        with mock.patch.object(prompts, 'ask', side_effect=[access.SEQUENTIAL]), contextlib.redirect_stdout(io.StringIO()):
            commands.preferences(self.state)
        self.assertFalse(self.state.get('auto_delete'))
        self.start()
        self.read(self.message())
        self.state['brokers'] = {self.request['broker']: self.state['brokers'][self.request['broker']]}
        seen, smtp, fast = self.mail_server()
        with mock.patch.object(roster, 'load_brokers', return_value={'new': 0}), smtp, fast, \
                mock.patch.dict(os.environ, {'FDB_SMTP_PASS': 'app-password-for-test'}):
            self.assertFalse(tracker.routine(self.state, 1, send=True)['sent'])
            child = self.approve()
            self.assertEqual(tracker.routine(self.state, 1, send=True)['sent'], [child['ref']])
            self.assertFalse(tracker.routine(self.state, 1, send=True)['sent'])
        self.assertEqual(len(seen['messages']), 1)

    def test_classification_is_stage_specific(self):
        for text, expected in [('We received your request', 'acknowledged'), ('We need verification', 'verification required'),
                               ('No data found', 'no data reported'), ('Partial data', 'partial'),
                               ('We cannot comply', 'refused'), ('We need an extension', 'extension reported'),
                               ('Download https://example.org', 'link for review'),
                               ('Your data was deleted.', 'premature deletion reported')]:
            self.assertEqual(access.classify(text, 'access'), expected)
        self.assertEqual(access.classify('You have opted out.', 'delete'), 'suppressed')
        self.assertEqual(access.classify('Thanks\n> We deleted your data.', 'delete'), 'response received')

    def test_disclosure_failure_and_unavailable_lock(self):
        self.start()
        with mock.patch.object(disclosures, 'retain', return_value=''):
            self.read(self.message())
        self.assertEqual(self.request['state'], 'copy unavailable')
        self.assertFalse(self.send())
        with mock.patch.object(storage, 'lock_available', False), self.assertRaises(errors.Oops):
            access.authorize(self.state, self.ref)

    def test_smtp_rejection_does_not_convert_to_deletion_form(self):
        access.configure(self.state, 'access')
        request = tracker.prepare(self.state, 1)[0]
        _, server, fast = self.mail_server(refuse=[request['recipient']])
        with server, fast:
            tracker.send_all(self.state, 1, 'synthetic')
        self.assertEqual(request['state'], 'bounced')
        self.assertEqual(request['sent_at'], 0)
        self.assertFalse(records.form_waiting(request))

    def test_approved_delivery_rechecks_after_queue_selection(self):
        from fuck_data_brokers import outbound
        self.start()
        self.read(self.message())
        self.assertNotIn('deletion', self.request)
        self.approve()
        original = outbound.ready_message

        def remove_copy(*args, **kwargs):
            (disclosures.folder() / self.request['responses'][0]['copy']).unlink()
            return original(*args, **kwargs)

        with mock.patch.object(outbound, 'ready_message', remove_copy), self.assertRaises(errors.Oops):
            self.send()
        self.assertEqual(self.state['requests'][self.request['deletion']]['sent_at'], 0)

    def test_untrusted_or_unrelated_reply_is_not_retained(self):
        self.start()
        msg = self.message()
        msg.replace_header('From', 'someone@example.org')
        self.read(msg)
        self.assertNotIn('responses', self.request)
        self.assertFalse((storage.home() / 'disclosures').exists())
        self.read(self.message())
        self.assertNotIn('deletion', self.request)

    def test_menu_preferences_never_enable_automatic_approval(self):
        from fuck_data_brokers import commands, prompts
        with contextlib.redirect_stdout(io.StringIO()):
            with mock.patch.object(prompts, 'ask', side_effect=['access']):
                commands.preferences(self.state)
            self.assertFalse(self.state.get('auto_delete'))
            with mock.patch.object(prompts, 'ask', side_effect=[access.SEQUENTIAL, 'yes']):
                commands.preferences(self.state)
            self.assertFalse(self.state.get('auto_delete'))

    def test_independent_deletion_reminder_and_opt_out(self):
        self.start()
        self.read(self.message())
        self.assertNotIn('deletion', self.request)
        self.approve()
        self.send()
        child = self.state['requests'][self.request['deletion']]
        with mock.patch.object(clock, 'now', return_value=child['due_at'] + clock.DAY):
            self.assertNotIn('body', tracker.chase(self.state)['reminders'][0])
            self.assertIn('confirm deletion', records.unsent(self.state)[0]['body'])
            self.assertFalse(list(storage.outbox('send.html').parent.glob(child['ref'] + '*.eml')))
        replies.read_reply(self.state, child['ref'], 'You have opted out.')
        self.assertEqual(child['state'], 'suppressed')
        self.assertFalse(records.unsent(self.state))

    def batch(self):
        access.configure(self.state, access.SEQUENTIAL)
        requests = tracker.prepare(self.state, 3)
        requests += tracker.prepare(self.state, 1, mode='access')
        tracker.mark_sent(self.state, [r['ref'] for r in requests])
        for r in requests:
            replies.read_reply(self.state, r['ref'], 'Disclosure for ' + r['ref'] + '\nMarketing address on file: avery@example.com')
        storage.save(self.state)
        return [r['ref'] for r in requests]

    def test_batch_cli_checks_each_selection_and_preserves_partial_success(self):
        a, b, c, only = self.batch()
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.run_cli(['review']), 0)
            for ref in (a, b, c, only):
                self.assertIn(ref, out.getvalue())
            with mock.patch('fuck_data_brokers.prompts.ask', side_effect=['REVIEWED', 'REVIEWED', '', 'REVIEWED']):
                self.assertEqual(cli.run_cli(['review', '--confirm', a, b, c, only]), 0)
            args = ['approve-deletion', a, c, b, a, only, 'unknown']
            self.assertEqual(cli.run_cli(args), 1)
            self.assertEqual(cli.run_cli(['approve-deletion', a, b]), 0)
        self.assertIn('Approved ' + b, out.getvalue())
        self.assertIn('Skipped ' + a, out.getvalue())
        self.assertIn('Rejected ' + c, out.getvalue())
        state = storage.load()
        self.assertEqual(len(state['requests']), 6)
        self.assertEqual({state['requests'][m['ref']]['parent'] for m in records.unsent(state)}, {a, b})
        self.assertNotIn('deletion', state['requests'][only])

    def test_menu_batch_requires_explicit_confirmation(self):
        from fuck_data_brokers import commands, prompts
        a, b, _, _ = self.batch()
        refs = a + ' ' + b
        with contextlib.redirect_stdout(io.StringIO()):
            with mock.patch.object(prompts, 'ask', side_effect=[refs, 'REVIEWED', 'REVIEWED', refs, '']):
                commands.review(self.state)
            self.assertFalse(records.unsent(self.state))
            with mock.patch.object(prompts, 'ask', side_effect=['', refs, 'DELETE']):
                commands.review(self.state)
        self.assertEqual(len(records.unsent(self.state)), 2)

    def test_changed_review_before_batch_and_incomplete_replies(self):
        a, b, c, _ = self.batch()
        for ref in (a, b, c):
            request = self.state['requests'][ref]
            access.confirm_review(request, access.reviewed_copy(request))
        replies.read_reply(self.state, a, 'Correction. Partial disclosure.')
        with self.assertRaises(errors.Oops):
            access.confirm_review(self.state['requests'][a], self.state['requests'][a]['responses'][-1]['digest'])
        (disclosures.folder() / self.state['requests'][b]['reviewed']).unlink()
        (disclosures.folder() / self.state['requests'][c]['reviewed']).write_bytes(b'changed')
        for ref in (a, b, c):
            with self.assertRaises(errors.Oops):
                access.authorize(self.state, ref)
        self.assertFalse(records.unsent(self.state))

    def test_stale_page_has_no_delivery_controls_and_skip_revokes(self):
        self.start()
        self.read(self.message())
        child = self.approve()
        path = Path(pages.write_send_page(self.state))
        stale = path.read_text(encoding='utf-8')
        self.assertIn(child['ref'], stale)
        for text in ('mailto:', 'mail.google.com', child['subject'], child['body'], '<button'):
            self.assertNotIn(text, stale)
        self.assertNotIn('draft', child)
        self.assertFalse(list(path.parent.glob(child['ref'] + '*.eml')))
        self.assertFalse(tracker.record_sent(self.state, ['all']))
        with self.assertRaises(errors.Oops):
            tracker.record_sent(self.state, [child['ref']])
        roster.skip_brokers(self.state, child['ref'])
        storage.save(self.state)
        self.assertNotIn(child['ref'], path.read_text(encoding='utf-8'))
        roster.skip_brokers(self.state, self.state['brokers'][child['broker']]['name'], True)
        with self.assertRaises(errors.Oops):
            access.authorize(self.state, self.ref)
        self.assertFalse(self.send())

    def test_mixed_queue_keeps_ordinary_manual_export(self):
        self.start()
        self.read(self.message())
        child = self.approve()
        ordinary = tracker.prepare(self.state, 1, mode='delete')[0]
        self.assertTrue(Path(ordinary['draft']).exists())
        html = Path(pages.write_send_page(self.state)).read_text(encoding='utf-8')
        self.assertIn('mailto:', html)
        self.assertNotIn(child['subject'], html)
        self.assertEqual(tracker.record_sent(self.state, ['all']), [ordinary['ref']])
        self.assertEqual(self.send()[0]['Subject'], child['subject'])

    def test_oversize_with_no_size_hint_blocks_previous_approval(self):
        self.start()
        self.read(self.message())
        self.approve()
        raw = bytes(self.message('x' * 4096))
        server, calls = test_inbox.InboxTests().imap_server({self.ref: {b"1": raw}}, sizes=False)
        with mock.patch.object(disclosures, 'LIMIT', 2048):
            found = inbound.inbox(self.state, 'app-password-for-test', server)
        self.assertIn(('fetch', '(BODY.PEEK[]<0.2049>)'), calls)
        self.assertEqual(found[0]['kind'], 'oversize')
        self.assertFalse(self.send())
        with self.assertRaises(errors.Oops):
            access.authorize(self.state, self.ref)

    def test_imap_size_mismatch_stops_pending_delivery_across_restart(self):
        self.start()
        self.read(self.message())
        self.approve()
        raw = bytes(self.message('Correction'))
        server, calls = test_inbox.InboxTests().imap_server({self.ref: {b"1": raw}}, sizes=False)
        original = server.fetch

        def truncated(box, number, fields):
            status, data = original(box, number, fields)
            if fields.startswith('(INTERNALDATE'):
                prefix, head = data[1]  # the fixture sends an unsolicited flag update first
                data[1] = (prefix.replace(b'INTERNALDATE', b'RFC822.SIZE 4096 INTERNALDATE'), head)
            return status, data

        with mock.patch.object(server, 'fetch', truncated), self.assertRaisesRegex(errors.Oops, 'Incomplete message'):
            inbound.inbox(self.state, 'app-password-for-test', server)
        self.assertTrue(any('<0.65537>' in call[1] for call in calls if call[0] == 'fetch'))
        self.state = storage.load()
        self.assertFalse(self.send())
        self.assertEqual(len(self.state['requests'][self.ref]['responses']), 1)

    def test_cloud_sender_checks_copy_after_durable_hold(self):
        from fuck_data_brokers import cloudmail, mailsettings
        self.start()
        self.read(self.message())
        self.approve()
        save = storage.save

        def interrupt(state):
            save(state)
            (disclosures.folder() / self.request['reviewed']).unlink(missing_ok=True)

        with mock.patch.object(mailsettings, 'load', return_value={'transport': 'graph'}), \
                mock.patch.object(cloudmail, 'connect') as connect, mock.patch.object(storage, 'save', interrupt):
            with self.assertRaises(errors.Oops):
                tracker.send_all(self.state)
            connect.return_value.send.assert_not_called()

    def test_overlapping_lock_cannot_reenter_on_another_thread(self):
        from concurrent.futures import ThreadPoolExecutor

        def second():
            with storage.one_at_a_time(wait=0):
                return True

        with storage.one_at_a_time(), ThreadPoolExecutor(max_workers=1) as pool:
            with self.assertRaises(errors.Oops):
                pool.submit(second).result()

    def test_interrupted_after_acceptance_keeps_hold_until_reconciled(self):
        self.start()
        self.read(self.message())
        child = self.approve()
        save = storage.save

        def interrupt(state):
            if child['sent_at']:
                raise OSError('interrupted')
            save(state)

        with mock.patch.object(storage, 'save', interrupt), self.assertRaisesRegex(errors.Oops, 'Mail accepted but saving failed'):
            self.send()
        self.state = storage.load()
        self.assertFalse(self.send())
        from fuck_data_brokers import mcp_server
        with self.assertRaises(errors.Oops):
            mcp_server.call_tool('fdb_mark_sent', {'refs': child['ref']})
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.run_cli(['sent', child['ref']]), 0)
        self.state = storage.load()
        self.assertTrue(self.state['requests'][child['ref']]['sent_at'])
        self.assertFalse(self.send())

    def test_cli_scheduled_batch_from_access_to_deletion(self):
        from fuck_data_brokers import mcp_server
        self.state['brokers'] = dict(list(self.state['brokers'].items())[:2])
        storage.save(self.state)
        seen, smtp, fast = self.mail_server()
        mailbox = {}
        with contextlib.redirect_stdout(io.StringIO()) as output, smtp, fast, \
                mock.patch.dict(os.environ, {'FDB_SMTP_PASS': 'app-password-for-test'}), \
                mock.patch.object(roster, 'load_brokers', return_value={'new': 0}), \
                mock.patch.object(inbound, 'reach', side_effect=lambda *args: test_inbox.InboxTests().imap_server(mailbox)[0]('imap.example.org')):
            self.assertEqual(cli.run_cli(['preferences', '--mode', 'access-then-delete']), 0)
            auto = ['auto', '--inbox', '--send']
            self.assertEqual(cli.run_cli(auto), 0)
            self.assertEqual(len(seen['messages']), 2)
            requests = storage.load()['requests']
            for i, request in enumerate(requests.values()):
                self.request = request
                mailbox[request['ref']] = {str(i + 1).encode(): bytes(self.message('Here is a copy of your information. Complete disclosure.\nEmail: avery@example.com'))}
            self.assertEqual(cli.run_cli(auto), 0)
            self.assertEqual(len(seen['messages']), 2)
            self.assertEqual(cli.run_cli(['review']), 0)
            self.assertIn('2 access replies', output.getvalue())
            with mock.patch('sys.stdin', io.StringIO('REVIEWED\nREVIEWED\n')):
                self.assertEqual(cli.run_cli(['review', '--confirm', *requests]), 0)
            self.assertEqual(cli.run_cli(['approve-deletion', *requests]), 0)
            self.assertEqual(cli.run_cli(auto), 0)
            self.assertEqual(len(seen['messages']), 4)
            self.assertFalse(mcp_server.call_tool('fdb_send', {})['sent'])
        for msg in seen['messages'][2:]:
            self.assertIn('Deletion and opt-out', msg['Subject'])
        for request in storage.load()['requests'].values():
            self.assertGreater(request['due_at'], request['sent_at'])

    def test_mcp_and_menu_use_same_authorization_boundary(self):
        from fuck_data_brokers import commands, mcp_server
        self.start()
        self.read(self.message())
        child = self.approve()
        storage.save(self.state)
        seen, smtp, fast = self.mail_server()
        with smtp, fast, mock.patch.dict(os.environ, {'FDB_SMTP_PASS': 'app-password-for-test'}):
            self.assertEqual(mcp_server.call_tool('fdb_send', {})['sent'], [child['ref']])
            with contextlib.redirect_stdout(io.StringIO()):
                commands.send_menu(storage.load())
        self.assertEqual(len(seen['messages']), 1)

    def test_uncertain_reminder_stays_held_on_later_mail(self):
        from fuck_data_brokers import commands
        self.start()
        with mock.patch.object(clock, 'now', return_value=self.request['due_at'] + 10):
            tracker.chase(self.state)
        _, smtp, fast = self.mail_server(fail_after=0)
        with smtp, fast, self.assertRaises(smtplib.SMTPServerDisconnected):
            tracker.send_all(self.state, 1, 'synthetic')
        self.read(self.message())
        self.assertEqual(self.request['sending'], 'reminder')
        with self.assertRaises(errors.Oops):
            self.approve()
        with contextlib.redirect_stdout(io.StringIO()):
            commands.retry_delivery(self.state, self.ref)
        self.assertFalse(self.send())
        self.assertFalse(self.state['mail'])

    def blocked(self):
        from fuck_data_brokers import cloudmail, mailsettings, outbound
        with mock.patch.object(outbound, 'smtp_send') as smtp:
            self.assertFalse(tracker.send_all(self.state, 10, 'synthetic'))
            smtp.assert_not_called()
        with mock.patch.object(mailsettings, 'load', return_value={'transport': 'graph'}), mock.patch.object(cloudmail, 'connect') as client:
            self.assertFalse(tracker.send_all(self.state))
            client.return_value.send.assert_not_called()
            client.assert_not_called()

    def rejected(self):
        from fuck_data_brokers import commands, prompts
        with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(prompts, 'ask', return_value='REVIEWED'):
            commands.review(self.state, [self.ref], True)
            with self.assertRaises(errors.Oops):
                commands.approve(self.state, [self.ref])
        self.assertNotIn('reviewed', self.request)
        self.blocked()

    def test_setup_preserves_mode_and_regenerates_before_save(self):
        from fuck_data_brokers import prompts
        draft = tracker.prepare(self.state, 1)[0]
        access.configure(self.state, 'access')
        storage.save(self.state)
        answers = ['New Example', 'new@example.org', '', '', 'USA', '', '', 'california']
        with contextlib.redirect_stdout(io.StringIO()), mock.patch('sys.stdin.isatty', return_value=True):
            for failure in (EOFError, KeyboardInterrupt):
                with mock.patch.object(prompts, 'ask', side_effect=answers[:2] + [failure]):
                    self.assertEqual(cli.run_cli(['setup']), 130)
                self.assertEqual(storage.load()['profile'], self.state['profile'])
            with mock.patch.object(prompts, 'ask', side_effect=answers + ['invalid']) as ask:
                self.assertEqual(cli.run_cli(['setup']), 0)
                self.assertEqual(ask.call_count, len(answers))
            with mock.patch.object(prompts, 'ask', return_value='invalid'):
                self.assertEqual(cli.run_cli(['preferences']), 1)
        self.state = storage.load()
        self.assertEqual(self.state['request_mode'], 'access')
        current = self.state['requests'][draft['ref']]
        self.assertNotEqual(current['law'], draft['law'])
        msg, = self.send()
        self.assertEqual(msg['From'], 'new@example.org')
        self.assertEqual(msg['Subject'], current['subject'])
        self.assertEqual(msg.get_content().strip(), current['body'].strip())
        self.assertIn('New Example', current['body'])
        self.assertNotIn('Avery', current['body'])

    def test_rewritten_corrections_and_thread_conflicts(self):
        self.start()
        self.read(self.message())
        for index, (subject, body, header) in enumerate([
                ('Correction', 'Partial ' + self.ref.upper(), None),
                ('Revised', 'Partial', 'References'),
                ('More information', 'Partial', 'In-Reply-To'),
                (self.request['subject'].upper(), 'Partial', None),
                (self.request['subject'], 'Complete disclosure req-ffffffff', None),
                (self.request['subject'], 'Partial', None)]):
            with self.subTest(subject=subject):
                if index:
                    replies.read_reply(self.state, self.ref, self.record + str(index))
                self.approve()
                msg = self.message(body)
                msg.replace_header('Subject', subject)
                del msg['In-Reply-To']
                if header:
                    msg[header] = self.request['sent_ids'][0]
                self.read(msg)
                self.rejected()

    def test_unrelated_same_sender_does_not_suspend(self):
        self.start()
        self.read(self.message())
        self.approve()
        msg = self.message('Newsletter')
        msg.replace_header('Subject', 'Weekly update')
        del msg['In-Reply-To']
        self.read(msg)
        self.assertEqual(len(self.send()), 1)

    def test_inconsistent_restored_links_cannot_export_or_send(self):
        import copy
        from fuck_data_brokers import mcp_server
        self.start()
        self.read(self.message())
        child = self.approve()
        ref = child['ref']
        original = self.state
        for key, field, value in [(ref, 'stage', None), (ref, 'parent', None), (ref, 'parent', 'req-ffffffff'),
                                  (ref, 'mode', 'access'), (ref, 'stage', 'access'), (ref, 'law', 'policy'),
                                  (ref, 'ref', 'req-ffffffff'), (self.ref, 'deletion', None), (self.ref, 'stage', None),
                                  (self.ref, 'mode', 'access'), (self.ref, 'parent', ref)]:
            with self.subTest(field=field, value=value):
                self.state = copy.deepcopy(original)
                item = self.state['requests'][key]
                if value is None:
                    del item[field]
                else:
                    item[field] = value
                storage.save(self.state)
                with self.assertRaises(errors.Oops):
                    storage.load()
                with self.assertRaises(errors.Oops):
                    tracker.record_sent(self.state, [ref])
                with self.assertRaises(errors.Oops):
                    mcp_server.call_tool('fdb_send', {})
                self.assertNotIn('mailto:', Path(pages.write_send_page(self.state)).read_text(encoding='utf-8'))
                self.blocked()

    def test_generic_and_misassociated_replies_cannot_be_approved(self):
        self.start()
        for body in ('Newsletter', 'Unrelated', 'Maybe', 'Here is an update', 'We will send a complete disclosure'):
            self.read(self.message(body))
            self.rejected()
        for body in ('Copy', 'Corrected copy', 'Here is your copy.', 'Disclosure for ' + self.ref):
            replies.read_reply(self.state, self.ref, body)
            self.rejected()
        for body in ('Complete disclosure req-ffffffff', 'From: other@example.org\nComplete disclosure', self.record + ' req-ffffffff ' + self.ref):
            with self.assertRaises(errors.Oops):
                replies.read_reply(self.state, self.ref, body)
            self.rejected()
        msg = self.message()
        msg.replace_header('From', 'other@example.org')
        self.read(msg)
        self.rejected()
        replies.read_reply(self.state, self.ref, 'Disclosure for ' + self.ref + '\nExample record')
        self.approve()
        self.assertEqual(len(self.send()), 1)

    def managed_reminder(self):
        self.start()
        self.read(self.message())
        child = self.approve()
        self.send()
        with mock.patch.object(clock, 'now', return_value=child['due_at'] + 1):
            tracker.chase(self.state)
        self.assertIn('reminder queued', tracker.request_states(self.state)[child['ref']])
        return child['ref']

    def failed_scans(self):
        from fuck_data_brokers import cloudmail, mailsettings
        for transport in ('imap', 'graph', 'gmail'):
            with self.subTest(transport=transport):
                with mock.patch.object(mailsettings, 'load', return_value={'transport': transport}), \
                        mock.patch.object(cloudmail, 'connect', side_effect=OSError), \
                        mock.patch.object(inbound, 'reach', side_effect=OSError), self.assertRaises(OSError):
                    inbound.inbox(self.state, 'synthetic')
                self.state = storage.load()
                self.assertTrue(self.state['access_scan_incomplete'])
                self.blocked()
                self.read()
                self.assertTrue(records.unsent(self.state))
        self.assertEqual(len(self.send()), 1)

    def test_failed_scans_block_first_deletion(self):
        self.start()
        self.read(self.message())
        self.approve()
        self.failed_scans()

    def test_failed_scans_block_managed_reminder(self):
        self.managed_reminder()
        self.failed_scans()

    def uncertain_reminder(self):
        ref = self.managed_reminder()
        _, smtp, fast = self.mail_server(fail_after=0)
        with smtp, fast, self.assertRaises(smtplib.SMTPServerDisconnected):
            tracker.send_all(self.state, 1, 'synthetic')
        key = self.request['broker']
        roster.skip_brokers(self.state, ref)
        roster.skip_brokers(self.state, self.state['brokers'][key]['name'])
        roster.take(self.state, {key: dict(self.state['brokers'][key], email='')})
        storage.save(self.state)
        self.state = storage.load()
        self.assertEqual(self.state['mail'][0]['ref'], ref)
        self.blocked()
        return ref

    def test_uncertain_reminder_delivered_after_exclusion(self):
        ref = self.uncertain_reminder()
        self.assertTrue(tracker.record_sent(self.state, [ref]))
        self.assertFalse(self.state['mail'])
        self.assertNotIn('sending', self.state['requests'][ref])
        self.blocked()

    def test_uncertain_reminder_undelivered_after_exclusion(self):
        from fuck_data_brokers import commands
        ref = self.uncertain_reminder()
        with contextlib.redirect_stdout(io.StringIO()):
            commands.retry_delivery(self.state, ref)
        self.assertNotIn('sending', self.state['requests'][ref])
        roster.skip_brokers(self.state, ref)
        self.assertFalse(self.state['mail'])
        self.blocked()

    def test_missing_zero_and_inaccurate_imap_sizes(self):
        self.start()
        for size in (None, 0, 1, 9999):
            raw = bytes(self.message(self.record + str(size)))[:-12]
            server, _ = test_inbox.InboxTests().imap_server({self.ref: {b'1': raw}}, sizes=False)
            original = server.fetch

            def fetch(box, number, fields):
                status, parts = original(box, number, fields)
                if size is not None and fields.startswith('(INTERNALDATE'):
                    prefix, head = parts[1]
                    parts[1] = (prefix.replace(b'INTERNALDATE', b'RFC822.SIZE %d INTERNALDATE' % size), head)
                return status, parts

            with mock.patch.object(server, 'fetch', fetch):
                if size:
                    with self.assertRaisesRegex(errors.Oops, 'Incomplete message'):
                        inbound.inbox(self.state, 'app-password-for-test', server)
                else:
                    inbound.inbox(self.state, 'app-password-for-test', server)
                    self.assertEqual(self.request['responses'][-1]['source'], 'unverified')
            self.rejected()

    def test_incomplete_multipart_even_with_matching_size(self):
        self.start()
        msg = self.message()
        msg.add_attachment(b'example', maintype='application', subtype='octet-stream')
        raw = bytes(msg).rsplit(b'--', 2)[0]
        server, _ = test_inbox.InboxTests().imap_server({self.ref: {b'1': raw}})
        inbound.inbox(self.state, 'app-password-for-test', server)
        self.rejected()

    def test_cloud_requires_manual_copy_and_holds_rewritten_corrections(self):
        from fuck_data_brokers import cloudmail, mailsettings
        self.start()
        for transport in ('graph', 'gmail'):
            with mock.patch.object(mailsettings, 'load', return_value={'transport': transport}), mock.patch.object(cloudmail, 'connect') as client:
                for correction in (False, True):
                    msg = self.message(('Partial ' + self.ref if correction else self.record) + transport)
                    if correction:
                        msg.replace_header('Subject', 'Update')
                    client.return_value.messages.return_value = [(msg['From'], msg['Subject'], None, clock.now(), inbound.thread_headers(msg), lambda: bytes(msg))]
                    inbound.inbox(self.state)
                    self.rejected()
                    if not correction:
                        replies.read_reply(self.state, self.ref, self.record + transport)
                        self.approve()
                client.return_value.send.assert_not_called()

    def test_rescan_recovers_missing_copy_without_restoring_approval(self):
        self.start()
        msg = self.message()
        with mock.patch.object(disclosures, 'retain', return_value=''):
            self.read(msg)
        self.rejected()
        self.read(msg)
        child = self.approve()
        path = disclosures.folder() / self.request['reviewed']
        path.unlink()
        self.read(msg)
        self.assertEqual(path.read_bytes(), bytes(msg))
        self.assertEqual(len(self.request['responses']), 1)
        self.assertNotIn('reviewed', self.request)
        self.blocked()
        self.assertEqual(self.approve(), child)
        self.assertEqual(len(self.send()), 1)

    def test_incomplete_or_obsolete_approval_requires_explicit_renewal(self):
        self.start()
        self.read(self.message())
        child = self.approve()
        for field in ('approved_at', 'approved_digest', 'approval'):
            self.request.pop(field)
            storage.save(self.state)
            self.state = storage.load()
            self.request = self.state['requests'][self.ref]
            self.blocked()
            self.assertEqual(self.approve()['ref'], child['ref'])
        self.request['automatic'] = True
        self.blocked()
        self.approve()
        self.assertEqual(len(self.send()), 1)

    def transport_matrix(self, expected=0, recipient=None):
        """Try each transport independently against exactly the same saved queue."""
        from fuck_data_brokers import cloudmail, mailsettings
        import copy
        baseline = self.state
        for transport in ('smtp', 'gmail', 'graph'):
            with self.subTest(outbound=transport):
                self.state = copy.deepcopy(baseline)
                storage.save(self.state)
                self.state = storage.load()
                seen, server, fast = self.mail_server()
                with server, fast, mock.patch.object(mailsettings, 'load', return_value={'transport': transport}), \
                        mock.patch.object(cloudmail, 'connect') as client:
                    tracker.send_all(self.state, 10, 'synthetic')
                    sent = seen['messages'] or [call.args[0] for call in client.return_value.send.call_args_list]
                    if recipient:
                        self.assertEqual([m['To'] for m in sent], [recipient])
                    self.assertEqual(len(seen['messages']), expected if transport == 'smtp' else 0)
                    self.assertEqual(client.return_value.send.call_count, expected if transport != 'smtp' else 0)
        self.state = baseline
        storage.save(baseline)

    def test_incomplete_correction_matrix(self):
        import copy
        from fuck_data_brokers import cloudmail, mailsettings
        self.start()
        self.read(self.message())
        child = self.approve()
        for reminder in (False, True):
            if reminder:
                self.send()
                with mock.patch.object(clock, 'now', return_value=child['due_at'] + 1):
                    tracker.chase(self.state)
            baseline = self.state
            for provider in ('gmail', 'graph'):
                for failure in ('oversize-thread', 'oversize-body', 'unreadable', 'malformed', 'correction'):
                    with self.subTest(reminder=reminder, provider=provider, failure=failure):
                        self.state = copy.deepcopy(baseline)
                        self.request = self.state['requests'][self.ref]
                        msg = self.message('Partial ' + self.ref)
                        msg.replace_header('Subject', 'Correction')
                        if failure == 'oversize-body':
                            del msg['In-Reply-To']
                        if failure == 'oversize-thread':
                            msg.set_content('Partial')
                        raw = bytes(msg)
                        if failure.startswith('oversize'):
                            raw += b'x' * 4096
                        if failure == 'unreadable':
                            raw = raw.replace(b'utf-8', b'unknown-charset')
                        if failure == 'malformed':
                            raw = raw.split(b'Content-Type')[0] + b'broken header'
                        with mock.patch.object(disclosures, 'LIMIT', 2048), \
                                mock.patch.object(mailsettings, 'load', return_value={'transport': provider}), \
                                mock.patch.object(cloudmail, 'connect') as client:
                            client.return_value.messages.return_value = [(msg['From'], msg['Subject'], None, clock.now(), inbound.thread_headers(msg), lambda: raw)]
                            inbound.inbox(self.state)
                        self.assertNotIn('approved_digest', self.request)
                        self.assertFalse(records.unsent(self.state))
                        self.transport_matrix()
            replies.read_reply(self.state, self.ref, 'Disclosure for ' + self.ref + '\nCorrected record')
            self.approve()
            self.transport_matrix(1)
            self.state = baseline
            self.request = baseline['requests'][self.ref]

    def test_restored_authority_matrix(self):
        import copy
        self.start()
        self.read(self.message())
        child = self.approve()
        original = self.state
        for field, value in [('state', 'refused'), ('state', 'multiple replies'), ('state', 'sent'),
                             ('approved_at', 'invalid'), ('approved_at', True), ('approved_at', 1),
                             ('approved_at', clock.now() + clock.DAY), ('automatic', 0), ('reason', []),
                             ('review_hold', False), ('reviewed', None), ('approval', 'automatic')]:
            with self.subTest(field=field, value=value):
                self.state = copy.deepcopy(original)
                self.state['requests'][self.ref][field] = value
                self.assertFalse(records.unsent(self.state))
                self.assertIn('blocked', tracker.request_states(self.state)[child['ref']])
                self.transport_matrix()
                self.assertNotIn('approved_digest', storage.load()['requests'][self.ref])
        self.state = original
        self.transport_matrix(1)

    def test_identity_matrix(self):
        import copy
        initial = self.state
        for mode in ('delete', 'access', access.SEQUENTIAL):
            self.state = copy.deepcopy(initial)
            if mode == access.SEQUENTIAL:
                self.start()
                self.read(self.message())
                request = self.approve()
            else:
                request = tracker.prepare(self.state, 1, mode=mode)[0]
            for reminder in (False, True):
                if reminder:
                    self.send()
                    with mock.patch.object(clock, 'now', return_value=request['due_at'] + 1):
                        tracker.chase(self.state)
                for field, value in [('name', 'New Example'), ('email', 'avery@gmail.com'),
                                     ('email2', 'other@example.org'), ('reply_only', True),
                                     ('place', 'california'), ('alias_domain', 'alias.example.org')]:
                    with self.subTest(mode=mode, reminder=reminder, field=field), mock.patch.dict(self.state['profile'], {field: value}):
                        self.assertFalse(records.unsent(self.state))
                        self.transport_matrix()
                        with self.assertRaises(errors.Oops):
                            tracker.record_sent(self.state, [request['ref']])
                self.transport_matrix(1)

    def test_setup_with_pending_ordinary_reminder(self):
        from fuck_data_brokers import prompts
        request = tracker.prepare(self.state, 1)[0]
        self.send()
        with mock.patch.object(clock, 'now', return_value=request['due_at'] + 1):
            tracker.chase(self.state)
        storage.save(self.state)
        answers = ['New Example', 'new@example.org', '', '', 'USA', '', '', 'california']
        with contextlib.redirect_stdout(io.StringIO()), mock.patch('sys.stdin.isatty', return_value=True):
            for invalid in (['New Example', 'invalid'] + answers[2:] + [EOFError], answers[:2] + [EOFError], answers[:2] + [KeyboardInterrupt]):
                with mock.patch.object(prompts, 'ask', side_effect=invalid):
                    self.assertNotEqual(cli.run_cli(['setup']), 0)
                self.assertEqual(storage.load()['profile'], self.state['profile'])
            with mock.patch.object(prompts, 'ask', side_effect=answers):
                self.assertEqual(cli.run_cli(['setup']), 0)
        self.state = storage.load()
        self.assertEqual(self.state['profile']['name'], answers[0])
        self.transport_matrix()

    def test_generic_claim_matrix(self):
        self.start()
        for body in ('Complete disclosure', 'Complete disclosure.', 'Here is a copy of your information.',
                     'Complete disclosure.\nEmail: other@example.org',
                     'Our newsletter includes a copy of your information security policy.'):
            with self.subTest(body=body):
                self.read(self.message(body))
                self.assertEqual(self.request['responses'][-1]['kind'], 'response received')
                self.rejected()
                self.transport_matrix()
        replies.read_reply(self.state, self.ref, 'Disclosure for ' + self.ref + '\nMarketing record')
        self.approve()
        self.transport_matrix(1)

    def test_partial_imap_preserves_known_association(self):
        self.start()
        self.read(self.message())
        self.approve()
        msg = self.message('Revised ' + self.ref)
        msg.replace_header('Subject', 'Correction')
        raw = bytes(msg)
        for size in (False, True):
            with self.subTest(size=size):
                server, _ = test_inbox.InboxTests().imap_server({self.ref: {b'1': raw}}, sizes=size)
                original = server.fetch

                def fetch(box, number, what):
                    if what.startswith('(INTERNALDATE'):
                        return original(box, number, what)
                    return 'OK', [(b'x', raw[:80])]

                with mock.patch.object(server, 'fetch', fetch):
                    if size:
                        with self.assertRaises(errors.Oops):
                            inbound.inbox(self.state, 'app-password-for-test', server)
                    else:
                        inbound.inbox(self.state, 'app-password-for-test', server)
                self.state = storage.load()
                self.request = self.state['requests'][self.ref]
                self.read()
                self.assertIn('review_hold', self.request)
                self.transport_matrix()
                replies.read_reply(self.state, self.ref, 'Disclosure for ' + self.ref + '\nCorrected record')
                self.approve()
                self.transport_matrix(1)

    def test_shared_domain_is_not_shared_authority(self):
        self.start()
        self.read(self.message())
        self.approve()
        msg = self.message('Unrelated')
        msg.replace_header('Subject', 'Weekly update')
        msg.replace_header('From', 'news@' + self.request['recipient'].split('@')[1])
        del msg['In-Reply-To']
        msg.set_content('x' * 4096)
        with mock.patch.object(disclosures, 'LIMIT', 2048):
            self.read(msg)
        self.transport_matrix(1)

    def scan_thread(self, provider, msg, raw):
        from fuck_data_brokers import cloudmail, gmail, mailapi, mailsettings
        if provider == 'imap':
            return self.read(raw)
        headers = [dict(name=k, value=str(v)) for k, v in msg.items()]
        if provider == 'gmail':
            results = [{'messages': [{'id': 'one'}]}, dict(payload=dict(headers=headers), internalDate=str(int(clock.now() * 1000))),
                       {'raw': gmail.encoded(raw)}]
            client = gmail.Gmail
        else:
            import time
            results = [{'value': [dict(id='one', subject=msg['Subject'], internetMessageHeaders=headers,
                                       receivedDateTime=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(clock.now())),
                                       **{'from': {'emailAddress': {'address': msg['From']}}})]}, raw]
            client = cloudmail.Graph
        with mock.patch.object(mailsettings, 'load', return_value={'transport': provider}), \
                mock.patch.object(mailapi, 'request', side_effect=[{}] + results) as api, \
                mock.patch.object(cloudmail, 'connect', return_value=client('synthetic')):
            inbound.inbox(self.state)
            query = api.call_args_list[2 if provider == 'gmail' else 1].args[1]
            if provider == 'gmail':
                self.assertIn('metadataHeaders=References', query)
                self.assertIn('metadataHeaders=In-Reply-To', query)
            else:
                self.assertIn('internetMessageHeaders', query)

    def test_employee_thread_corrections(self):
        import copy
        for index, broker in enumerate(self.state['brokers'].values()):
            broker['email'] = 'privacy%d@broker.example.org' % index
        self.start()
        first = self.request
        second = tracker.prepare(self.state, 1)[0]
        self.send()
        for request in (second, first):
            self.request, self.ref = request, request['ref']
            self.read(self.message())
            child = self.approve()
        self.assertNotEqual(first['recipient'], second['recipient'])
        for reminder in (False, True):
            if reminder:
                self.send()
                self.send()
                with mock.patch.object(clock, 'now', return_value=child['due_at'] + 1):
                    tracker.chase(self.state)
            self.transport_matrix(2)
            baseline = self.state
            for provider in ('imap', 'gmail', 'graph'):
                for case in ('reply', 'references', 'conflict', 'unrelated', 'oversize', 'malformed', 'unreadable'):
                    with self.subTest(reminder=reminder, provider=provider, case=case):
                        self.state = copy.deepcopy(baseline)
                        self.request = self.state['requests'][self.ref]
                        msg = self.message('Correction')
                        msg.replace_header('From', 'employee@broker.example.org')
                        msg.replace_header('Subject', 'Revised information')
                        if case == 'references':
                            msg['References'] = '<other@example.org> ' + msg['In-Reply-To']
                            del msg['In-Reply-To']
                        if case == 'conflict':
                            msg['References'] = second['sent_ids'][0]
                        if case == 'unrelated':
                            msg.replace_header('In-Reply-To', '<other-' + msg['In-Reply-To'][1:])
                        raw = bytes(msg)
                        if case == 'oversize':
                            raw += b'x' * 4096
                        if case == 'malformed':
                            raw = raw.split(b'Content-Type')[0] + b'broken header'
                        if case == 'unreadable':
                            raw = raw.replace(b'utf-8', b'unknown-charset')
                        with mock.patch.object(disclosures, 'LIMIT', 2048):
                            self.scan_thread(provider, msg, raw)
                        self.state = storage.load()
                        if case == 'unrelated':
                            self.transport_matrix(2)
                        else:
                            if case == 'conflict':
                                self.transport_matrix()
                            else:
                                self.transport_matrix(1, second['recipient'])
                            self.assertIn('review_hold', self.state['requests'][self.ref])
            self.state, self.request = baseline, first
