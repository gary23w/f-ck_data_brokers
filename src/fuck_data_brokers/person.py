"""You: the details a letter carries, and free official steps for where you live."""

import re

from . import errors, laws


def set_profile(state, name, email, city, region, country, place, email2='', reply_only=False, alias_domain=''):
    """reply_only: `email` is a mailbox made only for these requests, so no broker can hold it. Letters then give
    brokers only the addresses in `email2` to find you by, and ask them not to add the new address to your records.
    alias_domain: your own catch-all domain; each broker is then written from an address of its own there."""
    name = ' '.join(name.split()) if isinstance(name, str) else ''
    email, reply_only, alias_domain = str(email).strip(), reply_only is True, str(alias_domain or '').strip().lower().lstrip('@')
    others = [address.strip() for address in str(email2 or '').split(',') if address.strip()]  # brokers may hold several
    email2 = ', '.join(others)
    checks = [(any(c.isalpha() for c in name), 'Enter your full legal name as you use it.'), (all(re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', address) for address in [email] + others), 'That does not look like an email address.'),
              (email.lower() not in (address.lower() for address in others), 'The other email has to be different from the first one.'), (place in laws.PLACES, 'Where you live must be one of: ' + ', '.join(laws.PLACES)),
              (email2 or not reply_only, 'An address used only for privacy requests needs the address brokers know as the other email, so they can find you.'),
              (not alias_domain or re.fullmatch(r'([a-z0-9-]+\.)+[a-z]{2,}', alias_domain), 'That does not look like a domain, such as optout.example.com.')]
    if not all(fine for fine, _ in checks):
        raise errors.Oops(next(why for fine, why in checks if not fine))
    state['profile'] = {'name': name, 'email': email, **({'email2': email2} if email2 else {}), **({'alias_domain': alias_domain} if alias_domain else {}), 'city': ' '.join(str(city).split()), 'region': ' '.join(str(region).split()), 'country': ' '.join(str(country).split()), 'place': place, **({'reply_only': True} if reply_only else {})}
    return state['profile']


def own_emails(profile):
    return [address.strip() for address in [profile.get('email') or ''] + str(profile.get('email2') or '').split(',') if address.strip()]


LEGAL = {'inc', 'llc', 'ltd', 'pty', 'limited', 'co', 'corp', 'corporation', 'lp', 'llp', 'plc', 'gmbh', 'bv', 'sa', 'and', 'its', 'the', 'of', 'subsidiaries', 'affiliates', 'formerly'}


def for_broker(profile, broker):
    """With your own catch-all domain, each broker gets an address of its own, such as spokeo@optout.example.com, named after it: mail
    sold on from it names the broker that sold it. It is reply-only: the letter still finds you by the addresses brokers know."""
    if not profile.get('alias_domain'):
        return profile
    words = [w for w in re.findall(r'[a-z0-9]+', str(broker.get('name', '')).lower().replace('.', '')) if w not in LEGAL]
    local = '-'.join(words[:3])[:40].strip('-') or 'broker'
    return {**profile, 'email': local + '@' + profile['alias_domain'], 'email2': ', '.join(lookup_emails(profile)), 'reply_only': True}


def lookup_emails(profile):
    """The addresses a broker is given to find you by. A mailbox made only for these requests is never one of them:
    no broker can hold it, and listing it would hand them a new address tied to your name."""
    return own_emails({'email2': profile['email2']}) if profile.get('reply_only') and profile.get('email2') else own_emails(profile)


def reply_only_note(profile):
    return ('I am writing from ' + profile['email'] + ', an address I use only for privacy requests. It is not in your records; '
            'please do not add it to them or link it to me, and use it only to reply to this request.') if profile.get('reply_only') else ''


DROP_TIP = ('You live in California, so use the state\'s own free service as well: DROP, at https://privacy.ca.gov/drop/ . One request there reaches every data broker '
            'registered in California, and they have to check it again at least every 45 days. It asks for your name, date of birth and ZIP code. '
            'This tool still covers brokers registered elsewhere, and it reads and answers what brokers write back.')


MORE = [(('california',), DROP_TIP),  # more than brokers: each step is free, and each line was read on the official page it links to
        (('california',), 'Turn on Global Privacy Control in your browser; Brave, DuckDuckGo and Firefox have it built in. California says covered businesses must honour it as your request not to sell or share your data. https://oag.ca.gov/privacy/ccpa/gpc'),
        (('new_jersey',), 'Turn on Global Privacy Control in your browser; Brave, DuckDuckGo and Firefox have it built in. Since 15 July 2025, a company that sells personal data or uses it for targeted advertising must let New Jersey consumers opt out through a user-selected universal opt-out mechanism (N.J.S.A. 56:8-166.11(b)(1), six months after the Act took effect on 15 January 2025). https://pub.njleg.gov/bills/2022/PL23/266_.HTM'),
        (('minnesota',), 'Turn on Global Privacy Control in your browser; Brave, DuckDuckGo and Firefox have it built in. Since 31 July 2025, a controller must let Minnesota consumers opt out of targeted advertising and the sale of their personal data through an opt-out preference signal (Minnesota Statutes, section 325M.14, subdivision 3). https://www.revisor.mn.gov/statutes/cite/325M.14'),
        (('new_hampshire',), 'Turn on Global Privacy Control in your browser; Brave, DuckDuckGo and Firefox have it built in. Since 1 January 2025, a controller must let New Hampshire consumers opt out of targeted advertising and the sale of their personal data through an opt-out preference signal (RSA 507-H:6, V(a)(1)(B)). https://gc.nh.gov/rsa/html/LII/507-H/507-H-6.htm'),
        (('oregon',), 'Turn on Global Privacy Control in your browser; Brave, DuckDuckGo and Firefox have it built in. Since 1 January 2026, a controller must let Oregon consumers send a signal that they opt out of the sale of their personal data or targeted advertising (ORS 646A.578(5)(c); Oregon Laws 2023, chapter 369, section 15(2)). https://www.oregonlegislature.gov/bills_laws/ors/ors646A.html'),
        (('delaware',), 'Turn on Global Privacy Control in your browser; Brave, DuckDuckGo and Firefox have it built in. Since 1 January 2026, a controller must let Delaware consumers opt out of targeted advertising and the sale of their personal data through an opt-out preference signal (6 Del. C. section 12D-106(e)(1)). https://delcode.delaware.gov/title6/c012d/index.html'),
        (('montana',), 'Turn on Global Privacy Control in your browser; Brave, DuckDuckGo and Firefox have it built in. Since 1 January 2025, a controller must let Montana consumers opt out of targeted advertising and the sale of their personal data through an opt-out preference signal (MCA 30-14-2809(3)(b)). https://mca.legmt.gov/bills/mca/title_0300/chapter_0140/part_0280/section_0090/0300-0140-0280-0090.html'),
        (('colorado',), 'Turn on Global Privacy Control in your browser; Brave, DuckDuckGo and Firefox have it built in. Since 1 July 2024, a controller that sells personal data or uses it for targeted advertising must let Colorado consumers opt out through a user-selected universal opt-out mechanism (C.R.S. 6-1-1306(1)(a)(IV)(B)). https://leg.colorado.gov/sites/default/files/images/olls/crs2024-title-06.pdf'),
        (('connecticut',), 'Turn on Global Privacy Control in your browser; Brave, DuckDuckGo and Firefox have it built in. Since 1 January 2025, a controller must let Connecticut consumers opt out of targeted advertising and the sale of their personal data through an opt-out preference signal (Conn. Gen. Stat. section 42-520, as amended by Public Act 25-113). https://www.cga.ct.gov/2026/sup/chap_743jj.htm'),
        (laws.US_PLACES, 'Stop sales calls: the National Do Not Call Registry is free and never expires. Register online, or by phone from the number you want listed. It does not stop scammers. https://consumer.ftc.gov/articles/national-do-not-call-registry-faqs'),
        (laws.US_PLACES, 'Freeze your credit: free at Equifax, Experian and TransUnion, each one separately. Nobody can open a new credit account in your name until you lift it. https://consumer.ftc.gov/articles/credit-freezes-and-fraud-alerts'),
        (laws.US_PLACES, 'Identity stolen? Report it to the FTC and get a free recovery plan with the letters already filled in. https://consumer.ftc.gov/articles/what-know-about-identity-theft'),
        (('quebec', 'canada_other'), 'Stop sales calls: the National Do Not Call List is free and your number stays on it permanently. Telemarketers get 31 days to comply; charities, political parties and pollsters are exempt. https://lnnte-dncl.gc.ca/en'),
        (('quebec', 'canada_other'), 'See what the credit bureaus hold on you: the report is free from both Equifax and TransUnion. https://www.canada.ca/en/financial-consumer-agency/services/credit-reports-score/order-credit-report.html'),
        (('uk',), 'Stop sales calls: register your landline or mobile with the Telephone Preference Service, free of charge. https://ico.org.uk/for-the-public/nuisance-calls/'),
        (('uk',), 'Stop addressed marketing mail: the Mailing Preference Service is free and takes up to three months to work fully. It does not cover mail to "The Occupier". https://www.mpsonline.org.uk/'),
        (('australia',), 'Stop telemarketing calls: register your personal phone, mobile or fax number on the Do Not Call Register. It is free, and telemarketers have 30 days to stop. Registered charities may still call, and it does not stop scams or SMS marketing. https://www.donotcall.gov.au/consumers/faqs-for-consumers/'),
        (('australia',), 'See what the credit reporting bodies hold on you: each must give you your credit report free once every 3 months. https://www.oaic.gov.au/privacy/your-privacy-rights/credit-reporting/access-your-credit-report'),
        (('australia',), 'Victim of fraud, or likely to be? Ask a credit reporting body to ban your credit report. The ban lasts 21 days and can be extended. https://www.oaic.gov.au/privacy/your-privacy-rights/credit-reporting/fraud-and-your-credit-report'),
        (('australia',), 'Identity stolen? IDCARE, the national identity and cyber support service, helps individuals free of charge. https://www.idcare.org/'),
        (('india',), 'Choose which sales calls and messages can reach you: register your preference with TRAI\'s Customer Preference Registration Facility by SMS or a call to 1909, or through an app TRAI has approved. You can pick categories, times of day and days of the week. https://trai.gov.in/preference-registration'),
        (('india',), 'See what the credit bureaus hold on you: under the Reserve Bank of India\'s directions, each of the four credit information companies (CRIF, Equifax, Experian and TransUnion CIBIL) must give you one free full credit report, with your credit score, once a year (January to December), and show the link for it on its home page: https://rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12926'),
        (('turkey',), 'Planning to take a refusal to the Board? Under the Communiqué on applications to the data controller (Article 5), an email counts only if it comes from an address you gave the company before and it holds on file; otherwise send the request in writing, by registered email (KEP), or with a secure electronic or mobile signature. Article 5(2) also asks for your T.C. identity number (or, for a foreigner, nationality and passport number) and an address for notices, which this tool\'s letters leave out. https://www.resmigazete.gov.tr/eskiler/2018/03/20180310-6.htm'),
        (('eu',), 'Any organisation, not only a broker, has one month to answer a deletion request (two more for a complex one) and cannot charge for an ordinary one. No answer? Complain to your data protection authority: https://www.edpb.europa.eu/about-edpb/about-edpb/members_en')]


def more(state):
    return [text for places, text in MORE if need_profile(state)['place'] in places]


def need_profile(state):
    if not state.get('profile'):
        raise errors.Oops('Tell me who you are first: run "setup".')
    return state['profile']


def law_of(state):
    return laws.PLACES[need_profile(state)['place']][1]
