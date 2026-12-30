"""The broker list: registries, reviewed reports and platforms, and your own copy of it."""

import contextlib
import io
import json
import urllib.request
from pathlib import Path
from unittest import mock

from fuck_data_brokers import addresses, cli, clock, commands, coverage, errors, laws, mcp_server, pages, person, records, registry, replies, roster, storage, templates, tracker

from .support import FdbCase, REGISTRY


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


class BrokerListTests(FdbCase):
    def test_registry_import_reads_real_columns_and_invents_nothing(self):
        counts = roster.import_registry(self.state, REGISTRY)
        self.assertEqual(counts, {'in_registry': 30, 'new': 30, 'with_email': 30})
        broker = self.state['brokers']['ca-7']
        self.assertEqual(broker['name'], 'Example Broker 7')
        self.assertEqual(broker['email'], 'privacy@broker7.example.com')
        self.assertEqual(broker['rights_url'], 'https://broker7.example.com/privacy')
        self.assertEqual(roster.import_registry(self.state, REGISTRY)['new'], 0, 'importing twice adds nothing')
        with self.assertRaises(errors.Oops):
            roster.import_registry(self.state, 'Wrong,Columns\n1,2\n')
        with self.assertRaises(errors.Oops):
            roster.import_registry(self.state, REGISTRY.split('\n')[0] + '\n' + '\n'.join(REGISTRY.split('\n')[2:5]) + '\n')

    def test_letters_get_the_broker_list_first_when_there_is_none(self):
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california')
        tracker.accept_letters_warning(self.state)
        with mock.patch.object(roster, 'load_brokers', side_effect=lambda state: roster.import_registry(state, REGISTRY)) as load, contextlib.redirect_stdout(io.StringIO()) as out:
            commands.do_letters(self.state, 3, '')
        load.assert_called_once_with(self.state)
        self.assertIn('Wrote 3 letters', out.getvalue())
        with mock.patch.object(roster, 'load_brokers') as load, contextlib.redirect_stdout(io.StringIO()):
            commands.do_letters(self.state, 3, '')
        load.assert_not_called()

    def test_a_platform_is_never_written_to_unless_named_and_its_account_is_left_alone_unless_asked(self):
        shipped = json.loads(self.platforms.read_text(encoding='utf-8'))
        self.assertGreater(len(shipped['platforms']), 10)
        for entry in shipped['platforms']:
            self.assertEqual(sorted(set(entry) - {'name', 'email', 'website', 'rights_url', 'delete_url', 'export_url', 'evidence', 'checked'}), [], entry['name'])
            self.assertRegex(entry['evidence'], r'^https://', entry['name'] + ' says where it was read')
            self.assertRegex(entry['checked'], r'^\d{4}-\d\d-\d\d$')
            self.assertTrue(all(str(value).startswith('https://') for key, value in entry.items() if key.endswith('_url')), entry['name'])
        registry.APPS_LIST = self.platforms
        found = registry.read_more()
        self.assertEqual(len(found), len(shipped['platforms']) + len(shipped.get('ai_providers', [])), 'every shipped platform and AI provider has a name, a way to reach it and evidence')
        self.assertTrue(all((key.startswith('app-') and broker['source'] == 'platform, read on its own pages') or (key.startswith('ai-') and broker['source'] == 'AI provider, read on its own pages') for key, broker in found.items()))
        self.person('eu')
        roster.take(self.state, found)
        named = next(broker for broker in found.values() if broker['email'])
        # The routine, plain letters and the forms page never touch a platform.
        everyone = tracker.prepare(self.state, 9999) + tracker.prepare_forms(self.state, 9999)
        self.assertGreater(len(everyone), 5)
        self.assertFalse([r for r in everyone if r['broker'].startswith('app-')])
        self.assertEqual(tracker.prepare(self.state, 9999), [], 'a second pass, as the routine makes, still writes to no platform')
        self.assertFalse([r for r in self.state['requests'].values() if r['broker'].startswith('app-')])
        # Named, it gets a letter that leaves the account alone.
        kept = tracker.prepare(self.state, 5, named['name'])
        self.assertEqual(len(kept), 1)
        self.assertIn('I am not asking you to close it', kept[0]['body'])
        self.assertIn('Article 17', kept[0]['body'], 'the law of the place the person lives is still the one quoted')
        self.assertNotIn('closes the account', kept[0]['body'])
        self.assertNotIn('This request covers all records you hold about me, not just a single listing.', kept[0]['body'])
        # Asked for everything, the letter says so in words nobody can misread. An AI cannot ask for that.
        del self.state['requests'][kept[0]['ref']]
        everything = tracker.prepare(self.state, 5, named['name'], everything=True)
        self.assertIn('this closes the account and cannot be undone', everything[0]['body'])
        self.assertNotIn('I am not asking you to close it', everything[0]['body'])
        del self.state['requests'][everything[0]['ref']]
        storage.save(self.state)
        written = mcp_server.call_tool('fdb_write_letters', {'match': named['name'], 'everything': 'yes'})
        self.assertEqual(written['written'], 1)
        self.assertIn('I am not asking you to close it', Path(written['letters'][0]['draft']).read_text(encoding='utf-8'))
        # "everything" changes nothing for a broker: its letter is the same one as before.
        broker = next(b for key, b in self.state['brokers'].items() if key.startswith('ca-'))
        profile = self.state['profile']
        self.assertEqual(templates.first_letter(profile, broker, 'gdpr', 'req-00000000'), templates.first_letter(profile, broker, 'gdpr', 'req-00000000', None))
        # The company's own pages are shown, and the list reports a platform as what it is.
        listed = roster.apps(self.state, named['name'])
        self.assertEqual([item['name'] for item in listed], [named['name']])
        self.assertEqual(len(mcp_server.call_tool('fdb_apps', {})['platforms']), len(shipped['platforms']))
        self.assertTrue(all(item['their_privacy_page'].startswith('https://') or item['letter'].startswith('letters') for item in roster.apps(self.state)))
        target = Path(self.folder.name, 'list.json')
        with mock.patch.object(registry, 'SOURCES', [dict(source, least=1, url='') for source in registry.SOURCES]):
            report = registry.write_list(target)
        self.assertTrue(report['new'] and all(name.endswith('(a platform, not a broker)') or name.endswith('(an AI provider, not a broker)') for name in report['new']))

    def test_a_reported_broker_of_one_place_is_only_written_to_by_people_who_live_there(self):
        registry.MORE_LIST = self.more
        shipped = json.loads(registry.MORE_LIST.read_text(encoding='utf-8'))['brokers']
        self.assertTrue(shipped)
        for entry in shipped:
            self.assertEqual(sorted(set(entry) - {'name', 'email', 'website', 'rights_url', 'evidence', 'checked', 'only', 'business', 'request_subject', 'language'}), [], entry['name'])
            self.assertIn(entry.get('language', 'de'), ('de',), entry['name'] + ': a language the tool has a reviewed letter in')
            self.assertRegex(entry['evidence'], r'^https://', entry['name'] + ' says where it was read')
            self.assertTrue(set(entry.get('only', [])) <= set(laws.PLACES), entry['name'])
            if 'eu' in entry.get('only', []):
                for place in sorted(laws.EU_PLACES - {'eu'}):
                    self.assertTrue(laws.covers(place, entry), entry['name'])
                    self.assertNotIn(place, entry['only'], 'EU-wide entries need only the shared choice')
            if 'us_other' in entry.get('only', []):
                self.assertLessEqual(set(laws.US_PLACES), set(entry['only']), entry['name'] + ': a broker for "another US state" is written to from every US place')
            self.assertIn(entry.get('business', True), (True,), entry['name'] + ': "business" is true or absent')
        found = registry.read_more()
        self.assertEqual(len(found), len(shipped))
        local = {key for key, broker in found.items() if broker.get('only') == ['eu'] and broker['email'] and not broker.get('business')}  # work-contact sellers wait for "business on"
        self.assertTrue(local)
        self.person('california')
        roster.take(self.state, found)
        self.assertFalse(local & {r['broker'] for r in tracker.prepare(self.state, 9999) + tracker.prepare_forms(self.state, 9999)}, 'someone in California is never made to write to them')
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', '', 'Austria', 'eu')
        # A narrower verified market takes priority over an older EU-wide scope.
        self.assertEqual(local & {r['broker'] for r in tracker.prepare(self.state, 9999)}, local - {'more-yasni'})
        self.state['profile']['country'] = 'Germany'
        self.assertEqual([r['broker'] for r in tracker.prepare(self.state, match='yasni GmbH')], ['more-yasni'])

    def test_a_letter_sent_to_a_mailbox_found_dead_goes_again_to_the_address_found(self):
        # Issue 173: someone who wrote to AmeriList's registry mailbox before the list knew it is the wrong one gets the same
        # letter ready for the address found on its own pages. A change of address that is not a dead one resends nothing.
        registry.MORE_LIST = self.more
        raw = json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']
        key, new = 'tx-20240025', registry.corrections()['found']['tx-20240025']['email']
        self.assertIn(raw[key]['email'], registry.corrections()['dead'])
        self.person('california')
        self.state['brokers']['me-moving'] = {'name': 'Moving Example', 'email': 'privacy@moving.example.com', 'website': 'https://moving.example.com'}
        roster.take(self.state, {key: raw[key]})
        sent = [tracker.prepare(self.state, match=name)[0] for name in ('Amerilist', 'Moving Example')]
        tracker.mark_sent(self.state, [request['ref'] for request in sent])
        amerilist, moving = (self.state['requests'][request['ref']] for request in sent)
        first_sent = amerilist['sent_at']
        roster.take(self.state, {key: registry.usable(raw)[key], 'me-moving': {**self.state['brokers']['me-moving'], 'email': 'dpo@moving.example.com'}})
        self.assertEqual((amerilist['state'], amerilist['sent_at']), ('draft', first_sent))
        self.assertIn('To: ' + new, Path(amerilist['draft']).read_text(encoding='utf-8'))
        self.assertEqual(moving['state'], 'sent', 'an address that was never found dead keeps the letter already sent there')
        tracker.mark_sent(self.state, [amerilist['ref']])
        self.assertEqual((amerilist['state'], amerilist['sent_at']), ('sent', first_sent))

    def test_five_australian_sellers_from_issues_184_to_188(self):
        registry.MORE_LIST = self.more
        bundled = json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']
        found = registry.read_more()
        for key, domain, only in (('more-conexum-pty', 'conexum.com.au', ['australia', 'new_zealand']),
                                  ('more-data-solutions-australia-pty', 'dsadata.com.au', ['australia']),
                                  ('more-id4me-pty', '', ['australia', 'new_zealand']),  # removal form only
                                  ('more-person-lookup', '', ['australia']),  # it takes removals only through its form
                                  ('more-thryv-australia-pty-thryv-data-formerly-sensis-data-solutions', 'thryv.com', ['australia'])):
            self.assertEqual(found[key], bundled[key], key)
            self.assertEqual((found[key]['email'].partition('@')[2], found[key]['only']), (domain, only), key)
        self.assertEqual(found['more-person-lookup']['rights_url'], 'https://personlookup.com.au/removals')
        self.assertEqual(found['more-id4me-pty']['rights_url'], 'https://admin.id4me.me/remove')
        self.assertEqual(found['more-thryv-australia-pty-thryv-data-formerly-sensis-data-solutions']['rights_url'], 'https://www.thryv.com/privacy/')
        looked_at = json.loads(registry.MORE_LIST.read_text(encoding='utf-8'))['looked_at']
        self.assertFalse([name for name in looked_at if name.startswith('Thryv Australia')], 'checked, then added: not both')

    def test_eu_choices_share_brokers_but_keep_local_entries_separate(self):
        for place, expected in (('spain', {'eu', 'es'}), ('austria', {'eu', 'at'}), ('netherlands', {'eu', 'nl'}), ('sweden', {'eu', 'se'}), ('france', {'eu', 'fr'}), ('germany', {'eu'}), ('iceland', {'eu'}), ('norway', {'eu'}), ('eu', {'eu'}), ('switzerland', set())):
            with self.subTest(place=place):
                state = storage.load()
                person.set_profile(state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', '', '', place)
                for key, scope in (('eu', 'eu'), ('es', 'spain'), ('at', 'austria'), ('nl', 'netherlands'), ('se', 'sweden'), ('fr', 'france')):
                    state['brokers'][key] = {'name': key, 'email': key + '@example.com', 'only': [scope]}
                    state['brokers'][key + '-form'] = {'name': key + ' form', 'email': '', 'only': [scope], 'rights_url': 'https://example.com/' + key}
                self.assertEqual({r['broker'] for r in tracker.prepare(state)}, expected)
                self.assertEqual({r['broker'] for r in tracker.prepare_forms(state)}, {key + '-form' for key in expected})

    def test_changing_eu_country_keeps_shared_drafts_and_drops_local_ones(self):
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', '', '', '', 'spain')
        self.state['brokers'] = {
            'shared': {'name': 'Shared', 'email': '', 'only': ['eu'], 'rights_url': 'https://example.com/form'},
            'old': {'name': 'Cached', 'email': 'old@example.com', 'only': ['eu', 'spain']},
            'local': {'name': 'Local', 'email': 'local@example.com', 'only': ['spain']},
        }
        tracker.prepare(self.state)
        form = tracker.prepare_forms(self.state)[0]
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', '', '', '', 'austria')
        tracker.redraft(self.state)
        self.assertCountEqual([(r['broker'], r['law']) for r in self.state['requests'].values()], [('shared', 'at_gdpr'), ('old', 'at_gdpr')])
        roster.take(self.state, {'shared': {'name': 'Shared', 'email': 'shared@example.com', 'only': ['eu']}})
        self.assertNotIn('via', form)
        self.assertEqual({m['to'] for m in records.unsent(self.state)}, {'shared@example.com', 'old@example.com'})

    def test_spanish_sellers_from_issue_169(self):
        registry.MORE_LIST = self.more
        bundled = json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']
        found = registry.read_more()
        people = (('more-publiactivos-comunicaci-n-y-marketing-s-l', 'publiactivos.com'), ('more-coregistros-s-l-u', 'coregistros.com'),
                  ('more-miqado-baysync-solutions-s-l', 'miqado.com'), ('more-meydis-s-l', 'meydis.com'),
                  ('more-smspubli-commify-iberia-s-l', 'smspubli.com'), ('more-z99m-digital-consulting-s-l', 'z99m.com'),
                  ('more-globo-digital-s-l', 'globodigitalagency.com'), ('more-sfera-media-group-sfera-editores-espa-a-s-l-u', 'sfera.es'),
                  ('more-axesor-axesor-conocer-para-decidir-s-a-u', 'experian.com'))  # Axesor's privacy policy names the Experian Spain DPO
        at_work = (('more-camerdata-s-a', 'camerdata.es'), ('more-iberinform-internacional-s-a-u', 'iberinform.es'),
                   ('more-brekiadata-s-l', 'brekiadata.com'), ('more-infoempresa-europa-s-l', 'infoempresa.com'))  # sole traders and executives
        for (key, domain), business in [(pair, False) for pair in people] + [(pair, True) for pair in at_work]:
            self.assertEqual(found[key], bundled[key], key)
            self.assertEqual((found[key]['email'].partition('@')[2], found[key]['only'], found[key].get('business', False)), (domain, ['eu'], business), key)
        self.assertEqual(found['more-zinkdirect-s-l'], bundled['more-zinkdirect-s-l'])
        self.assertEqual(found['more-zinkdirect-s-l']['only'], ['argentina', 'chile', 'eu', 'mexico'], 'its lists cover Spain and the Latin American countries it names')
        self.assertEqual(found['more-infoempresa-europa-s-l']['request_subject'], 'Protección de Datos')
        looked_at = json.loads(registry.MORE_LIST.read_text(encoding='utf-8'))['looked_at']
        self.assertNotIn('Iberinform Internacional', looked_at, 'checked, then added: not both')
        for name in ('Kapta ListBroking S.L.', 'DMS Europe Ltd', 'Internetfiles / Telefiles', 'Acierto.com (Asesor Consumer Services, S.L.)',
                     'Todotest (Autoinet Interactivo, S.L.)', 'LeadGo (Vidika Martech Agency, S.L.U.)', 'TapTap Digital, S.L.', 'inAtlas (Intelligent Atlas, S.L.)'):
            self.assertIn(name, looked_at)

    def test_thirteen_uk_sellers_from_issue_195(self):
        registry.MORE_LIST = self.more
        bundled = json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']
        found = registry.read_more()
        sellers = (('more-192-com', '192.com'), ('more-click-laboratories-click-labs-group', 'clicklabsgroup.com'),
                   ('more-creative-flow', 'creative-flow.co.uk'), ('more-d2-media-grp-uk-getyaoffers', 'd2mediagroup.co.uk'),
                   ('more-datatrac', 'datatrac.co.uk'), ('more-dds-marketing-direct-data-squad', 'directdatasquad.com'),
                   ('more-dm-data', 'dmdata.co.uk'), ('more-emailmovers', 'emailmovers.com'),
                   ('more-getya-marketing-management-fzco-datamembership', 'datamembership.com'), ('more-latch-media', 'latchmedia.co.uk'),
                   ('more-data-partnership-tdp-agency', 'tdp.agency'),  # its compliance page; the privacy page's link points elsewhere
                   ('more-veriform', 'veriform.co.uk'), ('more-we-breathe-media', 'webreathemedia.com'))
        for key, domain in sellers:
            self.assertEqual(found[key], bundled[key], key)
            business = key == 'more-emailmovers'  # it sells work email addresses
            self.assertEqual((found[key]['email'].partition('@')[2], found[key]['only'], found[key].get('business', False)), (domain, ['uk'], business), key)
        self.assertEqual(found['more-192-com']['rights_url'], 'https://www.192.com/c01/new-request/')
        self.assertEqual(found['more-latch-media']['request_subject'], 'Information Request')
        looked_at = json.loads(registry.MORE_LIST.read_text(encoding='utf-8'))['looked_at']
        self.assertNotIn('192.com Ltd', looked_at, 'checked, then added: not both')

    def test_india_and_nepal_sellers(self):
        registry.MORE_LIST = self.more
        bundled = json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']
        found = registry.read_more()
        for key, domain in (('more-b2b-datamart', 'b2bdata.co.in'), ('more-datavanta', 'datavanta.in'),
                            ('more-india-biz-data', 'indiabizdata.com'), ('more-leadsetu', 'leadsetu.io')):
            self.assertEqual(found[key], bundled[key], key)
            self.assertEqual((addresses.email_domain(found[key]['website'].replace('https://', 'x@').replace('www.', '')), found[key]['only'], found[key].get('business', False)), (domain, ['india'], key != 'more-datavanta'), key)
        self.assertEqual(found['more-leadsetu']['email'].partition('@')[0], 'contact', 'the grievance address its own pages give')
        self.assertEqual(found['more-datavanta']['email'], '', 'datavanta.in takes no mail, so its form is the route')
        self.assertNotIn('business', found['more-datavanta'], 'its own pages sell a list of consumers too')
        techsalerator = found['more-techsalerator']
        self.assertEqual(techsalerator, bundled['more-techsalerator'])
        self.assertEqual((techsalerator['email'].partition('@')[2], techsalerator['only'], techsalerator.get('business', False)), ('techsalerator.com', ['bhutan', 'nepal', 'thailand', 'vietnam'], False))
        self.assertEqual(techsalerator['rights_url'], 'https://techsalerator.com/dont-sell-my-data')
        for key in ('more-b2b-datamart', 'more-datavanta', 'more-india-biz-data', 'more-leadsetu'):
            self.assertIn(key, coverage.reviewed('IN'), key)
        self.assertIn('more-techsalerator', coverage.reviewed('NP'))
        self.assertIn('more-techsalerator', coverage.reviewed('BT'))
        looked_at = json.loads(registry.MORE_LIST.read_text(encoding='utf-8'))['looked_at']
        for name in ('Sulekha', 'IndiaMART', 'CIB Nepal', 'Nepal Yellow Pages', 'NepalYP (Nepal Business Directory)', 'BizDire Nepal', 'NepaIndex', 'Birauta.com'):
            self.assertIn(name, looked_at)
        self.assertNotIn('Techsalerator', looked_at, 'checked, then added: not both')

    def test_thailand_sellers(self):
        registry.MORE_LIST = self.more
        bundled = json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']
        found = registry.read_more()
        for key, domain, mailbox, only, business in (('more-dataleadsupply', 'dataleadsupply.com', 'support', ['thailand'], False), ('more-frescodata', 'frescodata.com', 'legal', ['thailand', 'vietnam'], True)):
            self.assertEqual(found[key], bundled[key], key)
            self.assertEqual((found[key]['email'].partition('@')[2], found[key]['email'].partition('@')[0], found[key]['only'], found[key].get('business', False)), (domain, mailbox, only, business), key)
        ssbase = found['more-ss-base-albaly-group']
        self.assertEqual(ssbase, bundled['more-ss-base-albaly-group'])
        self.assertEqual((ssbase['email'].partition('@')[2], ssbase['email'].partition('@')[0], ssbase['only'], ssbase.get('business')), ('albaly.jp', 'corporate_sales', ['thailand'], True), 'the contact its deletion page and privacy policy give')
        self.assertEqual(found['more-techsalerator']['only'], ['bhutan', 'nepal', 'thailand', 'vietnam'])
        self.assertEqual(found['more-latest-mailing-database']['only'], ['bhutan', 'thailand', 'vietnam'])
        for key in ('more-dataleadsupply', 'more-frescodata', 'more-ss-base-albaly-group', 'more-techsalerator', 'more-latest-mailing-database'):
            self.assertIn(key, coverage.reviewed('TH'), key)
        looked_at = json.loads(registry.MORE_LIST.read_text(encoding='utf-8'))['looked_at']
        for name in ('Results Management Group (RMG Thailand)', 'B2C Email List (b2cemaillist.com)', 'Luna Park Media', 'Companydatabase', 'Marketing Expert 1', 'WaveLeads'):
            self.assertIn(name, looked_at)

    def test_austrian_swiss_and_german_sellers_reported_on_issue_242(self):
        registry.MORE_LIST = self.more
        bundled = json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']
        found = registry.read_more()
        for key, address, only, markets, business in (
                ('more-vsg-direktwerbung', ('office', 'vsgdirekt.at'), ['eu'], ('AT',), False),
                ('more-hofstetter-partners-direct-ag', ('info', 'hofstetter-partners.ch'), ['switzerland'], ('CH',), False),
                ('more-cohaga-ag', ('info', 'cohaga.ch'), ['switzerland'], ('CH',), True),
                ('more-address-base-kg', ('datenschutz', 'address-base.de'), ['eu', 'switzerland'], ('AT', 'CH', 'DE'), True),
                ('more-rexago-information', ('info', 'rexago.de'), ['eu', 'switzerland'], ('AT', 'CH', 'DE'), True)):
            self.assertEqual(found[key], bundled[key], key)
            self.assertEqual((tuple(found[key]['email'].split('@')), found[key]['only'], found[key].get('business', False)), (address, only, business), key)
            for market in ('AT', 'CH', 'DE', 'SE'):
                self.assertEqual(key in coverage.reviewed(market), market in markets, (key, market))
        looked_at = json.loads(registry.MORE_LIST.read_text(encoding='utf-8'))['looked_at']
        for name in ('CRIF GmbH (Austria, address publisher)', 'Dun & Bradstreet Austria GmbH', 'Liebetrau Listservice (RAD Rheinische Agentur für Direktmarketing GmbH)'):
            self.assertIn(name, looked_at)

    def test_german_language_sellers_reported_on_issue_320(self):
        registry.MORE_LIST = self.more
        bundled = json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']
        found, both = registry.read_more(), ['eu', 'switzerland']
        for key, address, only, markets, business in (
                ('more-gemini-direct-marketing-solutions', ('datenschutz', 'geminidirect.de'), ['eu'], ('DE',), False),
                ('more-orthdirekt-listmanagement', ('datenschutz', 'spenderadressen.de'), ['eu'], ('DE',), False),
                ('more-adpublisher-ag', ('datenschutz', 'adpublisher.com'), ['eu'], ('DE',), False),
                ('more-inside-lead', ('service', 'inside-lead.com'), ['eu'], ('DE',), False),
                ('more-vitalox-informationssysteme', ('datenschutz', 'vitalox.de'), ['eu'], ('DE',), False),
                ('more-tt-online-marketing', ('datenschutz', 'trusted-traffic.de'), both, ('AT', 'CH', 'DE'), False),
                ('more-interfon-adress', ('datenschutzbeauftragter', 'interfon-adress.de'), both, ('AT', 'CH', 'DE'), True)):
            self.assertEqual(found[key], bundled[key], key)
            self.assertEqual((tuple(found[key]['email'].split('@')), found[key]['only'], found[key].get('business', False)), (address, only, business), key)
            for market in ('AT', 'CH', 'DE', 'SE'):
                self.assertEqual(key in coverage.reviewed(market), market in markets, (key, market))
        looked_at = json.loads(registry.MORE_LIST.read_text(encoding='utf-8'))['looked_at']
        for name in ('eXotargets Data Network GmbH', 'PROLEAGION GmbH', 'Traffego GmbH', 'Smash Online GmbH', 'Green Heads Online-Performance GmbH'):
            self.assertIn(name, looked_at)

    def test_vietnam_sellers(self):
        registry.MORE_LIST = self.more
        bundled = json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']
        found = registry.read_more()
        for key, domain, mailbox, only, business in (
                ('more-techsalerator', 'techsalerator.com', 'info', ['bhutan', 'nepal', 'thailand', 'vietnam'], False),
                ('more-frescodata', 'frescodata.com', 'legal', ['thailand', 'vietnam'], True),
                ('more-latest-mailing-database', 'latestdatabase.com', 'remove', ['bhutan', 'thailand', 'vietnam'], False)):
            self.assertEqual(found[key], bundled[key], key)
            self.assertEqual((found[key]['email'].partition('@')[2], found[key]['email'].partition('@')[0], found[key]['only'], found[key].get('business', False)), (domain, mailbox, only, business), key)
        for key in ('ca-1052', 'more-arounddeal', 'more-kompass-international-sasu', 'more-moltsets', 'more-trade-desk',
                    'more-techsalerator', 'more-frescodata', 'more-latest-mailing-database'):
            self.assertIn(key, coverage.reviewed('VN'), key)
        looked_at = json.loads(registry.MORE_LIST.read_text(encoding='utf-8'))['looked_at']
        for name in ('Sale Leads', 'Global Email Database', 'Buy Email Marketing Lists', 'Reach Gulf Business', 'Hot Leads Vault',
                     'LocalLeads', 'B2B Connection', 'DataSN', 'Mailing List Store', 'ĐúngKhách'):
            self.assertIn(name, looked_at)
        for name in ('Techsalerator', 'FrescoData LLC', 'Latest Mailing Database'):
            self.assertNotIn(name, looked_at, 'checked, then added: not both')

    def test_bhutan_seller(self):
        registry.MORE_LIST = self.more
        bundled = json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']
        found = registry.read_more()
        key = 'more-latest-mailing-database'
        self.assertEqual(found[key], bundled[key])
        self.assertEqual((found[key]['email'].partition('@')[2], found[key]['email'].partition('@')[0], found[key]['only'], found[key].get('business', False)),
                         ('latestdatabase.com', 'remove', ['bhutan', 'thailand', 'vietnam'], False), 'it sells consumer records for Thailand and Vietnam too, so it is not left off as a work-contact seller')
        self.assertEqual(found[key]['rights_url'], 'https://www.latestdatabase.com/opt-out')
        self.assertIn(key, coverage.reviewed('BT'))
        self.assertNotIn(key, coverage.reviewed('NP'))

    def test_publicrecords_takes_email_and_keeps_its_listing_removal_form(self):
        registry.MORE_LIST = self.more
        key = 'more-publicrecords-us'
        entry = registry.read_more()[key]
        self.assertEqual(entry, json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers'][key])
        self.assertEqual(entry['email'], 'support@' + 'publicrecords.us')
        self.assertEqual(entry['rights_url'], 'https://dashboard.mypublicrecords.us/opt-out')
        self.assertEqual(set(entry['only']), set(laws.US_PLACES))
        self.person()
        roster.take(self.state, {key: dict(entry, email='')})
        sheet = tracker.prepare_forms(self.state, match='PublicRecords.us')[0]
        roster.take(self.state, {key: entry})
        self.assertFalse(records.form_waiting(sheet))
        self.assertIn('To: ' + entry['email'], Path(sheet['draft']).read_text(encoding='utf-8'))
        self.assertEqual([item['ref'] for item in records.unsent(self.state)], [sheet['ref']])
        self.assertEqual(tracker.prepare(self.state, match='PublicRecords.us'), [])
        tracker.mark_sent(self.state, [sheet['ref']])
        roster.take(self.state, {key: dict(entry, email='')})
        roster.take(self.state, {key: entry})
        self.assertEqual(records.unsent(self.state), [])

    def test_eu_directories_and_the_joint_czech_and_slovak_office(self):
        registry.MORE_LIST = self.more
        listed = registry.read_more()
        bundled = json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']
        keys = {key for key, entry in listed.items() if any(word in entry['name'] for word in
                ('AddressPoint AB', 'Dun & Bradstreet Czech', 'Dun & Bradstreet Slovakia', 'Infoservice i Kalmar', 'SUPEReROI', 'TSmedia'))}
        self.assertEqual(len(keys), 5)
        for key in keys:
            self.assertEqual(listed[key]['only'], ['eu'])
            self.assertEqual(bundled[key], listed[key])
        self.person('california')
        roster.take(self.state, {key: listed[key] for key in keys})
        self.assertFalse(keys.intersection(r['broker'] for r in tracker.prepare_forms(self.state, 9999)))
        self.state['profile']['place'] = 'eu'
        letters = [r['broker'] for r in tracker.prepare(self.state, 9999) if r['broker'] in keys]
        self.assertCountEqual(letters, ['more-addresspoint-ab', 'more-dun-bradstreet-czech-republic-and-slovakia',
                                        'more-infoservice-i-kalmar-ab', 'more-tsmedia-telefonski-imenik-slovenije-tis'])
        forms = [r['broker'] for r in tracker.prepare_forms(self.state, 9999) if r['broker'] in keys]
        self.assertEqual(len(forms), 1)
        self.assertEqual(listed[forms[0]]['rights_url'], 'https://adressfakta.se/registerutdrag/')

    def test_allpeople_uses_its_removal_tool_only_for_us_work_contacts(self):
        registry.MORE_LIST = self.more
        key = 'more-allpeople'
        entry = registry.read_more()[key]
        bundled = json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']
        self.assertEqual(bundled[key], entry)
        self.assertEqual(set(entry['only']), set(laws.US_PLACES))
        self.assertEqual(entry['rights_url'], 'https://allpeople.com/removal')
        self.assertEqual(entry['email'], '')
        self.person('california')
        roster.take(self.state, {key: entry})
        self.assertFalse(tracker.prepare_forms(self.state))
        self.assertEqual([r['broker'] for r in tracker.prepare_forms(self.state, match='AllPeople')], [key])

    def test_new_zealand_and_singapore_routes_stay_in_their_own_markets(self):
        registry.MORE_LIST = self.more
        found = registry.read_more()
        self.person('new_zealand')
        roster.take(self.state, {key: found[key] for key in ('more-data-iq', 'more-recordowl')})
        self.assertEqual([r['broker'] for r in tracker.prepare(self.state, match='Data-IQ')], ['more-data-iq'])
        self.assertFalse(tracker.prepare_forms(self.state, match='RecordOwl'))
        self.state['profile']['place'] = 'singapore'
        self.assertFalse(tracker.prepare_forms(self.state), 'work contacts are off by default')
        self.assertEqual([r['broker'] for r in tracker.prepare_forms(self.state, match='RecordOwl')], ['more-recordowl'])
        self.assertEqual(found['more-recordowl']['email'], '')
        self.assertEqual(found['more-recordowl']['rights_url'], 'https://recordowl.com/contact?topic=data')

    def test_kerko_points_to_the_profile_removal_instructions(self):
        registry.MORE_LIST = self.more
        kerko = registry.read_more()['more-kerko']
        self.assertEqual(kerko['only'], ['kosovo'])
        self.assertTrue(kerko['business'])
        self.assertEqual(kerko['email'], '')
        self.assertEqual(kerko['rights_url'], 'https://kerko.com/en/privacy')

    def test_todosbiz_has_one_optional_route_for_its_supported_markets(self):
        registry.MORE_LIST = self.more
        key = 'more-todosbiz'
        entry = registry.read_more()[key]
        self.assertEqual(entry['rights_url'], 'https://www.todosbiz.com/en/contact')
        self.assertEqual(entry['email'], '')
        self.assertEqual(set(entry['only']), {'costa_rica', 'el_salvador', 'nicaragua', 'panama',
                                              'dominican_republic', 'jamaica', 'barbados', 'bahamas',
                                              'belize', 'guatemala', 'honduras', 'trinidad_tobago', 'guyana', 'suriname'})
        self.person('mexico')
        roster.take(self.state, {key: entry})
        self.assertFalse(tracker.prepare_forms(self.state, match='TodosBiz'))
        for place in ('belize', 'guatemala', 'honduras', 'trinidad_tobago', 'guyana', 'suriname'):
            self.state['profile']['place'] = place
            request = tracker.prepare_forms(self.state, match='TodosBiz')[0]
            self.assertEqual(request['law'], 'policy')
            self.assertIn('your privacy policy', request['body'])
            del self.state['requests'][request['ref']]
        self.state['profile']['place'] = 'jamaica'
        self.assertFalse(tracker.prepare_forms(self.state))
        roster.business(self.state, True)
        self.assertEqual([r['broker'] for r in tracker.prepare_forms(self.state)], [key])

    def test_batchdata_and_vermont_lookup_are_available_across_us_choices(self):
        registry.MORE_LIST = self.more
        entry = registry.read_more()['more-batchdata-entree']
        self.assertEqual(set(entry['only']), set(laws.US_PLACES))
        self.assertEqual(entry['rights_url'], 'https://batchdata.io/your-privacy-choices')
        self.assertFalse(entry['email'])
        for place in laws.US_PLACES + ('other',):
            tips = person.more({'profile': {'place': place}})
            self.assertEqual(any('bizfilings.vermont.gov/databrokersearch/Search' in line for line in tips), place != 'other')

    def test_one_dateas_form_covers_argentina_and_paraguay(self):
        registry.MORE_LIST = self.more
        key = 'more-dateas'
        entry = registry.read_more()[key]
        self.assertEqual(entry['only'], ['argentina', 'paraguay'])
        self.assertEqual(entry, json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers'][key])
        self.person('paraguay')
        roster.take(self.state, {key: entry})
        self.assertEqual([r['broker'] for r in tracker.prepare_forms(self.state)], [key])

    def test_argentina_and_mexico_match_the_published_request_routes(self):
        registry.MORE_LIST = self.more
        found = registry.read_more()
        self.person('argentina')
        keys = ('more-dateas', 'more-riesgo-online', 'more-b2bhint')
        roster.take(self.state, {key: found[key] for key in keys})
        self.assertEqual([r['broker'] for r in tracker.prepare_forms(self.state)], ['more-dateas'])
        request = tracker.prepare(self.state, match='Riesgo Online')[0]
        self.assertEqual(request['subject'], 'DERECHO DE RECTIFICACIÓN, ACTUALIZACIÓN O SUPRESIÓN [' + request['ref'] + ']')
        self.assertIn('Law No. 25,326', request['body'])
        self.assertIn(laws.LAW_NAME['ley_25326'], tracker.prepare(self.state, 1)[0]['subject'])
        self.assertFalse(tracker.prepare_forms(self.state, match='B2BHint'))
        self.state['profile']['place'] = 'mexico'
        self.assertFalse(tracker.prepare_forms(self.state))
        self.assertEqual([r['broker'] for r in tracker.prepare_forms(self.state, match='B2BHint')], ['more-b2bhint'])

    def test_serasa_preferences_and_swedish_identity_checks_stay_personal(self):
        registry.MORE_LIST = self.more
        brokers = registry.usable(json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers'])
        keys = ['more-serasa', 'more-marknadsinformation-analys-mia-ab']
        self.person('brazil')
        self.state['brokers'].clear()
        roster.take(self.state, {key: brokers[key] for key in keys})
        self.assertEqual(tracker.prepare(self.state), [])
        form, = tracker.prepare_forms(self.state)
        self.assertEqual(form['broker'], 'more-serasa')
        self.assertIn('Quero interromper', form['body'])
        self.assertNotIn(self.state['profile']['name'], form['body'])
        self.assertTrue(addresses.form_url(brokers[form['broker']]).endswith('/gerenciar-preferencias'))
        self.state['profile']['place'] = 'eu'
        self.assertEqual(tracker.prepare(self.state), [])
        swedish, = tracker.prepare_forms(self.state)
        self.assertIn('DM-spärr', swedish['body'])

    def test_shared_privacy_routes_and_superseded_drafts(self):
        registry.MORE_LIST = self.more
        raw = json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']
        brokers = registry.usable(raw)
        for key in ('or-data-00112', 'or-data-00275', 'tx-20250138', 'tx-20260176', 'or-data-00467', 'tx-20260118'):
            self.assertNotIn(key, brokers)
            self.assertIn(raw[key]['same_as'], brokers)
        for key in ('ca-1350', 'tx-20250120', 'ca-1234', 'or-data-00313', 'tx-20250174'):
            self.assertNotIn(key, brokers)
        for key in ('ca-1123', 'ca-1173', 'ca-1319', 'ca-1421', 'ca-1450', 'ca-1746', 'tx-20240025'):  # tx-20240025: AmeriList, issue 173; ca-1450: Milestone, issue 213
            self.assertEqual(brokers[key]['email'], registry.corrections()['found'][key]['email'])
            self.assertNotEqual(brokers[key]['email'], raw[key]['email'])
        self.assertTrue(brokers['ca-1450']['email'].startswith('privacy@'))
        self.assertEqual(brokers['ca-1450']['rights_url'], 'https://www.milestonemarketingsolutions.com/privacy-policy')
        self.assertEqual(brokers['ca-1123']['request_subject'], 'Forget me')
        self.assertEqual(brokers['ca-1319']['rights_url'], 'https://www.outbrain.com/privacy/')
        self.assertNotEqual(brokers['ca-1319']['email'], brokers['ca-1318']['email'], 'legacy Outbrain uses a different privacy route from Teads ads')
        self.person('california')
        roster.take(self.state, {'ca-1746': raw['ca-1746']})
        draft, = tracker.prepare(self.state, match='DealMachine')
        roster.take(self.state, {'ca-1746': brokers['ca-1746']})
        self.assertEqual(draft['subject'], 'Privacy Rights Request [' + draft['ref'] + ']')
        self.assertEqual(self.state['brokers']['ca-1746']['email'], brokers['ca-1746']['email'])
        roster.take(self.state, {'ca-1123': raw['ca-1123']})
        endgame, = tracker.prepare(self.state, match='Endgame')
        roster.take(self.state, {'ca-1123': brokers['ca-1123']})
        self.assertEqual(endgame['subject'], 'Forget me [' + endgame['ref'] + ']')
        self.assertIn('To: ' + brokers['ca-1123']['email'], Path(endgame['draft']).read_text(encoding='utf-8'))

    def test_a_refresh_can_drop_a_brokers_special_subject(self):
        registry.MORE_LIST = self.more
        self.person('argentina')
        key = 'more-riesgo-online'
        entry = registry.read_more()[key]
        roster.take(self.state, {key: entry})
        self.assertIn('request_subject', self.state['brokers'][key])
        del entry['request_subject']
        roster.take(self.state, {key: entry})
        request = tracker.prepare(self.state, match='Riesgo Online')[0]
        self.assertIn(laws.LAW_NAME['ley_25326'], request['subject'])

    def test_a_seller_of_work_contacts_is_written_to_only_once_the_person_turns_it_on(self):  # issue 94
        registry.MORE_LIST = Path(self.folder.name, 'more.json')
        registry.MORE_LIST.write_text(json.dumps({'brokers': [
            {'name': 'Prospect Lists Example', 'email': 'privacy@prospects.example.com', 'website': 'https://prospects.example.com', 'evidence': 'https://prospects.example.com/lists', 'checked': '2026-12-06', 'business': True},
            {'name': 'People Finder Example', 'email': 'privacy@finder.example.com', 'website': 'https://finder.example.com', 'evidence': 'https://finder.example.com/about', 'checked': '2026-12-06'}]}), encoding='utf-8')
        found = registry.read_more()
        seller = next(key for key, broker in found.items() if broker.get('business'))
        finder = next(key for key in found if key != seller)
        self.assertNotIn('business', found[finder])
        self.person('california')
        roster.take(self.state, found)
        written = {r['broker'] for r in tracker.prepare(self.state, 9999) + tracker.prepare_forms(self.state, 9999)}
        self.assertIn(finder, written)
        self.assertNotIn(seller, written, 'off until the person turns it on, for the routine too')
        self.assertEqual(roster.find_brokers(self.state, 'Prospect')['brokers'][0]['status'], 'sells work contacts; written to only after "business on"')
        self.assertTrue(tracker.status(self.state)['work_contact_sellers'].startswith('not written to'))
        # A word that merely appears in its name does not bring it in; its whole name writes to that one company.
        self.assertEqual(tracker.prepare(self.state, 9999, 'lists'), [])
        named = tracker.prepare(self.state, 9999, 'prospect lists example')
        self.assertEqual([r['broker'] for r in named], [seller])
        del self.state['requests'][named[0]['ref']]
        # Turned on, the next letters include it.
        self.assertTrue(roster.business(self.state, True)['written_to'])
        made = tracker.prepare(self.state, 9999)
        self.assertEqual([r['broker'] for r in made], [seller])
        # Turned off again, its unsent letter is thrown away and nothing new is written to it.
        self.assertEqual(roster.business(self.state, False), {'written_to': False, 'companies': 1, 'what': roster.WORK_CONTACTS})
        self.assertNotIn(made[0]['ref'], self.state['requests'])
        self.assertEqual(tracker.prepare(self.state, 9999), [])
        # A letter that already went out carries on: its replies and reminders are still the person's.
        roster.business(self.state, True)
        sent = tracker.prepare(self.state, 1)[0]
        tracker.mark_sent(self.state, [sent['ref']])
        roster.business(self.state, False)
        self.assertEqual(self.state['requests'][sent['ref']]['state'], 'sent')
        # Over MCP and on the command line it is the same switch; leaving out "on" only looks.
        storage.save(self.state)
        self.assertTrue(mcp_server.call_tool('fdb_business', {'on': 'yes'})['written_to'])
        self.assertTrue(mcp_server.call_tool('fdb_business', {})['written_to'])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli.main(['business', 'off'])
        self.assertIn('1 companies on your list sell work contacts. They are not written to.', out.getvalue())
        self.assertFalse(storage.load()['business'])

    def test_a_list_update_that_marks_a_company_as_a_work_contact_seller_takes_back_its_unsent_letter(self):  # issue 94
        registry.MORE_LIST = Path(self.folder.name, 'more.json')
        entry = {'name': 'Prospect Lists Example', 'email': 'privacy@prospects.example.com', 'website': 'https://prospects.example.com', 'evidence': 'https://prospects.example.com/lists', 'checked': '2026-12-06'}
        registry.MORE_LIST.write_text(json.dumps({'brokers': [entry]}), encoding='utf-8')
        self.person('california')
        roster.take(self.state, registry.read_more())
        waiting = [r for r in tracker.prepare(self.state, 9999) if r['broker'].startswith('more-')]
        self.assertEqual(len(waiting), 1, 'before it is marked, everyone writes to it')
        registry.MORE_LIST.write_text(json.dumps({'brokers': [dict(entry, business=True)]}), encoding='utf-8')
        with mock.patch.object(registry, 'SOURCES', [dict(source, url='') for source in registry.SOURCES]):
            roster.load_brokers(self.state)
        seller = waiting[0]['broker']
        self.assertTrue(self.state['brokers'][seller]['business'], 'the mark reaches a copy of the list made before it')
        self.assertNotIn(waiting[0]['ref'], self.state['requests'], 'the letter nobody saw yet is taken back')
        self.assertNotIn(seller, {r['broker'] for r in tracker.prepare(self.state, 9999)})
        # Someone who turned the class on keeps theirs.
        roster.business(self.state, True)
        kept = [r for r in tracker.prepare(self.state, 9999) if r['broker'] == seller]
        self.assertEqual(len(kept), 1)
        with mock.patch.object(registry, 'SOURCES', [dict(source, url='') for source in registry.SOURCES]):
            roster.load_brokers(self.state)
        self.assertIn(kept[0]['ref'], self.state['requests'])

    def test_a_registry_typo_is_corrected_in_every_copy_of_the_list(self):  # issue 48
        # Each person's run reads the live California registry again, so a correction lives in more_brokers.json, never in brokers.json.
        registry.MORE_LIST = self.more
        fixes, row = registry.corrections(), json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']['ca-1239']  # Adttribution, as California lists it
        self.assertIn(row['email'], fixes['dead'], 'the shipped list keeps what the registry says; the fix sits beside it')
        fixed = registry.usable({'ca-1239': row})['ca-1239']
        self.assertEqual((fixed['email'], fixed['rights_url']), (fixes['found']['ca-1239']['email'], fixes['found']['ca-1239']['rights_url']))
        # MaxMind: California and Texas give one employee's mailbox, which MaxMind asked people to stop using; Oregon gives the privacy team's.
        bundled = registry.usable(json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers'])
        self.assertEqual(bundled['ca-1080']['email'], json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']['or-data-00151']['email'])

    def test_without_a_connection_the_list_shipped_with_the_tool_is_used(self):
        if not registry.BUNDLED_LIST.exists():
            self.skipTest('no bundled list yet')
        with mock.patch.object(urllib.request, 'urlopen', side_effect=OSError('offline')):
            counts = roster.load_brokers(self.state)
        self.assertEqual(counts['from'], 'the list shipped with this tool')
        self.assertGreater(len(self.state['brokers']), 100)

    def test_a_test_that_does_not_stand_in_for_the_network_is_offline(self):
        # Four tests ran a scheduled run or a list refresh with no stand-in, one of them in a second copy of the tool, and
        # each asked the California registry for its file. A test with a temporary home now starts offline, and the list
        # shipped with the tool stands in as it does for a person offline.
        with self.assertRaises(OSError):
            urllib.request.urlopen('https://registry.example.com/list.csv')
        with self.assertRaises(OSError):
            registry.fetch('https://registry.example.com/list.csv')
        if registry.BUNDLED_LIST.exists():
            self.assertEqual(roster.load_brokers(self.state)['from'], 'the list shipped with this tool')
        self.person('california')
        self.assertEqual(tracker.routine(self.state, 0)['sent'], [], 'a scheduled run goes on without the registry')

    def test_a_company_merged_or_left_out_later_leaves_a_copy_of_the_list_made_before(self):
        self.person('california')
        self.state['brokers'] = {key: {'name': name, 'email': 'privacy@' + key + '.example.com', 'website': ''}
                                 for key, name in (('ca-1', 'Alpha Data'), ('tx-2', 'Alpha Data Marketing'), ('tx-3', 'Beta Data Corp'), ('or-data-4', 'Gamma Tax Office'))}
        written = {r['broker']: r for r in tracker.prepare(self.state, 10)}
        tracker.mark_sent(self.state, [written['tx-3']['ref']])  # written to before the list learned Beta is Alpha's copy
        later = {'ca-1': {'name': 'Alpha Data', 'email': 'privacy@ca-1.example.com', 'website': ''},
                 'tx-2': {'name': 'Alpha Data Marketing', 'email': 'privacy@ca-1.example.com', 'website': '', 'same_as': 'ca-1'},
                 'tx-3': {'name': 'Beta Data Corp', 'email': 'privacy@tx-3.example.com', 'website': '', 'same_as': 'ca-5'},
                 'ca-5': {'name': 'Beta Data', 'email': 'privacy@ca-5.example.com', 'website': ''},
                 'or-data-4': {'name': 'Gamma Tax Office', 'email': 'privacy@or-data-4.example.com', 'website': ''}}
        with mock.patch.object(registry, 'gather', return_value=({'brokers': later, 'sources': {}}, [])), \
                mock.patch.object(registry, 'corrections', return_value={'left_out': {'or-data-4': {'why': 'a tax office'}}}):
            counts = roster.load_brokers(self.state)
        self.assertEqual(counts['dropped'], 2)
        self.assertNotIn('tx-2', self.state['brokers'], 'the second copy of Alpha is gone, and so is its unsent letter')
        self.assertNotIn('or-data-4', self.state['brokers'])
        self.assertEqual({r['broker'] for r in self.state['requests'].values()}, {'ca-1', 'tx-3'})
        self.assertEqual(self.state['brokers']['tx-3']['same_as'], 'ca-5', 'a letter that went out keeps its broker, for the replies')
        self.assertEqual(tracker.prepare(self.state, 10), [], 'Beta was asked through its other copy; nobody gets a second letter')

    def test_a_merged_copy_kept_for_replies_is_never_written_to_again(self):
        self.person('california')
        self.state['brokers'] = {
            'tx-3': {'name': 'Beta Data Corp', 'email': 'privacy@tx-3.example.com', 'website': ''},
            'ca-5': {'name': 'Beta Data', 'email': 'privacy@ca-5.example.com', 'website': ''},
            'tx-form': {'name': 'Form Beta Corp', 'email': '', 'website': 'https://formbeta.example.com', 'rights_url': 'https://formbeta.example.com/optout'},
            'ca-form': {'name': 'Form Beta', 'email': '', 'website': 'https://formbeta.example.com', 'rights_url': 'https://formbeta.example.com/optout'},
        }
        first = tracker.prepare(self.state, 1, match='Beta Data Corp')[0]
        tracker.mark_sent(self.state, [first['ref']])
        form_req = tracker.prepare_forms(self.state, 1, match='Form Beta Corp')[0]
        tracker.mark_sent(self.state, [form_req['ref']])
        roster.forget(self.state, {'tx-3': 'ca-5', 'tx-form': 'ca-form'})

        # Once the old request finishes and ages past AGAIN_DAYS, only the canonical copy should be written to.
        first['state'] = 'done'
        first['sent_at'] = clock.now() - (tracker.AGAIN_DAYS + 1) * clock.DAY
        second_round = tracker.prepare(self.state, 10)
        self.assertEqual([r['broker'] for r in second_round], ['ca-5'], 'only the canonical entry gets the next letter, never the merged alias')

        # Even while ca-5 is actively sent, a follow-up prepare() must never draft a letter to the merged alias.
        tracker.mark_sent(self.state, [second_round[0]['ref']])
        self.assertEqual(tracker.prepare(self.state, 10), [], 'the merged alias is not drafted while the canonical entry is open')

        # Same for form-only aliases kept for replies.
        self.state['requests'].pop(form_req['ref'])
        form_round = tracker.prepare_forms(self.state, 10)
        self.assertEqual([r['broker'] for r in form_round], ['ca-form'], 'only the canonical form-only entry gets a form sheet')

    def test_the_bundled_list_if_present_is_real_and_credited(self):
        if not registry.BUNDLED_LIST.exists():
            self.skipTest('no bundled list yet')
        bundled = json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))
        self.assertEqual(sorted(bundled['sources']), sorted(source['key'] for source in registry.SOURCES))
        for source in registry.SOURCES:
            self.assertIn(source['name'], bundled['credit'])
            self.assertEqual(bundled['sources'][source['key']]['url'], source['url'])
            self.assertEqual(bundled['sources'][source['key']]['page'], source['page'], 'the monthly reminder sends people to the page in the bundled list')
            if not source['url']:
                self.assertRegex(bundled['sources'][source['key']]['captured'], r'^\d{4}-\d\d-\d\d$', 'a hand-refreshed registry says when it was taken')
        self.assertGreater(len(registry.usable(bundled['brokers'])), 100)
        for key, broker in bundled['brokers'].items():
            self.assertRegex(key, r'^(ca-\d+|or-[a-z]+-\d+|tx-\d+|more-[a-z0-9-]+|app-[a-z0-9-]+|ai-[a-z0-9-]+|tel-[a-z0-9-]+)$')
            self.assertEqual(sorted(k for k in broker if k not in ('same_as', 'delete_url', 'export_url', 'only', 'business', 'request_subject', 'language', 'ai', 'ai_umber_finch')), ['email', 'name', 'rights_url', 'source', 'website'])
            if 'business' in broker:
                self.assertIs(broker['business'], True)
                self.assertTrue(key.startswith('more-'), 'only a hand-added entry is marked as a seller of work contacts; registry entries are unchanged')
            if 'same_as' in broker:
                self.assertIn(broker['same_as'], bundled['brokers'])
                self.assertNotIn('same_as', bundled['brokers'][broker['same_as']], 'a duplicate points at a real entry, never at another duplicate')

    def test_only_a_registry_whose_website_allows_it_is_fetched_by_the_program(self):
        allowed = [source['key'] for source in registry.SOURCES if source['url']]
        self.assertEqual(allowed, ['ca'], 'Oregon forbids automated fetching and Texas has no file to fetch; a person downloads those')
        calls = []

        def fetcher(url, known=None):
            calls.append(url)
            return REGISTRY, {}

        with mock.patch.object(registry, 'MORE_LIST', Path(self.folder.name, 'more.json')):
            registry.gather(None, fetcher)
        self.assertEqual(calls, [registry.REGISTRY_URL])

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

        with mock.patch.object(registry, 'SOURCES', [dict(source, least=least) for source in registry.SOURCES]), mock.patch.object(registry, 'MORE_LIST', Path(self.folder.name, 'more.json')):
            data, problems = registry.gather(old, fetcher, files=files)
        self.calls = calls
        return data, problems

    def test_oregon_and_texas_are_read_and_a_company_listed_twice_is_written_to_once(self):
        found = registry.read_oregon(OREGON)
        self.assertEqual(sorted(found), ['or-data-00009', 'or-data-00010', 'or-data-00011'])
        self.assertEqual(found['or-data-00009'], {'name': 'Example Broker 7 LLC', 'email': 'optout@broker7.example.com', 'website': 'broker7.example.com',
                                                  'rights_url': 'https://broker7.example.com/dont_sell', 'source': 'oregon registry'})
        self.assertEqual(found['or-data-00011']['email'], '', 'a broker with no email is kept; its form page is its route')
        texas = registry.read_texas(TEXAS)
        self.assertEqual(sorted(texas), ['tx-20240001', 'tx-20240002'])
        self.assertEqual(texas['tx-20240002'], {'name': 'Texas Only Broker LLC', 'email': 'privacy@texasonly.example.com', 'website': 'www.texasonly.example.com',
                                                'rights_url': 'https://texasonly.example.com/optout', 'source': 'texas registry'})
        for reader in (registry.read_oregon, registry.read_texas):
            with self.assertRaises(errors.Oops):
                reader('Wrong,Columns\n1,2\n')
        self.assertEqual(registry.name_key('Example Broker 7, Inc. d/b/a Seven'), registry.name_key('EXAMPLE BROKER 7 LLC'))
        self.assertNotEqual(registry.name_key('Example Broker 7'), registry.name_key('Example Broker 70'))
        data, problems = self.gathered({'ca': REGISTRY, 'or': OREGON, 'tx': TEXAS})
        self.assertEqual(problems, [])
        self.assertEqual(data['brokers']['or-data-00009']['same_as'], 'ca-7', 'California listed it first')
        self.assertEqual(data['brokers']['tx-20240001']['same_as'], 'or-data-00010', 'Oregon listed it before Texas')
        self.assertNotIn('same_as', data['brokers']['ca-7'])
        self.assertEqual(len(registry.usable(data['brokers'])), 33, '30 from California, 2 only Oregon has, 1 only Texas has')
        # An address known to be dead gives way to the one another registry lists for the same company, or to none.
        twice = {'ca-1': {'name': 'Twice Listed LLC', 'email': 'gone@dead.example.com', 'website': 'https://twice.example.com'},
                 'tx-1': {'name': 'Twice Listed', 'email': 'privacy@twice.example.com', 'website': 'https://twice.example.com', 'same_as': 'ca-1'},
                 'ca-2': {'name': 'Once Listed LLC', 'email': 'Gone@Other.example.com', 'website': 'https://once.example.com'}}
        self.assertEqual([b['email'] for b in registry.usable(twice).values()], ['gone@dead.example.com', 'Gone@Other.example.com'], 'nothing changes while no address is marked dead')
        registry.MORE_LIST = Path(self.folder.name, 'dead.json')
        registry.MORE_LIST.write_text(json.dumps({'dead': {'gone@dead.example.com': 'no mail records', 'gone@other.example.com': 'no mail records'}}), encoding='utf-8')
        self.assertEqual({k: b['email'] for k, b in registry.usable(twice).items()}, {'ca-1': 'privacy@twice.example.com', 'ca-2': ''})
        # A registrant that has closed, or that its own pages show is no broker, is written to by nobody.
        registry.MORE_LIST.write_text(json.dumps({'left_out': {'ca-2': {'name': 'Once Listed LLC', 'checked': '2026-11-29', 'why': 'closed'}}}), encoding='utf-8')
        self.assertEqual(list(registry.usable(twice)), ['ca-1'])
        shipped = json.loads(self.more.read_text(encoding='utf-8'))
        self.assertTrue(shipped['left_out'] and all(entry.get('name') and entry.get('checked') and len(entry.get('why', '')) > 20 for entry in shipped['left_out'].values()), 'every registrant left out says when it was read and why')
        self.assertRegex(data['sources']['or']['captured'], r'^\d{4}-\d\d-\d\d$')

    def test_everything_waiting_goes_to_the_address_the_list_has_when_it_goes(self):
        """Issue 35: 5x5's registered address stopped taking mail. Once it is marked dead, nothing more goes there."""
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.org', '', '', '', 'other')
        two = {'ca-1': {'name': 'One Listed LLC', 'email': 'gone@one.example.com'}, 'or-1': {'name': 'One', 'email': 'privacy@one.example.com', 'same_as': 'ca-1'},
               'ca-2': {'name': 'Two Listed LLC', 'email': 'gone@two.example.com'}, 'or-2': {'name': 'Two', 'email': 'privacy@two.example.com', 'same_as': 'ca-2'}}
        roster.take(self.state, registry.usable(two))
        first = tracker.prepare(self.state, 2)[0]
        tracker.mark_sent(self.state, [first['ref']])
        first['due_at'] = 1
        tracker.chase(self.state)  # a reminder waits, written while the old address was the only one known
        registry.MORE_LIST = Path(self.folder.name, 'dead.json')
        registry.MORE_LIST.write_text(json.dumps({'dead': {'gone@one.example.com': 'no mail records', 'gone@two.example.com': 'no mail records'}}), encoding='utf-8')
        roster.take(self.state, registry.usable(two))
        self.assertEqual(sorted((i['label'], i['to']) for i in records.unsent(self.state)), [('reminder', 'privacy@one.example.com'), ('request', 'privacy@two.example.com')])

    def test_a_copy_of_the_list_made_before_an_update_is_brought_up_to_date_before_anything_goes(self):
        """Issue 104: letters written from a copy of the list made before 5x5's and Adttribution's addresses were found dead
        still went there, because only "brokers" and "auto" refreshed a person's copy. The first run after the lists change does."""
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.org', '', '', '', 'other')
        two = {'ca-1': {'name': 'One Listed LLC', 'email': 'gone@one.example.com', 'website': ''}, 'tx-1': {'name': 'One Listed LLC', 'email': 'privacy@one.example.com', 'website': '', 'same_as': 'ca-1'}}
        roster.take(self.state, registry.usable(two))  # the copy as the version before the update made it
        letter = tracker.prepare(self.state, 1)[0]
        storage.save(self.state)
        self.assertEqual(records.unsent(self.state)[0]['to'], 'gone@one.example.com')
        self.assertIn('To: gone@one.example.com', Path(letter['draft']).read_text(encoding='utf-8'))
        registry.MORE_LIST.write_text(json.dumps({'dead': {'gone@one.example.com': 'no mail records'}}), encoding='utf-8')  # the update
        later = lambda: ({'brokers': json.loads(json.dumps(two)), 'sources': {}}, [])
        with mock.patch.object(registry, 'gather', side_effect=lambda *a, **k: later()) as gather, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(['status']), 0)
            self.assertEqual(cli.main(['status']), 0)
        self.assertEqual(gather.call_count, 1, 'once after the update, not on every run')
        self.assertEqual([(i['ref'], i['to']) for i in records.unsent(storage.load())], [(letter['ref'], 'privacy@one.example.com')])
        self.assertIn('To: privacy@one.example.com', Path(letter['draft']).read_text(encoding='utf-8'), 'the saved draft must match the send queue')
        registry.MORE_LIST.write_text(json.dumps({'dead': {'gone@one.example.com': 'no mail records'}, 'same': {}}), encoding='utf-8')  # another update
        with mock.patch.object(registry, 'gather', side_effect=lambda *a, **k: later()) as gather:
            mcp_server.call_tool('fdb_status', {})
            self.assertEqual(gather.call_count, 1, 'an AI over MCP gets the same')
            mcp_server.call_tool('fdb_import_brokers', {})
            self.assertEqual(gather.call_count, 2, 'loading the list on purpose loads it once, not once more first')

    def test_identifier_brokers_have_manual_steps_instead_of_letters_or_form_sheets(self):
        registry.MORE_LIST = self.more
        keys = {'ca-1013', 'ca-1066', 'ca-1174', 'ca-1186', 'ca-1350', 'ca-1358', 'ca-1574', 'ca-1624', 'more-kinesso-uk-services'}
        raw = json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']
        fixes = registry.corrections()
        self.assertFalse(keys.intersection(registry.usable(raw)))
        self.assertFalse(keys.intersection(registry.read_more()))
        self.assertFalse(keys.intersection(fixes['found']))
        # If California drops a registration, Oregon and Texas can each become the first listing.
        aliases = {k: dict(v, same_as='') for k, v in raw.items() if v.get('same_as') in keys}
        self.assertEqual(set(aliases), {'or-data-00220', 'tx-20240020', 'or-data-00425', 'tx-20260038', 'or-data-00168', 'tx-20240045',
                                       'or-data-00125', 'tx-20240160', 'or-data-00388', 'tx-20260024'})
        self.assertEqual(registry.usable(aliases), {})

        self.person('uk')
        storage.save(self.state)
        steps = mcp_server.call_tool('fdb_more', {})['steps']
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.main(['more']), 0)
        elsewhere = person.more({'profile': {'place': 'other'}})
        for key in keys:
            entry = fixes['left_out'][key]
            page = entry['rights_url']
            self.assertTrue(page.startswith('https://'))
            self.assertEqual(sum(page in line and entry['name'] in line for line in steps), 1)
            self.assertEqual(output.getvalue().count(page), 1)
            self.assertEqual(any(page in line for line in elsewhere), key != 'more-kinesso-uk-services')
        self.assertEqual(storage.load()['requests'], {})

    def test_identifier_broker_refresh_keeps_receipts_and_retires_old_mail_and_forms(self):
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.org', '', '', '', 'other')
        old = {key: {'name': name, 'email': 'privacy@' + key + '.example.com', 'website': 'https://example.com'}
               for key, name in [('ca-1066', 'Magnite'), ('tx-20240020', 'Magnite TX'), ('ca-1358', 'Dstillery'), ('ca-2', 'Ordinary')]}
        old['ca-1186'] = {'name': 'Connatix', 'email': '', 'rights_url': 'https://example.com/requests'}
        roster.take(self.state, old)
        letters = {r['broker']: r for r in tracker.prepare(self.state)}
        form, = tracker.prepare_forms(self.state)
        sent, alias = letters['ca-1066'], letters['tx-20240020']
        tracker.mark_sent(self.state, [sent['ref'], alias['ref']])
        sent['due_at'] = 1
        self.assertEqual(len(tracker.chase(self.state)['reminders']), 1)
        send_page, forms_page = Path(pages.write_send_page(self.state)), Path(pages.write_forms_page(self.state))
        registry.MORE_LIST = self.more
        updated = {**old, 'tx-20240020': dict(old['tx-20240020'], same_as='ca-1066')}
        with mock.patch.object(registry, 'gather', return_value=({'brokers': updated}, [])):
            roster.keep_current(self.state)
        storage.save(self.state)
        self.assertNotIn(form['ref'], self.state['requests'])
        self.assertNotIn(letters['ca-1358']['ref'], self.state['requests'])
        self.assertNotIn(form['ref'], forms_page.read_text(encoding='utf-8'))
        self.assertNotIn(sent['ref'], send_page.read_text(encoding='utf-8'))
        self.assertEqual([item['ref'] for item in tracker.send_queue(self.state, 20)], [letters['ca-2']['ref']])
        self.assertFalse(self.state['mail'])
        self.assertFalse(tracker.chase(self.state)['reminders'])
        self.assertEqual(tracker.status(self.state)['overdue'], 0)
        self.assertIsNone(replies.read_reply(self.state, sent['ref'], 'Please send a copy of your government-issued photo ID.')['answer'])
        self.assertEqual(replies.read_reply(self.state, sent['ref'], 'We have deleted your personal information.')['kind'], 'done')
        self.assertEqual(sent['state'], 'done')
        self.assertIn(alias['ref'], self.state['requests'])
        for request in (sent, alias):
            request.update(state='done', sent_at=clock.now() - (tracker.AGAIN_DAYS + 1) * clock.DAY)
        self.assertEqual(tracker.prepare(self.state, match='Magnite'), [])
        self.assertEqual(tracker.prepare_forms(self.state), [])
        self.assertFalse(self.state['mail'])

    def test_local_exclusions_apply_even_if_the_registry_refresh_fails(self):
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.org', '', '', '', 'eu')
        ordinary = 'more-arnold-demmerer-partner'
        old = {ordinary: {'name': 'Former listing', 'email': 'privacy@former.example.com'},
               'ca-1174': {'name': 'Hivestack', 'email': 'privacy@ads.example.com', 'website': 'https://ads.example.com'}}
        roster.take(self.state, old)
        letters = {r['broker']: r for r in tracker.prepare(self.state)}
        sent = letters['ca-1174']
        tracker.mark_sent(self.state, [sent['ref']])
        replies.read_reply(self.state, sent['ref'], 'Deletion requests are not processed through this inbox. Please use our online form at https://ads.example.com/privacy.')
        self.assertEqual(records.forms_waiting(self.state), [sent])
        registry.MORE_LIST = self.more
        self.assertNotIn(ordinary, registry.read_more())
        self.assertNotIn('identifier_step', registry.corrections()['left_out'][ordinary])
        with mock.patch.object(registry, 'gather', side_effect=OSError('offline')):
            roster.keep_current(self.state)
        self.assertTrue(roster.outdated(self.state), 'the next run still needs to refresh')
        self.assertNotIn(ordinary, self.state['brokers'])
        self.assertFalse(records.unsent(self.state))
        self.assertFalse(records.forms_waiting(self.state))
        self.assertIn(sent['ref'], self.state['requests'])
        self.assertIn('off the list', roster.find_brokers(self.state, 'Hivestack')['brokers'][0]['status'])
        with self.assertRaisesRegex(errors.Oops, 'off the list'):
            tracker.form_problem(self.state, sent['ref'], 'broken')
        with self.assertRaisesRegex(errors.Oops, 'off the list'):
            tracker.form_demands_id(self.state, sent['ref'])

    def test_a_letter_waiting_for_a_company_now_reached_only_by_its_page_becomes_its_form_sheet(self):
        """A company that accepts a named request through its form can still receive a form sheet."""
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.org', '', '', '', 'other')
        listed = {'ca-1': {'name': 'Cookie Only LLC', 'email': 'privacy@cookie.example.com', 'website': 'www.other.example.com', 'rights_url': 'www.other.example.com;'},
                  'ca-2': {'name': 'Ordinary Broker LLC', 'email': 'privacy@ordinary.example.com', 'website': '', 'rights_url': ''}}
        roster.take(self.state, registry.usable(listed))
        letters = {self.state['requests'][r['ref']]['broker']: r['ref'] for r in tracker.prepare(self.state, 2)}
        registry.MORE_LIST = Path(self.folder.name, 'more.json')
        registry.MORE_LIST.write_text(json.dumps({'dead': {'privacy@cookie.example.com': 'answers that it cannot match a request naming a person'},
                                             'found': {'ca-1': {'rights_url': 'portal.cookie.example.com/data-rights-request', 'why': 'the page it names'}}}), encoding='utf-8')
        roster.take(self.state, registry.usable(listed))
        moved = self.state['requests'][letters['ca-1']]
        self.assertTrue(records.form_waiting(moved))
        self.assertIn(letters['ca-1'], moved['body'], 'the form sheet carries its reference')
        self.assertEqual([(i['ref'], i['to']) for i in records.unsent(self.state)], [(letters['ca-2'], 'privacy@ordinary.example.com')], 'nothing is left to mail to nobody')
        self.assertIn('https://portal.cookie.example.com/data-rights-request', Path(pages.write_forms_page(self.state)).read_text(encoding='utf-8'))

    def test_a_company_that_takes_requests_only_on_its_own_page_is_never_mailed(self):
        """Follow the company's published request methods, even if a registry lists another mailbox."""
        registry.MORE_LIST = self.more
        fixes, bundled = registry.corrections(), json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']
        listed = registry.usable(bundled)
        for key in ('ca-1026', 'ca-1248', 'ca-1427', 'ca-1439'):
            self.assertIn(bundled[key]['email'], fixes['dead'], 'the shipped list keeps what the registry says; the fix sits beside it')
            self.assertEqual(listed[key]['email'], '')
            self.assertTrue(addresses.form_url(listed[key]).startswith('https://'), 'its own page is the way in')
        self.assertEqual(listed['ca-1248']['rights_url'], fixes['found']['ca-1248']['rights_url'])
        self.assertEqual(addresses.form_url(listed['ca-1427']), 'https://consumer.risk.lexisnexis.com/privacy')
        self.assertTrue(listed['ca-1165']['email'], 'the separate RELX listing still has its own address')
        self.assertTrue(listed['or-data-00470']['email'], 'Waypoint accepts email directly from the person')
        self.assertIn(bundled['ca-1194']['email'], fixes['dead'])
        self.assertEqual(listed['ca-1194']['email'], fixes['found']['ca-1194']['email'])

    def test_a_reported_company_whose_domain_takes_no_mail_is_reached_through_its_form(self):
        """Canada Pages publishes no mail server, and its removal page has a form. The address its page shows stays in the
        entry as read; the fix in "dead" sends people to the form instead of a mailbox that cannot receive the letter."""
        registry.MORE_LIST = self.more
        fixes, bundled = registry.corrections(), json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']
        self.assertIn(bundled['more-canada-pages']['email'], fixes['dead'])
        listed = registry.usable(bundled)['more-canada-pages']
        self.assertEqual(listed['email'], '')
        self.assertEqual(addresses.form_url(listed), 'https://www.canadapages.com/remove-info.php')

    def test_a_registry_mailbox_kept_for_legal_process_gives_way_to_the_privacy_one(self):
        """Issue 245: the mailbox California and Texas list for Whitepages answers that it takes only legal process and that
        removal requests are not processed there. Whitepages' Consumer Privacy Rights page names another address for deletion
        and opt-out requests, and both registry copies give way to it."""
        registry.MORE_LIST = self.more
        fixes, bundled = registry.corrections(), json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']
        for key in ('ca-1170', 'tx-20240174'):
            self.assertIn(bundled[key]['email'], fixes['dead'], 'the shipped list keeps what the registry says; the fix sits beside it')
        listed = registry.usable(bundled)['ca-1170']
        self.assertEqual((listed['email'], listed['rights_url']), (fixes['found']['ca-1170']['email'], fixes['found']['ca-1170']['rights_url']))
        self.assertTrue(listed['email'].startswith('privacyrequest@'))

    def test_two_companies_with_one_name_keep_their_own_letters(self):
        # Issue 112: "Brand New Broker GmbH" boils down like Oregon's "Brand New Broker LLC". Joined, the LLC's letter would
        # go to the GmbH's mailbox and the GmbH would get none. A name with a different form is joined only on a shared domain.
        texas = TEXAS.replace('n/a,No Number Row,,,\n', '20240003,Brand New Broker GmbH,privacy@collector.example,collector.example,\n'
                                                       '20240004,Brand New Broker Ltd,uk@privacy.brandnew.example.com,,\n')
        data, problems = self.gathered({'ca': REGISTRY, 'or': OREGON, 'tx': texas})
        self.assertEqual(problems, [])
        brokers = data['brokers']
        self.assertEqual(brokers['tx-20240001']['same_as'], 'or-data-00010', 'the same name and form is the same company')
        self.assertNotIn('same_as', brokers['tx-20240003'], 'another form and no shared domain: another company')
        self.assertEqual(brokers['tx-20240004']['same_as'], 'or-data-00010', 'another form, the same domain: one company')
        ready = registry.usable(brokers)
        self.assertEqual((ready['or-data-00010']['email'], ready['tx-20240003']['email']), ('privacy@brandnew.example.com', 'privacy@collector.example'))
        self.assertEqual(registry.legal_forms('Lead Intelligence, Inc. D/B/A Infutor Ltd'), {'us'})
        self.assertEqual(registry.domains({'email': 'privacy@one.example', 'website': 'shop.example.co.uk; https://two.example/privacy', 'rights_url': ''}),
                         {'example.co.uk', 'one.example', 'two.example'})
        self.assertFalse(registry.one_company({'name': 'Atlas Data, Inc.', 'website': 'x.onetrust.com/form'}, {'name': 'Atlas Data GmbH', 'rights_url': 'https://y.onetrust.com/form'}),
                         'a privacy-request service many companies use joins nobody')
        self.assertTrue(registry.one_company({'name': 'Zeta Global'}, {'name': 'ZETA GLOBAL CORP'}), 'a name with no form can be any company of that name')

    def test_one_address_is_chosen_out_of_those_the_registries_list_for_a_company(self):
        self.assertEqual(registry.designated([]), '')
        self.assertEqual(registry.designated([('or', 'optout@only.example.com')]), 'optout@only.example.com')
        three = [('ca', 'legal@three.example.com'), ('or', 'optout@three.example.com'), ('tx', 'privacy@three.example.com')]
        self.assertEqual(registry.designated(three), 'optout@three.example.com', 'the address a registry asks for as the opt-out address')
        self.assertEqual(registry.designated([('ca', 'privacy@four.example.com'), ('or', 'accounting@four.example.com')]), 'privacy@four.example.com', 'another department is not the opt-out desk')
        self.assertEqual(registry.designated([('ca', 'legal@five.example.com'), ('tx', 'privacy@five.example.com')]), 'legal@five.example.com')
        # An address marked dead is never a candidate, whichever registry lists it.
        twice = {'ca-1': {'name': 'Twice Listed LLC', 'email': 'gone@dead.example.com', 'website': ''},
                 'or-data-00001': {'name': 'Twice Listed LLC', 'email': 'optout@twice.example.com', 'website': '', 'same_as': 'ca-1'}}
        registry.MORE_LIST = Path(self.folder.name, 'dead.json')
        registry.MORE_LIST.write_text(json.dumps({'dead': {'gone@dead.example.com': 'no mail records'}}), encoding='utf-8')
        self.assertEqual(registry.usable(twice)['ca-1']['email'], 'optout@twice.example.com')

    def test_an_address_found_on_the_company_s_pages_fills_a_gap_and_a_typo_does_not_split_a_company(self):
        fixes = {'dead': {'privacy@brandnew.example.com': 'answers that it is not read for privacy requests',
                          'privacy@texasonly.example.com': 'answers that it holds cookie IDs only and cannot match a request naming a person'},
                 'found': {'or-data-00011': {'email': 'Privacy@FormOnly.example.com', 'rights_url': 'formonly.example.com/privacy', 'why': 'its own page'},
                           'ca-1': {'email': 'other@broker1.example.com', 'why': 'California already gives one that works'},
                           'ca-2': {'rights_url': 'elsewhere.example.com/page', 'why': 'California already gives an address that works'},
                           'tx-20240002': {'rights_url': 'texasonly.example.com/data-rights-request', 'why': 'the page it names in its answer'},
                           'or-data-00010': {'email': 'privacy@brandnew.example.com', 'why': 'dead, so never used'}},
                 'same': {'or-data-00010': {'as': 'ca-3', 'why': 'a typo in the name'}, 'tx-20240002': {'as': 'nobody', 'why': 'no such entry'}}}
        Path(self.folder.name, 'more.json').write_text(json.dumps(fixes), encoding='utf-8')
        data, problems = self.gathered({'ca': REGISTRY, 'or': OREGON, 'tx': TEXAS})
        self.assertEqual(problems, [])
        brokers = data['brokers']
        self.assertEqual(brokers['or-data-00010']['same_as'], 'ca-3', '"same" joins two entries the names keep apart')
        self.assertEqual(brokers['tx-20240001']['same_as'], 'ca-3', 'a later entry with the same name points at the company, never at another duplicate')
        self.assertNotIn('same_as', brokers['tx-20240002'], 'a "same" naming no entry is ignored')
        with mock.patch.object(registry, 'MORE_LIST', Path(self.folder.name, 'more.json')):
            ready = registry.usable(brokers)
        self.assertEqual((ready['or-data-00011']['email'], ready['or-data-00011']['rights_url']), ('privacy@formonly.example.com', 'https://formonly.example.com/privacy'))
        self.assertEqual(ready['ca-1']['email'], 'privacy@broker1.example.com', 'a registry address that works always wins')
        self.assertEqual(ready['ca-2']['rights_url'], brokers['ca-2']['rights_url'], 'a page alone does not replace a working address either')
        # A company that answers it cannot match a named person, and names a page, is reached through that page.
        self.assertEqual((ready['tx-20240002']['email'], addresses.form_url(ready['tx-20240002'])), ('', 'https://texasonly.example.com/data-rights-request'))
        self.assertNotIn('or-data-00010', ready)
        # The shipped corrections name real entries and say why.
        if registry.BUNDLED_LIST.exists():
            shipped, bundled = json.loads(self.more.read_text(encoding='utf-8')), json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']
            for group in ('found', 'same'):
                for key, fix in shipped.get(group, {}).items():
                    self.assertIn(key, bundled, group + ' names a registry entry')
                    self.assertEqual(fix['name'], bundled[key]['name'], key)
                    self.assertRegex(fix['checked'], r'^\d{4}-\d\d-\d\d$', key)
                    self.assertTrue(fix['why'], key)
            for key, fix in shipped.get('found', {}).items():
                self.assertEqual(addresses.clean_email(fix.get('email')), fix.get('email', ''), key)
                self.assertTrue(fix.get('email') or addresses.web_address(fix.get('rights_url')), key + ' gives an address or a page')
            for key, fix in shipped.get('same', {}).items():
                self.assertIn(fix['as'], bundled, key)

    def test_agile_education_is_written_to_at_its_opt_out_mailbox(self):
        """PR #267: Oregon's address would win otherwise, and a refresh of the list would bring it back."""
        registry.MORE_LIST = self.more
        raw = json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']
        entries = {key: raw[key] for key in ('ca-1501', 'or-data-00432')}
        ready = registry.usable(entries)
        self.assertEqual(list(ready), ['ca-1501'])
        self.assertEqual(ready['ca-1501']['email'], raw['ca-1501']['email'])
        self.assertEqual(addresses.form_url(ready['ca-1501']), 'https://personalinforequest.agile-ed.com/')

    def test_recruitbot_uses_its_published_privacy_mailbox_and_removal_form(self):
        registry.MORE_LIST = self.more
        raw = json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']
        entries = {key: raw[key] for key in ('ca-1337', 'tx-20260057')}
        ready = registry.usable(entries)
        self.assertEqual(list(ready), ['ca-1337'])
        broker = ready['ca-1337']
        self.assertEqual(broker['email'], entries['tx-20260057']['email'])
        self.assertEqual(addresses.email_domain(broker['email']), 'recruitbot.com')
        self.assertEqual(addresses.form_url(broker), 'https://recruitbot.com/request-for-removal-form/')
        # Changing a working mailbox must not resend an existing request.
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.org', '', '', '', 'other')
        roster.take(self.state, {'ca-1337': entries['ca-1337']})
        letter = tracker.prepare(self.state, 1)[0]
        tracker.mark_sent(self.state, [letter['ref']])
        roster.take(self.state, ready)
        self.assertEqual((letter['state'], records.unsent(self.state)), ('sent', []))
        self.assertEqual(self.state['brokers']['ca-1337']['email'], broker['email'])

    def test_corelogic_takes_requests_on_its_portal_and_not_in_the_mailbox_for_regulators(self):
        registry.MORE_LIST = self.more
        raw = json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']
        self.assertIn(raw['tx-20260143']['email'], registry.corrections()['dead'])
        broker = registry.usable({'tx-20260143': raw['tx-20260143']})['tx-20260143']
        self.assertFalse(broker['email'])
        self.assertEqual(addresses.form_url(broker), 'https://www.cotality.com/legal/online-privacy-portal')

    def test_33across_keeps_one_listing_and_its_mailbox_with_the_deletion_form(self):
        registry.MORE_LIST = self.more
        raw = json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']
        entries = {key: dict(raw[key]) for key in ('ca-1162', 'or-data-00261', 'tx-20250169')}
        ready = registry.usable(entries)
        self.assertEqual(list(ready), ['ca-1162'])
        self.assertEqual(ready['ca-1162']['email'], entries['ca-1162']['email'])
        self.assertEqual(ready['ca-1162']['rights_url'], 'https://udp.33across.com/udp_opt_out/submit_request?type=delete')
        # A page correction grants no authority to replace a mailbox or to redirect a reassigned registry id.
        other = dict(entries['ca-1162'], email='updated@example.com')
        self.assertEqual(registry.usable({'ca-1162': other})['ca-1162']['email'], other['email'])
        for changed in (dict(other, name='Unrelated company'), dict(other, website='other.example', rights_url='', email='privacy@other.example')):
            self.assertEqual(registry.usable({'ca-1162': changed})['ca-1162']['rights_url'], changed['rights_url'])

    def test_batchleads_uses_the_published_privacy_form_instead_of_the_trial(self):
        registry.MORE_LIST = self.more
        record = json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8'))['brokers']['ca-1460']
        target = 'https://privacyportal.onetrust.com/webform/23dbbccc-a76c-4410-a68e-f247d70e566c/37b7cf37-7f45-4cac-9ee1-ef6d0ae4f9f2'
        old = dict(record, rights_url='www.batchleads.io', email='privacy@example.com')
        ready = registry.usable({'ca-1460': old})['ca-1460']
        self.assertEqual(ready['rights_url'], target)
        self.assertEqual(ready['email'], old['email'])
        for changed in (dict(old, name='Other Company'), dict(old, website='other.example'),
                        dict(old, rights_url='https://www.batchleads.io/new-form')):
            self.assertEqual(registry.usable({'ca-1460': changed})['ca-1460']['rights_url'], changed['rights_url'])

    def test_current_privacy_instructions_can_replace_a_registry_contact(self):
        brokers = {
            'ca-1': {'name': 'Email Broker LLC', 'email': 'employee@example.com', 'rights_url': 'https://example.com'},
            'ca-2': {'name': 'Form Broker LLC', 'email': 'old@example.org', 'rights_url': 'https://example.org'},
        }
        fixes = {'found': {
            'ca-1': {'email': 'privacy@example.com', 'preferred': True, 'why': 'current privacy page'},
            'ca-2': {'rights_url': 'https://example.org/delete', 'preferred': True, 'why': 'current deletion form'},
        }}
        file = Path(self.folder.name, 'preferred.json')
        file.write_text(json.dumps(fixes), encoding='utf-8')
        with mock.patch.object(registry, 'MORE_LIST', file):
            ready = registry.usable(brokers)
        self.assertEqual(ready['ca-1']['email'], 'privacy@example.com')
        self.assertEqual(ready['ca-2']['email'], '')
        self.assertEqual(ready['ca-2']['rights_url'], 'https://example.org/delete')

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
        with mock.patch.object(registry, 'fetch', lambda url, known=None: (REGISTRY, {'etag': '', 'last_modified': ''})), \
                mock.patch.object(registry, 'SOURCES', [dict(source, least=1) for source in registry.SOURCES]), mock.patch.object(registry, 'MORE_LIST', Path(self.folder.name, 'more.json')):
            first = registry.write_list(target, {'or': str(oregon)})
            self.assertEqual((first['brokers'], len(first['new']), first['gone'], first['listed_twice']), (32, 32, [], 1))
            before = target.read_bytes()
            second = registry.write_list(target)
            self.assertEqual((second['new'], second['gone'], second['line']), ([], [], 'Broker list: 32 brokers'))
            self.assertEqual(target.read_bytes(), before, 'an unchanged registry leaves the file byte for byte the same')
            oregon.write_text(OREGON.replace('"DATA-00010","Brand New Broker LLC"', '"DATA-00012","Newest Broker Inc"'), encoding='utf-8')
            third = registry.write_list(target, {'or': str(oregon)})
            self.assertEqual((third['new'], third['gone'], third['line']), (['Newest Broker Inc'], ['Brand New Broker LLC'], 'Broker list: 32 brokers, 1 new, 1 gone'))
        self.assertNotIn(b'\r\n', target.read_bytes())
        with contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(cli.main(['update-list', str(target), '--from', 'zz=nope.csv']), 1)
        self.assertIn('one of: ca, or, tx', shown.getvalue())

    def test_a_reported_broker_needs_a_name_a_way_to_reach_it_and_evidence(self):
        more = Path(self.folder.name, 'more.json')
        more.write_text(json.dumps({'brokers': [
            {'name': 'Reported Broker Ltd', 'email': 'privacy@reported.example.com', 'website': 'reported.example.com', 'evidence': 'https://news.example.org/reported-sells-data'},
            {'name': 'No Evidence Inc', 'email': 'privacy@noevidence.example.com'},
            {'name': 'No Contact Inc', 'evidence': 'https://news.example.org/x'},
            {'name': 'Example Broker 7', 'email': 'privacy@other.example.com', 'evidence': 'https://news.example.org/y'},
        ]}), encoding='utf-8')
        with mock.patch.object(registry, 'MORE_LIST', more):
            self.assertEqual(sorted(registry.read_more()), ['more-example-broker-7', 'more-reported-broker'])
            with mock.patch.object(registry, 'SOURCES', [dict(source, least=1) for source in registry.SOURCES]):
                data, _ = registry.gather(None, lambda url, known=None: (REGISTRY, {}))
        self.assertEqual(data['brokers']['more-reported-broker']['source'], 'reported, with evidence')
        self.assertEqual(data['brokers']['more-example-broker-7']['same_as'], 'ca-7', 'a report never overrides an official registry')

    def test_a_left_out_report_is_named_not_silently_dropped(self):
        more = Path(self.folder.name, 'more.json')
        more.write_text(json.dumps({'brokers': [
            {'name': 'Prose Evidence Ltd', 'email': 'privacy@prose.example.com', 'website': 'prose.example.com', 'evidence': 'a blog post said it sells data'},
            {'name': 'No Name At All', 'email': 'privacy@noname.example.com', 'website': 'noname.example.com', 'evidence': 'https://news.example.org/x'},
            {'name': '', 'email': 'privacy@blank.example.com', 'website': 'blank.example.com', 'evidence': 'https://news.example.org/x'},
            {'name': 'No Contact Inc', 'evidence': 'https://news.example.org/x'},
        ]}), encoding='utf-8')
        with mock.patch.object(registry, 'MORE_LIST', more):
            self.assertEqual(sorted(registry.read_more()), ['more-no-name-at-all'])
            problems = []
            self.assertEqual(sorted(registry.read_more(problems)), ['more-no-name-at-all'])
            self.assertEqual(problems, [
                'reported, with evidence: left out Prose Evidence Ltd because its evidence is not a web address',
                'reported, with evidence: left out an unnamed entry because it has no name',
                'reported, with evidence: left out No Contact Inc because it has no way to reach it (no email, rights_url or website)',
            ])
            with mock.patch.object(registry, 'SOURCES', [dict(source, least=1) for source in registry.SOURCES]):
                _, gathered = registry.gather(None, lambda url, known=None: (REGISTRY, {}))
            self.assertEqual(gathered, [
                'reported, with evidence: left out Prose Evidence Ltd because its evidence is not a web address',
                'reported, with evidence: left out an unnamed entry because it has no name',
                'reported, with evidence: left out No Contact Inc because it has no way to reach it (no email, rights_url or website)',
            ], 'a dropped report reaches the update-list output as a problem')

    def test_you_choose_who_gets_a_letter(self):
        self.person()
        found = roster.find_brokers(self.state, 'broker 1')
        self.assertEqual(found['matching'], 11, 'Example Broker 1 and 10 to 19')
        self.assertEqual({b['status'] for b in found['brokers']}, {'not asked yet'})
        self.assertEqual(roster.find_brokers(self.state)['matching'], 30)
        only = tracker.prepare(self.state, 100, 'BROKER 2')
        self.assertEqual(len(only), 11, 'only names containing the text, whatever the case')
        self.assertTrue(all('Example Broker 2' in self.state['brokers'][r['broker']]['name'] for r in only))
        # Skipping leaves brokers out for good and throws away an unsent letter for them.
        skipped = roster.skip_brokers(self.state, 'broker 2')
        self.assertEqual(len(skipped['brokers']), 11)
        self.assertEqual(len(self.state['requests']), 0, 'the unsent letters are gone')
        rest = tracker.prepare(self.state, 100)
        self.assertEqual(len(rest), 19)
        self.assertFalse(any('Example Broker 2' in self.state['brokers'][r['broker']]['name'] for r in rest))
        self.assertEqual(roster.find_brokers(self.state, 'broker 20')['brokers'][0]['status'], 'skipped by you')
        # A letter already sent is never thrown away by skipping.
        tracker.mark_sent(self.state, [rest[0]['ref']])
        roster.skip_brokers(self.state, self.state['brokers'][rest[0]['broker']]['name'])
        self.assertIn(rest[0]['ref'], self.state['requests'])
        roster.skip_brokers(self.state, 'broker 2', undo=True)
        self.assertEqual(len(tracker.prepare(self.state, 100)), 11, 'put back, they get letters again')
        with self.assertRaises(errors.Oops):
            roster.skip_brokers(self.state, '  ')

    def test_a_broker_skipped_after_it_asked_for_its_form_leaves_the_forms_page_from_issue_244(self):
        # A broker that answered "use our form" and was then skipped stayed on the forms page and in every count of
        # waiting forms. Its request and history stay; only the form stops waiting for you, and comes back on undo.
        request = self.sent_request()
        name = self.state['brokers'][request['broker']]['name']
        self.assertEqual(replies.read_reply(self.state, request['ref'], 'Please submit your request through our web form.')['kind'], 'use_form')
        self.assertEqual([r['ref'] for r in records.forms_waiting(self.state)], [request['ref']])
        roster.skip_brokers(self.state, name)
        kept = self.state['requests'][request['ref']]
        self.assertEqual((kept['state'], bool(kept['sent_at']), bool(kept['log'])), ('form', True, True), 'the history is kept')
        self.assertEqual(records.forms_waiting(self.state), [])
        self.assertNotIn(request['ref'], Path(pages.write_forms_page(self.state)).read_text(encoding='utf-8'))
        with contextlib.redirect_stdout(io.StringIO()) as said:
            commands.forms_hint(self.state)
        self.assertNotIn('Forms waiting', said.getvalue())
        storage.save(self.state)
        self.assertNotIn(request['ref'], json.dumps(mcp_server.call_tool('fdb_forms', {})))
        roster.skip_brokers(self.state, name, undo=True)
        self.assertEqual([r['ref'] for r in records.forms_waiting(self.state)], [request['ref']])
        self.assertIn(request['ref'], Path(pages.write_forms_page(self.state)).read_text(encoding='utf-8'))
