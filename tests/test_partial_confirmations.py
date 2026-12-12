"""A confirmation that names only some of the addresses a broker was given: one follow-up, naming only the others."""

from fuck_data_brokers import person, records, replies, roster, tracker

from .support import REGISTRY, FdbCase

FIRST, SECOND, THIRD = 'avery.exampleton@example.com', 'avery@work.example', 'a.e@example.org'
WRITING_FROM = 'requests@privacy.example'

# Real replies, with the names and addresses taken out. A broker's confirmation page, opened from its link:
PAGE = ('Request confirmed\nThank you. Your data removal request for a**************n@example.com is confirmed. We will not sell or share '
        'the information we hold under that address, and we will delete it no later than one month after the day we received your request.')
# The same broker's email a few minutes later, which names only the address the letter came from, and says the rest is covered:
EMAIL = ('Hello,\nWe have received your request to remove your information from our database, and we are acting on it. Thank you for '
         'confirming it. There is nothing more you need to do.\nWe will delete the information we hold under your email address, '
         + WRITING_FROM + '. We will complete your request no later than one month after the day we received it.\nEverything in this '
         'letter applies in the same way to the other email addresses you named in your message.')
# A broker that names only the first address, though it may have deleted everything:
FIRST_ONLY = 'Your information has been deleted from our systems. The records held under ' + FIRST + ' were removed on 2 December.'


class PartialConfirmationTests(FdbCase):
    def setUp(self):
        super().setUp()
        person.set_profile(self.state, 'Avery Exampleton', WRITING_FROM, 'Sampleville', 'CA', 'USA', 'california',
                           ', '.join([FIRST, SECOND, THIRD]), True)
        roster.import_registry(self.state, REGISTRY)
        ref = tracker.prepare(self.state, 1)[0]['ref']
        tracker.mark_sent(self.state, [ref])
        self.request = self.state['requests'][ref]

    def test_addresses_are_found_written_out_or_masked(self):
        self.assertTrue(replies.names_address('records under Avery.Exampleton@Example.com.', FIRST))
        self.assertTrue(replies.names_address(PAGE, FIRST))
        self.assertFalse(replies.names_address(PAGE, THIRD))  # same first and last letter is not enough on another domain
        self.assertFalse(replies.names_address('write to xavery@work.example', SECOND))

    def test_naming_only_the_first_address_asks_about_the_others_once(self):
        result = replies.read_reply(self.state, self.request['ref'], FIRST_ONLY)
        self.assertEqual((result['kind'], self.request['state']), ('done', 'answered'))
        body = result['answer']['body']
        self.assertIn(SECOND, body)
        self.assertIn(THIRD, body)
        self.assertNotIn(FIRST, body)  # only the addresses the reply left out
        self.assertNotIn(WRITING_FROM, body)
        self.assertEqual([item['label'] for item in self.state['mail']], ['answer-partial'])
        # Their next "done", after the follow-up went, closes it: one follow-up, never a loop.
        records.clear_mail(self.state, lambda item: item['ref'] == self.request['ref'])
        again = replies.read_reply(self.state, self.request['ref'], FIRST_ONLY)
        self.assertEqual((again['answer'], self.request['state']), (None, 'done'))

    def test_a_masked_address_on_a_confirmation_page(self):
        result = replies.read_reply(self.state, self.request['ref'], PAGE)
        self.assertEqual(result['kind'], 'received')
        self.assertEqual(result['answer']['kind'], 'partial')
        self.assertIn(SECOND + ' and ' + THIRD, result['answer']['body'])

    def test_no_follow_up_when_every_address_is_covered_or_none_is_named(self):
        for text in (EMAIL, 'Your information has been deleted from our systems.',
                     'We have deleted the records held under ' + FIRST + ', ' + SECOND + ' and ' + THIRD + '.'):
            self.request.update(state='sent', answers=[])
            result = replies.read_reply(self.state, self.request['ref'], text)
            self.assertIsNone(result['answer'], text)
        self.assertEqual(records.unsent(self.state), [])

    def test_one_address_given_is_never_partial(self):
        profile = dict(self.state['profile'], email2=FIRST)
        self.assertEqual(replies.left_out(profile, FIRST_ONLY), [])
