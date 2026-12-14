"""Avoiding new app-* platform letters and forms (such as app-x-twitter) across CLI, menu, MCP, and pipeline."""

import contextlib
import io
import json
from pathlib import Path
from unittest import mock

from fuck_data_brokers import cli, errors, mcp_server, menu, pages, prompts, records, registry, replies, roster, storage, tracker

from .support import FdbCase


class AvoidAppsTests(FdbCase):
    def add_sample_platforms(self):
        self.state['brokers'].update({
            'app-x-twitter': {
                'name': 'X (Twitter)',
                'email': '',
                'website': 'https://x.example.com',
                'rights_url': 'https://x.example.com/forms/privacy',
                'delete_url': 'https://x.example.com/deactivate',
                'export_url': 'https://x.example.com/archive',
                'source': 'platform, read on its own pages',
            },
            'app-discord': {
                'name': 'Discord',
                'email': 'privacy@discord.example.com',
                'website': 'https://discord.example.com',
                'rights_url': 'https://discord.example.com/privacy',
                'delete_url': 'https://discord.example.com/delete',
                'export_url': 'https://discord.example.com/export',
                'source': 'platform, read on its own pages',
            },
            'app-spotify': {
                'name': 'Spotify',
                'email': 'privacy@spotify.example.com',
                'website': 'https://spotify.example.com',
                'rights_url': 'https://spotify.example.com/privacy',
                'source': 'platform, read on its own pages',
            },
            'ca-social-data': {
                'name': 'Social Data Broker LLC',
                'email': 'privacy@socialdata.example.com',
                'website': 'https://socialdata.example.com',
                'rights_url': 'https://socialdata.example.com/privacy',
                'source': 'california registry',
            },
            'ca-x-data': {
                'name': 'X Data Form Broker LLC',
                'email': '',
                'website': 'https://xdataform.example.com',
                'rights_url': 'https://xdataform.example.com/optout',
                'source': 'california registry',
            },
        })

    def test_persistent_avoid_apps_blocks_new_requests_and_preserves_sent_requests(self):
        self.person('california')
        self.add_sample_platforms()

        # Default behavior: naming an app-* with --match writes to it.
        self.assertEqual([r['broker'] for r in tracker.prepare(self.state, 10, 'Discord')], ['app-discord'])
        self.assertEqual([r['broker'] for r in tracker.prepare_forms(self.state, 10, 'X (Twitter)')], ['app-x-twitter'])
        # Sent app request with a queued answer waiting to go.
        sent_app = tracker.prepare(self.state, 10, 'Spotify')[0]
        tracker.mark_sent(self.state, [sent_app['ref']])
        replies.read_reply(self.state, sent_app['ref'], 'Please send a copy of your passport.')
        self.assertEqual([m['label'] for m in self.state['mail']], ['answer-wants_id'])

        # Turning app emails OFF discards only the 2 unsent drafts; the sent request and its queued answer carry on.
        done = roster.app_policy(self.state, True)
        self.assertTrue(done['avoid_apps'])
        self.assertFalse(done['written_to'])
        self.assertEqual(done['platforms'], 3)
        self.assertEqual(done['with_email'], 2)
        self.assertEqual(done['removed_drafts'], 2)
        self.assertEqual([r['broker'] for r in self.state['requests'].values()], ['app-spotify'])
        self.assertEqual([m['label'] for m in self.state['mail']], ['answer-wants_id'])
        self.assertIn(sent_app['ref'], [i['ref'] for i in records.unsent(self.state)])
        self.assertIn(sent_app['ref'], Path(pages.write_send_page(self.state)).read_text(encoding='utf-8'))

        # Marking all sent records the queued answer for the already-sent app-* request.
        self.assertEqual(tracker.record_sent(self.state, ['all']), [sent_app['ref'] + ' (answer-wants_id)'])
        self.assertEqual(self.state['mail'], [])

        # Overdue already-sent app-* requests still get chased/reminded while apps are off.
        self.state['requests'][sent_app['ref']]['due_at'] = 1
        chased = tracker.chase(self.state)
        self.assertEqual([item['ref'] for item in chased['reminders']], [sent_app['ref']])

        # An already-sent app-* request that moved to a form can still use form_demands_id.
        self.state['requests'][sent_app['ref']].update(state='form', via='form')
        self.assertEqual(tracker.form_demands_id(self.state, sent_app['ref'])['kind'], 'wants_id')

        # Partial and exact --match never write new requests to any app-* entry while non-app brokers still work.
        self.assertEqual(tracker.prepare(self.state, 10, 'Discord'), [])
        self.assertEqual(tracker.prepare_forms(self.state, 10, 'X (Twitter)'), [])
        self.assertEqual([r['broker'] for r in tracker.prepare(self.state, 10, 'Social Data')], ['ca-social-data'])
        self.assertEqual([r['broker'] for r in tracker.prepare_forms(self.state, 10, 'X Data Form')], ['ca-x-data'])

        # Defense-in-depth: stray unsent app-* drafts (sent_at == 0) are excluded from sending/forms/redraft.
        self.state['requests']['req-stray01'] = {
            'ref': 'req-stray01', 'broker': 'app-discord', 'law': 'ccpa', 'state': 'draft',
            'subject': 'Subj', 'body': 'Body', 'sent_at': 0, 'due_at': 0, 'answers': [],
        }
        self.state['requests']['req-stray02'] = {
            'ref': 'req-stray02', 'broker': 'app-x-twitter', 'law': 'ccpa', 'state': 'form', 'via': 'form',
            'subject': 'Subj', 'body': 'Body', 'sent_at': 0, 'due_at': 0, 'answers': [],
        }
        self.assertNotIn('req-stray01', [i['ref'] for i in records.unsent(self.state)])
        send_html = Path(pages.write_send_page(self.state)).read_text(encoding='utf-8')
        self.assertNotIn('req-stray01', send_html)
        self.assertNotIn('Discord', send_html)
        with self.assertRaises(errors.Oops):
            tracker.form_demands_id(self.state, 'req-stray02')
        social_ref = next(r['ref'] for r in self.state['requests'].values() if r['broker'] == 'ca-social-data')
        recorded = tracker.record_sent(self.state, ['all'])
        self.assertIn(social_ref, recorded)
        self.assertNotIn('req-stray01', recorded)
        self.assertEqual(self.state['requests']['req-stray01']['state'], 'draft')
        tracker.redraft(self.state)
        self.assertNotIn('req-stray01', self.state['requests'])
        self.assertNotIn('req-stray02', self.state['requests'])

    def test_status_find_apps_and_load_brokers_reflect_avoid_apps(self):
        self.person('california')
        self.add_sample_platforms()
        self.assertIn('only when named with --match', tracker.status(self.state)['app_platforms'])
        self.assertIn('written to only when named', roster.find_brokers(self.state, 'Discord')['brokers'][0]['status'])

        roster.app_policy(self.state, True)
        self.assertIn('excluded; no app-* emails or forms', tracker.status(self.state)['app_platforms'])
        self.assertIn('excluded while app emails are off', roster.find_brokers(self.state, 'Discord')['brokers'][0]['status'])
        apps_view = roster.apps(self.state, 'X')
        self.assertEqual(len(apps_view), 1)
        self.assertEqual(apps_view[0]['name'], 'X (Twitter)')
        self.assertIn('app-* emails are off', apps_view[0]['letter'])
        self.assertTrue(apps_view[0]['their_privacy_page'].startswith('https://'))
        self.assertTrue(apps_view[0]['download_your_data_first'].startswith('https://'))

        # Shipped platforms.json integration and load_brokers cleanup
        registry.APPS_LIST = self.platforms
        with mock.patch.object(registry, 'SOURCES', [dict(source, least=1, url='') for source in registry.SOURCES]):
            roster.load_brokers(self.state)
        self.assertIn('app-x-twitter', self.state['brokers'])
        self.assertEqual(tracker.prepare(self.state, 100, 'Discord'), [])
        self.assertEqual(tracker.prepare_forms(self.state, 100, 'X (Twitter)'), [])

    def test_cli_apps_commands_and_match_hints(self):
        self.person('california')
        self.add_sample_platforms()
        storage.save(self.state)

        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(['apps', 'off']), 0)
        self.assertIn('App platforms (app-*): OFF', out.getvalue())
        self.assertIn('Requests already sent carry on.', out.getvalue())
        self.assertTrue(roster.apps_avoided(storage.load()))

        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(['letters', '--match', 'Discord']), 0)
        self.assertIn('Skipped app-* platform (app-* platforms are turned off; run "apps on" to allow named ones): Discord.', out.getvalue())

        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(['forms', '--match', 'X (Twitter)']), 0)
        self.assertIn('Skipped app-* platform (app-* platforms are turned off; run "apps on" to allow named ones): X (Twitter).', out.getvalue())

        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(['apps', 'Twitter']), 0)
        self.assertIn('App platforms (app-*): OFF', out.getvalue())
        self.assertIn('X (Twitter)', out.getvalue())

        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(['apps', '--on']), 0)
        self.assertIn('App platforms (app-*): ON', out.getvalue())
        self.assertFalse(roster.apps_avoided(storage.load()))

        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(['apps', '--off']), 0)
        self.assertTrue(roster.apps_avoided(storage.load()))

        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(['apps', '--off', '--on']), 1)
        self.assertIn('not both', out.getvalue())

        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(['apps', '--off', 'Twitter']), 1)
        self.assertIn('by itself', out.getvalue())

    def test_interactive_menu_apps_shows_pages_first_then_toggles(self):
        self.person('california')
        self.add_sample_platforms()
        storage.save(self.state)
        apps_num = str([key for key, _, _ in menu.MENU].index('apps') + 1)

        # Pressing Enter leaves setting unchanged, after showing platform pages first.
        out = io.StringIO()
        seen_prompts = []
        replies_iter = iter([apps_num, '', EOFError])

        def fake_prompt(prompt=''):
            seen_prompts.append(prompt)
            value = next(replies_iter)
            if isinstance(value, type) and issubclass(value, BaseException):
                raise value
            return value

        with mock.patch.object(prompts, 'read_prompt', side_effect=fake_prompt), contextlib.redirect_stdout(out):
            menu.menu()
        text = out.getvalue()
        self.assertIn('https://x.example.com/forms/privacy', text)
        self.assertLess(text.index('X (Twitter)'), text.index('Right now: app-* platforms'))
        self.assertTrue(any('Allow writing to app-* platforms' in p for p in seen_prompts))
        self.assertFalse(roster.apps_avoided(storage.load()))

        # Answering "n" turns app-* emails OFF; answering "y" turns them back ON.
        out = io.StringIO()
        with mock.patch.object(prompts, 'read_prompt', side_effect=[apps_num, 'n', EOFError]), contextlib.redirect_stdout(out):
            menu.menu()
        self.assertIn('App platforms (app-*): OFF', out.getvalue())
        self.assertTrue(roster.apps_avoided(storage.load()))

        out = io.StringIO()
        with mock.patch.object(prompts, 'read_prompt', side_effect=[apps_num, 'y', EOFError]), contextlib.redirect_stdout(out):
            menu.menu()
        self.assertIn('avoiding all app-* platforms', out.getvalue())
        self.assertIn('App platforms (app-*): ON', out.getvalue())
        self.assertFalse(roster.apps_avoided(storage.load()))

    def test_mcp_apps_toggle(self):
        self.person('california')
        self.add_sample_platforms()
        storage.save(self.state)

        def call(tool, **args):
            result = mcp_server.mcp_reply({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': tool, 'arguments': args}})['result']
            return result['isError'], json.loads(result['content'][0]['text'])

        # Toggle via fdb_apps
        err, res = call('fdb_apps', on='no')
        self.assertFalse(err)
        self.assertTrue(res['avoid_apps'])
        self.assertEqual(len(res['platforms']), 3)
        self.assertTrue(roster.apps_avoided(storage.load()))

        err, res = call('fdb_status')
        self.assertFalse(err)
        self.assertIn('excluded; no app-* emails or forms', res['app_platforms'])

        err, res = call('fdb_write_letters', match='Discord')
        self.assertFalse(err)
        self.assertEqual(res['written'], 0)

        err, res = call('fdb_forms', match='X (Twitter)')
        self.assertFalse(err)
        self.assertEqual(res['forms'], [])

        err, res = call('fdb_apps', on='yes')
        self.assertFalse(err)
        self.assertFalse(res['avoid_apps'])
        self.assertFalse(roster.apps_avoided(storage.load()))

        err, res = call('fdb_write_letters', match='Discord')
        self.assertFalse(err)
        self.assertEqual(res['written'], 1)
