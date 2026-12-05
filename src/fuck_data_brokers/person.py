"""You: the details a letter carries, and free official steps for where you live."""

import re

from . import errors, laws


def set_profile(state, name, email, city, region, country, place, email2='', alias_domain=''):
    name = ' '.join(name.split()) if isinstance(name, str) else ''
    email, alias_domain = str(email).strip(), str(alias_domain or '').strip().lower().lstrip('@')
    others = [address.strip() for address in str(email2 or '').split(',') if address.strip()]  # brokers may hold several
    email2 = ', '.join(others)
    checks = [(any(c.isalpha() for c in name), 'Enter your full legal name as you use it.'), (all(re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', address) for address in [email] + others), 'That does not look like an email address.'),
              (email.lower() not in (address.lower() for address in others), 'The other email has to be different from the first one.'), (place in laws.PLACES, 'Where you live must be one of: ' + ', '.join(laws.PLACES)),
              (not alias_domain or re.fullmatch(r'([a-z0-9-]+\.)+[a-z]{2,}', alias_domain), 'That does not look like a domain, such as optout.example.com.')]
    if not all(fine for fine, _ in checks):
        raise errors.Oops(next(why for fine, why in checks if not fine))
    state['profile'] = {'name': name, 'email': email, **({'email2': email2} if email2 else {}), **({'alias_domain': alias_domain} if alias_domain else {}), 'city': str(city).strip(), 'region': str(region).strip(), 'country': str(country).strip(), 'place': place}
    return state['profile']


LEGAL = {'inc', 'llc', 'ltd', 'pty', 'limited', 'co', 'corp', 'corporation', 'lp', 'llp', 'plc', 'gmbh', 'bv', 'sa', 'and', 'its', 'the', 'of', 'subsidiaries', 'affiliates', 'formerly'}


def for_broker(profile, broker):
    """With your own catch-all domain, each broker gets an address of its own, such as spokeo@optout.example.com, named after it: mail
    sold on from it names the broker that sold it. The letter still lists your real addresses so they can find you."""
    if not profile.get('alias_domain'):
        return profile
    words = [w for w in re.findall(r'[a-z0-9]+', str(broker.get('name', '')).lower().replace('.', '')) if w not in LEGAL]
    local = '-'.join(words[:3])[:40].strip('-') or 'broker'
    # reply_only, as in upstream PR #19: the alias is where they answer, never a detail to find you by
    return {**profile, 'email': local + '@' + profile['alias_domain'], 'email2': ', '.join(own_emails(profile)), 'reply_only': True}


def own_emails(profile):
    return [address.strip() for address in [profile.get('email') or ''] + str(profile.get('email2') or '').split(',') if address.strip()]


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
        (('india',), 'Choose which sales calls and messages can reach you: register your preference with TRAI\'s Customer Preference Registration Facility by SMS or a call to 1909, or through an app TRAI has approved. You can pick categories, times of day and days of the week. https://trai.gov.in/preference-registration'),
        (('india',), 'See what the credit bureaus hold on you: under the Reserve Bank of India\'s directions, each of the four credit information companies (CRIF, Equifax, Experian and TransUnion CIBIL) must give you one free full credit report, with your credit score, once a year (January to December), and show the link for it on its home page: https://rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12926'),
        (('eu',), 'Any organisation, not only a broker, has one month to answer a deletion request (two more for a complex one) and cannot charge for an ordinary one. No answer? Complain to your data protection authority: https://www.edpb.europa.eu/about-edpb/about-edpb/members_en')]


def more(state):
    return [text for places, text in MORE if need_profile(state)['place'] in places]


def need_profile(state):
    if not state.get('profile'):
        raise errors.Oops('Tell me who you are first: run "setup".')
    return state['profile']


def law_of(state):
    return laws.PLACES[need_profile(state)['place']][1]
