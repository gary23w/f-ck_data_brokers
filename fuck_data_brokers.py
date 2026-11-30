#!/usr/bin/env python3
"""f*ck_data_brokers

Data brokers collect your name, address and habits without asking, sell them to
strangers, and then act confused when you object. This tool makes them delete you.

One file. No dependencies. Everything stays on your computer.

    python fuck_data_brokers.py          opens it in your browser, on this computer only
    python fuck_data_brokers.py mcp      let your AI drive it over MCP
    python fuck_data_brokers.py auto     the whole routine in one go; schedule it
    python fuck_data_brokers.py --help   every command

What it does:
  1. Gets the list of registered data brokers from official public registries.
  2. Writes each one a proper legal deletion and opt-out letter, in your name.
  3. Sends them from your own mailbox, or hands them to your mail app.
  4. When a broker insists on its web form, gives you the form and what to paste.
  5. Reads their replies and tells you what the excuse means and what to answer.
  6. Chases the ones that go quiet, and tells you where to complain.

What it never does: send your ID, send your street address, click their links,
get past a CAPTCHA for you, or believe a broker that says "we value your privacy".
"""
import argparse
import csv
import email
import email.policy
import email.utils
import getpass
import hmac
import html
import http.server
import imaplib
import io
import json
import os
import re
import secrets
import smtplib
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from email.message import EmailMessage
from pathlib import Path

VERSION = '1.0.0'
DAY = 86400
REGISTRY_URL = 'https://cppa.ca.gov/data_broker_registry/registry.csv'

# ---------------------------------------------------------------- the law

# Where you live decides which law your letter quotes.
PLACES = {
    'california': ('California', 'ccpa'),
    'us_other': ('Another US state', 'us_other'),
    'quebec': ('Quebec', 'quebec'),
    'canada_other': ('Canada, outside Quebec', 'pipeda'),
    'eu': ('European Union, Norway, Iceland or Liechtenstein', 'gdpr'),  # the GDPR applies in all of the EEA
    'uk': ('United Kingdom', 'uk_gdpr'),
    'brazil': ('Brazil', 'lgpd'),
    'australia': ('Australia', 'au_privacy'),
    'switzerland': ('Switzerland', 'fadp'),
    'mexico': ('Mexico', 'lfpdppp'),
    'south_africa': ('South Africa', 'popia'),
    'japan': ('Japan', 'appi'),
    'other': ('Anywhere else', 'policy'),
}

# Days a broker gets before you chase it.
# For Brazil and for requests under a broker's own policy no law fixes the time; 30 days is how long this tool waits.
# Australia's APP 7.7 says "a reasonable period"; the OAIC's guidance says generally 30 days.
# Switzerland: FADP Article 25(7), in general 30 days. Mexico: twenty business days (LFPDPPP Articles 2 and 31); the tool waits 30.
# South Africa: "as soon as reasonably practicable" (POPIA section 24(2)). Japan: "without delay" (APPI Article 35(7)); the tool waits 30 for both.
DEADLINE_DAYS = {'ccpa': 45, 'us_other': 45, 'pipeda': 30, 'quebec': 30, 'gdpr': 30, 'uk_gdpr': 30, 'lgpd': 30, 'au_privacy': 30, 'fadp': 30, 'lfpdppp': 30, 'popia': 30, 'appi': 30, 'policy': 30}

LAW_NAME = {
    'ccpa': 'California Consumer Privacy Act deletion and opt-out request',
    'us_other': 'State privacy law deletion and opt-out request',
    'pipeda': 'PIPEDA withdrawal of consent and deletion request',
    'quebec': 'Quebec Law 25 cessation of dissemination request',
    'gdpr': 'GDPR Article 17 erasure and Article 21 objection',
    'uk_gdpr': 'UK GDPR Article 17 erasure and Article 21 objection',
    'lgpd': 'LGPD Article 18 elimination and objection request',
    'au_privacy': 'Privacy Act 1988 direct marketing opt-out and destruction request',
    'fadp': 'Swiss FADP objection, deletion and access request',
    'lfpdppp': 'LFPDPPP Article 24 cancellation request and withdrawal of consent',
    'popia': 'POPIA section 11 objection and section 24 deletion request',
    'appi': 'APPI request to stop third-party provision and delete (Articles 27 and 35)',
    'policy': 'Deletion request under your privacy policy',
}

LAW_TEXT = {
    'ccpa': 'Under the California Consumer Privacy Act, Cal. Civ. Code section 1798.105, I request that you delete all personal information you hold about me and direct your service providers and contractors to do the same. Under section 1798.120 I also direct you not to sell or share my personal information. Please confirm within the time the law allows, and state the categories of information deleted or the specific reason any part of this request is declined.',
    'us_other': 'Under the privacy law of my state of residence and your own privacy policy, I request that you delete the personal information you hold about me and opt me out of the sale of personal information, targeted advertising and profiling. Please confirm the action taken or state the specific reason any part of this request is declined.',
    'pipeda': 'Under the Personal Information Protection and Electronic Documents Act (PIPEDA), I withdraw any consent to your collection, use and disclosure of my personal information (Schedule 1, Principle 4.3.8) and ask that it be destroyed, erased or made anonymous (Principle 4.5.3). Under Principle 4.9 I also ask you to confirm what personal information you hold about me and its source. Section 8 of PIPEDA requires a written response not later than thirty days after this request is received; a request that is not answered in that time is treated as refused.',
    'quebec': 'Under section 28.1 of Quebec\'s Act respecting the protection of personal information in the private sector, I request that you cease disseminating my personal information and de-index any hyperlink attached to my name that gives access to it. Under sections 28 and 30, I also request correction or deletion of the information and a written response within 30 days.',
    'gdpr': 'Under Article 17(1) of the General Data Protection Regulation, I request erasure of the personal data you hold about me, and under Article 21(1) and 21(2) I object to further processing, including for direct marketing. Article 12(3) requires a response without undue delay and in any event within one month; Article 17(2) requires you to inform other controllers to which you disclosed the data.',
    'uk_gdpr': 'Under Article 17(1) of the UK General Data Protection Regulation and the Data Protection Act 2018, I request erasure of the personal data you hold about me, and under Article 21 I object to further processing, including for direct marketing. A response is required within one month of receipt.',
    'lgpd': 'Under Article 18 of Brazil\'s General Data Protection Law (LGPD, Law No. 13,709/2018), I request the anonymization, blocking or elimination of my personal data that is unnecessary, excessive or processed in non-compliance with the Law (item IV), and the elimination of any personal data processed with my consent (item VI). I revoke any such consent (item IX). I also request information on the public and private entities with which you have shared my data (item VII). Under paragraph 2 of Article 18, I object to any processing carried out without my consent that does not comply with the Law. Under paragraph 4, if you cannot act on this at once, please reply stating that you are not the processing agent and naming that agent where possible, or giving the reasons of fact or law that prevent you.',
    'au_privacy': 'Under Australian Privacy Principle 7.6 in Schedule 1 of the Privacy Act 1988 (Cth), I request that you send me no direct marketing communications, that you not use or disclose my personal information to facilitate direct marketing by other organisations, and that you tell me the source of my personal information. APP 7.7 requires you to do this free of charge and within a reasonable period, which the Office of the Australian Information Commissioner generally treats as 30 days. I withdraw any consent I may have given to the collection, use or disclosure of my personal information, including its disclosure for a benefit, service or advantage (section 6D(4)). If, once this request takes effect, you no longer need my personal information for any purpose permitted by the Australian Privacy Principles, APP 11.2 requires you to take reasonable steps to destroy it or ensure it is de-identified; I ask you to do so and to confirm in writing. If you carry on business in Australia, the Act applies to you wherever you hold my information (section 5B).',
    'fadp': 'Under the Swiss Federal Act on Data Protection (FADP), I expressly object to any further processing of my personal data, including its disclosure to third parties and its use for marketing. Processing personal data against the express wishes of the person concerned breaches their personality rights (Article 30 paragraph 2 letter b), and Article 32 paragraph 2 allows such processing and disclosure to be prohibited and the data to be deleted. I ask you to delete my personal data, stop disclosing it, and tell those to whom you disclosed it (Article 32 paragraph 4). Under Article 25 I also ask what personal data you hold about me and where it came from; Article 25 paragraph 6 makes this free of charge, and paragraph 7 says it is in general provided within 30 days. The Act applies to circumstances that have an effect in Switzerland, even if they were initiated abroad (Article 3).',
    'lfpdppp': 'Under Article 24 of Mexico\'s Federal Law on the Protection of Personal Data Held by Private Parties (LFPDPPP), I request the cancellation of my personal data from your files, records and systems, and that you inform any third party to which you transmitted it, so that it cancels it too. I revoke any consent I gave to the processing of my personal data (Article 7). Article 31 requires you to communicate your decision within twenty business days of receiving this request and, if it is granted, to carry it out within the following fifteen business days; Article 34 makes this free of charge. If you need proof of my identity under Article 28, reply and say exactly what you need.',
    'popia': 'Under section 11(3)(b) of South Africa\'s Protection of Personal Information Act, 2013 (POPIA), I object to the processing of my personal information for purposes of direct marketing; once I object, section 11(4) says you may no longer process it. I withdraw any consent I gave to its processing (section 11(2)(b)). Under section 24(1) I request that you delete personal information about me that is irrelevant, excessive, out of date or obtained unlawfully, and destroy or delete any record of it that you are no longer authorised to retain; section 24(2) requires you to act as soon as reasonably practicable. If you require the prescribed form for this request, send it to me.',
    'appi': 'Under Japan\'s Act on the Protection of Personal Information (Act No. 57 of 2003), I request that you stop providing personal data that identifies me to any third party; if you provide it under Article 27, paragraph (2), you have undertaken to stop at my request. Under Article 35, paragraph (5), I also request that you cease to use and delete the personal data you hold about me, because its handling is likely to harm my rights and interests. Article 35, paragraph (7) requires you to tell me without delay what you have done or decided. If you have set a method for receiving requests under Article 37, tell me what it is.',
    'policy': 'Under your privacy policy and any privacy law that applies where I live, I request that you delete the personal information you hold about me, stop publishing it, and confirm the action taken or the reason it is declined.',
}

# Where to complain when a broker refuses. Read from each regulator's own pages, November 2026.
REGULATOR = {
    'ccpa': ('the California Privacy Protection Agency', 'File at https://cppa.ca.gov/webapplications/complaint (anyone may complain; you do not need to live in California). The Attorney General also takes complaints: https://oag.ca.gov/contact/consumer-complaint-against-business-or-company'),
    'pipeda': ('the Office of the Privacy Commissioner of Canada', 'File at https://www.priv.gc.ca/en/report-a-concern/file-a-formal-privacy-complaint/file-a-complaint-about-a-business/ . They expect you to have tried the company first (you have). Complain within six months of the refusal.'),
    'quebec': ('the Commission d\'acces a l\'information du Quebec', 'Fill in the form at https://www.cai.gouv.qc.ca/uploads/pdfs/CAI_FO_Plainte_Citoyen.pdf and email it to cai.communications@cai.gouv.qc.ca .'),
    'uk_gdpr': ('the Information Commissioner\'s Office', 'File at https://ico.org.uk/make-a-complaint/data-protection-complaints/ . Complain within three months of the company\'s response and attach your original request.'),
    'gdpr': ('your national data protection authority', 'GDPR Article 77 gives you the right to complain to the data protection authority of the country where you live or work. Every authority and its contact details are listed at https://www.edpb.europa.eu/about-edpb/about-edpb/members_en'),
    'lgpd': ('the Autoridade Nacional de Proteção de Dados (ANPD)', 'Read https://www.gov.br/anpd/pt-br/canais_atendimento/cidadao-titular-de-dados/denuncia-peticao-de-titular-referente-lgpd . A petition has to name you and include proof that you asked the company first; your letter is that proof. It is filed with a gov.br login. The ANPD says it usually does not reply to each person.'),
    'au_privacy': ('the Office of the Australian Information Commissioner (OAIC)', 'Complain to the company first (your letter is that complaint) and give it 30 days to respond. Then lodge a written complaint at https://www.oaic.gov.au/privacy/privacy-complaints/lodge-a-privacy-complaint-with-us . Name the company, say what happened and when, attach your request and their replies, and say what outcome you want. If the online form does not work, email the downloadable form to oaicintake@oaic.gov.au .'),
    'fadp': ('the Federal Data Protection and Information Commissioner (FDPIC)', 'Report it with the form for data subjects at https://www.edoeb.admin.ch/en/report-form-data-subjects once the company has not answered within a month, or answered incompletely and did not fix it when you said so. Do not send a copy of your ID. The FDPIC may remind the company of its duties or open an investigation (Article 49) and tells you what it did. It does not decide your own claim: that goes to a civil court (Article 32), and the FDPIC says court fees are waived there.'),
    'lfpdppp': ('the Secretaría Anticorrupción y Buen Gobierno', 'Under Articles 40 and 41 of the LFPDPPP you file a "solicitud de protección de datos" with the Secretaría within fifteen business days of the company\'s answer or, if it never answered, once its twenty business days have passed. It may be written freely: give your name, an address for notices, the company and what it did, and attach your request and any answer. The Secretaría is at https://www.gob.mx/buengobierno ; no online form for this was found there in November 2026.'),
    'popia': ('the Information Regulator', 'Register on its eService Portal and lodge the complaint there: https://eservices.inforegulator.org.za/complaints/default.aspx . Its complaints page lists a failure to respond to a POPIA rights request, such as deletion or objection, as something you can report: https://inforegulator.org.za/complaints/ . A complaint must be in writing (section 75); attach your request and any reply.'),
    'appi': ('the Personal Information Protection Commission (PPC)', 'Its consultation line takes complaints about how a business handles personal information, by phone and in Japanese, and gives advice from its guidelines; it does not rule on whether the law was broken: https://www.ppc.go.jp/personalinfo/pipldial/ . Under Article 39 you may sue once two weeks have passed since your request arrived, or at once if it was refused.'),
    'us_other': ('your state attorney general', 'Most US state privacy laws are enforced by the state attorney general. Search for your state attorney general\'s consumer complaint form.'),
    'policy': ('', 'No privacy law backs this request, so there is no regulator to complain to. The broker was asked nicely and said no. Classy.'),
}

NOTICE_DAYS = 7

# ---------------------------------------------------------------- storage


def home():
    path = Path(os.environ.get('FDB_HOME') or Path.home() / '.fuck_data_brokers')
    path.mkdir(parents=True, exist_ok=True)
    return path


def load():
    file = home() / 'state.json'
    if not file.exists():
        return {'profile': None, 'brokers': {}, 'requests': {}}
    state = json.loads(file.read_text(encoding='utf-8'))
    profile = state.get('profile') or {}
    if profile.get('apple_id'):  # written by an earlier version: the Apple Account is now one of the mail providers
        apple = profile.pop('apple_id')
        profile.setdefault('mail', mail_settings('icloud', apple))
    return state


def save(state):
    file = home() / 'state.json'
    temp = file.with_suffix('.tmp')
    temp.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding='utf-8')
    os.replace(temp, file)
    try:
        os.chmod(file, 0o600)
    except OSError:
        pass
    refresh_pages(state)


def refresh_pages(state):
    """A page that was written once is written again whenever what it shows changes, so it never offers a letter
    that already went out, or one with details you have since changed."""
    if state.get('profile'):
        for name, write in (('send.html', write_send_page), ('forms.html', write_forms_page)):
            if (home() / 'outbox' / name).exists():
                write(state)


def now():
    return int(time.time())


def day(stamp):
    return time.strftime('%Y-%m-%d', time.gmtime(stamp))


class Oops(Exception):
    """Something you can fix. Shown as a plain message."""


# ---------------------------------------------------------------- you


def set_profile(state, name, email, city, region, country, place, email2=''):
    name, email, email2 = ' '.join(str(name).split()), str(email).strip(), str(email2 or '').strip()
    checks = [(len(name.split()) >= 2, 'Use your full legal name, first and last. Brokers file you under it.'), (all(re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', address) for address in (email, email2 or email)), 'That does not look like an email address.'),
              (email2.lower() != email.lower(), 'The other email has to be different from the first one.'), (place in PLACES, 'Where you live must be one of: ' + ', '.join(PLACES))]
    if not all(fine for fine, _ in checks):
        raise Oops(next(why for fine, why in checks if not fine))
    old = state.get('profile') or {}
    mail = {'mail': old['mail']} if old.get('mail') and old.get('email', '').lower() == email.lower() else {}  # a new address means a new mailbox
    state['profile'] = {'name': name, 'email': email, **({'email2': email2} if email2 else {}), **mail, 'city': str(city).strip(), 'region': str(region).strip(), 'country': str(country).strip(), 'place': place}
    return state['profile']


def own_emails(profile):
    return [address for address in (profile.get('email'), profile.get('email2')) if address]


DROP_TIP = ('You live in California, so use the state\'s own free service as well: DROP, at https://privacy.ca.gov/drop/ . One request there reaches every data broker '
            'registered in California, and they have to check it again at least every 45 days. It asks for your name, date of birth and ZIP code. '
            'This tool still covers brokers registered elsewhere, and it reads and answers what brokers write back.')


MORE = [(('california',), DROP_TIP),  # more than brokers: each step is free, and each line was read on the official page it links to
        (('california',), 'Turn on Global Privacy Control in your browser; Brave, DuckDuckGo and Firefox have it built in. California says covered businesses must honour it as your request not to sell or share your data. https://oag.ca.gov/privacy/ccpa/gpc'),
        (('california', 'us_other'), 'Stop sales calls: the National Do Not Call Registry is free and never expires. Register online, or by phone from the number you want listed. It does not stop scammers. https://consumer.ftc.gov/articles/national-do-not-call-registry-faqs'),
        (('california', 'us_other'), 'Freeze your credit: free at Equifax, Experian and TransUnion, each one separately. Nobody can open a new credit account in your name until you lift it. https://consumer.ftc.gov/articles/credit-freezes-and-fraud-alerts'),
        (('california', 'us_other'), 'Identity stolen? Report it to the FTC and get a free recovery plan with the letters already filled in. https://consumer.ftc.gov/articles/what-know-about-identity-theft'),
        (('quebec', 'canada_other'), 'Stop sales calls: the National Do Not Call List is free and your number stays on it permanently. Telemarketers get 31 days to comply; charities, political parties and pollsters are exempt. https://lnnte-dncl.gc.ca/en'),
        (('quebec', 'canada_other'), 'See what the credit bureaus hold on you: the report is free from both Equifax and TransUnion. https://www.canada.ca/en/financial-consumer-agency/services/credit-reports-score/order-credit-report.html'),
        (('uk',), 'Stop sales calls: register your landline or mobile with the Telephone Preference Service, free of charge. https://ico.org.uk/for-the-public/nuisance-calls/'),
        (('uk',), 'Stop addressed marketing mail: the Mailing Preference Service is free and takes up to three months to work fully. It does not cover mail to "The Occupier". https://www.mpsonline.org.uk/'),
        (('australia',), 'Stop telemarketing calls: register your personal phone, mobile or fax number on the Do Not Call Register. It is free, and telemarketers have 30 days to stop. Registered charities may still call, and it does not stop scams or SMS marketing. https://www.donotcall.gov.au/consumers/faqs-for-consumers/'),
        (('australia',), 'See what the credit reporting bodies hold on you: each must give you your credit report free once every 3 months. https://www.oaic.gov.au/privacy/your-privacy-rights/credit-reporting/access-your-credit-report'),
        (('australia',), 'Victim of fraud, or likely to be? Ask a credit reporting body to ban your credit report. The ban lasts 21 days and can be extended. https://www.oaic.gov.au/privacy/your-privacy-rights/credit-reporting/fraud-and-your-credit-report'),
        (('australia',), 'Identity stolen? IDCARE, the national identity and cyber support service, helps individuals free of charge. https://www.idcare.org/'),
        (('eu',), 'Any organisation, not only a broker, has one month to answer a deletion request (two more for a complex one) and cannot charge for an ordinary one. No answer? Complain to your data protection authority: https://www.edpb.europa.eu/about-edpb/about-edpb/members_en')]


def more(state):
    return [text for places, text in MORE if need_profile(state)['place'] in places]


def need_profile(state):
    if not state.get('profile'):
        raise Oops('Tell me who you are first: run "setup".')
    return state['profile']


def law_of(state):
    return PLACES[need_profile(state)['place']][1]


# ---------------------------------------------------------------- the brokers


def clean_email(value):
    found = re.search(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}', str(value or ''))
    return found.group(0).lower() if found else ''


def rows_of(text):
    """Split a registry CSV into its rows and a way to find a column by its heading."""
    rows = list(csv.reader(io.StringIO(text.lstrip('\ufeff'))))
    if not rows:
        raise Oops('The registry file is empty.')
    header = [' '.join(h.lower().split()) for h in rows[0]]

    def column(test):
        for index, title in enumerate(header):
            if test(title):
                return index
        raise Oops('The registry changed its columns. Nothing was imported.')

    return rows[1:], column


def cell(row, index):
    return row[index].strip() if index < len(row) else ''


def reader(prefix, source, good, columns, rights_of):
    """One reader for every registry. Nothing is invented: a row without a proper number and a name is skipped.
    `columns` finds the number, name, email, website and rights headings, in that order."""
    def read(text):
        rows, column = rows_of(text)
        at, brokers = [column(test) for test in columns], {}
        for row in rows:
            number, name, mail, site, rights = (cell(row, index) for index in at)
            if good(number) and name.split():
                brokers[prefix + number.lower()] = {'name': ' '.join(name.split())[:200], 'email': clean_email(mail), 'website': site[:300], 'rights_url': rights_of(rights, site[:300]), 'source': source}
        return brokers
    return read


def page_or_site(rights, site):
    return rights[:300] if web_address(rights[:300]) else site


read_registry = reader('ca-', 'california registry', str.isdigit, [lambda h: h.startswith('broker id'), lambda h: h.startswith('data broker name'), lambda h: 'primary contact email' in h,
                       lambda h: h.startswith('data broker primary website') and 'exercise' not in h, lambda h: 'how consumers can exercise' in h], lambda rights, site: rights.split()[0][:300] if rights else '')
read_oregon = reader('or-', 'oregon registry', re.compile(r'[A-Za-z]+-\d+').fullmatch, ['license no.'.__eq__, 'facility name'.__eq__, 'opt out email'.__eq__, 'opt out website'.__eq__, 'opt out other methods'.__eq__], page_or_site)
read_texas = reader('tx-', 'texas registry', str.isdigit, ['registration number'.__eq__, 'full legal name'.__eq__, 'data broker email address'.__eq__, 'website'.__eq__, 'consumer rights link'.__eq__], page_or_site)


# Every place the list comes from. Each is an official public registry: a company is on this list because a
# government record says it is a data broker, never because a program guessed. Earlier sources win when the same
# company is registered in more than one place. To add a registry, add a reader above and one line here.
#
# "url" is set only where the registry's website allows programs to fetch the file. Oregon's website asks
# programs not to fetch from it, and Texas offers its list only as a download from a web page, so a person
# downloads those two from the official page and runs:  update-list --from or=file.csv --from tx=file.csv
SOURCES = [
    {'key': 'ca', 'name': 'California Privacy Protection Agency data broker registry', 'page': 'https://cppa.ca.gov/data_broker_registry/', 'url': REGISTRY_URL, 'read': read_registry, 'least': 100},
    {'key': 'or', 'name': 'Oregon Division of Financial Regulation data broker registry', 'page': 'https://dfr.oregon.gov/business/licensing/data-broker-registry', 'url': '', 'read': read_oregon, 'least': 50},
    {'key': 'tx', 'name': 'Texas Secretary of State data broker registry', 'page': 'https://www.sos.state.tx.us/statdoc/data-brokers.shtml', 'url': '', 'read': read_texas, 'least': 50},
]
REGISTRY_CREDIT = 'Broker list: ' + '; '.join(source['name'] for source in SOURCES) + '.'
BUNDLED_LIST = Path(__file__).resolve().parent / 'brokers.json'
MORE_LIST, APPS_LIST = Path(__file__).resolve().parent / 'more_brokers.json', Path(__file__).resolve().parent / 'platforms.json'


def name_key(name):
    """A company name boiled down, so "Acme Data, Inc." and "ACME DATA LLC" are seen as the same company."""
    text = re.sub(r'\bd/?b/?a\b.*$', '', str(name).lower())
    text = re.sub(r'[^a-z0-9 ]', ' ', text)
    text = re.sub(r'\b(?:inc|incorporated|llc|corp|corporation|co|company|ltd|limited|lp|llp|plc|gmbh|bv|the)\b', ' ', text)
    return ' '.join(text.split())


def fetch(url, known=None):
    """Download a registry politely: say who is asking, and tell the server what we already have so an
    unchanged file costs it nothing. Returns (None, known) when the file has not changed."""
    headers = {'Accept': 'text/csv,*/*', 'User-Agent': 'fuck_data_brokers/' + VERSION + ' (public registry list updater)'}
    for field, header in (('etag', 'If-None-Match'), ('last_modified', 'If-Modified-Since')):
        if known and known.get(field):
            headers[header] = known[field]
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as response:  # nosec B310
            text = response.read(16 * 1024 * 1024).decode('utf-8', 'replace')
            return text, {'etag': response.headers.get('ETag') or '', 'last_modified': response.headers.get('Last-Modified') or ''}
    except urllib.error.HTTPError as problem:
        if problem.code == 304:
            return None, known
        raise


def read_more():
    """Companies on no registry. A reported broker needs a name, a way to reach it, and evidence. A platform (its key
    starts with "app-") is a company you may hold an account with; what is listed was read on its own pages, linked as evidence. One that holds people of one place says so in "only"; nobody living elsewhere writes to it."""
    brokers = {}
    for file, group, prefix, source in ((MORE_LIST, 'brokers', 'more-', 'reported, with evidence'), (APPS_LIST, 'platforms', 'app-', 'platform, read on its own pages')):
        for entry in json.loads(file.read_text(encoding='utf-8')).get(group, []) if file.exists() else []:
            name, email = ' '.join(str(entry.get('name', '')).split()), clean_email(entry.get('email'))
            if name_key(name) and (email or web_address(entry.get('rights_url')) or web_address(entry.get('website'))) and web_address(entry.get('evidence')):
                brokers[prefix + name_key(name).replace(' ', '-')] = {'name': name[:200], 'email': email, 'website': str(entry.get('website') or '')[:300], 'rights_url': str(entry.get('rights_url') or '')[:300], 'source': source,
                                                                    **{k: web_address(entry.get(k)) for k in ('delete_url', 'export_url') if web_address(entry.get(k))}, **({'only': sorted(set(entry['only']) & set(PLACES))} if entry.get('only') else {})}
    return brokers


def gather(old=None, fetcher=None, conditional=True, files=None):
    """Build the list from every source. A source that fails, or comes back nearly empty, keeps what it had
    last time, so one broken registry never empties the list. `files` gives a downloaded file for a source
    that is refreshed by hand. Returns the list and what went wrong."""
    old, fetcher, files = old or {}, fetcher or fetch, files or {}
    old_brokers, old_sources = old.get('brokers') or {}, old.get('sources') or {}
    brokers, sources, problems = {}, {}, []
    for source in SOURCES:
        key = source['key']
        kept = {k: dict(v) for k, v in old_brokers.items() if k.startswith(key + '-')}
        known = old_sources.get(key) or {}
        seen, captured = known, known.get('captured', '')
        try:
            if key in files:
                found, captured = source['read'](Path(files[key]).read_text(encoding='utf-8-sig', errors='replace')), day(now())
            elif source['url']:
                text, seen = fetcher(source['url'], known if conditional and kept else None)
                found = kept if text is None else source['read'](text)
            else:
                found = kept  # refreshed by hand; nothing is fetched
            if found is not kept and len(found) < source['least']:
                raise Oops('it returned only ' + str(len(found)) + ' brokers')
        except Exception as problem:
            problems.append(source['name'] + ': ' + (str(problem) or type(problem).__name__)[:160])
            found, seen, captured = kept, known, known.get('captured', '')
        brokers.update(found)
        sources[key] = {'name': source['name'], 'page': source['page'], 'url': source['url'], 'brokers': len(found),
                        'etag': (seen or {}).get('etag', ''), 'last_modified': (seen or {}).get('last_modified', ''), 'captured': captured}
    brokers.update(read_more())
    # The same company registered in two places is written to once. The first source to list it keeps it.
    order, first, aliases = [source['key'] for source in SOURCES] + ['more'], {}, corrections().get('same', {})
    for key in sorted(brokers, key=lambda k: (order.index(k.split('-')[0]) if k.split('-')[0] in order else len(order), k)):
        broker = brokers[key]
        broker.pop('same_as', None)
        name = name_key(broker['name']) or key
        same = first.setdefault(name, key)
        # A registry's typo can hide the same company from the name match; "same" in more_brokers.json says so by hand.
        alias = str((aliases.get(key) or {}).get('as', ''))
        if alias in brokers and alias != key and not brokers[alias].get('same_as'):
            same = alias
            first[name] = alias if first[name] == key else first[name]  # later entries with this name point at the company, not at this copy
        if same != key:
            broker['same_as'] = same
    return {'brokers': brokers, 'sources': sources}, problems


def corrections():
    """What people found when a registry was wrong, kept in more_brokers.json: "dead", "found" and "same"."""
    return json.loads(MORE_LIST.read_text(encoding='utf-8')) if MORE_LIST.exists() else {}


def usable(brokers):
    """One entry per company. An address in "dead" (more_brokers.json) cannot receive mail, or answers that it is not read
    for privacy requests: the company keeps the address another registry lists for it, or none, and then its form is the way in.
    A company left with no address takes the one in "found", read on its own pages; a registry address that works always wins.
    A registrant in "left_out" is not written to: it has closed, or its own pages show a business that does not trade people's data."""
    fixes = corrections()
    dead, found = {a.lower() for a in fixes.get('dead', {})}, fixes.get('found', {})
    alive = lambda key: next((b['email'] for b in brokers.values() if b.get('same_as') == key and b.get('email', '').lower() not in dead), '')
    out = {key: {k: alive(key) if k == 'email' and str(v).lower() in dead else v for k, v in broker.items() if k != 'same_as'} for key, broker in brokers.items() if not broker.get('same_as') and key not in fixes.get('left_out', {})}
    for key, fix in found.items():
        email = clean_email(fix.get('email'))
        if key in out and not out[key].get('email') and email and email not in dead:
            out[key].update(email=email, **({'rights_url': web_address(fix['rights_url'])} if web_address(fix.get('rights_url')) else {}))
    return out


def write_list(file, files=None):
    """Used by the scheduled GitHub Action: rebuild brokers.json from every source and say what changed."""
    target = Path(file)
    old = json.loads(target.read_text(encoding='utf-8')) if target.exists() else {}
    new, problems = gather(old, files=files)
    if not new['brokers']:
        raise Oops('No source could be reached and there is no earlier list. Nothing was written.')
    before, after = usable(old.get('brokers') or {}), usable(new['brokers'])
    added, gone = (sorted(b[key]['name'] + ' (a platform, not a broker)' * key.startswith('app-') for key in b if key not in a) for a, b in ((before, after), (after, before)))
    with open(target, 'w', encoding='utf-8', newline='\n') as out:  # the same bytes on every system, so the file only changes when a registry does
        out.write(json.dumps({'credit': REGISTRY_CREDIT, **new}, indent=1, ensure_ascii=False, sort_keys=True) + '\n')
    line = 'Broker list: ' + str(len(after)) + ' brokers'
    if added or gone:
        line += ', ' + str(len(added)) + ' new, ' + str(len(gone)) + ' gone'
    return {'brokers': len(after), 'with_email': sum(1 for b in after.values() if b['email']), 'listed_twice': len(new['brokers']) - len(after),
            'new': added, 'gone': gone, 'problems': problems, 'line': line}


def import_registry(state, text=None):
    """With text: read one California registry file (used by the tests). Without: fetch every source."""
    if text is None:
        return load_brokers(state)
    found = read_registry(text)
    if len(found) < 20:
        raise Oops('The registry returned almost nothing, so nothing was imported.')
    return take(state, found)


def take(state, found):
    added = sum(1 for key in found if key not in state['brokers'])
    for key, broker in found.items():
        state['brokers'][key] = {**state['brokers'].get(key, {}), **broker}
    return {'in_registry': len(found), 'new': added, 'with_email': sum(1 for b in found.values() if b['email'])}


def load_brokers(state):
    """Get the broker list: live from every registry, with the copy shipped with this tool standing in for any
    registry that cannot be reached."""
    shipped = json.loads(BUNDLED_LIST.read_text(encoding='utf-8')) if BUNDLED_LIST.exists() else {}
    data, problems = gather(shipped, conditional=False)
    found = usable(data['brokers'])
    if not found:
        raise Oops('Could not reach any registry and there is no bundled list. Check your connection and try again.')
    live = [source for source in SOURCES if source['url']]
    where = 'the live registry and the list shipped with this tool' if len(problems) < len(live) else 'the list shipped with this tool'
    return {**take(state, found), 'from': where}


def add_broker(state, name, email, website=''):
    name, email = ' '.join(str(name).split()), clean_email(email)
    if not name or not email:
        raise Oops('A broker needs a name and a privacy email address.')
    key = 'me-' + secrets.token_hex(4)
    state['brokers'][key] = {'name': name, 'email': email, 'website': str(website).strip(), 'rights_url': '', 'source': 'added by you'}
    return key


# ---------------------------------------------------------------- the letters


def details(profile):
    return ['  Full legal name: ' + profile['name'], '  Email address: ' + profile['email']] + ['  Other email address: ' + profile.get('email2', '')] * ('email2' in profile) + ['  City and region (no street address): ' + where(profile)] * bool(where(profile))


def where(profile):
    return ', '.join(part for part in (profile['city'], profile['region'], profile['country']) if part)


BROKER_ASK = 'I am not pointing to one listing. Please locate only records matching me and the details below; do not affect people who share my name. Delete matching personal information, opt me out of its sale or sharing, and keep only the minimum suppression record needed to prevent re-listing. If you hold no matching record, please confirm that.'
# A platform is not a broker: you probably hold an account there. By default the letter leaves the account alone.
APP_KEEP = 'I am limiting this request. I hold or may hold an account with you, and I am not asking you to close it or to delete what I keep in it. Please apply the request above to the personal information you hold about me outside that account, such as information obtained from other companies, from other websites and apps, or from other people, and to any sale, sharing or use of my personal information for targeted advertising. If you hold nothing of that kind, please confirm that.'
APP_ALL = 'This request covers everything: any account registered to the email address below, everything in it, and any other personal information you hold about me. I understand that this closes the account and cannot be undone. If you need me to confirm it from inside the account, tell me how.'


def first_letter(profile, broker, law, ref, everything=None):
    subject = LAW_NAME[law] + ' from ' + profile['name'] + ' [' + ref + ']'
    body = '\n\n'.join([
        'To the privacy contact at ' + broker['name'] + ',',
        'I am ' + profile['name'] + '. This is my own request about my own personal information.',
        LAW_TEXT[law],
        BROKER_ASK if everything is None else APP_ALL if everything else APP_KEEP,
        'Details, provided only so that you can locate my records:\n' + '\n'.join(details(profile)),
        'Please reply to this address with confirmation of the action taken and the date it was completed, or the specific reason any part of this request is declined. Please do not use these details for any purpose other than processing this request.',
        'Reference ' + ref + '.',
        profile['name'],
    ])
    return subject, body


def reminder_letter(profile, broker, law, request):
    return 'Re: ' + request['subject'], '\n\n'.join([
        'To the privacy contact at ' + broker['name'] + ',',
        'I sent you a privacy request on ' + day(request['sent_at']) + ' (reference ' + request['ref'] + '). That was ' + str(max(1, (now() - request['sent_at']) // DAY)) + ' days ago' + (' and I have no answer.' if request['state'] == 'sent' else ', and you have not confirmed that it was carried out.'),
        'Please act on it now and confirm the action taken and the date, or state the specific reason any part is declined. If you hold no record matching the details in that request, a reply saying so settles it.',
        profile['name'],
    ])


ANSWERS = {
    'use_form': 'You have directed this request to your web form or portal. I made it in writing to this address, which you publish for privacy matters. Please act on it using the details in my original request and the information you hold. If you will not accept a request by email, reply stating the legal requirement you rely on.',
    'wants_id': 'You have asked for an identity document. I do not agree to send one. Please verify this request from the details already provided and the information you hold. At the least, act on it as a request to stop publishing, selling and sharing the personal information that matches those details; that part discloses nothing to the requester. If you will not act without a document, reply stating the specific legal requirement you rely on.',
    'wants_details': 'You have asked for more details. The details in my original request are the ones I am providing. Please act on them, or reply stating which single further detail is strictly necessary and why.',
    'refused': 'You have declined this request. Please act on it at least as a request to stop publishing, selling and sharing the personal information that matches the details I provided. If you will not, reply stating the specific legal requirement you rely on.',
}
CCPA_OPT_OUT = 'California\'s regulations (11 CCR section 7026) do not allow a business to require a verifiable consumer request for an opt-out of sale or sharing.'


def answer_letter(profile, broker, law, request, kind):
    parts = ['To the privacy contact at ' + broker['name'] + ',', '', 'This concerns my privacy request ' + request['ref'] + ' of ' + day(request['sent_at']) + '.', '', ANSWERS[kind]]
    if law == 'ccpa' and kind in ('wants_id', 'refused'):
        parts += ['', CCPA_OPT_OUT]
    return 'Re: ' + request['subject'], '\n'.join(parts + ['', profile['name']])


def final_notice(profile, broker, law, request):
    regulator = REGULATOR[law][0]
    if not regulator:
        raise Oops('No privacy law backs this request, so there is nobody to complain to. Skip this one.')
    deadline = day(now() + NOTICE_DAYS * DAY)
    return 'Re: ' + request['subject'], '\n\n'.join([
        'To the privacy contact at ' + broker['name'] + ',',
        'This concerns my privacy request ' + request['ref'] + ' of ' + day(request['sent_at']) + '. You have declined it again.',
        'I would like to settle this with you directly. Please act on the request, or reply with a way to verify it that I can complete by email, by ' + deadline + '.',
        'If the request is still refused after that date, I will file a complaint about this refusal with ' + regulator + ' and will include this request and your replies.',
        'If you hold no record matching the details I provided, a reply saying so settles this request.',
        profile['name'],
    ])


# ---------------------------------------------------------------- sending

# You do not need to pay for an email service. A free mailbox sends these letters fine.
# The sending (SMTP) and reading (IMAP) servers of the common providers. Read on each provider's own help page,
# November 2026. Port 465 is encrypted from the first byte; any other port switches to encryption (STARTTLS)
# before the password is given. Anything not listed: pick "custom" and type what your provider publishes.
MAIL_PROVIDERS = {
    'gmail': {'label': 'Gmail / Google Workspace', 'smtp': ('smtp.gmail.com', 587), 'imap': ('imap.gmail.com', 993),
              'help': 'Turn on 2-Step Verification, then make an app password at https://myaccount.google.com/apppasswords . Google calls app passwords a fallback; if your account offers none, use the mail app buttons instead.'},
    'outlook': {'label': 'Outlook.com / Hotmail / Live', 'smtp': ('smtp-mail.outlook.com', 587), 'imap': ('outlook.office365.com', 993),
                'help': 'Microsoft now requires its own sign-in (OAuth) for Outlook.com, and usually refuses an app password here. Try it with Test connection; if it is refused, use the mail app buttons instead. Reading needs POP and IMAP switched on in Outlook.com settings.'},
    'microsoft365': {'label': 'Microsoft 365 (work or school)', 'smtp': ('smtp.office365.com', 587), 'imap': ('outlook.office365.com', 993),
                     'help': 'Works only if your organisation left SMTP AUTH switched on, which Microsoft advises against. If Test connection is refused, use the mail app buttons.'},
    'icloud': {'label': 'iCloud Mail / Apple Account', 'smtp': ('smtp.mail.me.com', 587), 'imap': ('imap.mail.me.com', 993), 'help': ''},  # help: APPLE_HELP, below
    'yahoo': {'label': 'Yahoo Mail', 'smtp': ('smtp.mail.yahoo.com', 465), 'imap': ('imap.mail.yahoo.com', 993),
              'help': 'Yahoo needs an app password: Account Info, Account Security, Generate app password. See https://help.yahoo.com/kb/generate-password-sln15241.html'},
    'fastmail': {'label': 'Fastmail', 'smtp': ('smtp.fastmail.com', 465), 'imap': ('imap.fastmail.com', 993),
                 'help': 'Fastmail needs an app password; your normal password does not work here. Basic plans have no SMTP or IMAP access.'},
    'zoho': {'label': 'Zoho Mail', 'smtp': ('smtp.zoho.com', 465), 'imap': ('imap.zoho.com', 993),
             'help': 'Paid organisation accounts use smtppro.zoho.com and imappro.zoho.com instead: type them in below. With two-factor sign-in on, make an application-specific password.'},
    'custom': {'label': 'Another provider (type its servers)', 'smtp': ('', 587), 'imap': ('', 993),
               'help': 'Your provider publishes its outgoing (SMTP) and incoming (IMAP) server names. Sending is usually port 587 or 465, reading port 993.'},
}
FREE_MAIL = {'gmail.com': 'gmail', 'googlemail.com': 'gmail', 'outlook.com': 'outlook', 'hotmail.com': 'outlook', 'live.com': 'outlook', 'yahoo.com': 'yahoo',
             'icloud.com': 'icloud', 'me.com': 'icloud', 'mac.com': 'icloud', 'fastmail.com': 'fastmail', 'zohomail.com': 'zoho'}
SMTP_HELP = ('Sending from here uses your own free mailbox. Create an "app password" in your email account\'s security settings '
             '(the provider needs two-step sign-in turned on first), then pick your provider and save it in step 1 of the web page, or run "mail". '
             'It is kept in your macOS Keychain, never in this tool\'s files; elsewhere set FDB_SMTP_PASS. No app password? Use the mail app buttons instead; they need nothing.')

# Your Apple Account: letters go out from it and are signed in with it, on iCloud's mail server, with an
# app-specific password. iCloud's server is used whatever the address's domain, so a custom domain works too.
APPLE_HELP = ('Send from your Apple Account through iCloud Mail. Letters go out from your Apple Account email and brokers reply to it. '
              'You need an app-specific password: sign in at https://account.apple.com , open Sign-In and Security, then App-Specific Passwords. '
              'iCloud only sends from addresses that are yours in iCloud Mail: your @icloud.com address, an iCloud Mail alias, or an iCloud+ custom domain.')
MAIL_PROVIDERS['icloud']['help'] = APPLE_HELP


def provider_of(profile):
    """The provider the account is set to, or the one its address belongs to, or "custom"."""
    return (profile.get('mail') or {}).get('provider') or FREE_MAIL.get(profile.get('email', '').rsplit('@', 1)[-1].lower(), 'custom')


def port_number(value, default):
    text = str(value or '').strip()
    if not text:
        return default
    if not text.isdigit() or not 1 <= int(text) <= 65535:
        raise Oops('A port is a number from 1 to 65535.')
    return int(text)


def mail_settings(provider, user, smtp_host='', smtp_port='', imap_host='', imap_port=''):
    if provider not in MAIL_PROVIDERS:
        raise Oops('The provider must be one of: ' + ', '.join(MAIL_PROVIDERS) + '.')
    preset = MAIL_PROVIDERS[provider]
    mail = {'provider': provider, 'user': str(user or '').strip(),
            'smtp_host': str(smtp_host or '').strip() or preset['smtp'][0], 'smtp_port': port_number(smtp_port, preset['smtp'][1]),
            'imap_host': str(imap_host or '').strip() or preset['imap'][0], 'imap_port': port_number(imap_port, preset['imap'][1])}
    for field in ('smtp_host', 'imap_host'):
        if mail[field] and not re.fullmatch(r'[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?', mail[field]):
            raise Oops('A server name looks like smtp.example.com: letters, numbers, dots and dashes.')
    if not mail['smtp_host']:
        raise Oops('Type the name of your provider\'s sending (SMTP) server.')
    if not mail['user'] or re.search(r'\s', mail['user']):
        raise Oops('The sign-in name has no spaces; it is usually your email address.')
    return mail


def set_mail(state, provider, user='', smtp_host='', smtp_port='', imap_host='', imap_port=''):
    """Which mailbox sends the letters and reads the replies. Blank fields take the provider's own settings."""
    profile = need_profile(state)
    profile['mail'] = mail_settings(provider, str(user or '').strip() or profile['email'], smtp_host, smtp_port, imap_host, imap_port)
    return profile['mail']


def mail_of(profile):
    """The mail account set up, or failing that the settings of the provider the address belongs to."""
    if profile.get('mail'):
        return profile['mail']
    preset = MAIL_PROVIDERS[provider_of(profile)]
    return {'smtp_host': preset['smtp'][0], 'smtp_port': preset['smtp'][1], 'imap_host': preset['imap'][0], 'imap_port': preset['imap'][1]}


def smtp_host(profile):
    return os.environ.get('FDB_SMTP_HOST') or mail_of(profile).get('smtp_host') or ''


def smtp_port(profile):
    return int(os.environ.get('FDB_SMTP_PORT') or (587 if os.environ.get('FDB_SMTP_HOST') else mail_of(profile).get('smtp_port')) or 587)


def imap_host(profile):
    host = os.environ.get('FDB_IMAP_HOST') or ('' if os.environ.get('FDB_SMTP_HOST') else mail_of(profile).get('imap_host')) or smtp_host(profile).replace('smtp', 'imap', 1)
    if not host:
        raise Oops('I do not know your provider\'s mail server. Set it up in step 1, or paste replies in by hand.')
    return host


def imap_port(profile):
    return int(os.environ.get('FDB_IMAP_PORT') or mail_of(profile).get('imap_port') or 993)


def login_of(profile):  # who signs in to the mail server
    return os.environ.get('FDB_SMTP_USER') or mail_of(profile).get('user') or profile['email']


def password_prompt(profile):
    return ('App-specific password for ' if provider_of(profile) == 'icloud' else 'App password for ') + login_of(profile) + ': '


def set_apple_account(state, address):
    """Send from the Apple Account through iCloud. That address becomes the one letters name and the one that signs in."""
    profile, address = need_profile(state), str(address).strip()
    if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', address):
        raise Oops('That does not look like an email address.')
    if address.lower() == profile.get('email2', '').lower():
        profile.pop('email2')
    profile['email'] = address
    return set_mail(state, 'icloud', address)


def stop_apple_account(state):
    profile = need_profile(state)
    if provider_of(profile) == 'icloud':
        profile.pop('mail', None)


# The app password lives in the macOS Keychain, never in state.json. It is handed to the "security" tool on its
# standard input, so it never appears in the list of running programs. Anywhere else it comes from FDB_SMTP_PASS
# or is typed in, and the web page keeps it in memory until you stop it.
KEYCHAIN_SERVICE, SECURITY = 'fuck_data_brokers', '/usr/bin/security'


def keychain_ready():
    return sys.platform == 'darwin' and not os.environ.get('FDB_NO_KEYCHAIN') and Path(SECURITY).exists()


def keychain_get(user):
    if not keychain_ready() or not user:
        return ''
    try:
        found = subprocess.run([SECURITY, 'find-generic-password', '-s', KEYCHAIN_SERVICE, '-a', user, '-w'], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return ''
    return found.stdout.rstrip('\n') if found.returncode == 0 else ''


def keychain_quote(text):
    return '"' + str(text).replace('\\', '\\\\').replace('"', '\\"') + '"'


def keychain_set(user, password):
    """Save the password. True if the Keychain now holds it."""
    password = str(password or '').strip()
    if not keychain_ready() or not user or not password or '\n' in password:
        return False
    line = 'add-generic-password -U -s ' + keychain_quote(KEYCHAIN_SERVICE) + ' -a ' + keychain_quote(user) + ' -w ' + keychain_quote(password) + '\n'
    try:
        subprocess.run([SECURITY, '-i'], input=line, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return keychain_get(user) == password


def keychain_forget(user):
    if keychain_ready() and user:
        try:
            subprocess.run([SECURITY, 'delete-generic-password', '-s', KEYCHAIN_SERVICE, '-a', user], capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            pass


def mail_password(profile, given=None):
    """The app password: the one just typed, then FDB_SMTP_PASS, then the Keychain."""
    return given or os.environ.get('FDB_SMTP_PASS') or keychain_get(login_of(profile))


# The copy buttons. Browsers differ: the modern clipboard can be missing or refused, so there is an older method
# behind it, and if both fail the button says so and the letter is right there to select by hand.
# A broker's form opens in a window of its own, beside this page, not in another tab: you go back and forth between them.
# Without scripts the link still opens it in a new tab.
FORM_WINDOW = 'popup,width=1100,height=850'
WINDOW_SCRIPT = ('<script>document.addEventListener("click",function(e){var a=e.target.closest&&e.target.closest("a[data-window]");if(!a)return;'
                 'e.preventDefault();window.open(a.href,a.getAttribute("data-window"),"' + FORM_WINDOW + ',noopener,noreferrer");});</script>')
COPY_SCRIPT = ('<script>document.addEventListener("click",function(e){var b=e.target,v=b.getAttribute&&b.getAttribute("data-copy");if(v===null||v===undefined)return;'
               'function done(){b.textContent="Copied"}'
               'function old(){var t=document.createElement("textarea");t.value=v;t.setAttribute("readonly","");t.style.position="fixed";t.style.top="0";t.style.opacity="0";'
               'document.body.appendChild(t);t.select();var ok=false;try{ok=document.execCommand("copy")}catch(x){}document.body.removeChild(t);'
               'if(ok)done();else b.textContent="Could not copy. Select the text below."}'
               'if(navigator.clipboard&&navigator.clipboard.writeText)navigator.clipboard.writeText(v).then(done,old);else old();});</script>')


def gmail_link(to, subject, body):
    return 'https://mail.google.com/mail/?view=cm&fs=1&to=' + urllib.parse.quote(to) + '&su=' + urllib.parse.quote(subject) + '&body=' + urllib.parse.quote(body)


def unsent(state):
    """Every email waiting to go (first letters, then follow-ups), each to the address the broker list has now: a dead one is never used again."""
    items = [{'ref': r['ref'], 'label': 'request', 'subject': r['subject'], 'body': r['body']} for r in state['requests'].values() if r['state'] == 'draft' and r.get('via') != 'form']
    broker = lambda item: state['brokers'][state['requests'][item['ref']]['broker']]
    return [dict(item, to=broker(item)['email'], broker=broker(item)['name']) for item in items + [m for m in state.get('mail', []) if m['ref'] in state['requests']]]


def write_send_page(state):
    """One page with every unsent email: a button that opens it in your mail program, and copy buttons if that fails.
    Free, works with any mailbox, needs no password and no setup."""
    cards, e = [], html.escape
    for item in unsent(state):
        to, subject, body = item['to'], item['subject'], item['body']
        link, paste = mail_link(to, subject, body)
        kind = '' if item['label'] == 'request' else ' <small>' + e(item['label'].replace('-', ' ').replace('_', ' ')) + '</small>'
        cards.append('<section><h2>' + e(item['broker']) + ' <small>' + e(item['ref']) + '</small>' + kind + '</h2>'
                     '<p><a class="go" href="' + e(link) + '">Open in my mail app</a> '
                     '<a class="go" href="' + e(gmail_link(to, subject, body)) + '" target="_blank" rel="noopener">Open in Gmail</a></p>'
                     + ('<p><strong>This letter is too long for some mail apps to open in one go.</strong> If it opens empty, press Copy letter and paste it in.</p>' if paste else '') +
                     '<p>Or copy and paste: <button data-copy="' + e(to) + '">Copy address</button> <button data-copy="' + e(subject) + '">Copy subject</button> '
                     '<button data-copy="' + e(body) + '">Copy letter</button></p><pre>' + e(body) + '</pre></section>')
    return write_page('send.html', 'Letters to send', 'letters to send', 'Each button opens a ready letter in your own email. Press send, then come back for the next one. '
                      'When you are done, press "I sent this" in step 3 of the web page, or run <code>sent all</code>, so the clock starts.', cards)


PAGE = ('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>%s</title>'
        '<style>html{background:#fff;color-scheme:light}body{background:#fff;color:#000;font:16px/1.5 system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem}section{border-top:2px solid #000;padding:1rem 0}'
        'pre{white-space:pre-wrap;background:#f4f4f4;padding:1rem}small{font-weight:400;color:#555}.go,button{display:inline-block;margin:.2rem .3rem .2rem 0;padding:.5rem .8rem;'
        'border:2px solid #000;background:#fff;color:#000;text-decoration:none;font:inherit;cursor:pointer}.go{background:#000;color:#fff}</style><h1>%d %s</h1><p>%s</p>%s')


def outbox(name):
    (home() / 'outbox').mkdir(exist_ok=True)
    return home() / 'outbox' / name


def form_link(broker, ref):
    return '<a class="go" href="' + html.escape(form_url(broker)) + '" target="_blank" rel="noopener noreferrer" data-window="fdb-form-' + html.escape(ref) + '">Open their form</a>'


def write_page(name, title, heading, intro, cards):
    outbox(name).write_text(PAGE % (title, len(cards), heading, intro, ''.join(cards)) + COPY_SCRIPT + WINDOW_SCRIPT, encoding='utf-8')
    return str(outbox(name))


def make_email(profile, to, subject, body):
    message = EmailMessage()
    message['From'], message['To'], message['Subject'] = profile['email'], to, subject
    message.set_content(body)
    return message


def write_draft(profile, to, subject, body, ref, label):
    outbox(ref + '-' + label + '.eml').write_bytes(bytes(make_email(profile, to, subject, body)))
    return str(outbox(ref + '-' + label + '.eml'))


def mailto(to, subject, body):
    return 'mailto:' + urllib.parse.quote(to) + '?subject=' + urllib.parse.quote(subject) + '&body=' + urllib.parse.quote(body)


MAILTO_LIMIT = 1900  # some mail programs cut a longer link short, and a letter cut in half is worse than none


def mail_link(to, subject, body):
    """The link behind "Open in my mail app". Returns it and whether the letter has to be pasted in by hand."""
    full = mailto(to, subject, body)
    if len(full) <= MAILTO_LIMIT:
        return full, False
    return 'mailto:' + urllib.parse.quote(to) + '?subject=' + urllib.parse.quote(subject), True


def smtp_open(profile):
    """An encrypted connection to the sending server, its identity checked before any password is given."""
    if not smtp_host(profile):
        raise Oops(SMTP_HELP)
    host, port, context = smtp_host(profile), smtp_port(profile), ssl.create_default_context()
    # your computer's name is never given; outlook.com also refuses some names
    if port == 465 or os.environ.get('FDB_SMTP_SSL') == '1':  # encrypted from the first byte (SMTPS); 587 upgrades with STARTTLS
        return smtplib.SMTP_SSL(host, port, local_hostname='localhost', timeout=60, context=context)
    server = smtplib.SMTP(host, port, local_hostname='localhost', timeout=60)
    try:
        server.starttls(context=context)
    except BaseException:
        server.close()
        raise
    return server


def smtp_send(profile, items, password=None, sent=lambda item, bounced=False: None):
    """Send through your own mailbox. The password is never saved in this tool's files.
    `sent` is called after each email the server accepts, so a failure half way never causes a second copy,
    and with bounced=True for one whose address the server says does not exist; the rest still go."""
    with smtp_open(profile) as server:
        server.login(login_of(profile), mail_password(profile, password) or '')
        for number, item in enumerate(items):
            if number:
                time.sleep(2)  # no need to look like the spammers we are writing to
            message = make_email(profile, item['to'], item['subject'], item['body'])
            # A mail app adds these to a draft; sent from here they are ours to add. Without them mail is spam or refused.
            # The Message-ID uses the sender's own domain, so the computer's name is never given.
            message['Date'], message['Message-ID'] = email.utils.formatdate(), email.utils.make_msgid(domain=profile['email'].rsplit('@', 1)[-1])
            try:
                server.send_message(message)
                sent(item)
            except smtplib.SMTPRecipientsRefused:
                sent(item, bounced=True)


def imap_open(profile, connect=imaplib.IMAP4_SSL):
    return connect(imap_host(profile), imap_port(profile), ssl_context=ssl.create_default_context())


def check_mail(profile, password=None, connect=imaplib.IMAP4_SSL):
    """Sign in to both servers and send nothing, so you know it works before the letters depend on it."""
    password, out = mail_password(profile, password), {}
    if not password:
        raise Oops('Save your app password first.')
    try:
        with smtp_open(profile) as server:
            server.login(login_of(profile), password)
        out['sending'] = 'Sending works: signed in to ' + smtp_host(profile) + ' as ' + login_of(profile) + '.'
    except (Oops, OSError, smtplib.SMTPException) as problem:
        out['sending'] = 'Sending does not work. ' + (str(problem) if isinstance(problem, Oops) else explain(problem))
    try:
        with imap_open(profile, connect) as box:
            box.login(login_of(profile), password)
        out['reading'] = 'Reading replies works: signed in to ' + imap_host(profile) + '.'
    except (Oops, OSError, imaplib.IMAP4.error) as problem:
        out['reading'] = 'Reading replies does not work (' + str(problem)[:160] + '). You can still paste replies in by hand.'
    return out


# ---------------------------------------------------------------- the work


def new_ref():
    return 'req-' + secrets.token_hex(4)


def log(request, text):
    request.setdefault('log', []).append(day(now()) + '  ' + text)


def apps(state, text=''):
    """Social media, shops and big tech. Nothing is ever written to one of these unless you name it: letters --match NAME.
    That letter leaves your account alone. With --everything it asks for all of it, account included; download your data first."""
    return [{'name': b['name'], 'letter': 'letters --match "' + b['name'] + '"' if b.get('email') else 'they publish no privacy email; use their page', 'their_privacy_page': form_url(b),
             'download_your_data_first': b.get('export_url', ''), 'close_your_account_yourself': b.get('delete_url', '')}
            for key, b in sorted(state['brokers'].items(), key=lambda item: item[1]['name'].lower()) if key.startswith('app-') and str(text).strip().lower() in b['name'].lower()]


def find_brokers(state, text='', limit=50):
    """Look through the list by name, so you can see who is on it before you write to anyone."""
    asked, skipped, want = {r['broker'] for r in state['requests'].values()}, set(state.get('skip', [])), str(text).strip().lower()
    found = [{'key': key, 'name': b['name'], 'email': b.get('email', ''), 'website': b.get('website', ''), 'from': b.get('source', ''),
              'status': 'skipped by you' if key in skipped else 'already asked' if key in asked else 'not asked yet'}
             for key, b in sorted(state['brokers'].items(), key=lambda item: item[1]['name'].lower()) if want in b['name'].lower()]
    return {'matching': len(found), 'brokers': found[:limit]}


def skip_brokers(state, text, undo=False):
    """Leave brokers out. You decide who gets a letter: a broker you skip is never written to, and a letter
    already written for it but not yet sent is thrown away."""
    want = str(text).strip().lower()
    if not want:
        raise Oops('Say which brokers: a word from their name.')
    return skip_keys(state, [key for key, b in state['brokers'].items() if want in b['name'].lower()], undo)


def skip_keys(state, keys, undo=False):
    keys = [key for key in keys if key in state['brokers']]
    skipped = set(state.get('skip', []))
    skipped = skipped - set(keys) if undo else skipped | set(keys)
    state['skip'] = sorted(skipped)
    if not undo:
        for ref in [ref for ref, r in state['requests'].items() if r['broker'] in keys and r['state'] == 'draft' and not r['sent_at']]:
            del state['requests'][ref]
    return {'brokers': sorted(state['brokers'][key]['name'] for key in keys), 'skipped_now': not undo}


def prepare(state, limit=20, match='', forms=False, everything=False, keys=None):
    """Write first letters for brokers that have an email address and no request yet. `match` keeps it to
    brokers whose name contains that text, and `keys` to those brokers. With `forms`, it is the brokers with no email address instead."""
    profile, law = need_profile(state), law_of(state)
    # A broker that said "done" or "nothing here" is asked again after AGAIN_DAYS: they buy the same data again. No law sets the number.
    asked = {r['broker'] for r in state['requests'].values() if forms or r['state'] not in ('done', 'no_record') or r['sent_at'] > now() - AGAIN_DAYS * DAY}
    skipped, want, made = set(state.get('skip', [])), str(match or '').strip().lower(), []
    for key, broker in sorted(state['brokers'].items(), key=lambda item: item[1]['name'].lower()):
        if len(made) >= limit:
            break
        if keys is not None and key not in keys:
            continue
        if key in asked or key in skipped or want not in broker['name'].lower() or key.startswith('app-') and not (want or keys) or profile['place'] not in broker.get('only', PLACES) or (broker.get('email') or not form_url(broker) if forms else not broker.get('email')):
            continue
        ref = new_ref()
        subject, body = (LAW_NAME[law] + ' [' + ref + ']', form_text(profile, law, ref)) if forms else first_letter(profile, broker, law, ref, everything if key.startswith('app-') else None)
        request = {'ref': ref, 'broker': key, 'law': law, 'state': 'draft', 'subject': subject, 'body': body, 'sent_at': 0, 'due_at': 0, 'answers': []}
        request.update({'via': 'form'} if forms else {'draft': write_draft(profile, broker['email'], subject, body, ref, 'request')})
        log(request, 'Form sheet written.' if forms else 'Letter written.')
        state['requests'][ref] = request
        made.append(request)
    return made


def web_address(value):
    """A plain web address, or nothing. Brokers often register theirs as "www.example.com" with no https:// in front."""
    url = str(value or '').strip().rstrip(';,.')
    if url and not re.match(r'https?://', url, re.IGNORECASE) and re.match(r'[A-Za-z0-9][A-Za-z0-9.-]*\.[A-Za-z]{2,}(?:[/?#][^\s"<>]*)?$', url):
        url = 'https://' + url
    return url if re.match(r'https?://[^\s"<>]+$', url, re.IGNORECASE) else ''


def form_url(broker):
    """Where the broker takes privacy requests: its registered privacy page, or failing that its website."""
    return web_address(broker.get('rights_url')) or web_address(broker.get('website'))


def form_text(profile, law, ref):
    return LAW_TEXT[law] + ' Please locate only records matching me; do not affect people who share my name. Reference ' + ref + '. ' + profile['name']


def form_waiting(request):
    return request['state'] == 'form' or request['state'] == 'draft' and request.get('via') == 'form'


def prepare_forms(state, limit=10, match='', keys=None):
    """For brokers with no email address: the form you fill in yourself, with everything ready to paste.
    You are the person, so you press submit and you do any CAPTCHA. Nothing is bypassed and nothing is submitted for you."""
    return prepare(state, limit, match, forms=True, keys=keys)


def write_forms_page(state):
    profile, cards, e = need_profile(state), [], html.escape
    for request in state['requests'].values():
        if not form_waiting(request):
            continue
        broker = state['brokers'][request['broker']]
        cards.append('<section><h2>' + e(broker['name']) + ' <small>' + e(request['ref']) + '</small></h2>'
                     '<p>' + form_link(broker, request['ref']) + '</p>'
                     '<p>Paste as needed: <button data-copy="' + e(profile['name']) + '">Copy name</button> <button data-copy="' + e(profile['email']) + '">Copy email</button> '
                     + ('<button data-copy="' + e(profile['email2']) + '">Copy other email</button> ' if profile.get('email2') else '')
                     + ('<button data-copy="' + e(where(profile)) + '">Copy city</button> ' if where(profile) else '') + '<button data-copy="' + e(request['body']) + '">Copy request text</button></p>'
                     '<pre>' + e(request['body']) + '</pre></section>')
    return write_page('forms.html', 'Forms to fill in', 'brokers that hide behind a form', 'These ones will not act on an email, so you fill in their form. Open it, pick "delete" and "do not sell or share", '
                      'paste your details, do their CAPTCHA, submit. Give them only what is on this page. If a form demands a photo of your ID, close the tab '
                      'and press "It demands my ID" in step 4 of the web page (or run <code>noid</code> with that reference): the request carries on without the form. '
                      'When you are done, press "I submitted it" there, or run <code>sent</code> with the references you submitted.', cards)


def queue(state, profile, broker, ref, label, subject, body):
    """Put a follow-up email in the queue and write it as a draft file too."""
    state.setdefault('mail', []).append({'ref': ref, 'label': label, 'subject': subject, 'body': body})
    return write_draft(profile, broker['email'], subject, body, ref, label)


def mark_sent(state, refs):
    done = []
    state['mail'] = [item for item in state.get('mail', []) if item['ref'] not in refs]
    for ref in refs:
        request = state['requests'].get(ref)
        if request and request['state'] in ('draft', 'form'):
            words = 'Form submitted' if form_waiting(request) else 'Sent'
            request.update(state='sent', sent_at=request['sent_at'] or now(), due_at=now() + DEADLINE_DAYS[request['law']] * DAY)
            log(request, words + '. They have until ' + day(request['due_at']) + '.')
            done.append(ref)
    return done


def item_key(item):
    return item['ref'] + '/' + item['label']


def record_one(state, item):
    """One email has left: a first letter starts its clock, a follow-up leaves the queue. Nothing else changes."""
    if item['label'] == 'request':
        others = [m for m in state.get('mail', []) if m['ref'] == item['ref']]
        mark_sent(state, [item['ref']])
        state['mail'] = state.get('mail', []) + others
    else:
        state['mail'] = [m for m in state.get('mail', []) if item_key(m) != item_key(item)]
        log(state['requests'][item['ref']], item['label'].replace('-', ' ').replace('_', ' ').capitalize() + ' sent.')
    return item['ref'] + (' (' + item['label'] + ')' if item['label'] != 'request' else '')


def sent_one(state, key):
    """You sent this one yourself, from your mail app."""
    item = next((item for item in unsent(state) if item_key(item) == key), None)
    if not item:
        raise Oops('That email is no longer waiting to be sent.')
    return record_one(state, item)


def send_all(state, limit=20, password=None, only=None):
    """Send what is waiting: follow-ups first, then first letters, up to the limit. `only` keeps it to those
    emails (see item_key). Each one is recorded the moment the mail server accepts it and the record is saved,
    so stopping half way never sends anything twice.
    An address the server refuses is a bounce, as if they had written back, and never holds up the rest."""
    profile = need_profile(state)
    items, done = [i for i in unsent(state) if only is None or item_key(i) in only], []
    items = [i for i in items if i['label'] != 'request'] + [i for i in items if i['label'] == 'request'][:limit]

    def accepted(item, bounced=False):
        if bounced:  # as a bounce reply: their form if they have one, otherwise the address is dead
            request = state['requests'][item['ref']]
            state['mail'] = [m for m in state.get('mail', []) if m['ref'] != item['ref']]
            request.update(state='form', via='form', body=form_text(profile, request['law'], item['ref'])) if form_url(state['brokers'][request['broker']]) else request.update(state='bounced')
            log(request, 'Bounced: ' + item['to'] + ' does not exist.')
            done.append(item['ref'] + ' (bounced: ' + item['to'] + ' does not exist)')
        else:
            done.append(record_one(state, item))
        save(state)

    try:
        smtp_send(profile, items, password, accepted) if items else None
    except (OSError, smtplib.SMTPException) as problem:
        if done:
            raise Oops(str(len(done)) + ' sent and recorded, then it stopped: ' + explain(problem) + ' Send again for the rest; nothing will be sent twice.')
        raise
    return done


# What a broker's reply usually means. Checked in this order; the first match wins.
REPLY_RULES = [
    ('bounced', r'\b(?:undeliverable|delivery (?:status notification|has failed|failed|incomplete)|could ?n[o\']t be delivered|address (?:not found|couldn\'?t be found)|mailbox (?:unavailable|not found|is full)|user unknown|no such (?:user|recipient|address)|recipient address rejected|mailer-daemon)\b'),
    ('done', r'\b(?:has|have) been (?:deleted|removed|erased|suppressed|opted out|processed|completed)\b|\b(?:we have|we\'ve) (?:deleted|removed|erased|suppressed|completed|processed|opted you out)\b|\bsuccessfully (?:deleted|removed|opted|processed)\b|\brequest (?:is|has been) complete'),
    ('click_link', r'\b(?:click|follow|open|use) (?:on )?(?:the|this) (?:link|button)\b|\bverification (?:link|code)\b|\b(?:verify|confirm) your e-?mail\b'),
    ('wants_id', r'\b(?:government[- ]issued|photo id|driver\'?s licen[cs]e|passport|identity document|proof of identity|copy of (?:your )?id|notari[sz]ed|power of attorney)\b'),
    ('wants_details', r'\b(?:additional|more|further) (?:information|details|identifiers)\b|\b(?:insufficient|not (?:have )?(?:sufficient|enough)|(?:do|does) not have (?:sufficient|enough)) information\b|\bplease (?:provide|reply with|send)\b[^.!?]{0,80}\b(?:date of birth|address|phone|full name)\b'),
    ('no_record', r'\b(?:found no|did not (?:locate|find)|(?:were|are) unable to (?:locate|find)|could not (?:find|locate)|no records? (?:matching|found|were found))\b[^.!?]{0,120}\b(?:records?|information|data|match)|\b(?:have|has|hold|holds) no (?:records?|data|information)\b|\b(?:do|does) not (?:have|hold) (?:any )?(?:records?|data|personal information)\b[^.!?]{0,60}\b(?:about|on|for|matching|associated)\b'),
    ('moved', r'\b(?:instead|no longer (?:monitored|used|in use|active)|not monitored|new (?:e-?mail )?address|(?:send|direct|forward|submit|resubmit) (?:your|this|the|all|any|such)\b[^.!?]{0,60}\bto)\b[^!?]{0,160}?[\w.+-]+@[\w-]+\.\w'),
    ('use_form', r'\b(?:web ?form|online form|our form|privacy (?:portal|center|request page)|opt[- ]?out (?:form|page|portal)|submit (?:your|the|a) request (?:through|via|using|at|on)|complete (?:the|our) (?:form|portal)|does not (?:accept|process)[^.!?]{0,60}(?:by|via) e-?mail|not monitored)\b|\bto (?:opt[- ]?out|submit (?:a|your) request|exercise your (?:privacy )?rights)\b[^.!?]{0,80}\b(?:visit|go to|use)\b|\bplease visit\b[^.!?]{0,80}\b(?:opt[- ]?out|privacy|request)'),
    ('refused', r'\b(?:unable to (?:process|verify|honou?r|complete|fulfil)|cannot (?:process|verify|honou?r|complete|fulfil)|can\'?t (?:process|verify)|(?:is|has been|are) (?:denied|declined|rejected)|we (?:deny|decline)|not (?:subject to|covered by|applicable)|does not apply|exempt)\b|\b(?:have|has) not (?:been )?(?:deleted|removed|erased|processed)\b|\bcannot be (?:deleted|removed|erased|processed|completed|honou?red)\b'),
    ('received', r'\b(?:received|receipt of|acknowledge|thank you for (?:contacting|your)|ticket|case (?:number|id)|will (?:respond|review|process|get back)|will be (?:deleted|removed|erased|processed|completed))\b'
                 r'|\b(?:not (?:been )?(?:completed|processed|finished) yet|(?:stays?|remains?) open|on file|in progress|being processed|will (?:email|contact|notify|update) you|will be in touch)\b'),
]

MEANING = {
    'done': 'They say it is done. A broker saying so is a claim, not proof, but it is the answer you wanted.',
    'no_record': 'They say they hold nothing on you. Fine. One down.',
    'click_link': 'They want you to click a link to confirm. This tool never clicks links for you. Look at where the link goes: if it is on the broker\'s own website, click it yourself. If it goes anywhere else, ignore it.',
    'wants_id': 'They want your ID. A company that sells personal data wants more personal data. No.',
    'use_form': 'They want you to use their web form. You already asked in writing; they just prefer a form with a CAPTCHA.',
    'wants_details': 'They want more details about you before they will delete the details they have about you.',
    'refused': 'They refused. Answer once; if they refuse again, send the final notice.',
    'received': 'An automatic "we got it". Means nothing yet. The clock keeps running.',
    'bounced': 'Your letter bounced: that address is dead and nothing reached them. Look on their own website for a privacy address or a form.',
    'moved': 'They want the request sent to a different address. I only believe an address on the broker\'s own domain; check any other one on their website before you use it.',
    'unclear': 'I cannot tell what this means. Read it yourself; if they ask for a link click or an ID, do not.',
}


# Words that mention something without saying it happened or is wanted. Each runs to the next comma or the end of the
# sentence, and is removed before the rules named for it are checked.
# "You do not need to fill in the opt-out form" is not a demand to use the form (checked for every rule).
NOT_NEEDED = r'\b(?:(?:do|does|did) not|don\'?t|doesn\'?t|no) need to\b[^.!?;]*'
# "We will write once all actions have been completed" is not done; "after review, it has been deleted" still is.
NOT_YET = r'\b(?:once|when|after|until|as soon as|if)\b[^,.!?;]*'
# "We will be in touch if we need any additional information" is not a request for more details,
# and nor is "if you require further details ... please visit our privacy policy": that offers details and points to a page.
IF_WE_NEED = r'\bif (?:we|they|our team) (?:need|require)s?\b[^,.!?;]*|\b(?:if you (?:need|require|want)|for) (?:any )?(?:additional|more|further) (?:information|details)\b[^.!?;]*?\b(?:see|visit|refer|consult|click|go to)\b'
SET_ASIDE = {'done': NOT_YET, 'wants_details': IF_WE_NEED}


# The tool rewrites its own rules. A reply it cannot read costs you one line: a few words from it and what they meant.
# From then on it reads that reply by itself. learned.json holds the rules people sent in, so everyone's copy gets smarter.
LEARNED = json.loads(Path(__file__).with_name('learned.json').read_text(encoding='utf-8')) if Path(__file__).with_name('learned.json').exists() else []


def teach(state, kind, phrase):
    phrase = ' '.join(str(phrase).lower().split())
    if kind not in MEANING or kind == 'unclear':
        raise Oops('What it meant must be one of: ' + ', '.join(k for k in MEANING if k != 'unclear') + '.')
    if not 2 <= len(phrase.split()) <= 12 or re.search(r'[\d@/]', phrase):
        raise Oops('Give 2 to 12 plain words from the reply. No names, numbers, addresses or links: a rule is meant to be shared.')
    state['learned'] = [rule for rule in state.get('learned', []) if rule[1] != phrase] + [[kind, phrase]]
    return {'rules_you_taught': len(state['learned']), 'share': share(state)}


def share(state):  # what you taught it, with nothing about you in it; post it as an issue and every copy learns it
    return [kind + ': ' + phrase for kind, phrase in state.get('learned', [])]


def classify(text, learned=()):
    flat = re.sub(NOT_NEEDED, ' ', ' '.join(str(text).lower().split()))
    for kind, phrase in list(learned) + LEARNED:
        if kind in MEANING and phrase in flat:
            return kind
    for kind, pattern in REPLY_RULES:
        if re.search(pattern, re.sub(SET_ASIDE[kind], ' ', flat) if kind in SET_ASIDE else flat):
            return kind
    return 'unclear'


def find_ref(state, text):
    """Replies quote the subject line, and the subject line carries the reference."""
    for ref in re.findall(r'req-[0-9a-f]{8}', str(text).lower()):
        if ref in state['requests']:
            return ref
    return ''


def read_reply(state, ref, text):
    """Record a broker's reply and say what to do. Returns the answer to send, if there is one."""
    profile = need_profile(state)
    if not str(text).strip():
        raise Oops('That reply is empty. Paste what the broker wrote.')
    ref = str(ref or '').strip() or find_ref(state, text)
    if not ref:
        raise Oops('I cannot tell which request this reply is about. Give the reference: it is in the subject line and looks like req-1a2b3c4d.')
    request = state['requests'].get(ref)
    if not request:
        raise Oops('No request with reference ' + ref + '.')
    if request['state'] == 'draft':
        raise Oops('That letter has not been sent yet.')
    broker, kind = state['brokers'][request['broker']], classify(text, state.get('learned', ()))
    result = {'ref': ref, 'broker': broker['name'], 'kind': kind, 'meaning': MEANING[kind], 'answer': None}
    log(request, 'Reply: ' + kind + '.')
    if kind == 'unclear':
        result['meaning'] += ' Then teach me, so I read the next one myself: teach KIND "a few words from it". KIND is one of: ' + ', '.join(k for k in MEANING if k != 'unclear') + '.'
    moved = next((a for a in re.findall(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+', str(text).lower()) if kind == 'moved' and a != broker['email'] and a.split('@')[1] == broker['email'].split('@')[-1]), '')
    if moved:  # only an address on the broker's own domain is believed; anything else could be anyone
        broker['email'] = moved
        request.update(state='draft', draft=write_draft(profile, moved, request['subject'], request['body'], ref, 'request'))
        result['meaning'] += ' The letter now goes to ' + moved + '. It is on your send page.'
    elif kind in ('use_form', 'bounced') and form_url(broker):
        # You are right here, so filling their form beats arguing about it by email.
        request.update(state='form', via='form', body=form_text(profile, request['law'], ref))
        result['form'] = form_url(broker)
        result['meaning'] += ' It is on your forms page now: run "forms".'
    elif kind in ('done', 'no_record', 'bounced'):
        request['state'] = kind
    elif kind == 'received':
        request['state'] = 'acknowledged' if request['state'] == 'sent' else request['state']
    elif kind in ANSWERS:
        if kind in request['answers'] or 'final_notice' in request['answers']:
            # They said it twice. One final notice, then the regulator.
            request['state'] = 'refused'
            if 'final_notice' in request['answers']:
                result['meaning'] += ' You already sent the final notice. See "chase" for where to complain.'
            elif REGULATOR[request['law']][0]:
                subject, body = final_notice(profile, broker, request['law'], request)
                request['answers'].append('final_notice')
                request['notice_due'] = now() + NOTICE_DAYS * DAY
                result['answer'] = {'to': broker['email'], 'subject': subject, 'body': body, 'draft': queue(state, profile, broker, ref, 'final-notice', subject, body), 'kind': 'final_notice'}
                log(request, 'Final notice written. They have ' + str(NOTICE_DAYS) + ' days.')
            else:
                result['meaning'] += ' No law backs this request, so it ends here.'
        else:
            subject, body = answer_letter(profile, broker, request['law'], request, kind)
            request['answers'].append(kind)
            request['state'] = 'answered'
            result['answer'] = {'to': broker['email'], 'subject': subject, 'body': body, 'draft': queue(state, profile, broker, ref, 'answer-' + kind, subject, body), 'kind': kind}
            log(request, 'Answer written (' + kind + ').')
    return result


# Words a privacy answer's subject line tends to carry, when the broker's helpdesk dropped your reference.
PRIVACY_WORDS = ('privacy', 'personal data', 'personal information', 'data request', 'data subject', 'deletion', 'opt-out', 'opt out', 'removal', 'gdpr', 'ccpa', 'dsar')
MONTHS = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')


def broker_domains(broker):
    """The mail domains a broker answers from: its privacy address's, and its website's."""
    out = {str(broker.get('email', '')).split('@')[-1].lower()} if '@' in str(broker.get('email', '')) else set()
    host = urllib.parse.urlsplit(str(broker.get('website') or '') if '//' in str(broker.get('website') or '') else '//' + str(broker.get('website') or '')).hostname or ''
    host = host.lower()
    host = host[4:] if host.startswith('www.') else host  # str.removeprefix is Python 3.9+, and the tool runs on 3.8
    return out | ({host} if '.' in host else set())


def from_broker(sender, broker):
    """Sent from the broker's own domain, or one of its subdomains, such as their helpdesk's."""
    at = str(sender).split('@')[-1].lower()
    return any(at == name or at.endswith('.' + name) for name in broker_domains(broker))


def first_sent(state):
    """When your first letter went out, or None."""
    return min((r['sent_at'] for r in state['requests'].values() if r['sent_at'] and r['state'] != 'draft'), default=None)


def day_words(when):
    return time.strftime('%Y-%m-%d', time.localtime(when))


def search_start(state, text=''):
    """The day to search the inbox from: the one asked for, or the day before your first letter went out."""
    text = str(text or '').strip()
    if text:
        try:
            when = time.mktime(time.strptime(text, '%Y-%m-%d'))
        except ValueError:
            raise Oops('Give the day to search from as YYYY-MM-DD, like 2026-01-31.')
        if when > now():
            raise Oops('That day has not come yet. Pick a day to search from that has.')
        return int(when)
    first = first_sent(state)
    if first is None:
        raise Oops('No letter has been sent yet, so there is no first day to search from. Pick a day yourself.')
    return first - DAY


def inbox_counts():
    """What a look through the mailbox found, kept up to date while it looks, so a page can show it."""
    return {'step': 'Signing in', 'in_inbox': 0, 'searched': 0, 'searches': 0, 'since': '', 'in_range': 0, 'looked': 0, 'privacy': 0, 'by_ref': 0, 'by_domain': 0, 'new': 0, 'already': 0,
            'strangers': 0, 'yours': 0, 'by_sender': 0, 'unmatched': 0, 'others': []}


def any_of(key, values):
    """IMAP search keys for "any of these": OR takes two, so it nests."""
    return ['OR'] * (len(values) - 1) + [part for value in values for part in (key, '"' + value + '"')]


def look_in_inbox(state, password=None, connect=imaplib.IMAP4_SSL, counts=None, since=None):
    """Look through your own mailbox, the way a mail app does: this computer to your provider, nobody in between.
    It only looks, it changes nothing there, and it opens only mail that carries one of your references, comes from
    a broker you wrote to, or has privacy words in its subject, and only mail that came on or after `since` (by
    default the day before your first letter). Returns the replies to act on; `counts` says what it saw."""
    profile, counts = need_profile(state), counts if counts is not None else {}
    counts.update(inbox_counts())
    start = time.localtime(since if since is not None else search_start(state))
    since = '%02d-%s-%d' % (start.tm_mday, MONTHS[start.tm_mon - 1], start.tm_year)
    counts['since'] = '%d-%02d-%02d' % (start.tm_year, start.tm_mon, start.tm_mday)
    seen, mine = set(state.get('read', [])), {address.lower() for address in own_emails(profile) + [login_of(profile)]}
    sent = {ref: request for ref, request in state['requests'].items() if request['sent_at'] and request['state'] != 'draft'}
    domains = {}  # a broker's mail domains: the requests sent to it
    for ref, request in sent.items():
        for name in broker_domains(state['brokers'].get(request['broker'], {})):
            domains.setdefault(name, []).append(ref)
    found, privacy = [], set()

    def peek(number, what):
        return next((item[1] for item in box.fetch(number, what)[1] if isinstance(item, tuple)), None)

    try:
        with imap_open(profile, connect) as box:
            box.login(login_of(profile), mail_password(profile, password) or '')
            answer = box.select('INBOX', readonly=True)
            try:
                counts['in_inbox'] = int(answer[1][0])
            except (TypeError, ValueError, IndexError):
                pass
            if not sent:
                counts['step'] = 'Done'
                return found
            counts['step'] = 'Counting the mail since ' + counts['since']
            counts['in_range'] = len((box.search(None, 'SINCE', since)[1][0] or b'').split())
            refs_, names = sorted(sent), sorted(domains)
            # Many keys to a search, so a few hundred letters take a few dozen searches, not hundreds.
            searches = [['SINCE', since] + any_of('SUBJECT', refs_[i:i + 25]) for i in range(0, len(refs_), 25)]
            searches += [['SINCE', since] + any_of('FROM', names[i:i + 15]) for i in range(0, len(names), 15)]
            searches += [['SINCE', since] + any_of('SUBJECT', list(PRIVACY_WORDS))]
            counts['searches'], hits = len(searches), {}
            for keys in searches:
                counts['step'] = 'Searching your inbox'
                for number in (box.search(None, *keys)[1][0] or b'').split():
                    hits[number] = ''
                counts['searched'] += 1
            counts['step'] = 'Reading what it found'
            for number, ref in hits.items():
                head = peek(number, '(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE MESSAGE-ID)])')
                counts['looked'] += 1
                if head is None:  # a server may slip another message's flag change in first, or send nothing: try again next time
                    continue
                top = email.message_from_bytes(head, policy=email.policy.default)
                sender, ident, subject = clean_email(top['From']), str(top['Message-ID']), ' '.join(str(top['Subject'] or '').split())
                ref = ref or find_ref(state, subject)
                if sender in mine:
                    counts['yours'] += 1
                    continue
                privacy.add(number)
                at, by_domain = sender.split('@')[-1], False
                refs = sorted({r for name, rs in domains.items() if at == name or at.endswith('.' + name) for r in rs})
                if not ref and refs:
                    # Their helpdesk dropped the reference: the sender's domain says which broker, if only one broker
                    # you wrote to uses it and its request is still open and was sent before this came.
                    try:
                        when = email.utils.parsedate_to_datetime(str(top['Date'])).timestamp()
                    except (TypeError, ValueError, IndexError):
                        when = now()
                    open_ = [r for r in refs if sent[r]['state'] in OPEN_STATES and sent[r]['sent_at'] <= when + DAY]
                    if len({sent[r]['broker'] for r in open_}) == 1:
                        ref, by_domain = max(open_, key=lambda r: sent[r]['sent_at']), True
                if ref:
                    counts['by_domain' if by_domain else 'by_ref'] += 1
                    if ident in seen:
                        counts['already'] += 1
                        continue
                    raw = peek(number, '(BODY.PEEK[])')
                    if raw is None:
                        continue
                    message = email.message_from_bytes(raw, policy=email.policy.default)
                    part = message.get_body(('plain', 'html'))
                    body = part.get_content() if part else ''
                    text = str(message['Subject']) + '\n' + (html.unescape(re.sub(r'<[^>]+>', ' ', body)) if part and part.get_content_subtype() == 'html' else body)
                    found.append({'ref': find_ref(state, text) or ref if by_domain else ref, 'from': sender, 'id': ident, 'text': text, 'by': 'domain' if by_domain else 'ref'})
                    continue
                if ident in seen:  # tied to its request on an earlier look, whose state has moved on since
                    counts['already'] += 1
                    continue
                if refs:
                    counts['by_sender'] += 1
                    why = 'more than one broker you wrote to uses this domain' if len({sent[r]['broker'] for r in refs}) > 1 else 'its request is closed, or was sent after this came'
                elif any(word in subject.lower() for word in PRIVACY_WORDS):
                    counts['unmatched'] += 1
                    why = ''
                else:
                    privacy.discard(number)  # FROM matched only part of a domain
                    continue
                counts['others'].append({'from': sender, 'subject': subject[:200], 'date': str(top['Date'] or '')[:40], 'why': why,
                                         'broker': ', '.join(sorted({state['brokers'][sent[r]['broker']]['name'] for r in refs})), 'ref': refs[-1] if len(refs) == 1 else ''})
                counts['privacy'] = len(privacy)
            counts['privacy'], counts['step'] = len(privacy), 'Done'
    except imaplib.IMAP4.error as problem:
        raise Oops('Your mailbox said no (' + str(problem)[:120] + '). It wants an app password, and mail-app access (IMAP) switched on in your email settings.')
    return found


def take_replies(state, found, counts=None):
    """Act on the replies look_in_inbox found. A reply is acted on only when it comes from the broker's own mail domain."""
    counts, seen, out = counts if counts is not None else {}, set(state.get('read', [])), []
    for item in found:
        request = state['requests'].get(item['ref'])
        if item['id'] in seen or not request:
            continue
        seen.add(item['id'])
        broker = state['brokers'][request['broker']]
        if from_broker(item['from'], broker) or classify(item['text']) == 'bounced':
            result = read_reply(state, item['ref'], item['text'])
            if item.get('by') == 'domain':
                result['meaning'] = 'It carried no reference; it came from ' + item['from'] + ', so it was tied to your request by the sender\'s domain. ' + result['meaning']
            out.append(result)
            counts['new'] = counts.get('new', 0) + 1
        else:
            out.append({'ref': item['ref'], 'broker': broker['name'], 'kind': 'stranger', 'answer': None,
                        'meaning': 'A reply came from ' + item['from'] + ', which is not the broker\'s own address, so I changed nothing. Read it yourself; if it is theirs, paste it with "reply".'})
            counts['strangers'] = counts.get('strangers', 0) + 1
    state['read'] = sorted(seen)
    return out


def inbox(state, password=None, connect=imaplib.IMAP4_SSL, counts=None, since=None):
    """Read the brokers' replies straight from your own mailbox and act on them."""
    return take_replies(state, look_in_inbox(state, password, connect, counts, since), counts)


def inbox_words(counts):
    """The counts in plain words, one line each."""
    lines = [('Messages in your inbox', counts['in_inbox']), ('Messages since ' + (counts.get('since') or 'the start day'), counts.get('in_range', 0)), ('Opened to look at', counts['looked']), ('About your privacy requests', counts['privacy']),
             ('Matched to a request by its reference', counts['by_ref']), ('Matched to a request by the sender\'s domain', counts['by_domain']), ('New replies acted on', counts['new']), ('Already read before', counts['already']),
             ('Carried a reference but came from someone else', counts['strangers']), ('From a broker you wrote to, but not tied to one request', counts['by_sender']),
             ('Privacy mail not matched to any request', counts['unmatched']), ('Your own mail, skipped', counts['yours'])]
    return lines


ID_WALL = 'Your web form will not accept this request without a government identity document, which I do not agree to provide. This letter is my request, made in writing to the address you publish for privacy matters.'
WALL_WHY = 'takes requests only through a form that demands an identity document'


def form_demands_id(state, ref):
    """Their form wants a photo of your ID. Closing the tab is right, and it is not the end: the request goes on
    in writing, and if they still refuse it goes to the regulator. Refusing to hand over ID is not giving up."""
    profile = need_profile(state)
    request = state['requests'].get(str(ref or '').strip())
    if not request:
        raise Oops('No request with reference ' + str(ref) + '.')
    if not (form_waiting(request) or request.get('via') == 'form'):
        raise Oops('That request is not waiting on a form.')
    broker = state['brokers'][request['broker']]
    log(request, 'Their form demands an identity document.')
    if request['sent_at'] and broker.get('email'):
        # They already have the request by email and sent you to the form: answer the demand as any ID demand.
        return read_reply(state, request['ref'], 'Your form requires a government-issued photo ID.')
    result = {'ref': request['ref'], 'broker': broker['name'], 'kind': 'wants_id', 'answer': None}
    if broker.get('email'):
        subject, body = first_letter(profile, broker, request['law'], request['ref'])
        body = body.replace('\n\nReference ' + request['ref'] + '.', '\n\n' + ID_WALL + '\n\nReference ' + request['ref'] + '.')
        request.pop('via', None)
        request.update(state='draft', subject=subject, body=body, draft=write_draft(profile, broker['email'], subject, body, request['ref'], 'request'))
        result['meaning'] = 'You did the right thing. Your request now goes to them by email instead, and says why. It is on your send page.'
        return result
    request['state'] = 'id_wall'
    regulator, how = REGULATOR[request['law']]
    result['meaning'] = ('This broker publishes no email address and its only form demands your ID. ' +
                         ('That is a refusal. Complain to ' + regulator + '. ' + how if regulator else 'No privacy law backs this request, so it ends here.'))
    return result


SILENCE_DAYS, AGAIN_DAYS = 14, 180


def chase(state):
    """Reminders for brokers that went quiet, and where to complain about the ones that refused twice or never answered."""
    profile, out = need_profile(state), {'reminders': [], 'complaints': []}
    for request in state['requests'].values():
        broker, waiting = state['brokers'][request['broker']], request['state'] in ('sent', 'acknowledged', 'answered')
        if waiting and request['due_at'] and request['due_at'] < now() and not request.get('reminded'):
            subject, body = reminder_letter(profile, broker, request['law'], request)
            request['reminded'] = now()
            log(request, 'Reminder written.')
            out['reminders'].append({'ref': request['ref'], 'broker': broker['name'], 'to': broker['email'], 'subject': subject, 'body': body,
                                     'draft': queue(state, profile, broker, request['ref'], 'reminder', subject, body)})
    out['complaints'] = complaints(state)
    return out


def complaints(state):
    """Who to complain about, and to whom. Only looks; writes nothing."""
    out = []
    for request in state['requests'].values():
        broker, waiting = state['brokers'][request['broker']], request['state'] in ('sent', 'acknowledged', 'answered')
        regulator, how = REGULATOR[request['law']]
        why = ('refused twice and ignored the final notice' if 'final_notice' in request['answers'] and request.get('notice_due', 0) < now() and request['state'] not in ('done', 'no_record') else
               ('never answered' if request['state'] == 'sent' else 'did not carry it out') + ', even after a reminder' if waiting and request.get('reminded') and request['reminded'] + SILENCE_DAYS * DAY < now() else WALL_WHY if request['state'] == 'id_wall' else '')
        if why and regulator:
            out.append({'ref': request['ref'], 'broker': broker['name'], 'why': why, 'regulator': regulator, 'how': how,
                        'include': 'A screenshot of the form demanding the document, and the address of that page.' if why == WALL_WHY else
                        'Your original request (' + day(request['sent_at']) + '), anything the broker wrote back, and your reminder or final notice.'})
    return out


OPEN_STATES = ('sent', 'acknowledged', 'answered', 'refused', 'form', 'id_wall')


def awaiting_reply(state):
    """Every request a broker could answer, the open ones first: for picking who wrote back, so you never type a reference."""
    out = [{'ref': ref, 'broker': state['brokers'][r['broker']]['name'], 'sent': day(r['sent_at']), 'due': day(r['due_at']) if r['due_at'] else '',
            'state': STATE_WORDS.get(r['state'], r['state']), 'open': r['state'] in OPEN_STATES}
           for ref, r in state['requests'].items() if r['sent_at'] and r['state'] != 'draft']
    return sorted(out, key=lambda item: (not item['open'], item['broker'].lower()))


def requests_table(state):
    """Every request: who, where it stands, and what happened, newest last."""
    out = [{'ref': ref, 'broker': state['brokers'][r['broker']]['name'], 'state': r['state'], 'words': STATE_WORDS.get(r['state'], r['state']),
            'sent': day(r['sent_at']) if r['sent_at'] else '', 'due': day(r['due_at']) if r['due_at'] else '',
            'late': r['state'] in ('sent', 'acknowledged', 'answered') and bool(r['due_at']) and r['due_at'] < now(), 'log': r.get('log', [])}
           for ref, r in state['requests'].items()]
    return sorted(out, key=lambda item: item['broker'].lower())


def routine(state, limit=20, send=False, read=False, password=None):
    """Everything that needs no decision from you, in one go: refresh the broker list, write the next letters,
    write reminders for brokers that are late, rebuild your pages, and send if you asked for that. Safe to run
    as often as you like and built to be put on a schedule; it never writes to the same broker twice."""
    profile = need_profile(state)
    done = {'new_brokers': 0, 'letters_written': 0, 'forms_waiting': 0, 'reminders_written': 0, 'complaints_ready': 0, 'sent': [], 'notes': []}
    try:
        done['new_brokers'] = load_brokers(state)['new']
    except Exception as problem:  # the list you already have is still good
        done['notes'].append('The broker list was not refreshed: ' + (str(problem) or type(problem).__name__)[:120])
    done['letters_written'] = len(prepare(state, limit))
    prepare_forms(state, limit)
    done['forms_waiting'] = sum(1 for r in state['requests'].values() if form_waiting(r))
    if read:
        try:
            done['notes'].append(str(len(inbox(state, password))) + ' new replies read from your mailbox.')
        except (Oops, OSError) as problem:
            done['notes'].append('Your mailbox was not read: ' + str(problem)[:200])
    chased = chase(state)
    done['reminders_written'], done['complaints_ready'] = len(chased['reminders']), len(chased['complaints'])
    done['waiting_to_send'], done['send_page'], done['forms_page'] = len(unsent(state)), write_send_page(state), write_forms_page(state)
    if send:
        if not mail_password(profile, password):
            done['notes'].append('Nothing was sent: save your app password (step 1 of the web page, or "mail"), or set FDB_SMTP_PASS, or open the send page.')
        else:
            done['sent'] = send_all(state, max(limit, 20), password)  # letters already waiting go out whatever today's limit for new ones
            done['waiting_to_send'] = len(unsent(state))
    return done


STATE_WORDS = {'id_wall': 'their only form demands ID', 'form': 'they want their form filled in', 'draft': 'letter written, not sent', 'sent': 'sent, waiting', 'acknowledged': 'they said "received"', 'answered': 'you answered their excuse',
               'refused': 'refused twice', 'bounced': 'their address is dead', 'done': 'they say deleted', 'no_record': 'they hold nothing'}


def status(state):
    counts = {}
    for request in state['requests'].values():
        counts[request['state']] = counts.get(request['state'], 0) + 1
    brokers = state['brokers']
    return {'you': (state['profile'] or {}).get('name', ''), 'brokers_known': len(brokers), 'brokers_with_email': sum(1 for b in brokers.values() if b.get('email')),
            'requests': len(state['requests']), 'by_state': {STATE_WORDS[k]: v for k, v in sorted(counts.items())},
            'overdue': sum(1 for r in state['requests'].values() if r['state'] in ('sent', 'acknowledged', 'answered') and r['due_at'] and r['due_at'] < now()),
            'note': 'A sent letter is not a deletion. "Done" means the broker said so.'}


# ---------------------------------------------------------------- MCP, so an AI can do the boring part

TOOLS = [
    ('fdb_status', 'Where things stand: who the person is, how many brokers are known, how many letters are out and what came back.', {}, []),
    ('fdb_setup', 'Save who the person is. Ask them for every value; never guess a name, email or place. place is one of: ' + ', '.join(PLACES) + '.',
     {'name': 'Full legal name', 'email': 'Their own email address; brokers reply here, and letters are sent from it', 'email2': 'Optional second email brokers may also hold; leave out if none', 'city': 'City', 'region': 'State or province', 'country': 'Country', 'place': 'Which law applies'},
     ['name', 'email', 'place']),
    ('fdb_import_brokers', 'Download California\'s public data broker registry (several hundred brokers with privacy contacts).', {}, []),
    ('fdb_add_broker', 'Add one broker by hand. Use only a privacy email address published on the broker\'s own site.', {'name': 'Broker name', 'email': 'Privacy email address', 'website': 'Website'}, ['name', 'email']),
    ('fdb_find_brokers', 'Look through the broker list by name. Use it to show the person who is on the list before any letter is written.', {'text': 'Part of a broker name; leave out to see the first 50'}, []),
    ('fdb_skip_brokers', 'Leave out every broker whose name contains the text, so it is never written to. The person decides who gets a letter. Set undo to "yes" to put them back.', {'text': 'Part of a broker name', 'undo': '"yes" to stop skipping them'}, ['text']),
    ('fdb_write_letters', 'Write deletion and opt-out letters for brokers not yet asked. Returns each letter and its draft file. Sends nothing. Each letter gives the broker the person\'s name, email address and city, and nothing else.', {'limit': 'How many (default 20)', 'match': 'Only brokers whose name contains this text'}, []),
    ('fdb_forms', 'For brokers that answered "use our form", or publish no email address: returns each broker\'s own form page and the exact values to enter. If you have a browser tool you may open the page and fill the fields while the person watches; the person completes any CAPTCHA and presses submit themselves. Enter only the values given. Never upload an identity document. Afterwards call fdb_mark_sent.', {'limit': 'How many (default 10)', 'match': 'Only brokers whose name contains this text'}, []),
    ('fdb_form_demands_id', 'Call this when a broker\'s form will not go through without a photo of the person\'s identity document. Never upload one. The request carries on by email, or the tool says where to complain.', {'ref': 'Request reference'}, ['ref']),
    ('fdb_send', 'Send the written letters through the person\'s own free mailbox. Needs FDB_SMTP_PASS set to an app password. Ask the person before sending. Without it, give them the send page from fdb_write_letters.', {'limit': 'How many (default 20)'}, []),
    ('fdb_mark_sent', 'Record that the person sent these letters themselves.', {'refs': 'Comma-separated references, or "all"'}, ['refs']),
    ('fdb_check_inbox', 'Read the brokers\' replies from the person\'s own mailbox, the way a mail app does. It only looks: the inbox is opened read-only, messages are not marked as read, '
     'mail whose subject carries one of their references is read in full, and so is mail from the domain of a broker with an open request when no other broker they wrote to uses that domain; of other mail from a broker they wrote to or with privacy words in its subject only the sender, subject and date are looked at. A reply from the broker\'s own mail domain is read as fdb_read_reply would, and any answer is written, not sent; '
     'a reply from any other address changes nothing and is listed for the person to read. Needs FDB_SMTP_PASS. Never click links in a reply and never send an identity document.', {'since': 'Search only mail from this day on, as YYYY-MM-DD (default: the day before the first letter went out)'}, []),
    ('fdb_read_reply', 'Give it a broker\'s reply text. It says what the reply means and writes the answer to send, if one is needed. Never click links in a reply and never send an identity document.', {'ref': 'Request reference, like req-1a2b3c4d. Leave out if the reply text contains it.', 'text': 'The reply text, including its subject line'}, ['text']),
    ('fdb_routine', 'Do everything that needs no decision in one call: refresh the broker list, write the next letters, write reminders for late brokers and rebuild the pages. Sends nothing. Good for a regular check-in.',
     {'limit': 'How many new letters (default 20)', 'read_inbox': '"yes" to read replies from the mailbox first, as fdb_check_inbox does (needs FDB_SMTP_PASS)'}, []),
    ('fdb_teach', 'When fdb_read_reply says "unclear" and you can see what the reply means, teach the tool so it reads the next one itself. Give the meaning and 2 to 12 plain words copied from the reply that carry it. Never include a name, number, address or link. Then read the reply again.', {'kind': 'One of: ' + ', '.join(k for k in MEANING if k != 'unclear'), 'phrase': 'A few words from the reply'}, ['kind', 'phrase']),
    ('fdb_more', 'Free official steps beyond data brokers for where the person lives: do-not-call lists, credit freezes and the like. Each was read on the official page it links to. Tell the person about them; do none of them yourself.', {}, []),
    ('fdb_apps', 'Social media, shops and big tech, with each company\'s own privacy, data download and account deletion pages. These are never written to unless the person names one: then call fdb_write_letters with match. That letter leaves the person\'s account alone. You cannot ask for an account to be deleted; only the person can.', {'text': 'Part of a company name; leave out for all'}, []),
    ('fdb_chase', 'Write reminders for brokers past their deadline, and list where to complain about the ones that refused twice.', {}, []),
]


def record_sent(state, refs):
    if refs == ['all']:
        refs, state['mail'] = [r['ref'] for r in state['requests'].values() if r['state'] == 'draft' and r.get('via') != 'form'], []
    return mark_sent(state, refs)


def call_tool(name, args):
    state = load()
    simple = {
        'fdb_status': lambda: status(state), 'fdb_import_brokers': lambda: {**load_brokers(state), 'credit': REGISTRY_CREDIT},
        'fdb_add_broker': lambda: {'added': add_broker(state, args.get('name', ''), args.get('email', ''), args.get('website', ''))},
        'fdb_find_brokers': lambda: find_brokers(state, args.get('text', '')), 'fdb_form_demands_id': lambda: form_demands_id(state, args.get('ref', '')),
        'fdb_skip_brokers': lambda: skip_brokers(state, args.get('text', ''), str(args.get('undo', '')).strip().lower() in ('yes', 'true', '1')),
        'fdb_mark_sent': lambda: {'marked_sent': record_sent(state, [r.strip() for r in str(args.get('refs', '')).split(',') if r.strip()])},
        'fdb_read_reply': lambda: read_reply(state, str(args.get('ref', '')).strip(), args.get('text', '')),
        'fdb_routine': lambda: routine(state, int(args.get('limit') or 20), read=str(args.get('read_inbox', '')).strip().lower() in ('yes', 'true', '1')), 'fdb_chase': lambda: {**chase(state), 'send_page': write_send_page(state)},
        'fdb_more': lambda: {'steps': more(state)}, 'fdb_apps': lambda: {'platforms': apps(state, args.get('text', ''))}, 'fdb_teach': lambda: teach(state, str(args.get('kind', '')).strip(), args.get('phrase', '')),
    }
    if name in simple:
        out = simple[name]()
    elif name == 'fdb_setup':
        out = dict(set_profile(state, args.get('name', ''), args.get('email', ''), args.get('city', ''), args.get('region', ''), args.get('country', ''), args.get('place', ''), args.get('email2', '')))
        if out['place'] == 'california':
            out['tell_the_person'] = DROP_TIP
    elif name == 'fdb_write_letters':
        made = prepare(state, int(args.get('limit') or 20), args.get('match', ''))
        out = {'written': len(made), 'letters': [{'ref': r['ref'], 'to': state['brokers'][r['broker']]['email'], 'broker': state['brokers'][r['broker']]['name'], 'subject': r['subject'], 'draft': r['draft']} for r in made],
               'send_page': write_send_page(state),
               'next': 'The person opens send_page in a browser and clicks one button per letter (free, no setup), then you call fdb_mark_sent. Or use fdb_send if an app password is set.'}
    elif name == 'fdb_forms':
        prepare_forms(state, int(args.get('limit') or 10), args.get('match', ''))
        profile = need_profile(state)
        out = {'forms': [{'ref': r['ref'], 'broker': state['brokers'][r['broker']]['name'], 'form_page': form_url(state['brokers'][r['broker']]),
                          'enter': {**{key: profile[key] for key in ('name', 'email', 'email2', 'city', 'region', 'country') if key in profile}, 'request_text': r['body']}}
                         for r in state['requests'].values() if form_waiting(r)],
               'page_for_the_person': write_forms_page(state)}
    elif name == 'fdb_check_inbox':
        if not mail_password(need_profile(state)):
            raise Oops('Reading the mailbox from here needs the person\'s app password (saved in step 1 of the web page, or set in FDB_SMTP_PASS), which only the person can create. Without it, ask them to paste each reply and use fdb_read_reply.')
        counts = {}
        found = inbox(state, counts=counts, since=search_start(state, args.get('since')))
        out = {'new_replies': len(found), 'replies': found, 'counts': dict(inbox_words(counts)), 'privacy_mail_not_tied_to_a_reply': counts['others']}
        if any(item['answer'] for item in found):
            out.update(send_page=write_send_page(state), next='Answers are written, not sent. Show them to the person and ask before fdb_send.')
    elif name == 'fdb_send':
        if not mail_password(need_profile(state)):
            raise Oops('Sending from here needs the person\'s app password (saved in step 1 of the web page, or set in FDB_SMTP_PASS), which only the person can create. Without it, give them the send page: ' + write_send_page(state))
        out = {'sent': send_all(state, int(args.get('limit') or 20))}
    else:
        raise Oops('Unknown tool: ' + name)
    save(state)
    return out


def mcp_reply(message):
    """Answer one MCP (JSON-RPC) message. Returns None for notifications."""
    method, ident = message.get('method'), message.get('id')
    if ident is None:
        return None
    if method == 'initialize':
        asked = (message.get('params') or {}).get('protocolVersion')
        result = {'protocolVersion': asked if asked in ('2025-06-18', '2025-03-26', '2024-11-05') else '2024-11-05', 'capabilities': {'tools': {}},
                  'serverInfo': {'name': 'fuck_data_brokers', 'version': VERSION},
                  'instructions': 'Helps one person make data brokers delete their information. Start with fdb_status. Ask the person for their details; never invent them. Ask before sending email. Never send identity documents or follow links from broker replies.'}
    elif method == 'ping':
        result = {}
    elif method == 'tools/list':
        result = {'tools': [{'name': name, 'description': text, 'inputSchema': {'type': 'object', 'properties': {k: {'type': 'string', 'description': v} for k, v in fields.items()}, 'required': required}} for name, text, fields, required in TOOLS]}
    elif method == 'tools/call':
        params = message.get('params') or {}
        try:
            result = {'content': [{'type': 'text', 'text': json.dumps(call_tool(params.get('name'), params.get('arguments') or {}), indent=1, ensure_ascii=False)}], 'isError': False}
        except Exception as problem:  # the AI gets the reason, the server stays up
            result = {'content': [{'type': 'text', 'text': ('' if isinstance(problem, Oops) else 'It failed: ') + str(problem)}], 'isError': True}
    else:
        return {'jsonrpc': '2.0', 'id': ident, 'error': {'code': -32601, 'message': 'Unknown method: ' + str(method)}}
    return {'jsonrpc': '2.0', 'id': ident, 'result': result}


def mcp_serve():
    for line in filter(None, map(str.strip, sys.stdin)):
        try:
            answer = mcp_reply(json.loads(line))
        except json.JSONDecodeError:
            answer = {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'That was not JSON.'}}
        if answer is not None:
            print(json.dumps(answer), flush=True)


# ---------------------------------------------------------------- the web page, for humans
#
# Running the tool with no command opens this in your browser. It runs on this computer only: it listens on
# 127.0.0.1, answers only to its own address (so another website cannot reach it through a renamed address),
# and only to the browser holding the random key it printed when it started. Every form carries a second key, so
# another website cannot press its buttons. Nothing about you is printed to the terminal.

STEPS = [('you', '1. You & your email'), ('brokers', '2. Brokers'), ('send', '3. Write & send'), ('forms', '4. Web forms'), ('replies', '5. Replies & follow-ups')]

WEB_STYLE = ('<style>html{background:#fff;color-scheme:light}body{background:#fff;color:#000;font:16px/1.5 system-ui,sans-serif;margin:0}'
             'header{border-bottom:2px solid #000;padding:.6rem 1rem;display:flex;flex-wrap:wrap;gap:.4rem 1.2rem;align-items:center}header b{font-size:1.1rem}'
             'header form{margin:0 0 0 auto}.stats span{margin-right:1rem;white-space:nowrap}.late{color:#a00;font-weight:700}'
             'nav{display:flex;flex-wrap:wrap;border-bottom:2px solid #000}nav a{padding:.6rem 1rem;color:#000;text-decoration:none;border-right:1px solid #000}nav a.on{background:#000;color:#fff}'
             'main{max-width:58rem;margin:1rem auto 4rem;padding:0 1rem}section{border-top:2px solid #000;padding:.8rem 0 1rem;margin-top:1rem}h2{margin:.2rem 0 .6rem}h3{margin:.8rem 0 .3rem}'
             'pre{white-space:pre-wrap;background:#f4f4f4;padding:.8rem;max-height:22rem;overflow:auto}small,.dim{font-weight:400;color:#555}'
             '.go,button{display:inline-block;margin:.2rem .3rem .2rem 0;padding:.45rem .8rem;border:2px solid #000;background:#fff;color:#000;text-decoration:none;font:inherit;cursor:pointer}'
             '.go,button.main{background:#000;color:#fff}button:disabled{opacity:.5}form.inline{display:inline}'
             'label{display:block;margin:.4rem 0}label.check{display:inline-block;margin-right:1rem}'
             'input[type=text],input[type=email],input[type=password],input[type=number],input[type=search],select,textarea{font:inherit;padding:.35rem;border:2px solid #000;width:100%;box-sizing:border-box;max-width:32rem;display:block}'
             'input[type=number]{max-width:7rem}textarea{max-width:none;min-height:14rem}.row{display:flex;flex-wrap:wrap;gap:0 1rem}.row label{flex:1 1 12rem}'
             '.flash{border:2px solid #000;padding:.6rem .8rem;margin:1rem 0}.flash.err{border-color:#a00;color:#a00}.flash pre{color:#000}'
             'table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #ccc;padding:.35rem .4rem;text-align:left;vertical-align:top}'
             '.card{border:1px solid #000;padding:.6rem .8rem;margin:.6rem 0}.card h3{margin-top:0}details summary{cursor:pointer}</style>')

UI_SCRIPT = ('<script>(function(){'
             # mail provider: blank fields take the provider's own servers, shown as placeholders
             'var p=document.getElementById("provider");if(p){var presets=JSON.parse(p.getAttribute("data-presets"));p.addEventListener("change",function(){var x=presets[p.value];'
             '["smtp_host","smtp_port","imap_host","imap_port"].forEach(function(n,i){var f=document.getElementById(n);f.value="";f.placeholder=[x.smtp[0],x.smtp[1],x.imap[0],x.imap[1]][i]});'
             'document.getElementById("provider-help").textContent=x.help;})}'
             # a pasted reply that carries its reference picks its broker by itself
             'var t=document.getElementById("reply-text"),s=document.getElementById("reply-ref");if(t&&s){t.addEventListener("input",function(){'
             'var m=t.value.toLowerCase().match(/req-[0-9a-f]{8}/g)||[];for(var i=0;i<m.length;i++){for(var j=0;j<s.options.length;j++){if(s.options[j].value===m[i]){s.selectedIndex=j;return}}}})}'
             'var g=document.getElementById("progress");if(g&&g.getAttribute("data-running")){var tick=function(){fetch("/progress",{credentials:"same-origin"}).then(function(r){return r.json()}).then(function(j){'
             'if(!j.running){location.reload();return}g.textContent="Sending: "+j.sent+" of "+j.total+" sent"+(j.last?", the last to "+j.last:"")+". "+(j.stopped?"Stopping after this one.":"You can use the rest of the page meanwhile.");setTimeout(tick,2000)},function(){setTimeout(tick,5000)})};setTimeout(tick,2000)}'
             'var h=document.getElementById("inbox-progress");if(h&&h.getAttribute("data-running")){var look=function(){fetch("/inbox-progress",{credentials:"same-origin"}).then(function(r){return r.json()}).then(function(j){'
             'if(!j.running){location.reload();return}document.getElementById("inbox-step").textContent=j.step+(j.step==="Searching your inbox"?" ("+j.searched+" of "+j.searches+" searches)":"")+"...";'
             'j.lines.forEach(function(l,i){var c=document.getElementById("inbox-n"+i);if(c){c.textContent=l[1]}});setTimeout(look,1000)},function(){setTimeout(look,3000)})};setTimeout(look,1000)}'
             'var a=document.getElementById("pick-all");if(a){a.addEventListener("change",function(){document.querySelectorAll("input[name=pick]").forEach(function(c){c.checked=a.checked})})}'
             'document.addEventListener("submit",function(e){var b=e.target.querySelector("button[type=submit]");var q=b&&b.getAttribute("data-confirm");'
             'if(q&&!window.confirm(q)){e.preventDefault();return}if(b){setTimeout(function(){b.disabled=true;b.textContent="Working..."},0)}});'
             '})();</script>')


def same(a, b):
    return hmac.compare_digest(str(a).encode('utf-8'), str(b).encode('utf-8'))


def one(form, name):
    return (form.get(name) or [''])[0]


class Web:
    """One open web page: its keys, its lock, and the messages waiting to be shown."""

    def __init__(self):
        self.port, self.token, self.csrf = 0, secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        self.lock, self.flash, self.memory, self.last_unclear = threading.Lock(), [], {}, None
        self.job = None  # the emails being sent in the background, and how far it got
        self.reading = None  # the last look through the inbox, and what it found

    def start_sending(self, profile, items, password):
        """Send in the background, so the page stays usable and shows how far it got."""
        if self.job and self.job['running']:
            raise Oops('Already sending. Wait for it to finish, or press Stop.')
        self.job = {'running': True, 'total': len(items), 'sent': 0, 'skipped': 0, 'error': '', 'stop': False, 'started': now(), 'last': ''}
        threading.Thread(target=self.send_job, args=(dict(profile), items, password), daemon=True).start()

    def send_job(self, profile, items, password):
        job = self.job

        def waiting(item):  # it may have been marked sent by hand, or thrown away, since sending started
            return any(item_key(i) == item_key(item) for i in unsent(load()))

        try:
            with smtp_open(profile) as server:
                server.login(login_of(profile), password)
                for number, item in enumerate(items):
                    if job['stop']:
                        break
                    with self.lock:
                        still = waiting(item)
                    if not still:
                        job['skipped'] += 1
                        continue
                    if job['sent']:
                        time.sleep(2)  # no need to look like the spammers we are writing to
                    server.send_message(make_email(profile, item['to'], item['subject'], item['body']))
                    with self.lock:  # recorded the moment the server accepts it, on the newest copy, so nothing is sent twice or lost
                        state = load()
                        if any(item_key(i) == item_key(item) for i in unsent(state)):
                            record_one(state, item)
                            save(state)
                    job['sent'], job['last'] = job['sent'] + 1, item['broker']
        except (OSError, smtplib.SMTPException) as problem:
            job['error'] = explain(problem)
        except Exception as problem:
            job['error'] = 'It stopped: ' + (str(problem) or type(problem).__name__)[:200]
        finally:
            job['running'] = False

    def start_reading(self, password, since=None):
        """Look through the inbox in the background, so the page can count along."""
        if self.reading and self.reading['running']:
            raise Oops('Already reading your inbox. Wait for it to finish.')
        self.reading = dict(inbox_counts(), running=True, error='', replies=[], started=now())
        threading.Thread(target=self.read_job, args=(password, since), daemon=True).start()

    def read_job(self, password, since=None):
        job = self.reading
        try:
            with self.lock:
                snapshot = load()
            found = look_in_inbox(snapshot, password, counts=job, since=since)  # the slow part, without holding the page up
            job['step'] = 'Acting on the replies'
            with self.lock:  # acted on the newest copy, so nothing done meanwhile is lost
                state = load()
                replies = take_replies(state, found, job)
                save(state)
            job['replies'], job['step'] = [reply_note(r) for r in replies], 'Done'
        except Oops as problem:
            job['error'] = str(problem)
        except (OSError, imaplib.IMAP4.error) as problem:
            job['error'] = explain(problem)
        except Exception as problem:
            job['error'] = 'It stopped: ' + (str(problem) or type(problem).__name__)[:200]
        finally:
            job['running'] = False

    def reading_progress(self):
        job = self.reading or {}
        return dict({k: v for k, v in job.items() if k not in ('replies', 'others')}, lines=inbox_words(dict(inbox_counts(), **job)))

    def progress(self):
        job = self.job or {}
        return {'running': job.get('running', False), 'total': job.get('total', 0), 'sent': job.get('sent', 0), 'skipped': job.get('skipped', 0),
                'error': job.get('error', ''), 'stopped': job.get('stop', False), 'last': job.get('last', '')}

    def password(self, profile):
        """Saved in the Keychain or FDB_SMTP_PASS, or, where there is no Keychain, typed into this page since it started."""
        return mail_password(profile) or self.memory.get(login_of(profile), '')

    def post(self, action, inner, cls='inline', attrs=''):
        return ('<form method="post" action="/do/' + action + '" class="' + cls + '"' + attrs + '><input type="hidden" name="csrf" value="' + self.csrf + '">' + inner + '</form>')

    def button(self, action, label, hidden=None, main=False, confirm=''):
        fields = ''.join('<input type="hidden" name="' + html.escape(k) + '" value="' + html.escape(str(v)) + '">' for k, v in (hidden or {}).items())
        return self.post(action, fields + '<button type="submit"' + (' class="main"' if main else '') + (' data-confirm="' + html.escape(confirm) + '"' if confirm else '') + '>' + html.escape(label) + '</button>')

    # -- the requests

    def handle(self, req, method):
        try:
            url = urllib.parse.urlsplit(req.path)
            hosts = ('127.0.0.1:' + str(self.port), 'localhost:' + str(self.port))
            if req.headers.get('Host', '') not in hosts:
                return self.answer(req, 403, 'This page answers only on this computer, at http://127.0.0.1:' + str(self.port) + '/')
            if method == 'GET' and url.path == '/favicon.ico':
                return self.answer(req, 404, '')
            query = urllib.parse.parse_qs(url.query)
            if method == 'GET' and url.path == '/' and same(one(query, 't'), self.token):
                return self.redirect(req, '/', cookie=True)
            if not same(self.cookie(req), self.token):
                return self.answer(req, 403, 'Open the address the tool printed when it started. It carries the key to this page, so nobody else can open it.')
            if method == 'POST':
                origin = req.headers.get('Origin')
                length = int(req.headers.get('Content-Length') or 0)
                if origin and origin not in ['http://' + host for host in hosts] or length > 4 * 1024 * 1024:
                    return self.answer(req, 403, 'Refused: that did not come from this page.')
                form = urllib.parse.parse_qs(req.rfile.read(length).decode('utf-8', 'replace'), keep_blank_values=True)
                action = url.path[len('/do/'):] if url.path.startswith('/do/') else ''
                if not same(one(form, 'csrf'), self.csrf):
                    return self.answer(req, 403, 'Refused: that did not come from this page. Reload it and try again.')
                if action not in WEB_ACTIONS:
                    return self.answer(req, 404, 'No such button.')
                return self.redirect(req, self.act(action, form))
            if url.path == '/progress':
                return self.answer(req, 200, json.dumps(self.progress()), kind='application/json')
            if url.path == '/inbox-progress':
                return self.answer(req, 200, json.dumps(self.reading_progress()), kind='application/json')
            step = url.path.strip('/')
            with self.lock:
                state = load()
                if not step:
                    return self.redirect(req, '/' + ('you' if not state.get('profile') else 'brokers' if not state['brokers'] else 'send'))
                if step not in dict(STEPS):
                    return self.answer(req, 404, 'No such page.')
                body = self.render(step, state, query)
            return self.answer(req, 200, body, page=True)
        except Exception as problem:  # the page says what broke; the server stays up
            try:
                return self.answer(req, 500, 'Something broke: ' + (str(problem) or type(problem).__name__)[:300])
            except OSError:
                return None

    def cookie(self, req):
        for part in req.headers.get('Cookie', '').split(';'):
            name, _, value = part.strip().partition('=')
            if name == 'fdb_' + str(self.port):
                return value
        return ''

    def headers(self, req):
        req.send_header('Cache-Control', 'no-store')
        req.send_header('Referrer-Policy', 'same-origin')  # 'no-referrer' makes browsers send "Origin: null" with every button press; links out carry rel=noreferrer
        req.send_header('X-Frame-Options', 'DENY')
        req.send_header('X-Content-Type-Options', 'nosniff')
        req.send_header('Content-Security-Policy', "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")

    def answer(self, req, code, text, page=False, kind=''):
        data = (text if page else text + '\n').encode('utf-8')
        req.send_response(code)
        req.send_header('Content-Type', (kind or ('text/html' if page else 'text/plain')) + '; charset=utf-8')
        req.send_header('Content-Length', str(len(data)))
        self.headers(req)
        req.end_headers()
        req.wfile.write(data)

    def redirect(self, req, where, cookie=False):
        req.send_response(303)
        req.send_header('Location', where)
        if cookie:
            req.send_header('Set-Cookie', 'fdb_' + str(self.port) + '=' + self.token + '; Path=/; HttpOnly; SameSite=Strict')
        req.send_header('Content-Length', '0')
        self.headers(req)
        req.end_headers()

    def say(self, text, extra='', bad=False):
        self.flash.append((bad, text, extra))

    def act(self, action, form):
        step, run = WEB_ACTIONS[action]
        back = one(form, 'back') if one(form, 'back') in dict(STEPS) else step
        with self.lock:
            state = load()
            try:
                said = run(self, state, form)
                if said:
                    self.say(*said) if isinstance(said, tuple) else self.say(said)
            except Oops as problem:
                self.say(str(problem), bad=True)
            except (OSError, smtplib.SMTPException, imaplib.IMAP4.error) as problem:
                self.say(explain(problem), bad=True)
            save(state)
        query = one(form, 'q')
        return '/' + back + ('?q=' + urllib.parse.quote(query) if query and back == 'brokers' else '')

    # -- the pages

    def render(self, step, state, query):
        e, profile = html.escape, state.get('profile')
        flash, self.flash = self.flash, []
        stats = ''
        if profile:
            counts = {}
            for r in state['requests'].values():
                counts[r['state']] = counts.get(r['state'], 0) + 1
            late = status(state)['overdue']
            stats = ('<span>' + str(len(state['brokers'])) + ' brokers</span><span>' + str(len(unsent(state))) + ' to send</span>'
                     '<span>' + str(sum(1 for r in state['requests'].values() if form_waiting(r))) + ' forms to fill</span>'
                     '<span>' + str(sum(counts.get(k, 0) for k in ('sent', 'acknowledged', 'answered'))) + ' waiting on them</span>'
                     + ('<span class="late">' + str(late) + ' late</span>' if late else '') +
                     '<span>' + str(counts.get('done', 0) + counts.get('no_record', 0)) + ' done</span>')
        top = ('<header><b>f*ck_data_brokers</b><span class="stats">' + stats + '</span>'
               + (self.button('routine', 'Do the routine', {'back': step}) if profile else '') + '</header>'
               '<nav>' + ''.join('<a href="/' + key + '"' + (' class="on"' if key == step else '') + '>' + e(label) + '</a>' for key, label in STEPS) + '</nav>')
        notes = ''.join('<div class="flash' + (' err' if bad else '') + '">' + e(text).replace('\n', '<br>') + extra + '</div>' for bad, text, extra in flash)
        if not profile and step != 'you':
            body = '<section><h2>First, who are we deleting?</h2><p><a class="go" href="/you">Go to step 1</a></p></section>'
        else:
            body = getattr(self, 'view_' + step)(state, query)
        return ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                '<title>' + e(dict(STEPS)[step]) + ' - f*ck_data_brokers</title>' + WEB_STYLE + top + '<main>' + notes + body + '</main>' + COPY_SCRIPT + WINDOW_SCRIPT + UI_SCRIPT + '</html>')

    def view_you(self, state, query):
        e, profile = html.escape, state.get('profile') or {}
        places = ''.join('<option value="' + key + '"' + (' selected' if key == profile.get('place') else '') + '>' + e(label) + '</option>' for key, (label, _) in PLACES.items())
        out = ('<section><h2>Who are we deleting?</h2><p class="dim">This stays on your computer. Brokers get your name, your email and your city. No street address, no birthday, no ID.</p>'
               + self.post('profile', '<div class="row"><label>Full legal name<input type="text" name="name" required value="' + e(profile.get('name', '')) + '"></label>'
                           '<label>Your email address <small>(brokers reply here; letters are sent from it)</small><input type="email" name="email" required value="' + e(profile.get('email', '')) + '"></label></div>'
                           '<label>Another email brokers may have <small>(optional)</small><input type="email" name="email2" value="' + e(profile.get('email2', '')) + '"></label>'
                           '<div class="row"><label>City<input type="text" name="city" value="' + e(profile.get('city', '')) + '"></label><label>State or province<input type="text" name="region" value="' + e(profile.get('region', '')) + '"></label>'
                           '<label>Country<input type="text" name="country" value="' + e(profile.get('country', '')) + '"></label></div>'
                           '<label>Where you live <small>(it decides which law your letters quote)</small><select name="place">' + places + '</select></label>'
                           '<button type="submit" class="main">Save</button>', cls='') + '</section>')
        if profile.get('place') == 'california':
            out += '<div class="flash">' + e(DROP_TIP) + '</div>'
        if not profile:
            return out
        mail, provider = mail_of(profile), provider_of(profile)
        preset = MAIL_PROVIDERS[provider]
        presets = json.dumps({key: {'smtp': p['smtp'], 'imap': p['imap'], 'help': p['help']} for key, p in MAIL_PROVIDERS.items()})
        options = ''.join('<option value="' + key + '"' + (' selected' if key == provider else '') + '>' + e(p['label']) + '</option>' for key, p in MAIL_PROVIDERS.items())

        def server(name, label, value, default):  # blank means the provider's own setting, shown greyed out
            return '<label>' + label + '<input type="text" id="' + name + '" name="' + name + '" placeholder="' + e(str(default)) + '" value="' + e('' if str(value) == str(default) else str(value)) + '"></label>'

        user = login_of(profile)
        saved = bool(self.password(profile))
        where = ('your macOS Keychain' if keychain_get(user) else 'the FDB_SMTP_PASS setting' if os.environ.get('FDB_SMTP_PASS') else 'this page\'s memory until you stop it') if saved else ''
        out += ('<section><h2>Your email account</h2><p class="dim">Only needed to send from here and read replies from here. Without it, every letter still has a button that opens it in your mail app.</p>'
                + self.post('mail', '<label>Provider<select name="provider" id="provider" data-presets="' + e(presets) + '">' + options + '</select></label>'
                            '<p class="dim" id="provider-help">' + e(preset['help']) + '</p>'
                            '<label>Sign in as <small>(usually your email address)</small><input type="text" name="user" value="' + e(user) + '"></label>'
                            '<div class="row">' + server('smtp_host', 'Sending server', mail.get('smtp_host', ''), preset['smtp'][0]) + server('smtp_port', 'Port', mail.get('smtp_port', ''), preset['smtp'][1]) + '</div>'
                            '<div class="row">' + server('imap_host', 'Reading server', mail.get('imap_host', ''), preset['imap'][0]) + server('imap_port', 'Port', mail.get('imap_port', ''), preset['imap'][1]) + '</div>'
                            + ('' if saved else '<p class="flash err">No app password is saved, so sending and reading replies from here are off.</p>') +
                            '<label>App password <small>(' + ('saved in ' + e(where) + '; leave blank to keep it' if saved else 'not your normal password: make one in your account\'s security settings') + ')</small>'
                            '<input type="password" name="password" autocomplete="new-password"></label>'
                            '<p class="dim">' + ('Saved in your macOS Keychain, never in this tool\'s files.' if keychain_ready() else 'There is no Keychain here, so it is kept in this page\'s memory until you stop it.') + '</p>'
                            '<button type="submit" class="main">Save</button>', cls='')
                + '<p>' + (self.button('test', 'Test connection') + (self.button('forget', 'Forget the password', confirm='Remove the saved app password?') if saved else '') if smtp_host(profile) else '') + '</p></section>')
        steps = more(state)
        if steps:
            out += '<section><h2>More you can do for free</h2>' + ''.join('<p>' + e(text) + '</p>' for text in steps) + '</section>'
        return out

    def view_brokers(self, state, query):
        e, q = html.escape, one(query, 'q')
        found = find_brokers(state, q, limit=100)
        rows = ''
        for b in found['brokers']:
            if b['key'].startswith('app-'):
                continue
            act = (self.button('skip', 'Unskip', {'key': b['key'], 'undo': '1', 'q': q}) if b['status'] == 'skipped by you' else
                   self.button('skip', 'Skip', {'key': b['key'], 'q': q}) + (self.button('one', 'Write to it', {'key': b['key']}) if b['status'] == 'not asked yet' else ''))
            rows += ('<tr><td>' + e(b['name']) + '<br><small>' + e(b['from']) + '</small></td><td>' + (e(b['email']) or '<small>no email: form only</small>') + '</td><td>' + e(b['status']) + '</td><td>' + act + '</td></tr>')
        out = ('<section><h2>The broker list</h2><p>' + str(len(state['brokers'])) + ' companies known. ' + e(REGISTRY_CREDIT) + '</p>'
               + self.button('refresh', 'Refresh the list from the registries', main=True) + '</section>'
               '<section><h2>Look through it</h2><p class="dim">Skip any you do not want written to: a skipped broker never gets a letter. Leave the box empty to see the first ones.</p>'
               '<form method="get" action="/brokers"><input type="search" name="q" value="' + e(q) + '" placeholder="part of a name"><button type="submit">Search</button></form>'
               + ('<p>' + str(found['matching']) + ' match' + (', showing the first 100' if found['matching'] > 100 else '') + '.</p><table>' + rows + '</table>' if found['brokers'] else '<p>Nothing matches.</p>') + '</section>')
        apps_ = [(key, b) for key, b in sorted(state['brokers'].items(), key=lambda item: item[1]['name'].lower()) if key.startswith('app-')]
        if apps_:
            asked = {r['broker'] for r in state['requests'].values()}
            cards = ''
            for key, b in apps_:
                links = ' '.join('<a href="' + e(url) + '" target="_blank" rel="noopener noreferrer">' + label + '</a>' for label, url in (('privacy page', form_url(b)), ('download your data', b.get('export_url', '')), ('close your account yourself', b.get('delete_url', ''))) if url)
                write = ('<small>already asked</small>' if key in asked else self.post('one', '<input type="hidden" name="key" value="' + e(key) + '"><label class="check"><input type="checkbox" name="everything" value="1"> everything, my account included</label>'
                                                                                   '<button type="submit" data-confirm="Write to ' + e(b['name']) + '? With everything ticked it asks them to close your account; download your data first.">Write to it</button>') if b.get('email') else '<small>no privacy email: use their page</small>')
                cards += '<tr><td>' + e(b['name']) + '<br><small>' + links + '</small></td><td>' + write + '</td></tr>'
            out += ('<section><h2>Social media, shops and big tech</h2><p class="dim">These are never written to unless you pick one here. The letter leaves your account alone unless you tick "everything".</p><table>' + cards + '</table></section>')
        out += ('<section><h2>Add a broker by hand</h2>' + self.post('add', '<div class="row"><label>Name<input type="text" name="name" required></label><label>Privacy email address<input type="email" name="email" required></label>'
                                                                     '<label>Website<input type="text" name="website"></label></div><button type="submit">Add</button>', cls='') + '<p class="dim">Use only a privacy address published on the broker\'s own site.</p></section>')
        return out

    def view_send(self, state, query):
        e, profile = html.escape, state['profile']
        items = unsent(state)
        job, out = self.progress(), ''
        if self.job:
            out += ('<div class="flash" id="progress" data-running="' + ('1' if job['running'] else '') + '">' + e(progress_words(job)) + '</div>'
                    + (self.button('stopsend', 'Stop sending') if job['running'] else ''))
        out += ('<section><h2>Write the letters</h2><p class="dim">For brokers not asked yet. Each letter gives the broker your name, your email address' + ('es' if profile.get('email2') else '') + ' and your city. Nothing is sent yet.</p>'
               + self.post('write', '<div class="row"><label>How many<input type="number" name="limit" min="1" max="500" value="20"></label><label>Only brokers whose name contains <small>(optional)</small><input type="text" name="match"></label></div>'
                           '<button type="submit" class="main">Write letters</button>', cls='') + '</section>')
        out += '<section><h2>Outbox: ' + str(len(items)) + ' to send</h2>'
        if not items:
            return out + '<p>Nothing waiting. Write some letters above; answers, reminders and final notices land here too.</p></section>'
        has_server, has_password = bool(smtp_host(profile)), bool(self.password(profile))
        if not has_server:
            out += '<div class="flash err">Sending from here is off: no email account is set up. Pick your provider in <a href="/you">step 1</a>, or send each one from your mail app below.</div>'
        elif not has_password:
            out += ('<div class="flash err">Sending from here needs the app password for ' + e(login_of(profile)) + ', and none is saved. Type it in below'
                    + (' (it goes in your macOS Keychain)' if keychain_ready() else '') + ', or send each one from your mail app.</div>')
        out += ('<p>Send them from here, or one at a time from your mail app and then press "I sent this". Either way the clock starts and nothing is sent twice.</p>'
                + self.post('send', '<label class="check"><input type="checkbox" id="pick-all" checked> all</label>'
                            + ('<label>App password for ' + e(login_of(profile)) + '<input type="password" name="password" autocomplete="current-password" required></label>' if has_server and not has_password else '')
                            + 
                            '<label>At most this many now<input type="number" name="limit" min="1" max="2000" value="' + str(min(len(items), SEND_BATCH)) + '"></label>'
                            '<p class="dim">Mail providers cap how much one account sends a day (Gmail about 500, iCloud about 1,000) and may lock an account that sends a burst. '
                            + str(SEND_BATCH) + ' a day is a safe pace; run it again tomorrow for the next ones. It sends one every 2 seconds, in the background: you can use the rest of the page meanwhile.</p>'
                            + ('<p class="flash">Sending is under way above. Wait for it to finish, or stop it.</p>' if job['running'] else
                               '<button type="submit" class="main">Send the ticked ones from ' + e(profile['email']) + '</button>'), cls='', attrs=' id="sendform"'))
        for item in items:
            link, paste = mail_link(item['to'], item['subject'], item['body'])
            kind = '' if item['label'] == 'request' else ' <small>' + e(item['label'].replace('-', ' ').replace('_', ' ')) + '</small>'
            out += ('<div class="card"><h3><label class="check"><input type="checkbox" name="pick" value="' + e(item_key(item)) + '" form="sendform" checked> ' + e(item['broker']) + '</label>' + kind + ' <small>' + e(item['ref']) + '</small></h3>'
                    '<p>To <b>' + e(item['to']) + '</b>: ' + e(item['subject']) + '</p>'
                    '<details><summary>Read it, or send it yourself</summary><p><a class="go" href="' + e(link) + '">Open in my mail app</a> <a class="go" href="' + e(gmail_link(item['to'], item['subject'], item['body'])) + '" target="_blank" rel="noopener noreferrer">Open in Gmail</a></p>'
                    + ('<p><strong>This letter is too long for some mail apps to open in one go.</strong> If it opens empty, press Copy letter and paste it in.</p>' if paste else '')
                    + '<p><button type="button" data-copy="' + e(item['to']) + '">Copy address</button><button type="button" data-copy="' + e(item['subject']) + '">Copy subject</button><button type="button" data-copy="' + e(item['body']) + '">Copy letter</button></p>'
                    '<pre>' + e(item['body']) + '</pre></details>' + self.button('sent', 'I sent this', {'key': item_key(item)}) + '</div>')
        return out + '</section>'

    def view_forms(self, state, query):
        e, profile = html.escape, state['profile']
        waiting = [r for r in state['requests'].values() if form_waiting(r)]
        out = ('<section><h2>Brokers that only take a web form</h2><p class="dim">You fill these in yourself: you press submit and you do the CAPTCHA. Give them only what is on this page. '
               'Each form opens in a window of its own, so this page stays where it is.</p>'
               + self.post('forms', '<label>How many more<input type="number" name="limit" min="1" max="200" value="10"></label><button type="submit" class="main">Find form-only brokers</button>', cls='') + '</section>')
        if not waiting:
            return out + '<section><p>No forms waiting.</p></section>'
        copy = ('<button type="button" data-copy="' + e(profile['name']) + '">Copy name</button><button type="button" data-copy="' + e(profile['email']) + '">Copy email</button>'
                + ('<button type="button" data-copy="' + e(profile['email2']) + '">Copy other email</button>' if profile.get('email2') else '')
                + ('<button type="button" data-copy="' + e(where(profile)) + '">Copy city</button>' if where(profile) else ''))
        out += '<section><h2>' + str(len(waiting)) + ' forms to fill in</h2>'
        for request in waiting:
            broker = state['brokers'][request['broker']]
            out += ('<div class="card"><h3>' + e(broker['name']) + ' <small>' + e(request['ref']) + '</small></h3><p>' + form_link(broker, request['ref']) + '</p>'
                    '<p>Pick "delete" and "do not sell or share", then paste: ' + copy + '<button type="button" data-copy="' + e(request['body']) + '">Copy request text</button></p>'
                    '<details><summary>The request text</summary><pre>' + e(request['body']) + '</pre></details>'
                    + self.button('submitted', 'I submitted it', {'ref': request['ref']}, main=True)
                    + self.button('noid', 'It demands my ID', {'ref': request['ref']}, confirm='Close their form without sending ID? The request carries on without it.') + '</div>')
        return out + '</section>'

    def view_replies(self, state, query):
        e, profile = html.escape, state['profile']
        choices = awaiting_reply(state)
        out = '<section><h2>Check my inbox</h2>'
        try:
            reading = imap_host(profile)
        except Oops:
            reading = ''
        first = first_sent(state)
        start = day_words(first - DAY) if first else ''
        ask = self.post('inbox', '<label>Search mail that came on or after<input type="date" name="since" value="' + start + '" max="' + day_words(now()) + '"' + ('' if start else ' required') + '></label>'
                        '<button type="submit" class="main">Read their replies from ' + e(login_of(profile)) + '</button>', cls='')
        out += ((ask + '<p class="dim">' + ('Your first letter went out on ' + day_words(first) + ', so that is where it starts. A later day makes it quicker; a reply that came before it is not seen.' if first
                                            else 'No letter has a send date yet, so pick the day to start from.') + '</p><p class="dim">It only looks: the inbox is opened read-only. Mail carrying one of your references, or coming from the domain of a broker whose request is open, is read in full; for other privacy mail it looks only at the sender, subject and date. Replies from anyone but the broker change nothing.</p>')
                if reading and self.password(profile) else '<p>Set up your email account in <a href="/you">step 1</a> to read replies from here, or paste them below.</p>')
        job = self.reading
        if job:
            e_ = e(job['error']) if job['error'] else ''
            head = ('<p id="inbox-step"><b>' + e(job['step']) + '...</b> You can use the rest of the page meanwhile.</p>' if job['running']
                    else '<p style="color:#a00"><b>It stopped:</b> ' + e_ + '</p>' if e_ else '<p><b>Last look:</b> ' + time.strftime('%Y-%m-%d %H:%M', time.localtime(job['started'])) + '</p>')
            out += ('<div class="flash" id="inbox-progress" data-running="' + ('1' if job['running'] else '') + '">' + head + '<table>'
                    + ''.join('<tr><td>' + e(label) + '</td><td id="inbox-n' + str(i) + '">' + str(n) + '</td></tr>' for i, (label, n) in enumerate(inbox_words(job))) + '</table>')
            if not job['running']:
                out += ''.join('<h3>' + e(text) + '</h3>' + extra for text, extra in job['replies'])
                if job['others']:
                    out += ('<h3>Privacy mail it could not tie to a reply</h3><p class="dim">Nothing was changed for these. Open them in your mail app; if one is a broker\'s answer, paste it below.</p><table><tr><th>From</th><th>Subject</th><th>Date</th><th>Looks like</th></tr>'
                            + ''.join('<tr><td>' + e(o['from']) + '</td><td>' + e(o['subject']) + '</td><td><small>' + e(o['date']) + '</small></td><td>'
                                      + (e(o['broker']) + (' <small>' + e(o['ref']) + '</small>' if o['ref'] else '') + ('<br><small>Not acted on: ' + e(o['why']) + '.</small>' if o.get('why') else '') if o['broker'] else '<small>no broker you wrote to</small>') + '</td></tr>' for o in job['others']) + '</table>')
            out += '</div>'
        out += '</section>'
        if choices:
            groups = ''
            for label, open_ in (('Waiting for an answer', True), ('Finished', False)):
                opts = ''.join('<option value="' + e(c['ref']) + '">' + e(c['broker'] + ' - sent ' + c['sent'] + ' - ' + c['state']) + '</option>' for c in choices if c['open'] == open_)
                groups += '<optgroup label="' + label + '">' + opts + '</optgroup>' if opts else ''
            out += ('<section><h2>A broker answered</h2>' + self.post('reply', '<label>Who wrote back<select name="ref" id="reply-ref"><option value="">Find it from the pasted text</option>' + groups + '</select></label>'
                                                                      '<label>Paste their email, subject line included<textarea name="text" id="reply-text" required></textarea></label><button type="submit" class="main">What does it mean?</button>', cls='')
                    + '<p class="dim">Never click their links from here and never send an ID. Any answer it writes goes to your outbox in step 3.</p></section>')
        else:
            out += '<section><h2>A broker answered</h2><p>No letter has been sent yet, so nobody can have answered.</p></section>'
        found = complaints(state)
        out += ('<section><h2>Chase the quiet ones</h2>' + self.button('chase', 'Write reminders for the late ones') + '<p class="dim">Reminders go to your outbox. A broker gets one reminder; after that, the regulator.</p>'
                + ''.join('<div class="card"><h3>' + e(c['broker']) + ' <small>' + e(c['ref']) + '</small></h3><p>' + e(c['why']).capitalize() + '. Complain to ' + e(c['regulator']) + '.</p><p>' + e(c['how']) + '</p><p><b>Include:</b> ' + e(c['include']) + '</p></div>' for c in found) + '</section>')
        rows = ''.join('<tr><td>' + e(r['broker']) + '</td><td><small>' + e(r['ref']) + '</small></td><td' + (' class="late"' if r['late'] else '') + '>' + e(r['words']) + ('; late' if r['late'] else '') + '</td><td>' + e(r['sent']) + '</td><td>' + e(r['due']) + '</td>'
                       '<td><details><summary>' + str(len(r['log'])) + '</summary>' + '<br>'.join(e(line) for line in r['log']) + '</details></td></tr>' for r in requests_table(state))
        out += ('<section><h2>Every request</h2>' + ('<table><tr><th>Broker</th><th>Ref</th><th>Where it stands</th><th>Sent</th><th>Due</th><th>History</th></tr>' + rows + '</table>' if rows else '<p>None yet.</p>')
                + '<p class="dim">A sent letter is not a deletion. "Done" means the broker said so.</p></section>')
        return out


def web_profile(web, state, form):
    profile = set_profile(state, one(form, 'name'), one(form, 'email'), one(form, 'city'), one(form, 'region'), one(form, 'country'), one(form, 'place'), one(form, 'email2'))
    return 'Saved.' + ('' if state['brokers'] else ' Next: get the broker list in step 2.') + ('\nLetters will list both email addresses.' if 'email2' in profile else '')


def keep_password(web, user, typed):
    """Save a typed app password: in the Keychain where there is one, otherwise in this page's memory. Says where."""
    if keychain_set(user, typed):
        web.memory.pop(user, None)
        return ' The app password is in your macOS Keychain.'
    web.memory[user] = typed
    return ' The app password is kept in this page\'s memory until you stop it' + (': the Keychain refused it.' if keychain_ready() else '.')


def web_mail(web, state, form):
    mail = set_mail(state, one(form, 'provider'), one(form, 'user'), one(form, 'smtp_host'), one(form, 'smtp_port'), one(form, 'imap_host'), one(form, 'imap_port'))
    typed, said = one(form, 'password').strip(), 'Saved: sending through ' + mail['smtp_host'] + ' as ' + mail['user'] + '.'
    if typed:
        said += keep_password(web, mail['user'], typed)
    return said + ' Press Test connection to check it.'


def web_forget(web, state, form):
    user = login_of(need_profile(state))
    keychain_forget(user)
    web.memory.pop(user, None)
    return 'The saved app password for ' + user + ' is gone.'


def web_test(web, state, form):
    profile = need_profile(state)
    out = check_mail(profile, web.password(profile) or None)
    return '\n'.join(out.values()), '', any('does not work' in line for line in out.values())


def web_refresh(web, state, form):
    got = load_brokers(state)
    return 'Got ' + str(got['in_registry']) + ' brokers from ' + got['from'] + ': ' + str(got['new']) + ' new, ' + str(got['with_email']) + ' with an email address. Next: write the letters in step 3.'


def web_skip(web, state, form):
    undo = one(form, 'undo') == '1'
    names = skip_keys(state, [one(form, 'key')], undo)['brokers']
    return ('No longer skipping ' if undo else 'Skipping ') + ', '.join(names) + '.'


def web_add(web, state, form):
    add_broker(state, one(form, 'name'), one(form, 'email'), one(form, 'website'))
    return 'Added ' + ' '.join(one(form, 'name').split()) + '.'


def web_letters(made, state):
    if not made:
        return 'No new letters to write: everyone matching has been asked, or the broker list is empty (step 2).'
    names = ', '.join(state['brokers'][r['broker']]['name'] for r in made[:6]) + (' and ' + str(len(made) - 6) + ' more' if len(made) > 6 else '')
    return 'Wrote ' + str(len(made)) + ' letter' + 's' * (len(made) != 1) + ': ' + names.rstrip('.') + '. They are in the outbox below.'


def web_write(web, state, form):
    return web_letters(prepare(state, port_number(one(form, 'limit'), 20), one(form, 'match')), state)


def web_one(web, state, form):
    key = one(form, 'key')
    if key not in state['brokers']:
        raise Oops('That broker is not on the list.')
    made = prepare(state, 1, keys={key}, everything=one(form, 'everything') == '1')
    if not made and form_url(state['brokers'][key]) and not state['brokers'][key].get('email'):
        prepare_forms(state, 1, keys={key})
        return 'It publishes no email address, so it is on your forms page (step 4).'
    return web_letters(made, state)


SEND_BATCH = 100


def progress_words(job):
    if job['running']:
        return ('Sending: ' + str(job['sent']) + ' of ' + str(job['total']) + ' sent' + (', the last to ' + job['last'] if job['last'] else '') + '. '
                + ('Stopping after this one.' if job['stopped'] else 'You can use the rest of the page meanwhile.'))
    words = 'Sent ' + str(job['sent']) + ' of ' + str(job['total']) + '.' + (' ' + str(job['skipped']) + ' were already sent by hand, so were left alone.' if job['skipped'] else '')
    if job['error']:
        return words + ' Then it stopped: ' + job['error'] + ' Everything sent is recorded; send again for the rest and nothing goes twice.'
    return words + (' You stopped it.' if job['stopped'] else ' The clock is running. They hate that.')


def web_send(web, state, form):
    profile = need_profile(state)
    picked = set(form.get('pick') or [])
    if not picked:
        raise Oops('Tick at least one email to send.')
    if not smtp_host(profile):
        raise Oops('No email account is set up. Pick your provider in step 1.')
    typed, said = one(form, 'password').strip(), ''
    password = typed or web.password(profile)
    if not password:
        raise Oops('Type the app password for ' + login_of(profile) + ' first.')
    items = [i for i in unsent(state) if item_key(i) in picked]
    items = ([i for i in items if i['label'] != 'request'] + [i for i in items if i['label'] == 'request'])[:port_number(one(form, 'limit'), SEND_BATCH)]  # follow-ups first, as send_all does
    if not items:
        raise Oops('Those are no longer waiting to be sent.')
    with smtp_open(profile) as server:  # a wrong password is said now, not half a minute later in a box
        server.login(login_of(profile), password)
    if typed:  # kept only once the mail server has taken it
        said = keep_password(web, login_of(profile), typed).strip()
    web.start_sending(profile, items, password)
    return said


def web_stopsend(web, state, form):
    if web.job and web.job['running']:
        web.job['stop'] = True
    return ''


def web_sent(web, state, form):
    return 'Recorded as sent: ' + sent_one(state, one(form, 'key')) + '. The clock is running.'


def web_forms(web, state, form):
    made = prepare_forms(state, port_number(one(form, 'limit'), 10))
    return str(len(made)) + ' more form-only brokers found.' if made else 'No more form-only brokers to add.'


def web_submitted(web, state, form):
    done = mark_sent(state, [one(form, 'ref')])
    return 'Recorded. They have until ' + day(state['requests'][done[0]]['due_at']) + '.' if done else 'That one was already recorded.'


def reply_note(result):
    """What a reply means, and the answer written for it."""
    e = html.escape
    extra = ('<p>Your answer is written and waiting in the <a href="/send">outbox</a>:</p><pre>' + e(result['answer']['body']) + '</pre>') if result.get('answer') else ''
    if result.get('form'):
        extra += '<p>Their form is on the <a href="/forms">forms page</a>.</p>'
    return result['broker'] + ': ' + result['meaning'].split(' Then teach me')[0], extra


def web_noid(web, state, form):
    return reply_note(form_demands_id(state, one(form, 'ref')))


def web_inbox(web, state, form):
    profile = need_profile(state)
    imap_host(profile)  # says so now, if the server is unknown
    web.start_reading(web.password(profile) or None, search_start(state, one(form, 'since')))


def teach_form(web):
    kinds = ''.join('<option value="' + kind + '">' + kind.replace('_', ' ') + ': ' + html.escape(MEANING[kind].split('.')[0]) + '</option>' for kind in MEANING if kind != 'unclear')
    return ('<p>Teach it, so it reads the next one by itself: copy 2 to 12 plain words from their reply that carry the meaning. No names, numbers, addresses or links.</p>'
            + web.post('teach', '<label>It meant<select name="kind">' + kinds + '</select></label><label>Words from the reply<input type="text" name="phrase" required></label><button type="submit">Teach it and read the reply again</button>', cls=''))


def web_reply(web, state, form):
    text = one(form, 'text')
    result = read_reply(state, one(form, 'ref'), text)
    text_, extra = reply_note(result)
    if result['kind'] == 'unclear':
        web.last_unclear = (result['ref'], text)
        extra += teach_form(web)
    return text_, extra


def web_teach(web, state, form):
    taught = teach(state, one(form, 'kind'), one(form, 'phrase'))
    said = 'Learned. You have taught it ' + str(taught['rules_you_taught']) + ' rule' + 's' * (taught['rules_you_taught'] != 1) + '. Run "share" to give them to everyone.'
    if web.last_unclear:
        ref, text = web.last_unclear
        web.last_unclear = None
        text_, extra = reply_note(read_reply(state, ref, text))
        return said + '\n' + text_, extra
    return said


def web_chase(web, state, form):
    out = chase(state)
    return ('Wrote ' + str(len(out['reminders'])) + ' reminder' + 's' * (len(out['reminders']) != 1) + ': they are in the outbox.') if out['reminders'] else 'Nobody to remind today. Come back when they are late. They will be late.'


def web_routine(web, state, form):
    profile = need_profile(state)
    password = web.password(profile) or None
    reading = bool(password)
    try:
        imap_host(profile)
    except Oops:
        reading = False
    done = routine(state, 20, read=reading, password=password)
    return '\n'.join(['New brokers on the list: ' + str(done['new_brokers']), 'Letters written: ' + str(done['letters_written']), 'Reminders written: ' + str(done['reminders_written']),
                      'Waiting for you to send: ' + str(done['waiting_to_send']), 'Forms waiting for you: ' + str(done['forms_waiting'])]
                     + (['Brokers to complain about: ' + str(done['complaints_ready'])] if done['complaints_ready'] else []) + done['notes'] + ['Nothing was sent: that is your call, in step 3.'])


WEB_ACTIONS = {'profile': ('you', web_profile), 'mail': ('you', web_mail), 'forget': ('you', web_forget), 'test': ('you', web_test),
               'refresh': ('brokers', web_refresh), 'skip': ('brokers', web_skip), 'add': ('brokers', web_add), 'one': ('send', web_one),
               'write': ('send', web_write), 'send': ('send', web_send), 'stopsend': ('send', web_stopsend), 'sent': ('send', web_sent),
               'forms': ('forms', web_forms), 'submitted': ('forms', web_submitted), 'noid': ('forms', web_noid),
               'inbox': ('replies', web_inbox), 'reply': ('replies', web_reply), 'teach': ('replies', web_teach), 'chase': ('replies', web_chase), 'routine': ('send', web_routine)}


def make_web_server(port=0):
    web = Web()

    class Handler(http.server.BaseHTTPRequestHandler):
        server_version, sys_version = 'fuck_data_brokers', ''

        def log_message(self, *args):  # nothing about you goes to the terminal
            pass

        def do_GET(self):
            web.handle(self, 'GET')

        def do_POST(self):
            web.handle(self, 'POST')

    server = http.server.ThreadingHTTPServer(('127.0.0.1', int(port or 0)), Handler)
    server.daemon_threads = True
    web.port = server.server_address[1]
    return server, web


def serve_web(port=0, open_browser=True):
    try:
        server, web = make_web_server(port)
    except OSError as problem:
        raise Oops('Could not start the page on port ' + str(port) + ': ' + str(problem) + '. Try another with --port.')
    address = 'http://127.0.0.1:' + str(web.port) + '/?t=' + web.token
    print(BANNER + '\n  Open this in your browser (it carries the key to the page):\n    ' + address + '\n\n  It runs on this computer only. Press Ctrl-C here to stop it.', flush=True)
    if open_browser:
        webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\nStopped. Go outside. They cannot track that as well.')
    finally:
        server.server_close()


# ---------------------------------------------------------------- manual mode, for humans

BANNER = '''
  f*ck_data_brokers
  Because "we value your privacy" is the funniest thing a data broker ever wrote.
'''


def ask_password(profile, keep=True):
    """The app password from the Keychain or FDB_SMTP_PASS, or typed in; a typed one is saved to the Keychain when there is one."""
    known = mail_password(profile)
    if known or not smtp_host(profile):
        return known or None
    typed = getpass.getpass(password_prompt(profile) + ('(saved in your Keychain) ' if keep and keychain_ready() else '(not saved) ')).strip()
    if keep and typed:
        keychain_set(login_of(profile), typed)
    return typed


def ask(prompt, default=''):
    answer = input(prompt + (' [' + default + ']' if default else '') + ': ').strip()
    return answer or default


def show(value):
    print(json.dumps(value, indent=1, ensure_ascii=False))


def pick_place(default):
    keys = list(PLACES)
    print('Where do you live? It decides which law your letters quote. One letter can only quote one law.')
    for number, key in enumerate(keys, 1):
        print('   ' + str(number) + '. ' + PLACES[key][0])
    while True:
        answer = ask('Pick a number', str(keys.index(default) + 1 if default in keys else len(keys))).lower()
        if answer.isdigit() and 1 <= int(answer) <= len(keys):
            return keys[int(answer) - 1]
        for key in keys:
            if answer in (key, PLACES[key][0].lower()):
                return key
        print('Pick one number from the list. If you move around, pick where you live most of the year. Not sure? Pick ' + str(len(keys)) + '.')


def do_setup(state):
    old = dict(state.get('profile') or {})
    print('\nWho are we deleting? This stays on your computer.')
    while True:
        old['name'] = ask('Your full legal name', old.get('name', ''))
        old['email'] = ask('Your email address (brokers reply here; letters are sent from this one)', old.get('email', ''))
        old['email2'] = ask('Another email brokers may have (optional; - to clear)', old.get('email2', ''))
        old['city'], old['region'], old['country'] = ask('City', old.get('city', '')), ask('State or province', old.get('region', '')), ask('Country', old.get('country', ''))
        old['place'] = pick_place(old.get('place', ''))
        try:
            set_profile(state, old['name'], old['email'], old['city'], old['region'], old['country'], old['place'], '' if old['email2'].strip() == '-' else old['email2'])
            break
        except Oops as problem:
            print('\n' + str(problem) + ' Try again; press Enter to keep an answer.\n')
    print('Saved. No street address, no birthday, no ID. They get the minimum.' + '\nLetters will list both email addresses so brokers can find either one.' * ('email2' in state['profile']))
    if old['place'] == 'california':
        print('\n' + DROP_TIP)


def do_import(state):
    print('\nFetching the list of companies that registered, in writing, as sellers of people...')
    print(json.dumps(load_brokers(state), indent=1))
    print(REGISTRY_CREDIT)


def do_letters(state, limit=20, match=None, everything=False):
    if match is None:
        match = ask('\nWrite to every broker, or only names containing a word? (Enter for every broker)')
    made = prepare(state, limit, match, everything=everything)
    if everything and made:
        print('\nYou asked for everything. A platform that gets one of these letters is asked to close your account and delete all of it. Download your data first: run "apps".')
    if not made:
        print('\nNo new letters to write. Everyone ' + ('matching "' + match + '" ' if match else '') + 'has been asked, publishes no email address (see "forms", or "apps" for a platform), or you have no brokers yet (run "brokers").')
        return
    print('\nEach letter gives the broker your name, your email address' + ('es' if need_profile(state).get('email2') else '') + ' and your city. Nothing else.')
    print('\nWrote ' + str(len(made)) + ' letters. Drafts are in ' + str(home() / 'outbox') + '\n')
    for request in made[:5]:
        broker = state['brokers'][request['broker']]
        print('  ' + request['ref'] + '  ' + broker['name'] + '  <' + broker['email'] + '>')
    if len(made) > 5:
        print('  ... and ' + str(len(made) - 5) + ' more.')
    print('\nSending costs nothing. Use the free mailbox you already have. Two ways:')
    print('  1. Open this page and click one button per letter, then run "sent all":')
    print('       ' + write_send_page(state))
    print('  2. Or send them from the web page (run the tool with no command), or run "send". ' + SMTP_HELP)
    print('\nTip: a separate free address just for this keeps their replies out of your real inbox.')


def do_forms(state, limit=10):
    made = prepare_forms(state, limit)
    waiting = [r for r in state['requests'].values() if form_waiting(r)]
    if not waiting:
        print('\nNo form-only brokers waiting. Either you did them all, or run "brokers" first.')
        return
    print('\n' + str(len(waiting)) + ' brokers insist on their own form. Of course they do.')
    print('Open this page. It has each form and your details ready to paste:\n  ' + write_forms_page(state))
    print('You press submit and you do the CAPTCHA. Then run "sent" with the references you finished.')
    print('If a form demands a photo of your ID, close the tab and run "noid" with its reference. The request carries on without it.')


def do_send(state, limit=20):
    done = send_all(state, limit, ask_password(need_profile(state)))
    print(('Sent: ' + ', '.join(done) + '\nThe clock is running. They hate that.') if done else 'Nothing is waiting to be sent.')


def do_apple(state, limit=20, off=False):
    profile = need_profile(state)
    if off:
        stop_apple_account(state)
        print('Back to normal sending from ' + profile['email'] + '. Run "setup" to change the address too.')
        return
    print('\n' + APPLE_HELP + '\n')
    old = profile['email']
    while True:
        address = ask('Your Apple Account email (letters are sent from it; - to stop using iCloud)', login_of(profile) if provider_of(profile) == 'icloud' else '')
        if address == '-':
            return do_apple(state, off=True)
        try:
            set_apple_account(state, address)
            break
        except Oops as problem:
            print('\n' + str(problem) + ' Try again.\n')
    written = sum(1 for item in unsent(state) if old.lower() in item['body'].lower())
    if old.lower() != address.lower() and written:
        print('\n' + str(written) + ' letters already written name ' + old + ', not ' + address + '.')
        if ask('Send them anyway? (y/N)').lower() not in ('y', 'yes'):
            print('Saved, sent nothing. New letters will name ' + address + '.')
            return
    save(state)  # the address is kept even if the password is wrong
    done = send_all(state, limit, ask_password(profile))
    print(('Sent from ' + address + ': ' + ', '.join(done) + '\nThe clock is running. They hate that.') if done else 'Saved. Nothing is waiting to be sent.')
    print('From now on "send" and "inbox" use your Apple Account too.')


def do_reply(state, ref=None, file=None):
    if ref and not file and not re.fullmatch(r'req-[0-9a-f]{8}', ref) and Path(ref).is_file():
        ref, file = None, ref  # they gave the file and left the reference to be found in it
    if file:
        text = Path(file).read_text(encoding='utf-8', errors='replace')
    else:
        print('Paste the reply. Finish with a line containing only a dot.')
        text = ''.join(iter(lambda: (lambda line: '' if line.strip() == '.' else line)(sys.stdin.readline()), ''))
    if not ref and not find_ref(state, text) and text.strip():
        ref = pick_request(state)
    result = read_reply(state, ref, text)
    print('\n' + result['broker'] + ': ' + result['meaning'])
    if result['answer']:
        answer = result['answer']
        print('\nYour answer is written. Reply to their email with this text. It is also on your send page:\n  ' + write_send_page(state) + '\n\n' + answer['body'])


def pick_request(state):
    """Who wrote back: pick the broker from a list, instead of hunting for a reference."""
    choices = awaiting_reply(state)
    if not choices:
        raise Oops('No letter has been sent yet, so nobody can have answered one.')
    print('\nWhich broker wrote back?')
    for number, item in enumerate(choices, 1):
        print('  ' + str(number) + '. ' + item['broker'] + '  (sent ' + item['sent'] + ', ' + item['state'] + ')')
    while True:
        answer = ask('Pick a number')
        if answer.isdigit() and 1 <= int(answer) <= len(choices):
            return choices[int(answer) - 1]['ref']
        if re.fullmatch(r'req-[0-9a-f]{8}', answer.lower()):
            return answer.lower()
        print('Pick one number from the list.')


def do_chase(state):
    out = chase(state)
    if not out['reminders'] and not out['complaints']:
        print('\nNobody to chase today. Come back when they are late. They will be late.')
    print(''.join('\nReminder for ' + item['broker'] + ' written.\n' for item in out['reminders']), end='')
    if out['reminders']:
        print('\nSend the reminders from your send page, or run "send":\n  ' + write_send_page(state))
    for item in out['complaints']:
        print('\n' + item['broker'] + ' ' + item['why'] + '.\nComplain to ' + item['regulator'] + '. ' + item['how'] + '\nInclude: ' + item['include'])


def do_inbox(state, since=''):
    profile = need_profile(state)
    imap_host(profile)  # says so before asking for a password, if the server is unknown
    start, counts = search_start(state, since), {}
    found = inbox(state, ask_password(profile), counts=counts, since=start)
    print('\n'.join(label + ': ' + str(n) for label, n in inbox_words(counts)) + '\n')
    print('\n\n'.join(item['broker'] + ': ' + item['meaning'] for item in found) or 'No new replies.')
    for other in counts['others']:
        print('\nNot tied to a reply, read it yourself: ' + other['from'] + ' - ' + other['subject'] + (' (looks like ' + other['broker'] + (': ' + other['why'] if other.get('why') else '') + ')' if other['broker'] else ''))
    if any(item['answer'] for item in found):
        print('\nYour answers are written. Send them from your send page, or run "send":\n  ' + write_send_page(state))


def do_more(state):
    print('\n' + ('\n\n'.join(more(state)) or 'Nothing checked for where you live yet. The letters are still yours to send.'))


def explain(problem):
    if isinstance(problem, smtplib.SMTPAuthenticationError):
        return 'Your email provider refused that password. It wants an app password, not your normal one. ' + SMTP_HELP
    if isinstance(problem, smtplib.SMTPSenderRefused):
        return ('Your password worked, but the mail server will not send from ' + str(problem.sender) + ': it says that is not one of your addresses. Nothing was sent. '
                'iCloud only sends from your @icloud.com address, an iCloud Mail alias (iCloud.com, Mail, Settings, Accounts) or an iCloud+ custom domain, '
                'and never starts a new email from a Hide My Email address. Run "apple" again with one of those, or use the send page.')
    return 'That did not work: ' + str(problem)


def attempt(action, gap=''):
    try:
        return action() and 0 or 0  # whatever a command returns, working is 0
    except Oops as problem:
        print(gap + str(problem))
    except (EOFError, KeyboardInterrupt):
        print('\nStopped. Nothing was lost.')
        return 130
    except (OSError, smtplib.SMTPException) as problem:
        print(gap + explain(problem))
    return 1


def do_mail(state, provider=None, user='', smtp_host_='', smtp_port_='', imap_host_='', imap_port_='', forget=False):
    """Which mailbox sends and reads: the console twin of step 1 of the web page."""
    profile = need_profile(state)
    if forget:
        keychain_forget(login_of(profile))
        print('The saved password for ' + login_of(profile) + ' is gone from your Keychain.')
        return
    if not provider:
        keys = list(MAIL_PROVIDERS)
        for number, key in enumerate(keys, 1):
            print('   ' + str(number) + '. ' + MAIL_PROVIDERS[key]['label'])
        answer = ask('Your email provider', str(keys.index(provider_of(profile)) + 1))
        provider = keys[int(answer) - 1] if answer.isdigit() and 1 <= int(answer) <= len(keys) else answer
    mail = set_mail(state, provider, user, smtp_host_, smtp_port_, imap_host_, imap_port_)
    print('\n' + MAIL_PROVIDERS[provider]['help'])
    print('Sending: ' + mail['smtp_host'] + ':' + str(mail['smtp_port']) + '   Reading: ' + (mail['imap_host'] or '-') + ':' + str(mail['imap_port']) + '   Sign in as: ' + mail['user'])
    save(state)
    typed = getpass.getpass('App password for ' + mail['user'] + ' (Enter to keep the saved one): ').strip()
    if typed:
        print('Saved in your Keychain.' if keychain_set(mail['user'], typed) else 'There is no Keychain here, so it was not saved. Set FDB_SMTP_PASS to it to send on a schedule.')
    try:
        for line in check_mail(profile, typed or None).values():
            print(line)
    except Oops as problem:
        print(str(problem))


# Every command: its name, what it does, and what it takes.
COMMANDS = [
    ('setup', 'tell it who you are', []), ('brokers', 'download the public list of data brokers', []),
    ('add', 'add one broker by hand', [('name', {}), ('email', {}), ('website', dict(nargs='?', default=''))]),
    ('letters', 'write deletion letters as drafts', [('--limit', dict(type=int, default=20)), ('--match', dict(default='', help='only brokers whose name contains this text')), ('--everything', dict(action='store_true', help='for a platform you name with --match: ask for all of it, your account included'))]),
    ('apps', 'social media, shops and big tech: their pages, and how to write to one', [('text', dict(nargs='?', default=''))]),
    ('find', 'look through the broker list by name', [('text', dict(nargs='?', default=''))]),
    ('skip', 'never write to brokers whose name contains this text', [('text', {}), ('--undo', dict(action='store_true', help='stop skipping them'))]),
    ('noid', 'a form demanded your ID: carry the request on without it', [('ref', {})]),
    ('send', 'send the drafts from your own mailbox', [('--limit', dict(type=int, default=20))]),
    ('mail', 'which mailbox sends the letters and reads the replies; the password goes in your Keychain', [('provider', dict(nargs='?', choices=list(MAIL_PROVIDERS))), ('--user', dict(default='', help='who signs in; usually your email address')),
                                                                                                        ('--smtp-host', dict(default='')), ('--smtp-port', dict(default='')), ('--imap-host', dict(default='')), ('--imap-port', dict(default='')),
                                                                                                        ('--forget', dict(action='store_true', help='remove the saved password'))]),
    ('apple', 'send the drafts from your Apple Account through iCloud, with an app-specific password', [('--limit', dict(type=int, default=20)), ('--off', dict(action='store_true', help='stop sending through iCloud'))]),
    ('web', 'open it in your browser (what running it with no command does)', [('--port', dict(type=int, default=0)), ('--no-browser', dict(action='store_true', help='print the address, do not open it'))]),
    ('forms', 'brokers with no email: their form and your details, ready to paste', [('--limit', dict(type=int, default=10))]),
    ('update-list', '(maintainers) write the bundled brokers.json', [('file', dict(nargs='?', default=str(BUNDLED_LIST))), ('--from', dict(dest='files', action='append', default=[], metavar='KEY=FILE', help='a registry file downloaded by hand, for example or=oregon.csv'))]),
    ('sent', 'record that you sent drafts yourself', [('refs', dict(nargs='+', help='references, or "all"'))]),
    ('reply', 'read a broker reply and get your answer', [('ref', dict(nargs='?', help='the req-... reference; leave out if the reply contains it')), ('file', dict(nargs='?', help='file with the reply text; otherwise paste it'))]),
    ('chase', 'reminders and complaint routes', []), ('share', 'print what you taught it, with nothing about you in it, to post as an issue', []),
    ('teach', 'it misread a reply: tell it what a few words meant, and it reads the next one itself', [('kind', {}), ('phrase', {})]),
    ('auto', 'the whole routine in one command; put it on a schedule', [('--limit', dict(type=int, default=20, help='how many new letters each run (default 20)')), ('--send', dict(action='store_true', help='also send, with the app password saved in your Keychain or set in FDB_SMTP_PASS')), ('--inbox', dict(action='store_true', help='also read replies from your mailbox, with the same app password'))]),
    ('inbox', 'read the brokers\' replies straight from your own mailbox; it only looks', [('--since', dict(default='', help='search only mail from this day on, YYYY-MM-DD (default: the day before your first letter)'))]),
    ('status', 'where things stand', []), ('more', 'free official steps beyond brokers, for where you live', []), ('mcp', 'run as an MCP server for your AI', []),
]


def do_update_list(args):
    try:
        files = dict(item.split('=', 1) for item in args.files)
        if any(key not in [source['key'] for source in SOURCES] for key in files) or any('=' not in item for item in args.files):
            raise Oops('Use --from KEY=FILE with one of: ' + ', '.join(source['key'] for source in SOURCES))
        report = write_list(args.file, files)
    except (Oops, ValueError) as problem:
        print(str(problem))
        return 1
    print(''.join(label + name + '\n' for label, key in (('new:  ', 'new'), ('gone: ', 'gone'), ('problem: ', 'problems')) for name in report[key]) + report['line'])
    return 0


def do_find(state, text):
    found = find_brokers(state, text)
    print(''.join('  ' + broker['name'] + '  <' + (broker['email'] or 'no email, form only') + '>  ' + broker['status'] + '\n' for broker in found['brokers'])
          + str(found['matching']) + ' brokers match.' + (' Showing the first 50.' if found['matching'] > 50 else ''))


def do_skip(state, text, undo):
    names = skip_brokers(state, text, undo)['brokers']
    print(('No longer skipping ' if undo else 'Skipping ') + str(len(names)) + ' brokers' + (': ' + ', '.join(names[:8]) + (' ...' if len(names) > 8 else '') if names else '.'))


def do_noid(state, ref):
    result = form_demands_id(state, ref)
    print('\n' + result['broker'] + ': ' + result['meaning'])
    if result.get('answer'):
        print('\nYour answer is written and on your send page:\n  ' + write_send_page(state) + '\n\n' + result['answer']['body'])


def do_auto(state, limit, send, read):
    done = routine(state, limit, send, read)
    for label, value, page in [('Brokers new to the list: ', done['new_brokers'], None), ('Letters written:         ', done['letters_written'], None), ('Reminders written:       ', done['reminders_written'], None),
                               ('Sent:                    ', sum('(bounced' not in s for s in done['sent']), None), ('Waiting for you to send: ', done['waiting_to_send'], 'send_page'), ('Forms waiting for you:   ', done['forms_waiting'], 'forms_page')]:
        print(label + str(value) + ('   ' + done[page] if page and value else ''))
    if done['complaints_ready']:
        print('Brokers to complain about: ' + str(done['complaints_ready']) + '   run "chase" to see where')
    print('\n'.join(done['notes']), end='\n' if done['notes'] else '')


def main(argv=None):
    parser = argparse.ArgumentParser(prog='fuck_data_brokers', description='Make data brokers delete you. Run with no command to open it in your browser.')
    sub = parser.add_subparsers(dest='command')
    for name, text, takes in COMMANDS:
        command = sub.add_parser(name, help=text)
        for flag, options in takes:
            command.add_argument(flag, **options)
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # a console that cannot print a broker's fancy apostrophe must not crash the tool
        try:
            stream.reconfigure(errors='replace')
        except (AttributeError, ValueError):
            pass
    if args.command in (None, 'web'):
        return attempt(lambda: serve_web(getattr(args, 'port', 0), not getattr(args, 'no_browser', False)))
    if args.command in ('mcp', 'update-list'):
        return mcp_serve() if args.command == 'mcp' else do_update_list(args)
    state = load()
    run = {
        'setup': lambda: do_setup(state), 'brokers': lambda: do_import(state), 'chase': lambda: do_chase(state), 'status': lambda: show(status(state)), 'more': lambda: do_more(state),
        'add': lambda: print('Added ' + add_broker(state, args.name, args.email, args.website)),
        'letters': lambda: do_letters(state, args.limit, args.match, args.everything), 'apps': lambda: show(apps(state, args.text)), 'find': lambda: do_find(state, args.text), 'skip': lambda: do_skip(state, args.text, args.undo),
        'noid': lambda: do_noid(state, args.ref), 'mail': lambda: do_mail(state, args.provider, args.user, args.smtp_host, args.smtp_port, args.imap_host, args.imap_port, args.forget), 'send': lambda: do_send(state, args.limit), 'apple': lambda: do_apple(state, args.limit, args.off), 'forms': lambda: do_forms(state, args.limit),
        'sent': lambda: print('Marked as sent: ' + (', '.join(record_sent(state, args.refs)) or 'nothing')), 'reply': lambda: do_reply(state, args.ref, args.file), 'auto': lambda: do_auto(state, args.limit, args.send, args.inbox), 'inbox': lambda: do_inbox(state, args.since),
        'teach': lambda: print('Learned. Rules you taught it: ' + str(teach(state, args.kind, args.phrase)['rules_you_taught']) + '. Run "share" to give them to everyone.'),
        'share': lambda: print('\n'.join(share(state)) or 'Nothing taught yet.'),
    }
    return (attempt(run[args.command]), save(state))[0]


if __name__ == '__main__':
    sys.exit(main() or 0)
