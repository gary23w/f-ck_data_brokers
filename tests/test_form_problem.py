"""A person can report an unusable form without submitting it or giving a broker new information."""

import contextlib
import io
import os
from pathlib import Path
from unittest import mock

from fuck_data_brokers import cli, clock, errors, formcheck, mcp_server, outbound, pages, records, replies, roster, storage, tracker

from .support import FdbCase


class FormProblemTests(FdbCase):
    def test_declining_details_queues_one_answer_and_can_be_undone(self):
        request = self.sent_request()
        ref, original = request['ref'], request['body']
        sent, due = request['sent_at'], request['due_at']
        replies.read_reply(self.state, ref, 'Please submit your request through our privacy portal.')
        page = '<form><label>Phone<input class="required" name="phone"></label></form>'
        with mock.patch.object(formcheck, 'read_page', return_value=page):
            check = formcheck.form_check(self.state, ref)
        self.assertIn('formproblem ' + ref + ' details', check['meaning'])
        self.assertTrue(records.form_waiting(request))
        self.assertFalse(records.unsent(self.state))
        forms = Path(pages.write_forms_page(self.state))
        storage.save(self.state)
        with contextlib.redirect_stdout(io.StringIO()) as out, mock.patch.object(outbound, 'smtp_send') as send:
            self.assertEqual(cli.main(['formproblem', ref, 'details']), 0)
            self.assertIn('send.html', out.getvalue())
            send.assert_not_called()
        self.assertNotIn(ref, forms.read_text(encoding='utf-8'))
        state = storage.load()
        request = state['requests'][ref]
        self.assertEqual(tracker.listing(state)['rows'][0]['state'], 'form follow-up written, not sent')
        item, = records.unsent(state)
        self.assertEqual(item['to'], state['brokers'][request['broker']]['email'])
        self.assertIn('additional personal information', item['body'])
        self.assertNotIn('Sampleville', item['body'])
        self.assertNotIn('avery@example.com', item['body'])
        self.assertEqual((request['sent_at'], request['due_at']), (sent, due))
        with self.assertRaises(errors.Oops):
            tracker.form_problem(state, ref, 'details')
        roster.skip_brokers(state, ref)
        self.assertTrue(records.form_waiting(request))
        self.assertEqual(request['answers'], [])
        tracker.form_problem(state, ref, 'details')
        tracker.mark_sent(state, [ref])
        self.assertEqual((request['state'], request['sent_at'], request['due_at']), ('answered', sent, due))
        self.assertNotIn('via', request)
        self.assertEqual(request['body'], original)
        with self.assertRaises(errors.Oops):
            tracker.form_problem(state, ref, 'details')

    def test_broken_link_never_leaves_the_reply_and_a_later_outcome_cancels_the_draft(self):
        request = self.sent_request()
        ref = request['ref']
        with mock.patch.object(formcheck, 'read_page', side_effect=AssertionError):
            result = replies.read_reply(self.state, ref, 'Click the link to verify your email https://broker1.example.com/check?token=private')
            self.assertIn('formproblem ' + ref + ' broken', result['meaning'])
            self.assertFalse(records.unsent(self.state))
            storage.save(self.state)
            result = mcp_server.call_tool('fdb_form_problem', {'ref': ref, 'reason': 'broken'})
        self.assertTrue(Path(result['send_page']).exists())
        self.assertIn('working link', result['answer']['body'])
        self.assertNotIn('token=', result['answer']['body'])
        state = storage.load()
        self.assertEqual(replies.read_reply(state, ref, 'Your information has been deleted.\n\n' + result['answer']['body'])['kind'], 'done')
        self.assertEqual(state['requests'][ref]['state'], 'done')
        self.assertFalse(records.unsent(state))
        with self.assertRaises(errors.Oops):
            tracker.form_problem(state, ref, 'broken')

    def test_unreachable_form_only_broker_can_be_paused_and_resumed(self):
        self.person()
        self.state['brokers']['me-form'] = {'name': 'Only Forms', 'email': '', 'website': 'https://form.example.com'}
        sheet = tracker.prepare_forms(self.state)[0]
        ref = sheet['ref']
        with mock.patch.object(formcheck, 'read_page', side_effect=OSError('offline')), self.assertRaisesRegex(errors.Oops, 'formproblem ' + ref + ' broken'):
            formcheck.form_check(self.state, ref)
        self.assertTrue(records.form_waiting(sheet))
        result = tracker.form_problem(self.state, ref, 'broken')
        self.assertIn('on hold', result['meaning'])
        self.assertIsNone(result['answer'])
        self.assertFalse(records.form_waiting(sheet))
        self.assertFalse(tracker.prepare_forms(self.state))
        self.assertFalse(tracker.mark_sent(self.state, [ref]))
        self.assertFalse(records.unsent(self.state))
        self.assertEqual((sheet['sent_at'], sheet['due_at']), (0, 0))
        self.assertEqual(tracker.chase(self.state), {'complaints': [], 'reminders': []})
        self.state['profile']['name'] = 'Avery Newname'
        tracker.redraft(self.state)
        tracker.form_problem(self.state, ref, 'retry')
        self.assertTrue(records.form_waiting(sheet))
        self.assertIn('Avery Newname', sheet['body'])
        self.assertEqual(tracker.mark_sent(self.state, [ref]), [ref])

    def test_a_bounce_never_retries_a_dead_address(self):
        request = self.sent_request()
        ref = request['ref']
        self.assertEqual(replies.read_reply(self.state, ref, 'Delivery Status Notification (Failure). User unknown.')['kind'], 'bounced')
        self.assertTrue(records.form_waiting(request))
        self.assertIsNone(tracker.form_problem(self.state, ref, 'broken')['answer'])
        self.assertFalse(records.unsent(self.state))

    def test_an_overdue_request_sends_only_the_new_follow_up(self):
        request = self.sent_request()
        ref = request['ref']
        request['due_at'] = clock.now() - 1
        tracker.chase(self.state)
        self.assertTrue(request['reminded'])
        tracker.form_problem(self.state, ref, 'broken')
        self.assertNotIn('reminded', request)
        self.assertFalse(tracker.chase(self.state)['reminders'])
        seen, server, no_wait = self.mail_server()
        with server, no_wait, mock.patch.dict(os.environ, {'FDB_SMTP_HOST': 'smtp.example.com'}):
            tracker.send_all(self.state, password='app-password-for-test')
        message, = seen['messages']
        self.assertIn(ref, message['Subject'])
        self.assertIn('working link', message.get_content())
        self.assertEqual(request['state'], 'answered')

    def test_a_preexisting_form_redirect_returns_to_email_only_after_sending(self):
        request = self.sent_request()
        ref = request['ref']
        request.update(state='form', via='form', body='Older form text')
        tracker.form_problem(self.state, ref, 'broken')
        tracker.mark_sent(self.state, [ref])
        self.assertNotIn('via', request)
        replies.read_reply(self.state, ref, 'Your data has been blocked from future sharing.')
        self.assertEqual(request['state'], 'suppressed')
        self.assertTrue(tracker.waiting_for_reply(request))
        replies.read_reply(self.state, ref, 'We have deleted your data.')
        self.assertEqual(request['state'], 'done')

    def test_bad_input_unsent_mail_and_skipped_brokers_never_trigger_a_follow_up(self):
        request = self.sent_request()
        ref = request['ref']
        draft = tracker.prepare(self.state, 1, 'broker 2')[0]
        for key, reason in [('req-unknown', 'broken'), (draft['ref'], 'broken'), (ref, 'retry'), (ref, 'other')]:
            with self.assertRaises(errors.Oops):
                tracker.form_problem(self.state, key, reason)
        roster.skip_brokers(self.state, self.state['brokers'][request['broker']]['name'])
        with self.assertRaises(errors.Oops):
            tracker.form_problem(self.state, ref, 'details')
        self.assertEqual(request['state'], 'sent')
        self.assertEqual([item['ref'] for item in records.unsent(self.state)], [draft['ref']])
