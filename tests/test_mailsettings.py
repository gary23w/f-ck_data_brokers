"""Mail configuration, verified TLS and opt-in system credential storage."""

import contextlib
import io
import json
import os
import secrets
import socket
import ssl
from pathlib import Path
from unittest import mock

from fuck_data_brokers import cli, commands, errors, inbound, mailsettings, outbound, prompts, storage, tracker, vault

from .support import FdbCase


class MailSettingsTests(FdbCase):
    def setUp(self):
        super().setUp()
        self.person()
        self.profile = self.state['profile']
        self.mail_password = secrets.token_hex(16)
        storage.save(self.state)

    def test_bridge_setup_send_and_read_use_saved_servers_and_separate_passwords(self):
        keys = {}
        outgoing, incoming = secrets.token_hex(16), secrets.token_hex(16)

        def store(settings, action='read', value=''):
            key = vault.account(settings)
            if action == 'save':
                keys[key] = value
            elif action == 'clear':
                del keys[key]
            else:
                return keys[key]

        with mock.patch.object(vault, 'access', store), contextlib.redirect_stdout(io.StringIO()) as output:
            with mock.patch.object(prompts, 'read_prompt', side_effect=[''] * 7 + [outgoing, incoming]):
                self.assertEqual(cli.main(['setup', '--mail', 'bridge', '--remember']), 0)
            self.assertTrue(keys)
            state = storage.load()
            tracker.prepare(state, 1)
            tracker.accept_letters_warning(state)
            seen, server, no_wait = self.mail_server()
            with server, no_wait, mock.patch.object(prompts, 'read_prompt', side_effect=AssertionError):
                commands.do_send(state)
            self.assertEqual(seen['host'], ('127.0.0.1', 1025))
            self.assertEqual(seen['login'], (self.profile['email'], outgoing))
            self.assertFalse(seen['implicit'])
            self.assertTrue(seen['tls'].check_hostname)
            with mock.patch('imaplib.IMAP4') as connect, mock.patch.object(prompts, 'read_prompt', side_effect=AssertionError):
                box = connect.return_value
                box.__enter__.return_value = box
                box.starttls.return_value = ('OK', [])
                box.select.return_value = ('OK', [])
                box.search.return_value = ('OK', [b''])
                commands.do_inbox(state)
                connect.assert_called_once_with('127.0.0.1', 1143)
                tls = box.starttls.call_args.kwargs['ssl_context']
                self.assertTrue(tls.check_hostname)
                self.assertEqual(tls.verify_mode, ssl.CERT_REQUIRED)
                box.login.assert_called_once_with(self.profile['email'], incoming)
                self.assertLess([c[0] for c in box.mock_calls].index('starttls'), [c[0] for c in box.mock_calls].index('login'))
                box.select.assert_called_once_with('INBOX', readonly=True)
            for name in ('state.json', 'state.bak', 'mail.json'):
                data = Path(self.folder.name, name).read_text(encoding='utf-8') + output.getvalue()
                self.assertNotIn(outgoing, data)
                self.assertNotIn(incoming, data)
            with mock.patch.dict(os.environ, {'FDB_IMAP_HOST': 'elsewhere.example.com'}), self.assertRaises(errors.Oops):
                mailsettings.password(self.profile, 'IMAP')
            with self.assertRaises(errors.Oops):
                mailsettings.password(dict(self.profile, email='different@example.com'), 'SMTP')
            self.assertEqual(cli.main(['setup', '--mail', 'clear']), 0)
            self.assertEqual(keys, {})
            self.assertEqual(mailsettings.load(self.profile), {})

    def test_locked_keychain_leaves_clear_retryable_and_invalid_passwords_stop_before_connecting(self):
        settings = {'email': self.profile['email'], 'transport': 'smtp', 'SMTP': {'server': 'smtp.example.com'}}
        with mock.patch.object(vault, 'access') as keychain:
            mailsettings.save(settings, 'sample')
            old = mailsettings.load()
            for value in (None, 'broken', '{}', '{"SMTP":""}'):
                keychain.return_value = value
                with mock.patch('smtplib.SMTP', side_effect=AssertionError), self.assertRaises(errors.Oops):
                    outbound.smtp_send(self.profile, [])
            keychain.side_effect = errors.Oops('locked')
            with self.assertRaises(errors.Oops):
                mailsettings.save({})
            self.assertEqual(mailsettings.load(), old)
            keychain.side_effect = None
            mailsettings.save({})
            keychain.assert_called_with(old, 'clear')
            self.assertFalse(mailsettings.load())

    def test_invalid_mail_settings_never_fall_back_to_direct_mail(self):
        for settings in ({'transport': 'unknown'}, {'transport': 'graph'}, {'transport': 'smtp', 'SMTP': 5}):
            settings['email'] = self.profile['email']
            Path(self.folder.name, 'mail.json').write_text(json.dumps(settings))
            with self.assertRaises(errors.Oops):
                tracker.send_all(self.state)

    def test_trust_file_rejects_directories_and_network_paths_before_saving(self):
        for path in (self.folder.name, '//files.example.invalid/share/ca.pem'):
            with mock.patch.object(prompts, 'read_prompt', side_effect=[''] * 6 + [path]), \
                    mock.patch.object(mailsettings, 'context', side_effect=AssertionError), \
                    self.assertRaisesRegex(errors.Oops, 'local PEM'):
                mailsettings.configure(self.profile, 'bridge', False)
            self.assertEqual(mailsettings.load(), {})

    def test_setup_validates_the_local_certificate_before_saving(self):
        certificate = Path(self.folder.name, 'test.pem')
        certificate.write_text('test certificate')
        with mock.patch('os.path.expanduser', side_effect=lambda p: self.folder.name if p == '~' else p), \
                mock.patch.object(prompts, 'read_prompt', side_effect=[''] * 6 + [str(certificate)]), \
                mock.patch.object(mailsettings, 'context') as check:
            mailsettings.configure(self.profile, 'bridge', False)
        check.assert_called_once()
        self.assertEqual(mailsettings.load()['ca'], str(certificate.resolve()))

    def test_sending_server_accepts_a_port_without_saving_it(self):
        tracker.prepare(self.state, 1)
        tracker.accept_letters_warning(self.state)
        seen, server, no_wait = self.mail_server()
        with server, no_wait, mock.patch.dict(os.environ), contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(prompts, 'read_prompt', side_effect=['127.0.0.1:1025', self.mail_password]):
            commands.do_send(self.state)
        self.assertEqual(seen['host'], ('127.0.0.1', 1025))
        self.assertFalse(mailsettings.load(self.profile))

    def test_imap_starttls_fails_closed_and_restores_socket_timeout(self):
        before = socket.getdefaulttimeout()
        for answer in (('NO', []), ssl.SSLCertVerificationError('untrusted')):
            with mock.patch.dict(os.environ, {'FDB_IMAP_HOST': '127.0.0.1:1143', 'FDB_IMAP_SECURITY': 'starttls'}):
                connect = mock.Mock()
                box = connect.return_value
                box.starttls.side_effect = [answer]
                with self.assertRaises(errors.Oops) as problem:
                    inbound.inbox(self.state, self.mail_password, connect)
                self.assertIn('certificate' if isinstance(answer, Exception) else 'STARTTLS', str(problem.exception))
                box.login.assert_not_called()
                box.shutdown.assert_called_once()
                self.assertEqual(socket.getdefaulttimeout(), before)

    def test_verified_custom_tls_and_invalid_settings(self):
        with mock.patch.dict(os.environ, {'FDB_SMTP_HOST': 'smtp.example.org:1025', 'FDB_IMAP_PORT': '1993',
                                          'FDB_MAIL_CA_FILE': 'local.crt'}), mock.patch.object(ssl, 'create_default_context') as context:
            options = mailsettings.endpoint(self.profile, 'IMAP')
            self.assertEqual((options['host'], options['port'], options['implicit']), ('imap.example.org', 1993, True))
            connect = mock.Mock()
            inbound.reach(connect, options['host'], options)
            context.return_value.load_verify_locations.assert_called_once_with(cafile='local.crt')
            connect.assert_called_once_with('imap.example.org', 1993, ssl_context=context.return_value)
        for key, value in [('IMAP_PORT', '0'), ('IMAP_PORT', '65536'), ('IMAP_SECURITY', 'plain'), ('SMTP_HOST', 'user@example.com:25'),
                           ('SMTP_HOST', 'localhost:'), ('SMTP_HOST', '127.0.0.1:bad'), ('SMTP_SECURITY', 'none')]:
            with mock.patch.dict(os.environ, {'FDB_' + key: value}), self.assertRaises(errors.Oops):
                mailsettings.endpoint(self.profile, key.split('_')[0])
        self.assertEqual(mailsettings.server('[::1]:1143', 'IMAP'), ('::1', '1143'))
        self.assertIn('Bridge', outbound.explain(ssl.SSLCertVerificationError()))

    def test_auto_uses_the_keychain_only_by_request_and_never_falls_back_to_a_file(self):
        with mock.patch.object(prompts, 'read_prompt', side_effect=[''] * 7 + [self.mail_password, '']), \
                mock.patch.object(vault, 'access', side_effect=errors.Oops('locked')), self.assertRaises(errors.Oops):
            mailsettings.configure(self.profile, 'bridge', True)
        self.assertFalse(mailsettings.load(self.profile))
        settings = {'email': self.profile['email'], 'transport': 'smtp', 'SMTP': {'server': 'smtp.example.com'}}
        tracker.accept_letters_warning(self.state)
        seen, server, no_wait = self.mail_server()
        with mock.patch.object(vault, 'access', return_value=json.dumps({'SMTP': self.mail_password})), server, no_wait, \
                mock.patch('fuck_data_brokers.roster.load_brokers', return_value={'new': 0}):
            mailsettings.save(settings, 'fake')
            self.assertEqual(len(tracker.routine(self.state, 1, send=True)['sent']), 1)
        self.assertEqual(seen['login'][1], self.mail_password)
