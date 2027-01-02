"""Reading replies straight from your own mailbox, with the same app password as sending. It only looks, unless sorting is on."""

from __future__ import annotations

import base64
import calendar
import contextlib
import email
import email.policy
import email.utils
import hashlib
import html
import imaplib
import os
import re
import socket
import ssl
import time
import urllib.parse
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Any

from . import addresses, advocacy, clock, cloudmail, errors, formcheck, mailapi, mailsettings, mailsort, outbound, person, prompts, registry, replies
from .shapes import Broker, Profile, Request, State


if TYPE_CHECKING:
    from email.message import EmailMessage, Message
    from pathlib import Path


reading_server = mailsettings.reading_server
PEEK_BODY = '(BODY.PEEK[])'
MAIL_IN = 'Mail in "'


def imap_host(profile: Profile) -> str:  # the reading server is the sending server's twin: smtp.example.com, imap.example.com
    outbound.check_sign_in(profile)
    host = mailsettings.endpoint(profile, 'IMAP')['host']
    if not host:
        raise errors.Oops('I do not know your provider\'s mail server. Set FDB_IMAP_HOST, or paste replies with "reply".')
    return host


MAILBOX_WAIT = 120  # seconds of silence from the mail server before the run gives up


def reach(connect: Callable[..., imaplib.IMAP4] | None, host: str, options: dict[str, Any] | None = None) -> imaplib.IMAP4:
    """The connection to your mailbox, with a limit on how long the server may stay silent. One run works at a time, so
    a server that never answers must not hold up every run after it."""
    before = socket.getdefaulttimeout()
    socket.setdefaulttimeout(MAILBOX_WAIT)  # the connection made now keeps this limit for as long as it lives
    try:
        options = options or {'port': 993, 'implicit': True}
        context = mailsettings.context(options)
        if options['implicit']:
            connect = connect or imaplib.IMAP4_SSL
            if options['port'] == 993:
                return connect(host, ssl_context=context)
            return connect(host, options['port'], ssl_context=context)
        box = (connect or imaplib.IMAP4)(host, options['port'])
        try:
            if box.starttls(ssl_context=context)[0] != 'OK':
                raise errors.Oops('The mailbox refused STARTTLS. No password was sent.')
            return box
        except BaseException:
            try:
                box.shutdown()  # a failed STARTTLS can leave the socket already closed: its error must not hide the real one
            except Exception:
                pass
            raise
    finally:
        socket.setdefaulttimeout(before)


def imap_day(stamp: float) -> str:
    """The day before a moment, as a mail server's search wants it, such as 28-Nov-2026, whatever language the computer
    speaks. A server searches by its own date for a message, in its own timezone (RFC 3501, 6.4.4), so a bounce that came
    minutes after an evening letter can carry an earlier date than the letter's. Starting a day early misses nothing."""
    moment = time.gmtime(stamp - clock.DAY)
    return '%02d-%s-%d' % (moment.tm_mday, 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()[moment.tm_mon - 1], moment.tm_year)


# Mail domains anyone can sign up at: a reply from one says nothing about which broker sent it.
SHARED_MAIL = {'gmail.com', 'googlemail.com', 'yahoo.com', 'outlook.com', 'hotmail.com', 'live.com', 'icloud.com', 'me.com', 'aol.com', 'proton.me', 'protonmail.com', 'gmx.com', 'gmx.net', 'mail.com', 'zoho.com', 'yandex.com'}
CLOSED = ('done', 'no_record', 'refused', 'bounced')
# Providers whose bounces come from a sister domain: Gmail's come from googlemail.com.
SISTER_DOMAINS = ({'gmail.com', 'googlemail.com'}, {'icloud.com', 'me.com', 'mac.com'})
DAEMONS = ('mailer-daemon', 'postmaster')
# Privacy-request platforms that write for many brokers from their own domain (Superset's notices name the broker only in
# the display name). Mail from one counts only when it quotes the request's reference or answers the ID its letter went
# out with: both went to that broker only.
# OneTrust, Forgetmenaut (fmnotify.com), DataGrail and datasubject.com often quote no reference, only the broker's name
# ("On behalf of X", "A message from X"): such a notice is listed for you to read and changes nothing.
# trustcenter.to is Concord's (https://www.concord.tech/docs/setting-up-trust-center-domain).
PLATFORMS = ('trustsuperset.com', 'zendesk.com', 'atlassian.net', 'servicetitan.com', 'onetrust.com', 'fmnotify.com', 'datagrail.io', 'datasubject.com', 'transcend.io', 'ketch.com', 'trustcenter.to')
# Hosts where a broker's page or form sits on a service many companies use. The service writes for all of them, so its
# domain, or the broker's corner of it, is not the broker's own.
HOSTED = ('saymine.io', 'termly.io', 'trustarc.eu', 'privacypillar.com', 'usepylon.com', 'slack.com', 'salesforce-sites.com', 'google.com')
SUFFIXES = re.compile(r'\b(?:the|llc|l\.?l\.?c|inc|incorporated|ltd|limited|corp|corporation|co|company|plc|group|gmbh|s\.?a)\b\.?')


def core_name(name: object) -> str:
    return ' '.join(re.findall(r'[a-z0-9]+', SUFFIXES.sub(' ', str(name or '').lower())))


def named_request(state: State, sent: dict[str, Request], text: str) -> str:
    """The open request whose broker a platform's notice names, when it names exactly one broker (several entries of
    one broker in the list share its mail domain). A name of under five letters is too likely to be a word. A platform
    may write a name of several words as one ("Digitalvikingmedia", issue 298), which names the broker too; a name in
    the list is never split to fit the notice, or "has been verified" would name a broker. Only words the list
    separates with spaces are run together: "arre.st" as one word is a word."""
    words = ' ' + core_name(text) + ' '

    def named(name):
        core = core_name(name)
        spaced = len(SUFFIXES.sub(' ', str(name or '').lower()).split()) == len(core.split())
        return len(core) >= 5 and any(' ' + written + ' ' in words for written in ((core, core.replace(' ', '')) if spaced else (core,)) if len(written) >= 5)

    found = [(addresses.email_domain(state['brokers'][r['broker']].get('email')), ref) for ref, r in sent.items() if r['state'] not in CLOSED
             and named(state['brokers'][r['broker']].get('name'))]
    return found[0][1] if len({domain for domain, _ in found}) == 1 else ''


def platform(sender: str) -> bool:
    return any(under(addresses.plain_domain(sender), base) for base in PLATFORMS)


# SimpleLogin passes a broker's answer on from an address of its own (a reverse alias), made for one alias and one writer. It
# drops the headers the mail came with and writes its own, so what these say is SimpleLogin's word and not the writer's.
SIMPLELOGIN = 'simplelogin.co'
SIMPLELOGIN_REFUSAL = re.compile(r'Email cannot be sent to (\S+) from your alias (\S+)', re.I)
# What it adds to a mail that failed its sender checks: before the subject, which a mailbox setting can replace, and in the text.
SIMPLELOGIN_WARNINGS = ('[possible phishing attempt]', 'failed anti-phishing checks when it was received by simplelogin')


def wrote(request: Request, message: Message, sender: str) -> str:
    """Who wrote a mail: its sender, or for one SimpleLogin passed on, whoever wrote to the alias. Anyone who was given the
    alias can write to it, so the relay's own address never counts as the broker's. The address made for the one the letter
    went to is that one's; for any other, SimpleLogin names the writer in a header unless the person switched that off."""
    relay = request.get('relay') or {}
    if relay and sender == relay['reverse']:
        return str(relay['to'])
    if addresses.plain_domain(sender) not in {SIMPLELOGIN, addresses.plain_domain(relay.get('reverse'))} - {''}:
        return sender
    kinds, names = message.get_all('X-SimpleLogin-Type') or [], message.get_all('X-SimpleLogin-Original-From') or []
    if len(kinds) != 1 or len(names) != 1 or str(kinds[0]).strip().lower() != 'forward':
        return sender
    # "Name <address>", or the address alone. The name is the writer's own and may hold a comma or another address.
    return str(names[0]).strip().lower().rpartition('<')[2].rstrip('>').strip()


def relay_doubts(message: Message, sender: str, author: str, full: str) -> bool:
    """Whether a mail SimpleLogin passed on seems not to come from its writer: SimpleLogin says so, or a line about the writer
    does that it left in from before. The writer can add such a line too, so a good one proves nothing. Your provider's lines
    name SimpleLogin only: some providers write several."""
    if str(message['Subject'] or '').strip().lower().startswith(SIMPLELOGIN_WARNINGS[0]) or SIMPLELOGIN_WARNINGS[1] in ' '.join(full.split()):
        return True
    relay = {SIMPLELOGIN} | registry.domains({'email': sender})
    for line in (message.get_all('Authentication-Results') or [])[1:]:
        named = re.findall(r'\b(?:header\.(?:from|d|i)|smtp\.mailfrom)="?([^\s;"]+)', str(line).lower())
        if {domain for value in named for domain in registry.domains({'email': 'x@' + value.rpartition('@')[2].strip('.<>')})} - relay and line_fails(line, author):
            return True
    return False


def simplelogin_refusal(state: State, sent: dict[str, Request], sender: str, subject: object) -> str:
    """The open request whose letter SimpleLogin says it could not deliver: the one that went to this address from this
    alias. '' when none or several did."""
    notice = SIMPLELOGIN_REFUSAL.fullmatch(str(subject or '').strip())
    if sender != 'noreply@simplelogin.io' or not notice:
        return ''
    to, alias = notice[1].lower(), notice[2].lower()
    aliases = state.get('simplelogin_aliases') or {}
    found = [ref for ref, request in sent.items() if request['state'] not in CLOSED and (state['brokers'][request['broker']].get('email') or '').lower() == to
             and alias in ((request.get('relay') or {}).get('alias'), (aliases.get(request['broker']) or {}).get('email'))]
    return found[0] if len(found) == 1 else ''


# Replies it changed nothing for and that only the person can judge. A scheduled run may print to nobody, a run
# can stop partway, and each message is read once, so these wait in the records until "inbox" shows them.
LOOK = ('unconfirmed', 'stranger', 'unreadable', 'unclear')


def set_aside(state: State, found: Iterable[dict[str, Any]], unfiled: bool = False) -> None:
    """Keep these for the next "inbox" to show. "unfiled" keeps every reply sorting would leave in the inbox too."""
    waiting = state.setdefault('to_read', [])
    waiting += [clock.day(clock.now()) + '  ' + item['broker'] + ': ' + item['meaning'] + (' Subject: "' + item['subject'] + '".' if item.get('subject') else '')
                for item in found if item['kind'] in LOOK or unfiled and (item['kind'] in mailsort.STAY or item.get('leave'))]
    del waiting[:-50]


def under(domain: str, base: str) -> bool:
    return bool(domain and base) and (domain == base or domain.endswith('.' + base))


def own_domains(broker: Broker) -> set[str]:
    """The domains a broker writes from: its mail domain and the sites in its record. A mail provider anyone can sign
    up at, a request platform and a Google Form are not its own."""
    home = addresses.email_domain(broker.get('email'))
    if not home:
        return set()
    found = {home} if home not in SHARED_MAIL else set()
    sites = set()
    for key in ('website', 'rights_url'):
        for part in re.split(r'[;,\s]+', str(broker.get(key) or '')):
            site = addresses.web_address(part)
            if site and not formcheck.GOOGLE_FORMS.match(site):
                host = (urllib.parse.urlsplit(site).hostname or '').lower().strip('.')
                host = addresses.plain_domain('x@' + (host[4:] if host.startswith('www.') else host))
                if host:
                    sites.add(host)
    blocked = SHARED_MAIL | set(PLATFORMS) | set(formcheck.FORM_HOSTS) | set(HOSTED) | registry.SHARED_DOMAINS
    return found | {domain for domain in sites if not any(under(domain, base) for base in blocked)}


def writes_for(broker: Broker, sender: str) -> bool:
    """Whether an address is the broker's: at one of its own domains or, where its domain is one anyone can sign up at, its own address only."""
    return bool(addresses.plain_domain(sender)) and (sender == (broker.get('email') or '').lower() or any(under(addresses.plain_domain(sender), domain) for domain in own_domains(broker)))


def provider_domains(profile: Profile) -> set[str]:
    """The domains your own mail provider writes from: your addresses', your sending and reading servers' (mail.example.org
    is example.org's), and their sister domains."""
    found = {addresses.email_domain(address) for address in person.own_emails(profile)}
    for host in (outbound.smtp_host(profile), mailsettings.endpoint(profile, 'IMAP')['host']):
        labels = str(host or '').strip().strip('.').lower().split('.')
        if len(labels) >= 2:
            found.add('.'.join(labels[1:] if len(labels) >= 3 else labels))
    for group in SISTER_DOMAINS:
        if found & group:
            found |= group
    return {domain for domain in found if domain}


def carries_sent_id(request: Request, full: str) -> bool:
    """Whether a mail quotes the ID one of the request's letters went out with."""
    return any(ident.strip('<> ').lower() in full for ident in request.get('sent_ids') or () if ident.strip('<> '))


def thread_ids(value: object) -> list[str]:
    """The message IDs in In-Reply-To or References, lowercased and without the angle brackets."""
    text = str(value or '')
    parts = re.findall(r'<([^<>]+)>', text) or text.split()
    return [clean for clean in (part.strip().strip('<>').strip().lower() for part in parts) if clean]


def quoted_ids(message: Message) -> set[str]:
    """The message IDs a mail answers, by its own In-Reply-To and References headers."""
    return set(thread_ids(' '.join(str(value) for name in ('In-Reply-To', 'References') for value in message.get_all(name, ()))))


def answers_letter(request: Request, quoted: set[str]) -> bool:
    """Whether those IDs include the one a letter of this request went out with."""
    return any(clean in quoted for clean in (str(ident or '').strip().strip('<>').strip().lower() for ident in request.get('sent_ids') or ()) if clean)


def automatic_reply(message: Message) -> bool:
    """Whether the mail says in its headers that an automatic responder sent it: RFC 3834's auto-replied, or the common
    X-Autoreply. A machine's label says nothing about what the mail asks for or refuses."""
    if any(str(value).split(';', 1)[0].strip().lower() == 'auto-replied' for value in message.get_all('Auto-Submitted') or ()):
        return True
    return any(str(value).strip().lower() == 'yes' for value in message.get_all('X-Autoreply') or ())


def arrived_at(message: Message) -> float:
    """When a mail came in, by the top Received line, which your provider writes; 0 when that says no time. The date the sender
    wrote says nothing certain."""
    try:  # no zone, and "-0000", are UTC here, never this computer's own time
        parts = email.utils.parsedate_tz(str(message['Received'] or '').rpartition(';')[2].strip())
        return max(0, calendar.timegm((*parts[:6], 0, 0, 0)) - (parts[9] or 0)) if parts else 0
    except Exception:  # a date no parser takes says nothing about when it came
        return 0


def passed_for(top: str) -> list[str]:
    """The domains an SPF or DKIM pass in a provider's line was given for: the envelope sender's and the signer's."""
    found = []
    for part in re.sub(r'\([^()]*\)', ' ', top).split(';'):
        kind = re.match(r'\s*(spf|dkim)=pass\b', part) or re.search(r'\s(spf)=pass\b', part)
        named = kind and re.search(r'\bsmtp\.mailfrom="?([^\s;"]+)' if kind.group(1) == 'spf' else r'\bheader\.[di]="?([^\s;"]+)', part)
        if named:
            found.append(named.group(1).rpartition('@')[2].strip('.<>'))
    return [domain for domain in found if domain]


def fails_sender_checks(message: Message) -> bool:
    """Whether your mail provider found that a mail does not come from the domain it names. A provider writes what its
    checks found (SPF, DKIM, DMARC) at the top of each mail it takes in; only that top line is its own, a sender can add
    lines below it. A pass is for the domain it names: without a DMARC pass, one given only for other domains says
    nothing about the sender's. No such line, or one that names no domain, leaves the mail as it was read before."""
    lines = message.get_all('Authentication-Results') or []
    return bool(lines) and line_fails(lines[0], addresses.sender(message['From']))


def line_fails(line: object, sender: str) -> bool:
    """Whether one such line says that a mail does not come from this address."""
    top = ' '.join(str(line).lower().split())
    if re.search(r'\bdmarc=fail\b', top) or re.search(r'\bspf=(?:fail|softfail)\b', top) and not re.search(r'\bdkim=pass\b', top):
        return True
    # Outlook writes bestguesspass for a domain that publishes no DMARC record but would have passed.
    others, home = passed_for(top), registry.domains({'email': sender})
    return bool(others and home) and not re.search(r'\bdmarc=(?:bestguess)?pass\b', top) and not any(registry.domains({'email': 'x@' + domain}) & home for domain in others)


def vouched_sender(message: Message) -> str:
    """The address a mail comes from, when your provider's own line at the top says DMARC passed for that address's own
    domain. '' for anything less: no such line, another result, or a pass for some other domain."""
    lines, senders = message.get_all('Authentication-Results') or [], message.get_all('From') or []
    if not lines or len(senders) != 1 or len(email.utils.getaddresses([str(senders[0])])) != 1:
        return ''
    # A provider copies the envelope address into its line, and the sender chooses what is quoted in there. Text in quotes and
    # comments is dropped; a line where either stays open, that names DMARC more than once, or that is far longer than
    # any provider writes, is not believed.
    line = ' '.join(str(lines[0]).lower().split())
    # Gmail repeats the sender's own ARC results in a comment, a DMARC result among them: "arc=pass (i=1 ... dmarc=pass ...)".
    if len(line) > 5000 or re.sub(r'\barc=\w+ \([^()]*\)', 'arc', line).count('dmarc=') != 1:
        return ''
    top = re.sub(r'\([^()]*\)', ' ', re.sub(r'"(?:[^"\\]|\\.)*"', ' ', line))
    if re.search(r'["()]', top):
        return ''
    passed = re.search(r'(?:^|;)\s*dmarc=pass(?=\s)(?:\s+(?!header\.from=)[\w.-]+=[^\s;]*)*\s+header\.from=([^\s;]+)(?:\s+[\w.-]+=[^\s;]*)*\s*(?:;|$)', top)
    sender = addresses.sender(senders[0])
    return sender if passed and under(addresses.plain_domain(sender), passed.group(1).strip('.')) else ''


# The company's own numbers (issue 298). A later mail often names the request only by the number the company gave it.
# Such a number is known to others too, and some are short, so it stands in for our reference only when all of this holds:
# it was read from a mail about this request, from an address your provider vouched for; the new mail comes from that
# same address, vouched for again, and has the number in its subject; and one open request holds it.
def strong_number(number: object) -> bool:
    """Whether a number is one a system made up for a case, long and mixed enough that nobody meets it by chance: after a label
    such as "DSR-", eight characters or more, letters and digits both, at least four of them different, and not a date.
    Digits alone are as often a customer number, a phone number or a day, and those are in other mail from the company too."""
    core = re.sub(r'[^a-z0-9]', '', re.sub(r'^[a-z]{2,8}-(?=.*\d)', '', str(number).lower()))
    date = re.match(r'(?:19|20)\d\d(?:0[1-9]|1[0-2])(?:[0-2]\d|3[01])', core) or re.search(r'\d(?:jan|feb|m[aä]r|apr|ma[iy]|jun|jul|aug|sep|o[ck]t|nov|de[cz])[a-z]*\d', core)
    return len(core) >= 8 and len(set(core)) >= 4 and bool(re.search('[a-z]', core) and re.search(r'\d', core)) and not date


# How a mail has to introduce the number, both when it is kept and in a later subject: "(Ref PRV-...)", "Request ID: ...",
# "your reference number is ...". A customer, order or account number is in the company's other mail too.
NUMBER_LABEL = (r'(?i:(?<!customer[ -])(?<!account[ -])(?<!member[ -])(?<!membership[ -])(?<!client[ -])(?<!order[ -])(?<!user[ -])(?<!booking[ -])(?<!payment[ -])(?<!invoice[ -])(?<!subscription[ -])'
                r'\b(?:(?:ref(?:erence)?|request|ticket|case|inquiry|enquiry|submission|incident|dsar|dsr)(?:\s?(?:number|no\.?|num|id))?|id)(?:\sis)?[\s:.#(\[-]{1,4})')
OTHER_BUSINESS = r'(?i)\b(?:customer|account|order|orders|member|membership|invoice|payment|newsletter|subscription|booking|delivery|shipment|kunden\w*|bestell\w*|rechnung\w*)\b'


def gives_number(text: object, number: str) -> bool:
    return bool(re.search(NUMBER_LABEL + re.escape(number) + r'(?![\w-]|[./]\w)', str(text or '')))


def accepted_numbers(request: Request) -> list[dict[str, str]]:
    kept = request.get('numbers')
    return [item for item in kept if isinstance(item, dict) and isinstance(item.get('number'), str) and isinstance(item.get('from'), str)] if isinstance(kept, list) else []


def accept_number(request: Request, broker: Broker, number: str, sender: str, text: str) -> None:
    """Keep a number the company gave this request, with the address that gave it: only the company's own address, or a
    privacy-request platform's, and only that address can use it later. They stay on the request, so an address that
    writes for many companies never carries a number from one request to another."""
    if strong_number(number) and gives_number(text, number) and (writes_for(broker, sender) or platform(sender)):
        item, kept = {'number': number, 'from': sender}, accepted_numbers(request)
        if item not in kept and len(kept) < 20:
            request['numbers'] = kept + [item]


def numbered(sent: dict[str, Request], sender: str, subject: object) -> str:
    """The one open request that holds a number in this subject from this very address; '' if none or several do."""
    if re.search(OTHER_BUSINESS, str(subject or '')):
        return ''
    found = [ref for ref, request in sent.items() if sender and request['state'] not in CLOSED
             and any(item['from'] == sender and strong_number(item['number']) and gives_number(subject, item['number']) for item in accepted_numbers(request))]
    return found[0] if len(found) == 1 else ''


def believed_bounce(profile: Profile, request: Request, broker: Broker, sender: str, full: str, forged: bool = False) -> bool:
    """Whether a bounce can be acted on. Anyone can write "mailer-daemon" in front of their own domain, so that alone
    proves nothing. It is believed when it carries the ID one of the request's letters went out with, which only your
    provider, the broker's mail server and the broker ever saw; or when it comes from your own provider's mail server,
    or from the broker's own domain. A letter sent from your mail app has no ID on record, so those two still count."""
    if carries_sent_id(request, full):
        return True
    if forged:  # the name in front of it is all the other two go by
        return False
    domain, home = addresses.plain_domain(sender), addresses.email_domain(broker.get('email'))
    if sender.split('@')[0] in DAEMONS and any(under(domain, own) for own in provider_domains(profile)):
        return True
    return home not in SHARED_MAIL and under(domain, home)


def unreadable(state: State, sent: dict[str, Request], seen: set[str], ref: str | None, raw: bytes, problem: BaseException, act: bool = True, fresh: bool = False) -> dict[str, Any] | None:
    """One message the reader cannot take apart, such as one in a character set nobody knows. It is listed once, and
    the rest are still read: one odd message, or one made to trip the reader, must not stop every run after it.
    `fresh` says this run is the first to see it, so it is listed although the reader had already noted it as seen.
    With act false, a message already read is classified again for filing and the request is left as it is."""
    try:
        ident = (email.message_from_bytes(raw, policy=email.policy.default)['Message-ID'] or '').strip()
    except Exception:
        ident = ''
    ident = ident or 'sha256:' + hashlib.sha256(raw).hexdigest()
    ref = ref or next((r for r in re.findall(r'req-[0-9a-f]{8}', raw.decode('utf-8', 'replace').lower()) if r in sent), '')
    if ident in seen:
        if act and not fresh:
            return None
    elif act:
        seen.add(ident)
    if not ref:
        return None
    return {'ref': ref, 'broker': state['brokers'][sent[ref]['broker']]['name'], 'kind': 'unreadable', 'answer': None,
            'meaning': 'Mail about this request came in that I could not read to the end (' + (str(problem) or type(problem).__name__)[:120] + '), '
                       'so check it yourself: open it in your mail app, and if it answers your request, paste it with "reply".'}


def yours(profile: Profile, mine: set[str], sender: str) -> bool:
    """Mail you sent: from one of your addresses, or your own copy of a letter sent from a per-broker address."""
    return sender in mine or bool(profile.get('alias_domain')) and sender.endswith('@' + profile['alias_domain'])


def without_styling(page: str) -> str:
    """An HTML mail without its style sheets, scripts and comments. They are no words of the broker's: one long style sheet
    filled what is read of a reply before its first sentence, and a rule for a whole notice found code around it (issue 199).
    Read in one pass, as a mail program does, so a tag inside a comment opens nothing. A block that is never closed stays,
    and nothing said after it is lost; where one is opened twice, only the part from the second is taken out."""
    pieces, at, inside, start = [], 0, '', 0
    for found in re.finditer(r'<!--(?:-?>)?|--!?>|<(/?)(style|script)(?![\w-])[^<>]*>?', page, re.I):
        kind, ends = (found[2] or '').lower(), bool(found[1])
        if not inside:
            if kind and not ends and not found[0].endswith('/>'):
                inside, start = kind, found.start()
            elif found[0] == '<!--':
                inside, start = 'comment', found.start()
        elif inside == kind and not ends:
            start = found.start()
        elif inside == kind or inside == 'comment' and found[0].endswith(('-->', '--!>')):
            pieces += [page[at:start], '<br>']
            at, inside = found.end(), ''
    return ''.join(pieces) + page[at:]


def message_text(message: EmailMessage) -> str:
    """A mail as the reply rules read it: its subject, then its words, decoded and without HTML tags."""
    part = message.get_body(('plain', 'html'))
    body = part.get_content() if part else ''
    return str(message['Subject'] or '') + '\n' + (html.unescape(re.sub(r'<[^<>]+>', ' ', without_styling(body))) if part and part.get_content_subtype() == 'html' else body)[:replies.READ_LIMIT]


def saved_sender(path: Path) -> str:
    """The address a saved .eml comes from, when your provider's line in it vouches for that address; '' otherwise."""
    try:
        return vouched_sender(email.message_from_bytes(path.read_bytes(), policy=email.policy.default)) if path.suffix.lower() == '.eml' else ''
    except Exception:  # headers no parser takes prove nothing, and the reply itself is still read
        return ''


def saved_reply(path: Path) -> str:
    """A reply saved to a file, as text. A mail program's .eml often holds its words in base64, and Windows PowerShell's
    ">" writes UTF-16: read as plain UTF-8, either one was a reply nobody could make sense of."""
    raw = path.read_bytes()
    if path.suffix.lower() == '.eml':
        try:
            return message_text(email.message_from_bytes(raw, policy=email.policy.default))
        except (LookupError, ValueError):  # a character set Python does not know: read it as it stands
            pass
    if raw[:2] in (b'\xff\xfe', b'\xfe\xff'):
        return raw.decode('utf-16', 'replace')
    if b'\0' in raw:
        raise errors.Oops('That file is not text, so it cannot be read. Save the email as .eml or .txt, or run "reply" with no file and paste it.')
    return ''.join(map(prompts.own_text, raw.splitlines(keepends=True)))


def read_message(state: State, profile: Profile, sent: dict[str, Request], mine: set[str], seen: set[str], ref: str | None, how: str, raw: bytes, fallback: str | None = None, act: bool = True) -> dict[str, Any] | None:
    """What one downloaded message means for your requests: an item to list, or None for mail that is not about them.
    With act false, a message already read is classified again for filing and the request is left as it is."""
    message = email.message_from_bytes(raw, policy=email.policy.default)
    sender, part = addresses.sender(message['From']), message.get_body(('plain', 'html'))
    body = part.get_content() if part else ''
    stable = '\0'.join(str(v or '') for v in (message['From'], message['Date'], message['Subject'], body))
    ident = (message['Message-ID'] or '').strip() or ('sha256:' + hashlib.sha256(stable.encode('utf-8') if stable.strip('\0') else raw).hexdigest())
    full = (raw.decode('utf-8', 'replace') + ' '.join(str(piece.get_content()) for piece in message.walk() if piece.get_content_maintype() == 'text')).lower()  # decoded, so no line break splits an address
    bounce = how == 'bounce' or sender.split('@')[0] in DAEMONS or any(piece.get_content_type() == 'message/delivery-status' for piece in message.walk())
    quoted = quoted_ids(message)
    automatic = automatic_reply(message)
    if ref is None:  # a bounce carries a copy of the letter's headers, and so its reference, in a part of its own
        ref = next((r for r in re.findall(r'req-[0-9a-f]{8}', full) if r in sent), '') or next((r for r, request in sent.items() if answers_letter(request, quoted)), '')
        if not ref and fallback:
            ref, how = fallback, 'domain'
    if yours(profile, mine, sender) or (ident in seen and act):
        return None
    if act:
        seen.add(ident)  # downloaded once, read once: a bounce of other mail, or of an old address, is not fetched again
    named = '' if ref or how != 'platform' else named_request(state, sent, str(message['From']) + '\n' + str(message['Subject']) + '\n' + body[:3000])
    if named:
        return {'ref': named, 'broker': state['brokers'][sent[named]['broker']]['name'], 'kind': 'unconfirmed', 'reads_as': replies.classify(body),
                'subject': addresses.printable(message['Subject'])[:200], 'answer': None,
                'meaning': 'A notice from ' + sender + ', a privacy-request platform, names this broker but not your request, so I changed nothing. '
                           'Read it yourself; if it answers your request, paste it with "reply".'}
    if not ref:
        return None
    broker = state['brokers'][sent[ref]['broker']]
    refused = simplelogin_refusal(state, sent, sender, message['Subject']) == ref
    author = wrote(sent[ref], message, sender)
    bounce = bounce or refused or author.split('@')[0] in DAEMONS
    # A bounce counts only if it names the address the letter goes to now, wherever it was found: a letter sent
    # again to a corrected address has not bounced. A server still trying ("Action: delayed") has not given up.
    if bounce and (broker.get('email') or '\0').lower() not in full:
        return None
    text = message_text(message)
    actions = re.findall(r'^action:\s*([a-z]+)', full, re.M)
    if bounce and actions and 'failed' not in actions:
        return {'ref': ref, 'broker': broker['name'], 'kind': 'delayed', 'answer': None, 'meaning': 'Your mail server has not delivered the letter yet and is still trying. Nothing changed; if it gives up, that bounce will be read.'}
    doubted = author != sender and relay_doubts(message, sender, author, full)
    forged = fails_sender_checks(message) or doubted
    if bounce and not (refused and not forged or believed_bounce(profile, sent[ref], broker, author, full, forged)):
        return {'ref': ref, 'broker': broker['name'], 'kind': 'unconfirmed', 'reads_as': replies.classify(text), 'subject': addresses.printable(message['Subject'])[:200], 'answer': None,
                'meaning': 'This says your letter bounced, but it came from ' + (author or 'an unknown address') + ', which is neither your own mail provider nor the broker, '
                           'and it does not carry the ID your letter went out with. Anyone can put "mailer-daemon" in front of their own domain, so I changed nothing. '
                           'If your letter really did not arrive, paste this with "reply".'}
    # A mail names the request by its reference, or by answering the ID its letter went out with. That is read here, off
    # the mail as downloaded, so it counts the same however the mail was picked out of the mailbox.
    threaded = answers_letter(sent[ref], quoted)
    vouched = '' if bounce else vouched_sender(message)
    # A mail that names another of your requests too, by its reference or its number, is about that one or about both: the person decides.
    mine_too = [item['number'] for item in accepted_numbers(sent[ref])]
    others = any(other in sent and other != ref for other in re.findall(r'req-[0-9a-f]{8}', full)) or any(
        item['number'].lower() in full and item['number'] not in mine_too for other, request in sent.items() if other != ref for item in accepted_numbers(request))
    by_number = numbered(sent, vouched, message['Subject']) == ref and not others
    if how == 'number' and ref not in full and not threaded and not by_number:
        return {'ref': ref, 'broker': broker['name'], 'kind': 'unconfirmed', 'reads_as': replies.classify(text), 'subject': addresses.printable(message['Subject'])[:200], 'answer': None,
                'meaning': 'Mail from ' + sender + ' quotes the number they gave your request, but ' + ('it may be about another request, or yours is closed' if vouched else
                           'your mail provider did not confirm that it comes from that address') + ', so I changed nothing. '
                           'Read it yourself; if it answers your request, paste it with "reply".'}
    if how == 'domain' and ref not in full and not threaded and not by_number and not (bounce and carries_sent_id(sent[ref], full)):
        return {'ref': ref, 'broker': broker['name'], 'kind': 'unconfirmed', 'reads_as': replies.classify(text), 'subject': addresses.printable(message['Subject'])[:200], 'answer': None,
                'meaning': 'Mail came from ' + author + ', the broker\'s own domain, but it does not name your request, so I changed nothing: it could be about something else, such as an account you hold with them. Read it yourself; if it answers your request, paste it with "reply".'}
    if forged and not bounce:
        return {'ref': ref, 'broker': broker['name'], 'kind': 'unconfirmed', 'reads_as': replies.classify(text), 'subject': addresses.printable(message['Subject'])[:200], 'answer': None,
                'meaning': 'Mail that says it is from ' + (author or 'an unknown address') + ' did not pass ' + ('SimpleLogin' if doubted else 'your mail provider') + '\'s checks that it really comes from that domain, so I changed nothing. '
                           'Read it yourself; if you are sure it is theirs, paste it with "reply".'}
    reads = replies.classify(text, state.get('learned', ())) if bounce else ''
    if bounce and reads != 'bounced':
        # A bounce says one thing: the letter did not arrive. Mail dressed as one (a "mailer-daemon" name, a delivery-report
        # part) skips the checks a reply must pass, so whatever else it says (deleted, use our form, write to another
        # address) is not acted on.
        return {'ref': ref, 'broker': broker['name'], 'kind': 'unconfirmed', 'reads_as': reads, 'subject': addresses.printable(message['Subject'])[:200], 'answer': None,
                'meaning': 'Mail from ' + (sender or 'an unknown address') + ' looks like a delivery report, but it does not plainly say your letter could not be delivered, so I changed nothing. '
                           'Read it yourself; if it answers your request, paste it with "reply".'}
    # Answering the letter's ID counts exactly as quoting the reference does, and no more: both show the writer has seen the
    # letter, not which company is writing, since a letter that is passed on takes its ID along. So a platform that does
    # either is read, and any other address is listed for you to read. One that goes by the company's number must also name
    # the company: a platform writes for many from one address.
    theirs = writes_for(broker, author) or platform(author) and (ref in full or threaded or by_number and named_request(
        state, {ref: sent[ref]}, str(message['From']) + '\n' + str(message['Subject']) + '\n' + body[:3000]) == ref)
    if bounce or addresses.plain_domain(author) and theirs:
        if not act:
            kind = replies.reply_kind(state, ref, text, automatic=automatic)
            item = {'ref': ref, 'broker': broker['name'], 'kind': kind, 'answer': None}
            if replies.leaves_unfiled(state, ref, kind):
                item['leave'] = True  # a refusal the tool could not answer stays in the inbox, however it was read
            return item
        found = replies.read_reply(state, ref, text, automatic=automatic, sender=vouched, arrived=arrived_at(message))
        if found['kind'] == 'refused' and not (found['answer'] or {}).get('draft'):
            found['leave'] = True  # no answer is waiting to go out, so the next move is the person's
        return found
    return {'ref': ref, 'broker': broker['name'], 'kind': 'stranger', 'answer': None, 'meaning': 'A reply came from ' + (author or 'an unknown address') + ', which is not the broker\'s own address, so I changed nothing. Read it yourself; if it is theirs, paste it with "reply".'}


def hang_up(box: imaplib.IMAP4) -> None:
    """Drop the connection without signing out. After Ctrl-C in the middle of an answer, signing out would fail on what is
    left of it, and that failure would take the place of the Ctrl-C: a scheduled run would then go on and send."""
    box.state = 'LOGOUT'  # imaplib signs out on leaving unless it is in this state
    with contextlib.suppress(Exception):
        box.shutdown()


MISSING_FOLDERS = 'Not read, because your mailbox has no folder by this name (check FDB_IMAP_FOLDERS): '


def mail_folders() -> list[str]:
    """The folders to read, from FDB_IMAP_FOLDERS (comma separated), INBOX when it is not set (the junk folder is then
    read after it, see junk_folders). A mail rule can file the brokers' replies into a folder of their own, where a look
    at INBOX alone never finds them."""
    return [name.strip() for name in os.environ.get('FDB_IMAP_FOLDERS', 'INBOX').split(',') if name.strip()]


def junk_folders(box: imaplib.IMAP4) -> list[str]:
    """The folders the server flags as junk (RFC 6154 \\Junk: Gmail's [Gmail]/Spam, many others' Junk), as it names them.
    Brokers' replies land there, notices from privacy-request platforms most of all. Read when FDB_IMAP_FOLDERS is not set."""
    try:
        status, lines = box.list()
    except Exception:  # a server without LIST, or one that refuses it, still has its INBOX read
        return []
    found = []
    for line in lines if status == 'OK' else ():
        match = re.match(rb'\(([^)]*)\) (?:"[^"]*"|NIL) (.+)$', line if isinstance(line, bytes) else b'')
        if match and b'\\junk' in match.group(1).lower():
            found.append(match.group(2).decode('ascii', 'replace'))
    return found


def imap_folder(name: str) -> str:
    """The folder name in the form IMAP takes (RFC 3501, 5.1.3). Plain ASCII stays as written, "&" becomes "&-", and
    every other run of letters goes into modified UTF-7, so "Données" becomes "Donn&AOk-es". imaplib sends a name as
    ASCII and stops at an accent. A name with a space, a quote or a backslash is quoted."""
    out, run = [], []

    def close_run():
        if run:
            out.append('&' + base64.b64encode(''.join(run).encode('utf-16-be')).decode('ascii').rstrip('=').replace('/', ',') + '-')
            run.clear()

    for letter in name:
        if ' ' <= letter <= '~':
            close_run()
            out.append('&-' if letter == '&' else letter)
        else:
            run.append(letter)
    close_run()
    wire = ''.join(out)
    return '"' + wire.replace('\\', '\\\\').replace('"', '\\"') + '"' if re.search(r'[ "\\]', wire) else wire


IMAP_STRING = r'"(?:[^"\\]|\\.)*"'


def imap_bare(wire: str) -> str:
    text = wire.strip()
    return re.sub(r'\\(.)', r'\1', text[1:-1]) if len(text) >= 2 and text[0] == '"' and text[-1] == '"' else text


def imap_quoted(text: str) -> str:
    """A folder name, already in modified UTF-7, quoted wherever IMAP needs it (RFC 3501, 9: astring)."""
    return '"' + text.replace('\\', '\\\\').replace('"', '\\"') + '"' if re.search(r'[ "\\(){%*\]]', text) else text


def imap_sort_folder(name: str) -> str:
    return imap_quoted(imap_bare(imap_folder(name)))


def listed_line(line: object) -> str:
    """One LIST line as text. A name sent as a literal is put back into the quoted form the parser reads."""
    if isinstance(line, tuple):  # a name sent as a literal
        line = re.sub(rb'\{\d+\}$', b'', line[0]) + b'"' + re.sub(rb'([\\"])', rb'\\\1', line[1]) + b'"'
    return line.decode('latin-1') if isinstance(line, bytes) else ''


def listed_mailboxes(box: imaplib.IMAP4) -> tuple[str, list[str]]:
    """The server's hierarchy delimiter and the folder names it lists, still in the form IMAP uses. The delimiter is
    empty when the server says its folders cannot hold others."""
    status, lines = box.list()
    if status != 'OK':
        raise errors.Oops('Your mailbox would not list its folders.')
    delim, flat, names = '', False, []
    for line in lines:
        match = re.match(r'\(([^)]*)\) (' + IMAP_STRING + r'|(?i:NIL)) (' + IMAP_STRING + r'|[^\s"]+)', listed_line(line))
        if not match:
            continue
        if match.group(2).upper() == 'NIL':
            flat = True
        else:
            delim = imap_bare(match.group(2)) or delim
        name = imap_bare(match.group(3))
        if re.fullmatch(r'[ -~]+', name):
            names.append(imap_quoted(name))
    return delim or ('' if flat else '/'), names


def decode_mailbox(text: str) -> str:
    """Turn a listed IMAP folder name back into the name a person typed (RFC 3501 modified UTF-7)."""
    out, index = [], 0
    while index < len(text):
        if text[index] != '&':
            out.append(text[index])
            index += 1
            continue
        end = text.find('-', index)
        if end < 0:
            out.append(text[index])
            index += 1
            continue
        chunk = text[index + 1:end]
        if not chunk:
            out.append('&')
        else:
            raw = chunk.replace(',', '/')
            try:
                out.append(base64.b64decode(raw + '=' * (-len(raw) % 4)).decode('utf-16-be'))
            except Exception:
                out.append(text[index:end + 1])
        index = end + 1
    return ''.join(out)


def plain_mailbox(wire: str) -> str:
    return decode_mailbox(imap_bare(wire))


def imap_fetched(data: Iterable[Any]) -> list[tuple[bytes, bytes]]:
    """Each literal a FETCH brought, with all the server said about it. imaplib gives what stands before the literal with
    it and what stands after on its own, and a server may put the UID or the date in either place."""
    items, found = list(data or ()), []
    for index, item in enumerate(items):
        if not isinstance(item, tuple):  # a server may slip another message's flag change in
            continue
        after = items[index + 1] if index + 1 < len(items) else b''
        if not isinstance(after, bytes) or re.match(rb'\d+ \(', after):
            after = b''
        found.append((item[0] + b' ' + after, item[1]))
    return found


def imap_uid_in(blob: object) -> str:
    found = re.search(rb'(?:^|[ (])UID (\d+)(?=[ )]|$)', blob if isinstance(blob, bytes) else b'', re.I)
    return found.group(1).decode('ascii') if found else ''


def imap_body(box: imaplib.IMAP4, uid: str) -> tuple[bytes | None, str]:
    """The text of the message with this UID, and the UID again when the server confirms it is that message. A server
    that leaves the UID out of its answer still has the message read, but it is not filed."""
    found = imap_fetched(box.uid('FETCH', uid, PEEK_BODY)[1])
    for said, raw in found:
        if imap_uid_in(said) == uid:
            return raw, uid
    if len(found) == 1 and not imap_uid_in(found[0][0]):
        return found[0][1], ''
    return None, ''


def imap_validity(box: imaplib.IMAP4) -> str:
    """The number under which a folder's UIDs hold, or empty when the server gave none."""
    try:
        _status, data = box.response('UIDVALIDITY')
    except Exception:
        return ''
    blob = data[0] if isinstance(data, (list, tuple)) and data else data
    value = (blob.decode('ascii', 'replace') if isinstance(blob, bytes) else str(blob or '')).strip()
    return value if re.fullmatch(r'[0-9]+', value) else ''


def imap_offers(box: imaplib.IMAP4) -> set[str]:
    """What the server offers. Asked after sign-in, since many servers say less before it and imaplib's own list is from then."""
    status, data = box.capability()
    if status != 'OK':
        return set()
    return {word.upper() for item in data or () if isinstance(item, bytes) for word in item.decode('ascii', 'replace').split()}


def imap_namespace(box: imaplib.IMAP4, delim: str) -> tuple[bool, str, str]:
    """Whether NAMESPACE named a personal root, that root, and the delimiter it uses."""
    try:
        status, data = box.namespace()
    except Exception as problem:
        if connection_gone(problem):
            raise
        status, data = 'NO', []
    said = data[0].decode('latin-1') if status == 'OK' and data and isinstance(data[0], bytes) else ''
    match = re.match(r'\s*\(\s*\(\s*(' + IMAP_STRING + r')\s+(' + IMAP_STRING + r'|(?i:NIL))', said)
    if not match or not re.fullmatch(r'[ -~]*', imap_bare(match.group(1))):
        return False, '', delim
    root = decode_mailbox(imap_bare(match.group(1)))
    delim = '' if match.group(2).upper() == 'NIL' else imap_bare(match.group(2)) or delim
    if root and delim and not root.endswith(delim):
        root += delim
    return True, root, delim


def imap_root(box: imaplib.IMAP4, offers: set[str], parent: str, delim: str, listed: Iterable[str]) -> tuple[str, str]:
    """Where the parent folder goes and what separates folder levels there. Some servers keep every folder under INBOX,
    as "INBOX.Sent". NAMESPACE (RFC 2342) says so; without it, a mailbox whose every other folder is under "INBOX." is
    taken to be one of those. Folders sorting made before stay in use."""
    names = [mailbox_key(wire) for wire in listed]
    root, told = '', False
    if offers & {'NAMESPACE', 'IMAP4REV2'}:
        told, root, delim = imap_namespace(box, delim)
    if not delim:
        return '', ''
    if delim in parent:
        return root, delim
    below = 'INBOX' + delim
    others = [name for name in names if name != 'INBOX']
    if not told and delim == '.' and others and all(name.startswith(below) for name in others):
        root = below
    for place in dict.fromkeys((root, '', below)):
        if any(name.startswith(place + parent + delim) and name[len(place + parent + delim):] in mailsort.status_keys() for name in names):
            return place, delim
    return root, delim


def imap_ensure(box: imaplib.IMAP4, name: str, needed: bool = True) -> None:
    """Create a folder and subscribe to it, since many mail apps show only subscribed folders. A refused subscription
    changes nothing. A refused CREATE is fine when the folder turns out to be there."""
    wire = imap_sort_folder(name)
    try:
        status, data = box.create(wire)
    except Exception as problem:
        if connection_gone(problem):
            raise
        status, data = 'NO', []
    if status == 'OK':
        try:
            box.subscribe(wire)
        except Exception as problem:
            if connection_gone(problem):
                raise
        return
    if not needed or any(isinstance(item, bytes) and b'[ALREADYEXISTS]' in item.upper() for item in data or ()):
        return
    if name not in {mailbox_key(other) for other in listed_mailboxes(box)[1]}:
        raise errors.Oops('Your mailbox would not create the folder "' + name + '".')


def imap_move(box: imaplib.IMAP4, uid: str, dest: str) -> tuple[str, str]:
    """Move one message by UID, in one step. Nothing is copied, marked deleted or expunged: a copy left behind by a
    failure halfway cannot be told from the only copy later. Returns the UIDVALIDITY and UID it has now, where the
    server says (COPYUID, RFC 4315), or two empty strings."""
    box.response('COPYUID')
    if box.uid('MOVE', uid, imap_sort_folder(dest))[0] != 'OK':
        raise errors.Oops('Your mailbox would not move it into "' + dest + '".')
    _code, data = box.response('COPYUID')
    said = data[-1].decode('ascii', 'replace').split() if data and isinstance(data[-1], bytes) else []
    if len(said) == 3 and said[1] == uid and all(re.fullmatch(r'[0-9]+', part) for part in said):
        return said[0], said[2]
    return '', ''


def imap_key(folder: str, validity: str, uid: str) -> str:
    return validity + ' ' + uid + ' ' + folder if validity and uid else ''


def imap_present(box: imaplib.IMAP4, uids: list[str]) -> set[str]:
    """Which of these UIDs the open folder still holds. A MOVE of one that is gone answers OK all the same."""
    present: set[str] = set()
    for start in range(0, len(uids), 500):
        status, data = box.uid('SEARCH', 'UID', ','.join(uids[start:start + 500]))
        if status != 'OK':
            raise errors.Oops('Your mailbox would not say which messages are still there.')
        present.update(uid.decode('ascii', 'replace') for line in data or () if isinstance(line, bytes) for uid in line.split())
    return present


def connection_gone(problem: BaseException) -> bool:
    """Whether the connection is gone or silent, so nothing more can be asked over it. imaplib files a read-only folder
    under the same error as a lost connection, though the connection is fine."""
    return isinstance(problem, (imaplib.IMAP4.abort, OSError)) and not isinstance(problem, imaplib.IMAP4.readonly)


def sort_trouble(problem: BaseException) -> str:
    """What went wrong while sorting, in a line fit to show."""
    if connection_gone(problem):
        return 'the connection to your mailbox was lost.'
    return addresses.printable(str(problem) or type(problem).__name__)[:240 if isinstance(problem, errors.Oops) else 160]


def mailbox_key(wire: str) -> str:
    """One name for a folder however it is written. INBOX is the same in any case."""
    name = plain_mailbox(wire)
    return 'INBOX' if name.upper() == 'INBOX' else name


def inbox(state: State, password: str | None = None, connect: Callable[..., imaplib.IMAP4] | None = None, missing: list[str] | None = None, interactive: bool = False, report: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Read the brokers' replies straight from your own mailbox, the way a mail app does: this computer to your
    provider, nobody in between. Unless sorting is on it only looks, it changes nothing there, and it asks only for mail about your requests:
    mail whose subject carries one of your references or whose In-Reply-To or References header quotes a letter's
    Message-ID, bounces, whose copy of your letter carries one, and mail from the domain of a broker with an open
    request, when no other open request shares that domain, since many brokers write back without the reference, and
    mail from the few privacy-request platforms in PLATFORMS, which counts only when it quotes one of your references or
    answers a letter's Message-ID; all of it from the day the letter went out. It asks the server once for the list and
    once for the headers it matches on, and downloads only the messages it reads. A reply is acted on only when it comes
    from the broker's own mail domain and names the request, by its reference or by answering the Message-ID its letter
    went out with, or carries in its subject a number the same address gave this request before and your provider vouches
    for that address (see numbered), or is a bounce that names the address the letter goes to now and says the letter failed. Mail from
    the broker's domain that does not name the request, such as a receipt from a company you are also a customer of, and
    mail from any other address that answers a letter's Message-ID, is listed for you to read and changes nothing. Mail that
    SimpleLogin passed on is judged by the address that wrote to the alias, never by SimpleLogin's own (see wrote)."""
    profile, out, seen = person.need_profile(state), [], set(state.get('read', []))
    mine = {address.lower() for address in person.own_emails(profile)}
    sent = {ref: r for ref, r in state['requests'].items() if r['sent_at'] and r['state'] != 'draft'}
    domains, sites = {}, {}  # open requests by their broker's mail domain, and by the other domains it writes from
    by_message_id = {}
    relayed: dict[str, list[str]] = {}  # and by the address SimpleLogin made for it
    provider = {address.split('@')[-1] for address in mine}
    for ref, request in sent.items():
        if request['state'] not in CLOSED:
            broker = state['brokers'][request['broker']]
            for domain in own_domains(broker):
                if domain not in provider:
                    (domains if domain == addresses.email_domain(broker.get('email')) else sites).setdefault(domain, []).append(ref)
            if request.get('relay'):
                relayed.setdefault(request['relay']['reverse'], []).append(ref)
        for ident in request.get('sent_ids') or ():
            clean = str(ident or '').strip().strip('<>').strip().lower()
            if clean:
                by_message_id.setdefault(clean, ref)

    sorting = mailsort.config(settings := mailsettings.load(profile))
    filing: list[tuple[Any, dict[str, Any], str, bool]] = []  # handle, item, its key in memory, whether it is in a status folder
    filed, filed_into = 0, sorting['parent']
    sort_notes: list[str] = [mailsort.env_problem()] if mailsort.env_problem() else []

    outreach = state.get('advocacy', {})

    def match_header(sender, subject, ident, arrived, thread='', keep_seen=False):
        sender = addresses.sender(sender)
        if ((ident or '').strip() in seen and not keep_seen) or yours(profile, mine, sender):
            return None
        if outreach and subject and 'adv-' in str(subject).lower():
            # Keep even an old match out of broker handling on a shared mail domain.
            note_text = advocacy.notice(outreach, str(subject), mailsort.digest(ident or (sender, subject, arrived)), arrived or clock.now())
            if note_text is not None:
                if note_text and report is not None:
                    report.setdefault('advocacy', []).append(note_text)
                return None
        ref = next((r for r in re.findall(r'req-[0-9a-f]{8}', str(subject).lower()) if r in sent), None)
        if ref:
            return ref, 'subject', None
        ref = next((by_message_id[key] for key in thread_ids(thread) if key in by_message_id), None)
        if ref:
            return ref, 'thread', None
        ref = numbered(sent, sender, subject)  # the number alone proves nothing: read_message checks the rest
        if ref:
            return ref, 'number', None
        ref = simplelogin_refusal(state, sent, sender, subject)
        if ref:
            return ref, 'bounce', None
        sender_domain = addresses.plain_domain(sender)
        # The broker that takes its mail at the domain comes before one that only names it as a site.
        recent = {r for r in sent if not arrived or arrived >= sent[r]['sent_at'] - clock.DAY}
        refs = next(filter(None, (list(dict.fromkeys(r for base, matching in known.items() if under(sender_domain, base) for r in matching if r in recent))
                                  for known in (domains, sites))), [r for r in relayed.get(sender, []) if r in recent])
        if sender.split('@')[0] in DAEMONS:
            return None, 'bounce', refs[0] if len(refs) == 1 else None
        if len(refs) == 1:
            return refs[0], 'domain', None
        # Last, so a broker whose own address is on a platform (FamilyTreeNow on its own Zendesk subdomain) is matched by its domain
        # as before. The reference is in the body, looked for once it is downloaded.
        if platform(sender):
            return None, 'platform', None

    def consume(pick, raw):
        ref, how, fallback = pick
        before = len(seen)
        try:
            found = read_message(state, profile, sent, mine, seen, ref, how, raw, fallback)
        except Exception as problem:  # one odd message never stops the rest, nor every run after it
            found = unreadable(state, sent, seen, ref, raw, problem, fresh=len(seen) > before)
        if found:
            out.append(found)
        return found

    def already_read(pick, raw):
        """A message read on an earlier run: classify it again for filing, without acting on the reply."""
        ref, how, fallback = pick
        try:
            return read_message(state, profile, sent, mine, seen, ref, how, raw, fallback, act=False)
        except Exception as problem:  # one odd message never stops the rest, nor every run after it
            return unreadable(state, sent, seen, ref, raw, problem, act=False, fresh=True)

    def note(text):
        if text not in sort_notes:
            sort_notes.append(text)

    def stopped(problem):
        note('Mail was read, but filing stopped: ' + sort_trouble(problem))

    def remember(handle, key, entry, inside):
        if entry.get('ref'):
            filing.append((handle, entry, key, inside))

    read_before = set(seen)

    def look(memory, key, head, download, handle, inside=False):
        """One listed message while sorting is on. New mail is read at once; mail read before waits in `later`."""
        sender, subject, ident, arrived, thread = head
        ident = str(ident or '').strip()
        if ident:
            memory.ids_listed.add(mailsort.digest(ident))
        if key in memory.listed:
            return  # Gmail lists a message under each of its labels; the inbox comes first
        try:  # header lines no parser takes are passed over here too
            mark = mailsort.digest(addresses.sender(sender), subject, ident)
            pick = match_header(sender, subject, ident, arrived, thread, keep_seen=True)
        except Exception:
            return
        if ident in seen or not ident:
            entry = memory.get(key, mark)  # before matching: mail matched by a case number no longer matches once its request is closed
            if entry is not None:
                remember(handle, key, entry, inside)
                return
        if ident in seen:
            if key and (pick or memory.was_filed(ident)):
                later.append((key, mark, ident, pick, download, handle, inside))
            return
        if not pick:  # never downloaded: with no Message-ID either, nothing ties it to a request or to mail filed before
            return
        raw = download()
        if raw is None:
            if key:
                memory.listed.add(key)  # still in the mailbox, even when filing could not download it
            return
        count = len(seen)
        found = consume(pick, raw)
        if len(seen) > count:
            remember(handle, key, memory.put(key, mark, ident, found, raw), inside)
        elif key:  # no Message-ID, and read before sorting knew it
            later.append((key, mark, ident, pick, lambda: raw, handle, inside))
        elif key and memory.reused(ident, raw):
            memory.put(key, mark, ident, None)  # another message under an ID sorting saw before: never filed

    def settle(memory):
        """Decide about mail read earlier. Each unknown message is downloaded and its sender checked."""
        fetched = []
        for key, mark, ident, pick, download, handle, inside in later:
            raw = download()
            if raw is not None:
                fetched.append((key, mark, ident, pick, raw, handle, inside))
            elif key:
                memory.listed.add(key)
        fetched.sort(key=lambda entry: not entry[6])  # the filed copy before any other
        rest = []
        for key, mark, ident, pick, raw, handle, inside in fetched:
            entry = memory.again(key, mark, ident, raw, inside) if memory.filed else None
            if entry is not None:
                remember(handle, key, entry, inside)
            else:
                rest.append((key, mark, ident, pick, raw, handle, inside))
        counts: dict[str, int] = {}
        for entry in later:
            counts[entry[2]] = counts.get(entry[2], 0) + 1
        for key, mark, ident, pick, raw, handle, inside in rest:
            # Another message stands for this Message-ID, or several could: which one was read is unknown, so none moves.
            # Nor does one whose ID a message that is gone already used for something else.
            twice = bool(ident) and (memory.claimed(ident) or counts[ident] > 1 or ident not in read_before or memory.reused(ident, raw))
            found = already_read(pick, raw) if pick and not twice else None
            remember(handle, key, memory.put(key, mark, ident, found, raw), inside)

    finished = False
    first = min([r['sent_at'] for r in sent.values()] + [letter['created'] for letter in outreach.values() if advocacy.waiting(letter)], default=0)
    later: list[Any] = []  # mail read before, looked at again for sorting once the new replies are safe
    try:
        if settings.get('transport') in cloudmail.PROVIDERS:
            if first:
                client = cloudmail.connect(settings, interactive)
                if not sorting['enabled']:
                    for sender, subject, ident, arrived, thread, download, _provider_id in client.messages(first - clock.DAY):
                        pick = match_header(sender, subject, ident, arrived, thread)
                        if pick:
                            consume(pick, download())
                else:
                    memory = mailsort.Memory(state, settings['transport'] + ' ' + profile['email'])

                    def for_filing(memory, key, ident, download):
                        """A download made only to file a message. One that cannot be had is passed over: a message gone
                        meanwhile for this run, one too large or unreadable for good, since it will not change."""
                        def fetch():
                            if key in memory.unreadable:
                                return None
                            try:
                                return download()
                            except mailapi.Unreadable:
                                memory.unreadable[key] = {'id': mailsort.digest(ident)}
                            except mailapi.Rejected as problem:
                                if problem.status != 404:
                                    raise
                            return None
                        return fetch

                    for *head, download, provider_id in client.messages(first - clock.DAY):
                        look(memory, provider_id, head, download, provider_id)
                    try:
                        for *head, download, provider_id in client.filed_messages(first - clock.DAY):
                            look(memory, provider_id, head, for_filing(memory, provider_id, str(head[2] or '').strip(), download), provider_id, inside=True)
                        later[:] = [entry[:4] + (for_filing(memory, entry[0], entry[2], entry[4]),) + entry[5:] for entry in later]
                        settle(memory)
                        if memory.whole:
                            memory.remember_gone(read_before)
                        for provider_id, item, key, inside in filing:
                            leaf = mailsort.status_folder(state, item) if mailsort.to_file(item, inside) else ''
                            if not leaf or inside and client.in_place(provider_id, sorting['parent'], leaf):
                                continue  # already where it belongs, as the listing of that folder showed
                            try:
                                filed += bool(client.file(provider_id, sorting['parent'], leaf))
                            except Exception as problem:
                                if mailapi.not_allowed(problem):
                                    raise errors.Oops('your sign-in does not allow it. ' + mailsort.oauth_note(settings['transport'])) from None
                                if not mailapi.only_this_one(problem):
                                    raise
                                note('A message was not filed: ' + sort_trouble(problem))
                                continue
                            memory.moved(key, client.moved_to)
                        memory.prune()
                    except Exception as problem:
                        stopped(problem)
            finished = True
            if report is not None:
                report.update(filed=filed, parent=sorting['parent'], sort_notes=sort_notes)
            return out
        host = imap_host(profile)
        options = mailsettings.endpoint(profile, 'IMAP')
        password = mailsettings.sendable(password or mailsettings.password(profile, 'IMAP', options))
        with contextlib.ExitStack() as session:
            box = session.enter_context(reach(connect, host, options))
            session.push(lambda kind, *_: hang_up(box) if kind is KeyboardInterrupt else None)
            box.login(options['user'], password)
            folders = [(name, imap_folder(name)) for name in mail_folders()]
            if 'FDB_IMAP_FOLDERS' not in os.environ:
                folders += [('', wire) for wire in junk_folders(box)]  # already as IMAP takes it; nobody typed its name
            memory = mailsort.Memory(state, 'imap ' + host + ' ' + options['user']) if sorting['enabled'] else None
            if sorting['enabled']:
                once: dict[str, tuple[str, str]] = {}
                for name, wire in folders:
                    once.setdefault(mailbox_key(wire), (name, imap_sort_folder(name) if name else wire))
                folders = list(once.values())
            headers = ('(UID INTERNALDATE BODY.PEEK[HEADER.FIELDS (FROM SUBJECT MESSAGE-ID IN-REPLY-TO REFERENCES)])'
                       if sorting['enabled'] else
                       '(INTERNALDATE BODY.PEEK[HEADER.FIELDS (FROM SUBJECT MESSAGE-ID IN-REPLY-TO REFERENCES)])')

            def read_folder(folder, wire):
                # A folder the server does not have answers NO and is passed over.
                if box.select(wire, readonly=True)[0] != 'OK':
                    if missing is not None and folder:  # a typo in FDB_IMAP_FOLDERS would otherwise read nothing without a word
                        missing.append(folder)
                    if memory and not folder:  # a folder named in FDB_IMAP_FOLDERS that is not there holds nothing to forget
                        memory.whole = False
                    return
                validity = imap_validity(box) if memory else ''
                here = mailbox_key(wire) if memory else ''
                # One search for everything since the first letter went out, and three header lines of each; the matching is
                # done here. Two requests to the server however many letters are out, and a message read before is not
                # downloaded again. Nothing that came before a letter is an answer to it.
                status, found_ids = box.search(None, 'SINCE', imap_day(first)) if first else ('OK', [b''])
                numbers = (found_ids[0] or b'').split() if status == 'OK' and found_ids else []
                if memory and status != 'OK':
                    memory.whole = False
                wanted = []
                for start in range(0, len(numbers), 500):
                    status, answer = box.fetch(b','.join(numbers[start:start + 500]), headers)  # type: ignore
                    if memory and status != 'OK':
                        memory.whole = False
                    for item in imap_fetched(answer) if memory else answer:
                        if not isinstance(item, tuple):  # a server may slip another message's flag change in
                            continue
                        try:  # header lines no parser takes are passed over, and the rest still looked at
                            head, arrived = email.message_from_bytes(item[1], policy=email.policy.default), imaplib.Internaldate2tuple(item[0])
                            thread = ' '.join(str(value) for name in ('In-Reply-To', 'References') for value in head.get_all(name, ()))
                            fields = (head['From'], head['Subject'], head['Message-ID'], time.mktime(arrived) if arrived else None, thread)
                            if memory:
                                wanted.append((fields, item[0].split()[0], imap_uid_in(item[0])))
                                continue
                            pick = match_header(*fields)
                        except Exception:
                            continue
                        if pick:
                            wanted.append((pick, item[0].split()[0]))
                for entry in wanted:
                    if not memory:
                        pick, number = entry
                        raw = next((item[1] for item in box.fetch(number, PEEK_BODY)[1] if isinstance(item, tuple)), None)
                        if raw is not None:
                            consume(pick, raw)
                        continue
                    fields, number, uid = entry
                    handle = [wire, uid, validity]

                    def download(handle=handle, number=number):
                        if not handle[1]:
                            return next((item[1] for item in box.fetch(number, PEEK_BODY)[1] if isinstance(item, tuple)), None)
                        # By UID, so the text read is that of the message filed, whatever else left the folder meanwhile.
                        raw, handle[1] = imap_body(box, handle[1])
                        return raw
                    look(memory, imap_key(here, validity, uid), fields, download, handle)

            def look_back(memory, is_status):
                """Fetch, folder by folder, the text of mail read earlier that sorting knows nothing about."""
                waiting, later[:] = list(later), []
                for wire in dict.fromkeys(entry[5][0] for entry in waiting):
                    entries = [entry for entry in waiting if entry[5][0] == wire]
                    try:
                        if box.select(wire, readonly=True)[0] != 'OK' or imap_validity(box) != entries[0][5][2]:
                            note('A folder changed while mail was being read, so nothing in it was filed.')
                            memory.whole = False
                            continue
                        for key, mark, ident, pick, download, handle, _inside in entries:
                            raw = download()
                            if raw is not None:
                                later.append((key, mark, ident, pick, lambda raw=raw: raw, handle, is_status(mailbox_key(wire))))
                    except Exception as problem:
                        if connection_gone(problem):
                            raise
                        memory.whole = False
                        note(MAIL_IN + addresses.printable(plain_mailbox(wire)) + '" could not be read for filing: ' + sort_trouble(problem))

            def file_all(memory, offers, root, delim, is_status, made):
                nonlocal filed
                parent = root + sorting['parent']
                want_file = False
                by_folder: dict[str, list[tuple[str, str, str, str]]] = {}  # source -> (uid, validity, destination, key)
                for (source, uid, validity), item, key, _inside in filing:
                    if not mailsort.to_file(item, is_status(mailbox_key(source))):
                        continue
                    leaf = mailsort.status_folder(state, item)
                    if not leaf:
                        continue
                    want_file = True
                    dest = mailsort.folder_path(sorting['parent'], leaf, delim)
                    dest = root + dest if dest else ''
                    if dest and mailbox_key(source) != dest:
                        by_folder.setdefault(source, []).append((uid, validity, dest, key))
                if not want_file:
                    return
                if not delim:
                    note('Your mail server has no subfolders, so no mail was filed. It was left where it is.')
                    return
                if delim in sorting['parent']:
                    note(
                        'The folder name "' + addresses.printable(sorting['parent'])
                        + '" contains this mail server\'s folder separator ("' + addresses.printable(delim)
                        + '"), so no mail was filed. Choose another folder with "sort --folder" or FDB_SORT_FOLDER.'
                    )
                    return
                if by_folder and not offers & {'MOVE', 'IMAP4REV2'}:  # RFC 6851, and part of IMAP4rev2
                    note('Your mail server does not offer the MOVE command, so no mail was filed. It was left where it is.')
                    return
                for source, moves in by_folder.items():
                    validity, shown = moves[0][1], addresses.printable(plain_mailbox(source))
                    ready = {uid: (dest, key) for uid, _validity, dest, key in moves if uid}
                    if not validity or len(ready) < len(moves):
                        note('Your mail server did not identify mail in "' + shown + '" reliably, so it was left where it is.')
                    if not validity or not ready:
                        continue
                    try:  # one folder that is read-only or refuses leaves the others to be filed
                        if box.select(source, readonly=False)[0] != 'OK':
                            note('"' + shown + '" could not be opened to file mail.')
                            continue
                        if imap_validity(box) != validity:
                            note('A folder changed while mail was being read, so nothing in it was filed.')
                            continue
                        present = imap_present(box, list(ready))
                    except imaplib.IMAP4.readonly:
                        box.response('READ-ONLY')  # left there, it would make imaplib refuse every later command
                        note('"' + shown + '" is read-only, so its mail was left where it is.')
                        continue
                    except Exception as problem:
                        if connection_gone(problem):
                            raise
                        note(MAIL_IN + shown + '" was not filed: ' + sort_trouble(problem))
                        continue
                    for uid, (dest, key) in ready.items():
                        if uid not in present:
                            continue
                        if dest not in made:  # a folder that cannot be made stops filing: the next one would fare no better
                            if parent not in made:
                                imap_ensure(box, parent, needed=False)  # some servers make it only along with the folder inside
                                made.add(parent)
                            imap_ensure(box, dest)
                            made.add(dest)
                        try:
                            now = imap_move(box, uid, dest)
                        except imaplib.IMAP4.readonly:
                            box.response('READ-ONLY')
                            note('"' + shown + '" is read-only, so its mail was left where it is.')
                            break
                        except Exception as problem:
                            if connection_gone(problem):
                                raise
                            note('A message was not filed: ' + sort_trouble(problem))
                            continue
                        filed += 1
                        memory.moved(key, imap_key(dest, *now))

            for folder, wire in folders:
                read_folder(folder, wire)
            if memory:
                gone = False
                try:
                    if sent:
                        delim, listed = listed_mailboxes(box)
                        offers = imap_offers(box)
                        root, delim = imap_root(box, offers, sorting['parent'], delim, listed)
                        parent_has_delim = bool(delim) and delim in sorting['parent']
                        filed_into = root + sorting['parent']
                        prefix = filed_into + delim
                        wanted_leaves = set(mailsort.status_keys())

                        def is_status(key):
                            return (
                                bool(delim)
                                and not parent_has_delim
                                and key.startswith(prefix)
                                and key[len(prefix):] in wanted_leaves
                            )
                        done_with = {mailbox_key(wire) for _name, wire in folders}
                        for wire in listed:
                            key = mailbox_key(wire)
                            if key in done_with or not is_status(key):
                                continue
                            done_with.add(key)
                            try:
                                read_folder('', wire)
                            except Exception as problem:
                                if connection_gone(problem):
                                    raise
                                memory.whole = False
                                note(MAIL_IN + addresses.printable(key) + '" could not be read for filing: ' + sort_trouble(problem))
                        look_back(memory, is_status)
                        settle(memory)
                        file_all(memory, offers, root, delim, is_status, {mailbox_key(wire) for wire in listed})
                        if memory.whole:
                            memory.remember_gone(read_before)
                        memory.prune()
                except Exception as problem:
                    gone = connection_gone(problem)
                    stopped(problem)
                try:
                    if gone:  # a silent server would only be waited for again
                        session.pop_all()
                        box.shutdown()
                    session.close()
                except Exception as problem:
                    if not gone:
                        note('Mail was read, but your mailbox did not sign out cleanly: ' + sort_trouble(problem))
                    try:
                        box.shutdown()
                    except Exception:
                        pass
        finished = True
    except ssl.SSLCertVerificationError:
        raise errors.Oops(mailsettings.CERT_HELP) from None
    except imaplib.IMAP4.error as problem:
        raise errors.Oops('Your mailbox said no (' + str(problem)[:120] + '). It wants an app password, and mail-app access (IMAP) switched on in your email settings.')
    finally:  # mail already acted on stays recorded when a run stops partway; read again, a refusal would count twice
        state['read'] = sorted(seen)
        kept = state.get('sort_seen')
        if isinstance(kept, dict) and isinstance(kept.get('ids'), dict):
            kept_ids = {mailsort.digest(ident) for ident in seen}
            kept['ids'] = {key: value for key, value in kept['ids'].items() if key in kept_ids}
        if not finished:  # the caller never gets the list, and no later run reads this mail again
            set_aside(state, out, unfiled=sorting['enabled'])
    if report is not None:
        report.update(filed=filed, parent=addresses.printable(filed_into), sort_notes=sort_notes)
    return out
