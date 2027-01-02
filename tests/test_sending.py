"""Sending: the send page, drafts, and SMTP through a stand-in server."""

import contextlib
import getpass
import io
import os
import smtplib
import ssl
import urllib.parse
from pathlib import Path
from unittest import mock

from fuck_data_brokers import clock, commands, errors, laws, mcp_server, menu, outbound, pages, person, prompts, records, regions, replies, roster, storage, templates, tracker

from .support import FdbCase, REGISTRY


class SendingTests(FdbCase):
    def test_the_pages_never_offer_a_letter_that_went_out(self):
        self.person('california')
        letters = tracker.prepare(self.state, 3)
        self.state['brokers']['form-a'] = {'name': 'Alpha Forms Inc', 'email': '', 'website': 'https://form-a.example.com'}
        sheet = tracker.prepare_forms(self.state, 1)[0]
        send_page, forms_page = Path(pages.write_send_page(self.state)), Path(pages.write_forms_page(self.state))
        self.assertIn(letters[0]['ref'], send_page.read_text(encoding='utf-8'))
        # Sent by the tool, or by hand and marked: the pages already written follow without being asked.
        tracker.mark_sent(self.state, [letters[0]['ref'], sheet['ref']])
        storage.save(self.state)
        self.assertNotIn(letters[0]['ref'], send_page.read_text(encoding='utf-8'), 'a letter that went out is not offered again')
        self.assertIn(letters[1]['ref'], send_page.read_text(encoding='utf-8'))
        self.assertNotIn(sheet['ref'], forms_page.read_text(encoding='utf-8'))
        # A person who never opened a page does not get one.
        send_page.unlink()
        storage.save(self.state)
        self.assertFalse(send_page.exists())

    def test_letters_sent_with_the_send_page_are_recorded_from_the_menu(self):
        """Issue #96: the menu said to run "sent all", a command it cannot take, so letters sent with the page's buttons
        stayed drafts: nothing chased them and a broker's reply to one was refused. Its send step asks first, no password."""
        person.set_profile(self.state, 'Avery Exampleton', 'avery@gmail.com', '', '', '', 'california')
        roster.import_registry(self.state, REGISTRY)
        letters = [r['ref'] for r in tracker.prepare(self.state, 5)]
        tracker.accept_letters_warning(self.state)
        storage.save(self.state)
        self.assertTrue(pages.MENU_SEND in Path(pages.write_send_page(self.state)).read_text(encoding='utf-8'), 'the page says how, for the menu too')
        seen, server, no_wait = self.mail_server()

        def menu_with(*typed):
            typed, passwords = iter(('4',) + typed), []
            with server, no_wait, contextlib.redirect_stdout(io.StringIO()), \
                    mock.patch.object(prompts, 'read_prompt', lambda prompt, secret=False: passwords.append(prompt) or 'app-password-for-test' if secret else next(typed)):
                with self.assertRaises(StopIteration):  # the menu asks for its next choice: everything typed was used
                    menu.menu()
            requests = storage.load()['requests']
            return [ref for ref in letters if requests[ref]['state'] == 'sent'], passwords

        self.assertEqual(menu_with('y', letters[0] + ' ' + letters[1]), (letters[:2], []), 'the ones named, and no password')
        self.assertEqual(menu_with('y', ''), (letters, []), 'Enter: every letter on the send page')
        self.assertEqual(seen['messages'], [], 'nothing was sent by the tool')
        state = storage.load()  # the menu saved its own copy
        letters += [r['ref'] for r in tracker.prepare(state, 2)]
        storage.save(state)
        sent, passwords = menu_with('n')
        self.assertEqual((sent, len(passwords), len(seen['messages'])), (letters, 1, 2), '"no": the tool sends them, as before')

    def test_the_send_page_needs_no_password_and_escapes_what_brokers_put_in_their_names(self):
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', '', '', '', 'uk')
        roster.add_broker(self.state, 'Bad <script>alert(1)</script> Broker', 'privacy@broker.example.com')
        tracker.prepare(self.state)
        page = Path(pages.write_send_page(self.state)).read_text(encoding='utf-8')
        self.assertNotIn('<script>alert(1)', page)
        self.assertIn('href="mailto:privacy%40broker.example.com?subject=', page)
        self.assertIn('https://mail.google.com/mail/?view=cm', page)
        self.assertIn('Copy letter', page)
        self.assertIn('background:#fff;color:#000', page, 'readable in a dark-themed browser too')

    def test_free_mailboxes_are_recognised_and_sending_without_a_known_server_explains_itself(self):
        self.assertEqual(outbound.smtp_host({'email': 'someone@gmail.com'}), 'smtp.gmail.com')
        self.assertEqual(outbound.smtp_host({'email': 'someone@unknown.example.org'}), '')
        for domain, host in (('yahoo.co.uk', 'smtp.mail.yahoo.com'), ('yahoo.co.in', 'smtp.mail.yahoo.com'), ('ymail.com', 'smtp.mail.yahoo.com'),
                             ('hotmail.co.uk', 'smtp-mail.outlook.com'), ('msn.com', 'smtp-mail.outlook.com'), ('mac.com', 'smtp.mail.me.com')):
            self.assertEqual(outbound.smtp_host({'email': 'someone@' + domain}), host, 'a country or older domain of a provider it knows')
        self.assertEqual(outbound.smtp_host({'email': 'someone@' + 'yahoo.co.jp'}), '', 'another company: the app password never goes to the wrong one')
        self.person()
        tracker.prepare(self.state, 1)
        with self.assertRaises(errors.Oops) as caught:
            tracker.send_all(self.state)
        self.assertIn('example.com', str(caught.exception), 'says which address it has no server for (issue #44)')
        self.assertIn('FDB_SMTP_HOST', str(caught.exception))
        self.assertNotIn('paste it when asked', str(caught.exception), 'never tells someone who just ran "send" to run "send"')

    def test_send_asks_for_the_server_of_a_provider_it_does_not_know(self):
        """Issue #44: "send" printed its help and stopped for any address outside the few providers it knows."""
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.org', '', '', '', 'other')
        roster.import_registry(self.state, REGISTRY)
        for typed, host in (('mail.example.org', ('mail.example.org', 587)), ('', None)):
            tracker.prepare(self.state, 1)
            tracker.accept_letters_warning(self.state)
            seen, server, no_wait = self.mail_server()
            asked, answers = [], iter([typed])  # typed at a terminal, where the password is asked without showing it
            with server, no_wait, mock.patch.dict(os.environ), contextlib.redirect_stdout(io.StringIO()) as shown, \
                    mock.patch('sys.stdin', mock.Mock(isatty=lambda: True)), \
                    mock.patch('builtins.input', lambda prompt='': asked.append(prompt) or next(answers)), \
                    mock.patch.object(getpass, 'getpass', lambda prompt: asked.append(prompt) or 'app-password-for-test'):
                commands.attempt(lambda: commands.do_send(self.state))
            self.assertEqual(seen['host'], host)
            self.assertIn('example.org', asked[0], 'the server is asked for first, naming the address it is for')
            if typed:
                self.assertEqual(len(asked), 2, 'then the app password')
                self.assertEqual(seen['login'], ('avery@example.org', 'app-password-for-test'))
                self.assertEqual(len(seen['messages']), 1)
            else:
                self.assertEqual(len(asked), 1, 'no server, so no password is asked for')
                self.assertIn('send page', shown.getvalue())

    def test_an_outlook_mailbox_is_never_asked_for_a_password_it_will_refuse(self):
        """Issue 52: Outlook.com, Hotmail and Live take only Microsoft's own sign-in, so every app password was refused
        and the tool blamed the password. It says so before asking for one, and points to the send page."""
        for address, typed in (('avery@hotmail.com', None), ('avery@' + 'hotmail.co.uk', None), ('avery@example.org', 'smtp-mail.outlook.com')):  # or any address whose server is typed in as Microsoft's
            person.set_profile(self.state, 'Avery Exampleton', address, '', '', '', 'other')
            roster.import_registry(self.state, REGISTRY)
            tracker.prepare(self.state, 1)
            tracker.accept_letters_warning(self.state)
            seen, server, no_wait = self.mail_server()
            asked, answers = [], iter([typed])
            with server, no_wait, mock.patch.dict(os.environ), contextlib.redirect_stdout(io.StringIO()) as shown, \
                    mock.patch('builtins.input', lambda prompt='': asked.append(prompt) or next(answers)), \
                    mock.patch.object(getpass, 'getpass', lambda prompt: asked.append(prompt) or 'app-password-for-test'):
                commands.attempt(lambda: commands.do_send(self.state))
                commands.attempt(lambda: commands.do_inbox(self.state))
            self.assertEqual(len(asked), 1 if typed else 0, 'a server it does not know is asked for, a password never is')
            self.assertIsNone(seen['host'], 'nothing connects')
            self.assertEqual(shown.getvalue().count("Microsoft's own sign-in"), 2, 'sending and reading both say why')
            self.assertIn('send page', shown.getvalue())
        seen, server, no_wait = self.mail_server()
        with server, no_wait, mock.patch.dict(os.environ, {'FDB_SMTP_HOST': 'smtp-mail.outlook.com'}), self.assertRaises(errors.Oops):
            tracker.send_all(self.state, 1, 'app-password-for-test')  # nor for an assistant or a schedule that has a password set
        self.assertIsNone(seen['host'])
        self.assertIn('does nothing', Path(pages.write_send_page(self.state)).read_text(encoding='utf-8'), 'the send page says what to do when the mail app button fails')

    def test_port_465_is_encrypted_from_the_first_byte(self):
        """Self-hosted mail often takes letters only on 465 (implicit TLS, SMTPS); FDB_SMTP_SSL=1 asks for it on any other port."""
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.org', '', '', '', 'other')
        roster.import_registry(self.state, REGISTRY)
        tracker.prepare(self.state, 2)
        for settings, port in (({'FDB_SMTP_PORT': '465'}, 465), ({'FDB_SMTP_PORT': '2465', 'FDB_SMTP_SSL': '1'}, 2465)):
            seen, server, no_wait = self.mail_server()
            with server, no_wait, mock.patch.dict(os.environ, {'FDB_SMTP_HOST': 'mail.example.org', **settings}):
                tracker.send_all(self.state, 1, 'app-password-for-test')
            self.assertEqual(seen['host'], ('mail.example.org', port))
            self.assertTrue(seen['implicit'])
            self.assertEqual(seen['tls'].verify_mode, ssl.CERT_REQUIRED, 'the server is checked before the password is given')
            self.assertTrue(seen['tls'].check_hostname)
            self.assertEqual(seen['login'], ('avery@example.org', 'app-password-for-test'))
            self.assertEqual(len(seen['messages']), 1)

    def test_sending_goes_through_an_encrypted_checked_connection_and_records_each_letter(self):
        person.set_profile(self.state, 'Avery Exampleton', 'avery@gmail.com', 'Sampleville', 'CA', 'USA', 'california')
        roster.import_registry(self.state, REGISTRY)
        tracker.prepare(self.state, 3)
        seen, server, no_wait = self.mail_server()
        with server, no_wait:
            done = tracker.send_all(self.state, 20, 'app-password-for-test')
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
            self.assertEqual(tracker.send_all(self.state), [], 'nothing is sent twice')

    def test_a_connection_lost_half_way_never_causes_a_second_copy(self):
        person.set_profile(self.state, 'Avery Exampleton', 'avery@gmail.com', '', '', '', 'other')
        roster.import_registry(self.state, REGISTRY)
        tracker.prepare(self.state, 5)
        seen, server, no_wait = self.mail_server(fail_after=2)
        with server, no_wait, self.assertRaises(errors.Oops) as caught:
            tracker.send_all(self.state, 20, 'x')
        self.assertIn('2 sent and recorded', str(caught.exception))
        states = sorted(r['state'] for r in storage.load()['requests'].values())
        self.assertEqual(states, ['draft'] * 3 + ['sent'] * 2, 'the two that went are saved as sent')
        again, server, no_wait = self.mail_server()
        with server, no_wait:
            tracker.send_all(self.state, 20, 'x')
        self.assertEqual(len(again['messages']), 3, 'only the three that never went are sent')
        self.assertEqual({m['To'] for m in again['messages']} & {m['To'] for m in seen['messages']}, set())

    def test_an_address_the_mail_server_refuses_is_a_bounce_and_the_rest_still_go(self):
        person.set_profile(self.state, 'Avery Exampleton', 'avery@gmail.com', '', '', '', 'other')
        roster.import_registry(self.state, REGISTRY)
        made = tracker.prepare(self.state, 4)
        dead = self.state['brokers'][made[1]['broker']]['email']
        seen, server, no_wait = self.mail_server(refuse=[dead])
        with server, no_wait:
            done = tracker.send_all(self.state, 20, 'x')
        self.assertEqual(len(seen['messages']), 3, 'one refused address never holds up the others')
        self.assertIn(made[1]['ref'] + ' (bounced: ' + dead + ' does not exist)', done)
        self.assertIn(self.state['requests'][made[1]['ref']]['state'], ('form', 'bounced'), 'handled like a bounce reply')
        with server, no_wait:
            self.assertEqual(tracker.send_all(self.state, 20, 'x'), [], 'and never tried again')

    def test_a_long_letter_never_rides_in_a_link_that_mail_programs_cut_short(self):
        profile = {'name': 'Alexandria Montgomery-Fitzgerald', 'email': 'alexandria.montgomery@example.com', 'city': 'Sault Ste. Marie', 'region': 'Ontario', 'country': 'Canada'}
        broker = {'name': 'Example Data Broker Holdings International LLC', 'email': 'privacy@broker.example.com'}
        for law in laws.LAW_TEXT:
            subject, body = templates.first_letter(profile, broker, law, 'req-1a2b3c4d')
            link, paste = pages.mail_link(broker['email'], subject, body)
            self.assertLessEqual(len(link), pages.MAILTO_LIMIT, law)
            self.assertEqual(paste, 'body=' not in link, law)
            self.assertIn(urllib.parse.quote(subject), link, law)
        link, paste = pages.mail_link('p@b.example.com', 'Short', 'Short letter.')
        self.assertEqual((paste, 'body=Short%20letter.' in link), (False, True))
        self.person('canada_other')
        tracker.prepare(self.state, 1)
        self.assertIn('too long for some mail apps', Path(pages.write_send_page(self.state)).read_text(encoding='utf-8'))

    def test_invalid_smtp_port_raises_oops(self):
        person.set_profile(self.state, 'Avery Exampleton', 'avery@gmail.com', '', '', '', 'california')
        for bad in ('abc', '0', '99999'):
            with mock.patch.dict(os.environ, {'FDB_SMTP_PORT': bad}), self.assertRaises(errors.Oops):
                outbound.smtp_send(self.state['profile'], [], 'pw')


class BrokerAddressTests(FdbCase):
    def test_each_broker_is_written_from_its_own_address_on_your_domain(self):
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california', alias_domain='@OptOut.Example.net')
        roster.import_registry(self.state, REGISTRY)
        letters = tracker.prepare(self.state, 2)
        froms = {}
        for request in letters:
            sender = person.for_broker(self.state['profile'], self.state['brokers'][request['broker']])['email']
            froms[request['broker']] = sender
            self.assertTrue(sender.endswith('@optout.example.net'))
            self.assertIn('Email address: avery@example.com', request['body'], 'brokers find you by the real address')
            self.assertNotIn('Email address: ' + sender, request['body'], 'the alias is never a detail to find you by')
            self.assertIn('I am writing from ' + sender + ', an address I use only for privacy requests', request['body'])
            self.assertIn('From: ' + sender, Path(request['draft']).read_text(encoding='utf-8'))
        self.assertEqual(len(set(froms.values())), 2, 'no two brokers share an address')
        seen, server, no_wait = self.mail_server()
        with server, no_wait, mock.patch.dict(os.environ, {'FDB_SMTP_HOST': 'smtp.example.net'}):
            tracker.send_all(self.state, 2, 'app-password-for-test')
        self.assertEqual(seen['login'][0], 'avery@example.com', 'you sign in as yourself')
        self.assertEqual(sorted(m['From'] for m in seen['messages']), sorted(froms.values()))
        self.assertTrue(all(m['Message-ID'].endswith('@optout.example.net>') for m in seen['messages']))
        self.assertTrue(all(m['Bcc'] == 'avery@example.com' for m in seen['messages']), 'you get your own copy')

    def test_brokers_with_no_latin_letters_in_their_name_do_not_share_an_address(self):
        # Seven companies on the China list take letters by email and are named in Chinese only: all seven were written from broker@.
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', '', '', '', 'china', alias_domain='optout.example.net')
        roster.load_regional(self.state)
        named = [b['name'] for b in regions.reviewed('china').values() if b.get('email') and not any(c.isascii() and c.isalnum() for c in b['name'])]
        self.assertGreater(len(named), 1)
        froms = {}
        for name in named:
            request, = tracker.prepare(self.state, 1, name)
            froms[name] = next(line for line in Path(request['draft']).read_text(encoding='utf-8').splitlines() if line.startswith('From: '))
        self.assertEqual(len(set(froms.values())), len(named), froms)
        self.assertEqual(froms['启信宝'], 'From: qixin-com@optout.example.net', 'named after the domain they answer at')
        profile = self.state['profile']
        self.assertEqual(person.for_broker(profile, {'name': '启信宝', 'email': ''})['email'], 'broker@optout.example.net', 'nothing to name it after')

    def test_without_a_domain_nothing_changes_and_a_bad_domain_is_refused(self):
        self.person()
        self.assertIs(person.for_broker(self.state['profile'], {'name': 'Spokeo, Inc.'}), self.state['profile'])
        named = lambda name: person.for_broker(person.set_profile(self.state, 'A B', 'a@example.com', '', '', '', 'australia', alias_domain='o.example.net'), {'name': name})['email']
        self.assertEqual(named('Spokeo, Inc.'), 'spokeo@o.example.net')
        self.assertEqual(named('BeenVerified, LLC and its subsidiaries and affiliates'), 'beenverified@o.example.net')
        self.assertEqual(named('Cotality Australia (RP Data Pty Ltd, formerly CoreLogic)'), 'cotality-australia-rp@o.example.net')
        several = person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', '', '', '', 'australia', ' a@example.org,b@example.net ', alias_domain='optout.example.net')
        self.assertEqual(person.own_emails(several), ['avery@example.com', 'a@example.org', 'b@example.net'])
        self.assertEqual(person.for_broker(several, {'name': 'x'})['email2'], 'avery@example.com, a@example.org, b@example.net')
        with self.assertRaises(errors.Oops):
            person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', '', '', '', 'australia', 'a@example.org, AVERY@example.com')
        with self.assertRaises(errors.Oops):
            person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', '', '', '', 'california', alias_domain='not a domain')

    def test_a_dead_broker_address_is_still_a_bounce_when_your_copy_goes(self):
        import smtplib, time
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', '', '', '', 'australia', alias_domain='optout.example.net')
        roster.import_registry(self.state, REGISTRY)
        request = tracker.prepare(self.state, 1)[0]
        dead = self.state['brokers'][request['broker']]['email']

        class Server(smtplib.SMTP):
            def __init__(self, *a, **k): pass
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def starttls(self, context=None): pass
            def login(self, user, password): pass
            def send_message(self, message): return {dead: (550, b'no such user')}  # Bcc accepted, broker refused

        with mock.patch.object(smtplib, 'SMTP', Server), mock.patch.object(time, 'sleep', lambda s: None), mock.patch.dict(os.environ, {'FDB_SMTP_HOST': 'smtp.example.net'}):
            done = tracker.send_all(self.state, 1, 'pw')
        self.assertIn('bounced', done[0])
        self.assertNotEqual(self.state['requests'][request['ref']]['state'], 'sent')

    def test_your_providers_sending_limit_stops_the_run_and_marks_no_address_dead(self):
        """Issue 139: Posteo refuses a new account's 51st email in an hour at the recipient, the step at which a server
        says an address does not exist. That is your limit, not a dead broker: the run stops, what went out is recorded,
        no request is marked bounced, and the next run sends the rest."""
        import smtplib, time
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', '', '', '', 'other')
        roster.import_registry(self.state, REGISTRY)
        made = tracker.prepare(self.state, 4)
        seen = {'messages': [], 'allowed': 2}

        class Server(smtplib.SMTP):
            def __init__(self, *a, **k): pass
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def starttls(self, context=None): pass
            def login(self, user, password): pass
            def send_message(self, message):
                if len(seen['messages']) >= seen['allowed']:
                    raise smtplib.SMTPRecipientsRefused({message['To']: (521, 'Spamschutz: Der Versand ist auf 50 E-Mails pro Stunde begrenzt.'.encode())})
                seen['messages'].append(message)

        patched = (mock.patch.object(smtplib, 'SMTP', Server), mock.patch.object(time, 'sleep', lambda s: None), mock.patch.dict(os.environ, {'FDB_SMTP_HOST': 'smtp.example.net'}))
        with patched[0], patched[1], patched[2]:
            with self.assertRaises(errors.Oops) as stopped:
                tracker.send_all(self.state, 20, 'pw')
        said = str(stopped.exception)
        self.assertIn('2 sent and recorded', said)
        self.assertIn('limits how many emails', said)
        self.assertIn('begrenzt', said)
        states = [self.state['requests'][r['ref']]['state'] for r in made]
        self.assertEqual(states.count('sent'), 2)
        self.assertNotIn('bounced', states)
        self.assertNotIn('form', states, 'a limit is not a dead address, so nothing moves to the form')
        seen['allowed'] = 99  # an hour later
        with patched[0], patched[1], patched[2]:
            done = tracker.send_all(self.state, 20, 'pw')
        self.assertEqual(len(done), 2)
        self.assertEqual(len(seen['messages']), 4, 'each letter went out once')
        # Refused before anything went out, it is still said plainly (the person, or an AI over MCP, reads it).
        seen['allowed'], seen['messages'] = 0, []
        self.assertTrue(tracker.prepare(self.state, 1))
        with patched[0], patched[1], patched[2]:
            with self.assertRaises(errors.Oops) as stopped:
                tracker.send_all(self.state, 20, 'pw')
        self.assertIn('limits how many emails', str(stopped.exception))
        # A dead address said in other words is still a bounce, and a 4xx is always a wait.
        self.assertFalse(outbound.sending_limit((550, b'5.1.1 The email account that you tried to reach does not exist')))
        self.assertTrue(outbound.sending_limit((550, b'5.4.5 Daily user sending limit exceeded.')))
        self.assertTrue(outbound.sending_limit((421, b'4.7.0 Try again later')))
        self.assertFalse(outbound.sending_limit(None))

    def send_refusing(self, refuse, limit=20):
        seen, server, no_wait = self.mail_server()
        seen['tried'] = []
        with server, no_wait:
            deliver = smtplib.SMTP.send_message

            def send_message(connection, message):
                seen['tried'].append(message['To'])
                if message['To'] in refuse:
                    raise refuse[message['To']]
                return deliver(connection, message)

            with mock.patch.object(smtplib.SMTP, 'send_message', send_message):
                try:
                    return seen['tried'], tracker.send_all(self.state, limit, 'x'), ''
                except errors.Oops as problem:
                    return seen['tried'], [], str(problem)

    def five_letters(self):
        person.set_profile(self.state, 'Avery Exampleton', 'avery@gmail.com', '', '', '', 'other')
        roster.import_registry(self.state, REGISTRY)
        made = tracker.prepare(self.state, 5)
        return made, [self.state['brokers'][r['broker']]['email'] for r in made]

    def test_a_letter_the_mail_server_refuses_stays_queued_and_never_holds_up_the_rest(self):
        """The first letter in the queue was tried first on every run, so one refused as spam stopped them all for good."""
        made, to = self.five_letters()
        spam = {to[0]: smtplib.SMTPDataError(554, b'5.7.1 Message rejected as spam')}
        tried, done, stopped = self.send_refusing(spam, limit=2)
        self.assertEqual((tried, stopped), (to[:2], ''))
        self.assertEqual(done[0], made[1]['ref'])
        self.assertTrue(done[1].startswith(made[0]['ref'] + ' (refused: ') and 'rejected as spam' in done[1], done)
        self.assertEqual([r['state'] for r in made], ['draft', 'sent', 'draft', 'draft', 'draft'])
        self.assertEqual(storage.load()['requests'][made[0]['ref']]['state'], 'draft')
        # With a limit, a refused letter must not take the place of one that was never tried.
        self.assertEqual(self.send_refusing(spam, limit=2)[0], to[2:4])
        self.assertEqual(self.send_refusing({})[0], [to[4], to[0]], 'it is tried again, after the others')
        self.assertEqual([r['state'] for r in made], ['sent'] * 5)

    def test_a_full_mailbox_is_the_brokers_and_not_your_sending_limit(self):
        made, to = self.five_letters()
        full = (552, b'5.2.2 The mailbox is over quota')
        tried, done, stopped = self.send_refusing({to[0]: smtplib.SMTPRecipientsRefused({to[0]: full}), to[1]: smtplib.SMTPDataError(*full)})
        self.assertEqual((tried, stopped), (to, ''))
        self.assertEqual([r['state'] for r in made], ['draft', 'draft', 'sent', 'sent', 'sent'], 'a full mailbox is not a dead address either')
        self.assertTrue(outbound.sending_limit((550, b'5.2.2 Submission quota exceeded')), 'some providers use this code for your own quota')

    def test_the_time_an_answer_went_out_is_kept(self):
        # A refusal that came before it, or within minutes, answers nothing (issue 199). A reminder is no answer.
        request = self.sent_request('california')
        os.environ['FDB_SMTP_HOST'] = 'smtp.example.com'
        records.queue(self.state, self.state['profile'], self.state['brokers'][request['broker']], request['ref'], 'reminder', 'A reminder', 'Please answer.')
        self.assertEqual(len(self.send_refusing({})[1]), 1)
        self.assertNotIn('answered_at', request)
        self.assertTrue(replies.read_reply(self.state, request['ref'], 'We cannot process your request.')['answer'])
        self.assertNotIn('answered_at', request)
        self.send_refusing({})
        self.assertAlmostEqual(request['answered_at'], clock.now(), delta=60)

    def test_a_bounce_cancels_remaining_queued_mail_for_the_same_request(self):
        request = self.sent_request('california')
        ref = request['ref']
        to = self.state['brokers'][request['broker']]['email']
        os.environ['FDB_SMTP_HOST'] = 'smtp.example.com'
        replies.read_reply(self.state, ref, 'Please send a copy of your passport.')
        request['due_at'] = clock.now() - 1
        tracker.chase(self.state)
        self.assertEqual([m['label'] for m in self.state['mail']], ['answer-wants_id', 'reminder'])

        dead = smtplib.SMTPRecipientsRefused({to: (550, b'5.1.1 User unknown')})
        tried, done, stopped = self.send_refusing({to: dead})
        self.assertEqual(stopped, '')
        self.assertEqual(tried, [to], 'the cancelled reminder for the bounced request must not be sent')
        self.assertEqual(len(done), 1)
        self.assertIn('bounced:', done[0])
        self.assertEqual(self.state['mail'], [])
        self.assertEqual(request['bounced_to'], to)
        self.assertEqual(request['state'], 'form')

    def test_a_sender_your_mail_server_does_not_accept_marks_no_broker_address_dead(self):
        """Postfix gives its answer about the sender at the recipient (smtpd_delay_reject), the step at which a server says an
        address does not exist. With a per-broker address the account may not send from, every broker was marked dead."""
        made, to = self.five_letters()
        words = b'5.7.1 <example-broker-1@optout.example.net>: Sender address rejected: not owned by user avery@example.com'
        tried, _, stopped = self.send_refusing({address: smtplib.SMTPRecipientsRefused({address: (553, words)}) for address in to})
        self.assertEqual(tried, to[:3], 'the same refusal three times in a row stops the run')
        self.assertIn('not owned by user', stopped)
        self.assertEqual([r['state'] for r in made], ['draft'] * 5)
        self.assertFalse(any('bounced_to' in r for r in made))
        self.assertEqual(self.send_refusing({})[0], to[3:] + to[:3], 'once the sender is accepted, every letter goes')
        self.assertFalse(outbound.not_the_address((550, b'5.1.1 The email account that you tried to reach does not exist')))
        self.assertFalse(outbound.not_the_address((550, b'5.7.1 Daily sending quota exceeded')), 'a sending limit still stops the run at once')
        for code, words, keeps in ((553, 'Sender address rejected: not owned by user avery@example.com', True), (550, 'Sender verify failed', True), (550, '#5.7.1 Sender rejected', True),
                                   (554, '<privacy@broker.example>: Relay access denied', True), (550, '5.1.7 Invalid address', True), (550, '5.7.1 Access denied', True), (550, '5.1.8 Access denied, bad outbound sender', True),
                                   (550, '5.7.1 <privacy@broker.example>: Recipient address rejected: User unknown', False), (550, '5.7.13 Mailbox disabled', False),
                                   (550, '5.7.17 Mailbox owner has changed', False), (550, '5.7.1 Invalid recipient', False), (550, '5.1.8 Domain of sender address does not exist', True), (550, 'No such user here', False), (550, '5.1.10 Recipient address has null MX', False)):
            self.assertEqual(outbound.not_the_address((code, words.encode())), keeps, words)

    def test_three_refusals_in_a_row_stop_the_run_and_the_next_one_starts_with_other_letters(self):
        made, to = self.five_letters()
        spam = {address: smtplib.SMTPDataError(554, b'5.7.1 Message rejected as spam') for address in to[:3]}
        tried, _, stopped = self.send_refusing(spam)
        self.assertEqual(tried, to[:3])
        self.assertIn('rejected as spam', stopped)
        self.assertEqual([r['state'] for r in made], ['draft'] * 5)
        self.assertEqual(self.send_refusing(spam)[0][:2], to[3:])

    def test_a_refused_letter_is_not_reported_as_sent(self):
        made, to = self.five_letters()
        refused = made[0]['ref'] + ' (refused: 5.7.1 spam; still queued)'
        tracker.accept_letters_warning(self.state)
        with mock.patch.object(commands, 'deliver', return_value=[refused]), contextlib.redirect_stdout(io.StringIO()) as shown:
            commands.do_send(self.state)
        self.assertNotIn('Sent:', shown.getvalue())
        self.assertIn(refused, shown.getvalue())
        report = {'new_brokers': 0, 'letters_written': 0, 'reminders_written': 0, 'waiting_to_send': 0, 'forms_waiting': 0, 'complaints_ready': 0,
                  'notes': [], 'sent': [made[1]['ref'], refused]}
        with mock.patch.object(tracker, 'routine', return_value=report), contextlib.redirect_stdout(io.StringIO()) as shown:
            commands.do_auto(self.state, 5, True, False)
        self.assertRegex(shown.getvalue(), r'Sent: +1\n')
        self.assertIn(refused, shown.getvalue())
        # An assistant is told the same: the key it reads as "sent" holds only what went out.
        storage.save(self.state)
        with mock.patch.object(tracker, 'send_all', return_value=[made[1]['ref'], refused]), mock.patch.dict(os.environ, {'FDB_SMTP_PASS': 'app-password-for-test'}):
            told = mcp_server.call_tool('fdb_send', {})
        self.assertEqual((told['sent'], told['refused']), ([made[1]['ref']], [refused]))
        self.assertIn('still queued', told['about_refused'])
        with mock.patch.object(tracker, 'send_all', return_value=[made[1]['ref']]), mock.patch.dict(os.environ, {'FDB_SMTP_PASS': 'app-password-for-test'}):
            self.assertNotIn('refused', mcp_server.call_tool('fdb_send', {}))

    def test_a_server_that_hangs_up_after_refusing_a_letter_is_said_in_plain_words(self):
        """Some servers close the connection with the refusal. The next letter then failed with smtplib's own
        "please run connect() first", which tells a person nothing."""
        made, to = self.five_letters()
        seen, server, no_wait = self.mail_server()
        with server, no_wait:
            deliver, gone = smtplib.SMTP.send_message, []

            def send_message(connection, message):
                if gone:
                    raise smtplib.SMTPServerDisconnected('please run connect() first')
                if message['To'] == to[0]:
                    gone.append(True)
                    raise smtplib.SMTPDataError(554, b'5.7.1 Message rejected, closing connection')
                return deliver(connection, message)

            with mock.patch.object(smtplib.SMTP, 'send_message', send_message), self.assertRaises(errors.Oops) as stopped:
                tracker.send_all(self.state, 20, 'x')
        said = str(stopped.exception)
        self.assertIn('closed the connection', said)
        self.assertIn('Message rejected', said)
        self.assertNotIn('connect()', said)
        self.assertEqual([r['state'] for r in made], ['draft'] * 5)
        self.assertEqual(self.send_refusing({})[0], to[1:] + [to[0]], 'the next run sends the others first')
        # A connection lost for any other reason is reported as before.
        seen, server, no_wait = self.mail_server(fail_after=0)
        with server, no_wait, self.assertRaises(smtplib.SMTPServerDisconnected):
            outbound.smtp_send(self.state['profile'], [{'ref': 'req-1a2b3c4d', 'label': 'request', 'to': 'privacy@broker.example', 'subject': 'Hello', 'body': 'Hello'}], 'x')
