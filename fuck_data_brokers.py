#!/usr/bin/env python3
"""f*ck_data_brokers

Data brokers collect your name, address and habits without asking, sell them to
strangers, and then act confused when you object. This tool makes them delete you.

One file. No dependencies. Everything stays on your computer.

    python fuck_data_brokers.py          manual mode: a menu, no AI needed
    python fuck_data_brokers.py mcp      let your AI drive it over MCP
    python fuck_data_brokers.py auto     the whole routine in one go; schedule it
    python fuck_data_brokers.py --help   every command

What it does:
  1. Gets the list of registered data brokers from official public registries.
  2. Writes each one a proper legal deletion and opt-out letter, in your name.
  3. When a broker insists on its web form, gives you the form and what to paste.
  4. Reads their replies and tells you what the excuse means and what to answer.
  5. Chases the ones that go quiet, and tells you where to complain.

What it never does: send your ID, send your street address, click their links,
get past a CAPTCHA for you, or believe a broker that says "we value your privacy".
"""
import argparse
import csv
import email
import email.policy
import email.utils
import getpass
import hashlib
import html
import html.parser
import imaplib
import io
import json
import os
import re
import secrets
import smtplib
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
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
    'chile': ('Chile', 'ley_19628'),  # Law 21.719 replaces it on 15 October 2027 (Law 21.855); read the new text then
    'argentina': ('Argentina', 'ley_25326'),
    'colombia': ('Colombia', 'ley_1581'),
    'ecuador': ('Ecuador', 'lopdp_ec'),
    'peru': ('Peru', 'ley_29733'),
    'uruguay': ('Uruguay', 'ley_18331'),
    'israel': ('Israel', 'il_privacy'),
    'other': ('Anywhere else', 'policy'),
}

# Days a broker gets before you chase it.
# For Brazil and for requests under a broker's own policy no law fixes the time; 30 days is how long this tool waits.
# Australia's APP 7.7 says "a reasonable period"; the OAIC's guidance says generally 30 days.
# Switzerland: FADP Article 25(7), in general 30 days. Mexico: twenty business days (LFPDPPP Articles 2 and 31); the tool waits 30.
# South Africa: "as soon as reasonably practicable" (POPIA section 24(2)). Japan: "without delay" (APPI Article 35(7)); the tool waits 30 for both.
# Chile: two business days (Law 19.628 Article 16); the letter says so, and the tool waits 30. Israel: 30 days for the written notice (section 17F(e)).
# Argentina and Uruguay: five business days; Peru: ten; Colombia: fifteen; Ecuador: fifteen days. The letters say so; the tool waits 30.
DEADLINE_DAYS = {'ccpa': 45, 'us_other': 45, 'pipeda': 30, 'quebec': 30, 'gdpr': 30, 'uk_gdpr': 30, 'lgpd': 30, 'au_privacy': 30, 'fadp': 30, 'lfpdppp': 30, 'popia': 30, 'appi': 30,
                 'ley_19628': 30, 'ley_25326': 30, 'ley_1581': 30, 'lopdp_ec': 30, 'ley_29733': 30, 'ley_18331': 30, 'il_privacy': 30, 'policy': 30}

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
    'ley_19628': 'Chile Law 19.628 Article 12 elimination and blocking request',
    'ley_25326': 'Argentina Law 25,326 withdrawal from advertising databases and suppression request',
    'ley_1581': 'Colombia Law 1581 claim to revoke authorization and suppress data',
    'lopdp_ec': 'Ecuador LOPDP objection to direct marketing and deletion request',
    'ley_29733': 'Peru Law 29733 refusal of advertising use and suppression request',
    'ley_18331': 'Uruguay Law 18,331 withdrawal from advertising databases and suppression request',
    'il_privacy': 'Israel Protection of Privacy Law section 17F deletion demand',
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
    'ley_19628': 'Under Article 12 of Chile\'s Law No. 19.628 on the protection of private life, I demand that you eliminate or block my personal data, because it is used for commercial communications and I do not wish to remain in your register, permanently. Under Article 3 I object to the use of my personal data for advertising, market research or opinion polls, and under Article 4 I revoke in writing any authorization I gave for its processing. Under Article 12 I also ask what data you hold about me, where it came from, for what purpose it is stored and to whom it is regularly transmitted. Article 12 makes this free of charge and requires you to tell anyone to whom you communicated the data that it was eliminated. Article 13 says these rights cannot be limited by any act or agreement. Article 16 gives you two business days to answer.',
    'il_privacy': 'Under section 17F(b) of Israel\'s Protection of Privacy Law, 5741-1981, I demand in writing that the personal data relating to me be deleted from your database, and under section 17F(c) that it not be delivered to any person or type of persons, permanently. Section 17F(d) requires you to act in accordance with these demands and notify me in writing that you did; under section 17F(e), if that notice does not reach me within 30 days of your receiving this demand, I may apply to the Magistrate\'s Court. Under section 13 I also ask for access to the personal data about me kept in your database, in English, as section 13(b) allows. If your main purpose is collecting personal data to provide it to others and your database holds more than 10,000 people, section 17B1(a)(2) requires you to have a data protection officer, who handles requests like this one (section 17B2(a)(4)).',
    'ley_25326': 'Under Article 27, paragraph 3 of Argentina\'s Personal Data Protection Law No. 25,326, I request the withdrawal or blocking of my name from your databases used for advertising, direct sale or similar activities; the Law lets me ask for this at any time. Under Article 16 I also request the suppression of my personal data from your database. Paragraph 2 of that article gives you at most five business days from receipt, and paragraph 4 requires you to notify the suppression, within five business days, to anyone to whom you transferred the data. Under Article 27 of Decree 1558/2001, tell me the name of whoever provided you with my information.',
    'ley_1581': 'Under Article 8, letter e) of Colombia\'s Statutory Law 1581 of 2012 and Article 9 of Decree 1377 of 2013, I revoke any authorization for the processing of my personal data and request its suppression; the Decree allows this at any time unless a legal or contractual duty requires me to remain in your database, and I know of none. This is a claim under Article 15 of the Law, which gives you at most fifteen business days from the day after you receive it to answer. Under Article 8, letters b) and c), I also ask for proof of the authorization you hold from me and for the use you have made of my data.',
    'lopdp_ec': 'Under Article 16, item 2 of Ecuador\'s Organic Law on Personal Data Protection, I object to the processing of my personal data for direct marketing, including profiling; that item lets me object at any time, and the data must then stop being processed for those purposes. Under Article 8 I revoke any consent I gave, and under Article 15, item 6, I request the deletion of my personal data, free of charge, within the fifteen days that article sets. Article 16 also requires an answer to this objection within fifteen days. Under Article 12, item 6, tell me where my data came from.',
    'ley_29733': 'Under Article 26.5 of the Regulation of Peru\'s Personal Data Protection Law No. 29733 (Supreme Decree 016-2024-JUS), I refuse, revoke and object to the processing of my personal data for advertising and commercial prospecting. That article gives me this right in all cases, requires a simple and free means for the request and an answer within ten business days, and says it may be no harder than giving consent. Under Article 13.7 of the Law I revoke any consent I gave, and under Article 21 I exercise my right to prevent my personal data from being supplied to others. Under Article 20 I also request the suppression of my personal data, and that you tell anyone to whom you transferred it.',
    'ley_18331': 'Under Article 21 of Uruguay\'s Personal Data Protection Law No. 18,331, I request the withdrawal or blocking of my data from your databases used for advertising, commercial prospecting, sale or similar activities; the article lets me ask for this at any time. Under Article 15 I also request the suppression of my personal data. That article gives you at most five business days from receipt to do it or to give your reasons, makes it free of charge, and requires you to notify anyone to whom you communicated the data within the fifth business day.',
    'policy': 'Under your privacy policy and any privacy law that applies where I live, I request that you delete the personal information you hold about me, stop publishing it, and confirm the action taken or the reason it is declined.',
}

# Where to complain when a broker refuses. Read from each regulator's own pages, November 2026.
REGULATOR = {
    'ccpa': ('the California Privacy Protection Agency', 'File at https://cppa.ca.gov/webapplications/complaint (anyone may complain; you do not need to live in California). The Attorney General also takes complaints: https://oag.ca.gov/contact/consumer-complaint-against-business-or-company'),
    'pipeda': ('the Office of the Privacy Commissioner of Canada', 'File at https://www.priv.gc.ca/en/report-a-concern/file-a-formal-privacy-complaint/file-a-complaint-about-a-business/ . They expect you to have tried the company first (you have). Complain within six months of the refusal. If the company is in Alberta or British Columbia and your information never left that province, the province\'s own Act applies instead and its commissioner takes the complaint once you have complained to the company: https://oipc.ab.ca/privacy-correction-complaint/ or https://www.oipc.bc.ca/forms/individuals/complaint-and-request-for-review/'),
    'quebec': ('the Commission d\'acces a l\'information du Quebec', 'Fill in the form at https://www.cai.gouv.qc.ca/uploads/pdfs/CAI_FO_Plainte_Citoyen.pdf and email it to cai.communications@cai.gouv.qc.ca .'),
    'uk_gdpr': ('the Information Commissioner\'s Office', 'The ICO asks for a copy of the data protection complaint you made to the company, so first email the company a short message headed "Data protection complaint" that says what it did wrong and what you want; it has 30 days to acknowledge it. Then file at https://ico.org.uk/make-a-complaint/data-protection-complaints/ , ideally within three months of the company\'s response, and attach your original request, your complaint and its replies.'),
    'gdpr': ('your national data protection authority', 'GDPR Article 77 gives you the right to complain to the data protection authority of the country where you live or work. Every authority and its contact details are listed at https://www.edpb.europa.eu/about-edpb/about-edpb/members_en'),
    'lgpd': ('the Autoridade Nacional de Proteção de Dados (ANPD)', 'Read https://www.gov.br/anpd/pt-br/canais_atendimento/cidadao-titular-de-dados/denuncia-peticao-de-titular-referente-lgpd . A petition has to name you and include proof that you asked the company first; your letter is that proof. It is filed with a gov.br login. The ANPD says it usually does not reply to each person.'),
    'au_privacy': ('the Office of the Australian Information Commissioner (OAIC)', 'Complain to the company first (your letter is that complaint) and give it 30 days to respond. Then lodge a written complaint at https://www.oaic.gov.au/privacy/privacy-complaints/lodge-a-privacy-complaint-with-us . Name the company, say what happened and when, attach your request and their replies, and say what outcome you want. If the online form does not work, email the downloadable form to oaicintake@oaic.gov.au .'),
    'fadp': ('the Federal Data Protection and Information Commissioner (FDPIC)', 'Report it with the form for data subjects at https://www.edoeb.admin.ch/en/report-form-data-subjects once the company has not answered within a month, or answered incompletely and did not fix it when you said so. Do not send a copy of your ID. The FDPIC may remind the company of its duties or open an investigation (Article 49) and tells you what it did. It does not decide your own claim: that goes to a civil court (Article 32), and the FDPIC says court fees are waived there.'),
    'lfpdppp': ('the Secretaría Anticorrupción y Buen Gobierno', 'Under Articles 40 and 41 of the LFPDPPP you file a "solicitud de protección de datos" with the Secretaría within fifteen business days of the company\'s answer or, if it never answered, once its twenty business days have passed. It may be written freely: give your name, an address for notices, the company and what it did, and attach your request and any answer. The Secretaría is at https://www.gob.mx/buengobierno ; no online form for this was found there in November 2026.'),
    'popia': ('the Information Regulator', 'Register on its eService Portal and lodge the complaint there: https://eservices.inforegulator.org.za/complaints/default.aspx . Its complaints page lists a failure to respond to a POPIA rights request, such as deletion or objection, as something you can report: https://inforegulator.org.za/complaints/ . A complaint must be in writing (section 75); attach your request and any reply.'),
    'appi': ('the Personal Information Protection Commission (PPC)', 'Its consultation line takes complaints about how a business handles personal information, by phone and in Japanese, and gives advice from its guidelines; it does not rule on whether the law was broken: https://www.ppc.go.jp/personalinfo/pipldial/ . Under Article 39 you may sue once two weeks have passed since your request arrived, or at once if it was refused.'),
    'ley_19628': ('the civil court of your domicile', 'Chile has no data protection authority taking complaints until Law 21.719 takes effect on 15 October 2027. Until then, Article 16 of Law 19.628 lets you ask the civil judge (juez de letras en lo civil) of the company\'s domicile to protect your rights when it has not answered within two business days or has refused. The claim states the breach and the facts and attaches your request and any reply. It is filed where the company is domiciled, so it needs a company based in Chile.'),
    'il_privacy': ('the Privacy Protection Authority', 'Email the complaint to ppa@justice.gov.il or use the online form linked from https://www.gov.il/en/pages/public_inquiries_ilita . Attach your request and any reply. The Authority chooses which complaints to pursue and does not help with lawsuits. Separately, section 17F(e) lets you apply to the Magistrate\'s Court once 30 days pass without the written notice the company owes you; a lawsuit under the Law must be filed within two years.'),
    'ley_25326': ('the Agencia de Acceso a la Información Pública (AAIP)', 'If the company has not acted within five business days, or answered insufficiently, file a "Denuncia por incumplimiento Ley de Protección de Datos Personales" with the AAIP, free of charge: online through Trámites a Distancia with an AFIP clave fiscal of level 2 or higher, or on paper with a copy of your DNI. Attach your request showing that the company received it, and anything it sent back: https://www.argentina.gob.ar/denunciar-incumplimientos-de-la-ley-de-proteccion-de-datos-personales . You can also go to court with a habeas data action (Article 16, paragraph 3).'),
    'ley_1581': ('the Superintendencia de Industria y Comercio (SIC)', 'Article 16 of Law 1581 lets you complain to the SIC once the company has had your claim; your letter is that claim, and the SIC says to complain when the answer is negative or has not come within fifteen business days. Email the complaint to contactenos@sic.gov.co with the subject "Queja por Protección de Datos Personales Ley Estatutaria 1581 de 2012": say what happened and what you want, cite Law 1581 of 2012, and attach your request and any reply. You can also file it on paper at Carrera 13 No 27-00, piso 1, Bogotá, or at any SIC service point.'),
    'lopdp_ec': ('the Superintendencia de Protección de Datos Personales (SPDP)', 'If the company does not answer, or refuses, Article 64 lets you file an administrative claim with the SPDP. Use its complaint form, signed with an electronic signature that FirmaEC can verify, or file it on paper at its offices: https://servicios.spdp.gob.ec/denuncia . Identify the company, say what you are complaining about, and attach your request and any reply. Filing does not by itself start a sanction procedure.'),
    'ley_29733': ('the Autoridad Nacional de Protección de Datos Personales (ANPD)', 'If the company does not act within ten business days, or refuses, Article 24 of the Law lets you file a claim with the ANPD, with a copy of your request and of any answer: https://www.gob.pe/9269-iniciar-procedimiento-para-el-ejercicio-de-derechos-de-acceso-rectificacion-cancelacion-y-oposicion . It can also be filed at the Ministry of Justice front desk, Scipión Llona 350, Miraflores. For a claim about suppression, the Regulation asks that the request carried a copy of your DNI or a digital signature (Article 63), and the letter does not include one. The courts also take a habeas data action (Article 24).'),
    'ley_18331': ('the Unidad Reguladora y de Control de Datos Personales (URCDP)', 'File a complaint online with a gub.uy account or another digital identity, or in person after booking an appointment: https://www.gub.uy/tramites/denuncias-unidad-reguladora-control-datos-personales-urcdp . Give your name and postal address, the company and its address, and what happened, and attach your request and any reply. If the company has not acted within five business days, Article 15 also opens a habeas data action in court (Article 37).'),
    'us_other': ('your state attorney general', 'Most US state privacy laws are enforced by the state attorney general. Search for your state attorney general\'s consumer complaint form.'),
    'policy': ('', 'This tool has no complaint route configured for this location.'),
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
    return json.loads(file.read_text(encoding='utf-8'))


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
    name = ' '.join(name.split()) if isinstance(name, str) else ''
    email, email2 = str(email).strip(), str(email2 or '').strip()
    checks = [(any(c.isalpha() for c in name), 'Enter your full legal name as you use it.'), (all(re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', address) for address in (email, email2 or email)), 'That does not look like an email address.'),
              (email2.lower() != email.lower(), 'The other email has to be different from the first one.'), (place in PLACES, 'Where you live must be one of: ' + ', '.join(PLACES))]
    if not all(fine for fine, _ in checks):
        raise Oops(next(why for fine, why in checks if not fine))
    state['profile'] = {'name': name, 'email': email, **({'email2': email2} if email2 else {}), 'city': str(city).strip(), 'region': str(region).strip(), 'country': str(country).strip(), 'place': place}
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


def email_domain(address):
    found = clean_email(address)
    return found.rsplit('@', 1)[1] if '@' in found else ''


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
REGISTRY_CREDIT = ('Official registries: ' + '; '.join(source['name'] for source in SOURCES) + '.\n'
                   'Additional sources: reviewed international broker reports and platforms checked against their own pages.')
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
    A "found" with a page and no address is a company that takes requests only there: its form is the way in.
    A registrant in "left_out" is not written to: it has closed, or its own pages show a business that does not trade people's data."""
    fixes = corrections()
    dead, found = {a.lower() for a in fixes.get('dead', {})}, fixes.get('found', {})
    alive = lambda key: next((b['email'] for b in brokers.values() if b.get('same_as') == key and b.get('email', '').lower() not in dead), '')
    out = {key: {k: alive(key) if k == 'email' and str(v).lower() in dead else v for k, v in broker.items() if k != 'same_as'} for key, broker in brokers.items() if not broker.get('same_as') and key not in fixes.get('left_out', {})}
    for key, fix in found.items():
        email, page = clean_email(fix.get('email')), web_address(fix.get('rights_url'))
        if key in out and not out[key].get('email') and (email or page) and email not in dead:
            out[key].update(**({'email': email} if email else {}), **({'rights_url': page} if page else {}))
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
    # A company the list now reaches only through its own page gets each first letter still waiting for it as a form sheet,
    # so no letter is left addressed to nobody.
    for request in state['requests'].values():
        broker = found.get(request['broker'])
        if broker and not broker['email'] and form_url(broker) and request['state'] == 'draft' and request.get('via') != 'form':
            request.pop('draft', None)
            request.update(via='form', subject=LAW_NAME[request['law']] + ' [' + request['ref'] + ']', body=form_text(need_profile(state), request['law'], request['ref']))
            log(request, 'The list now gives only their form: written as a form sheet.')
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
    taken = take(state, found)
    gone = {key: broker.get('same_as', '') for key, broker in data['brokers'].items() if broker.get('same_as')}
    gone.update({key: '' for key in corrections().get('left_out', {}) if key not in gone})
    return {**taken, 'dropped': forget(state, gone), 'from': where}


def forget(state, gone):
    """A company found to be one already listed, or left out on purpose, after your copy of the list was made leaves
    your copy too, so it is not written to twice. A letter for it not yet sent is thrown away. One that already went out
    keeps the broker's record, for its replies, and marks the company it is one with as asked."""
    dropped = 0
    for key, same in sorted(gone.items()):
        if key not in state['brokers']:
            continue
        for ref in [ref for ref, r in state['requests'].items() if r['broker'] == key and r['state'] == 'draft' and not r['sent_at']]:
            del state['requests'][ref]
        if any(r['broker'] == key for r in state['requests'].values()):
            if same:
                state['brokers'][key]['same_as'] = same
        else:
            del state['brokers'][key]
            dropped += 1
    return dropped


def add_broker(state, name, email, website=''):
    name, email = ' '.join(str(name).split()), clean_email(email)
    if not name or not email:
        raise Oops('A broker needs a name and a privacy email address.')
    key = 'me-' + secrets.token_hex(4)
    state['brokers'][key] = {'name': name, 'email': email, 'website': str(website).strip(), 'rights_url': '', 'source': 'added by you'}
    return key


# ---------------------------------------------------------------- the letters


def details(profile):
    location = where(profile)
    return ['  Full legal name: ' + profile['name'], '  Email address: ' + profile['email']] + ['  Other email address: ' + profile.get('email2', '')] * ('email2' in profile) + ['  Location (no street address): ' + location] * bool(location)


def where(profile):
    return ', '.join(profile[key] for key in ('city', 'region', 'country') if profile.get(key))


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
        raise Oops(REGULATOR[law][1])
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
# These are the sending servers of the common free providers; the tool picks one from your address.
FREE_MAIL = {'gmail.com': 'smtp.gmail.com', 'googlemail.com': 'smtp.gmail.com', 'outlook.com': 'smtp-mail.outlook.com', 'hotmail.com': 'smtp-mail.outlook.com',
             'live.com': 'smtp-mail.outlook.com', 'yahoo.com': 'smtp.mail.yahoo.com', 'icloud.com': 'smtp.mail.me.com', 'me.com': 'smtp.mail.me.com'}
SMTP_HELP = ('Sending from here uses your own free mailbox. Create an "app password" in your email account\'s security settings '
             '(the provider needs two-step sign-in turned on first), then run "send" and paste it when asked. It is never saved. '
             'For a provider it does not know, "send" asks for the sending server too (FDB_SMTP_HOST skips that question; add FDB_SMTP_PORT=465 if the server only takes encrypted connections there). No app password? Use the send page instead; it needs nothing.')


def smtp_host(profile):
    return os.environ.get('FDB_SMTP_HOST') or FREE_MAIL.get(email_domain(profile['email']), '')


def check_sign_in(profile):
    """Outlook.com, Hotmail and Live take only Microsoft's own sign-in (Modern Auth, OAuth2), never a password or an app
    password: https://support.microsoft.com/office/d088b986-291d-42b8-9564-9c414e2aa040 (issue 52). Say so before
    asking for a password the mailbox refuses whatever it is."""
    if smtp_host(profile) == FREE_MAIL['outlook.com']:
        raise Oops('Outlook.com, Hotmail and Live mailboxes take only Microsoft\'s own sign-in, not a password or app password, '
                   'so this tool cannot send or read mail there. Use the send page instead; it needs nothing.')


# The copy buttons. Browsers differ: the modern clipboard can be missing or refused, so there is an older method
# behind it, and if both fail the button says so and the letter is right there to select by hand.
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


def mail_label(label):
    return label.replace('-', ' ').replace('_', ' ')


def write_send_page(state):
    """One page with every unsent email: a button that opens it in your mail program, and copy buttons if that fails.
    Free, works with any mailbox, needs no password and no setup."""
    cards, e = [], html.escape
    for item in unsent(state):
        to, subject, body = item['to'], item['subject'], item['body']
        link, paste = mail_link(to, subject, body)
        kind = '' if item['label'] == 'request' else ' <small>' + e(mail_label(item['label'])) + '</small>'
        cards.append('<section><h2>' + e(item['broker']) + ' <small>' + e(item['ref']) + '</small>' + kind + '</h2>'
                     '<p><a class="go" href="' + e(link) + '">Open in my mail app</a> '
                     '<a class="go" href="' + e(gmail_link(to, subject, body)) + '" target="_blank" rel="noopener">Open in Gmail</a></p>'
                     + ('<p><strong>This letter is too long for some mail apps to open in one go.</strong> If it opens empty, press Copy letter and paste it in.</p>' if paste else '') +
                     '<p>Or copy and paste: <button data-copy="' + e(to) + '">Copy address</button> <button data-copy="' + e(subject) + '">Copy subject</button> '
                     '<button data-copy="' + e(body) + '">Copy letter</button></p><pre>' + e(body) + '</pre></section>')
    return write_page('send.html', 'Letters to send', 'letters to send', 'Each button opens a ready letter in your own email. Press send, then come back for the next one. '
                      'If "Open in my mail app" does nothing, use the copy buttons and paste the letter into the mail you use in your browser. '
                      'When you are done, run <code>sent all</code> so the clock starts. To leave one out, run <code>skip</code> with its reference first.', cards)


PAGE = ('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>%s</title>'
        '<style>html{background:#fff;color-scheme:light}body{background:#fff;color:#000;font:16px/1.5 system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem}section{border-top:2px solid #000;padding:1rem 0}'
        'pre{white-space:pre-wrap;background:#f4f4f4;padding:1rem}small{font-weight:400;color:#555}.go,button{display:inline-block;margin:.2rem .3rem .2rem 0;padding:.5rem .8rem;'
        'border:2px solid #000;background:#fff;color:#000;text-decoration:none;font:inherit;cursor:pointer}.go{background:#000;color:#fff}</style><h1>%d %s</h1><p>%s</p>%s')


def outbox(name):
    (home() / 'outbox').mkdir(exist_ok=True)
    return home() / 'outbox' / name


def write_page(name, title, heading, intro, cards):
    outbox(name).write_text(PAGE % (title, len(cards), heading, intro, ''.join(cards)) + COPY_SCRIPT, encoding='utf-8')
    return str(outbox(name))


def make_email(profile, to, subject, body, cte=None):
    message = EmailMessage()
    message['From'], message['To'], message['Subject'] = profile['email'], to, subject
    message.set_content(body, cte=cte)
    return message


def write_draft(profile, to, subject, body, ref, label):
    # A draft is written as plain text, with none of the quoted-printable "=" line breaks that some mail programs
    # misread, showing "eras=re" for "erasure" (issue 53). Mail the tool sends itself is still encoded for the wire.
    outbox(ref + '-' + label + '.eml').write_bytes(bytes(make_email(profile, to, subject, body, '8bit')))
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


def smtp_send(profile, items, password=None, sent=lambda item, bounced=False: None):
    """Send through your own mailbox. The password is read from the environment or asked for, and never saved.
    The connection is encrypted and the server's identity is checked before the password is given.
    `sent` is called after each email the server accepts, so a failure half way never causes a second copy,
    and with bounced=True for one whose address the server says does not exist; the rest still go."""
    if not smtp_host(profile):
        raise Oops('This tool does not know the sending server for ' + (email_domain(profile['email']) or 'your address') + '. Your provider\'s help pages list it (search its name and "SMTP server"). '
                   'Type it when "send" asks, or set FDB_SMTP_HOST to it. No server or app password? Use the send page instead; it needs nothing.')
    check_sign_in(profile)
    host, port = smtp_host(profile), int(os.environ.get('FDB_SMTP_PORT') or 587)
    context, implicit = ssl.create_default_context(), port == 465 or os.environ.get('FDB_SMTP_SSL') == '1'  # 465 is encrypted from the first byte (SMTPS); 587 upgrades with STARTTLS
    with (smtplib.SMTP_SSL(host, port, local_hostname='localhost', timeout=60, context=context) if implicit
          else smtplib.SMTP(host, port, local_hostname='localhost', timeout=60)) as server:  # your computer's name is never given; outlook.com also refuses some names
        if not implicit:
            server.starttls(context=context)
        server.login(os.environ.get('FDB_SMTP_USER') or profile['email'], password or os.environ.get('FDB_SMTP_PASS') or '')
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
    found = [{'name': b['name'], 'email': b.get('email', ''), 'website': b.get('website', ''), 'from': b.get('source', ''),
              'status': 'skipped by you' if key in skipped else 'already asked' if key in asked else 'not asked yet'}
             for key, b in sorted(state['brokers'].items(), key=lambda item: item[1]['name'].lower()) if want in b['name'].lower()]
    return {'matching': len(found), 'brokers': found[:limit]}


def skip_brokers(state, text, undo=False):
    """Leave brokers out. You decide who gets a letter: a broker you skip is never written to, and a letter
    already written for it but not yet sent is thrown away. Given a request's reference instead, it sets aside only the
    answer, reminder or notice written for that request and not yet sent, and does not count it as sent."""
    want = str(text).strip().lower()
    if want in state['requests']:
        return {'set_aside': clear_mail(state, lambda item: item['ref'] == want, sent=False)}
    if not want:
        raise Oops('Say which brokers: a word from their name.')
    keys = [key for key, b in state['brokers'].items() if want in b['name'].lower()]
    skipped = set(state.get('skip', []))
    skipped = skipped - set(keys) if undo else skipped | set(keys)
    state['skip'] = sorted(skipped)
    if not undo:
        for ref in [ref for ref, r in state['requests'].items() if r['broker'] in keys and r['state'] == 'draft' and not r['sent_at']]:
            del state['requests'][ref]
        clear_mail(state, lambda item: item['ref'] in state['requests'] and state['requests'][item['ref']]['broker'] in keys, sent=False)
    return {'brokers': sorted(state['brokers'][key]['name'] for key in keys), 'skipped_now': not undo}


def prepare(state, limit=20, match='', forms=False, everything=False):
    """Write first letters for brokers that have an email address and no request yet. `match` keeps it to
    brokers whose name contains that text. With `forms`, it is the brokers with no email address instead."""
    profile, law = need_profile(state), law_of(state)
    # A broker that said "done" or "nothing here" is asked again after AGAIN_DAYS: they buy the same data again. No law sets the number.
    asked = {r['broker'] for r in state['requests'].values() if forms or r['state'] not in ('done', 'no_record') or r['sent_at'] > now() - AGAIN_DAYS * DAY}
    asked |= {state['brokers'][key].get('same_as') for key in asked if key in state['brokers']} - {None}  # a letter to one copy of a company asks the company
    skipped, want, made = set(state.get('skip', [])), str(match or '').strip().lower(), []
    for key, broker in sorted(state['brokers'].items(), key=lambda item: item[1]['name'].lower()):
        if len(made) >= limit:
            break
        if key in asked or key in skipped or want not in broker['name'].lower() or key.startswith('app-') and not want or profile['place'] not in broker.get('only', PLACES) or (broker.get('email') or not form_url(broker) if forms else not broker.get('email')):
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


def prepare_forms(state, limit=10, match=''):
    """For brokers with no email address: the form you fill in yourself, with everything ready to paste.
    You are the person, so you press submit and you do any CAPTCHA. Nothing is bypassed and nothing is submitted for you."""
    return prepare(state, limit, match, forms=True)


def write_forms_page(state):
    profile, cards, e = need_profile(state), [], html.escape
    location_buttons = ''.join('<button data-copy="' + e(profile[key]) + '">Copy ' + label + '</button> '
                               for key, label in (('city', 'locality'), ('region', 'region'), ('country', 'country or territory'))
                               if profile.get(key))
    for request in state['requests'].values():
        if not form_waiting(request):
            continue
        broker = state['brokers'][request['broker']]
        kind = ' <small>reminder</small>' if request.get('reminded') else ''
        cards.append('<section><h2>' + e(broker['name']) + ' <small>' + e(request['ref']) + '</small>' + kind + '</h2>'
                     '<p><a class="go" href="' + e(request_form(state, request)) + '" target="_blank" rel="noopener noreferrer">Open their form</a></p>'
                     + ('<p><b>What it asks:</b> ' + e(request['form_check']['meaning']) + '</p>' if request.get('form_check') else '') +
                     '<p>Paste as needed: <button data-copy="' + e(profile['name']) + '">Copy name</button> <button data-copy="' + e(profile['email']) + '">Copy email</button> '
                     + ('<button data-copy="' + e(profile['email2']) + '">Copy other email</button> ' if profile.get('email2') else '')
                     + location_buttons + '<button data-copy="' + e(request['body']) + '">Copy request text</button></p>'
                     '<pre>' + e(request['body']) + '</pre></section>')
    return write_page('forms.html', 'Forms to fill in', 'brokers that hide behind a form', 'These ones will not act on an email, so you fill in their form. Open it, pick "delete" and "do not sell or share", '
                      'paste your details, do their CAPTCHA, submit. Give them only what is on this page. If a form demands a photo of your ID, close the tab '
                      'and run <code>noid</code> with that reference: the request carries on without the form. '
                      'When you are done, run <code>sent</code> with the references you submitted.', cards)


def queue(state, profile, broker, ref, label, subject, body):
    """Put a follow-up email in the queue and write it as a draft file too."""
    state.setdefault('mail', []).append({'ref': ref, 'label': label, 'subject': subject, 'body': body})
    return write_draft(profile, broker['email'], subject, body, ref, label)


def clear_mail(state, match, sent=True):
    """Take mail off the queue because it went, or set it aside unsent. Mail set aside never counts: an answer in it is
    not given, a final notice starts no clock, and a reminder may be written again."""
    done, kept = [], []
    for item in state.get('mail', []):
        request = state['requests'].get(item['ref'])
        if not match(item):
            kept.append(item)
            continue
        if request and not sent:
            kind = 'final_notice' if item['label'] == 'final-notice' else item['label'].replace('answer-', '', 1)
            request['answers'] = [k for k in request['answers'] if k != kind]
            request.pop({'final_notice': 'notice_due', 'reminder': 'reminded'}.get(kind, ''), None)
        if request:
            log(request, mail_label(item['label']).capitalize() + (' sent.' if sent else ' set aside, not sent.'))
        done.append(item['ref'] + ' (' + item['label'] + ')')
    state['mail'] = kept
    return done


def mark_sent(state, refs):
    done = []
    for ref in refs:
        request = state['requests'].get(ref)
        if request and request['state'] in ('draft', 'form'):
            reminder = bool(request.get('reminded'))
            words = ('Reminder form' if reminder else 'Form') + ' submitted' if form_waiting(request) else 'Sent'
            days = SILENCE_DAYS if reminder else DEADLINE_DAYS[request['law']]
            request.update(state='sent', sent_at=request['sent_at'] or now(), due_at=now() + days * DAY, **({'reminded': now()} if reminder else {}))
            log(request, words + '. They have until ' + day(request['due_at']) + '.')
            done.append(ref)
    return done + clear_mail(state, lambda item: item['ref'] in refs)


def send_all(state, limit=20, password=None):
    """Send what is waiting: follow-ups first, then first letters, up to the limit. Each one is recorded the moment
    the mail server accepts it and the record is saved, so stopping half way never sends anything twice.
    An address the server refuses is a bounce, as if they had written back, and never holds up the rest."""
    profile = need_profile(state)
    items, done = unsent(state), []
    items = [i for i in items if i['label'] != 'request'] + [i for i in items if i['label'] == 'request'][:limit]

    def accepted(item, bounced=False):
        request = state['requests'][item['ref']]
        if bounced:  # as a bounce reply: their form if they have one, otherwise the address is dead
            clear_mail(state, lambda m: m['ref'] == item['ref'], sent=False)
            request.update(state='form', via='form', body=form_text(profile, request['law'], item['ref'])) if form_url(state['brokers'][request['broker']]) else request.update(state='bounced')
            log(request, 'Bounced: ' + item['to'] + ' does not exist.')
            done.append(item['ref'] + ' (bounced: ' + item['to'] + ' does not exist)')
        elif item['label'] == 'request':
            mark_sent(state, [item['ref']])
            done.append(item['ref'])
        else:
            done.extend(clear_mail(state, lambda m: m['ref'] == item['ref'] and m['label'] == item['label']))
        save(state)

    try:
        smtp_send(profile, items, password, accepted)
    except (OSError, smtplib.SMTPException) as problem:
        if done:
            raise Oops(str(len(done)) + ' sent and recorded, then it stopped: ' + explain(problem) + ' Run "send" again for the rest; nothing will be sent twice.')
        raise
    return done


# What a broker's reply usually means. Checked in this order; the first match wins.
REPLY_RULES = [
    ('bounced', r'\b(?:undeliverable|delivery (?:status notification|has failed|failed|incomplete)|could ?n[o\']t be delivered|address (?:not found|couldn\'?t be found)|mailbox (?:unavailable|not found|is full)|user unknown|no such (?:user|recipient|address)|recipient address rejected|mailer-daemon)\b'),
    ('done', r'\b(?:has|have) been (?:deleted|removed|erased|suppressed|opted out|processed|completed)\b|\b(?:we have|we\'ve) (?:deleted|removed|erased|suppressed|completed|processed|opted you out)\b|\bsuccessfully (?:deleted|removed|opted|processed)\b|\brequest (?:is|has been) complete'),
    ('click_link', r'\b(?:click|follow|open|use) (?:on )?(?:the|this) (?:link|button)\b|\bverification (?:link|code)\b|\b(?:verify|confirm) your e-?mail\b'),
    ('wants_id', r'\b(?:government[- ]issued|photo id|driver\'?s licen[cs]e|passport|identity document|proof of identity|copy of (?:your )?id|notari[sz]ed|power of attorney)\b'),
    ('wants_details', r'\b(?:additional|more|further) (?:information|details|identifiers)\b|\b(?:insufficient|not (?:have )?(?:sufficient|enough)|(?:do|does) not have (?:sufficient|enough)) information\b|\bplease (?:provide|reply with|send)\b[^.!?]{0,80}\b(?:date of birth|address|phone|full name)\b'),
    ('no_record', r'\b(?:found no|did not (?:locate|find)|(?:were|are) unable to (?:locate|find)|could not (?:find|locate)|no records? (?:matching|found|were found|was found))\b[^.!?]{0,120}\b(?:records?|information|data|match)|\b(?:have|has|hold|holds) no (?:personal )?(?:records?|data|information)\b|\b(?:provided|returned|produced) no (?:results|matches)\b|\b(?:do|does) not (?:have|hold) (?:any )?(?:records?|data|(?:personal )?information)\b[^.!?]{0,60}\b(?:about|on|for|matching|associated)\b'),
    ('moved', r'\b(?:instead|no longer (?:monitored|used|in use|active)|not monitored|new (?:e-?mail )?address|(?:send|direct|forward|submit|resubmit) (?:your|this|the|all|any|such)\b[^.!?]{0,60}\bto)\b[^!?]{0,260}?[\w.+-]+@[\w-]+\.\w'),
    ('use_form', r'\b(?:web ?form|online form|our form|privacy (?:portal|center|request page)|opt[- ]?out (?:form|page|portal)|submit (?:your|the|a) request (?:through|via|using|at|on)|complete (?:the|our) (?:form|portal)|(?:do|does) not (?:accept|process)[^.!?]{0,60}(?:by|via|through|over) e-?mail|(?:sent|submitted|received) (?:by|via|through) e-?mail (?:are|is) not (?:processed|accepted)|not intended for privacy[- ]related requests|not monitored)\b|\b(?:please|you (?:must|need to|will need to|have to))\b[^.!?]{0,80}\b(?:use|complete|submit|fill (?:in|out))\b[^.!?]{0,60}\b(?<!contact )(?:form|portal|privacy (?:choices|cent(?:er|re)))\b|\b(?:to|can|may) (?:opt[- ]?out|submit (?:a|your) request|exercise your (?:privacy )?rights)\b[^.!?]{0,80}\b(?:visit|go to|use|using)\b|\bplease visit\b[^.!?]{0,80}\b(?:opt[- ]?out|privacy|request)'),
    ('refused', r'\b(?:unable to (?:process|verify|honou?r|complete|fulfil)|cannot (?:process|verify|honou?r|complete|fulfil)|can\'?t (?:process|verify)|(?:is|has been|are) (?:denied|declined|rejected)|we (?:deny|decline)|not (?:subject to|covered by|applicable)|does not apply|exempt)\b|\b(?:have|has) not (?:been )?(?:deleted|removed|erased|processed)\b|\bcannot be (?:deleted|removed|erased|processed|completed|honou?red)\b'),
    ('received', r'\b(?:received|receipt of|acknowledge|thank you for (?:contacting|your)|ticket|case (?:number|id)|(?:will|\'ll) (?:respond|review|process|get back|delete|remove|erase)|will be (?:deleted|removed|erased|processed|completed)|(?:aim|try|strive) to (?:respond|reply|get back)|request has been (?:successfully )?(?:submitted|logged|created))\b'
                 r'|\b(?:not (?:been )?(?:completed|processed|finished) yet|(?:stays?|remains?) open|on file|in progress|pending|under review|being (?:processed|reviewed)|will (?:email|contact|notify|update) you|will be in touch)\b'),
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
# "We have processed your request and were unable to find any data" is not a deletion: nothing was held.
NOTHING_FOUND = r'\b(?:processed|completed?)\b(?:(?!delet|remov|eras|suppress)[^!?]){0,80}?\b(?:(?:unable to|did not|could not|cannot) (?:find|locate)|found no)\b'
# "It has not been processed yet" and "we need an additional 45 days" are not refusals: a sentence that says the
# request is still open is set aside, and so is "if we are unable to verify it, we will write".
STILL_OPEN = r'[^.!?;]*\b(?:yet|pending|in progress|under review|being (?:processed|reviewed)|additional (?:time|\d+ (?:calendar |business )?days))\b[^.!?;]*'
SET_ASIDE = {'done': NOT_YET + '|' + NOTHING_FOUND, 'wants_details': IF_WE_NEED, 'refused': NOT_YET + '|' + STILL_OPEN}


# The tool rewrites its own rules. A reply it cannot read costs you one line: a few words from it and what they meant.
# From then on it reads that reply by itself. learned.json holds the rules people sent in, so everyone's copy gets smarter.
LEARNED = json.loads(Path(__file__).with_name('learned.json').read_text(encoding='utf-8')) if Path(__file__).with_name('learned.json').exists() else []


def teach(state, kind, phrase):
    phrase = ' '.join(str(phrase).lower().split())
    if kind not in MEANING or kind == 'unclear':
        raise Oops('What it meant must be one of: ' + ', '.join(k for k in MEANING if k != 'unclear') + '.')
    if not 2 <= len(phrase.split()) <= 12:
        raise Oops('Give 2 to 12 words from the reply; that was ' + str(len(phrase.split())) + '. A short piece that carries the meaning is enough.')
    if re.search(r'[\d@/]', phrase):
        raise Oops('Leave out numbers, addresses and links: a rule is meant to be shared, so it carries nothing about anyone.')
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


# Replies quote the letter they answer, and our letters name the very outcomes the rules look for: "the specific reason
# any part of this request is declined", "if you hold no record matching the details", "you have asked for an identity
# document". Read as the broker's words, a quoted reminder closes a request that is still open and a quoted answer counts
# as a second refusal. So every sentence the tool writes on a request is taken out of the reply before it is read.
def our_letters(state, request):
    """Everything this tool writes on a request, in its current words, the way a broker would quote it back."""
    profile, broker, law, ref = state['profile'], state['brokers'][request['broker']], request['law'], request['ref']
    letters = [request['subject'], request['body'], form_text(profile, law, ref), ID_WALL]
    letters += [first_letter(profile, broker, law, ref, everything)[1] for everything in (None, True, False)]
    if request.get('sent_at'):
        letters += [reminder_letter(profile, broker, law, request)[1]] + [answer_letter(profile, broker, law, request, kind)[1] for kind in ANSWERS]
        letters += [final_notice(profile, broker, law, request)[1]] if REGULATOR[law][0] else []
    return letters


def without_our_words(text, letters):
    """The reply with our sentences taken out, wherever they are quoted and however they are marked (>) or rewrapped."""
    def flat(words):
        return ' '.join(str(words).lower().replace('’', "'").split())
    reply = flat(re.sub(r'(?m)^[ \t]*(?:>[ \t]?)+', ' ', str(text)))
    for letter in letters:
        for sentence in {flat(part) for line in str(letter).splitlines() for part in re.split(r'(?<=[.!?])\s+', line)}:
            if len(sentence.split()) >= 3:  # whole sentences only, never a stray word that could be part of theirs
                reply = re.sub(r'(?<!\w)' + re.escape(sentence) + r'(?!\w)', ' ', reply)
    return reply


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
    broker, kind = state['brokers'][request['broker']], classify(without_our_words(text, our_letters(state, request)), state.get('learned', ()))
    result = {'ref': ref, 'broker': broker['name'], 'kind': kind, 'meaning': MEANING[kind], 'answer': None}
    log(request, 'Reply: ' + kind + '.')
    if kind == 'unclear':
        result['meaning'] += ' Then teach me, so I read the next one myself: teach KIND "a few words from it". KIND is one of: ' + ', '.join(k for k in MEANING if k != 'unclear') + '.'
    broker_domain = email_domain(broker.get('email'))
    moved = next((a for a in re.findall(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+', str(text).lower()) if kind == 'moved' and a != broker.get('email', '').lower() and broker_domain and email_domain(a) == broker_domain), '')
    # Their newer word makes what waits to go to them out of date (issues 49 and 50): a new excuse gets its own answer, and
    # "done", "nothing held", a bounce or a new address leaves nothing to send. "Received", a link to click or a reply
    # nobody can read changes nothing, so the mail waiting for them stays.
    out_of_date = bool(moved) or kind in ('done', 'no_record', 'bounced') or kind in ANSWERS
    if out_of_date:  # what they say now replaces it; it is set aside, never counted as sent
        clear_mail(state, lambda item: item['ref'] == ref, sent=False)
    if moved:  # only an address on the broker's own domain is believed; anything else could be anyone
        broker['email'] = moved
        request.update(state='draft', draft=write_draft(profile, moved, request['subject'], request['body'], ref, 'request'))
        result['meaning'] += ' The letter now goes to ' + moved + '. It is on your send page.'
    elif kind in ('use_form', 'bounced') and (form_url(broker) or kind == 'use_form' and form_link(text, broker, profile, ref)):
        # You are right here, so filling their form beats arguing about it by email.
        request.update(state='form', via='form', body=form_text(profile, request['law'], ref))
        if kind == 'use_form' and form_link(text, broker, profile, ref):  # the form they named, not just their home page
            request['form_url'] = form_link(text, broker, profile, ref)
        result['form'] = request_form(state, request)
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
                result['meaning'] += ' ' + REGULATOR[request['law']][1]
        else:
            subject, body = answer_letter(profile, broker, request['law'], request, kind)
            request['answers'].append(kind)
            request['state'] = 'answered'
            result['answer'] = {'to': broker['email'], 'subject': subject, 'body': body, 'draft': queue(state, profile, broker, ref, 'answer-' + kind, subject, body), 'kind': kind}
            log(request, 'Answer written (' + kind + ').')
    return result


def imap_host(profile):  # the reading server is the sending server's twin: smtp.example.com, imap.example.com
    check_sign_in(profile)
    host = os.environ.get('FDB_IMAP_HOST') or smtp_host(profile).replace('smtp', 'imap', 1)
    if not host:
        raise Oops('I do not know your provider\'s mail server. Set FDB_IMAP_HOST, or paste replies with "reply".')
    return host


def imap_day(stamp):
    """The day before a moment, as a mail server's search wants it, such as 28-Nov-2026, whatever language the computer
    speaks. A server searches by its own date for a message, in its own timezone (RFC 3501, 6.4.4), so a bounce that came
    minutes after an evening letter can carry an earlier date than the letter's. Starting a day early misses nothing."""
    moment = time.gmtime(stamp - DAY)
    return '%02d-%s-%d' % (moment.tm_mday, 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()[moment.tm_mon - 1], moment.tm_year)


# Mail domains anyone can sign up at: a reply from one says nothing about which broker sent it.
SHARED_MAIL = {'gmail.com', 'googlemail.com', 'yahoo.com', 'outlook.com', 'hotmail.com', 'live.com', 'icloud.com', 'me.com', 'aol.com', 'proton.me', 'protonmail.com', 'gmx.com', 'gmx.net', 'mail.com', 'zoho.com', 'yandex.com'}
CLOSED = ('done', 'no_record', 'refused', 'bounced')


def inbox(state, password=None, connect=imaplib.IMAP4_SSL):
    """Read the brokers' replies straight from your own mailbox, the way a mail app does: this computer to your
    provider, nobody in between. It only looks, it changes nothing there, and it asks only for mail about your requests:
    mail whose subject carries one of your references, bounces, whose copy of your letter carries one, and mail from the
    domain of a broker with an open request, when no other open request shares that domain, since many brokers write
    back without the reference; all of it from the day the letter went out. It asks the server once for the list and
    once for the senders and subjects, and downloads only the messages it reads. A reply is acted on only when it comes from the broker's
    own mail domain and names the request, or is a bounce that names the address the letter goes to now and says the
    letter failed. Mail from the broker's domain that does not name the request, such as a receipt from a company you
    are also a customer of, is listed for you to read and changes nothing."""
    profile, out, seen = need_profile(state), [], set(state.get('read', []))
    host, mine = imap_host(profile), {address.lower() for address in own_emails(profile)}
    sent = {ref: r for ref, r in state['requests'].items() if r['sent_at'] and r['state'] != 'draft'}
    domains = {}
    for ref, request in sent.items():
        domain = state['brokers'][request['broker']].get('email', '').split('@')[-1]
        if domain and request['state'] not in CLOSED and domain not in SHARED_MAIL | {a.split('@')[-1] for a in mine}:
            domains.setdefault(domain, []).append(ref)
    try:
        with connect(host, ssl_context=ssl.create_default_context()) as box:
            box.login(os.environ.get('FDB_SMTP_USER') or profile['email'], password or os.environ.get('FDB_SMTP_PASS') or '')
            box.select('INBOX', readonly=True)
            # One search for everything since the first letter went out, and three header lines of each; the matching is
            # done here. Two requests to the server however many letters are out, and a message read before is not
            # downloaded again. Nothing that came before a letter is an answer to it.
            first = min((r['sent_at'] for r in sent.values()), default=0)
            numbers = (box.search(None, 'SINCE', imap_day(first))[1][0] or b'').split() if sent else []
            wanted = []
            for start in range(0, len(numbers), 500):
                for item in box.fetch(b','.join(numbers[start:start + 500]), '(INTERNALDATE BODY.PEEK[HEADER.FIELDS (FROM SUBJECT MESSAGE-ID)])')[1]:
                    if not isinstance(item, tuple):  # a server may slip another message's flag change in
                        continue
                    head, arrived = email.message_from_bytes(item[1], policy=email.policy.default), imaplib.Internaldate2tuple(item[0])
                    sender, number = clean_email(head['From']), item[0].split()[0]
                    if (head['Message-ID'] or '').strip() in seen or sender in mine:
                        continue
                    # Most precise first: a reference in the subject, then a bounce, whose copy of the letter carries one,
                    # then the domain of a broker with an open request that no other open request shares, since many
                    # brokers write back without the reference, from the day before its letter went out.
                    ref = next((r for r in re.findall(r'req-[0-9a-f]{8}', str(head['Subject']).lower()) if r in sent), None)
                    refs = [r for r in domains.get(sender.split('@')[-1], []) if not arrived or time.mktime(arrived) >= sent[r]['sent_at'] - DAY]
                    if ref or sender.split('@')[0] in ('mailer-daemon', 'postmaster') or len(refs) == 1:
                        wanted.append((ref, number, 'subject') if ref else (None, number, 'bounce') if not refs else (refs[0], number, 'domain'))
            for ref, number, how in wanted:
                raw = next((item[1] for item in box.fetch(number, '(BODY.PEEK[])')[1] if isinstance(item, tuple)), None)
                if raw is None:  # a server may send no body: try again next time
                    continue
                message = email.message_from_bytes(raw, policy=email.policy.default)
                sender, part = clean_email(message['From']), message.get_body(('plain', 'html'))
                body = part.get_content() if part else ''
                stable = '\0'.join(str(v or '') for v in (message['From'], message['Date'], message['Subject'], body))
                ident = (message['Message-ID'] or '').strip() or ('sha256:' + hashlib.sha256(stable.encode('utf-8') if stable.strip('\0') else raw).hexdigest())
                full = (raw.decode('utf-8', 'replace') + ' '.join(str(piece.get_content()) for piece in message.walk() if piece.get_content_maintype() == 'text')).lower()  # decoded, so no line break splits an address
                bounce = how == 'bounce' or sender.split('@')[0] in ('mailer-daemon', 'postmaster') or any(piece.get_content_type() == 'message/delivery-status' for piece in message.walk())
                if ref is None:  # a bounce carries a copy of the letter's headers, and so its reference, in a part of its own
                    ref = next((r for r in re.findall(r'req-[0-9a-f]{8}', full) if r in sent), '')
                if ident in seen or sender in mine:
                    continue
                seen.add(ident)  # downloaded once, read once: a bounce of other mail, or of an old address, is not fetched again
                if not ref:
                    continue
                broker = state['brokers'][sent[ref]['broker']]
                # A bounce counts only if it names the address the letter goes to now, wherever it was found: a letter sent
                # again to a corrected address has not bounced. A server still trying ("Action: delayed") has not given up.
                if bounce and (broker.get('email') or '\0').lower() not in full:
                    continue
                text = str(message['Subject'] or '') + '\n' + (html.unescape(re.sub(r'<[^>]+>', ' ', body)) if part and part.get_content_subtype() == 'html' else body)
                actions = re.findall(r'^action:\s*([a-z]+)', full, re.M)
                if bounce and actions and 'failed' not in actions:
                    out.append({'ref': ref, 'broker': broker['name'], 'kind': 'delayed', 'answer': None, 'meaning': 'Your mail server has not delivered the letter yet and is still trying. Nothing changed; if it gives up, that bounce will be read.'})
                elif how == 'domain' and not bounce and ref not in full:
                    out.append({'ref': ref, 'broker': broker['name'], 'kind': 'unconfirmed', 'reads_as': classify(text), 'subject': str(message['Subject']), 'answer': None,
                                'meaning': 'Mail came from ' + sender + ', the broker\'s own domain, but it does not name your request, so I changed nothing: it could be about something else, such as an account you hold with them. Read it yourself; if it answers your request, paste it with "reply".'})
                elif bounce or email_domain(sender) and email_domain(sender) == email_domain(broker.get('email')):
                    out.append(read_reply(state, ref, text))
                else:
                    out.append({'ref': ref, 'broker': broker['name'], 'kind': 'stranger', 'answer': None, 'meaning': 'A reply came from ' + (sender or 'an unknown address') + ', which is not the broker\'s own address, so I changed nothing. Read it yourself; if it is theirs, paste it with "reply".'})
    except imaplib.IMAP4.error as problem:
        raise Oops('Your mailbox said no (' + str(problem)[:120] + '). It wants an app password, and mail-app access (IMAP) switched on in your email settings.')
    state['read'] = sorted(seen)
    return out


# ---------------------------------------------------------------- what their form asks for

# Companies that run privacy request forms for many brokers. A link in a broker's reply is kept, and a form page is
# read, only when it is on the broker's own domain or on one of these. Anything else (a click tracker, a link
# shortener, a stranger's site) is left alone.
FORM_HOSTS = ('onetrust.com', 'dporganizer.com', 'datagrail.io', 'ketch.com', 'transcend.io', 'securiti.ai', 'truyo.com', 'osano.com', 'trustarc.com')
GOOGLE_FORMS = re.compile(r'https://docs\.google\.com/forms/', re.IGNORECASE)

# What a field asks for, read from its label. The first match wins, so "Email address" is an email, not an address.
ASKS = [
    ('identity document', r'\b(?:government|passport|driver.?s?.licen[cs]e|national.?id|identity (?:document|card|number)|photo id|id (?:card|document|file)|social security|ssn|uniqueid|sin|in?dentification)\b|nationalid'),
    ('photo of you', r'\b(?:photo|photograph|selfie|picture|image of your face)\b'),
    ('date of birth', r'\b(?:date of birth|birth ?date|birthday|dob)\b|dateofbirth'),
    ('email', r'e-?mail'),
    ('phone number', r'\b(?:phone|telephone|mobile|cell)\b|phonenumber'),
    ('postal code', r'\b(?:zip|postal|post ?code)\b'),
    ('street address', r'\b(?:address|street)\b'),
    ('name', r'\bname\b|firstname|lastname'),
    ('city', r'\b(?:city|town|locality)\b'),
    ('region', r'\b(?:(?<!please )state(?! (?:the|what|which|why|your|any))|province|region|territor(?:y|ies)|county)\b'),  # "please state what..." is a verb
    ('country', r'\bcountry\b'),
]
# What every letter already gives a broker. A form asking for anything else is asking for more than it needs to find you.
LETTER_GIVES = {'name', 'email', 'city', 'region', 'country'}
FORM_CHOICES = ('Multiselect', 'Select', 'TextBlock')


def asks_for(label, kind=''):
    """What a question wants from you. A list to pick from only counts when it asks where you live, or for a document or photo."""
    text = ' '.join(str(label).lower().split())
    what = next((what for what, pattern in ASKS if re.search(pattern, text)), '')
    if kind == 'File':
        return what if what in ('identity document', 'photo of you') else 'file upload'
    return what if kind not in FORM_CHOICES or what in ('identity document', 'photo of you', 'region', 'country') else ''


def registered_domain(host):
    parts = str(host).lower().strip('.').split('.')
    return '.'.join(parts[-3:] if len(parts) > 2 and len(parts[-1]) == 2 and parts[-2] in ('co', 'com', 'org', 'net', 'gov', 'ac') else parts[-2:])


def form_host_allowed(url, broker):
    """A form page we may read: https, and on the broker's own domain or a known privacy form service."""
    parsed = urllib.parse.urlsplit(str(url))
    host = (parsed.hostname or '').lower()
    if parsed.scheme != 'https' or not host:
        return False
    theirs = {registered_domain(email_domain(broker.get('email')))} | {registered_domain(urllib.parse.urlsplit(web_address(broker.get(k))).hostname or '') for k in ('website', 'rights_url')}
    return bool(GOOGLE_FORMS.match(url)) or registered_domain(host) in (theirs - {''}) or any(host == h or host.endswith('.' + h) for h in FORM_HOSTS)


def form_link(text, broker, profile, ref=''):
    """The form a reply sends you to, if it names one we may read. A link carrying your email address or the request's
    reference was made for you alone, so it is never kept: following it would tell them you read their mail."""
    text = html.unescape(str(text))
    mine = [v.strip().lower() for v in ','.join(filter(None, (profile.get('email'), profile.get('email2'), ref))).split(',') if v.strip()]
    best, score = '', -1
    for found in re.finditer(r'https://[^\s"<>\'\])]+', text):
        url = found.group(0).rstrip('.,;:!?')
        if not form_host_allowed(url, broker) or any(v in urllib.parse.unquote(url).lower() for v in mine):
            continue
        before = text[max(0, found.start() - 120):found.start()].lower()
        points = 3 * bool(re.search(r'delet|eras', before)) + bool(re.search(r'form|portal|request|privacy', before + url.lower())) - bool(re.search(r'opt.?out|unsubscribe', before))
        if points > score:
            best, score = url, points
    return best


def read_page(url, broker):
    """Fetch one form page, the way a browser asks for it, but with no cookies and nothing about you. Redirects that
    leave the broker's domain and the form services are refused."""
    if not form_host_allowed(url, broker):
        raise Oops('That page is not on ' + broker['name'] + '\'s own website or a privacy form service, so it is not read.')
    asked = urllib.request.Request(url, headers={'User-Agent': 'fuck_data_brokers/' + VERSION + ' (reads what a privacy form asks for)', 'Accept': 'text/html,*/*'})
    with urllib.request.urlopen(asked, timeout=30) as response:  # nosec B310
        if not form_host_allowed(response.geturl(), broker):
            raise Oops('Their page sent me on to ' + (urllib.parse.urlsplit(response.geturl()).hostname or 'somewhere else') + ', which is not theirs, so I stopped.')
        return response.read(8 * 1024 * 1024).decode('utf-8', 'replace')


def onetrust_fields(page):
    """OneTrust forms carry their whole setup in the page: every question, whether it is required, the rules that show
    it, and the checks after you submit."""
    found = re.search(r'<script id="dsar-components-state" type="application/json">(.*?)</script>', page, re.DOTALL)
    if not found:
        return None
    raw = found.group(1)
    for coded, plain in (('&q;', '"'), ('&s;', "'"), ('&l;', '<'), ('&g;', '>'), ('&a;', '&')):
        raw = raw.replace(coded, plain)
    body = next((v.get('body') for k, v in json.loads(raw).items() if '/webform/' in k and isinstance(v, dict)), None)
    if not isinstance(body, dict):
        return None
    words = next((body.get('formTranslations', {}).get(code) for code in ('en-us', 'en') if body.get('formTranslations', {}).get(code)), {})
    deletion = {t['fieldName'] for t in body.get('requestTypes', []) if t.get('isSelected') and re.search(r'delet|eras', str(words.get(t['fieldName'], '')), re.IGNORECASE)}
    fields = []
    for field in body.get('formFields', []):
        if not field.get('isSelected') or field.get('isHidden') or field.get('inputType') == 'TextBlock':
            continue
        required = 'yes' if field.get('isRequired') else 'no'
        if required == 'yes' and field.get('hasVisibilityRule'):
            rules = (field.get('visibilityRules') or {}).get('rules') or []
            conditions = [c for rule in rules for c in rule.get('ruleConditions', [])]
            if rules and all(c.get('selectedField') == 'requestTypes' for c in conditions) and all(a.get('action') == 'SHOW_QUESTION' for rule in rules for a in rule.get('actions', [])):
                if not any(s.get('valueToCompareWith') in deletion for c in conditions for s in c.get('ruleSubConditions', [])):
                    continue  # shown only for other kinds of request, never for a deletion
            else:
                required = 'sometimes'
        fields.append({'label': str(words.get(field.get('fieldKey')) or field.get('fieldKey'))[:120], 'type': field.get('inputType', ''), 'required': required})
    checks = body.get('idVerification') or {}
    if any(s.get('fieldName') == 'AttachmentSubmission' and s.get('value') for s in body.get('formSettingInputs', [])):
        fields.append({'label': 'Attach a file', 'type': 'File', 'required': 'no'})
    return {'made_with': 'OneTrust', 'fields': fields, 'email_check': bool(checks.get('EmailVerification')), 'phone_check': bool(checks.get('EnablePhoneNumberVerification')),
            'id_check': bool(checks.get('IdVerificationEnabled')) and 'NoVerificationApplied' not in (checks.get('DefaultIdVerification') or [])}


def google_form_fields(page):
    """A Google Form lists its questions in the page. Questions after the first section may be skipped, depending on
    the answers, so there they count as asked only sometimes."""
    found = re.search(r'FB_PUBLIC_LOAD_DATA_\s*=\s*(\[.*?\]);\s*</script>', page, re.DOTALL)
    if not found:
        return None
    fields, section = [], 0
    for item in json.loads(found.group(1))[1][1] or []:
        if item[3] == 8:
            section += 1
        if item[3] in (6, 8, 11, 12) or len(item) < 5 or not item[4]:
            continue
        required = bool(item[4][0][2]) if len(item[4][0]) > 2 else False
        fields.append({'label': ' '.join(str(item[1] or '').split())[:120], 'type': 'File' if item[3] == 13 else 'Select' if item[3] in (2, 3, 4, 5, 7) else 'Text',
                       'required': ('sometimes' if section else 'yes') if required else 'no'})
    return {'made_with': 'Google Forms', 'fields': fields, 'email_check': False, 'phone_check': False, 'id_check': False}


class FormReader(html.parser.HTMLParser):
    """The questions of a plain web form: each input, box and list, its label, and whether it must be filled."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.labels, self.controls, self.label, self.text = {}, [], None, []

    def handle_starttag(self, tag, attrs):
        a = {k: v or '' for k, v in attrs}
        if tag == 'label':
            self.label, self.text = a.get('for', ''), []
        elif tag == 'span' and 'required' in a.get('class', '') and self.label is not None:
            self.text.append('*')
        elif tag in ('input', 'select', 'textarea') and a.get('type', '').lower() not in ('hidden', 'submit', 'button', 'reset', 'image', 'search'):
            self.controls.append({**a, 'tag': tag, 'inside': self.label if self.label is not None else None})

    def handle_data(self, data):
        if self.label is not None:
            self.text.append(data)

    def handle_endtag(self, tag):
        if tag == 'label' and self.label is not None:
            self.labels[self.label or str(len(self.controls)) + '+'] = ' '.join(''.join(self.text).split())
            self.label = None


def html_form_fields(page):
    reader = FormReader()
    reader.feed(page)
    fields, seen = [], set()
    for control in reader.controls:
        label = reader.labels.get(control.get('id', '')) or (reader.labels.get(str(reader.controls.index(control)) + '+') if control['inside'] == '' else '') \
            or control.get('aria-label') or control.get('placeholder') or control.get('name', '')
        name = control.get('name') or label
        if not label or name in seen or control.get('type', '').lower() in ('radio', 'checkbox'):
            continue
        seen.add(name)
        required = 'required' in control or control.get('aria-required') == 'true' or '*' in label or '(required)' in label.lower()
        fields.append({'label': label.replace('*', '').replace('(Required)', '').strip()[:120], 'type': 'File' if control.get('type', '').lower() == 'file' else 'Text', 'required': 'yes' if required else 'no'})
    return {'made_with': 'a plain web form', 'fields': fields, 'email_check': False, 'phone_check': False, 'id_check': False} if fields else None


def check_form(url, broker, read=None):
    """Read their form and say what it would take from you, compared with what your letter already gave them.
    Nothing is filled in or sent; the page is only read."""
    page = (read or read_page)(url, broker)
    form = onetrust_fields(page) or google_form_fields(page) or html_form_fields(page)
    if not form:
        return {'url': url, 'made_with': 'unknown', 'fields': [], 'needs': [], 'may_need': [], 'optional': [], 'checked': day(now()),
                'meaning': 'Their form is built by scripts as it opens, so its questions cannot be read from here. Open it and look before you type anything.'}
    for field in form['fields']:
        field['asks'] = asks_for(field['label'], field['type'])
        if field['required'] == 'yes' and re.search(r'\bagent\b|authori[sz]|on (?:someone|somebody)(?: else)?.s behalf|behalf of', field['label'], re.IGNORECASE):
            field['required'] = 'sometimes'  # asked of someone acting for you, not of you
    beyond = lambda level: sorted({f['asks'] for f in form['fields'] if f['required'] == level and f['asks'] and f['asks'] not in LETTER_GIVES})
    needs, may_need = beyond('yes'), [a for a in beyond('sometimes') if a not in beyond('yes')]
    optional = [a for a in beyond('no') if a not in needs + may_need]
    if form['id_check']:
        needs = sorted(set(needs) | {'identity document'})
    words = ['Made with ' + form['made_with'] + '.']
    if needs:
        words.append('It insists on: ' + ', '.join(needs) + '. Your letter did not give them ' + ('that' if len(needs) == 1 else 'those') + '. ' +
                     ('A document or a photo of you is a wall: run "noid" for this request instead. ' if 'identity document' in needs or 'photo of you' in needs else '') +
                     'You can leave it: your request by email stands.')
    else:
        words.append('It needs nothing your letter did not already give them.')
    if may_need:
        words.append('Depending on your answers it may also ask for: ' + ', '.join(may_need) + '.')
    if optional:
        words.append('Leave these empty, they are optional: ' + ', '.join(optional) + '.')
    words += ['It sends a link to your email to confirm.'] * form['email_check'] + ['It wants to confirm your phone number.'] * form['phone_check']
    return {'url': url, 'made_with': form['made_with'], 'fields': form['fields'], 'needs': needs, 'may_need': may_need, 'optional': optional,
            'email_check': form['email_check'], 'phone_check': form['phone_check'], 'checked': day(now()), 'meaning': ' '.join(words)}


def request_form(state, request):
    """The form for this request: the one their reply named, or their privacy page."""
    return request.get('form_url') or form_url(state['brokers'][request['broker']])


def form_check(state, ref, url=''):
    """Read the form for a request (or another page of the same broker's that you give) and keep what it asks for with the request."""
    request = state['requests'].get(str(ref or '').strip())
    if not request:
        raise Oops('No request with reference ' + str(ref) + '.')
    broker = state['brokers'][request['broker']]
    url = str(url or '').strip() or request_form(state, request)
    if not url:
        raise Oops(broker['name'] + ' has no form page on record. Give its address.')
    try:
        found = check_form(url, broker)
    except (urllib.error.URLError, OSError, ValueError) as problem:
        raise Oops('Their form could not be read: ' + (str(getattr(problem, 'reason', '') or problem) or type(problem).__name__)[:160]) from None
    request['form_check'] = {k: found[k] for k in ('url', 'made_with', 'needs', 'may_need', 'optional', 'checked', 'meaning')}
    log(request, 'Form read: ' + (', '.join(found['needs']) or 'nothing') + ' beyond what the letter gave.')
    return {'ref': request['ref'], 'broker': broker['name'], **found}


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
                         ('That is a refusal. Complain to ' + regulator + '. ' + how if regulator else how))
    return result


SILENCE_DAYS, AGAIN_DAYS = 14, 180


def chase(state):
    """Reminders for brokers that went quiet, and where to complain about the ones that refused twice or never answered."""
    profile, out, skipped = need_profile(state), {'reminders': [], 'complaints': []}, set(state.get('skip', []))
    for request in [r for r in state['requests'].values() if r['broker'] not in skipped]:  # a broker you skip is never written to
        broker, waiting = state['brokers'][request['broker']], request['state'] in ('sent', 'acknowledged', 'answered')
        if waiting and request['due_at'] and request['due_at'] < now() and not request.get('reminded'):
            subject, body = reminder_letter(profile, broker, request['law'], request)
            if broker.get('email'):
                request['reminded'] = now()
                log(request, 'Reminder written.')
                out['reminders'].append({'ref': request['ref'], 'broker': broker['name'], 'to': broker['email'], 'subject': subject, 'body': body,
                                         'draft': queue(state, profile, broker, request['ref'], 'reminder', subject, body)})
            elif request_form(state, request):
                request.update(state='form', via='form', body=body, reminded=now())
                log(request, 'Reminder placed on your forms page.')
                out['reminders'].append({'ref': request['ref'], 'broker': broker['name'], 'form': request_form(state, request), 'body': body})
            continue
        regulator, how = REGULATOR[request['law']]
        why = ('refused twice and ignored the final notice' if 'final_notice' in request['answers'] and request.get('notice_due', 0) < now() and request['state'] not in ('done', 'no_record') else
               ('never answered' if request['state'] == 'sent' else 'did not carry it out') + ', even after a reminder' if waiting and request.get('reminded') and request['reminded'] + SILENCE_DAYS * DAY < now() else WALL_WHY if request['state'] == 'id_wall' else '')
        if why and regulator:
            out['complaints'].append({'ref': request['ref'], 'broker': broker['name'], 'why': why, 'regulator': regulator, 'how': how,
                                      'include': 'A screenshot of the form demanding the document, and the address of that page.' if why == WALL_WHY else
                                      'Your original request (' + day(request['sent_at']) + '), anything the broker wrote back, and your reminder or final notice.'})
    return out


def routine(state, limit=20, send=False, read=False):
    """Everything that needs no decision from you, in one go: refresh the broker list, write the next letters,
    write reminders for brokers that are late, rebuild your pages, and send if you asked for that. Safe to run
    as often as you like and built to be put on a schedule; it never writes to the same broker twice."""
    need_profile(state)
    done = {'new_brokers': 0, 'letters_written': 0, 'forms_waiting': 0, 'reminders_written': 0, 'complaints_ready': 0, 'sent': [], 'notes': []}
    try:
        done['new_brokers'] = load_brokers(state)['new']
    except Exception as problem:  # the list you already have is still good
        done['notes'].append('The broker list was not refreshed: ' + (str(problem) or type(problem).__name__)[:120])
    done['letters_written'] = len(prepare(state, limit))
    prepare_forms(state, limit)
    if read:
        try:
            done['notes'].append(str(len(inbox(state))) + ' new replies read from your mailbox.')
        except (Oops, OSError) as problem:
            done['notes'].append('Your mailbox was not read: ' + str(problem)[:200])
    chased = chase(state)
    done['forms_waiting'] = sum(1 for r in state['requests'].values() if form_waiting(r))
    done['reminders_written'], done['complaints_ready'] = len(chased['reminders']), len(chased['complaints'])
    done['waiting_to_send'], done['send_page'], done['forms_page'] = len(unsent(state)), write_send_page(state), write_forms_page(state)
    if send:
        if not os.environ.get('FDB_SMTP_PASS'):
            done['notes'].append('Nothing was sent: set FDB_SMTP_PASS to your app password to send on a schedule, or open the send page.')
        else:
            done['sent'] = send_all(state, max(limit, 20))  # letters already waiting go out whatever today's limit for new ones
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
    ('fdb_setup', 'Save who the person is. Ask for their name, email and legal jurisdiction. Offer the optional fields; never guess any value. place is one of: ' + ', '.join(PLACES) + '.',
     {'name': 'Full legal name', 'email': 'Their own email address; brokers reply here, and letters are sent from it', 'email2': 'Optional second email brokers may also hold; leave out if none', 'city': 'Optional city, town, village or other locality', 'region': 'Optional county, state, province or other local equivalent, if applicable', 'country': 'Optional country or territory', 'place': 'Legal jurisdiction used for the request'},
     ['name', 'email', 'place']),
    ('fdb_import_brokers', 'Get the broker list: the California, Oregon and Texas data broker registries, companies reported and checked against their own pages, and big platforms.', {}, []),
    ('fdb_add_broker', 'Add one broker by hand. Use only a privacy email address published on the broker\'s own site.', {'name': 'Broker name', 'email': 'Privacy email address', 'website': 'Website'}, ['name', 'email']),
    ('fdb_find_brokers', 'Look through the broker list by name. Use it to show the person who is on the list before any letter is written.', {'text': 'Part of a broker name; leave out to see the first 50'}, []),
    ('fdb_skip_brokers', 'Leave out every broker whose name contains the text, so it is never written to. The person decides who gets a letter. Set undo to "yes" to put them back. '
     'Given a request reference instead, it sets aside the answer, reminder or notice waiting to go for that request, without recording it as sent.', {'text': 'Part of a broker name, or a request reference', 'undo': '"yes" to stop skipping them'}, ['text']),
    ('fdb_write_letters', 'Write deletion and opt-out letters for brokers not yet asked. Returns each letter and its draft file. Sends nothing. Letters include the name and email address, plus any second email, locality, region and country or territory supplied.', {'limit': 'How many (default 20)', 'match': 'Only brokers whose name contains this text'}, []),
    ('fdb_forms', 'For brokers that answered "use our form", or publish no email address: returns each broker\'s own form page and the exact values to enter. If you have a browser tool you may open the page and fill the fields while the person watches; the person completes any CAPTCHA and presses submit themselves. Enter only the values given. Never upload an identity document. Afterwards call fdb_mark_sent.', {'limit': 'How many (default 10)', 'match': 'Only brokers whose name contains this text'}, []),
    ('fdb_check_form', 'Before the person fills a broker\'s form: read the form page and say what it asks for, compared with what their letter already gave (name, email, city, region, country). '
     'The tool fetches the page itself, with no cookies and nothing about the person, and only from the broker\'s own website or a known privacy form service; you need not open it. It fills in and submits nothing. '
     'Tell the person what is required, what they can leave empty, and whether the form is worth their time.', {'ref': 'Request reference', 'url': 'Optional: another page of the same broker\'s form, if the one on record is wrong'}, ['ref']),
    ('fdb_form_demands_id', 'Call this when a broker\'s form will not go through without a photo of the person\'s identity document. Never upload one. The request carries on by email, or the tool says where to complain.', {'ref': 'Request reference'}, ['ref']),
    ('fdb_send', 'Send the written letters through the person\'s own free mailbox. Needs FDB_SMTP_PASS set to an app password. Ask the person before sending. Without it, give them the send page from fdb_write_letters.', {'limit': 'How many (default 20)'}, []),
    ('fdb_mark_sent', 'Record that the person sent these letters themselves.', {'refs': 'Comma-separated references, or "all"'}, ['refs']),
    ('fdb_check_inbox', 'Read the brokers\' replies from the person\'s own mailbox, the way a mail app does. It only looks: the inbox is opened read-only, messages are not marked as read, '
     'and only mail about their requests is read: mail whose subject carries one of their references, and, from the day the letter went out, bounces of their letters and mail from the domain of a broker with an open request. A reply from the broker\'s own mail domain that names the request, and a bounce that names the address the letter goes to now, are read as fdb_read_reply would, and any answer is written, not sent; '
     'mail from their domain that does not name the request, a delivery delay, and a reply from any other address change nothing and are listed for the person to read. Needs FDB_SMTP_PASS. Never click links in a reply and never send an identity document.', {}, []),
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
        drafts = [r['ref'] for r in state['requests'].values() if r['state'] == 'draft' and r.get('via') != 'form']
        return mark_sent(state, drafts) + clear_mail(state, lambda item: True)
    return mark_sent(state, refs)


def call_tool(name, args):
    state = load()
    simple = {
        'fdb_status': lambda: status(state), 'fdb_import_brokers': lambda: {**load_brokers(state), 'credit': REGISTRY_CREDIT},
        'fdb_add_broker': lambda: {'added': add_broker(state, args.get('name', ''), args.get('email', ''), args.get('website', ''))},
        'fdb_find_brokers': lambda: find_brokers(state, args.get('text', '')), 'fdb_form_demands_id': lambda: form_demands_id(state, args.get('ref', '')), 'fdb_check_form': lambda: form_check(state, args.get('ref', ''), args.get('url', '')),
        'fdb_skip_brokers': lambda: skip_brokers(state, args.get('text', ''), str(args.get('undo', '')).strip().lower() in ('yes', 'true', '1')),
        'fdb_mark_sent': lambda: {'marked_sent': record_sent(state, [r.strip() for r in str(args.get('refs', '')).split(',') if r.strip()])},
        'fdb_read_reply': lambda: read_reply(state, str(args.get('ref', '')).strip(), args.get('text', '')),
        'fdb_routine': lambda: routine(state, int(args.get('limit') or 20), read=str(args.get('read_inbox', '')).strip().lower() in ('yes', 'true', '1')),
        'fdb_more': lambda: {'steps': more(state)}, 'fdb_apps': lambda: {'platforms': apps(state, args.get('text', ''))}, 'fdb_teach': lambda: teach(state, str(args.get('kind', '')).strip(), args.get('phrase', '')),
    }
    if name in simple:
        out = simple[name]()
    elif name == 'fdb_chase':
        out = chase(state)
        out['send_page'] = write_send_page(state)
        if any(item.get('form') for item in out['reminders']):
            out['forms_page'] = write_forms_page(state)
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
        out = {'forms': [{'ref': r['ref'], 'broker': state['brokers'][r['broker']]['name'], 'form_page': request_form(state, r), **({'what_it_asks': r['form_check']['meaning']} if r.get('form_check') else {}),
                          'enter': {**{key: profile[key] for key in ('name', 'email', 'email2', 'city', 'region', 'country') if key in profile}, 'request_text': r['body']}}
                         for r in state['requests'].values() if form_waiting(r)],
               'page_for_the_person': write_forms_page(state)}
    elif name == 'fdb_check_inbox':
        if not os.environ.get('FDB_SMTP_PASS'):
            raise Oops('Reading the mailbox from here needs FDB_SMTP_PASS set to an app password, which only the person can create. Without it, ask them to paste each reply and use fdb_read_reply.')
        found = inbox(state)
        out = {'new_replies': len(found), 'replies': found}
        if any(item['answer'] for item in found):
            out.update(send_page=write_send_page(state), next='Answers are written, not sent. Show them to the person and ask before fdb_send.')
    elif name == 'fdb_send':
        if not os.environ.get('FDB_SMTP_PASS'):
            raise Oops('Sending from here needs FDB_SMTP_PASS set to an app password, which only the person can create. Without it, give them the send page: ' + write_send_page(state))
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


# ---------------------------------------------------------------- manual mode, for humans

BANNER = '''
  Fuck Data Brokers
  Because "We value your privacy" is the funniest thing a data broker ever wrote.
'''


class QuitRequested(Exception):
    """The user confirmed that they want to leave the interactive session."""


def confirm_quit():
    try:
        return input('Are you sure you want to quit? [y/N] ').strip().lower() in ('y', 'yes')
    except (KeyboardInterrupt, EOFError):
        return False


def read_windows_prompt(prompt, secret):
    """Let the console edit Unicode text, waking immediately on Ctrl+Q."""
    import ctypes
    import msvcrt
    from ctypes import wintypes

    class ReadControl(ctypes.Structure):
        _fields_ = [(name, wintypes.DWORD) for name in
                    ('length', 'initial_chars', 'wakeup_mask', 'control_state')]

    console = ctypes.WinDLL('kernel32', use_last_error=True)
    handle = wintypes.HANDLE(msvcrt.get_osfhandle(sys.stdin.fileno()))
    mode = wintypes.DWORD()
    if not console.GetConsoleMode(handle, ctypes.byref(mode)):
        raise ctypes.WinError(ctypes.get_last_error())
    # ENABLE_LINE_INPUT preserves editing keys. Disable ENABLE_ECHO_INPUT for passwords.
    read_mode = (mode.value | 2) & ~4 if secret else mode.value | 2 | 4
    answer = ''
    while True:
        print(prompt + ('' if secret else answer), end='', flush=True)
        initial = answer.encode('utf-16-le')
        buffer = ctypes.create_unicode_buffer(len(initial) // 2 + 4096)
        ctypes.memmove(buffer, initial, len(initial))
        control = ReadControl(ctypes.sizeof(ReadControl), len(initial) // 2, 1 << 17, 0)
        count = wintypes.DWORD()
        if not console.SetConsoleMode(handle, read_mode):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            chunks = bytearray()
            while True:
                if not console.ReadConsoleW(handle, buffer, len(buffer), ctypes.byref(count), ctypes.byref(control)):
                    raise ctypes.WinError(ctypes.get_last_error())
                if not count.value:
                    raise EOFError
                chunks.extend(ctypes.string_at(buffer, count.value * 2))
                if count.value < len(buffer) or buffer[count.value - 1] in ('\r', '\n', '\x11'):
                    break
                control.initial_chars = 0
        finally:
            console.SetConsoleMode(handle, mode.value)
        answer = chunks.decode('utf-16-le')
        if answer.startswith('\x1a'):
            raise EOFError
        if '\x11' in answer:
            answer = answer.replace('\x11', '')
            print()
            if confirm_quit():
                raise QuitRequested
        else:
            if secret:
                print()
            return answer.rstrip('\r\n')


def read_prompt(prompt, secret=False):
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return getpass.getpass(prompt) if secret else input(prompt)

    if os.name == 'nt':
        return read_windows_prompt(prompt, secret)

    # Read one key at a time so Ctrl+Q works before Enter, including in a password field.
    from contextlib import contextmanager

    @contextmanager
    def keys():
        import termios
        import tty
        fd = sys.stdin.fileno()
        original = termios.tcgetattr(fd)
        try:
            tty.setcbreak(fd)
            mode = termios.tcgetattr(fd)
            mode[0] &= ~termios.IXON
            termios.tcsetattr(fd, termios.TCSANOW, mode)
            # Byte by byte from the descriptor itself: a text reader would swallow the rest of an arrow key's escape
            # sequence into its own buffer, where select() below cannot see it, and "[D" would land in the answer.
            import codecs
            decode = codecs.getincrementaldecoder(sys.stdin.encoding or 'utf-8')('replace').decode

            def key():
                while True:
                    byte = os.read(fd, 1)
                    text = decode(byte) if byte else ''
                    if text or not byte:  # one whole character, or '' at the end of input
                        return text
            yield key
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, original)

    answer = []
    while True:
        print(prompt + ('' if secret else ''.join(answer)), end='', flush=True)
        with keys() as key:
            while True:
                ch = key()
                if ch in ('\r', '\n'):
                    print()
                    return ''.join(answer)
                if ch == '\x11':
                    print()
                    break
                if ch == '\x03':
                    raise KeyboardInterrupt
                if ch in ('', '\x04', '\x1a'):
                    raise EOFError
                if ch == '\x1b':
                    import select
                    if select.select([sys.stdin], [], [], .03)[0] and key() in ('[', 'O'):
                        while True:
                            tail = key()
                            if not tail or '@' <= tail <= '~':
                                break
                elif ch in ('\b', '\x7f') and answer:
                    answer.pop()
                    if not secret:
                        print('\b \b', end='', flush=True)
                elif ch.isprintable() or ch in ('\u200c', '\u200d', '\u00a0', '\u202f'):
                    answer.append(ch)
                    if not secret:
                        print(ch, end='', flush=True)
        if confirm_quit():
            raise QuitRequested


def ask(prompt, default=''):
    answer = read_prompt(prompt + (' [' + default + ']' if default else '') + ': ').strip()
    return answer or default


def show(value):
    print(json.dumps(value, indent=1, ensure_ascii=False))


def menu_number(text, maximum):
    """Accept decimal digits from any script without converting unbounded input."""
    if not text.isdecimal():
        return None
    number = 0
    for digit in text:
        number = number * 10 + int(digit)
        if number > maximum:
            return None
    return number


def pick_place(default):
    keys = list(PLACES)
    print('Which location should the tool use for your request? Choose Anywhere else for a general privacy-policy request.')
    for number, key in enumerate(keys, 1):
        print('   ' + str(number) + '. ' + PLACES[key][0])
    while True:
        answer = ask('Pick a number', str(keys.index(default) + 1 if default in keys else len(keys))).lower()
        if answer in ('/back', '/forward'):
            return answer
        number = menu_number(answer, len(keys))
        if number:
            return keys[number - 1]
        for key in keys:
            if answer in (key, PLACES[key][0].lower()):
                return key
        print('Pick one number from the list. If you move around, pick where you live most of the year. Not sure? Pick ' + str(len(keys)) + '.')


def region_prompt(country):
    country = ' '.join(country.casefold().replace('.', '').split())
    if country in ('uk', 'gb', 'gbr', 'united kingdom', 'great britain', 'england',
                   'scotland', 'wales', 'northern ireland',
                   'united kingdom of great britain and northern ireland'):
        return 'County or local area'
    if country in ('us', 'usa', 'united states', 'united states of america', 'au', 'aus', 'australia'):
        return 'State or territory'
    if country in ('ca', 'can', 'canada'):
        return 'Province or territory'
    if country in ('jp', 'jpn', 'japan', '日本'):
        return 'Prefecture'
    return 'County, province, state or other region'


def do_setup(state):
    old = dict(state.get('profile') or {})
    print('\nWhose details should the brokers remove? Your answers are saved on this computer.')
    print('When you send a request, the broker receives the details in that letter.')
    print('Enter to continue | Ctrl+Q to quit')
    print('Location details are optional. Leave them blank if they do not apply, or type - to clear a saved value.')
    fields = [('name', 'Your full legal name'), ('email', 'Your email address (brokers reply here)'),
              ('email2', 'Another email brokers may have (optional; - to clear)'),
              ('country', 'Country or territory (optional)'), ('city', 'Town, city, village or other locality (optional)'),
              ('region', ''), ('place', '')]
    index = 0
    while True:
        field, label = fields[index]
        if index == 1:
            print('/back for the previous field | /forward to keep an answer')
        if field == 'region':
            label = region_prompt(old.get('country', '')) + ' (optional)'
        default = old.get(field, '')
        answer = pick_place(default) if field == 'place' else ask(label, default)
        if answer.lower() == '/back':
            if index == 0:
                print('This is the first field.')
            index = max(0, index - 1)
            continue
        if answer.lower() == '/forward':
            if field not in old:
                print('Answer this field first, or press Enter to leave an optional field blank.')
                continue
        else:
            old[field] = '' if field in ('city', 'region', 'country', 'email2') and answer == '-' else answer
        index += 1
        if index < len(fields):
            continue
        index = 0
        try:
            set_profile(state, old['name'], old['email'], old['city'], old['region'], old['country'], old['place'], '' if old['email2'].strip() == '-' else old['email2'])
            break
        except Oops as problem:
            print('\n' + str(problem) + ' Try again; press Enter to keep an answer.\n')
    print('Saved. No street address, no birthday, no ID. They get the minimum.' + '\nLetters will list both email addresses so brokers can find either one.' * ('email2' in state['profile']))
    if old['place'] == 'california':
        print('\n' + DROP_TIP)


def do_import(state):
    print('\nLoading brokers and platforms from public registries and reviewed sources...')
    result = load_brokers(state)
    print('Loaded {in_registry:,} entries from {from}.'.format(**result))
    print('New to your list: {new:,} | With an email address: {with_email:,} | Removed: {dropped:,}'.format(**result))
    print(REGISTRY_CREDIT)


BROKER_REGIONS = {
    'Africa': {'south_africa'},
    'Asia': {'japan', 'israel'},
    'Europe': {'eu', 'uk', 'switzerland'},
    'North America': {'california', 'us_other', 'quebec', 'canada_other', 'mexico'},
    'Oceania': {'australia'},
    'South America': {'argentina', 'brazil', 'chile', 'colombia', 'ecuador', 'peru', 'uruguay'},
}


def browse_brokers(state):
    options = list(BROKER_REGIONS) + ['Region unspecified', 'All brokers']
    print('\nChoose a region')
    for number, label in enumerate(options, 1):
        print('  {}. {}'.format(number, label))
    print('  0. Back to menu')
    while True:
        answer = ask('Region').strip().lower()
        if answer in ('0', 'b', 'back'):
            return
        number = int(answer) if len(answer) == 1 and answer.isdecimal() else 0
        if 1 <= number <= len(options):
            break
        print('Choose a region number, or 0 to go back.')

    label = options[number - 1]
    load_brokers(state)
    known_places = set().union(*BROKER_REGIONS.values())
    matches = []
    for key, broker in state['brokers'].items():
        if key.startswith('app-') or broker.get('same_as'):
            continue
        places = set(broker.get('only') or ())
        if (label == 'All brokers' or places.intersection(BROKER_REGIONS.get(label, ()))
                or (label == 'Region unspecified' and not places.intersection(known_places))):
            matches.append(broker)
    print('\n{} ({} brokers)'.format(label, len(matches)))
    for number, broker in enumerate(sorted(matches, key=lambda b: b['name'].casefold()), 1):
        contact = broker.get('email') or form_url(broker)
        print('  {}. {}{}'.format(number, broker['name'], ' | ' + contact if contact else ''))
    if label in BROKER_REGIONS:
        print('Based on recorded coverage. Brokers without a known region are under Region unspecified.')


def do_letters(state, limit=20, match=None, everything=False):
    if need_profile(state) and not state['brokers']:  # no list yet (the region menu can be left without one): get it now
        print('\nGetting the list of data brokers first...')
        load_brokers(state)
    if match is None:
        match = ask('\nWrite to every broker, or only names containing a word? (Enter for every broker)')
    made = prepare(state, limit, match, everything=everything)
    if everything and made:
        print('\nYou asked for everything. A platform that gets one of these letters is asked to close your account and delete all of it. Download your data first: run "apps".')
    if not made:
        print('\nNo new letters to write. Everyone ' + ('matching "' + match + '" ' if match else '') + 'has been asked, publishes no email address (see "forms", or "apps" for a platform), or you have no brokers yet (run "brokers").')
        return
    print('\nEach letter includes your name and email address, plus any second email, locality, region and country or territory you supplied.')
    print('\nWrote ' + str(len(made)) + ' letters. Drafts are in ' + str(home() / 'outbox') + '\n')
    for request in made[:5]:
        broker = state['brokers'][request['broker']]
        print('  ' + request['ref'] + '  ' + broker['name'] + '  <' + broker['email'] + '>')
    if len(made) > 5:
        print('  ... and ' + str(len(made) - 5) + ' more.')
    print('\nSending costs nothing. Use the free mailbox you already have. Two ways:')
    print('  1. Open this page and click one button per letter, then run "sent all":')
    print('       ' + write_send_page(state))
    print('  2. Or run "send" and let this tool send them all. ' + SMTP_HELP)
    print('\nTip: a separate free address just for this keeps their replies out of your real inbox.')


def do_forms(state, limit=10, match=''):
    prepare_forms(state, limit, match)
    waiting = [r for r in state['requests'].values() if form_waiting(r)]
    if not waiting:
        print('\nNo form-only brokers' + (' matching "' + match + '"' if match else '') + ' waiting. Either you did them all, or run "brokers" first.')
        return
    print('\n' + str(len(waiting)) + ' brokers insist on their own form. Of course they do.')
    print('Open this page. It has each form and your details ready to paste:\n  ' + write_forms_page(state))
    print('You press submit and you do the CAPTCHA. Then run "sent" with the references you finished.')
    print('If a form demands a photo of your ID, close the tab and run "noid" with its reference. The request carries on without it.')


def do_send(state, limit=20):
    if not smtp_host(need_profile(state)):  # a provider it does not know (issue #44): ask, the way it asks for the password
        host = ask('Sending (SMTP) server for ' + email_domain(state['profile']['email']) + ', from your provider\'s help pages (Enter if you do not know it)')
        if host:  # never guessed; kept for this run only, so "inbox" in the same session finds it too
            os.environ['FDB_SMTP_HOST'] = host
    check_sign_in(state['profile'])
    password = None if os.environ.get('FDB_SMTP_PASS') or not smtp_host(state['profile']) else read_prompt('App password for ' + state['profile']['email'] + ' (not saved): ', secret=True)
    done = send_all(state, limit, password)
    print(('Sent: ' + ', '.join(done) + '\nThe clock is running. They hate that.') if done else 'Nothing is waiting to be sent.')


def do_reply(state, ref=None, file=None):
    if ref and not file and not re.fullmatch(r'req-[0-9a-f]{8}', ref) and Path(ref).is_file():
        ref, file = None, ref  # they gave the file and left the reference to be found in it
    if file:
        text = Path(file).read_text(encoding='utf-8', errors='replace')
    else:
        print('Paste the reply. Finish with a line containing only a dot.')
        text = ''.join(iter(lambda: (lambda line: '' if line.strip() == '.' else line)(sys.stdin.readline()), ''))
    if not ref and not find_ref(state, text) and text.strip():
        ref = ask('Which request is this about (the req-... reference in the subject line)')
    result = read_reply(state, ref, text)
    print('\n' + result['broker'] + ': ' + result['meaning'])
    if result['answer']:
        answer = result['answer']
        print('\nYour answer is written. Reply to their email with this text. It is also on your send page:\n  ' + write_send_page(state) + '\n\n' + answer['body'])


def do_chase(state):
    out = chase(state)
    if not out['reminders'] and not out['complaints']:
        print('\nNobody to chase today. Come back when they are late. They will be late.')
    print(''.join('\nReminder for ' + item['broker'] + (' placed on your forms page.\n' if item.get('form') else ' written.\n') for item in out['reminders']), end='')
    if any(item.get('to') for item in out['reminders']):
        print('\nSend the reminders from your send page, or run "send":\n  ' + write_send_page(state))
    if any(item.get('form') for item in out['reminders']):
        print('\nSubmit the form reminders from your forms page, then run "sent" with their references:\n  ' + write_forms_page(state))
    for item in out['complaints']:
        print('\n' + item['broker'] + ' ' + item['why'] + '.\nComplain to ' + item['regulator'] + '. ' + item['how'] + '\nInclude: ' + item['include'])


def do_inbox(state):
    found = inbox(state, None if not imap_host(need_profile(state)) or os.environ.get('FDB_SMTP_PASS') else read_prompt('App password for ' + state['profile']['email'] + ' (not saved): ', secret=True))
    print('\n\n'.join(item['broker'] + ': ' + item['meaning'] for item in found) or 'No new replies.')
    if any(item['answer'] for item in found):
        print('\nYour answers are written. Send them from your send page, or run "send":\n  ' + write_send_page(state))


def do_more(state):
    print('\n' + ('\n\n'.join(more(state)) or 'Nothing checked for where you live yet. The letters are still yours to send.'))


MENU = [('setup', 'Set up or edit my details', do_setup), ('brokers', 'Browse brokers by region', browse_brokers), ('letters', 'Prepare deletion letters for review', do_letters),
        ('send', 'Send reviewed letters by email', do_send), ('forms', 'Brokers with only a web form', do_forms), ('reply', 'A broker answered. What now?', do_reply), ('chase', 'Chase the quiet ones, complain about the rest', do_chase),
        ('status', 'Where things stand', lambda state: show(status(state))), ('more', 'More you can do for free', do_more), ('inbox', 'Read their replies from my mailbox', do_inbox), ('apps', 'Social media, shops and big tech', lambda state: show(apps(state)))]


def explain(problem):
    return 'Your email provider refused that password. It wants an app password, not your normal one. ' + SMTP_HELP if isinstance(problem, smtplib.SMTPAuthenticationError) else 'That did not work: ' + str(problem)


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


# Compressed 105 x 120 luminance samples of the side-profile icon.
AGENT_LIGHT = (
    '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'
)
AGENT_GREENS = ('122418', '1a3421', '22452b', '305a37', '406e43', '51834e',
                '65965c', '7ba96c', '92bb7e', 'aacc93', 'c2dfa9', 'def3c8')


def windows_colour():
    """A Windows console draws colour and moves the cursor once asked to (Windows 10 and later; VS Code's terminal too)."""
    try:
        import ctypes
        import msvcrt
        console, mode = ctypes.WinDLL('kernel32'), ctypes.c_ulong()
        handle = msvcrt.get_osfhandle(sys.stdout.fileno())
        return bool(console.GetConsoleMode(handle, ctypes.byref(mode)) and console.SetConsoleMode(handle, mode.value | 4))  # 4: ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except (ImportError, OSError, ValueError, AttributeError):
        return False


def show_first_run_agent():
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return
    try:
        '·•●'.encode(sys.stdout.encoding or 'ascii')
        directory = home()
        if (directory / 'state.json').exists():
            return
        (directory / 'intro-seen').touch(exist_ok=False)
    except (OSError, UnicodeEncodeError):
        return

    import base64
    import math
    import shutil
    import zlib

    light = zlib.decompress(base64.b64decode(AGENT_LIGHT))
    terminal = shutil.get_terminal_size()
    scale = min(1, max(1, terminal.columns - 1) / 105, min(40, terminal.lines) / 60)
    cols, rows = max(1, round(105 * scale)), max(1, round(60 * scale))
    cells = []
    for y in range(rows):
        for x in range(cols):
            samples = [light[sy * 105 + sx]
                       for sy in range(y * 120 // rows, (y + 1) * 120 // rows)
                       for sx in range(x * 105 // cols, (x + 1) * 105 // cols)]
            mean = sum(samples) / len(samples)
            cells.append(round(mean + .45 * (max(samples) - mean)) / 255)

    bayer = (0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5)
    coverage = (0, .3, .6, 1)
    colors = ['\033[38;2;%d;%d;%dm' % tuple(bytes.fromhex(rgb)) for rgb in AGENT_GREENS]
    ansi = (os.environ.get('TERM') != 'dumb' and 'NO_COLOR' not in os.environ
            and (os.name != 'nt' or bool(os.environ.get('WT_SESSION') or os.environ.get('ANSICON')) or windows_colour()))
    try:
        if ansi:
            print('\033[?25l', end='')
        for frame in range(36 if ansi else 1):
            fade = min(1, frame / 8, (35 - frame) / 8) if ansi else 1
            fade = fade * fade * (3 - 2 * fade)
            output = []
            last = None
            for y in range(rows):
                line = []
                for x in range(cols):
                    distance = (x / cols + .22 * y / rows - ((frame - 8) / 19 * 1.8 - .4)) / .10
                    peak = min(1, cells[y * cols + x] * (1 + .42 * math.exp(-distance ** 2)))
                    level = fade * .95 * peak ** .85
                    step = max(0, min(3, math.floor(level * 3 + bayer[y % 4 * 4 + x % 4] / 16 + .03)))
                    if ansi and step:
                        gain = min(1, (level + .06) / coverage[step])
                        ink = round(11 * math.sqrt(peak) * (.3 + .7 * gain))
                        if ink != last:
                            line.append(colors[ink])
                            last = ink
                    line.append(' ·•●'[step])
                output.append(''.join(line))
            # Redraw only the logo's own lines, leaving the final frame in scrollback.
            prefix = ('\033[%dA' % (rows - 1) if rows > 1 else '') + '\r' if frame else ''
            print(prefix + '\n'.join(output), end='' if ansi else '\n', flush=True)
            if ansi and frame < 35:
                time.sleep(.08)
        if ansi and rows > 1:
            print('\033[%dA' % (rows - 1), end='')
    finally:
        if ansi:
            print('\r\033[0m\033[?25h', end='', flush=True)


def menu():
    try:
        show_first_run_agent()
    except KeyboardInterrupt:  # Ctrl+C skips the intro, not the tool; its own finally gives the cursor back
        print()
    print(BANNER)
    pages = ((0, 4, 'Get started'), (4, 8, 'Manage requests'), (8, len(MENU), 'More tools'))
    page = 0
    while True:
        start, end, title = pages[page]
        print('\n' + title + ' (' + str(page + 1) + '/' + str(len(pages)) + ')')
        for number in range(start, end):
            print('  ' + str(number + 1) + '. ' + MENU[number][1])
        navigation = 'B. Back   ' * (page > 0) + 'F. Forward   ' * (page < len(pages) - 1)
        print('  ' + navigation + '0. Quit (Ctrl+Q)')
        try:
            choice = read_prompt('Choose an option: ').strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        number = menu_number(choice, len(MENU))
        if number == 0 or choice in ('q', 'quit'):
            if confirm_quit():
                return
            continue
        if choice in ('b', 'back', 'f', 'forward'):
            target = page + (-1 if choice in ('b', 'back') else 1)
            if 0 <= target < len(pages):
                page = target
            else:
                print('Already on the ' + ('first' if target < 0 else 'last') + ' page.')
            continue
        if number is None:
            print('Choose a listed number' + ''.join(', ' + key for key, shown in (('B', page > 0), ('F', page < len(pages) - 1)) if shown) + ' or 0.')
            continue
        state = load()
        attempt(lambda: MENU[number - 1][2](state), '\n')
        save(state)


# Every command: its name, what it does, and what it takes.
COMMANDS = [
    ('setup', 'tell it who you are', []), ('brokers', 'download the public list of data brokers', []),
    ('add', 'add one broker by hand', [('name', {}), ('email', {}), ('website', dict(nargs='?', default=''))]),
    ('letters', 'write deletion letters as drafts', [('--limit', dict(type=int, default=20)), ('--match', dict(default='', help='only brokers whose name contains this text')), ('--everything', dict(action='store_true', help='for a platform you name with --match: ask for all of it, your account included'))]),
    ('apps', 'social media, shops and big tech: their pages, and how to write to one', [('text', dict(nargs='?', default=''))]),
    ('find', 'look through the broker list by name', [('text', dict(nargs='?', default=''))]),
    ('skip', 'never write to brokers whose name contains this text; with a req-... reference, set aside what waits to go for that request', [('text', {}), ('--undo', dict(action='store_true', help='stop skipping them'))]),
    ('noid', 'a form demanded your ID: carry the request on without it', [('ref', {})]),
    ('checkform', 'read a broker\'s form and say what it would take from you, before you fill it', [('ref', {}), ('url', dict(nargs='?', default='', help='another page of their form, if the one on record is wrong'))]),
    ('send', 'send the drafts from your own mailbox', [('--limit', dict(type=int, default=20))]),
    ('forms', 'brokers with no email: their form and your details, ready to paste', [('--limit', dict(type=int, default=10)), ('--match', dict(default='', help='only brokers whose name contains this text'))]),
    ('update-list', '(maintainers) write the bundled brokers.json', [('file', dict(nargs='?', default=str(BUNDLED_LIST))), ('--from', dict(dest='files', action='append', default=[], metavar='KEY=FILE', help='a registry file downloaded by hand, for example or=oregon.csv'))]),
    ('sent', 'record that you sent drafts yourself', [('refs', dict(nargs='+', help='references, or "all"'))]),
    ('reply', 'read a broker reply and get your answer', [('ref', dict(nargs='?', help='the req-... reference; leave out if the reply contains it')), ('file', dict(nargs='?', help='file with the reply text; otherwise paste it'))]),
    ('chase', 'reminders and complaint routes', []), ('share', 'print what you taught it, with nothing about you in it, to post as an issue', []),
    ('teach', 'it misread a reply: tell it what a few words meant, and it reads the next one itself', [('kind', {}), ('phrase', {})]),
    ('auto', 'the whole routine in one command; put it on a schedule', [('--limit', dict(type=int, default=20, help='how many new letters each run (default 20)')), ('--send', dict(action='store_true', help='also send, using the app password in FDB_SMTP_PASS')), ('--inbox', dict(action='store_true', help='also read replies from your mailbox, with the same app password'))]),
    ('inbox', 'read the brokers\' replies straight from your own mailbox; it only looks', []),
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
    done = skip_brokers(state, text, undo)
    if 'set_aside' in done:
        return print('Set aside, not sent: ' + (', '.join(done['set_aside']) or 'nothing was waiting to go for that request') + '.')
    names = done['brokers']
    print(('No longer skipping ' if undo else 'Skipping ') + str(len(names)) + ' brokers' + (': ' + ', '.join(names[:8]) + (' ...' if len(names) > 8 else '') if names else '.'))


def do_noid(state, ref):
    result = form_demands_id(state, ref)
    print('\n' + result['broker'] + ': ' + result['meaning'])
    if result.get('answer'):
        print('\nYour answer is written and on your send page:\n  ' + write_send_page(state) + '\n\n' + result['answer']['body'])


def do_checkform(state, ref, url=''):
    found = form_check(state, ref, url)
    print('\n' + found['broker'] + ': ' + found['url'] + '\n' + found['meaning'])
    for field in found['fields']:
        if field['required'] != 'no' or field['asks'] not in ('', *LETTER_GIVES):
            print('  ' + {'yes': 'required ', 'sometimes': 'sometimes', 'no': 'optional '}[field['required']] + '  ' + field['label'] + ('  (' + field['asks'] + ')' if field['asks'] else ''))


def do_auto(state, limit, send, read):
    done = routine(state, limit, send, read)
    for label, value, page in [('Brokers new to the list: ', done['new_brokers'], None), ('Letters written:         ', done['letters_written'], None), ('Reminders written:       ', done['reminders_written'], None),
                               ('Sent:                    ', sum('(bounced' not in s for s in done['sent']), None), ('Waiting for you to send: ', done['waiting_to_send'], 'send_page'), ('Forms waiting for you:   ', done['forms_waiting'], 'forms_page')]:
        print(label + str(value) + ('   ' + done[page] if page and value else ''))
    if done['complaints_ready']:
        print('Brokers to complain about: ' + str(done['complaints_ready']) + '   run "chase" to see where')
    print('\n'.join(done['notes']), end='\n' if done['notes'] else '')


def main(argv=None):
    try:
        return run_cli(argv)
    except QuitRequested:
        return 0


def run_cli(argv=None):
    parser = argparse.ArgumentParser(prog='fuck_data_brokers', description='Make data brokers delete you. Run with no command for the menu.')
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
    if args.command in (None, 'mcp', 'update-list'):
        return menu() if not args.command else mcp_serve() if args.command == 'mcp' else do_update_list(args)
    state = load()
    run = {
        'setup': lambda: do_setup(state), 'brokers': lambda: do_import(state), 'chase': lambda: do_chase(state), 'status': lambda: show(status(state)), 'more': lambda: do_more(state),
        'add': lambda: print('Added ' + add_broker(state, args.name, args.email, args.website)),
        'letters': lambda: do_letters(state, args.limit, args.match, args.everything), 'apps': lambda: show(apps(state, args.text)), 'find': lambda: do_find(state, args.text), 'skip': lambda: do_skip(state, args.text, args.undo),
        'noid': lambda: do_noid(state, args.ref), 'checkform': lambda: do_checkform(state, args.ref, args.url), 'send': lambda: do_send(state, args.limit), 'forms': lambda: do_forms(state, args.limit, args.match),
        'sent': lambda: print('Marked as sent: ' + (', '.join(record_sent(state, args.refs)) or 'nothing')), 'reply': lambda: do_reply(state, args.ref, args.file), 'auto': lambda: do_auto(state, args.limit, args.send, args.inbox), 'inbox': lambda: do_inbox(state),
        'teach': lambda: print('Learned. Rules you taught it: ' + str(teach(state, args.kind, args.phrase)['rules_you_taught']) + '. Run "share" to give them to everyone.'),
        'share': lambda: print('\n'.join(share(state)) or 'Nothing taught yet.'),
    }
    return (attempt(run[args.command]), save(state))[0]


if __name__ == '__main__':
    sys.exit(main() or 0)
