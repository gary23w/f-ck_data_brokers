"""Filing broker mail into folders by request status."""

import contextlib
import imaplib
import io
import json
import os
from pathlib import Path
from unittest import mock

from fuck_data_brokers import cli, clock, cloudmail, commands, gmail, inbound, mailapi, mailsettings, mailsort, storage, tracker

from .support import FdbCase
from .test_mail_servers import raw_mail


class SortTests(FdbCase):
    def raw_mail(self, sender, subject, body, ident=None, headers=None):
        return raw_mail(sender, subject, body, ident, headers=headers)

    def enable(self, parent='Data brokers'):
        mailsettings.save({'email': 'avery@example.com', 'transport': 'smtp',
                           'sort': {'enabled': True, 'parent': parent}})

    def mailbox(self, folders, delimiter='/', move=True, shift=False, validity=b'1', validity_on_write=None):
        """A writable stand-in: folders maps a wire name to {sequence: raw}."""
        boxes = {name: dict(messages) for name, messages in folders.items()}
        uids = {name: {number: str(100 + int(number)).encode() for number in messages} for name, messages in boxes.items()}
        calls = []
        state = {'validity': validity, 'shifted': False}

        def locate(name, uid):
            return next((number for number, value in uids.get(name, {}).items() if value == uid), None)

        def take(source, seq):
            raw = boxes[source].pop(seq)
            uid = uids[source].pop(seq)
            return raw, uid

        def place(dest, raw, uid):
            boxes.setdefault(dest, {})
            uids.setdefault(dest, {})
            new = str(max([int(number) for number in boxes[dest]] or [0]) + 1).encode()
            boxes[dest][new] = raw
            uids[dest][new] = uid
            return new

        def renumber(name):
            ordered = sorted(boxes[name], key=lambda number: int(number))
            boxes[name] = {str(index).encode(): boxes[name][number] for index, number in enumerate(ordered, 1)}
            uids[name] = {str(index).encode(): uids[name][number] for index, number in enumerate(ordered, 1)}

        class Mailbox:
            capabilities = ('IMAP4REV1', 'MOVE', 'UIDPLUS') if move else ('IMAP4REV1', 'UIDPLUS')

            def __init__(self, host, ssl_context=None):
                self.open = None
                self.here = None

            def __enter__(self):
                return self

            def __exit__(self, *problem):
                return False

            def login(self, user, password):
                calls.append(('login', user))

            def capability(self):
                return 'OK', [b' '.join(item.encode() for item in self.capabilities)]

            def response(self, code):
                if code == 'UIDVALIDITY':
                    return 'OK', [state['validity']]
                if code == 'COPYUID':
                    return code, [state.pop('copyuid', None)]
                return 'OK', [None]

            def list(self):
                lines = [('(\\HasNoChildren) "' + delimiter + '" ' + name).encode() for name in boxes]
                return 'OK', lines

            def select(self, folder, readonly=False):
                calls.append(('select', folder, readonly))
                if folder not in boxes:
                    return 'NO', [b'Mailbox does not exist']
                if shift and not readonly and not state['shifted'] and folder == 'INBOX' and b'1' in boxes.get('INBOX', {}) and len(boxes['INBOX']) > 1:
                    take('INBOX', b'1')
                    renumber('INBOX')
                    state['shifted'] = True
                if validity_on_write is not None and not readonly:
                    state['validity'] = validity_on_write
                self.open, self.here = boxes[folder], folder
                return 'OK', [b'1']

            def search(self, charset, *criteria):
                return 'OK', [b' '.join(sorted(self.open or {}, key=lambda number: int(number)))]

            def fetch(self, number, what):
                if isinstance(number, str):
                    number = number.encode()
                calls.append(('fetch', what, self.here))
                if b'INTERNALDATE' in (what.encode() if isinstance(what, str) else what):
                    items = [b'9 (FLAGS (\\Seen))']
                    for seq in number.split(b','):
                        raw = (self.open or {}).get(seq) or b''
                        head = raw.split(b'\r\n\r\n', 1)[0] + b'\r\n\r\n'
                        uid = uids.get(self.here, {}).get(seq, b'')
                        stamp = imaplib.Time2Internaldate(clock.now()).encode()
                        meta = seq + b' (UID ' + uid + b' INTERNALDATE ' + stamp + b' BODY[HEADER.FIELDS (FROM SUBJECT MESSAGE-ID)] {' + str(len(head)).encode() + b'}'
                        items += [(meta, head), b')']
                    return 'OK', items
                raw = (self.open or {}).get(number)
                return 'OK', [(b'x', raw), b')'] if raw else [number + b' (BODY[] NIL)']

            def create(self, folder):
                calls.append(('create', folder))
                boxes.setdefault(folder, {})
                uids.setdefault(folder, {})
                return 'OK', [b'']

            def subscribe(self, folder):
                return 'OK', [b'']

            def uid(self, command, uid, *args):
                uid = uid.encode() if isinstance(uid, str) else uid
                calls.append(('uid', command, uid) + args)
                if command == 'SEARCH':
                    return 'OK', [b' '.join(uids.get(self.here, {}).values())]
                seq = locate(self.here, uid)
                if command == 'FETCH':
                    calls.append(('fetch', args[0], self.here))
                    return 'OK', [(seq + b' (UID ' + uid + b' BODY[] {1}', boxes[self.here][seq]), b')'] if seq else [None]
                if command == 'MOVE':
                    if seq:
                        raw, kept = take(self.here, seq)
                        place(args[0], raw, kept)
                        state['copyuid'] = b' '.join((state['validity'], uid, kept))
                    return 'OK', [None]
                raise AssertionError(command + ' must not run')

        return Mailbox, boxes, calls

    def test_sort_is_off_until_turned_on_and_status_says_so(self):
        self.person()
        storage.save(self.state)
        self.assertFalse(mailsort.config()['enabled'])
        self.assertIn('off', tracker.status(self.state)['auto_sort'])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(['sort', 'on']), 0)
        self.assertTrue(mailsort.config()['enabled'])
        self.assertIn('Data brokers', out.getvalue())
        self.assertIn('on, into', tracker.status(storage.load())['auto_sort'])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(['sort', 'off']), 0)
        self.assertFalse(mailsort.config()['enabled'])

    def test_disabled_inbox_stays_read_only_and_moves_nothing(self):
        request = self.sent_request()
        sender = self.state['brokers'][request['broker']]['email']
        Mailbox, boxes, calls = self.mailbox({'INBOX': {b'1': self.raw_mail(sender, 'Re: ' + request['ref'], 'We have deleted your data.', '<d@example.com>')}})
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual([item['kind'] for item in found], ['done'])
        self.assertTrue(all(call[2] for call in calls if call[0] == 'select'))
        self.assertFalse(any(call[0] in ('create', 'uid') for call in calls))
        self.assertEqual(list(boxes), ['INBOX'])

    def test_accepted_answers_are_filed_and_other_mail_stays_put(self):
        request = self.sent_request()
        sender = self.state['brokers'][request['broker']]['email']
        self.enable()
        Mailbox, boxes, calls = self.mailbox({
            'INBOX': {
                b'1': self.raw_mail(sender, 'Re: ' + request['ref'], 'We have deleted your data.', '<ok@example.com>'),
                b'2': self.raw_mail('other@somewhere-else.example', 'Re: ' + request['ref'], 'Please reply.', '<odd@example.com>'),
                b'3': self.raw_mail('news@example.org', 'Unrelated', 'Hello.', '<no@example.com>'),
            }
        })
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        report = {}
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox, report=report)
        self.assertEqual(sorted(item['kind'] for item in found), ['done', 'stranger'])
        self.assertEqual(report['filed'], 1)
        self.assertEqual(set(boxes['"Data brokers/done"']), {b'1'})
        self.assertEqual(sorted(boxes['INBOX']), [b'2', b'3'])
        self.assertTrue(any(call[0] == 'create' for call in calls))
        self.assertTrue(any(call[:2] == ('uid', 'MOVE') for call in calls))
        self.assertFalse(any(call[0] == 'expunge' for call in calls))

    def test_a_dot_delimiter_and_a_custom_parent_are_used(self):
        request = self.sent_request()
        sender = self.state['brokers'][request['broker']]['email']
        self.enable('Filed')
        Mailbox, boxes, _ = self.mailbox({'INBOX': {b'1': self.raw_mail(sender, 'Re: ' + request['ref'], 'We have deleted your data.', '<dot@example.com>')}}, delimiter='.')
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertIn('Filed.done', boxes)
        self.assertEqual(list(boxes['INBOX']), [])

    def test_folder_path_rejects_empty_or_conflicting_delimiter(self):
        self.assertEqual(mailsort.folder_path('Data brokers', 'done', ''), '')
        self.assertEqual(mailsort.folder_path('Data.brokers', 'done', '.'), '')
        self.assertEqual(mailsort.folder_path('Data.', 'done', '.'), '')
        self.assertEqual(mailsort.folder_path('Data:brokers', 'done', ':'), '')
        self.assertEqual(mailsort.folder_path('Data.brokers', 'done', '/'), 'Data.brokers/done')

    def test_a_parent_containing_the_servers_delimiter_files_nothing_and_leaves_nested_folders_alone(self):
        request = self.sent_request()
        sender = self.state['brokers'][request['broker']]['email']
        self.enable('Data.brokers')
        existing = self.raw_mail('news@example.org', 'Existing', 'Stay put.', '<keep@example.com>')
        Mailbox, boxes, calls = self.mailbox({
            'INBOX': {b'1': self.raw_mail(sender, 'Re: ' + request['ref'], 'We have deleted your data.', '<sep@example.com>')},
            'Data.brokers.done': {b'1': existing},
        }, delimiter='.')
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        report = {}
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox, report=report)
        self.assertEqual([item['kind'] for item in found], ['done'])
        self.assertEqual(report['filed'], 0)
        self.assertEqual(len(report['sort_notes']), 1, report['sort_notes'])
        self.assertIn('Data.brokers', report['sort_notes'][0])
        self.assertIn('"."', report['sort_notes'][0])
        self.assertEqual(list(boxes['INBOX']), [b'1'])
        self.assertEqual(list(boxes['Data.brokers.done']), [b'1'])
        self.assertFalse(any(call[0] == 'create' or call[:2] == ('uid', 'MOVE') for call in calls))
        self.assertFalse(any(call[0] == 'select' and call[1] == 'Data.brokers.done' for call in calls))

    def test_a_parent_with_a_dot_still_files_when_the_server_uses_slashes(self):
        request = self.sent_request()
        sender = self.state['brokers'][request['broker']]['email']
        self.enable('Data.brokers')
        Mailbox, boxes, _ = self.mailbox({'INBOX': {b'1': self.raw_mail(sender, 'Re: ' + request['ref'], 'We have deleted your data.', '<slash@example.com>')}}, delimiter='/')
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        report = {}
        inbound.inbox(self.state, 'app-password-for-test', Mailbox, report=report)
        self.assertEqual(report['filed'], 1)
        self.assertEqual(report['sort_notes'], [])
        self.assertIn('Data.brokers/done', boxes)
        self.assertEqual(list(boxes['INBOX']), [])

    def test_already_read_mail_you_must_read_stays_in_the_inbox(self):
        request = self.sent_request()
        raw = self.raw_mail('other@somewhere-else.example', 'Re: ' + request['ref'], 'Please reply.', '<odd-later@example.com>')
        Mailbox, boxes, _ = self.mailbox({'INBOX': {b'1': raw}})
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        self.assertEqual([item['kind'] for item in inbound.inbox(self.state, 'app-password-for-test', Mailbox)], ['stranger'])
        self.assertEqual(request['state'], 'sent')
        self.enable()
        report = {}
        self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox, report=report), [])
        self.assertEqual(report['filed'], 0)
        self.assertEqual(list(boxes['INBOX']), [b'1'])
        self.assertFalse(boxes.get('"Data brokers/sent"'))

    def test_mail_already_read_is_filed_when_sort_is_turned_on_later(self):
        request = self.sent_request()
        sender = self.state['brokers'][request['broker']]['email']
        raw = self.raw_mail(sender, 'Re: ' + request['ref'], 'We have deleted your data.', '<later@example.com>')
        Mailbox, boxes, _ = self.mailbox({'INBOX': {b'1': raw}})
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        self.assertEqual([item['kind'] for item in inbound.inbox(self.state, 'app-password-for-test', Mailbox)], ['done'])
        self.assertEqual(list(boxes['INBOX']), [b'1'])
        self.enable()
        report = {}
        self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox, report=report), [])
        self.assertEqual(report['filed'], 1)
        self.assertEqual(list(boxes['INBOX']), [])
        self.assertTrue(boxes['"Data brokers/done"'])

    def test_a_later_run_refiles_when_the_request_advances_and_is_idle_when_it_does_not(self):
        request = self.sent_request()
        sender = self.state['brokers'][request['broker']]['email']
        self.enable()
        first = self.raw_mail(sender, 'Re: ' + request['ref'], 'We received your request.', '<ack@example.com>')
        Mailbox, boxes, _ = self.mailbox({'INBOX': {b'1': first}})
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual(request['state'], 'acknowledged')
        self.assertTrue(boxes['"Data brokers/acknowledged"'])
        request['state'] = 'done'
        report = {}
        inbound.inbox(self.state, 'app-password-for-test', Mailbox, report=report)
        self.assertEqual(report['filed'], 1)
        self.assertFalse(boxes.get('"Data brokers/acknowledged"'))
        self.assertTrue(boxes['"Data brokers/done"'])
        report = {}
        inbound.inbox(self.state, 'app-password-for-test', Mailbox, report=report)
        self.assertEqual(report['filed'], 0)

    def test_gmail_files_with_labels_when_sort_is_on(self):
        self.person()
        mailsettings.save({'transport': 'gmail', 'client_id': 'desktop', 'email': 'avery@example.com',
                           'sort': {'enabled': True, 'parent': 'Data brokers'}})
        letter = tracker.prepare(self.state, 1)[0]
        tracker.mark_sent(self.state, [letter['ref']])
        sender = self.state['brokers'][letter['broker']]['email']
        raw = ('From: %s\r\nSubject: Re: %s\r\nMessage-ID: <g@example.com>\r\n\r\nWe have deleted your data.' % (sender, letter['ref'])).encode()
        head = {'internalDate': '1780000000000', 'payload': {'headers': [
            {'name': 'From', 'value': sender}, {'name': 'Subject', 'value': 'Re: ' + letter['ref']},
            {'name': 'Message-ID', 'value': '<g@example.com>'}]}}
        results = [{'emailAddress': 'avery@example.com'}, {'messages': [{'id': 'one'}]}, head, {'raw': gmail.encoded(raw)},
                   {'messages': []}, {'labels': []},
                   {'id': 'Label_parent'}, {'id': 'Label_done'}, {'labelIds': ['INBOX']}, {'id': 'one'}]
        with mock.patch.dict(os.environ, {'FDB_GMAIL_ACCESS_TOKEN': 'fake'}), mock.patch.object(mailapi, 'request', side_effect=results) as api:
            found = inbound.inbox(self.state)
        self.assertEqual([item['kind'] for item in found], ['done'])
        modify = [call for call in api.call_args_list if str(call.args[1]).endswith('/modify')]
        self.assertEqual(len(modify), 1)
        body = json.loads(modify[0].args[3])
        self.assertEqual(body['addLabelIds'], ['Label_done'])
        self.assertEqual(body['removeLabelIds'], ['INBOX'])

    def test_graph_moves_into_a_child_folder_when_sort_is_on(self):
        self.person()
        mailsettings.save({'transport': 'graph', 'tenant': 'common', 'client_id': 'fake-app', 'email': 'avery@example.com',
                           'sort': {'enabled': True, 'parent': 'Data brokers'}})
        letter = tracker.prepare(self.state, 1)[0]
        tracker.mark_sent(self.state, [letter['ref']])
        sender = self.state['brokers'][letter['broker']]['email']
        head = {'from': {'emailAddress': {'address': sender}}, 'subject': 'Re: ' + letter['ref'], 'id': 'msg1',
                'internetMessageId': '<m1>', 'receivedDateTime': '2099-01-01T00:00:00Z'}
        message = ('From: %s\r\nMessage-ID: <m1>\r\nSubject: Re: %s\r\n\r\nWe have deleted your data.' % (sender, letter['ref'])).encode()

        def graph(host, path, headers, body=None, expect=(200,), raw=False, limit=0):
            if path.startswith('/v1.0/me?'):
                return {'mail': 'avery@example.com'}
            if '/mailFolders/inbox/messages' in path:
                return {'value': [head]}
            if path.endswith('/$value'):
                return message
            if '/mailFolders/junkemail/messages' in path or 'mailFolders?' in path or 'childFolders?' in path:
                return {'value': []}
            if path == '/v1.0/me/mailFolders' and body:
                return {'id': 'parent-id'}
            if path.endswith('/childFolders') and body:
                return {'id': 'done-id'}
            if path.startswith('/v1.0/me/messages/msg1?'):
                return {'parentFolderId': 'inbox'}
            if path.endswith('/move'):
                return {'id': 'msg1'}
            raise AssertionError(path)

        with mock.patch.dict(os.environ, {'FDB_GRAPH_ACCESS_TOKEN': 'test-token'}), mock.patch.object(mailapi, 'request', side_effect=graph) as api:
            found = inbound.inbox(self.state)
        self.assertEqual([item['kind'] for item in found], ['done'])
        move = [call for call in api.call_args_list if str(call.args[1]).endswith('/move')]
        self.assertEqual(len(move), 1)
        self.assertEqual(json.loads(move[0].args[3]), {'destinationId': 'done-id'})

    def test_gmail_asks_to_change_mail_only_when_sort_is_on(self):
        self.person()
        mailsettings.save({'transport': 'gmail', 'client_id': 'desktop', 'email': 'avery@example.com'})
        with mock.patch('fuck_data_brokers.gmail.authorization', return_value={'code': 'c', 'code_verifier': 'v', 'redirect_uri': 'http://127.0.0.1/', 'grant_type': 'authorization_code'}) as auth, \
                mock.patch.dict(os.environ, {'FDB_GMAIL_CLIENT_SECRET': 'fake'}), mock.patch.object(mailapi, 'request', return_value={'access_token': 't'}):
            gmail.google({'client_id': 'desktop'})
        self.assertFalse(mailsort.write_needed())
        mailsettings.save({'transport': 'gmail', 'client_id': 'desktop', 'email': 'avery@example.com',
                           'sort': {'enabled': True, 'parent': 'Data brokers'}})
        self.assertTrue(mailsort.write_needed())
        auth.assert_called()

    def test_inbox_prints_how_many_messages_were_filed(self):
        request = self.sent_request()
        sender = self.state['brokers'][request['broker']]['email']
        self.enable()
        Mailbox, _, _ = self.mailbox({'INBOX': {b'1': self.raw_mail(sender, 'Re: ' + request['ref'], 'We have deleted your data.', '<p@example.com>')}})
        out = io.StringIO()
        with mock.patch.object(inbound, 'reach', lambda connect, host, options=None: Mailbox(host)), \
                mock.patch.dict(os.environ, {'FDB_IMAP_HOST': 'imap.example.com', 'FDB_IMAP_PASS': 'app-password-for-test'}), \
                contextlib.redirect_stdout(out):
            commands.do_inbox(self.state)
        self.assertIn('Filed 1 message into "Data brokers" by status.', out.getvalue())

    def test_sort_help_and_unreadable_settings(self):
        with contextlib.redirect_stdout(io.StringIO()) as shown, self.assertRaises(SystemExit):
            cli.main(['sort', '--help'])
        self.assertIn('request state', shown.getvalue())
        Path(self.folder.name, 'mail.json').write_text(json.dumps({'email': 'avery@example.com', 'transport': 'smtp', 'sort': {'enabled': 'yes'}}), encoding='utf-8')
        with self.assertRaises(Exception):
            mailsettings.load()
        self.assertEqual(mailsort.status_folder({'requests': {'req-aaaaaaaa': {'state': 'done'}}}, {'ref': 'req-aaaaaaaa', 'kind': 'done'}), 'done')
        self.assertEqual(mailsort.status_folder({'requests': {}}, {'ref': 'req-aaaaaaaa', 'kind': 'stranger'}), '')
        self.assertEqual(mailsort.status_folder({'requests': {'req-aaaaaaaa': {'state': 'sent'}}}, {'ref': 'req-aaaaaaaa', 'kind': 'click_link'}), '')
        self.assertNotIn('read_yourself', mailsort.status_keys())
        self.assertNotIn('form', mailsort.status_keys())

    def test_gmail_refile_drops_the_old_status_label_and_skips_mail_already_in_place(self):
        self.person()
        mailbox = gmail.Gmail.__new__(gmail.Gmail)
        mailbox.headers = {}
        mailbox.labels = {'Data brokers': 'Label_parent', 'Data brokers/sent': 'Label_sent', 'Data brokers/done': 'Label_done',
                          'Data brokers/Receipts': 'Label_receipts'}
        calls = []

        def api(host, path, headers, body=None, expect=(200,), raw=False, limit=0):
            calls.append((path, json.loads(body) if body else None))
            if path.endswith('?format=minimal'):
                return {'labelIds': ['Label_sent', 'Label_receipts']}
            return {}

        with mock.patch.object(mailapi, 'request', side_effect=api):
            self.assertTrue(mailbox.file('one', 'Data brokers', 'done'))
        self.assertEqual(calls[-1][1], {'addLabelIds': ['Label_done'], 'removeLabelIds': ['Label_sent']})

        calls.clear()

        def already(host, path, headers, body=None, expect=(200,), raw=False, limit=0):
            calls.append(path)
            if path.endswith('?format=minimal'):
                return {'labelIds': ['Label_done']}
            raise AssertionError(path)

        with mock.patch.object(mailapi, 'request', side_effect=already):
            self.assertFalse(mailbox.file('one', 'Data brokers', 'done'))
        self.assertEqual(calls, ['/gmail/v1/users/me/messages/one?format=minimal'])

    def test_graph_skips_a_message_already_in_the_status_folder(self):
        mailbox = cloudmail.Graph.__new__(cloudmail.Graph)
        mailbox.headers = {}
        mailbox.folders_by_name = {'/Data brokers': 'parent-id', 'parent-id/done': 'done-id'}
        calls = []

        def api(host, path, headers, body=None, expect=(200,), raw=False, limit=0):
            calls.append(path)
            if path.endswith('?$select=parentFolderId'):
                return {'parentFolderId': 'done-id'}
            raise AssertionError(path)

        with mock.patch.object(mailapi, 'request', side_effect=api):
            self.assertFalse(mailbox.file('msg1', 'Data brokers', 'done'))
        self.assertEqual(calls, ['/v1.0/me/messages/msg1?$select=parentFolderId'])

    def test_sequence_numbers_that_shift_before_filing_still_move_the_broker_reply(self):
        request = self.sent_request()
        sender = self.state['brokers'][request['broker']]['email']
        self.enable()
        Mailbox, boxes, calls = self.mailbox({
            'INBOX': {
                b'1': self.raw_mail('news@example.org', 'Unrelated', 'Hello.', '<old@example.com>'),
                b'2': self.raw_mail(sender, 'Re: ' + request['ref'], 'We have deleted your data.', '<shift@example.com>'),
                b'3': self.raw_mail('other@example.org', 'Also unrelated', 'Hi.', '<stay@example.com>'),
            }
        }, shift=True)
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        filed = b''.join(boxes.get('"Data brokers/done"', {}).values())
        self.assertIn(b'shift@example.com', filed)
        self.assertNotIn(b'stay@example.com', filed)
        self.assertTrue(any(b'stay@example.com' in raw for raw in boxes['INBOX'].values()))
        self.assertTrue(any(call[:2] == ('uid', 'MOVE') for call in calls))

    def test_uidvalidity_change_skips_filing(self):
        request = self.sent_request()
        sender = self.state['brokers'][request['broker']]['email']
        self.enable()
        Mailbox, boxes, _ = self.mailbox({'INBOX': {b'1': self.raw_mail(sender, 'Re: ' + request['ref'], 'We have deleted your data.', '<val@example.com>')}},
                                         validity_on_write=b'9')
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        report = {}
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox, report=report)
        self.assertEqual([item['kind'] for item in found], ['done'])
        self.assertEqual(report['filed'], 0)
        self.assertEqual(list(boxes['INBOX']), [b'1'])
        self.assertTrue(any('changed while mail was being read' in note for note in report['sort_notes']))

    def test_a_server_without_move_files_nothing_and_does_not_copy_or_expunge(self):
        request = self.sent_request()
        sender = self.state['brokers'][request['broker']]['email']
        self.enable()
        Mailbox, boxes, calls = self.mailbox({'INBOX': {b'1': self.raw_mail(sender, 'Re: ' + request['ref'], 'We have deleted your data.', '<nouid@example.com>')}},
                                             move=False)
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        report = {}
        inbound.inbox(self.state, 'app-password-for-test', Mailbox, report=report)
        self.assertEqual(report['filed'], 0)
        self.assertEqual(list(boxes), ['INBOX'])
        self.assertEqual(list(boxes['INBOX']), [b'1'])
        self.assertFalse(any(call[0] == 'create' or call[0] == 'uid' and call[1] != 'FETCH' for call in calls))

    def test_unrelated_same_domain_mail_and_click_link_stay_in_the_inbox(self):
        request = self.sent_request()
        sender = self.state['brokers'][request['broker']]['email']
        self.enable()
        Mailbox, boxes, _ = self.mailbox({
            'INBOX': {
                b'1': self.raw_mail(sender, 'Your invoice', 'Amount due.', '<invoice@example.com>'),
                b'2': self.raw_mail(sender, 'Re: ' + request['ref'], 'Please click the link below to verify your email address and confirm your request.', '<link@example.com>'),
                b'3': self.raw_mail(sender, 'Re: ' + request['ref'], 'We have deleted your data.', '<forged@example.com>',
                                    headers={'Authentication-Results': 'mx.example.com; dmarc=fail'}),
            }
        })
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        report = {}
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox, report=report)
        self.assertEqual(sorted(item['kind'] for item in found), ['click_link', 'unconfirmed', 'unconfirmed'])
        self.assertEqual(report['filed'], 0)
        self.assertEqual(sorted(boxes['INBOX']), [b'1', b'2', b'3'])

    def test_a_persons_own_child_folder_is_left_alone(self):
        request = self.sent_request()
        sender = self.state['brokers'][request['broker']]['email']
        self.enable()
        kept = self.raw_mail(sender, 'Re: ' + request['ref'], 'We have deleted your data.', '<kept@example.com>')
        Mailbox, boxes, _ = self.mailbox({
            'INBOX': {b'1': self.raw_mail(sender, 'Re: ' + request['ref'], 'We received your request.', '<ack2@example.com>')},
            '"Data brokers/Receipts"': {b'1': kept},
        })
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual(list(boxes['"Data brokers/Receipts"']), [b'1'])
        self.assertTrue(boxes.get('"Data brokers/acknowledged"'))

    def test_an_accented_or_ampersand_parent_is_recognized_again(self):
        request = self.sent_request()
        sender = self.state['brokers'][request['broker']]['email']
        self.enable('Données')
        Mailbox, boxes, _ = self.mailbox({'INBOX': {b'1': self.raw_mail(sender, 'Re: ' + request['ref'], 'We received your request.', '<acc@example.com>')}})
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertTrue(any(name.startswith('Donn&AOk-es') or 'Donn&AOk-es' in name for name in boxes))
        request['state'] = 'done'
        report = {}
        inbound.inbox(self.state, 'app-password-for-test', Mailbox, report=report)
        self.assertEqual(report['filed'], 1)
        self.assertTrue(any('done' in name and boxes[name] for name in boxes))

        self.enable('A&B')
        request['state'] = 'acknowledged'
        Mailbox, boxes, _ = self.mailbox({'INBOX': {b'1': self.raw_mail(sender, 'Re: ' + request['ref'], 'We received your request.', '<amp@example.com>')}})
        inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        request['state'] = 'done'
        report = {}
        inbound.inbox(self.state, 'app-password-for-test', Mailbox, report=report)
        self.assertEqual(report['filed'], 1)

    def test_graph_follows_child_folder_pages_and_skips_other_names(self):
        self.person()
        mailsettings.save({'transport': 'graph', 'tenant': 'common', 'client_id': 'fake-app', 'email': 'avery@example.com',
                           'sort': {'enabled': True, 'parent': 'Data brokers'}})
        mailbox = cloudmail.Graph.__new__(cloudmail.Graph)
        mailbox.headers = {}
        mailbox.folders_by_name = {'/Data brokers': 'parent-id'}
        pages = [
            {'value': [{'id': 'receipts', 'displayName': 'Receipts'}, {'id': 'sent-id', 'displayName': 'sent'}],
             '@odata.nextLink': 'https://graph.microsoft.com/v1.0/me/mailFolders/parent-id/childFolders?$skiptoken=2'},
            {'value': [{'id': 'done-id', 'displayName': 'done'}]},
        ]

        def api(host, path, headers, body=None, expect=(200,), raw=False, limit=0):
            return pages.pop(0)

        with mock.patch.object(mailapi, 'request', side_effect=api):
            found = mailbox.sort_folders()
        self.assertEqual(found, ['/v1.0/me/mailFolders/sent-id/messages', '/v1.0/me/mailFolders/done-id/messages'])

    def test_filing_failure_still_shows_the_replies_already_read(self):
        request = self.sent_request()
        sender = self.state['brokers'][request['broker']]['email']
        self.enable()
        Mailbox, _, _ = self.mailbox({'INBOX': {b'1': self.raw_mail(sender, 'Re: ' + request['ref'], 'We have deleted your data.', '<show@example.com>')}})
        out = io.StringIO()
        with mock.patch.object(inbound, 'reach', lambda connect, host, options=None: Mailbox(host)), \
                mock.patch.dict(os.environ, {'FDB_IMAP_HOST': 'imap.example.com', 'FDB_IMAP_PASS': 'app-password-for-test'}), \
                mock.patch.object(inbound, 'imap_offers', side_effect=RuntimeError('folder refused')), \
                contextlib.redirect_stdout(out):
            commands.do_inbox(self.state)
        self.assertIn('they say it is done', out.getvalue().lower())
        self.assertIn('filing stopped', out.getvalue())

    def test_a_second_sort_run_does_not_download_already_filed_bodies_again(self):
        request = self.sent_request()
        sender = self.state['brokers'][request['broker']]['email']
        self.enable()
        Mailbox, _, calls = self.mailbox({'INBOX': {b'1': self.raw_mail(sender, 'Re: ' + request['ref'], 'We have deleted your data.', '<once@example.com>')}})
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        first = sum(1 for call in calls if call[0] == 'fetch' and call[1] == '(BODY.PEEK[])')
        inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        second = sum(1 for call in calls if call[0] == 'fetch' and call[1] == '(BODY.PEEK[])')
        self.assertEqual(first, 1)
        self.assertEqual(second, 1)
