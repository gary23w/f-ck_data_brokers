"""AI providers: a separate, named-only GDPR erasure and training-objection workflow."""

import contextlib
import io
import json
from pathlib import Path

from fuck_data_brokers import commands, errors, kinds, mcp_server, registry, roster, storage, templates, tracker

from .support import FdbCase


class AIProviderTests(FdbCase):
    def load_ai(self, place='eu'):
        registry.APPS_LIST = self.platforms
        old = json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))
        data, _ = registry.gather(old, fetcher=lambda url, known=None: (None, known))
        found = registry.usable(data['brokers'])
        self.person(place)
        roster.take(self.state, found)
        return found

    def test_shipped_ai_list_is_separate_and_never_automatic(self):
        found = self.load_ai()
        ai = {key: broker for key, broker in found.items() if key.startswith('ai-')}
        self.assertEqual(set(ai), {'ai-anthropic', 'ai-mistral-ai', 'ai-openai'})
        bundled = json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']
        for key, broker in ai.items():
            self.assertIn(key, bundled)
            self.assertTrue(broker['ai'])
            self.assertEqual(broker['only'], ['eu'])
            self.assertEqual(broker['source'], 'AI provider, read on its own pages')
            self.assertEqual(kinds.kind(key, broker), 'ai-provider')
        self.assertEqual({item['name'] for item in roster.ai_providers(self.state)},
                         {'Anthropic', 'Mistral AI', 'OpenAI'})
        self.assertEqual(tracker.prepare(self.state, 5, keys={'ai-anthropic'}), [])
        self.assertEqual(tracker.prepare(self.state, 5, keys={'ai-mistral-ai'}, forms=True), [])
        named = tracker.prepare(self.state, 5, 'Anthropic')
        self.assertEqual(len(named), 1)
        self.assertEqual(named[0]['broker'], 'ai-anthropic')
        with contextlib.redirect_stdout(io.StringIO()) as shown:
            commands.do_ai(self.state, 'Anthropic')
        self.assertIn('letters --match \\"Anthropic\\"', shown.getvalue())
        storage.save(self.state)
        result = mcp_server.call_tool('fdb_ai', {'text': 'Anthropic'})
        self.assertEqual([item['name'] for item in result['providers']], ['Anthropic'])

    def test_letter_demands_erasure_and_training_objection_even_with_everything(self):
        self.load_ai()
        request = tracker.prepare(self.state, 1, 'Anthropic', everything=True)[0]
        body = request['body']
        self.assertIn('Article 17', request['subject'])
        self.assertIn('training data', request['subject'])
        self.assertIn('I request examination', body)
        self.assertIn('Article 21(1)', body)
        self.assertIn('Article 7(3)', body)
        self.assertIn('training, fine-tuning, evaluation', body)
        self.assertIn('derived datasets', body)
        self.assertIn('Umber Finch', body)
        self.assertIn('Article 19', body)
        self.assertIn('does not ask you to close my account', body)
        self.assertNotIn('This request covers everything', body)
        self.assertNotIn('closes the account and cannot be undone', body)
        self.assertIn(self.state['brokers']['ai-anthropic']['email'], Path(request['draft']).read_text(encoding='utf-8'))
        broker = self.state['brokers']['ai-anthropic']
        profile = self.state['profile']
        self.assertEqual(templates.first_letter(profile, broker, 'gdpr', 'req-ai-test', True),
                         templates.first_letter(profile, broker, 'gdpr', 'req-ai-test', False))

    def test_ai_requests_are_gdpr_only(self):
        self.load_ai('california')
        self.assertEqual(tracker.prepare(self.state, 5, 'Anthropic'), [])
        self.assertEqual(tracker.prepare_forms(self.state, 5, 'Mistral AI'), [])
        with self.assertRaises(errors.Oops):
            templates.ai_letter(self.state['profile'], self.state['brokers']['ai-anthropic'], 'ccpa', 'req-ai-test')
        with self.assertRaises(errors.Oops):
            templates.form_text(self.state['profile'], 'ccpa', 'req-ai-test', 'ai-mistral-ai')

    def test_form_only_ai_provider_gets_the_same_erasure_request(self):
        self.load_ai()
        made = tracker.prepare_forms(self.state, 1, 'Mistral AI')
        self.assertEqual(len(made), 1)
        request = made[0]
        self.assertEqual(request['broker'], 'ai-mistral-ai')
        self.assertEqual(request['via'], 'form')
        self.assertIn('Article 17', request['body'])
        self.assertIn('Article 21(1)', request['body'])
        self.assertNotIn('Umber Finch', request['body'])
        self.assertIn('not a request to close my account', request['body'])
        self.assertNotIn('This request covers everything', request['body'])
