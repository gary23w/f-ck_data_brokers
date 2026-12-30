"""Regression tests for the AI-provider review findings."""

import json
import os
from unittest import mock

from fuck_data_brokers import laws, mcp_server, registry, roster, storage, tracker

from .support import FdbCase


class AIRegressionTests(FdbCase):
    def load_ai(self, place='eu'):
        registry.APPS_LIST = self.platforms
        old = json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))
        data, _ = registry.gather(old, fetcher=lambda url, known=None: (None, known))
        found = registry.usable(data['brokers'])
        self.person(place)
        roster.take(self.state, found)
        return found

    def test_scheduled_send_never_sends_ai(self):
        self.load_ai()
        tracker.prepare(self.state, 1, 'Anthropic')
        seen, server, no_wait = self.mail_server()
        with server, no_wait, mock.patch.dict(os.environ, {'FDB_SMTP_HOST': 'mail.example.org'}):
            tracker.send_all(self.state, scheduled=True, password='app-password-for-test')
        self.assertEqual(seen['messages'], [])

    def test_ai_requires_an_exact_name_even_with_type_registered_and_mcp(self):
        self.load_ai()
        self.assertEqual(tracker.prepare(self.state, 5, 'i', kind='ai-provider'), [])
        self.assertEqual(tracker.prepare(self.state, 5, 'i', registered=True, kind='ai-provider'), [])
        self.assertEqual(tracker.prepare_forms(self.state, 5, 'i', kind='ai-provider'), [])
        storage.save(self.state)
        result = mcp_server.call_tool('fdb_write_letters', {'match': 'i', 'type': 'ai-provider'})
        self.assertEqual(result['written'], 0)
        made = tracker.prepare(self.state, 1, 'Anthropic')
        self.assertEqual(len(made), 1)

    def test_ai_opt_out_requires_the_exact_name(self):
        self.load_ai()
        roster.skip_brokers(self.state, 'i')
        self.assertFalse(any(key.startswith('ai-') for key in self.state['skip']))
        roster.skip_brokers(self.state, 'Anthropic')
        self.assertIn('ai-anthropic', self.state['skip'])

    def test_openai_is_an_alias_not_a_second_active_broker(self):
        raw = json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']
        self.assertEqual(raw['app-openai'].get('same_as'), 'ai-openai')
        self.load_ai()
        active = {key: broker for key, broker in self.state['brokers'].items()
                  if 'openai' in key and not broker.get('same_as')}
        self.assertEqual(set(active), {'ai-openai'})

    def test_openai_history_migrates_without_blocking_a_new_ai_request(self):
        self.load_ai()
        raw = json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']
        self.state['brokers']['app-openai'] = raw['app-openai']
        self.state['requests']['req-old-openai'] = {
            'ref': 'req-old-openai', 'broker': 'app-openai', 'law': 'gdpr', 'state': 'sent',
            'subject': 'Old request', 'body': 'Old body', 'sent_at': 1, 'due_at': 0, 'answers': [],
        }
        self.state['requests']['req-old-unsent'] = {
            'ref': 'req-old-unsent', 'broker': 'app-openai', 'law': 'gdpr', 'state': 'draft',
            'subject': 'Old draft', 'body': 'Old draft', 'sent_at': 0, 'due_at': 0, 'answers': [],
        }
        roster.load_brokers(self.state)
        self.assertNotIn('app-openai', self.state['brokers'])
        self.assertEqual(self.state['requests']['req-old-openai']['broker'], 'ai-openai')
        self.assertTrue(self.state['requests']['req-old-openai']['migrated_from_app'])
        self.assertNotIn('req-old-unsent', self.state['requests'])
        made = tracker.prepare(self.state, 1, 'OpenAI')
        self.assertEqual(len(made), 1)

    def test_all_eu_eea_places_cover_ai_requests(self):
        self.load_ai('germany')
        self.assertEqual(len(laws.EU_PLACES), 31)  # generic EU choice + 27 member states + 3 EEA states
        broker = self.state['brokers']['ai-anthropic']
        for place in laws.EU_PLACES:
            with self.subTest(place=place):
                self.assertIn(place, laws.PLACES)
                self.assertIn(laws.PLACES[place][1], laws.GDPR_LAWS)
                self.assertTrue(laws.covers(place, broker))
        self.assertEqual(len(tracker.prepare(self.state, 1, 'Anthropic')), 1)

    def test_spain_is_supported_by_the_ai_letter(self):
        self.load_ai('spain')
        made = tracker.prepare(self.state, 1, 'Anthropic')
        self.assertEqual(len(made), 1)
        self.assertIn('Article 17', made[0]['body'])

    def test_ai_form_does_not_silently_convert_to_email_on_refresh(self):
        self.load_ai()
        made = tracker.prepare_forms(self.state, 1, 'Mistral AI')
        self.assertEqual(len(made), 1)
        found = {key: dict(broker) for key, broker in self.state['brokers'].items()}
        found['ai-mistral-ai']['email'] = 'privacy@mistral.example.com'
        roster.take(self.state, found)
        self.assertEqual(made[0]['via'], 'form')

    def test_mcp_ai_returns_the_right_action_for_form_only_provider(self):
        self.load_ai()
        result = mcp_server.call_tool('fdb_ai', {'text': 'Mistral AI'})
        item = result['providers'][0]
        self.assertEqual(item['mcp_action'], 'fdb_forms')
