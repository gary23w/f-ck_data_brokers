"""Tests. Run with:  python -m unittest -v

Everything runs in a temporary folder with made-up people and brokers. Nothing is sent and nothing is downloaded.
"""
import contextlib
import http.client
import io
import json
import os
import re
import ssl
import subprocess
import tempfile
import threading
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

import fuck_data_brokers as fdb

REGISTRY = (
    '﻿Broker ID,Data broker name:,"Doing Business As (DBA)\n if applicable:",Data broker primary website:,'
    'Data broker primary contact email address:,Data broker country:,'
    "Data broker's primary website that contains details on how consumers can exercise their CA Consumer Privacy rights:\n"
    + ''.join(str(n) + ',Example Broker ' + str(n) + ',,https://broker' + str(n) + '.example.com,Privacy@Broker' + str(n) + '.example.com,US,https://broker'
              + str(n) + '.example.com/privacy\n' for n in range(1, 31))
    + 'x,Not A Row,,,,,\n'
)

OREGON = (
    'LICENSE NO.,FACILITY NAME,DOING BUSINESS AS,UPDATE DATE,OPT OUT EMAIL,OPT OUT STREET ADDRESS,OPT OUT PHONE,OPT OUT WEBSITE,ADDITIONAL WEBSITE,OPT OUT OTHER METHODS,OPT OUT NARRATIVE\n'
    '"DATA-00009","Example Broker 7 LLC","Seven","01/03/2025","OptOut@Broker7.example.com","1 Sample Street","555-0100","broker7.example.com","","https://broker7.example.com/dont_sell","Visit our page"\n'
    '"DATA-00010","Brand New Broker LLC","","11/07/2025","privacy@brandnew.example.com","","","brandnew.example.com","","call us","Email us"\n'
    '"DATA-00011","Form Only Broker Inc","","12/16/2025","","","","formonly.example.com","","",""\n'
    '"","No Licence Row","","","","","","","","",""\n'
)
TEXAS = (
    'Registration Number,Full Legal Name,Data Broker Email Address,Website,Consumer Rights Link\n'
    '20240001,"Brand New Broker, LLC",tx@brandnew.example.com,brandnew.example.com,https://brandnew.example.com/rights\n'
    '20240002,Texas Only Broker LLC,Privacy@TexasOnly.example.com,www.texasonly.example.com,https://texasonly.example.com/optout\n'
    'n/a,No Number Row,,,\n'
)



class Case(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        os.environ['FDB_HOME'] = self.folder.name
        for key in ('FDB_SMTP_HOST', 'FDB_SMTP_PASS', 'FDB_SMTP_USER', 'FDB_SMTP_PORT', 'FDB_SMTP_SSL', 'FDB_IMAP_HOST', 'FDB_IMAP_PORT'):
            os.environ.pop(key, None)
        os.environ['FDB_NO_KEYCHAIN'] = '1'  # the tests never touch the real Keychain
        self.state = fdb.load()
        # The tests build their own lists; the platform file shipped with the tool is used only by the tests that say so.
        self.platforms, fdb.APPS_LIST = fdb.APPS_LIST, Path(self.folder.name, 'no-platforms.json')
        self.more, fdb.MORE_LIST = fdb.MORE_LIST, Path(self.folder.name, 'no-more.json')

    def tearDown(self):
        fdb.APPS_LIST, fdb.MORE_LIST = self.platforms, self.more
        self.folder.cleanup()

    def person(self, place='california'):
        fdb.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', place)
        fdb.import_registry(self.state, REGISTRY)

    def sent_request(self, place='california'):
        self.person(place)
        request = fdb.prepare(self.state, 1)[0]
        fdb.mark_sent(self.state, [request['ref']])
        return request

    def test_profile_rejects_nonsense_and_keeps_only_the_minimum(self):
        for name, email, place in [('Avery', 'avery@example.com', 'california'), ('Avery Exampleton', 'nope', 'california'), ('Avery Exampleton', 'avery@example.com', 'mars')]:
            with self.assertRaises(fdb.Oops):
                fdb.set_profile(self.state, name, email, '', '', '', place)
        profile = fdb.set_profile(self.state, '  Avery   Exampleton ', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california')
        self.assertEqual(profile['name'], 'Avery Exampleton')
        self.assertEqual(sorted(profile), ['city', 'country', 'email', 'name', 'place', 'region'], 'no street, birthday or ID is ever stored')
        with self.assertRaises(fdb.Oops):
            fdb.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', '', '', '', 'california', 'nope')
        with self.assertRaises(fdb.Oops):
            fdb.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', '', '', '', 'california', 'avery@example.com')
        both = fdb.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california', 'avery.other@example.com')
        self.assertEqual(both['email2'], 'avery.other@example.com')
        self.assertIn('Other email address: avery.other@example.com', '\n'.join(fdb.details(both)))
        self.assertEqual(fdb.own_emails(both), ['avery@example.com', 'avery.other@example.com'])
        cleared = fdb.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california', '')
        self.assertNotIn('email2', cleared)

    def test_the_pages_never_offer_a_letter_that_went_out(self):
        self.person('california')
        letters = fdb.prepare(self.state, 3)
        self.state['brokers']['form-a'] = {'name': 'Alpha Forms Inc', 'email': '', 'website': 'https://form-a.example.com'}
        sheet = fdb.prepare_forms(self.state, 1)[0]
        send_page, forms_page = Path(fdb.write_send_page(self.state)), Path(fdb.write_forms_page(self.state))
        self.assertIn(letters[0]['ref'], send_page.read_text(encoding='utf-8'))
        # Sent by the tool, or by hand and marked: the pages already written follow without being asked.
        fdb.mark_sent(self.state, [letters[0]['ref'], sheet['ref']])
        fdb.save(self.state)
        self.assertNotIn(letters[0]['ref'], send_page.read_text(encoding='utf-8'), 'a letter that went out is not offered again')
        self.assertIn(letters[1]['ref'], send_page.read_text(encoding='utf-8'))
        self.assertNotIn(sheet['ref'], forms_page.read_text(encoding='utf-8'))
        # A person who never opened a page does not get one.
        send_page.unlink()
        fdb.save(self.state)
        self.assertFalse(send_page.exists())

    def test_registry_import_reads_real_columns_and_invents_nothing(self):
        counts = fdb.import_registry(self.state, REGISTRY)
        self.assertEqual(counts, {'in_registry': 30, 'new': 30, 'with_email': 30})
        broker = self.state['brokers']['ca-7']
        self.assertEqual(broker['name'], 'Example Broker 7')
        self.assertEqual(broker['email'], 'privacy@broker7.example.com')
        self.assertEqual(broker['rights_url'], 'https://broker7.example.com/privacy')
        self.assertEqual(fdb.import_registry(self.state, REGISTRY)['new'], 0, 'importing twice adds nothing')
        with self.assertRaises(fdb.Oops):
            fdb.import_registry(self.state, 'Wrong,Columns\n1,2\n')
        with self.assertRaises(fdb.Oops):
            fdb.import_registry(self.state, REGISTRY.split('\n')[0] + '\n' + '\n'.join(REGISTRY.split('\n')[2:5]) + '\n')

    def test_each_place_gets_its_own_law_and_the_letter_carries_no_street_address(self):
        cites = {'california': '1798.105', 'us_other': 'my state of residence', 'quebec': 'section 28.1', 'canada_other': 'Principle 4.3.8', 'eu': 'Article 17(1) of the General Data Protection Regulation',
                 'uk': 'UK General Data Protection Regulation', 'brazil': 'Law No. 13,709/2018', 'australia': 'Australian Privacy Principle 7.6',
                 'switzerland': 'Article 30 paragraph 2 letter b', 'mexico': 'Article 24 of Mexico', 'south_africa': 'section 11(3)(b)', 'japan': 'Article 27, paragraph (2)',
                 'other': 'your privacy policy'}
        for place, cite in cites.items():
            state = {'profile': None, 'brokers': {}, 'requests': {}}
            fdb.set_profile(state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', place)
            fdb.add_broker(state, 'Example Broker', 'privacy@broker.example.com')
            request = fdb.prepare(state)[0]
            self.assertIn(cite, request['body'], place)
            self.assertIn('This is my own request', request['body'])
            self.assertIn('Full legal name: Avery Exampleton', request['body'])
            self.assertIn('City and region (no street address): Sampleville, CA, USA', request['body'])
            self.assertIn(request['ref'], request['subject'])
            self.assertTrue(Path(request['draft']).exists())
        self.assertEqual(set(fdb.PLACES[p][1] for p in fdb.PLACES), set(fdb.LAW_TEXT), 'every place has a letter')
        self.assertEqual(set(fdb.LAW_TEXT), set(fdb.DEADLINE_DAYS) & set(fdb.REGULATOR) & set(fdb.LAW_NAME))

    def test_letters_are_written_once_per_broker_and_respect_the_limit(self):
        self.person()
        self.assertEqual(len(fdb.prepare(self.state, 5)), 5)
        self.assertEqual(len(fdb.prepare(self.state, 100)), 25)
        self.assertEqual(fdb.prepare(self.state, 100), [], 'nobody is written to twice')
        refs = list(self.state['requests'])
        self.assertEqual(len(fdb.mark_sent(self.state, refs)), 30)
        self.assertEqual(fdb.mark_sent(self.state, refs), [], 'sent once')
        request = self.state['requests'][refs[0]]
        self.assertEqual(request['due_at'] - request['sent_at'], 45 * fdb.DAY)

    def test_replies_are_read_for_what_they_mean(self):
        cases = {
            'Your information has been deleted from our systems.': 'done',
            'We have removed your records and opted you out of future sales.': 'done',
            'We were unable to locate any records matching the information provided.': 'no_record',
            'To proceed, please send a copy of your government-issued photo ID.': 'wants_id',
            'Please submit your request through our privacy portal.': 'use_form',
            'This mailbox does not accept privacy requests by email.': 'use_form',
            'We need additional information to locate your record.': 'wants_details',
            'We are unable to process your request.': 'refused',
            'Your request has been denied.': 'refused',
            'Thank you for contacting us. We have received your request. Ticket 48213.': 'received',
            'Greetings from the support team.': 'unclear',
            # Replies that were once misread. A wrong "no record" would close a request that is still open.
            'We do not have sufficient information to verify your identity. Please provide additional information.': 'wants_details',
            'Your data will be deleted within 45 days.': 'received',
            'Your request cannot be completed at this time.': 'refused',
            'We have not deleted your data because we could not verify you.': 'refused',
            'Unfortunately your information cannot be removed.': 'refused',
            'We have no record of you in our systems.': 'no_record',
            'We do not hold any personal information about you.': 'no_record',
            'To opt out, please visit https://example.com/optout': 'use_form',
            'Please click the link below to verify your email address and confirm your request.': 'click_link',
            'Your information has been deleted. If you need additional information, contact us.': 'done',
            # Something that will happen later, or is not needed, is not what the reply says now.
            'We will be in touch once all necessary actions have been completed.': 'received',
            'We will contact you if we need any additional information.': 'received',
            'You do not need to fill in the opt-out form.': 'unclear',
            'It has not been completed yet. Our team will email you when it is done.': 'received',
            # ... and the rest of a reply still counts.
            'After review, your information has been deleted.': 'done',
            'If you want us to proceed, please send a copy of your passport.': 'wants_id',
            'Once you provide additional information, we will continue.': 'wants_details',
            'You do not need to call us. Please submit your request through our privacy portal.': 'use_form',
        }
        for text, kind in cases.items():
            self.assertEqual(fdb.classify(text), kind, text)
        self.assertEqual(set(fdb.MEANING), {kind for kind, _ in fdb.REPLY_RULES} | {'unclear'})

    def test_real_replies_that_were_misread(self):
        # An acknowledgement that was read as "done", which would have closed the request and stopped the reminders.
        acknowledgement = (
            'Hi, Thank you for contacting us. We\'re writing to confirm that we have received your privacy request and have '
            'begun processing it in accordance with applicable privacy regulations. Our team is now working on your request, '
            'and we will be in touch if we need any additional information from you or once all necessary actions have been '
            'completed. If you have any questions or need additional assistance, please feel free to contact us. '
            'Reference Code: 0000. Regards, Privacy Officer')
        self.assertEqual(fdb.classify(acknowledgement), 'received')
        # A status update that was read as "use our form", though it says the form is not needed.
        status = (
            'Thank you for following up, and we apologize for the delay in getting back to you. Here is where your request '
            'stands. The deletion request we submitted for you on November 26 is on file with our Data Privacy team under '
            'reference #0000. It has not been completed yet, so your information can still appear on our site until it is. '
            'You do not need to submit another request or fill in the opt-out form. The request on file covers it. Our Data '
            'Privacy team will email you directly once it is completed, or if they need anything more from you to verify the '
            'request. We are closing this ticket only because your question has been answered. Your removal request itself '
            'stays open with the Data Privacy team under reference #0000.')
        self.assertEqual(fdb.classify(status), 'received')
        # An autoreply that points to the broker's portal, read as "wants more details" because it offers further details.
        portal = (
            'THIS EMAIL RESPONSE IS AN AUTOREPLY. Thank you for contacting us. THIS EMAIL INBOX IS NOT MONITORED REGULARLY. '
            'IF YOU REQUIRE ACTION, PLEASE DO THE FOLLOWING: To ensure efficient processing of any request please utilize the '
            'appropriate link provided below to access our submission portal for the type of request you would like to make. '
            'If you would like to make a data deletion request, please click here. If you require further details regarding '
            'the type of request you would like to make or for general matters, please visit our Privacy Policy.')
        self.assertEqual(fdb.classify(portal), 'use_form')
        for offer in ('For more information, please see our privacy policy.', 'For further details about our practices, visit our site.'):
            self.assertNotEqual(fdb.classify(offer), 'wants_details', offer)
        for demand in ('If you want us to process this request please provide your full address and date of birth.',
                       'If you require us to delete your data please provide the email address associated with your account.',
                       'For further details on your request we will need your date of birth and postal address.'):
            self.assertEqual(fdb.classify(demand), 'wants_details', demand)  # no comma to stop at, and still a demand

    def test_a_reply_it_cannot_read_is_taught_once_and_read_from_then_on(self):
        request = self.sent_request('california')
        odd = 'Your file is now in the purge queue with our vendor.'
        first = fdb.read_reply(self.state, request['ref'], odd)
        self.assertEqual(first['kind'], 'unclear')
        self.assertIn('teach', first['meaning'])
        # What it is taught must be a meaning it knows and plain words that say nothing about the person.
        for kind, phrase in [('nonsense', 'purge queue'), ('unclear', 'purge queue'), ('received', 'queue'),
                             ('received', 'ticket 4471 purge queue'), ('received', 'write to sample@example.com please'), ('received', 'see example.com/optout page')]:
            with self.assertRaises(fdb.Oops, msg=phrase):
                fdb.teach(self.state, kind, phrase)
        self.assertEqual(fdb.teach(self.state, 'received', '  In the PURGE queue ')['share'], ['received: in the purge queue'])
        self.assertEqual(fdb.read_reply(self.state, request['ref'], odd)['kind'], 'received')
        # Teaching the same words again changes the rule; it does not pile up.
        fdb.teach(self.state, 'done', 'in the purge queue')
        self.assertEqual(fdb.share(self.state), ['done: in the purge queue'])
        # What a person teaches is checked before the built-in rules.
        self.assertEqual(fdb.classify('We have received your request.', [['refused', 'received your request']]), 'refused')
        self.assertEqual(fdb.classify(odd), 'unclear')
        self.assertTrue(all(len(rule) == 2 and rule[0] in fdb.MEANING for rule in fdb.LEARNED))

    def test_more_than_brokers_lists_only_steps_for_where_the_person_lives_each_with_its_official_page(self):
        seen = set()
        for place in fdb.PLACES:
            fdb.set_profile(self.state, 'Sample Person', 'sample@example.com', 'Town', '', '', place)
            steps = fdb.more(self.state)
            seen.update(steps)
            self.assertTrue(all('https://' in step for step in steps), place)
            self.assertEqual(bool(steps), place not in ('brazil', 'switzerland', 'mexico', 'south_africa', 'japan', 'other'), place)
        self.assertEqual(len(seen), len(fdb.MORE))
        self.assertTrue(all(place in fdb.PLACES for places, _ in fdb.MORE for place in places))
        fdb.set_profile(self.state, 'Sample Person', 'sample@example.com', 'Town', '', '', 'uk')
        self.assertTrue(all('Do Not Call' not in step and 'credit' not in step.lower() for step in fdb.more(self.state)))

    def test_a_bounce_a_moved_address_and_a_broker_that_said_done_long_ago(self):
        request = self.sent_request('california')
        ref, broker = request['ref'], self.state['brokers'][request['broker']]
        domain = broker['email'].split('@')[1]
        # An address somewhere else is never believed, whatever the reply says.
        elsewhere = fdb.read_reply(self.state, ref, 'This mailbox is no longer monitored. Please write to privacy@somewhere-else.example instead.')
        self.assertEqual((elsewhere['kind'], request['state'], broker['email'].split('@')[1]), ('moved', 'sent', domain))
        # An address on the broker's own domain is, and the same letter is ready to go there.
        moved = fdb.read_reply(self.state, ref, 'Please send your request to dsar@' + domain + ' instead. Thank you.')
        self.assertEqual((moved['kind'], request['state'], broker['email']), ('moved', 'draft', 'dsar@' + domain))
        self.assertIn(ref, [item['ref'] for item in fdb.unsent(self.state)])
        fdb.mark_sent(self.state, [ref])
        # A bounce is not silence to be chased: the request stops at "their address is dead", or moves to their form.
        bounce = 'Delivery Status Notification (Failure). Address not found. Your message was not delivered. Subject: ' + request['subject']
        self.assertEqual(fdb.classify(bounce), 'bounced')
        self.assertEqual(fdb.read_reply(self.state, '', bounce)['kind'], 'bounced')
        self.assertIn(request['state'], ('bounced', 'form'))
        self.assertEqual(fdb.chase(self.state)['reminders'], [])
        fdb.status(self.state)
        # A broker that said "done" is left alone for AGAIN_DAYS, then asked again with a new letter.
        request['state'] = 'done'
        self.assertNotIn(request['broker'], [r['broker'] for r in fdb.prepare(self.state, 999)])
        request['sent_at'] = fdb.now() - (fdb.AGAIN_DAYS + 1) * fdb.DAY
        again = [r for r in fdb.prepare(self.state, 999) if r['broker'] == request['broker']]
        self.assertEqual(len(again), 1)
        self.assertNotEqual(again[0]['ref'], ref)
        self.assertEqual(fdb.prepare(self.state, 999), [])
        for text, kind in {'Your information has been deleted. Questions? Write to privacy@example.com instead of replying.': 'done',
                           'This mailbox is not monitored. Please use our web form.': 'use_form',
                           'We have received your request and will respond within 45 days.': 'received'}.items():
            self.assertEqual(fdb.classify(text), kind, text)

    def test_replies_are_read_from_the_persons_own_mailbox_without_changing_it(self):
        from email.message import EmailMessage
        request = self.sent_request('california')
        ref, broker, calls = request['ref'], self.state['brokers'][request['broker']], []
        draft = fdb.prepare(self.state, 1)[0]

        def mail(sender, subject, body, ident, markup=False):
            message = EmailMessage()
            message['From'], message['Subject'], message['Message-ID'] = sender, subject, ident
            message.set_content(body, subtype='html' if markup else 'plain')
            return bytes(message)

        domain = broker['email'].split('@')[1]
        box = {b'1': mail('Privacy Team <noreply@' + domain + '>', 'Re: ' + request['subject'], '<p>Your information <b>has&nbsp;been deleted</b>. We&#39;re done.</p>', '<one@example.com>', True),
               b'2': mail('helper@somewhere-else.example', 'Re: ' + request['subject'], 'Please send a copy of your passport.', '<two@example.com>'),
               b'3': mail(self.state['profile']['email'], request['subject'], 'my own letter', '<three@example.com>'),
               b'4': None,  # a match whose body never comes back
               b'5': mail('Support <help@mail.' + domain + '>', 'Ticket #4411 opened', 'We have received your request and will respond within 45 days.', '<five@example.com>'),  # their helpdesk dropped the reference
               b'6': mail('news@shop.example', 'Our new privacy policy', 'We updated it.', '<six@example.com>'),
               b'7': mail('friend@example.org', 'Lunch?', 'Tomorrow?', '<seven@example.com>')}

        class Mailbox:
            def __init__(self, host, port=993, ssl_context=None):
                calls.append(('connect', host, ssl_context is not None))

            def __enter__(self):
                return self

            def __exit__(self, *problem):
                return False

            def login(self, user, password):
                calls.append(('login', user, password))
                if password != 'app-password-for-test':
                    raise fdb.imaplib.IMAP4.error('AUTHENTICATIONFAILED')

            def select(self, folder, readonly=False):
                calls.append(('select', folder, readonly))
                return 'OK', [str(len(box)).encode()]

            def search(self, charset, *keys):
                calls.append(('search',) + keys)
                keys = [k for k in keys if k != 'OR']
                if keys[0] == 'SINCE':
                    keys = keys[2:]
                pairs = list(zip(keys[::2], [k.strip('"').lower() for k in keys[1::2]]))
                hits = [n for n, raw in sorted(box.items()) if not pairs or any(value in str(fdb.email.message_from_bytes(raw or b'Subject: ' + request['subject'].encode())[key] or '').lower() for key, value in pairs)]
                return 'OK', [b' '.join(hits)]

            def fetch(self, number, what):
                calls.append(('fetch', what))
                raw = box[number]
                if raw and 'HEADER' in what:
                    raw = raw.split(b'\n\n')[0]
                elif not raw and 'HEADER' in what:  # its headers come back, its body never does
                    raw = b'From: x@' + domain.encode() + b'\nSubject: ' + request['subject'].encode() + b'\nMessage-ID: <four@example.com>'
                # Servers may slip another message's flag change in first, or send no body at all (issue #21).
                return 'OK', [b'9 (FLAGS (\\Seen))', (b'x', raw), b')'] if raw else [number + b' (BODY[] NIL)']

        with self.assertRaises(fdb.Oops, msg='a provider it does not know is said so, not guessed'):
            fdb.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual(calls, [])
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        self.addCleanup(os.environ.pop, 'FDB_IMAP_HOST', None)
        with self.assertRaises(fdb.Oops):
            fdb.inbox(self.state, 'wrong', Mailbox)
        counts = {}
        found = fdb.inbox(self.state, 'app-password-for-test', Mailbox, counts)
        self.assertEqual([item['kind'] for item in found], ['done', 'stranger', 'received'])
        self.assertIn('sender\'s domain', found[2]['meaning'], 'a reply without its reference is tied to the request by the broker\'s domain, and says so')
        # It says what it saw: the page shows these while it looks.
        self.assertEqual({k: counts[k] for k in ('in_inbox', 'looked', 'privacy', 'by_ref', 'by_domain', 'new', 'strangers', 'yours', 'by_sender', 'unmatched')},
                         {'in_inbox': 7, 'looked': 6, 'privacy': 5, 'by_ref': 3, 'by_domain': 1, 'new': 2, 'strangers': 1, 'yours': 1, 'by_sender': 0, 'unmatched': 1})
        self.assertEqual([(o['subject'], o['broker'], o['ref']) for o in counts['others']],
                         [('Our new privacy policy', '', '')], 'mail it could not tie to a reply is listed, and changes nothing')
        self.assertTrue(all(str(n) in str(fdb.inbox_words(counts)) for n in (7, 6, 5)))
        self.assertEqual(request['state'], 'done', 'the reply from the broker\'s own domain was acted on; the stranger\'s was not')
        self.assertIn('somewhere-else.example', found[1]['meaning'])
        # It only looks: the folder is opened read-only, messages are peeked at, and only mail about its own requests is searched for.
        self.assertIn(('select', 'INBOX', True), calls)
        self.assertTrue(all('PEEK' in call[1] for call in calls if call[0] == 'fetch'))
        self.assertIn(('search', 'SINCE', fdb.time.strftime('%d-%b-%Y', fdb.time.localtime(request['sent_at'] - fdb.DAY)), 'SUBJECT', '"' + ref + '"'), calls, 'from the day before the first letter')
        self.assertTrue(all(call[1] == 'SINCE' for call in calls if call[0] == 'search'), 'every search keeps to the start day')
        self.assertEqual(counts['in_range'], 7)
        self.assertNotIn(b'7', [call for call in calls if call[0] == 'fetch'], 'mail about nothing of yours is never opened')
        self.assertEqual(sum(1 for call in calls if call[0] == 'fetch' and call[1] == '(BODY.PEEK[])'), 4, 'only mail tied to a request is read in full')
        self.assertTrue(all(call[2] for call in calls if call[0] == 'connect'))
        self.assertNotIn(draft['ref'], str(calls))
        # A second look reads nothing twice, and mail from the broker after its request closed is listed, not acted on.
        box[b'8'] = mail('help@' + domain, 'Following up', 'Anything else?', '<eight@example.com>')
        counts = {}
        self.assertEqual(fdb.inbox(self.state, 'app-password-for-test', Mailbox, counts), [])
        self.assertEqual((counts['already'], counts['by_sender']), (3, 1))
        self.assertEqual([(o['subject'], o['why']) for o in counts['others']][0], ('Following up', 'its request is closed, or was sent after this came'))
        self.assertEqual(request['state'], 'done')
        self.assertNotIn('app-password-for-test', json.dumps(self.state))

    def test_form_sheets_can_be_kept_to_brokers_the_person_names(self):
        self.person()
        for key, name in (('form-a', 'Alpha Forms Inc'), ('form-b', 'Beta Lookup LLC'), ('form-c', 'Gamma Forms Ltd')):
            self.state['brokers'][key] = {'name': name, 'email': '', 'website': 'https://' + key + '.example.com'}
        self.assertEqual([self.state['brokers'][r['broker']]['name'] for r in fdb.prepare_forms(self.state, 10, 'beta')], ['Beta Lookup LLC'])
        fdb.save(self.state)
        result = fdb.mcp_reply({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'fdb_forms', 'arguments': {'match': 'gamma'}}})['result']
        self.assertFalse(result['isError'])
        named = [form['broker'] for form in json.loads(result['content'][0]['text'])['forms']]
        self.assertEqual(sorted(named), ['Beta Lookup LLC', 'Gamma Forms Ltd'], 'over MCP too, only the named broker gets a new sheet; the earlier one is still waiting')
        self.assertNotIn('Alpha Forms Inc', named)

    def test_a_platform_is_never_written_to_unless_named_and_its_account_is_left_alone_unless_asked(self):
        shipped = json.loads(self.platforms.read_text(encoding='utf-8'))
        self.assertGreater(len(shipped['platforms']), 10)
        for entry in shipped['platforms']:
            self.assertEqual(sorted(set(entry) - {'name', 'email', 'website', 'rights_url', 'delete_url', 'export_url', 'evidence', 'checked'}), [], entry['name'])
            self.assertRegex(entry['evidence'], r'^https://', entry['name'] + ' says where it was read')
            self.assertRegex(entry['checked'], r'^\d{4}-\d\d-\d\d$')
            self.assertTrue(all(str(value).startswith('https://') for key, value in entry.items() if key.endswith('_url')), entry['name'])
        fdb.APPS_LIST = self.platforms
        found = fdb.read_more()
        self.assertEqual(len(found), len(shipped['platforms']), 'every shipped platform has a name, a way to reach it and evidence')
        self.assertTrue(all(key.startswith('app-') and broker['source'] == 'platform, read on its own pages' for key, broker in found.items()))
        self.person('eu')
        fdb.take(self.state, found)
        named = next(broker for broker in found.values() if broker['email'])
        # The routine, plain letters and the forms page never touch a platform.
        everyone = fdb.prepare(self.state, 9999) + fdb.prepare_forms(self.state, 9999)
        self.assertGreater(len(everyone), 5)
        self.assertFalse([r for r in everyone if r['broker'].startswith('app-')])
        self.assertEqual(fdb.prepare(self.state, 9999), [], 'a second pass, as the routine makes, still writes to no platform')
        self.assertFalse([r for r in self.state['requests'].values() if r['broker'].startswith('app-')])
        # Named, it gets a letter that leaves the account alone.
        kept = fdb.prepare(self.state, 5, named['name'])
        self.assertEqual(len(kept), 1)
        self.assertIn('I am not asking you to close it', kept[0]['body'])
        self.assertIn('Article 17', kept[0]['body'], 'the law of the place the person lives is still the one quoted')
        self.assertNotIn('closes the account', kept[0]['body'])
        self.assertNotIn('I am not pointing to one listing', kept[0]['body'])
        # Asked for everything, the letter says so in words nobody can misread. An AI cannot ask for that.
        del self.state['requests'][kept[0]['ref']]
        everything = fdb.prepare(self.state, 5, named['name'], everything=True)
        self.assertIn('this closes the account and cannot be undone', everything[0]['body'])
        self.assertNotIn('I am not asking you to close it', everything[0]['body'])
        del self.state['requests'][everything[0]['ref']]
        fdb.save(self.state)
        written = fdb.call_tool('fdb_write_letters', {'match': named['name'], 'everything': 'yes'})
        self.assertEqual(written['written'], 1)
        self.assertIn('I am not asking you to close it', Path(written['letters'][0]['draft']).read_text(encoding='utf-8').replace('=\n', ''))
        # "everything" changes nothing for a broker: its letter is the same one as before.
        broker = next(b for key, b in self.state['brokers'].items() if key.startswith('ca-'))
        profile = self.state['profile']
        self.assertEqual(fdb.first_letter(profile, broker, 'gdpr', 'req-00000000'), fdb.first_letter(profile, broker, 'gdpr', 'req-00000000', None))
        # The company's own pages are shown, and the list reports a platform as what it is.
        listed = fdb.apps(self.state, named['name'])
        self.assertEqual([item['name'] for item in listed], [named['name']])
        self.assertEqual(len(fdb.call_tool('fdb_apps', {})['platforms']), len(found))
        self.assertTrue(all(item['their_privacy_page'].startswith('https://') or item['letter'].startswith('letters') for item in fdb.apps(self.state)))
        target = Path(self.folder.name, 'list.json')
        with mock.patch.object(fdb, 'SOURCES', [dict(source, least=1, url='') for source in fdb.SOURCES]):
            report = fdb.write_list(target)
        self.assertTrue(report['new'] and all(name.endswith('(a platform, not a broker)') for name in report['new']))

    def test_a_reported_broker_of_one_place_is_only_written_to_by_people_who_live_there(self):
        fdb.MORE_LIST = self.more
        shipped = json.loads(fdb.MORE_LIST.read_text(encoding='utf-8'))['brokers']
        self.assertTrue(shipped)
        for entry in shipped:
            self.assertEqual(sorted(set(entry) - {'name', 'email', 'website', 'rights_url', 'evidence', 'checked', 'only'}), [], entry['name'])
            self.assertRegex(entry['evidence'], r'^https://', entry['name'] + ' says where it was read')
            self.assertTrue(set(entry.get('only', [])) <= set(fdb.PLACES), entry['name'])
        found = fdb.read_more()
        self.assertEqual(len(found), len(shipped))
        local = {key for key, broker in found.items() if broker.get('only') == ['eu'] and broker['email']}
        self.assertTrue(local)
        self.person('california')
        fdb.take(self.state, found)
        self.assertFalse(local & {r['broker'] for r in fdb.prepare(self.state, 9999) + fdb.prepare_forms(self.state, 9999)}, 'someone in California is never made to write to them')
        fdb.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', '', 'Austria', 'eu')
        self.assertEqual(local & {r['broker'] for r in fdb.prepare(self.state, 9999)}, local, 'someone in the European Union is')

    def test_an_id_demand_is_answered_once_then_gets_a_final_notice_then_the_regulator(self):
        request = self.sent_request('california')
        ref = request['ref']
        first = fdb.read_reply(self.state, ref, 'Please send a copy of your driver\'s license.')
        self.assertEqual(first['kind'], 'wants_id')
        self.assertIn('I do not agree to send one', first['answer']['body'])
        self.assertIn('11 CCR section 7026', first['answer']['body'])
        self.assertEqual(first['answer']['to'], 'privacy@broker1.example.com')
        second = fdb.read_reply(self.state, ref, 'We still require your photo ID.')
        self.assertEqual(second['answer']['kind'], 'final_notice')
        self.assertIn('I will file a complaint about this refusal with the California Privacy Protection Agency', second['answer']['body'])
        third = fdb.read_reply(self.state, ref, 'We still require your photo ID.')
        self.assertIsNone(third['answer'], 'the notice is never repeated')
        self.assertEqual(fdb.chase(self.state)['complaints'], [], 'not before the notice period ends')
        self.state['requests'][ref]['notice_due'] = fdb.now() - 1
        complaint = fdb.chase(self.state)['complaints'][0]
        self.assertEqual(complaint['regulator'], 'the California Privacy Protection Agency')
        self.assertIn('https://cppa.ca.gov/webapplications/complaint', complaint['how'])

    def test_a_request_with_no_law_behind_it_never_threatens_a_complaint(self):
        request = self.sent_request('other')
        fdb.read_reply(self.state, request['ref'], 'Your request has been denied.')
        again = fdb.read_reply(self.state, request['ref'], 'Your request has been denied.')
        self.assertIsNone(again['answer'])
        self.assertIn('No law backs this request', again['meaning'])

    def test_a_broker_that_insists_on_its_form_goes_to_the_forms_page_for_the_person_to_fill(self):
        request = self.sent_request()
        result = fdb.read_reply(self.state, request['ref'], 'Please submit your request through our privacy portal.')
        self.assertEqual(result['form'], 'https://broker1.example.com/privacy')
        self.assertIsNone(result['answer'])
        self.assertEqual(self.state['requests'][request['ref']]['state'], 'form')
        page = Path(fdb.write_forms_page(self.state)).read_text(encoding='utf-8')
        self.assertIn('href="https://broker1.example.com/privacy"', page)
        self.assertIn('data-copy="Avery Exampleton"', page)
        self.assertIn('do their CAPTCHA', page)
        self.assertEqual(fdb.mark_sent(self.state, [request['ref']]), [request['ref']])
        self.assertEqual(self.state['requests'][request['ref']]['state'], 'sent')
        # A form address that is not a plain web address is never offered.
        self.assertEqual(fdb.form_url({'rights_url': 'javascript:alert(1)'}), '')
        self.assertEqual(fdb.form_url({'rights_url': 'https://x.example.com/a b'}), '')
        # Brokers often register the address without https:// in front; that is still their page.
        self.assertEqual(fdb.form_url({'rights_url': 'www.example.com'}), 'https://www.example.com')
        self.assertEqual(fdb.form_url({'rights_url': 'example.com/privacy;'}), 'https://example.com/privacy')
        self.assertEqual(fdb.form_url({'rights_url': 'call us', 'website': 'https://example.com'}), 'https://example.com')
        self.assertEqual(fdb.form_url({'rights_url': 'call us on the phone', 'website': ''}), '')

    def test_done_and_no_record_close_the_request_and_quiet_brokers_get_one_reminder(self):
        self.person()
        a, b, c = fdb.prepare(self.state, 3)
        fdb.mark_sent(self.state, [a['ref'], b['ref'], c['ref']])
        fdb.read_reply(self.state, a['ref'], 'Your information has been deleted.')
        fdb.read_reply(self.state, b['ref'], 'We could not find any records matching your details.')
        self.assertEqual((a['state'], b['state']), ('done', 'no_record'))
        self.assertEqual(fdb.chase(self.state)['reminders'], [])
        c['due_at'] = fdb.now() - 1
        reminders = fdb.chase(self.state)['reminders']
        self.assertEqual([r['ref'] for r in reminders], [c['ref']])
        self.assertRegex(reminders[0]['body'], r'That was \d+ days ago and I have no answer')
        self.assertEqual(fdb.chase(self.state)['reminders'], [], 'one reminder, not a campaign')

    def test_the_send_page_needs_no_password_and_escapes_what_brokers_put_in_their_names(self):
        fdb.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', '', '', '', 'uk')
        fdb.add_broker(self.state, 'Bad <script>alert(1)</script> Broker', 'privacy@broker.example.com')
        fdb.prepare(self.state)
        page = Path(fdb.write_send_page(self.state)).read_text(encoding='utf-8')
        self.assertNotIn('<script>alert(1)', page)
        self.assertIn('href="mailto:privacy%40broker.example.com?subject=', page)
        self.assertIn('https://mail.google.com/mail/?view=cm', page)
        self.assertIn('Copy letter', page)
        self.assertIn('background:#fff;color:#000', page, 'readable in a dark-themed browser too')

    def test_free_mailboxes_are_recognised_and_sending_without_a_known_server_explains_itself(self):
        self.assertEqual(fdb.smtp_host({'email': 'someone@gmail.com'}), 'smtp.gmail.com')
        self.assertEqual(fdb.smtp_host({'email': 'someone@unknown.example.org'}), '')
        self.person()
        fdb.prepare(self.state, 1)
        with self.assertRaises(fdb.Oops) as caught:
            fdb.send_all(self.state)
        self.assertIn('app password', str(caught.exception))

    def mail_server(self, fail_after=None, refuse=()):
        """A stand-in for the mail provider: records what the tool does with it and sends nothing anywhere."""
        seen = {'messages': [], 'tls': None, 'login': None, 'host': None, 'implicit': False}

        class Server:
            def __init__(self, host, port, local_hostname=None, timeout=None, context=None):
                seen['host'], seen['hello'], seen['ssl'] = (host, port), local_hostname, context

            def close(self):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *problem):
                return False

            def starttls(self, context=None):
                seen['tls'] = context

            def login(self, user, password):
                seen['login'] = (user, password)

            def send_message(self, message):
                if fail_after is not None and len(seen['messages']) >= fail_after:
                    raise fdb.smtplib.SMTPServerDisconnected('connection lost')
                if message['To'] in refuse:  # what a server says at RCPT TO for an address it knows does not exist
                    raise fdb.smtplib.SMTPRecipientsRefused({message['To']: (550, b'5.1.1 The email account that you tried to reach does not exist')})
                seen['messages'].append(message)

        class Implicit(Server):  # SMTPS: encrypted from the first byte, so the server offers no STARTTLS
            def __init__(self, host, port, local_hostname=None, timeout=None, context=None):
                super().__init__(host, port, local_hostname, timeout, context)
                seen['implicit'] = True

            def starttls(self, context=None):
                raise fdb.smtplib.SMTPNotSupportedError('STARTTLS extension not supported by server.')

        return seen, mock.patch.multiple(fdb.smtplib, SMTP=Server, SMTP_SSL=Implicit), mock.patch.object(fdb.time, 'sleep', lambda seconds: None)

    def test_port_465_is_encrypted_from_the_first_byte(self):
        """Self-hosted mail often takes letters only on 465 (implicit TLS, SMTPS); FDB_SMTP_SSL=1 asks for it on any other port."""
        fdb.set_profile(self.state, 'Avery Exampleton', 'avery@example.org', '', '', '', 'other')
        fdb.import_registry(self.state, REGISTRY)
        fdb.prepare(self.state, 2)
        for settings, port in (({'FDB_SMTP_PORT': '465'}, 465), ({'FDB_SMTP_PORT': '2465', 'FDB_SMTP_SSL': '1'}, 2465)):
            seen, server, no_wait = self.mail_server()
            with server, no_wait, mock.patch.dict(os.environ, {'FDB_SMTP_HOST': 'mail.example.org', **settings}):
                fdb.send_all(self.state, 1, 'app-password-for-test')
            self.assertEqual(seen['host'], ('mail.example.org', port))
            self.assertTrue(seen['implicit'])
            self.assertEqual(seen['ssl'].verify_mode, ssl.CERT_REQUIRED, 'the server is checked before the password is given')
            self.assertTrue(seen['ssl'].check_hostname)
            self.assertEqual(seen['login'], ('avery@example.org', 'app-password-for-test'))
            self.assertEqual(len(seen['messages']), 1)

    def test_sending_goes_through_an_encrypted_checked_connection_and_records_each_letter(self):
        fdb.set_profile(self.state, 'Avery Exampleton', 'avery@gmail.com', 'Sampleville', 'CA', 'USA', 'california')
        fdb.import_registry(self.state, REGISTRY)
        fdb.prepare(self.state, 3)
        seen, server, no_wait = self.mail_server()
        with server, no_wait:
            done = fdb.send_all(self.state, 20, 'app-password-for-test')
        self.assertEqual(seen['host'], ('smtp.gmail.com', 587))
        self.assertEqual(seen['hello'], 'localhost', 'the name of the computer is never given to the mail server')
        self.assertIsInstance(seen['tls'], ssl.SSLContext)
        self.assertEqual(seen['tls'].verify_mode, ssl.CERT_REQUIRED, 'the server is checked before the password is given')
        self.assertTrue(seen['tls'].check_hostname)
        self.assertEqual(seen['login'], ('avery@gmail.com', 'app-password-for-test'))
        self.assertEqual(len(seen['messages']), 3)
        first = seen['messages'][0]
        self.assertEqual(first['From'], 'avery@gmail.com')
        self.assertEqual(first['To'], 'privacy@broker1.example.com')
        self.assertTrue(first['Date'] and first['Message-ID'].endswith('@gmail.com>'), 'mail with no Date or Message-ID is spam')
        self.assertIn('1798.105', first.get_content())
        self.assertEqual(len(done), 3)
        self.assertEqual({r['state'] for r in self.state['requests'].values()}, {'sent'})
        self.assertNotIn('app-password-for-test', Path(self.folder.name, 'state.json').read_text(encoding='utf-8'), 'the password is never saved')
        with server, no_wait:
            self.assertEqual(fdb.send_all(self.state), [], 'nothing is sent twice')

    def test_the_apple_account_sends_from_itself_through_icloud(self):
        fdb.set_profile(self.state, 'Avery Exampleton', 'avery@gmail.com', 'Sampleville', 'CA', 'USA', 'california')
        fdb.import_registry(self.state, REGISTRY)
        answers = iter(['avery@avery-exampleton.example'])
        seen, server, no_wait = self.mail_server()
        with server, no_wait, mock.patch('builtins.input', lambda prompt='': next(answers)), \
                mock.patch.object(fdb.getpass, 'getpass', lambda prompt='': 'abcd-efgh-ijkl-mnop'), contextlib.redirect_stdout(io.StringIO()):
            fdb.do_apple(self.state)
            fdb.prepare(self.state, 2)
            fdb.send_all(self.state, 20, 'abcd-efgh-ijkl-mnop')
        self.assertEqual(seen['host'], ('smtp.mail.me.com', 587), 'iCloud is used even for an address on its own domain')
        self.assertEqual(seen['login'], ('avery@avery-exampleton.example', 'abcd-efgh-ijkl-mnop'))
        self.assertEqual({m['From'] for m in seen['messages']}, {'avery@avery-exampleton.example'})
        self.assertIn('avery@avery-exampleton.example', seen['messages'][0].get_content())
        self.assertNotIn('abcd-efgh-ijkl-mnop', Path(self.folder.name, 'state.json').read_text(encoding='utf-8'), 'the password is never saved')
        self.assertEqual(fdb.imap_host(self.state['profile']), 'imap.mail.me.com')
        kept = fdb.set_profile(self.state, 'Avery Exampleton', 'avery@avery-exampleton.example', '', '', '', 'california')
        self.assertEqual((kept['mail']['provider'], kept['mail']['user']), ('icloud', 'avery@avery-exampleton.example'), 'running setup again keeps sending through iCloud')
        with self.assertRaises(fdb.Oops):
            fdb.set_apple_account(self.state, 'not an address')
        fdb.stop_apple_account(self.state)
        self.assertNotIn('mail', self.state['profile'])
        moved = fdb.set_profile(self.state, 'Avery Exampleton', 'avery@gmail.com', '', '', '', 'california')
        self.assertEqual((fdb.smtp_host(moved), fdb.login_of(moved)), ('smtp.gmail.com', 'avery@gmail.com'), 'ordinary sending is unchanged')

    def test_a_connection_lost_half_way_never_causes_a_second_copy(self):
        fdb.set_profile(self.state, 'Avery Exampleton', 'avery@gmail.com', '', '', '', 'other')
        fdb.import_registry(self.state, REGISTRY)
        fdb.prepare(self.state, 5)
        seen, server, no_wait = self.mail_server(fail_after=2)
        with server, no_wait, self.assertRaises(fdb.Oops) as caught:
            fdb.send_all(self.state, 20, 'x')
        self.assertIn('2 sent and recorded', str(caught.exception))
        states = sorted(r['state'] for r in fdb.load()['requests'].values())
        self.assertEqual(states, ['draft'] * 3 + ['sent'] * 2, 'the two that went are saved as sent')
        again, server, no_wait = self.mail_server()
        with server, no_wait:
            fdb.send_all(self.state, 20, 'x')
        self.assertEqual(len(again['messages']), 3, 'only the three that never went are sent')
        self.assertEqual({m['To'] for m in again['messages']} & {m['To'] for m in seen['messages']}, set())

    def test_an_address_the_mail_server_refuses_is_a_bounce_and_the_rest_still_go(self):
        fdb.set_profile(self.state, 'Avery Exampleton', 'avery@gmail.com', '', '', '', 'other')
        fdb.import_registry(self.state, REGISTRY)
        made = fdb.prepare(self.state, 4)
        dead = self.state['brokers'][made[1]['broker']]['email']
        seen, server, no_wait = self.mail_server(refuse=[dead])
        with server, no_wait:
            done = fdb.send_all(self.state, 20, 'x')
        self.assertEqual(len(seen['messages']), 3, 'one refused address never holds up the others')
        self.assertIn(made[1]['ref'] + ' (bounced: ' + dead + ' does not exist)', done)
        self.assertIn(self.state['requests'][made[1]['ref']]['state'], ('form', 'bounced'), 'handled like a bounce reply')
        with server, no_wait:
            self.assertEqual(fdb.send_all(self.state, 20, 'x'), [], 'and never tried again')

    def test_answers_reminders_and_notices_wait_on_the_send_page_and_go_out_with_send(self):
        request = self.sent_request('california')
        ref = request['ref']
        fdb.read_reply(self.state, ref, 'Please send a copy of your passport.')
        self.assertEqual([m['label'] for m in self.state['mail']], ['answer-wants_id'])
        page = Path(fdb.write_send_page(self.state)).read_text(encoding='utf-8')
        self.assertIn('answer wants id', page)
        self.assertIn('I do not agree to send one', page)
        fdb.set_profile(self.state, 'Avery Exampleton', 'avery@gmail.com', 'Sampleville', 'CA', 'USA', 'california')
        seen, server, no_wait = self.mail_server()
        with server, no_wait:
            done = fdb.send_all(self.state, 20, 'x')
        self.assertEqual(done, [ref + ' (answer-wants_id)'])
        self.assertEqual(self.state['mail'], [])
        self.assertTrue(seen['messages'][0]['Subject'].startswith('Re: '))
        # Marking a request as sent by hand clears its follow-ups too.
        fdb.read_reply(self.state, ref, 'We still need your passport.')
        self.assertEqual([m['label'] for m in self.state['mail']], ['final-notice'])
        fdb.mark_sent(self.state, [ref])
        self.assertEqual(self.state['mail'], [])

    def test_a_reply_finds_its_own_request_and_an_empty_paste_is_refused(self):
        request = self.sent_request()
        other = fdb.prepare(self.state, 1)[0]
        fdb.mark_sent(self.state, [other['ref']])
        text = 'Subject: RE: ' + request['subject'].upper() + '\n\nYour information has been deleted.'
        result = fdb.read_reply(self.state, '', text)
        self.assertEqual((result['ref'], result['kind']), (request['ref'], 'done'))
        self.assertEqual(other['state'], 'sent', 'the other request is untouched')
        with self.assertRaises(fdb.Oops) as caught:
            fdb.read_reply(self.state, '', 'Your information has been deleted.')
        self.assertIn('which request', str(caught.exception))
        with self.assertRaises(fdb.Oops):
            fdb.read_reply(self.state, other['ref'], '   \n')
        reply = Path(self.folder.name, 'reply.txt')
        reply.write_text('About ' + other['ref'] + ': we found no records matching your details.', encoding='utf-8')
        fdb.save(self.state)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(fdb.main(['reply', str(reply)]), 0, 'a file alone is enough')
        self.assertEqual(fdb.load()['requests'][other['ref']]['state'], 'no_record')

    def test_a_long_letter_never_rides_in_a_link_that_mail_programs_cut_short(self):
        profile = {'name': 'Alexandria Montgomery-Fitzgerald', 'email': 'alexandria.montgomery@example.com', 'city': 'Sault Ste. Marie', 'region': 'Ontario', 'country': 'Canada'}
        broker = {'name': 'Example Data Broker Holdings International LLC', 'email': 'privacy@broker.example.com'}
        for law in fdb.LAW_TEXT:
            subject, body = fdb.first_letter(profile, broker, law, 'req-1a2b3c4d')
            link, paste = fdb.mail_link(broker['email'], subject, body)
            self.assertLessEqual(len(link), fdb.MAILTO_LIMIT, law)
            self.assertEqual(paste, 'body=' not in link, law)
            self.assertIn(urllib.parse.quote(subject), link, law)
        link, paste = fdb.mail_link('p@b.example.com', 'Short', 'Short letter.')
        self.assertEqual((paste, 'body=Short%20letter.' in link), (False, True))
        self.person('canada_other')
        fdb.prepare(self.state, 1)
        self.assertIn('too long for some mail apps', Path(fdb.write_send_page(self.state)).read_text(encoding='utf-8'))

    def test_a_broker_that_never_answers_a_reminder_can_be_reported_too(self):
        request = self.sent_request('canada_other')
        request['due_at'] = fdb.now() - 1
        self.assertEqual(len(fdb.chase(self.state)['reminders']), 1)
        self.assertEqual([m['label'] for m in self.state['mail']], ['reminder'])
        self.assertEqual(fdb.chase(self.state)['complaints'], [], 'not straight after the reminder')
        request['reminded'] = fdb.now() - 15 * fdb.DAY
        complaint = fdb.chase(self.state)['complaints'][0]
        self.assertEqual(complaint['why'], 'never answered, even after a reminder')
        self.assertEqual(complaint['regulator'], 'the Office of the Privacy Commissioner of Canada')
        # With no law behind the request there is nobody to report to.
        state = {'profile': None, 'brokers': {}, 'requests': {}}
        fdb.set_profile(state, 'Avery Exampleton', 'avery@example.com', '', '', '', 'other')
        fdb.add_broker(state, 'Example Broker', 'privacy@broker.example.com')
        quiet = fdb.prepare(state)[0]
        fdb.mark_sent(state, [quiet['ref']])
        quiet.update(due_at=fdb.now() - 40 * fdb.DAY, reminded=fdb.now() - 30 * fdb.DAY)
        self.assertEqual(fdb.chase(state)['complaints'], [])

    def test_a_broker_that_wrote_back_is_never_told_it_did_not_answer(self):
        request = self.sent_request('california')
        fdb.read_reply(self.state, request['ref'], 'To process your request, please provide a copy of a government-issued photo ID.')
        request['due_at'] = fdb.now() - 1
        reminder = fdb.chase(self.state)['reminders'][0]
        self.assertNotIn('no answer', reminder['body'], 'they did answer: a broker could wave the reminder away on that')
        self.assertIn('you have not confirmed that it was carried out', reminder['body'])
        request['reminded'] = fdb.now() - 40 * fdb.DAY
        self.assertEqual(fdb.chase(self.state)['complaints'][0]['why'], 'did not carry it out, even after a reminder')

    def test_without_a_connection_the_list_shipped_with_the_tool_is_used(self):
        if not fdb.BUNDLED_LIST.exists():
            self.skipTest('no bundled list yet')
        with mock.patch.object(fdb.urllib.request, 'urlopen', side_effect=OSError('offline')):
            counts = fdb.load_brokers(self.state)
        self.assertEqual(counts['from'], 'the list shipped with this tool')
        self.assertGreater(len(self.state['brokers']), 100)

    def test_an_ai_cannot_send_without_the_persons_app_password(self):
        self.person()
        fdb.prepare(self.state, 1)
        fdb.save(self.state)
        result = fdb.mcp_reply({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'fdb_send', 'arguments': {}}})['result']
        self.assertTrue(result['isError'])
        self.assertIn('only the person can create', result['content'][0]['text'])
        self.assertEqual({r['state'] for r in fdb.load()['requests'].values()}, {'draft'})

    def test_a_link_to_click_is_explained_and_never_followed_or_answered(self):
        request = self.sent_request()
        result = fdb.read_reply(self.state, request['ref'], 'Please click the link below to verify your email address.')
        self.assertEqual(result['kind'], 'click_link')
        self.assertIsNone(result['answer'])
        self.assertIn('never clicks links', result['meaning'])
        self.assertEqual(self.state['requests'][request['ref']]['state'], 'sent', 'the request stays open')

    def test_setup_asks_again_when_someone_says_they_live_everywhere(self):
        answers = iter(['Avery Exampleton', 'avery@example.com', '', '', '', '', 'everywhere', 'the moon', '4'])
        shown = io.StringIO()
        with mock.patch('builtins.input', lambda prompt='': next(answers)), contextlib.redirect_stdout(shown):
            fdb.do_setup(self.state)
        self.assertEqual(self.state['profile']['place'], 'canada_other')
        self.assertEqual(self.state['profile']['name'], 'Avery Exampleton', 'nothing they typed was thrown away')
        self.assertIn('Pick one number from the list', shown.getvalue())
        # A bad name keeps the other answers and asks again.
        answers = iter(['Avery', 'avery@example.com', '', '', '', '', str(list(fdb.PLACES).index('other') + 1), 'Avery Exampleton', '', '', '', '', '', ''])
        with mock.patch('builtins.input', lambda prompt='': next(answers)), contextlib.redirect_stdout(io.StringIO()):
            fdb.do_setup(self.state)
        self.assertEqual((self.state['profile']['name'], self.state['profile']['place']), ('Avery Exampleton', 'other'))

    def test_nothing_ends_in_a_stack_trace(self):
        def run(argv, typed=()):
            answers, shown = iter(typed), io.StringIO()

            def typing(prompt=''):
                try:
                    return next(answers)
                except StopIteration:
                    raise EOFError
            with mock.patch('builtins.input', typing), contextlib.redirect_stdout(shown):
                code = fdb.main(argv)
            return code, shown.getvalue()

        with mock.patch.object(fdb, 'serve_web', lambda port=0, open_browser=True: None):
            self.assertEqual(run([])[0], 0, 'with no command it opens the web page')
        code, shown = run(['setup'], ['Avery Exampleton'])
        self.assertEqual(code, 130)
        self.assertIn('Stopped. Nothing was lost.', shown)
        self.assertEqual(run(['letters'])[0], 1, 'a command before setup explains itself')
        self.assertIn('app password, not your normal one', fdb.explain(fdb.smtplib.SMTPAuthenticationError(535, b'no')))
        self.assertIn('never starts a new email from a Hide My Email address', fdb.explain(fdb.smtplib.SMTPSenderRefused(550, b'5.7.0 From address is not one of your addresses', 'alias@example.com')))

    def test_a_console_that_cannot_print_a_broker_name_does_not_crash(self):
        fdb.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', '', '', '', 'other')
        fdb.add_broker(self.state, 'Caf\u00e9 Data \u2019Broker\u2019', 'privacy@broker.example.com')
        fdb.save(self.state)
        plain = io.TextIOWrapper(io.BytesIO(), encoding='ascii')
        with mock.patch.object(fdb.sys, 'stdout', plain):
            self.assertEqual(fdb.main(['letters']), 0)

    def test_state_survives_a_restart_and_is_one_plain_file(self):
        self.sent_request()
        fdb.save(self.state)
        again = fdb.load()
        self.assertEqual(again, self.state)
        self.assertEqual(fdb.status(again)['by_state'], {'sent, waiting': 1})
        self.assertEqual([p.name for p in Path(self.folder.name).iterdir() if p.is_file()], ['state.json'])

    def test_an_ai_can_run_the_whole_thing_over_mcp(self):
        def rpc(method, params=None, ident=1):
            return fdb.mcp_reply({'jsonrpc': '2.0', 'id': ident, 'method': method, **({'params': params} if params else {})})

        def call(tool, **args):
            result = rpc('tools/call', {'name': tool, 'arguments': args})['result']
            return result['isError'], result['content'][0]['text']

        hello = rpc('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'test', 'version': '0'}})['result']
        self.assertEqual(hello['protocolVersion'], '2025-06-18')
        self.assertEqual(hello['serverInfo']['name'], 'fuck_data_brokers')
        self.assertIsNone(fdb.mcp_reply({'jsonrpc': '2.0', 'method': 'notifications/initialized'}))
        tools = rpc('tools/list')['result']['tools']
        self.assertEqual([t['name'] for t in tools], [t[0] for t in fdb.TOOLS])
        for tool in tools:
            self.assertEqual(tool['inputSchema']['type'], 'object')
        self.assertEqual(rpc('nope')['error']['code'], -32601)
        failed, text = call('fdb_write_letters')
        self.assertTrue(failed)
        self.assertIn('setup', text)
        failed, _ = call('fdb_setup', name='Avery Exampleton', email='avery@example.com', place='canada_other')
        self.assertFalse(failed)
        failed, _ = call('fdb_add_broker', name='Example Broker', email='privacy@broker.example.com')
        self.assertFalse(failed)
        failed, text = call('fdb_write_letters')
        letters = json.loads(text)
        self.assertEqual(letters['written'], 1)
        self.assertTrue(Path(letters['send_page']).exists())
        ref = letters['letters'][0]['ref']
        self.assertEqual(json.loads(call('fdb_mark_sent', refs='all')[1])['marked_sent'], [ref])
        failed, text = call('fdb_read_reply', ref=ref, text='We are unable to process your request.')
        self.assertFalse(failed)
        self.assertEqual(json.loads(text)['kind'], 'refused')
        self.assertEqual(json.loads(call('fdb_status')[1])['requests'], 1)
        self.assertTrue(call('fdb_read_reply', ref='req-nope', text='x')[0])

    def test_a_big_inbox_takes_a_few_searches_from_the_day_asked(self):
        self.person()
        with self.assertRaises(fdb.Oops, msg='with no letter sent there is no first day: the person picks one'):
            fdb.search_start(self.state)
        for i in range(300):
            ref = 'req-%08x' % i
            self.state['brokers']['b%d' % i] = {'name': 'Broker %d' % i, 'email': 'privacy@b%d.example' % i, 'website': ''}
            self.state['requests'][ref] = {'ref': ref, 'broker': 'b%d' % i, 'state': 'sent', 'sent_at': fdb.now() - 30 * fdb.DAY, 'subject': ref}
        self.assertEqual(fdb.search_start(self.state), fdb.now() - 31 * fdb.DAY)
        for bad in ('soon', '2999-01-01'):
            with self.assertRaises(fdb.Oops):
                fdb.search_start(self.state, bad)
        searches = []

        class Mailbox:
            def __init__(self, *a, **k):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *problem):
                return False

            def login(self, user, password):
                pass

            def select(self, folder, readonly=False):
                return 'OK', [b'211127']

            def search(self, charset, *keys):
                searches.append(keys)
                return 'OK', [b'']

        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        self.addCleanup(os.environ.pop, 'FDB_IMAP_HOST', None)
        counts = {}
        fdb.inbox(self.state, 'app-password-for-test', Mailbox, counts, fdb.search_start(self.state, '2026-11-01'))
        self.assertLess(len(searches), 40, '300 letters do not make 300 searches')
        self.assertTrue(all(keys[:2] == ('SINCE', '01-Nov-2026') for keys in searches))
        self.assertEqual((counts['in_inbox'], counts['since']), (211127, '2026-11-01'))

    def test_an_ai_can_read_the_mailbox_over_mcp_only_with_the_persons_app_password(self):
        def call(tool, **args):
            result = fdb.mcp_reply({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': tool, 'arguments': args}})['result']
            return result['isError'], result['content'][0]['text']

        self.assertIn('fdb_check_inbox', [tool[0] for tool in fdb.TOOLS])
        request = self.sent_request('california')
        fdb.save(self.state)
        looked = []

        def fake_inbox(state, password=None, connect=None, counts=None, since=None):
            looked.append(password)
            counts.update(fdb.inbox_counts(), others=[{'from': 'help@x.example', 'subject': 'Ticket', 'date': '', 'broker': '', 'ref': ''}])
            state['read'] = ['<one@example.com>']
            return [{'ref': request['ref'], 'broker': 'Example Broker 1', 'kind': 'wants_id', 'meaning': 'They want ID.', 'answer': {'subject': 'Re: x', 'body': 'No.'}},
                    {'ref': request['ref'], 'broker': 'Example Broker 1', 'kind': 'stranger', 'meaning': 'Someone else wrote.', 'answer': None}]

        with mock.patch.object(fdb, 'inbox', fake_inbox):
            failed, text = call('fdb_check_inbox')
            self.assertTrue(failed, 'without the person\'s app password the mailbox is not touched')
            self.assertIn('FDB_SMTP_PASS', text)
            self.assertEqual(looked, [])
            os.environ['FDB_SMTP_PASS'] = 'app-password-for-test'
            self.addCleanup(os.environ.pop, 'FDB_SMTP_PASS', None)
            failed, text = call('fdb_check_inbox')
        self.assertFalse(failed)
        result = json.loads(text)
        self.assertEqual(looked, [None], 'the password comes from the environment, never from the AI')
        self.assertEqual(result['new_replies'], 2)
        self.assertEqual([item['kind'] for item in result['replies']], ['wants_id', 'stranger'])
        self.assertTrue(Path(result['send_page']).exists(), 'an answer was written, so the send page is offered')
        self.assertIn('not sent', result['next'])
        self.assertEqual(fdb.load()['read'], ['<one@example.com>'], 'what was read is remembered, so nothing is read twice')
        self.assertNotIn('app-password-for-test', json.dumps(fdb.load()))
        with mock.patch.object(fdb, 'routine', lambda state, limit=20, send=False, read=False: {'read': read, 'send': send}):
            self.assertEqual(json.loads(call('fdb_routine', read_inbox='yes')[1]), {'read': True, 'send': False}, 'the routine reads when asked and still never sends')
            self.assertEqual(json.loads(call('fdb_routine')[1]), {'read': False, 'send': False})

    def test_the_bundled_list_if_present_is_real_and_credited(self):
        if not fdb.BUNDLED_LIST.exists():
            self.skipTest('no bundled list yet')
        bundled = json.loads(fdb.BUNDLED_LIST.read_text(encoding='utf-8'))
        self.assertEqual(sorted(bundled['sources']), sorted(source['key'] for source in fdb.SOURCES))
        for source in fdb.SOURCES:
            self.assertIn(source['name'], bundled['credit'])
            self.assertEqual(bundled['sources'][source['key']]['url'], source['url'])
            if not source['url']:
                self.assertRegex(bundled['sources'][source['key']]['captured'], r'^\d{4}-\d\d-\d\d$', 'a hand-refreshed registry says when it was taken')
        self.assertGreater(len(fdb.usable(bundled['brokers'])), 100)
        for key, broker in bundled['brokers'].items():
            self.assertRegex(key, r'^(ca-\d+|or-[a-z]+-\d+|tx-\d+|more-[a-z0-9-]+|app-[a-z0-9-]+)$')
            self.assertEqual(sorted(k for k in broker if k not in ('same_as', 'delete_url', 'export_url', 'only')), ['email', 'name', 'rights_url', 'source', 'website'])
            if 'same_as' in broker:
                self.assertIn(broker['same_as'], bundled['brokers'])
                self.assertNotIn('same_as', bundled['brokers'][broker['same_as']], 'a duplicate points at a real entry, never at another duplicate')

    def test_only_a_registry_whose_website_allows_it_is_fetched_by_the_program(self):
        allowed = [source['key'] for source in fdb.SOURCES if source['url']]
        self.assertEqual(allowed, ['ca'], 'Oregon forbids automated fetching and Texas has no file to fetch; a person downloads those')
        calls = []

        def fetcher(url, known=None):
            calls.append(url)
            return REGISTRY, {}

        with mock.patch.object(fdb, 'MORE_LIST', Path(self.folder.name, 'more.json')):
            fdb.gather(None, fetcher)
        self.assertEqual(calls, [fdb.REGISTRY_URL])

    def gathered(self, texts, old=None, least=1):
        """Build the list from test text: California through the downloader, the others from files as a person would supply them."""
        calls, files = [], {}
        for key, text in texts.items():
            if key != 'ca' and isinstance(text, str):
                file = Path(self.folder.name, key + '.csv')
                file.write_text(text, encoding='utf-8')
                files[key] = str(file)

        def fetcher(url, known=None):
            calls.append((url, known))
            text = texts.get('ca')
            if isinstance(text, Exception):
                raise text
            if text is None:
                return None, known
            return text, {'etag': '"v-ca"', 'last_modified': ''}

        with mock.patch.object(fdb, 'SOURCES', [dict(source, least=least) for source in fdb.SOURCES]), mock.patch.object(fdb, 'MORE_LIST', Path(self.folder.name, 'more.json')):
            data, problems = fdb.gather(old, fetcher, files=files)
        self.calls = calls
        return data, problems

    def test_oregon_and_texas_are_read_and_a_company_listed_twice_is_written_to_once(self):
        found = fdb.read_oregon(OREGON)
        self.assertEqual(sorted(found), ['or-data-00009', 'or-data-00010', 'or-data-00011'])
        self.assertEqual(found['or-data-00009'], {'name': 'Example Broker 7 LLC', 'email': 'optout@broker7.example.com', 'website': 'broker7.example.com',
                                                  'rights_url': 'https://broker7.example.com/dont_sell', 'source': 'oregon registry'})
        self.assertEqual(found['or-data-00011']['email'], '', 'a broker with no email is kept; its form page is its route')
        texas = fdb.read_texas(TEXAS)
        self.assertEqual(sorted(texas), ['tx-20240001', 'tx-20240002'])
        self.assertEqual(texas['tx-20240002'], {'name': 'Texas Only Broker LLC', 'email': 'privacy@texasonly.example.com', 'website': 'www.texasonly.example.com',
                                                'rights_url': 'https://texasonly.example.com/optout', 'source': 'texas registry'})
        for reader in (fdb.read_oregon, fdb.read_texas):
            with self.assertRaises(fdb.Oops):
                reader('Wrong,Columns\n1,2\n')
        self.assertEqual(fdb.name_key('Example Broker 7, Inc. d/b/a Seven'), fdb.name_key('EXAMPLE BROKER 7 LLC'))
        self.assertNotEqual(fdb.name_key('Example Broker 7'), fdb.name_key('Example Broker 70'))
        data, problems = self.gathered({'ca': REGISTRY, 'or': OREGON, 'tx': TEXAS})
        self.assertEqual(problems, [])
        self.assertEqual(data['brokers']['or-data-00009']['same_as'], 'ca-7', 'California listed it first')
        self.assertEqual(data['brokers']['tx-20240001']['same_as'], 'or-data-00010', 'Oregon listed it before Texas')
        self.assertNotIn('same_as', data['brokers']['ca-7'])
        self.assertEqual(len(fdb.usable(data['brokers'])), 33, '30 from California, 2 only Oregon has, 1 only Texas has')
        # An address known to be dead gives way to the one another registry lists for the same company, or to none.
        twice = {'ca-1': {'name': 'Twice Listed LLC', 'email': 'gone@dead.example.com', 'website': 'https://twice.example.com'},
                 'or-1': {'name': 'Twice Listed', 'email': 'privacy@twice.example.com', 'website': 'https://twice.example.com', 'same_as': 'ca-1'},
                 'ca-2': {'name': 'Once Listed LLC', 'email': 'Gone@Other.example.com', 'website': 'https://once.example.com'}}
        self.assertEqual([b['email'] for b in fdb.usable(twice).values()], ['gone@dead.example.com', 'Gone@Other.example.com'], 'nothing changes while no address is marked dead')
        fdb.MORE_LIST = Path(self.folder.name, 'dead.json')
        fdb.MORE_LIST.write_text(json.dumps({'dead': {'gone@dead.example.com': 'no mail records', 'gone@other.example.com': 'no mail records'}}), encoding='utf-8')
        self.assertEqual({k: b['email'] for k, b in fdb.usable(twice).items()}, {'ca-1': 'privacy@twice.example.com', 'ca-2': ''})
        # A registrant that has closed, or that its own pages show is no broker, is written to by nobody.
        fdb.MORE_LIST.write_text(json.dumps({'left_out': {'ca-2': {'name': 'Once Listed LLC', 'checked': '2026-11-29', 'why': 'closed'}}}), encoding='utf-8')
        self.assertEqual(list(fdb.usable(twice)), ['ca-1'])
        shipped = json.loads(self.more.read_text(encoding='utf-8'))
        self.assertTrue(shipped['left_out'] and all(entry.get('name') and entry.get('checked') and len(entry.get('why', '')) > 20 for entry in shipped['left_out'].values()), 'every registrant left out says when it was read and why')
        self.assertRegex(data['sources']['or']['captured'], r'^\d{4}-\d\d-\d\d$')

    def test_everything_waiting_goes_to_the_address_the_list_has_when_it_goes(self):
        """Issue 35: 5x5's registered address stopped taking mail. Once it is marked dead, nothing more goes there."""
        fdb.set_profile(self.state, 'Avery Exampleton', 'avery@example.org', '', '', '', 'other')
        two = {'ca-1': {'name': 'One Listed LLC', 'email': 'gone@one.example.com'}, 'or-1': {'name': 'One', 'email': 'privacy@one.example.com', 'same_as': 'ca-1'},
               'ca-2': {'name': 'Two Listed LLC', 'email': 'gone@two.example.com'}, 'or-2': {'name': 'Two', 'email': 'privacy@two.example.com', 'same_as': 'ca-2'}}
        fdb.take(self.state, fdb.usable(two))
        first = fdb.prepare(self.state, 2)[0]
        fdb.mark_sent(self.state, [first['ref']])
        first['due_at'] = 1
        fdb.chase(self.state)  # a reminder waits, written while the old address was the only one known
        fdb.MORE_LIST = Path(self.folder.name, 'dead.json')
        fdb.MORE_LIST.write_text(json.dumps({'dead': {'gone@one.example.com': 'no mail records', 'gone@two.example.com': 'no mail records'}}), encoding='utf-8')
        fdb.take(self.state, fdb.usable(two))
        self.assertEqual(sorted((i['label'], i['to']) for i in fdb.unsent(self.state)), [('reminder', 'privacy@one.example.com'), ('request', 'privacy@two.example.com')])

    def test_an_address_found_on_the_company_s_pages_fills_a_gap_and_a_typo_does_not_split_a_company(self):
        fixes = {'dead': {'privacy@brandnew.example.com': 'answers that it is not read for privacy requests'},
                 'found': {'or-data-00011': {'email': 'Privacy@FormOnly.example.com', 'rights_url': 'formonly.example.com/privacy', 'why': 'its own page'},
                           'ca-1': {'email': 'other@broker1.example.com', 'why': 'California already gives one that works'},
                           'or-data-00010': {'email': 'privacy@brandnew.example.com', 'why': 'dead, so never used'}},
                 'same': {'or-data-00010': {'as': 'ca-3', 'why': 'a typo in the name'}, 'tx-20240002': {'as': 'nobody', 'why': 'no such entry'}}}
        Path(self.folder.name, 'more.json').write_text(json.dumps(fixes), encoding='utf-8')
        data, problems = self.gathered({'ca': REGISTRY, 'or': OREGON, 'tx': TEXAS})
        self.assertEqual(problems, [])
        brokers = data['brokers']
        self.assertEqual(brokers['or-data-00010']['same_as'], 'ca-3', '"same" joins two entries the names keep apart')
        self.assertEqual(brokers['tx-20240001']['same_as'], 'ca-3', 'a later entry with the same name points at the company, never at another duplicate')
        self.assertNotIn('same_as', brokers['tx-20240002'], 'a "same" naming no entry is ignored')
        with mock.patch.object(fdb, 'MORE_LIST', Path(self.folder.name, 'more.json')):
            ready = fdb.usable(brokers)
        self.assertEqual((ready['or-data-00011']['email'], ready['or-data-00011']['rights_url']), ('privacy@formonly.example.com', 'https://formonly.example.com/privacy'))
        self.assertEqual(ready['ca-1']['email'], 'privacy@broker1.example.com', 'a registry address that works always wins')
        self.assertNotIn('or-data-00010', ready)
        # The shipped corrections name real entries and say why.
        shipped, bundled = json.loads(self.more.read_text(encoding='utf-8')), json.loads(fdb.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']
        for group in ('found', 'same'):
            for key, fix in shipped.get(group, {}).items():
                self.assertIn(key, bundled, group + ' names a registry entry')
                self.assertEqual(fix['name'], bundled[key]['name'], key)
                self.assertRegex(fix['checked'], r'^\d{4}-\d\d-\d\d$', key)
                self.assertTrue(fix['why'], key)
        for key, fix in shipped.get('found', {}).items():
            self.assertEqual(fdb.clean_email(fix['email']), fix['email'], key)
        for key, fix in shipped.get('same', {}).items():
            self.assertIn(fix['as'], bundled, key)

    def test_a_registry_that_is_down_or_nearly_empty_keeps_the_brokers_it_had(self):
        good, _ = self.gathered({'ca': REGISTRY, 'or': OREGON, 'tx': TEXAS})
        down, problems = self.gathered({'ca': OSError('connection refused')}, good)
        self.assertEqual(len(problems), 1)
        self.assertIn('California', problems[0])
        self.assertEqual(down['brokers'], good['brokers'], 'nothing was lost')
        one = '\n'.join(REGISTRY.split('\n')[:2]) + '\n1,Only One,,https://one.example.com,p@one.example.com,US,https://one.example.com/p\n'  # the header spans two lines
        shrunk, problems = self.gathered({'ca': one}, good, least=3)
        self.assertIn('only 1 brokers', problems[0])
        self.assertEqual(shrunk['brokers'], good['brokers'], 'a registry that suddenly lists one broker is not believed')
        # A hand-supplied file that is nearly empty is not believed either.
        thin, problems = self.gathered({'ca': REGISTRY, 'or': OREGON.split('\n')[0] + '\n'}, good, least=2)
        self.assertIn('Oregon', problems[0])
        self.assertEqual(thin['brokers'], good['brokers'])
        # An unchanged registry is not downloaded again, and its brokers stay. The others are left as they were.
        same, problems = self.gathered({'ca': None}, good)
        self.assertEqual((problems, same['brokers']), ([], good['brokers']))
        self.assertEqual([known['etag'] for _, known in self.calls], ['"v-ca"'], 'the request says what we already have')
        self.assertEqual(same['sources']['or']['captured'], good['sources']['or']['captured'])

    def test_the_list_file_reports_exactly_which_brokers_are_new_or_gone(self):
        target, oregon = Path(self.folder.name, 'list.json'), Path(self.folder.name, 'oregon.csv')
        oregon.write_text(OREGON, encoding='utf-8')
        with mock.patch.object(fdb, 'fetch', lambda url, known=None: (REGISTRY, {'etag': '', 'last_modified': ''})), \
                mock.patch.object(fdb, 'SOURCES', [dict(source, least=1) for source in fdb.SOURCES]), mock.patch.object(fdb, 'MORE_LIST', Path(self.folder.name, 'more.json')):
            first = fdb.write_list(target, {'or': str(oregon)})
            self.assertEqual((first['brokers'], len(first['new']), first['gone'], first['listed_twice']), (32, 32, [], 1))
            before = target.read_bytes()
            second = fdb.write_list(target)
            self.assertEqual((second['new'], second['gone'], second['line']), ([], [], 'Broker list: 32 brokers'))
            self.assertEqual(target.read_bytes(), before, 'an unchanged registry leaves the file byte for byte the same')
            oregon.write_text(OREGON.replace('"DATA-00010","Brand New Broker LLC"', '"DATA-00012","Newest Broker Inc"'), encoding='utf-8')
            third = fdb.write_list(target, {'or': str(oregon)})
            self.assertEqual((third['new'], third['gone'], third['line']), (['Newest Broker Inc'], ['Brand New Broker LLC'], 'Broker list: 32 brokers, 1 new, 1 gone'))
        self.assertNotIn(b'\r\n', target.read_bytes())
        with contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(fdb.main(['update-list', str(target), '--from', 'zz=nope.csv']), 1)
        self.assertIn('one of: ca, or, tx', shown.getvalue())

    def test_a_reported_broker_needs_a_name_a_way_to_reach_it_and_evidence(self):
        more = Path(self.folder.name, 'more.json')
        more.write_text(json.dumps({'brokers': [
            {'name': 'Reported Broker Ltd', 'email': 'privacy@reported.example.com', 'website': 'reported.example.com', 'evidence': 'https://news.example.org/reported-sells-data'},
            {'name': 'No Evidence Inc', 'email': 'privacy@noevidence.example.com'},
            {'name': 'No Contact Inc', 'evidence': 'https://news.example.org/x'},
            {'name': 'Example Broker 7', 'email': 'privacy@other.example.com', 'evidence': 'https://news.example.org/y'},
        ]}), encoding='utf-8')
        with mock.patch.object(fdb, 'MORE_LIST', more):
            self.assertEqual(sorted(fdb.read_more()), ['more-example-broker-7', 'more-reported-broker'])
            with mock.patch.object(fdb, 'SOURCES', [dict(source, least=1) for source in fdb.SOURCES]):
                data, _ = fdb.gather(None, lambda url, known=None: (REGISTRY, {}))
        self.assertEqual(data['brokers']['more-reported-broker']['source'], 'reported, with evidence')
        self.assertEqual(data['brokers']['more-example-broker-7']['same_as'], 'ca-7', 'a report never overrides an official registry')


    def test_you_choose_who_gets_a_letter(self):
        self.person()
        found = fdb.find_brokers(self.state, 'broker 1')
        self.assertEqual(found['matching'], 11, 'Example Broker 1 and 10 to 19')
        self.assertEqual({b['status'] for b in found['brokers']}, {'not asked yet'})
        self.assertEqual(fdb.find_brokers(self.state)['matching'], 30)
        only = fdb.prepare(self.state, 100, 'BROKER 2')
        self.assertEqual(len(only), 11, 'only names containing the text, whatever the case')
        self.assertTrue(all('Example Broker 2' in self.state['brokers'][r['broker']]['name'] for r in only))
        # Skipping leaves brokers out for good and throws away an unsent letter for them.
        skipped = fdb.skip_brokers(self.state, 'broker 2')
        self.assertEqual(len(skipped['brokers']), 11)
        self.assertEqual(len(self.state['requests']), 0, 'the unsent letters are gone')
        rest = fdb.prepare(self.state, 100)
        self.assertEqual(len(rest), 19)
        self.assertFalse(any('Example Broker 2' in self.state['brokers'][r['broker']]['name'] for r in rest))
        self.assertEqual(fdb.find_brokers(self.state, 'broker 20')['brokers'][0]['status'], 'skipped by you')
        # A letter already sent is never thrown away by skipping.
        fdb.mark_sent(self.state, [rest[0]['ref']])
        fdb.skip_brokers(self.state, self.state['brokers'][rest[0]['broker']]['name'])
        self.assertIn(rest[0]['ref'], self.state['requests'])
        fdb.skip_brokers(self.state, 'broker 2', undo=True)
        self.assertEqual(len(fdb.prepare(self.state, 100)), 11, 'put back, they get letters again')
        with self.assertRaises(fdb.Oops):
            fdb.skip_brokers(self.state, '  ')

    def test_a_form_that_demands_id_is_not_the_end_of_the_request(self):
        # 1. They already had the request by email and sent you to a form that wants ID: the demand is answered.
        request = self.sent_request('california')
        fdb.read_reply(self.state, request['ref'], 'Please submit your request through our privacy portal.')
        self.assertEqual(request['state'], 'form')
        result = fdb.form_demands_id(self.state, request['ref'])
        self.assertEqual(result['kind'], 'wants_id')
        self.assertIn('I do not agree to send one', result['answer']['body'])
        self.assertEqual(request['state'], 'answered')
        self.assertEqual([m['label'] for m in self.state['mail']], ['answer-wants_id'])
        # 2. A broker that also has an email address, and whose form was never submitted: the letter goes by email and says why.
        self.state['brokers']['me-both'] = {'name': 'Both Ways Broker', 'email': 'privacy@both.example.com', 'website': 'both.example.com', 'rights_url': 'both.example.com/privacy', 'source': 'added by you'}
        ref = fdb.new_ref()
        self.state['requests'][ref] = {'ref': ref, 'broker': 'me-both', 'law': 'ccpa', 'state': 'draft', 'via': 'form', 'subject': 'x', 'body': 'x', 'sent_at': 0, 'due_at': 0, 'answers': []}
        result = fdb.form_demands_id(self.state, ref)
        moved = self.state['requests'][ref]
        self.assertEqual((moved['state'], 'via' in moved), ('draft', False))
        self.assertIn('will not accept this request without a government identity document', moved['body'])
        self.assertIn('1798.105', moved['body'])
        self.assertIn(ref, [item['ref'] for item in fdb.unsent(self.state)], 'it is on the send page now')
        self.assertIn('send page', result['meaning'])
        # 3. No email anywhere and the only form wants ID: that is a refusal, and the regulator is next.
        self.state['brokers']['me-wall'] = {'name': 'Form Only Broker', 'email': '', 'website': 'wall.example.com', 'rights_url': '', 'source': 'added by you'}
        wall = fdb.prepare_forms(self.state, 5)[0]
        result = fdb.form_demands_id(self.state, wall['ref'])
        self.assertEqual(wall['state'], 'id_wall')
        self.assertIn('Complain to the California Privacy Protection Agency', result['meaning'])
        complaints = [c for c in fdb.chase(self.state)['complaints'] if c['ref'] == wall['ref']]
        self.assertEqual(complaints[0]['why'], 'takes requests only through a form that demands an identity document')
        self.assertIn('screenshot of the form', complaints[0]['include'])
        self.assertIn('their only form demands ID', fdb.status(self.state)['by_state'])
        # A request that is not on a form cannot be marked this way.
        other = fdb.prepare(self.state, 1)[0]
        with self.assertRaises(fdb.Oops):
            fdb.form_demands_id(self.state, other['ref'])
        with self.assertRaises(fdb.Oops):
            fdb.form_demands_id(self.state, 'req-nope')

    def test_the_new_choices_work_from_the_command_line_and_for_an_ai(self):
        self.person()
        fdb.save(self.state)
        with contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(fdb.main(['find', 'broker 7']), 0)
            self.assertEqual(fdb.main(['skip', 'broker 7']), 0)
            self.assertEqual(fdb.main(['letters', '--limit', '50', '--match', 'broker']), 0)
            self.assertEqual(fdb.main(['skip', 'broker 7', '--undo']), 0)
        text = shown.getvalue()
        self.assertIn('Example Broker 7  <privacy@broker7.example.com>  not asked yet', text)
        self.assertIn('Skipping 1 brokers: Example Broker 7', text)
        self.assertIn('Wrote 29 letters', text)
        self.assertIn('your name, your email address and your city', text)
        result = fdb.mcp_reply({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'fdb_find_brokers', 'arguments': {'text': 'broker 7'}}})['result']
        self.assertFalse(result['isError'])
        self.assertEqual(json.loads(result['content'][0]['text'])['brokers'][0]['status'], 'not asked yet')
        result = fdb.mcp_reply({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'fdb_form_demands_id', 'arguments': {'ref': 'req-nope'}}})['result']
        self.assertTrue(result['isError'])

    def test_brazil_gets_its_own_law_and_no_deadline_is_claimed_that_the_law_does_not_set(self):
        self.assertEqual(fdb.PLACES['brazil'], ('Brazil', 'lgpd'))
        self.assertEqual(list(fdb.PLACES)[-1], 'other', 'the catch-all stays last')
        request = self.sent_request('brazil')
        for words in ('item IV', 'item VI', 'item IX', 'item VII', 'paragraph 2 of Article 18'):
            self.assertIn(words, request['body'])
        self.assertNotRegex(request['body'], r'within \d+ days|fifteen days|15 days', 'the law fixes no time for deletion, so the letter claims none')
        fdb.read_reply(self.state, request['ref'], 'Your request has been denied.')
        notice = fdb.read_reply(self.state, request['ref'], 'Your request has been denied.')['answer']
        self.assertIn('Autoridade Nacional de Proteção de Dados (ANPD)', notice['body'])
        self.assertIn('gov.br/anpd', fdb.REGULATOR['lgpd'][1])
        self.assertIn('edpb.europa.eu', fdb.REGULATOR['gdpr'][1])

    def test_australia_quotes_the_rights_it_has_and_claims_no_right_to_erasure_it_lacks(self):
        self.assertEqual(fdb.PLACES['australia'], ('Australia', 'au_privacy'))
        self.assertEqual(list(fdb.PLACES)[-1], 'other', 'the catch-all stays last')
        request = self.sent_request('australia')
        for words in ('Privacy Act 1988 (Cth)', 'APP 7.7', 'free of charge', 'source of my personal information', 'section 6D(4)', 'APP 11.2', 'section 5B'):
            self.assertIn(words, request['body'])
        self.assertNotRegex(request['body'].lower(), r'right to (erasure|be forgotten|deletion)', 'Australian law gives no general right to erasure, so the letter claims none')
        self.assertEqual(fdb.DEADLINE_DAYS['au_privacy'], 30)
        fdb.read_reply(self.state, request['ref'], 'Your request has been denied.')
        notice = fdb.read_reply(self.state, request['ref'], 'Your request has been denied.')['answer']
        self.assertIn('Office of the Australian Information Commissioner (OAIC)', notice['body'])
        self.assertIn('oaic.gov.au/privacy/privacy-complaints', fdb.REGULATOR['au_privacy'][1])
        fdb.set_profile(self.state, 'Sample Person', 'sample@example.com', 'Town', '', '', 'australia')
        steps = fdb.more(self.state)
        self.assertTrue(any('donotcall.gov.au' in step for step in steps) and any('idcare.org' in step for step in steps))
        self.assertTrue(all('National Do Not Call Registry' not in step and 'FTC' not in step for step in steps), 'no US advice for Australians')

    def test_switzerland_and_mexico_quote_their_own_law_and_the_eea_shares_the_gdpr(self):
        self.assertEqual((fdb.PLACES['switzerland'], fdb.PLACES['mexico']), (('Switzerland', 'fadp'), ('Mexico', 'lfpdppp')))
        self.assertEqual(list(fdb.PLACES)[-1], 'other', 'the catch-all stays last')
        self.assertTrue(all(country in fdb.PLACES['eu'][0] for country in ('Norway', 'Iceland', 'Liechtenstein')), 'the GDPR applies in the whole EEA')
        swiss = self.sent_request('switzerland')
        for words in ('Federal Act on Data Protection', 'Article 30 paragraph 2 letter b', 'Article 32 paragraph 2', 'Article 25 paragraph 6', 'within 30 days', 'Article 3'):
            self.assertIn(words, swiss['body'])
        self.assertNotIn('General Data Protection Regulation', swiss['body'], 'Swiss law is the FADP, not the GDPR')
        self.assertIn('edoeb.admin.ch/en/report-form-data-subjects', fdb.REGULATOR['fadp'][1])
        mexico = self.sent_request('mexico')
        for words in ('Article 24', 'Article 7', 'twenty business days', 'fifteen business days', 'Article 34', 'Article 28'):
            self.assertIn(words, mexico['body'])
        self.assertNotRegex(mexico['body'], r'\b(20|twenty|15|fifteen) days', 'the law counts business days (Article 2), so the letter never says plain days')
        self.assertNotRegex(mexico['body'].lower(), r'attach|enclos|copy of my (id|passport)', 'the letter offers no identity document; the company has to ask')
        self.assertNotIn('INAI', mexico['body'], 'the 2025 law gave the INAI\'s role to the Secretaría')
        self.assertNotIn('General Data Protection Regulation', mexico['body'])
        fdb.read_reply(self.state, mexico['ref'], 'Your request has been denied.')
        notice = fdb.read_reply(self.state, mexico['ref'], 'Your request has been denied.')['answer']
        self.assertIn('Secretaría Anticorrupción y Buen Gobierno', notice['body'])
        self.assertEqual((fdb.DEADLINE_DAYS['fadp'], fdb.DEADLINE_DAYS['lfpdppp']), (30, 30))

    def test_south_africa_and_japan_quote_the_rights_they_have_and_no_deadline_their_law_does_not_set(self):
        self.assertEqual((fdb.PLACES['south_africa'], fdb.PLACES['japan']), (('South Africa', 'popia'), ('Japan', 'appi')))
        self.assertEqual(list(fdb.PLACES)[-1], 'other', 'the catch-all stays last')
        south_africa = self.sent_request('south_africa')
        for words in ('Protection of Personal Information Act, 2013', 'section 11(3)(b)', 'section 11(4)', 'section 11(2)(b)', 'section 24(1)', 'as soon as reasonably practicable'):
            self.assertIn(words, south_africa['body'])
        japan = self.sent_request('japan')
        for words in ('Act No. 57 of 2003', 'Article 27, paragraph (2)', 'Article 35, paragraph (5)', 'without delay', 'Article 37'):
            self.assertIn(words, japan['body'])
        for body in (south_africa['body'], japan['body']):
            self.assertNotRegex(body, r'within (one month|\d+ days)', 'neither law fixes a number of days, so neither letter claims one')
            self.assertNotIn('General Data Protection Regulation', body)
        self.assertIn('eservices.inforegulator.org.za', fdb.REGULATOR['popia'][1])
        self.assertIn('two weeks', fdb.REGULATOR['appi'][1], 'Article 39: a court case can start two weeks after the request arrives')

    def test_a_californian_is_told_about_the_states_own_service(self):
        answers = iter(['Avery Exampleton', 'avery@example.com', '', '', '', '', '1'])
        with mock.patch('builtins.input', lambda prompt='': next(answers)), contextlib.redirect_stdout(io.StringIO()) as shown:
            fdb.do_setup(self.state)
        self.assertIn('https://privacy.ca.gov/drop/', shown.getvalue())
        self.assertIn('every 45 days', shown.getvalue())
        answers = iter(['Avery Exampleton', 'avery@example.com', 'avery.other@example.com', '', '', '', '6'])
        with mock.patch('builtins.input', lambda prompt='': next(answers)), contextlib.redirect_stdout(io.StringIO()) as shown:
            fdb.do_setup(self.state)
        self.assertNotIn('DROP', shown.getvalue())
        self.assertEqual(self.state['profile']['email2'], 'avery.other@example.com')
        self.assertIn('both email addresses', shown.getvalue())
        fdb.save(self.state)
        result = fdb.mcp_reply({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'fdb_setup', 'arguments': {'name': 'Avery Exampleton', 'email': 'avery@example.com', 'place': 'california'}}})['result']
        self.assertIn('privacy.ca.gov/drop', result['content'][0]['text'])

    def test_one_command_does_the_whole_routine_and_can_run_again_and_again(self):
        self.person('california')
        fdb.save(self.state)
        offline = mock.patch.object(fdb.urllib.request, 'urlopen', side_effect=OSError('offline'))
        with offline, mock.patch.object(fdb, 'BUNDLED_LIST', Path(self.folder.name, 'none.json')):
            first = fdb.routine(self.state, 5)
            self.assertEqual((first['letters_written'], first['waiting_to_send'], first['sent']), (5, 5, []))
            self.assertIn('not refreshed', first['notes'][0], 'a list that cannot be refreshed does not stop the run')
            self.assertTrue(Path(first['send_page']).exists() and Path(first['forms_page']).exists())
            again = fdb.routine(self.state, 5)
            self.assertEqual(again['letters_written'], 5, 'the next five brokers, never the same ones')
            self.assertEqual(len({r['broker'] for r in self.state['requests'].values()}), 10)
            # A late broker gets its reminder on the next run, once.
            ref = next(iter(self.state['requests']))
            fdb.mark_sent(self.state, [ref])
            self.state['requests'][ref]['due_at'] = fdb.now() - 1
            self.assertEqual(fdb.routine(self.state, 0)['reminders_written'], 1)
            self.assertEqual(fdb.routine(self.state, 0)['reminders_written'], 0)
            # Asked to send with no password set: nothing goes out, and it says why.
            quiet = fdb.routine(self.state, 0, send=True)
            self.assertEqual(quiet['sent'], [])
            self.assertIn('Nothing was sent', quiet['notes'][-1])
            # With the password set, it sends and records.
            fdb.set_profile(self.state, 'Avery Exampleton', 'avery@gmail.com', 'Sampleville', 'CA', 'USA', 'california')
            seen, server, no_wait = self.mail_server()
            with server, no_wait, mock.patch.dict(os.environ, {'FDB_SMTP_PASS': 'app-password-for-test'}):
                sent = fdb.routine(self.state, 0, send=True)
            self.assertEqual(len(sent['sent']), len(seen['messages']))
            self.assertGreater(len(seen['messages']), 0)
            self.assertEqual(sent['waiting_to_send'], 0)
            fdb.save(self.state)
            with contextlib.redirect_stdout(io.StringIO()) as shown:
                self.assertEqual(fdb.main(['auto', '--limit', '2']), 0)
        self.assertIn('Letters written:         2', shown.getvalue())
        with contextlib.redirect_stdout(io.StringIO()) as shown:
            os.environ['FDB_HOME'] = tempfile.mkdtemp(dir=self.folder.name)
            self.assertEqual(fdb.main(['auto']), 1, 'before setup it explains itself')
        self.assertIn('setup', shown.getvalue())

    def repository_files(self):
        root = Path(fdb.__file__).resolve().parent
        try:
            listed = subprocess.run(['git', 'ls-files'], cwd=root, capture_output=True, text=True, timeout=30)
            names = [name for name in listed.stdout.splitlines() if name] if listed.returncode == 0 else []
        except (OSError, subprocess.SubprocessError):
            names = []
        if not names:  # not a git checkout: look at everything that is not obviously local
            names = [str(p.relative_to(root)).replace(os.sep, '/') for p in root.rglob('*') if p.is_file() and '.git/' not in str(p).replace(os.sep, '/') + '/' and '__pycache__' not in p.parts]
        return root, names

    def test_the_mail_account_comes_from_a_provider_and_can_be_changed(self):
        self.person()
        mail = fdb.set_mail(self.state, 'yahoo')
        self.assertEqual((mail['smtp_host'], mail['smtp_port'], mail['imap_host'], mail['imap_port'], mail['user']), ('smtp.mail.yahoo.com', 465, 'imap.mail.yahoo.com', 993, 'avery@example.com'))
        mail = fdb.set_mail(self.state, 'custom', 'login-name', 'smtp.example.com', '2525', '', '')
        self.assertEqual((fdb.smtp_host(self.state['profile']), fdb.smtp_port(self.state['profile']), fdb.login_of(self.state['profile'])), ('smtp.example.com', 2525, 'login-name'))
        self.assertEqual(fdb.imap_host(self.state['profile']), 'imap.example.com', 'with no reading server given, the sending server\'s twin is tried')
        for bad in [('mars',), ('custom', '', '', ''), ('gmail', '', '', '99999'), ('gmail', '', 'not a host!'), ('gmail', 'has space')]:
            with self.assertRaises(fdb.Oops, msg=str(bad)):
                fdb.set_mail(self.state, *bad)
        with mock.patch.dict(os.environ, {'FDB_SMTP_HOST': 'smtp.override.example', 'FDB_SMTP_USER': 'someone-else'}):
            self.assertEqual((fdb.smtp_host(self.state['profile']), fdb.smtp_port(self.state['profile']), fdb.login_of(self.state['profile'])), ('smtp.override.example', 587, 'someone-else'))
        fdb.set_mail(self.state, 'fastmail')
        fdb.prepare(self.state, 1)
        seen, server, no_wait = self.mail_server()
        with server, no_wait:
            fdb.send_all(self.state, 20, 'app-password-for-test')
        self.assertEqual(seen['host'], ('smtp.fastmail.com', 465))
        self.assertIsInstance(seen['ssl'], ssl.SSLContext, 'port 465 is encrypted from the first byte')
        self.assertIsNone(seen['tls'])
        self.assertEqual(seen['ssl'].verify_mode, ssl.CERT_REQUIRED)
        # A profile from the version that had a separate Apple Account setting is carried over.
        self.state['profile'].pop('mail')
        self.state['profile']['apple_id'] = 'avery@avery-exampleton.example'
        fdb.save(self.state)
        again = fdb.load()['profile']
        self.assertNotIn('apple_id', again)
        self.assertEqual((fdb.smtp_host(again), fdb.login_of(again), fdb.imap_host(again)), ('smtp.mail.me.com', 'avery@avery-exampleton.example', 'imap.mail.me.com'))

    def test_the_password_goes_to_the_keychain_on_its_input_never_on_its_command_line(self):
        calls, saved = [], {}

        def run(argv, input=None, **options):
            calls.append((argv, input))
            if argv[1] == '-i':
                saved['line'] = input
            found = argv[1] == 'find-generic-password' and 'line' in saved
            return subprocess.CompletedProcess(argv, 0 if found else 44, stdout='pa"ss word\n' if found else '', stderr='')

        with mock.patch.object(fdb, 'keychain_ready', lambda: True), mock.patch.object(fdb.subprocess, 'run', run):
            self.assertEqual(fdb.keychain_get('avery@example.com'), '')
            self.assertTrue(fdb.keychain_set('avery@example.com', 'pa"ss word'))
            self.assertEqual(fdb.mail_password({'email': 'avery@example.com'}), 'pa"ss word')
            self.assertEqual(fdb.mail_password({'email': 'avery@example.com'}, 'typed'), 'typed')
            with mock.patch.dict(os.environ, {'FDB_SMTP_PASS': 'from-env'}):
                self.assertEqual(fdb.mail_password({'email': 'avery@example.com'}), 'from-env')
            fdb.keychain_forget('avery@example.com')
        self.assertTrue(all('pa"ss word' not in ' '.join(argv) for argv, _ in calls), 'never visible in the list of running programs')
        self.assertIn('-w "pa\\"ss word"', saved['line'])
        self.assertEqual(calls[-1][0][1], 'delete-generic-password')
        self.assertEqual(fdb.keychain_get('avery@example.com'), '', 'switched off, it does nothing')

    def test_whoever_wrote_back_is_picked_from_a_list_and_one_email_is_marked_at_a_time(self):
        request = self.sent_request()
        fdb.prepare(self.state, 1)
        picks = fdb.awaiting_reply(self.state)
        self.assertEqual([item['ref'] for item in picks], [request['ref']], 'only letters that went out can be answered')
        self.assertEqual(picks[0]['broker'], 'Example Broker 1')
        fdb.read_reply(self.state, request['ref'], 'We are unable to process your request.')
        self.state['requests'][request['ref']]['due_at'] = fdb.now() - 1
        fdb.chase(self.state)
        keys = [fdb.item_key(item) for item in fdb.unsent(self.state) if item['ref'] == request['ref']]
        self.assertEqual(len(keys), 2, 'an answer and a reminder')
        fdb.sent_one(self.state, keys[0])
        self.assertEqual([fdb.item_key(item) for item in fdb.unsent(self.state) if item['ref'] == request['ref']], keys[1:], 'the other one still waits')
        with self.assertRaises(fdb.Oops):
            fdb.sent_one(self.state, keys[0])
        draft = next(item for item in fdb.unsent(self.state) if item['label'] == 'request')
        fdb.sent_one(self.state, fdb.item_key(draft))
        self.assertEqual(self.state['requests'][draft['ref']]['state'], 'sent')
        self.assertEqual([r['broker'] for r in fdb.requests_table(self.state)], ['Example Broker 1', 'Example Broker 10'])
        with mock.patch('builtins.input', lambda prompt='': '1'), contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(fdb.pick_request(self.state), fdb.awaiting_reply(self.state)[0]['ref'])
        self.assertIn('Which broker wrote back?', shown.getvalue())

    def test_the_web_page_answers_only_its_own_browser_and_runs_the_whole_flow(self):
        server, web = fdb.make_web_server(0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        host = '127.0.0.1:' + str(web.port)

        def ask(method, path, form=None, cookie=True, headers=None):
            connection = http.client.HTTPConnection('127.0.0.1', web.port, timeout=10)
            body = urllib.parse.urlencode(dict({'csrf': web.csrf}, **form), doseq=True) if form is not None else None
            sent = {'Host': host, **({'Origin': 'http://' + host} if method == 'POST' else {}), **({'Cookie': 'fdb_' + str(web.port) + '=' + web.token} if cookie else {}), **({'Content-Type': 'application/x-www-form-urlencoded'} if body else {}), **(headers or {})}
            connection.request(method, path, body, sent)
            answer = connection.getresponse()
            out = (answer.status, answer.getheader('Location') or '', answer.read().decode('utf-8'), answer.getheader('Set-Cookie') or '')
            connection.close()
            return out

        self.assertEqual(ask('GET', '/you', cookie=False)[0], 403, 'no key, no page')
        self.assertEqual(ask('GET', '/you', headers={'Host': 'evil.example:' + str(web.port)})[0], 403, 'a renamed address is refused')
        opened = ask('GET', '/?t=' + web.token, cookie=False)
        self.assertEqual(opened[0], 303)
        self.assertIn('HttpOnly', opened[3])
        self.assertIn('SameSite=Strict', opened[3])
        self.assertEqual(ask('POST', '/do/profile', {'name': 'Avery Exampleton'}, headers={'Origin': 'null'})[0], 403, 'a page with no origin, such as a sandboxed frame, is refused')
        self.assertEqual(ask('GET', '/')[1], '/you', 'a first visit starts with who you are')
        self.assertEqual(ask('POST', '/do/profile', {'csrf': 'wrong', 'name': 'Avery Exampleton'})[0], 403, 'a button pressed by another website does nothing')
        self.assertEqual(ask('POST', '/do/profile', {'name': 'Avery Exampleton'}, headers={'Origin': 'https://evil.example'})[0], 403)
        self.assertIsNone(fdb.load()['profile'])
        done = ask('POST', '/do/profile', {'name': 'Avery Exampleton', 'email': 'avery@gmail.com', 'email2': '', 'city': 'Sampleville', 'region': 'CA', 'country': 'USA', 'place': 'california'})
        self.assertEqual(done[:2], (303, '/you'))
        self.assertEqual(fdb.load()['profile']['name'], 'Avery Exampleton')
        page = ask('GET', '/you')[2]
        self.assertIn('Saved.', page)
        self.assertIn('privacy.ca.gov/drop', page)
        self.assertIn('<option value="gmail" selected>', page, 'the provider is guessed from the address')
        self.assertNotIn('Saved.', ask('GET', '/you')[2], 'a message is shown once')
        state = fdb.load()
        fdb.import_registry(state, REGISTRY)
        fdb.prepare(state, 1)
        fdb.save(state)
        page = ask('GET', '/send')[2]
        self.assertIn('none is saved', page, 'with no app password the page says why it cannot send, instead of a dead button')
        self.assertNotIn(' disabled', page)
        self.assertIn('name="password"', page, 'and takes the password right there')
        seen, mailer, no_wait = self.mail_server()
        with mailer, no_wait:
            ask('POST', '/do/send', {'pick': [fdb.item_key(item) for item in fdb.unsent(fdb.load())], 'password': 'app-password-for-test'})
            for _ in range(200):
                if not json.loads(ask('GET', '/progress')[2])['running']:
                    break
                threading.Event().wait(0.02)
        self.assertEqual(len(seen['messages']), 1)
        self.assertIn('memory', ask('GET', '/send')[2], 'it says where the typed password was kept')
        web.memory.clear()
        state = fdb.load()
        state['requests'], state['brokers'], state['mail'] = {}, {}, []
        fdb.save(state)
        self.assertEqual(ask('POST', '/do/mail', {'provider': 'gmail', 'user': '', 'smtp_host': '', 'smtp_port': '', 'imap_host': '', 'imap_port': '', 'password': 'app-password-for-test'})[0], 303)
        self.assertEqual(fdb.load()['profile']['mail']['smtp_host'], 'smtp.gmail.com')
        self.assertNotIn('app-password-for-test', Path(self.folder.name, 'state.json').read_text(encoding='utf-8'), 'the password is never in the files')
        self.assertIn('memory', ask('GET', '/you')[2], 'with no Keychain it is kept in memory and the page says so')
        state = fdb.load()
        fdb.import_registry(state, REGISTRY)
        fdb.save(state)
        self.assertIn('Example Broker 3', ask('GET', '/brokers?q=broker+3')[2])
        ask('POST', '/do/skip', {'key': 'ca-1', 'q': 'broker'})
        self.assertIn('ca-1', fdb.load()['skip'])
        self.assertEqual(ask('POST', '/do/write', {'limit': '2', 'match': ''})[1], '/send')
        page = ask('GET', '/send')[2]
        self.assertIn('Wrote 2 letters', page)
        self.assertIn('Example Broker 10', page)
        self.assertNotIn('Example Broker 1<', page, 'a skipped broker is never written to')
        first = next(r for r in fdb.load()['requests'].values())
        self.assertEqual(ask('POST', '/do/sent', {'key': first['ref'] + '/request'})[0], 303)
        self.assertEqual(fdb.load()['requests'][first['ref']]['state'], 'sent', 'pressing "I sent this" starts the clock; no reference was typed')
        seen, mailer, no_wait = self.mail_server()
        with mailer, no_wait:
            self.assertEqual(ask('POST', '/do/send', {'pick': [fdb.item_key(item) for item in fdb.unsent(fdb.load())], 'limit': '100'})[:2], (303, '/send'), 'sending does not hold the page up')
            for _ in range(200):  # it sends in the background; the page asks how far it got, as this does
                progress = json.loads(ask('GET', '/progress')[2])
                if not progress['running']:
                    break
                threading.Event().wait(0.02)
        self.assertEqual((progress['sent'], progress['total'], progress['error']), (1, 1, ''))
        self.assertIn('Sent 1 of 1.', ask('GET', '/send')[2], 'the page says what happened')
        self.assertEqual(ask('GET', '/progress', cookie=False)[0], 403, 'how far it got is private too')
        self.assertEqual(len(seen['messages']), 1)
        self.assertEqual(seen['login'], ('avery@gmail.com', 'app-password-for-test'))
        replies = ask('GET', '/replies')[2]
        self.assertIn('<option value="' + first['ref'] + '">', replies, 'whoever wrote back is picked from a list')
        ask('POST', '/do/reply', {'ref': first['ref'], 'text': 'We are unable to process your request.'})
        replies = ask('GET', '/replies')[2]
        self.assertIn('They refused', replies)
        self.assertEqual(len(fdb.load()['mail']), 1, 'the answer is waiting in the outbox')
        ask('POST', '/do/reply', {'ref': first['ref'], 'text': 'Thanks for writing. Our llamas are thinking.'})
        self.assertIn('Teach it', ask('GET', '/replies')[2])
        # Reading the inbox runs in the background and counts along on the page.
        go, looking, asked = threading.Event(), threading.Event(), []
        page = ask('GET', '/replies')[2]
        self.assertIn('type="date" name="since" value="' + fdb.day_words(fdb.first_sent(fdb.load()) - fdb.DAY) + '"', page, 'it offers to start the day before the first letter')

        def slow_look(state, password=None, connect=None, counts=None, since=None):
            asked.append(since)
            counts.update(step='Searching your inbox', in_inbox=120, searched=1, searches=3, looked=4, privacy=3, by_ref=1, unmatched=2,
                          others=[{'from': 'help@desk.example', 'subject': 'Your <privacy> ticket', 'date': '', 'broker': '', 'ref': ''}])
            looking.set()
            go.wait(5)
            return [{'ref': first['ref'], 'from': 'x@' + fdb.load()['brokers'][first['broker']]['email'].split('@')[1], 'id': '<web@example.com>', 'text': 'Your data has been deleted.'}]

        with mock.patch.object(fdb, 'look_in_inbox', slow_look), mock.patch.object(fdb, 'imap_host', lambda profile: 'imap.example.com'):
            self.assertIn('YYYY-MM-DD', (ask('POST', '/do/inbox', {'since': 'last tuesday'}), ask('GET', '/replies')[2])[1])
            self.assertEqual(ask('POST', '/do/inbox', {'since': '2026-11-01'})[:2], (303, '/replies'), 'reading does not hold the page up')
            looking.wait(5)
            progress = json.loads(ask('GET', '/inbox-progress')[2])
            self.assertTrue(progress['running'])
            self.assertIn(['Messages in your inbox', 120], progress['lines'])
            self.assertIn(['Privacy mail not matched to any request', 2], progress['lines'])
            page = ask('GET', '/replies')[2]
            self.assertIn('id="inbox-progress" data-running="1"', page)
            self.assertIn('Already reading', (ask('POST', '/do/inbox', {}), ask('GET', '/replies')[2])[1])
            go.set()
            for _ in range(200):
                if not json.loads(ask('GET', '/inbox-progress')[2])['running']:
                    break
                threading.Event().wait(0.02)
        self.assertEqual(fdb.day_words(asked[0]), '2026-11-01', 'the day picked is the day searched from')
        page = ask('GET', '/replies')[2]
        self.assertIn('Last look', page)
        self.assertIn('Your &lt;privacy&gt; ticket', page, 'mail it could not tie to a reply is listed, escaped')
        self.assertEqual(fdb.load()['requests'][first['ref']]['state'], 'done', 'the reply was acted on')
        self.assertEqual(ask('GET', '/inbox-progress', cookie=False)[0], 403)
        state = fdb.load()
        state['brokers']['me-form'] = {'name': 'Form Only Broker', 'email': '', 'website': 'https://formonly.example.com', 'rights_url': '', 'source': 'added by you'}
        fdb.save(state)
        ask('POST', '/do/forms', {'limit': '5'})
        forms = ask('GET', '/forms')[2]
        self.assertIn('data-window="fdb-form-req-', forms)
        self.assertRegex(forms, r'window\.open\(.*"popup,width=\d+,height=\d+', 'a form opens in a window of its own, not a tab')
        ref = next(r['ref'] for r in fdb.load()['requests'].values() if r.get('via') == 'form')
        ask('POST', '/do/submitted', {'ref': ref})
        self.assertEqual(fdb.load()['requests'][ref]['state'], 'sent')
        self.assertEqual(ask('POST', '/do/nope', {})[0], 404)
        for step, _ in fdb.STEPS:
            self.assertEqual(ask('GET', '/' + step)[0], 200)
        self.assertEqual(ask('GET', '/nope')[0], 404)

    def test_nothing_personal_or_secret_is_in_the_repository(self):
        """Runs on every push. It knows nobody's name: it looks for the shapes that leaks take."""
        root, names = self.repository_files()
        self.assertIn('fuck_data_brokers.py', names)
        local_only = [name for name in names if name.split('/')[0] in ('outbox', '.fuck_data_brokers') or name.endswith(('state.json', '.eml', 'send.html', 'forms.html', 'update.txt', 'message.txt'))]
        self.assertEqual(local_only, [], 'files that hold a real person\'s details are never committed')
        shapes = {
            'a path on someone\'s computer': r'[A-Za-z]:\\Users\\[^\\\s<]|/(?:home|Users)/(?!runner/)[a-z][a-z0-9_.-]+/|\bOneDrive\b|\bAppData\b',
            'a private network address': r'\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b',
            'a key or token': r'gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|sk-[A-Za-z0-9_-]{24,}|AKIA[0-9A-Z]{16}|xox[abpr]-[A-Za-z0-9-]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----',
            'a saved password': r'(?i)\b(?:FDB_SMTP_PASS|password|passwd|secret|api[_-]?key)\b\s*[:=]\s*["\'][^"\'\s]{8,}["\']',
        }
        allowed_mail = re.compile(r'@(?:[a-z0-9-]+\.)*example(?:\.(?:com|org|net))?$|@users\.noreply\.github\.com$')
        known_mail = {'cai.communications@cai.gouv.qc.ca', 'oaicintake@oaic.gov.au', 'someone@gmail.com', 'avery@gmail.com'}
        found = []
        for name in names:
            if name.endswith(('.png', '.jpg', '.ico', '.gif')):
                continue
            text = (root / name).read_text(encoding='utf-8', errors='replace')
            if name == 'test_fuck_data_brokers.py':  # this test holds the shapes themselves, and an obvious fake password
                text = text.split('    def test_nothing_personal_or_secret_is_in_the_repository')[0].replace('app-password-for-test', '')
            for what, shape in shapes.items():
                for hit in re.finditer(shape, text):
                    found.append(name + ': ' + what + ': ' + hit.group(0)[:40])
            if name in ('brokers.json', 'more_brokers.json', 'platforms.json'):
                continue  # the companies' own published privacy contacts
            for address in set(re.findall(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}', text)):
                if not allowed_mail.search(address.lower()) and address.lower() not in known_mail:
                    found.append(name + ': an email address that is not a made-up one: ' + address)
            for phone in re.findall(r'\(\d{3}\)\s?\d{3}[-. ]\d{4}|\b\d{3}[-.]\d{3}[-.]\d{4}\b', text):
                found.append(name + ': a phone number: ' + phone)
        self.assertEqual(found, [])

    def test_the_leak_check_would_catch_a_leak(self):
        shapes = [r'[A-Za-z]:\\Users\\[^\\\s<]', r'/(?:home|Users)/(?!runner/)[a-z][a-z0-9_.-]+/', r'gh[pousr]_[A-Za-z0-9]{30,}', r'\(\d{3}\)\s?\d{3}[-. ]\d{4}']
        leaks = ['C:' + '\\' + 'Users' + '\\' + 'someone' + '\\' + 'file.txt', '/' + 'home' + '/someone/file', 'gh' + 'p_' + 'a' * 36, '(555) ' + '123-4567']
        for shape, leak in zip(shapes, leaks):
            self.assertRegex(leak, shape)

if __name__ == '__main__':
    unittest.main()
