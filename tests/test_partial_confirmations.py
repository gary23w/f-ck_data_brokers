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
        self.assertIsNone(result['answer'])
        result = replies.read_reply(self.state, self.request['ref'], 'Your information for a****n@example.com has been deleted from our systems.')
        self.assertEqual(result['answer']['kind'], 'partial')
        self.assertIn(SECOND + ' and ' + THIRD, result['answer']['body'])

    def test_no_follow_up_when_every_address_is_covered_or_none_is_named(self):
        for text in (EMAIL, 'Your information has been deleted from our systems.',
                     'We have deleted the records held under ' + FIRST + ', ' + SECOND + ' and ' + THIRD + '.'):
            self.request.update(state='sent', answers=[])
            result = replies.read_reply(self.state, self.request['ref'], text)
            self.assertIsNone(result['answer'], text)
        self.assertEqual(records.unsent(self.state), [])

    def test_the_sender_line_of_a_quoted_letter_names_no_address(self):
        # Their mail program writes your address above your quoted letter. Read as the broker's words, nearly every
        # confirmation that quoted the letter got a follow-up about the other addresses.
        for quote in ('On Sat, Dec 05, 2026 at 9:14 PM <{0}> wrote:', 'On 2026-12-06 12:02, {0} wrote:',
                      '-----Original Message-----\nFrom: {0} <{0}>\nSent: Sunday, December 6, 2026 2:08 PM\nTo: privacy@broker.example',
                      'From: [{0}]\nSent: 12/5/2026 2:07 PM', 'From: Avery <{0}<mailto:{0}>>\nDate: Sunday, December 6, 2026 at 12:01 PM',
                      'Von: {0} <{0}>\nGesendet: Dienstag, 8. Dezember 2026 20:05', 'Am 09.12.2026 um 20:03 schrieb {0}:',
                      'Le jeu. 10 déc. 2026 à 20:01, <{0}> a écrit :', 'Il 10/12/2026 20:01, {0} ha scritto:',
                      'Da: {0} <{0}>\nInviato: giovedì 10 dicembre 2026 20:01', 'De: [{0}]\nEnviado: 9/12/2026, 20:01',
                      'Från: {0} <{0}>\nSkickat: den 15 december 2026 20:00\n[You don\'t often get email from {0}. Learn why]'):
            quoted = '\n\n' + quote.format(FIRST) + '\n'
            self.request.update(state='sent', answers=[])
            result = replies.read_reply(self.state, self.request['ref'], 'Your information has been deleted from our systems.' + quoted)
            self.assertEqual((result['kind'], result['answer'], self.request['state']), ('done', None, 'done'), quote)
            # An address the broker names itself still counts, whatever is quoted under it.
            self.request.update(state='sent', answers=[])
            result = replies.read_reply(self.state, self.request['ref'], FIRST_ONLY + quoted)
            self.assertEqual(result['answer']['kind'], 'partial', quote)
            records.clear_mail(self.state, lambda item: True, sent=False)

    def test_a_footer_saying_where_the_mail_was_sent_names_no_address(self):
        # Issue 199: a mailing program's footer repeats the address the reply was delivered to. Read as the broker's
        # words, a plain confirmation got a follow-up about the other addresses.
        for footer in ('This email was sent to {0}.', 'This message was sent to <{0}> by Example Broker, 1 Sample Street.',
                       'This email was intended for {0}. Unsubscribe or manage your preferences.'):
            self.request.update(state='sent', answers=[])
            result = replies.read_reply(self.state, self.request['ref'], 'Your information has been deleted from our systems.\n\n' + footer.format(FIRST))
            self.assertEqual((result['kind'], result['answer'], self.request['state']), ('done', None, 'done'), footer)
            # An address the broker names itself still counts, whatever the footer says.
            self.request.update(state='sent', answers=[])
            result = replies.read_reply(self.state, self.request['ref'], FIRST_ONLY + '\n\n' + footer.format(FIRST))
            self.assertEqual(result['answer']['kind'], 'partial', footer)
            records.clear_mail(self.state, lambda item: True, sent=False)

    def test_one_address_given_is_never_partial(self):
        profile = dict(self.state['profile'], email2=FIRST)
        self.assertEqual(replies.left_out(profile, FIRST_ONLY, self.request["body"]), [])

    def test_a_receipt_does_not_confirm_any_address(self):
        reply = 'We have received your privacy request from ' + FIRST + '. Your ticket number is 48213.'
        result = replies.read_reply(self.state, self.request['ref'], reply)
        self.assertEqual((result['answer'], self.request['state']), (None, 'acknowledged'))
        self.assertEqual(records.unsent(self.state), [])

    def test_quoted_follow_up_cannot_close_the_request(self):
        ref = self.request['ref']
        result = replies.read_reply(self.state, ref, 'We hold no record of you. We checked ' + FIRST + '.')
        self.assertEqual(result['kind'], 'no_record')
        tracker.mark_sent(self.state, [ref])
        reply = 'Thank you, we are looking into this.\n> ' + result['answer']['body'].replace('\n', '\n> ')
        self.assertIsNone(replies.read_reply(self.state, ref, reply)['answer'])
        self.assertEqual(self.request['state'], 'answered')

    def test_a_new_address_never_goes_to_an_old_broker(self):
        self.state['profile']['email2'] = FIRST + ', new@example.org'
        self.assertIsNone(replies.read_reply(self.state, self.request['ref'], FIRST_ONLY)['answer'])
        self.assertEqual(records.unsent(self.state), [])
        self.assertFalse(replies.names_address(FIRST + '.invalid', FIRST))
