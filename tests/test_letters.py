"""Letters: each place quotes its own law, and nothing beyond what the law says."""

import datetime
import email
import email.policy
from pathlib import Path
from unittest import mock

from fuck_data_brokers import laws, person, replies, roster, templates, tracker

from .support import FdbCase


class LetterTests(FdbCase):
    def test_where_it_works_lists_every_setup_choice(self):
        readme = (Path(__file__).resolve().parents[1] / 'README.md').read_text(encoding='utf-8')
        table = readme.split('## Where it works', 1)[1].split('## ', 1)[0]
        self.assertCountEqual([line.split('|')[1].strip() for line in table.splitlines() if line.startswith('| ')][1:],
                              [name for name, law in laws.PLACES.values()])

    def test_each_place_gets_its_own_law_and_the_letter_carries_no_street_address(self):
        cites = {'california': '1798.105', 'new_jersey': 'N.J.S.A. 56:8-166.10(a)(3)', 'virginia': 'section 59.1-577 A 3', 'minnesota': 'section 325M.14, subdivision 1, paragraph (d)', 'nebraska': 'section 87-1107(2)(c)', 'new_hampshire': 'RSA 507-H:4, I(c)', 'oregon': 'ORS 646A.574(1)(c)', 'delaware': 'section 12D-104(a)(3)', 'montana': 'MCA 30-14-2808(1)(c)', 'iowa': 'section 715D.3(1)(b)', 'texas': 'section 541.051(b)(3)', 'utah': 'section 13-61-201(2)', 'indiana': 'Ind. Code 24-15-3-1(b)(3)', 'kentucky': 'KRS 367.3615(2)(c)', 'maryland': 'section 14-4705(b)(4)', 'rhode_island': 'section 6-48.1-5(e)(2)', 'colorado': 'C.R.S. 6-1-1306(1)(d)', 'connecticut': 'section 42-518(a)(3)', 'tennessee': 'Tenn. Code Ann. 47-18-3304(a)(2)(C)', 'us_other': 'my state of residence', 'quebec': 'section 28.1', 'canada_other': 'Principle 4.3.8', 'eu': 'Article 17(1) of the General Data Protection Regulation',
                 'uk': 'UK General Data Protection Regulation', 'brazil': 'Law No. 13,709/2018', 'australia': 'Australian Privacy Principle 7.6', 'new_zealand': 'Privacy Act 2020',
                 'switzerland': 'Article 30 paragraph 2 letter b', 'mexico': 'Article 24 of Mexico', 'south_africa': 'section 11(3)(b)', 'japan': 'Article 27, paragraph (2)',
                 'chile': 'Law No. 19.628', 'argentina': 'Law No. 25,326', 'colombia': 'Law 1581 of 2012', 'ecuador': 'Organic Law on Personal Data Protection',
                 'peru': 'Law No. 29733', 'uruguay': 'Law No. 18,331', 'israel': 'section 17F(b)', 'india': 'your privacy policy', 'turkey': '6698 sayılı', 'other': 'your privacy policy'}
        for place, cite in cites.items():
            state = {'profile': None, 'brokers': {}, 'requests': {}}
            person.set_profile(state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', place)
            roster.add_broker(state, 'Example Broker', 'privacy@broker.example.com')
            request = tracker.prepare(state)[0]
            self.assertIn(cite, request['body'], place)
            self.assertIn('This is my own request', request['body'])
            self.assertIn('Full legal name: Avery Exampleton', request['body'])
            self.assertIn('Location (no street address): Sampleville, CA, USA', request['body'])
            self.assertIn(request['ref'], request['subject'])
            self.assertTrue(Path(request['draft']).exists())
        self.assertEqual(set(laws.PLACES[p][1] for p in laws.PLACES), set(laws.LAW_TEXT), 'every place has a letter')
        self.assertEqual(set(laws.LAW_TEXT), set(laws.DEADLINE_DAYS) & set(laws.REGULATOR) & set(laws.LAW_NAME))

    def test_a_draft_opens_as_plain_text_in_any_mail_program(self):
        # Issue 53: a draft written as quoted-printable broke its long lines with "=", and a mail program that misread
        # those breaks showed "eras=re" and "=rticle". A draft is plain text, so every program shows each sentence whole.
        person.set_profile(self.state, 'Zoë Exampleton', 'zoe@example.com', 'Sampleville', '', 'Germany', 'eu')
        roster.add_broker(self.state, 'Example Broker', 'privacy@broker.example.com')
        request = tracker.prepare(self.state)[0]
        raw = Path(request['draft']).read_bytes()
        self.assertIn(laws.LAW_TEXT[laws.PLACES['eu'][1]].encode('utf-8'), raw)
        self.assertIn('Full legal name: Zoë Exampleton'.encode('utf-8'), raw)
        self.assertEqual(email.message_from_bytes(raw, policy=email.policy.default).get_content().rstrip('\n'), request['body'])

    def test_optional_location_components_are_independent_in_letters(self):
        profile = {'name': 'Avery Exampleton', 'email': 'avery@example.com'}
        self.assertFalse(any(line.startswith('  Location') for line in templates.details(profile)))
        for fields, expected in (({'country': 'Singapore'}, 'Singapore'),
                                 ({'city': 'Truro', 'region': 'Cornwall', 'country': 'UK'}, 'Truro, Cornwall, UK'),
                                 ({'city': '横浜市', 'country': '日本'}, '横浜市, 日本')):
            self.assertEqual(templates.details(dict(profile, **fields))[-1], '  Location (no street address): ' + expected)

    def test_a_request_with_no_law_behind_it_never_threatens_a_complaint(self):
        request = self.sent_request('other')
        replies.read_reply(self.state, request['ref'], 'Your request has been denied.')
        tracker.mark_sent(self.state, [request['ref']])
        again = replies.read_reply(self.state, request['ref'], 'Your request has been denied.')
        self.assertIsNone(again['answer'])
        self.assertIn('no complaint route configured', again['meaning'])

    def test_brazil_gets_its_own_law_and_no_deadline_is_claimed_that_the_law_does_not_set(self):
        self.assertEqual(laws.PLACES['brazil'], ('Brazil', 'lgpd'))
        self.assertEqual(list(laws.PLACES)[-1], 'other', 'the catch-all stays last')
        request = self.sent_request('brazil')
        for words in ('item IV', 'item VI', 'item IX', 'item VII', 'paragraph 2 of Article 18'):
            self.assertIn(words, request['body'])
        self.assertNotRegex(request['body'], r'within \d+ days|fifteen days|15 days', 'the law fixes no time for deletion, so the letter claims none')
        replies.read_reply(self.state, request['ref'], 'Your request has been denied.')
        tracker.mark_sent(self.state, [request['ref']])  # the answer went out; they refused again
        notice = replies.read_reply(self.state, request['ref'], 'Your request has been denied.')['answer']
        self.assertIn('Agência Nacional de Proteção de Dados (ANPD)', notice['body'])
        self.assertIn('gov.br/anpd', laws.REGULATOR['lgpd'][1])
        self.assertIn('edpb.europa.eu', laws.REGULATOR['gdpr'][1])

    def test_uk_eu_and_quebec_cite_current_provisions_and_regulators(self):
        uk = self.sent_request('uk')
        for words in ('UK General Data Protection Regulation', 'Data Protection Act 2018', 'Article 17(1)', 'Article 21(1) and 21(2)', 'Articles 12(3) and 12A', 'Article 19', 'Article 17(2)'):
            self.assertIn(words, uk['body'])
        self.assertNotIn('within one month of receipt', uk['body'])
        replies.read_reply(self.state, uk['ref'], 'Your request has been denied.')
        tracker.mark_sent(self.state, [uk['ref']])  # the answer went out; they refused again
        notice = replies.read_reply(self.state, uk['ref'], 'Your request has been denied.')['answer']
        self.assertIn('Information Commission\'s Office (ICO)', notice['body'])
        self.assertNotIn('Information Commissioner', notice['body'])
        self.assertIn('section 164A', laws.REGULATOR['uk_gdpr'][1])
        self.assertIn('ico.org.uk/make-a-complaint/data-protection-complaints/', laws.REGULATOR['uk_gdpr'][1])
        eu = self.sent_request('eu')
        self.assertIn('Article 19 requires you to communicate erasure to each recipient', eu['body'])
        self.assertIn('Article 17(2) requires reasonable steps to inform other controllers if you made the data public', eu['body'])
        quebec = self.sent_request('quebec')
        for words in ('section 28.1', 'section 28', 'section 32'):
            self.assertIn(words, quebec['body'])
        self.assertNotIn('sections 28 and 30', quebec['body'])
        self.assertIn('sections 42 and 43', laws.REGULATOR['quebec'][1])
        self.assertIn('CAI_FO_Rev_Examen_Mesentente.pdf', laws.REGULATOR['quebec'][1])
        self.assertNotIn('CAI_FO_Plainte_Citoyen.pdf', laws.REGULATOR['quebec'][1])

    def test_australia_quotes_the_rights_it_has_and_claims_no_right_to_erasure_it_lacks(self):
        self.assertEqual(laws.PLACES['australia'], ('Australia', 'au_privacy'))
        self.assertEqual(list(laws.PLACES)[-1], 'other', 'the catch-all stays last')
        request = self.sent_request('australia')
        for words in ('Privacy Act 1988 (Cth)', 'APP 7.7', 'free of charge', 'source of my personal information', 'section 6D(4)', 'APP 11.2', 'section 5B'):
            self.assertIn(words, request['body'])
        self.assertNotRegex(request['body'].lower(), r'right to (erasure|be forgotten|deletion)', 'Australian law gives no general right to erasure, so the letter claims none')
        self.assertEqual(laws.DEADLINE_DAYS['au_privacy'], 30)
        replies.read_reply(self.state, request['ref'], 'Your request has been denied.')
        tracker.mark_sent(self.state, [request['ref']])  # the answer went out; they refused again
        notice = replies.read_reply(self.state, request['ref'], 'Your request has been denied.')['answer']
        self.assertIn('Office of the Australian Information Commissioner (OAIC)', notice['body'])
        self.assertIn('oaic.gov.au/privacy/privacy-complaints', laws.REGULATOR['au_privacy'][1])
        person.set_profile(self.state, 'Sample Person', 'sample@example.com', 'Town', '', '', 'australia')
        steps = person.more(self.state)
        self.assertTrue(any('donotcall.gov.au' in step for step in steps) and any('idcare.org' in step for step in steps))
        self.assertTrue(all('National Do Not Call Registry' not in step and 'FTC' not in step for step in steps), 'no US advice for Australians')

    def test_new_zealand_asks_for_access_and_claims_no_right_to_erasure_it_lacks(self):
        self.assertEqual(laws.PLACES['new_zealand'], ('New Zealand', 'nz_privacy'))
        self.assertEqual(list(laws.PLACES)[-1], 'other', 'the catch-all stays last')
        request = self.sent_request('new_zealand')
        for words in ('Privacy Act 2020', 'principle 6(1) in section 22', 'Section 44(1)', 'not later than 20 working days', 'IPP 3A(1)', 'section 25A', 'IPP 11(1)', 'IPP 9', 'section 4(1)(b)', 'section 4(3)(b)'):
            self.assertIn(words, request['body'])
        self.assertNotRegex(request['body'].lower(), r'right to (erasure|be forgotten|deletion)', 'New Zealand law gives no general right to erasure, so the letter claims none')
        self.assertNotIn('General Data Protection Regulation', request['body'])
        self.assertNotIn('Privacy Act 1988', request['body'], 'New Zealand is not Australia')
        self.assertNotRegex(request['body'].lower(), r'free of charge|without charge', 'section 66 lets a private sector agency charge for making information available')
        self.assertIn('section 74(1)(a)', laws.REGULATOR['nz_privacy'][1])
        self.assertIn('30 working days', laws.REGULATOR['nz_privacy'][1])
        self.assertIn('69(4)(a)', laws.REGULATOR['nz_privacy'][1])
        self.assertEqual(tracker.first_wait('nz_privacy', 1797292800), 57)  # December 2026
        self.assertEqual(tracker.first_wait('nz_privacy', 1780272000), 35)  # June 2026
        replies.read_reply(self.state, request['ref'], 'Your request has been denied.')
        tracker.mark_sent(self.state, [request['ref']])  # the answer went out; they refused again
        notice = replies.read_reply(self.state, request['ref'], 'Your request has been denied.')['answer']
        self.assertIn('Office of the Privacy Commissioner', notice['body'])
        self.assertIn('privacy.org.nz/your-rights/making-a-complaint-to-the-privacy-commissioner', laws.REGULATOR['nz_privacy'][1])
        person.set_profile(self.state, 'Sample Person', 'sample@example.com', 'Town', '', '', 'new_zealand')
        steps = person.more(self.state)
        self.assertTrue(any('marketing.org.nz' in step for step in steps) and any('ncsc.govt.nz' in step for step in steps) and any('Schedule 8' in step for step in steps))
        self.assertTrue(all('donotcall.gov.au' not in step and 'oaic.gov.au' not in step and 'FTC' not in step for step in steps), 'no Australian or US advice for New Zealanders')

    def test_switzerland_and_mexico_quote_their_own_law_and_the_eea_shares_the_gdpr(self):
        self.assertEqual((laws.PLACES['switzerland'], laws.PLACES['mexico']), (('Switzerland', 'fadp'), ('Mexico', 'lfpdppp')))
        self.assertEqual(list(laws.PLACES)[-1], 'other', 'the catch-all stays last')
        self.assertTrue(all(country in laws.PLACES['eu'][0] for country in ('Norway', 'Iceland', 'Liechtenstein')), 'the GDPR applies in the whole EEA')
        swiss = self.sent_request('switzerland')
        for words in ('Federal Act on Data Protection', 'Article 30 paragraph 2 letter b', 'Article 32 paragraph 2', 'Article 25 paragraph 6', 'within 30 days', 'Article 3'):
            self.assertIn(words, swiss['body'])
        self.assertNotIn('General Data Protection Regulation', swiss['body'], 'Swiss law is the FADP, not the GDPR')
        self.assertIn('edoeb.admin.ch/en/report-form-data-subjects', laws.REGULATOR['fadp'][1])
        mexico = self.sent_request('mexico')
        for words in ('Article 24', 'Article 7', 'twenty business days', 'fifteen business days', 'Article 34', 'Article 28'):
            self.assertIn(words, mexico['body'])
        self.assertNotRegex(mexico['body'], r'\b(20|twenty|15|fifteen) days', 'the law counts business days (Article 2), so the letter never says plain days')
        self.assertNotRegex(mexico['body'].lower(), r'attach|enclos|copy of my (id|passport)', 'the letter offers no identity document; the company has to ask')
        self.assertNotIn('INAI', mexico['body'], 'the 2025 law gave the INAI\'s role to the Secretaría')
        self.assertNotIn('General Data Protection Regulation', mexico['body'])
        replies.read_reply(self.state, mexico['ref'], 'Your request has been denied.')
        tracker.mark_sent(self.state, [mexico['ref']])  # the answer went out; they refused again
        notice = replies.read_reply(self.state, mexico['ref'], 'Your request has been denied.')['answer']
        self.assertIn('Secretaría Anticorrupción y Buen Gobierno', notice['body'])
        self.assertEqual((laws.DEADLINE_DAYS['fadp'], laws.DEADLINE_DAYS['lfpdppp']), (30, 30))

    def test_south_africa_and_japan_quote_the_rights_they_have_and_no_deadline_their_law_does_not_set(self):
        self.assertEqual((laws.PLACES['south_africa'], laws.PLACES['japan']), (('South Africa', 'popia'), ('Japan', 'appi')))
        self.assertEqual(list(laws.PLACES)[-1], 'other', 'the catch-all stays last')
        south_africa = self.sent_request('south_africa')
        for words in ('Protection of Personal Information Act, 2013', 'section 11(3)(b)', 'section 11(4)', 'section 11(2)(b)', 'section 24(1)', 'as soon as reasonably practicable'):
            self.assertIn(words, south_africa['body'])
        japan = self.sent_request('japan')
        for words in ('Act No. 57 of 2003', 'Article 27, paragraph (2)', 'Article 35, paragraph (5)', 'without delay', 'Article 37'):
            self.assertIn(words, japan['body'])
        for body in (south_africa['body'], japan['body']):
            self.assertNotRegex(body, r'within (one month|\d+ days)', 'neither law fixes a number of days, so neither letter claims one')
            self.assertNotIn('General Data Protection Regulation', body)
        self.assertIn('eservices.inforegulator.org.za', laws.REGULATOR['popia'][1])
        self.assertIn('two weeks', laws.REGULATOR['appi'][1], 'Article 39: a court case can start two weeks after the request arrives')

    def test_south_america_quotes_each_countrys_own_law_and_never_offers_an_id(self):
        cases = {'argentina': ('Law No. 25,326', 'Article 27, paragraph 3', 'Article 16', 'five business days', 'Decree 1558/2001'),
                 'colombia': ('Law 1581 of 2012', 'Decree 1377 of 2013', 'Article 15', 'fifteen business days', 'letters b) and c)'),
                 'ecuador': ('Organic Law on Personal Data Protection', 'Article 16, item 2', 'Article 15, item 6', 'fifteen days', 'Article 12, item 6'),
                 'peru': ('Law No. 29733', 'Article 26.5', '016-2024-JUS', 'ten business days', 'Article 21'),
                 'uruguay': ('Law No. 18,331', 'Article 21', 'Article 15', 'five business days')}
        for place, words in cases.items():
            body = self.sent_request(place)['body']
            for word in words:
                self.assertIn(word, body, place)
            self.assertNotIn('General Data Protection Regulation', body, place)
            self.assertNotRegex(body.lower(), r'attach|enclos|copy of my|identity document', place + ': the letter offers no identity document')
        for place in ('argentina', 'uruguay'):
            self.assertNotIn('Article 14', self.sent_request(place)['body'], 'access under Article 14 needs an identity document first, so the letter does not ask for it')
        routes = {'ley_25326': 'denunciar-incumplimientos', 'ley_1581': 'contactenos@sic.gov.co', 'lopdp_ec': 'servicios.spdp.gob.ec/denuncia',
                  'ley_29733': 'Article 63', 'ley_18331': 'denuncias-unidad-reguladora'}
        for law, route in routes.items():
            self.assertIn(route, laws.REGULATOR[law][1], law)

    def test_chile_quotes_the_law_in_force_and_israel_the_direct_mailing_demand(self):
        self.assertEqual((laws.PLACES['chile'], laws.PLACES['israel']), (('Chile', 'ley_19628'), ('Israel', 'il_privacy')))
        self.assertEqual(list(laws.PLACES)[-1], 'other', 'the catch-all stays last')
        chile = self.sent_request('chile')
        for words in ('Law No. 19.628', 'Article 12', 'commercial communications', 'Article 3', 'Article 4', 'free of charge', 'two business days'):
            self.assertIn(words, chile['body'])
        self.assertNotIn('21.719', chile['body'], 'Law 21.855 moved the new law to 15 October 2027; the letter quotes the law in force')
        self.assertIn('15 October 2027', laws.REGULATOR['ley_19628'][1])
        israel = self.sent_request('israel')
        for words in ('5741-1981', 'section 17F(b)', 'section 17F(c)', 'section 17F(e)', '30 days', 'section 13(b)', 'section 17B1(a)(2)'):
            self.assertIn(words, israel['body'])
        self.assertNotIn('section 14', israel['body'], 'section 14 needs the data to have been seen under section 13 first')
        self.assertIn('ppa@justice.gov.il', laws.REGULATOR['il_privacy'][1])
        for body in (chile['body'], israel['body']):
            self.assertNotIn('General Data Protection Regulation', body)

    def test_paraguay_uses_local_commencement_and_keeps_earlier_requests_on_policy(self):
        start = int(datetime.datetime(2027, 11, 27, 3, tzinfo=datetime.timezone.utc).timestamp())
        with mock.patch.object(laws.clock, 'now', return_value=start - 1):
            before = self.sent_request('paraguay')
            self.assertEqual(before['law'], 'policy')
            self.assertIn('your privacy policy', before['body'])
            self.assertNotIn('7593', before['subject'] + before['body'])
        with mock.patch.object(laws.clock, 'now', return_value=start):
            letter = tracker.prepare(self.state, 1)[0]
            self.assertEqual(letter['law'], 'ley_7593')
            for body in (letter['body'], templates.form_text(self.state['profile'], letter['law'], letter['ref'])):
                for phrase in ('Article 26', 'Article 30', 'Article 31', 'fifteen business days', 'thirty calendar days'):
                    self.assertIn(phrase, body)
            self.assertEqual(before['law'], 'policy')
            self.assertEqual(laws.REGULATOR[before['law']][0], '')
            reply = replies.read_reply(self.state, letter['ref'], 'Your request has been denied.')
            self.assertIn('Article 51', reply['meaning'])
            self.assertIn('fifteen business days', reply['meaning'])
        self.assertEqual(laws.PLACES['guyana'][1], 'policy')

    def test_india_switches_letters_and_forms_at_midnight_in_india(self):
        self.assertEqual(laws.PLACES['india'], ('India', 'dpdp'))
        start = datetime.datetime(2027, 5, 12, 18, 30, tzinfo=datetime.timezone.utc).timestamp()
        with mock.patch.object(laws.clock, 'now', return_value=int(start) - 1):
            request = self.sent_request('india')
            form = templates.form_text(self.state['profile'], request['law'], request['ref'])
            for text in (request['body'], form):
                self.assertIn('Under your privacy policy', text)
                self.assertIn('stop sharing it and confirm in writing', text)
                self.assertNotIn('section 12', text)
            self.assertNotIn('Digital Personal Data Protection Act', request['subject'])
            replies.read_reply(self.state, request['ref'], 'Your request has been denied.')
            tracker.mark_sent(self.state, [request['ref']])
            notice = replies.read_reply(self.state, request['ref'], 'Your request has been denied.')['answer']
            self.assertIn('grievance officer', notice['body'])
            self.assertNotIn('Data Protection Board', notice['body'])

        with mock.patch.object(laws.clock, 'now', return_value=int(start)):
            letter = tracker.prepare(self.state, 1)[0]
            form = templates.form_text(self.state['profile'], letter['law'], letter['ref'])
            for text in (letter['body'], form):
                for words in ('Digital Personal Data Protection Act, 2023', 'section 12(1)', 'section 12(3)', 'section 6(4)',
                              'section 8(7)', 'section 7(a)', 'section 11', 'previously consented', 'specified purpose', 'comply with the law'):
                    self.assertIn(words, text)
                self.assertNotRegex(text.lower(), r'within (one month|\d+ days)|thirty days|ninety days|identity document')
            self.assertNotIn('section 12', request['body'], 'a sent letter stays as sent')
        self.assertEqual(laws.DEADLINE_DAYS['dpdp'], 30)
        officer, advice = laws.REGULATOR['dpdp']
        self.assertIn('grievance officer', officer)
        for words in ('13 May 2027', 'section 13(3)', 'rule 14(3)', 'ninety days', 'Data Protection Board of India', 'dpbi.gov.in'):
            self.assertIn(words, advice)

    def test_asia_pacific_requests_use_the_local_rights_and_complaint_routes(self):
        cases = [
            ('south_korea', ('Article 35', 'Article 36(1)', 'erase it', 'recover or revive', 'specified as an item to be collected', 'Article 37(1)', 'withdraw', 'without delay', 'exception'), 'KISA', 'pipc.go.kr'),
            ('singapore', ('section 16', 'deemed consent', 'section 25', 'section 4(5)', 'voluntarily'), 'PDPC', 'pdpc.gov.sg'),
            ('hong_kong', ('section 35G', 'section 35L', 'notify', 'without charge', 'privacy policy'), 'PCPD', 'pcpd.org.hk'),
            ('taiwan', ('Article 20', 'Articles 3 and 11', 'Article 13', 'up to 30 days', 'written reasons'), 'Taiwan', 'pdpc.gov.tw'),
        ]
        for place, phrases, contact, site in cases:
            with self.subTest(place=place):
                request = self.sent_request(place)
                law = request['law']
                form = templates.form_text(self.state['profile'], law, request['ref'])
                for phrase in phrases:
                    self.assertIn(phrase, request['body'])
                    self.assertIn(phrase, form)
                if place != 'taiwan':
                    self.assertNotIn('30 days', form)
                self.assertEqual(request['due_at'] - request['sent_at'], 30 * laws.clock.DAY)
                authority, instructions = laws.REGULATOR[law]
                self.assertIn(contact, authority)
                self.assertIn(site, instructions)

    def test_philippines_quotes_the_data_privacy_act_and_its_working_days(self):
        self.assertEqual(laws.PLACES['philippines'], ('Philippines', 'ph_dpa'))
        self.assertEqual(list(laws.PLACES)[-1], 'other', 'the catch-all stays last')
        request = self.sent_request('philippines')
        for words in ('Data Privacy Act of 2012', 'section 16(e)', 'no longer necessary', '30 working days', '15 working days'):
            self.assertIn(words, request['body'])
            self.assertIn(words, templates.form_text(self.state['profile'], 'ph_dpa', request['ref']))
        self.assertNotRegex(request['body'].lower(), r'attach|enclos|copy of my|identity document', 'the letter offers no identity document')
        self.assertEqual(laws.DEADLINE_DAYS['ph_dpa'], 45)
        self.assertNotIn('@', laws.REGULATOR['ph_dpa'][1], 'no email address in the complaint route: the leak check flags a real one')
        replies.read_reply(self.state, request['ref'], 'Your request has been denied.')
        tracker.mark_sent(self.state, [request['ref']])  # the answer went out; they refused again
        notice = replies.read_reply(self.state, request['ref'], 'Your request has been denied.')['answer']
        self.assertIn('National Privacy Commission', notice['body'])
        self.assertIn('privacy.gov.ph/filing-a-complaint', laws.REGULATOR['ph_dpa'][1])

    def test_spain_shares_the_gdpr_and_complains_to_the_aepd(self):
        self.assertEqual(laws.PLACES['spain'], ('Spain', 'es_gdpr'))
        self.assertEqual(list(laws.PLACES)[-1], 'other', 'the catch-all stays last')
        request = self.sent_request('spain')
        for words in ('Article 17(1)', 'Article 21(1) and 21(2)', 'Ley Orgánica 3/2018', 'within one month', 'Article 19'):
            self.assertIn(words, request['body'])
            self.assertIn(words, templates.form_text(self.state['profile'], 'es_gdpr', request['ref']))
        self.assertNotRegex(request['body'].lower(), r'attach|enclos|copy of my|identity document', 'the letter offers no identity document')
        self.assertEqual(laws.DEADLINE_DAYS['es_gdpr'], 30)
        self.assertNotIn('@', laws.REGULATOR['es_gdpr'][1], 'no email address in the complaint route: the leak check flags a real one')
        replies.read_reply(self.state, request['ref'], 'Your request has been denied.')
        tracker.mark_sent(self.state, [request['ref']])  # the answer went out; they refused again
        notice = replies.read_reply(self.state, request['ref'], 'Your request has been denied.')['answer']
        self.assertIn('Agencia Española de Protección de Datos', notice['body'])
        self.assertIn('sedeaepd.gob.es/sede-electronica/home', laws.REGULATOR['es_gdpr'][1])
        self.assertIn('aepd.es/preguntas-frecuentes/', laws.REGULATOR['es_gdpr'][1])

    def test_western_balkans_ukraine_and_moldova_requests(self):
        cases = [
            ('albania', 'Article 19(2)', 'Article 15(2)', 'idp.al'),
            ('bosnia_herzegovina', 'Article 23', 'Article 19', 'azlp.ba'),
            ('kosovo', 'Article 21', 'Article 16', 'aip.rks-gov.net'),
            ('montenegro', 'Article 15', 'Article 44', 'azlp.me'),
            ('north_macedonia', 'Article 96', 'explicit consent', 'azlp.mk'),
            ('serbia', 'Article 37', 'Article 30', 'poverenik.rs'),
            ('ukraine', 'Article 8(2)(5)', 'Article 8(2)(6)', 'ombudsman.gov.ua'),
            ('moldova', 'Article 21', 'Article 17', 'datepersonale.md'),
        ]
        transition = int(datetime.datetime(2027, 3, 18, 23, tzinfo=datetime.timezone.utc).timestamp())
        for place, objection, erasure, site in cases:
            with self.subTest(place=place), mock.patch.object(laws.clock, 'now', return_value=transition - 1):
                request = self.sent_request(place)
                law = request['law']
                form = templates.form_text(self.state['profile'], law, request['ref'])
                for phrase in (objection, erasure):
                    self.assertIn(phrase, request['body'])
                    self.assertIn(phrase, form)
                self.assertIn(site, laws.REGULATOR[law][1])
        with mock.patch.object(laws.clock, 'now', return_value=transition):
            self.assertEqual(laws.request_text('me_pdpl'), laws.LAW_TEXT['policy'])
            self.assertIn('Article 15(2)', laws.request_text('al_124'))

    def test_central_america_and_caribbean_letters_and_reminders(self):
        cases = [
            ('costa_rica', 'Article 7', 'five business days', 30, 'PRODHAB'),
            ('el_salvador', 'Article 12', 'Article 10', 30, 'ACE'),
            ('nicaragua', 'Article 25', 'Article 26', 30, 'Dirección'),
            ('panama', 'Article 15', 'cancellation', 30, 'ANTAI'),
            ('dominican_republic', 'Article 71', 'removal or blocking', 30, 'court'),
            ('jamaica', 'section 10', 'existing customer', 30, 'Information Commissioner'),
            ('barbados', 'section 17(1)', '21-day period', 21, 'Data Protection Commissioner'),
            ('bahamas', 'section 11', 'within 40 days', 40, 'Data Protection Commissioner'),
        ]
        for place, cite, scope, days, route in cases:
            with self.subTest(place=place):
                request = self.sent_request(place)
                law = request['law']
                self.assertIn(cite, request['body'])
                self.assertIn(scope, templates.form_text(self.state['profile'], law, request['ref']))
                self.assertEqual(request['due_at'] - request['sent_at'], days * laws.clock.DAY)
                self.assertIn(route, laws.REGULATOR[law][0])
                self.assertIn('https://', laws.REGULATOR[law][1])

    def test_new_jersey_quotes_the_data_privacy_act_and_its_forty_five_days(self):
        self.assertEqual(laws.PLACES['new_jersey'], ('New Jersey', 'njdpa'))
        self.assertEqual(list(laws.PLACES)[-1], 'other', 'the catch-all stays last')
        request = self.sent_request('new_jersey')
        for words in ('P.L.2023, c.266', 'N.J.S.A. 56:8-166.4 et seq.', 'New Jersey Data Privacy Act', '56:8-166.10(a)(3)', 'delete personal data concerning me',
                      '56:8-166.10(a)(5)', 'targeted advertising, the sale of personal data, and profiling', '56:8-166.7(a)', 'within 45 days', '56:8-166.7(d)', 'free of charge',
                      '56:8-166.7(c)', 'how to appeal', '56:8-166.7(e)', 'not required to authenticate an opt-out request', '56:8-166.10(b)', '56:8-166.5(b)'):
            self.assertIn(words, request['body'])
        self.assertNotRegex(request['body'].lower(), r'attach|enclos|copy of my|identity document', 'the letter offers no identity document')
        self.assertNotIn('General Data Protection Regulation', request['body'])
        self.assertNotIn('California', request['body'], 'a New Jersey letter quotes New Jersey law')
        self.assertNotIn('sharing my', request['body'], 'the opt-out in 56:8-166.10(a)(5) is sale, targeted advertising and profiling; "sharing" is California\'s word')
        self.assertEqual(laws.DEADLINE_DAYS['njdpa'], 45, '56:8-166.7(a): 45 days, which the company may extend by 45 more')
        replies.read_reply(self.state, request['ref'], 'Your request has been denied.')
        tracker.mark_sent(self.state, [request['ref']])  # the answer went out; they refused again
        notice = replies.read_reply(self.state, request['ref'], 'Your request has been denied.')['answer']
        self.assertIn('New Jersey Division of Consumer Affairs', notice['body'])
        for words in ('56:8-166.19', 'njconsumeraffairs.gov/Pages/Consumer-Complaints.aspx', '56:8-166.7(f)'):
            self.assertIn(words, laws.REGULATOR['njdpa'][1])

    def test_virginia_quotes_the_consumer_data_protection_act_and_its_forty_five_days(self):
        self.assertEqual(laws.PLACES['virginia'], ('Virginia', 'vcdpa'))
        self.assertEqual(list(laws.PLACES)[-1], 'other', 'the catch-all stays last')
        request = self.sent_request('virginia')
        for words in ('Consumer Data Protection Act', 'Chapter 53 of Title 59.1 of the Code of Virginia', 'section 59.1-577 A 3', 'personal data provided by or obtained about me',
                      'section 59.1-577 A 5', 'targeted advertising, the sale of personal data, and profiling', '59.1-577 B 1', 'within 45 days of receipt',
                      'section 59.1-577 B 3', 'free of charge', 'section 59.1-577 B 2', 'how to appeal', 'section 59.1-577 B 5', 'section 59.1-576 A', 'over 50 percent of gross revenue'):
            self.assertIn(words, request['body'])
        self.assertNotIn('not required to authenticate', request['body'], 'Virginia has no opt-out without authentication; the letter does not claim one')
        self.assertNotRegex(request['body'].lower(), r'attach|enclos|copy of my|identity document', 'the letter offers no identity document')
        self.assertNotIn('New Jersey', request['body'], 'a Virginia letter quotes Virginia law')
        self.assertNotIn('California', request['body'], 'a Virginia letter quotes Virginia law')
        self.assertEqual(laws.DEADLINE_DAYS['vcdpa'], 45, 'section 59.1-577 B 1: 45 days, which the controller may extend once by 45 more')
        replies.read_reply(self.state, request['ref'], 'Your request has been denied.')
        tracker.mark_sent(self.state, [request['ref']])  # the answer went out; they refused again
        notice = replies.read_reply(self.state, request['ref'], 'Your request has been denied.')['answer']
        self.assertIn('Office of the Attorney General of Virginia', notice['body'])
        for words in ('section 59.1-584 A', 'section 59.1-584 E', 'oag.state.va.us/consumercomplaintform/start', 'section 59.1-577 C'):
            self.assertIn(words, laws.REGULATOR['vcdpa'][1])

    def test_minnesota_quotes_its_own_privacy_law(self):
        self.assertEqual(laws.PLACES['minnesota'], ('Minnesota', 'mncdpa'))
        self.assertEqual(list(laws.PLACES)[-1], 'other', 'the catch-all stays last')
        request = self.sent_request('minnesota')
        for words in ('Minnesota Consumer Data Privacy Act', 'sections 325M.10 to 325M.21', 'section 325M.14, subdivision 1, paragraph (d)', 'delete personal data concerning me', 'paragraph (f)', 'targeted advertising, the sale of personal data, and profiling', 'paragraph (h)', 'specific third parties', 'within 45 days of receipt', 'as soon as feasibly possible', 'free of charge', 'how to appeal', 'not required to authenticate an opt-out request', 'paragraph (k)', 'over 25 percent of gross revenue'):
            self.assertIn(words, request['body'])
        self.assertNotRegex(request['body'].lower(), r'attach|enclos|copy of my|identity document', 'the letter offers no identity document')
        for other in ('California', 'New Jersey', 'Virginia', 'General Data Protection Regulation'):
            self.assertNotIn(other, request['body'], 'a Minnesota letter quotes Minnesota law')
        self.assertEqual(laws.DEADLINE_DAYS['mncdpa'], 45)
        replies.read_reply(self.state, request['ref'], 'Your request has been denied.')
        tracker.mark_sent(self.state, [request['ref']])  # the answer went out; they refused again
        notice = replies.read_reply(self.state, request['ref'], 'Your request has been denied.')['answer']
        self.assertIn('Minnesota Attorney General', notice['body'])
        for words in ('section 325M.20, paragraph (b)', 'private right of action', 'ag.state.mn.us/Data-Privacy/Complaint/', 'subdivision 5, paragraph (d)'):
            self.assertIn(words, laws.REGULATOR['mncdpa'][1])

    def test_nebraska_quotes_its_own_privacy_law(self):
        self.assertEqual(laws.PLACES['nebraska'], ('Nebraska', 'ndpa'))
        self.assertEqual(list(laws.PLACES)[-1], 'other', 'the catch-all stays last')
        request = self.sent_request('nebraska')
        for words in ('Data Privacy Act', 'sections 87-1101 to 87-1130', 'section 87-1107(2)(c)', 'personal data provided by or obtained about me', 'section 87-1107(2)(e)', 'targeted advertising, the sale of personal data, and profiling', '87-1108(2)', 'within forty-five days', 'section 87-1108(4)', 'free of charge', 'section 87-1108(3)', 'how to appeal', 'section 87-1108(6)', 'section 87-1103(1)', 'Small Business Act'):
            self.assertIn(words, request['body'])
        self.assertNotRegex(request['body'].lower(), r'attach|enclos|copy of my|identity document', 'the letter offers no identity document')
        for other in ('California', 'New Jersey', 'Virginia', 'General Data Protection Regulation'):
            self.assertNotIn(other, request['body'], 'a Nebraska letter quotes Nebraska law')
        self.assertNotIn('not required to authenticate', request['body'], 'Nebraska has no opt-out without authentication; the letter does not claim one')
        self.assertEqual(laws.DEADLINE_DAYS['ndpa'], 45)
        replies.read_reply(self.state, request['ref'], 'Your request has been denied.')
        tracker.mark_sent(self.state, [request['ref']])  # the answer went out; they refused again
        notice = replies.read_reply(self.state, request['ref'], 'Your request has been denied.')['answer']
        self.assertIn('Nebraska Attorney General', notice['body'])
        for words in ('section 87-1119', 'section 87-1125', 'protectthegoodlife.nebraska.gov/data-privacy-homepage', 'section 87-1109(4)'):
            self.assertIn(words, laws.REGULATOR['ndpa'][1])

    def test_new_hampshire_quotes_its_own_privacy_law(self):
        self.assertEqual(laws.PLACES['new_hampshire'], ('New Hampshire', 'nh_507h'))
        self.assertEqual(list(laws.PLACES)[-1], 'other', 'the catch-all stays last')
        request = self.sent_request('new_hampshire')
        for words in ('RSA chapter 507-H', 'RSA 507-H:4, I(c)', 'personal data provided by, or obtained about, me', 'RSA 507-H:4, I(e)', 'solely automated decisions', 'RSA 507-H:4, III(a)', 'not later than 45 days', 'RSA 507-H:4, III(c)', 'twelve-month period', 'RSA 507-H:4, III(b)', 'how to appeal', 'not required to authenticate an opt-out request', 'RSA 507-H:4, III(e)', 'RSA 507-H:2, I(b)', '10,000 unique consumers'):
            self.assertIn(words, request['body'])
        self.assertNotRegex(request['body'].lower(), r'attach|enclos|copy of my|identity document', 'the letter offers no identity document')
        for other in ('California', 'New Jersey', 'Virginia', 'General Data Protection Regulation'):
            self.assertNotIn(other, request['body'], 'a New Hampshire letter quotes New Hampshire law')
        self.assertEqual(laws.DEADLINE_DAYS['nh_507h'], 45)
        replies.read_reply(self.state, request['ref'], 'Your request has been denied.')
        tracker.mark_sent(self.state, [request['ref']])  # the answer went out; they refused again
        notice = replies.read_reply(self.state, request['ref'], 'Your request has been denied.')['answer']
        self.assertIn('New Hampshire Attorney General', notice['body'])
        for words in ('RSA 507-H:11, I', 'RSA 507-H:11, IV', 'doj.nh.gov/citizens/consumer-protection-antitrust-bureau/consumer-complaints', 'RSA 507-H:4, IV'):
            self.assertIn(words, laws.REGULATOR['nh_507h'][1])

    def test_oregon_quotes_its_own_privacy_law(self):
        self.assertEqual(laws.PLACES['oregon'], ('Oregon', 'ocpa'))
        self.assertEqual(list(laws.PLACES)[-1], 'other', 'the catch-all stays last')
        request = self.sent_request('oregon')
        for words in ('Oregon Consumer Privacy Act', 'ORS 646A.570 to 646A.589', 'ORS 646A.574(1)(c)', 'personal data you obtained from another source and derived data', 'ORS 646A.574(1)(d)', 'targeted advertising, selling the personal data, and profiling', 'ORS 646A.576(5)(a)', 'not later than 45 days', 'ORS 646A.576(5)(c)', 'without charge', 'ORS 646A.576(5)(b)', 'instructions for appealing', 'ORS 646A.576(5)(e)', 'without requiring authentication', 'ORS 646A.576(7)', 'ORS 646A.572(1)(a)(B)', '25 percent or more'):
            self.assertIn(words, request['body'])
        self.assertNotRegex(request['body'].lower(), r'attach|enclos|copy of my|identity document', 'the letter offers no identity document')
        for other in ('California', 'New Jersey', 'Virginia', 'General Data Protection Regulation'):
            self.assertNotIn(other, request['body'], 'a Oregon letter quotes Oregon law')
        self.assertEqual(laws.DEADLINE_DAYS['ocpa'], 45)
        replies.read_reply(self.state, request['ref'], 'Your request has been denied.')
        tracker.mark_sent(self.state, [request['ref']])  # the answer went out; they refused again
        notice = replies.read_reply(self.state, request['ref'], 'Your request has been denied.')['answer']
        self.assertIn('Oregon Department of Justice', notice['body'])
        for words in ('ORS 646A.589(7)', 'private right of action', 'doj.state.or.us/consumer-protection/id-theft-data-breaches/privacy/', 'ORS 646A.576(6)(d)'):
            self.assertIn(words, laws.REGULATOR['ocpa'][1])

    def test_delaware_quotes_its_own_privacy_law(self):
        self.assertEqual(laws.PLACES['delaware'], ('Delaware', 'dpdpa'))
        self.assertEqual(list(laws.PLACES)[-1], 'other', 'the catch-all stays last')
        request = self.sent_request('delaware')
        for words in ('solely-automated decisions', 'Delaware Personal Data Privacy Act', 'chapter 12D of title 6', 'section 12D-104(a)(3)', 'personal data provided by, or obtained about, me', 'section 12D-104(a)(6)', 'targeted advertising, the sale of personal data, and profiling', '12D-104(c)(1)', 'not later than 45 days', 'section 12D-104(c)(3)', '12-month period', 'section 12D-104(c)(2)', 'how to appeal', 'not required to authenticate an opt-out request', 'section 12D-104(c)(5)', 'section 12D-103(a)(2)', '5,000 from 1 January 2027'):
            self.assertIn(words, request['body'])
        self.assertNotRegex(request['body'].lower(), r'attach|enclos|copy of my|identity document', 'the letter offers no identity document')
        for other in ('California', 'New Jersey', 'Virginia', 'General Data Protection Regulation'):
            self.assertNotIn(other, request['body'], 'a Delaware letter quotes Delaware law')
        self.assertEqual(laws.DEADLINE_DAYS['dpdpa'], 45)
        replies.read_reply(self.state, request['ref'], 'Your request has been denied.')
        tracker.mark_sent(self.state, [request['ref']])  # the answer went out; they refused again
        notice = replies.read_reply(self.state, request['ref'], 'Your request has been denied.')['answer']
        self.assertIn('Delaware Department of Justice', notice['body'])
        for words in ('section 12D-111(a)', 'section 12D-111(d)', 'attorneygeneral.delaware.gov/fraud/privacy-complaint-form/', 'section 12D-104(d)'):
            self.assertIn(words, laws.REGULATOR['dpdpa'][1])

    def test_montana_quotes_its_own_privacy_law(self):
        self.assertEqual(laws.PLACES['montana'], ('Montana', 'mcdpa'))
        self.assertEqual(list(laws.PLACES)[-1], 'other', 'the catch-all stays last')
        request = self.sent_request('montana')
        for words in ('Consumer Data Privacy Act', 'Title 30, chapter 14, part 28', 'MCA 30-14-2808(1)(c)', 'delete personal data about me', 'MCA 30-14-2808(1)(e)', 'targeted advertising, the sale of my personal data, and profiling', 'MCA 30-14-2808(4)(a)', 'not later than 45 days', 'MCA 30-14-2808(4)(c)', '12-month period', 'MCA 30-14-2808(4)(b)', 'how to appeal', 'not be required to authenticate an opt-out request', 'MCA 30-14-2808(4)(e)', 'MCA 30-14-2803(1)', '15,000 consumers'):
            self.assertIn(words, request['body'])
        self.assertNotRegex(request['body'].lower(), r'attach|enclos|copy of my|identity document', 'the letter offers no identity document')
        for other in ('California', 'New Jersey', 'Virginia', 'General Data Protection Regulation'):
            self.assertNotIn(other, request['body'], 'a Montana letter quotes Montana law')
        self.assertEqual(laws.DEADLINE_DAYS['mcdpa'], 45)
        replies.read_reply(self.state, request['ref'], 'Your request has been denied.')
        tracker.mark_sent(self.state, [request['ref']])  # the answer went out; they refused again
        notice = replies.read_reply(self.state, request['ref'], 'Your request has been denied.')['answer']
        self.assertIn('Montana Office of Consumer Protection', notice['body'])
        for words in ('MCA 30-14-2817(1)', 'MCA 30-14-2817(5)', 'dojmt.gov/office-of-consumer-protection/montana-consumer-data-privacy/', 'MCA 30-14-2808(5)'):
            self.assertIn(words, laws.REGULATOR['mcdpa'][1])

    def test_iowa_quotes_its_own_privacy_law(self):
        self.assertEqual(laws.PLACES['iowa'], ('Iowa', 'icdpa'))
        self.assertEqual(list(laws.PLACES)[-1], 'other', 'the catch-all stays last')
        request = self.sent_request('iowa')
        for words in ('Iowa Code chapter 715D', 'section 715D.3(1)(b)', 'personal data provided by me', 'under your own privacy policy', 'section 715D.3(1)(d)', 'opt out of the sale of personal data', '715D.3(2)(a)', 'within ninety days', 'section 715D.3(2)(c)', 'free of charge', 'section 715D.3(2)(b)', 'section 715D.3(3)', 'section 715D.2(1)', 'over fifty percent'):
            self.assertIn(words, request['body'])
        self.assertNotRegex(request['body'].lower(), r'attach|enclos|copy of my|identity document', 'the letter offers no identity document')
        for other in ('California', 'New Jersey', 'Virginia', 'General Data Protection Regulation'):
            self.assertNotIn(other, request['body'], 'a Iowa letter quotes Iowa law')
        self.assertNotIn('not required to authenticate', request['body'], 'Iowa has no opt-out without authentication; the letter does not claim one')
        self.assertEqual(laws.DEADLINE_DAYS['icdpa'], 90)
        replies.read_reply(self.state, request['ref'], 'Your request has been denied.')
        tracker.mark_sent(self.state, [request['ref']])  # the answer went out; they refused again
        notice = replies.read_reply(self.state, request['ref'], 'Your request has been denied.')['answer']
        self.assertIn('Iowa Attorney General', notice['body'])
        for words in ('section 715D.8(1)', 'section 715D.8(4)', 'iowaattorneygeneral.gov/for-consumers/file-a-consumer-complaint/complaint-form', 'section 715D.3(3)'):
            self.assertIn(words, laws.REGULATOR['icdpa'][1])

    def test_texas_quotes_its_own_privacy_law(self):
        self.assertEqual(laws.PLACES['texas'], ('Texas', 'tx_541'))
        self.assertEqual(list(laws.PLACES)[-1], 'other', 'the catch-all stays last')
        request = self.sent_request('texas')
        for words in ('chapter 541 of the Texas Business and Commerce Code', 'section 541.051(b)(3)', 'personal data provided by or obtained about me', 'section 541.051(b)(5)', 'targeted advertising, the sale of personal data, and profiling', '541.052(b)', 'the 45th day', 'section 541.052(d)', 'free of charge', 'section 541.052(c)', 'how to appeal', 'section 541.052(f)', 'section 541.002(a)', 'Small Business Administration'):
            self.assertIn(words, request['body'])
        self.assertNotRegex(request['body'].lower(), r'attach|enclos|copy of my|identity document', 'the letter offers no identity document')
        for other in ('California', 'New Jersey', 'Virginia', 'General Data Protection Regulation'):
            self.assertNotIn(other, request['body'], 'a Texas letter quotes Texas law')
        self.assertNotIn('not required to authenticate', request['body'], 'Texas has no opt-out without authentication; the letter does not claim one')
        self.assertEqual(laws.DEADLINE_DAYS['tx_541'], 45)
        replies.read_reply(self.state, request['ref'], 'Your request has been denied.')
        tracker.mark_sent(self.state, [request['ref']])  # the answer went out; they refused again
        notice = replies.read_reply(self.state, request['ref'], 'Your request has been denied.')['answer']
        self.assertIn('Texas Attorney General', notice['body'])
        for words in ('section 541.151', 'section 541.156', 'texasattorneygeneral.gov/consumer-protection/file-consumer-complaint', 'section 541.053(d)'):
            self.assertIn(words, laws.REGULATOR['tx_541'][1])

    def test_utah_quotes_its_own_privacy_law(self):
        self.assertEqual(laws.PLACES['utah'], ('Utah', 'ucpa'))
        self.assertEqual(list(laws.PLACES)[-1], 'other', 'the catch-all stays last')
        request = self.sent_request('utah')
        for words in ('Utah Consumer Privacy Act', 'Title 13, Chapter 61', 'section 13-61-201(2)', 'personal data that I provided to you', 'under your own privacy policy', 'section 13-61-201(5)', 'targeted advertising and the sale of personal data', '13-61-203(2)', 'within 45 days', 'section 13-61-203(4)(a)', 'section 13-61-203(3)', 'section 13-61-102(1)', '$25,000,000'):
            self.assertIn(words, request['body'])
        self.assertNotRegex(request['body'].lower(), r'attach|enclos|copy of my|identity document', 'the letter offers no identity document')
        for other in ('California', 'New Jersey', 'Virginia', 'General Data Protection Regulation'):
            self.assertNotIn(other, request['body'], 'a Utah letter quotes Utah law')
        self.assertNotIn('not required to authenticate', request['body'], 'Utah has no opt-out without authentication; the letter does not claim one')
        self.assertEqual(laws.DEADLINE_DAYS['ucpa'], 45)
        replies.read_reply(self.state, request['ref'], 'Your request has been denied.')
        tracker.mark_sent(self.state, [request['ref']])  # the answer went out; they refused again
        notice = replies.read_reply(self.state, request['ref'], 'Your request has been denied.')['answer']
        self.assertIn('Utah Division of Consumer Protection', notice['body'])
        for words in ('section 13-61-401(2)(a)', 'section 13-61-402(1)', 'section 13-61-305', 'commerce.utah.gov/dcp/ucpa/'):
            self.assertIn(words, laws.REGULATOR['ucpa'][1])

    def test_indiana_quotes_its_own_privacy_law(self):
        self.assertEqual(laws.PLACES['indiana'], ('Indiana', 'in_cdp'))
        self.assertEqual(list(laws.PLACES)[-1], 'other', 'the catch-all stays last')
        request = self.sent_request('indiana')
        for words in ('article 24-15, Consumer Data Protection', 'Ind. Code 24-15-3-1(b)(3)', 'personal data provided by or obtained about me', 'Ind. Code 24-15-3-1(b)(5)', 'targeted advertising, the sale of personal data, and profiling', '24-15-3-1(c)(1)', 'forty-five (45) days', 'Ind. Code 24-15-3-1(c)(3)', 'one time annually', 'Ind. Code 24-15-3-1(c)(2)', 'how to appeal', 'Ind. Code 24-15-3-1(c)(5)', 'Ind. Code 24-15-1-1(a)', 'fifty percent (50%)'):
            self.assertIn(words, request['body'])
        self.assertNotRegex(request['body'].lower(), r'attach|enclos|copy of my|identity document', 'the letter offers no identity document')
        for other in ('California', 'New Jersey', 'Virginia', 'General Data Protection Regulation'):
            self.assertNotIn(other, request['body'], 'a Indiana letter quotes Indiana law')
        self.assertNotIn('not required to authenticate', request['body'], 'Indiana has no opt-out without authentication; the letter does not claim one')
        self.assertEqual(laws.DEADLINE_DAYS['in_cdp'], 45)
        replies.read_reply(self.state, request['ref'], 'Your request has been denied.')
        tracker.mark_sent(self.state, [request['ref']])  # the answer went out; they refused again
        notice = replies.read_reply(self.state, request['ref'], 'Your request has been denied.')['answer']
        self.assertIn('Indiana Attorney General', notice['body'])
        for words in ('Ind. Code 24-15-10-1', 'Ind. Code 24-15-10-4', 'in.gov/attorneygeneral/consumer-protection-division/file-a-complaint/', 'Ind. Code 24-15-3-1(d)'):
            self.assertIn(words, laws.REGULATOR['in_cdp'][1])

    def test_kentucky_quotes_its_own_privacy_law(self):
        self.assertEqual(laws.PLACES['kentucky'], ('Kentucky', 'ky_cdpa'))
        self.assertEqual(list(laws.PLACES)[-1], 'other', 'the catch-all stays last')
        request = self.sent_request('kentucky')
        for words in ('KRS 367.3611 to 367.3629', 'KRS 367.3615(2)(c)', 'personal data provided by or obtained about me', 'KRS 367.3615(2)(e)', 'targeted advertising, the sale of personal data, and profiling', 'KRS 367.3615(3)(a)', 'forty-five (45) days', 'KRS 367.3615(3)(c)', 'twice annually', 'KRS 367.3615(3)(b)', 'how to appeal', 'KRS 367.3615(3)(e)', 'KRS 367.3613(1)', 'fifty percent (50%)'):
            self.assertIn(words, request['body'])
        self.assertNotRegex(request['body'].lower(), r'attach|enclos|copy of my|identity document', 'the letter offers no identity document')
        for other in ('California', 'New Jersey', 'Virginia', 'General Data Protection Regulation'):
            self.assertNotIn(other, request['body'], 'a Kentucky letter quotes Kentucky law')
        self.assertNotIn('not required to authenticate', request['body'], 'Kentucky has no opt-out without authentication; the letter does not claim one')
        self.assertEqual(laws.DEADLINE_DAYS['ky_cdpa'], 45)
        replies.read_reply(self.state, request['ref'], 'Your request has been denied.')
        tracker.mark_sent(self.state, [request['ref']])  # the answer went out; they refused again
        notice = replies.read_reply(self.state, request['ref'], 'Your request has been denied.')['answer']
        self.assertIn('Kentucky Attorney General', notice['body'])
        for words in ('KRS 367.3627(1)', 'KRS 367.3627(4)', 'ag.ky.gov/Resources/Consumer-Resources/Consumers/Pages/Consumer-Complaints.aspx', 'KRS 367.3615(4)'):
            self.assertIn(words, laws.REGULATOR['ky_cdpa'][1])

    def test_maryland_quotes_its_own_privacy_law(self):
        self.assertEqual(laws.PLACES['maryland'], ('Maryland', 'modpa'))
        self.assertEqual(list(laws.PLACES)[-1], 'other', 'the catch-all stays last')
        request = self.sent_request('maryland')
        for words in ('Maryland Online Data Privacy Act of 2024', 'Title 14, Subtitle 47', 'section 14-4705(b)(4)', 'personal data provided by, or obtained about, me', 'section 14-4705(b)(7)', 'solely automated decisions', '14-4705(e)(2)', 'not later than 45 days', 'section 14-4705(e)(4)', '12-month period', 'section 14-4705(e)(3)', 'how to appeal', 'may not be required to authenticate an opt-out request', 'section 14-4705(e)(7)', 'section 14-4702', '20% of its gross revenue'):
            self.assertIn(words, request['body'])
        self.assertNotRegex(request['body'].lower(), r'attach|enclos|copy of my|identity document', 'the letter offers no identity document')
        for other in ('California', 'New Jersey', 'Virginia', 'General Data Protection Regulation'):
            self.assertNotIn(other, request['body'], 'a Maryland letter quotes Maryland law')
        self.assertEqual(laws.DEADLINE_DAYS['modpa'], 45)
        replies.read_reply(self.state, request['ref'], 'Your request has been denied.')
        tracker.mark_sent(self.state, [request['ref']])  # the answer went out; they refused again
        notice = replies.read_reply(self.state, request['ref'], 'Your request has been denied.')['answer']
        self.assertIn("Maryland Attorney General's Consumer Protection Division", notice['body'])
        for words in ('section 14-4713(a)', 'unfair, abusive, or deceptive trade practice', 'oag.maryland.gov/i-need-to/Pages/business-complaints.aspx', 'section 14-4705(f)(4)'):
            self.assertIn(words, laws.REGULATOR['modpa'][1])

    def test_rhode_island_quotes_its_own_privacy_law(self):
        self.assertEqual(laws.PLACES['rhode_island'], ('Rhode Island', 'ri_dtppa'))
        self.assertEqual(list(laws.PLACES)[-1], 'other', 'the catch-all stays last')
        request = self.sent_request('rhode_island')
        for words in ('Rhode Island Data Transparency and Privacy Protection Act', 'chapter 6-48.1', 'a "customer"', 'section 6-48.1-5(e)(2)', 'personal data provided by, or obtained about, me', 'section 6-48.1-5(e)(4)', 'solely automated decisions', '6-48.1-6(b)(1)', 'forty-five (45) days', 'section 6-48.1-6(b)(3)', 'twelve-month period', 'section 6-48.1-6(b)(2)', 'how to appeal', 'not be required to authenticate an opt-out request', 'section 6-48.1-6(b)(5)', 'section 6-48.1-5(a)', 'twenty percent (20%)'):
            self.assertIn(words, request['body'])
        self.assertNotRegex(request['body'].lower(), r'attach|enclos|copy of my|identity document', 'the letter offers no identity document')
        for other in ('California', 'New Jersey', 'Virginia', 'General Data Protection Regulation'):
            self.assertNotIn(other, request['body'], 'a Rhode Island letter quotes Rhode Island law')
        self.assertEqual(laws.DEADLINE_DAYS['ri_dtppa'], 45)
        replies.read_reply(self.state, request['ref'], 'Your request has been denied.')
        tracker.mark_sent(self.state, [request['ref']])  # the answer went out; they refused again
        notice = replies.read_reply(self.state, request['ref'], 'Your request has been denied.')['answer']
        self.assertIn('Rhode Island Attorney General', notice['body'])
        for words in ('section 6-48.1-8(b)', 'section 6-48.1-8(c)', 'riag.ri.gov/forms/consumer-complaint', 'section 6-48.1-6(b)(6)'):
            self.assertIn(words, laws.REGULATOR['ri_dtppa'][1])

    def test_colorado_quotes_its_own_privacy_law(self):
        self.assertEqual(laws.PLACES['colorado'], ('Colorado', 'cpa'))
        self.assertEqual(list(laws.PLACES)[-1], 'other', 'the catch-all stays last')
        request = self.sent_request('colorado')
        for words in ('Colorado Privacy Act', 'C.R.S. 6-1-1301 to 6-1-1314', 'C.R.S. 6-1-1306(1)(d)', 'delete personal data concerning me', 'C.R.S. 6-1-1306(1)(a)', 'targeted advertising, the sale of personal data, and profiling', '6-1-1306(2)(a)', 'within forty-five days', 'C.R.S. 6-1-1306(2)(c)', 'twelve-month period', 'C.R.S. 6-1-1306(2)(b)', 'how to appeal', 'C.R.S. 6-1-1304(1)(a)(I)(B)', 'twenty-five thousand consumers'):
            self.assertIn(words, request['body'])
        self.assertNotRegex(request['body'].lower(), r'attach|enclos|copy of my|identity document', 'the letter offers no identity document')
        for other in ('California', 'New Jersey', 'Virginia', 'General Data Protection Regulation'):
            self.assertNotIn(other, request['body'], 'a Colorado letter quotes Colorado law')
        self.assertNotIn('not required to authenticate', request['body'], 'Colorado has no opt-out without authentication; the letter does not claim one')
        self.assertEqual(laws.DEADLINE_DAYS['cpa'], 45)
        replies.read_reply(self.state, request['ref'], 'Your request has been denied.')
        tracker.mark_sent(self.state, [request['ref']])  # the answer went out; they refused again
        notice = replies.read_reply(self.state, request['ref'], 'Your request has been denied.')['answer']
        self.assertIn('Colorado Attorney General', notice['body'])
        for words in ('C.R.S. 6-1-1311(1)(a)', 'C.R.S. 6-1-1311(1)(b)', 'coag.gov/file-complaint/', 'C.R.S. 6-1-1306(3)(c)'):
            self.assertIn(words, laws.REGULATOR['cpa'][1])

    def test_connecticut_quotes_its_own_privacy_law(self):
        self.assertEqual(laws.PLACES['connecticut'], ('Connecticut', 'ctdpa'))
        self.assertEqual(list(laws.PLACES)[-1], 'other', 'the catch-all stays last')
        request = self.sent_request('connecticut')
        for words in ('Connecticut Data Privacy Act', 'sections 42-515 to 42-526', 'section 42-518(a)(3)', 'personal data provided by, or obtained about, me', 'section 42-518(a)(5)', 'any automated decision', '42-518(c)(1)', 'forty-five days', 'section 42-518(c)(3)', 'twelve-month period', 'section 42-518(c)(2)', 'how to appeal', 'not be required to authenticate an opt-out request', 'section 42-518(c)(5)', 'section 42-516(3)', "offers consumers' personal data for sale"):
            self.assertIn(words, request['body'])
        self.assertNotRegex(request['body'].lower(), r'attach|enclos|copy of my|identity document', 'the letter offers no identity document')
        for other in ('California', 'New Jersey', 'Virginia', 'General Data Protection Regulation'):
            self.assertNotIn(other, request['body'], 'a Connecticut letter quotes Connecticut law')
        self.assertEqual(laws.DEADLINE_DAYS['ctdpa'], 45)
        replies.read_reply(self.state, request['ref'], 'Your request has been denied.')
        tracker.mark_sent(self.state, [request['ref']])  # the answer went out; they refused again
        notice = replies.read_reply(self.state, request['ref'], 'Your request has been denied.')['answer']
        self.assertIn('Connecticut Attorney General', notice['body'])
        for words in ('section 42-525(a)', 'section 42-525(d)', 'portal.ct.gov/ag/common/complaint-form-landing-page', 'Consumer Data Privacy', 'section 42-518(d)'):
            self.assertIn(words, laws.REGULATOR['ctdpa'][1])

    def test_tennessee_quotes_its_own_privacy_law(self):
        self.assertEqual(laws.PLACES['tennessee'], ('Tennessee', 'tipa'))
        self.assertEqual(list(laws.PLACES)[-1], 'other', 'the catch-all stays last')
        request = self.sent_request('tennessee')
        for words in ('Tennessee Information Protection Act', 'Tenn. Code Ann. 47-18-3301', 'Tenn. Code Ann. 47-18-3304(a)(2)(C)', 'personal information provided by or obtained about me', 'Tenn. Code Ann. 47-18-3304(a)(2)(E)', 'selling personal information about me, targeted advertising, and profiling', '47-18-3304(b)(1)', 'forty-five (45) days', 'Tenn. Code Ann. 47-18-3304(b)(3)', 'twice annually', 'Tenn. Code Ann. 47-18-3304(b)(2)', 'how to appeal', 'Tenn. Code Ann. 47-18-3303', '($25,000,000)'):
            self.assertIn(words, request['body'])
        self.assertNotRegex(request['body'].lower(), r'attach|enclos|copy of my|identity document', 'the letter offers no identity document')
        for other in ('California', 'New Jersey', 'Virginia', 'General Data Protection Regulation'):
            self.assertNotIn(other, request['body'], 'a Tennessee letter quotes Tennessee law')
        self.assertNotIn('not required to authenticate', request['body'], 'Tennessee has no opt-out without authentication; the letter does not claim one')
        self.assertEqual(laws.DEADLINE_DAYS['tipa'], 45)
        replies.read_reply(self.state, request['ref'], 'Your request has been denied.')
        tracker.mark_sent(self.state, [request['ref']])  # the answer went out; they refused again
        notice = replies.read_reply(self.state, request['ref'], 'Your request has been denied.')['answer']
        self.assertIn('Tennessee Attorney General', notice['body'])
        for words in ('Tenn. Code Ann. 47-18-3313(a)', 'Tenn. Code Ann. 47-18-3313(e)', 'tn.gov/attorneygeneral/working-for-tennessee/consumer/file-a-complaint.html', 'Tenn. Code Ann. 47-18-3304(c)'):
            self.assertIn(words, laws.REGULATOR['tipa'][1])

    def test_turkiye_asks_in_turkish_under_the_kvkk_and_warns_of_the_sixty_day_limit(self):
        self.assertEqual(laws.PLACES['turkey'], ('Türkiye', 'kvkk'))
        self.assertEqual(list(laws.PLACES)[-1], 'other', 'the catch-all stays last')
        request = self.sent_request('turkey')
        turkish, english = request['body'].split('In English: ')
        for words in ('6698 sayılı Kişisel Verilerin Korunması Kanunu', '11 inci maddesinin birinci fıkrasının (e) bendi', '(f) bendi', '7 nci madde', 'en geç otuz gün içinde ücretsiz'):
            self.assertIn(words, turkish, 'the Communiqué (Article 4(2)) takes applications in Turkish')
        for words in ('Law No. 6698', 'Article 11(1)(e)', 'Article 11(1)(f)', 'Article 13(2)', 'within thirty days at the latest'):
            self.assertIn(words, english)
        self.assertNotRegex(request['body'].lower(), r'attach|enclos|copy of my|identity document|kimlik', 'the letter offers no identity document')
        self.assertNotIn('General Data Protection Regulation', request['body'])
        self.assertEqual(laws.DEADLINE_DAYS['kvkk'], 30)
        replies.read_reply(self.state, request['ref'], 'Your request has been denied.')
        tracker.mark_sent(self.state, [request['ref']])  # the answer went out; they refused again
        notice = replies.read_reply(self.state, request['ref'], 'Your request has been denied.')['answer']
        self.assertIn('Kişisel Verileri Koruma Kurulu', notice['body'])
        advice = laws.REGULATOR['kvkk'][1]
        for words in ('sikayet.kvkk.gov.tr', 'e-Devlet', 'Without e-Devlet, write by post', 'within sixty days of the day your request reached it', 'Article 14(2)', 'Law No. 3071'):
            self.assertIn(words, advice)
        self.assertTrue(any('Article 5' in tip and 'KEP' in tip for tip in person.more(self.state)), 'an ordinary email may not count as an application')

    def test_complaint_advice_follows_the_regulators_own_rules(self):
        self.assertIn('Data protection complaint', laws.REGULATOR['uk_gdpr'][1], 'since the Data (Use and Access) Act the ICO asks for the complaint made to the company')
        for address in ('oipc.ab.ca', 'oipc.bc.ca'):
            self.assertIn(address, laws.REGULATOR['pipeda'][1], 'the provincial Acts apply when the information never left Alberta or British Columbia')
