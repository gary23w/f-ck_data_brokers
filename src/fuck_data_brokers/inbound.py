"""Reading replies straight from your own mailbox, read-only, with the same app password as sending."""

import base64
import email
import email.policy
import email.parser
import hashlib
import html
import imaplib
import os
import re
import socket
import ssl
import time

from . import access, addresses, clock, cloudmail, disclosures, errors, mailsettings, outbound, person, replies, storage


reading_server = mailsettings.reading_server


def imap_host(profile):  # the reading server is the sending server's twin: smtp.example.com, imap.example.com
    outbound.check_sign_in(profile)
    host = mailsettings.endpoint(profile, 'IMAP')['host']
    if not host:
        raise errors.Oops('I do not know your provider\'s mail server. Set FDB_IMAP_HOST, or paste replies with "reply".')
    return host


MAILBOX_WAIT = 120  # seconds of silence from the mail server before the run gives up


def reach(connect, host, options=None):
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
            box.shutdown()
            raise
    finally:
        socket.setdefaulttimeout(before)


def imap_day(stamp):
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


def under(domain, base):
    return bool(domain and base) and (domain == base or domain.endswith('.' + base))


def provider_domains(profile):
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


def carries_sent_id(request, full):
    """Whether a mail quotes the ID one of the request's letters went out with."""
    return any(ident.strip('<> ').lower() in full for ident in request.get('sent_ids') or () if ident.strip('<> '))


def fails_sender_checks(message):
    """Whether your mail provider found that a mail does not come from the domain it names. A provider writes what its
    checks found (SPF, DKIM, DMARC) at the top of each mail it takes in; only that top line is its own, a sender can add
    lines below it. No such line, or one that fails nothing, leaves the mail as it was read before."""
    lines = message.get_all('Authentication-Results') or []
    top = ' '.join(str(lines[0]).lower().split()) if lines else ''
    return bool(re.search(r'\bdmarc=fail\b', top) or re.search(r'\bspf=(?:fail|softfail)\b', top) and not re.search(r'\bdkim=pass\b', top))


def believed_bounce(profile, request, broker, sender, full, forged=False):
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


def unreadable(state, sent, seen, ref, raw, problem):
    """One message the reader cannot take apart, such as one in a character set nobody knows. It is listed once, and
    the rest are still read: one odd message, or one made to trip the reader, must not stop every run after it."""
    try:
        ident = (email.message_from_bytes(raw, policy=email.policy.default)['Message-ID'] or '').strip()
    except Exception:
        ident = ''
    ident = ident or 'sha256:' + hashlib.sha256(raw).hexdigest()
    ref = ref or next((r for r in re.findall(r'req-[0-9a-f]{8}', raw.decode('utf-8', 'replace').lower()) if r in sent), '')
    if ident in seen:
        return None
    seen.add(ident)
    if not ref:
        return None
    return {'ref': ref, 'broker': state['brokers'][sent[ref]['broker']]['name'], 'kind': 'unreadable', 'answer': None,
            'meaning': 'Mail about this request came in that I could not read to the end (' + (str(problem) or type(problem).__name__)[:120] + '), '
                       'so check it yourself: open it in your mail app, and if it answers your request, paste it with "reply".'}


def yours(profile, mine, sender):
    """Mail you sent: from one of your addresses, or your own copy of a letter sent from a per-broker address."""
    return sender in mine or bool(profile.get('alias_domain')) and sender.endswith('@' + profile['alias_domain'])


def thread_links(sent, headers):
    ids = {ident for value in headers for ident in re.findall(r'<[^<>\s]+>', str(value))}
    return {key for key, request in sent.items() if not ids.isdisjoint(request.get('sent_ids', []))}


def thread_headers(message):
    return [value for field in ('References', 'In-Reply-To') for value in message.get_all(field, [])]


def read_message(state, profile, sent, mine, seen, ref, how, raw, fallback=None, complete=False, header_links=frozenset()):
    """What one downloaded message means for your requests: an item to list, or None for mail that is not about them."""
    if sent.get(ref, {}).get('stage') and len(raw) > disclosures.LIMIT:
        return dict(ref=ref, broker=state['brokers'][sent[ref]['broker']]['name'], kind='oversize',
                    meaning='Large mail skipped. Review in your mailbox.', answer=None)
    message = email.message_from_bytes(raw, policy=email.policy.default)
    sender, part = addresses.sender(message['From']), message.get_body(('plain', 'html'))
    body = part.get_content() if part else ''
    if sent.get(ref, {}).get('stage') and how != 'subject' and any(piece.defects for piece in message.walk()):
        raise ValueError('Malformed message')
    stable = '\0'.join(str(v or '') for v in (message['From'], message['Date'], message['Subject'], body))
    ident = (message['Message-ID'] or '').strip() or ('sha256:' + hashlib.sha256(stable.encode('utf-8') if stable.strip('\0') else raw).hexdigest())
    full = (raw.decode('utf-8', 'replace') + ' '.join(str(piece.get_content()) for piece in message.walk() if piece.get_content_maintype() == 'text')).lower()  # decoded, so no line break splits an address
    bounce = how == 'bounce' or sender.split('@')[0] in DAEMONS or any(piece.get_content_type() == 'message/delivery-status' for piece in message.walk())
    if ref is None:  # a bounce carries a copy of the letter's headers, and so its reference, in a part of its own
        ref = next((r for r in re.findall(r'req-[0-9a-f]{8}', full) if r in sent), '')
        if not ref and fallback:
            ref, how = fallback, 'domain'
    if yours(profile, mine, sender):
        return None
    references = access.references(full + ' ' + str(message['Subject']))
    linked = thread_links(sent, thread_headers(message)) | header_links
    correlated = references | linked
    # A thread can require review even when the employee or subject changed.
    # It never substitutes for the exact sender and subject checks below.
    implicated = {key for key in correlated if sent.get(key, {}).get('stage')
                  and (key in linked or (linked and key == ref) or sender == sent[key]['recipient'].lower())}
    if implicated and ref not in implicated:
        ref, how = min(implicated), 'domain'
    if sent.get(ref, {}).get('stage'):
        digest = hashlib.sha256(raw).hexdigest()
        ident = 'access:' + digest
        if ident in seen:
            event = next((e for e in sent[ref].get('responses', []) if e['digest'] == digest), None)
            if not event or 'copy' not in event or disclosures.available(event['copy']):
                return None
        for key in implicated - {ref}:
            access.pause(sent.get(sent[key].get('parent'), sent[key]), 'conflicting references')
        if ref in correlated and (not bounce or how == 'thread') and (how != 'subject' or correlated != {ref}):
            seen.add(ident)
            access.pause(sent.get(sent[ref].get('parent'), sent[ref]), 'check thread and request references')
            return dict(ref=ref, broker=state['brokers'][sent[ref]['broker']]['name'], kind='unconfirmed',
                        meaning='Check thread and request references.', answer=None)
    elif ident in seen:
        return None
    seen.add(ident)  # downloaded once, read once: a bounce of other mail, or of an old address, is not fetched again
    if not ref:
        return None
    broker = state['brokers'][sent[ref]['broker']]
    # A bounce counts only if it names the address the letter goes to now, wherever it was found: a letter sent
    # again to a corrected address has not bounced. A server still trying ("Action: delayed") has not given up.
    if bounce and (broker.get('email') or '\0').lower() not in full:
        return None
    text = str(message['Subject'] or '') + '\n' + (html.unescape(re.sub(r'<[^<>]+>', ' ', body)) if part and part.get_content_subtype() == 'html' else body)[:replies.READ_LIMIT]
    actions = re.findall(r'^action:\s*([a-z]+)', full, re.M)
    if bounce and actions and 'failed' not in actions:
        return {'ref': ref, 'broker': broker['name'], 'kind': 'delayed', 'answer': None, 'meaning': 'Your mail server has not delivered the letter yet and is still trying. Nothing changed; if it gives up, that bounce will be read.'}
    forged = fails_sender_checks(message)
    if bounce and not believed_bounce(profile, sent[ref], broker, sender, full, forged):
        return {'ref': ref, 'broker': broker['name'], 'kind': 'unconfirmed', 'reads_as': replies.classify(text), 'subject': addresses.printable(message['Subject'])[:200], 'answer': None,
                'meaning': 'This says your letter bounced, but it came from ' + (sender or 'an unknown address') + ', which is neither your own mail provider nor the broker, '
                           'and it does not carry the ID your letter went out with. Anyone can put "mailer-daemon" in front of their own domain, so I changed nothing. '
                           'If your letter really did not arrive, paste this with "reply".'}
    if how == 'domain' and ref not in full and not (bounce and carries_sent_id(sent[ref], full)):
        return {'ref': ref, 'broker': broker['name'], 'kind': 'unconfirmed', 'reads_as': replies.classify(text), 'subject': addresses.printable(message['Subject'])[:200], 'answer': None,
                'meaning': 'Mail came from ' + sender + ', the broker\'s own domain, but it does not name your request, so I changed nothing: it could be about something else, such as an account you hold with them. Read it yourself; if it answers your request, paste it with "reply".'}
    if forged and not bounce:
        return {'ref': ref, 'broker': broker['name'], 'kind': 'unconfirmed', 'reads_as': replies.classify(text), 'subject': addresses.printable(message['Subject'])[:200], 'answer': None,
                'meaning': 'Mail that says it is from ' + (sender or 'an unknown address') + ' did not pass your mail provider\'s checks that it really comes from that domain, so I changed nothing. '
                           'Read it yourself; if you are sure it is theirs, paste it with "reply".'}
    reads = replies.classify(text, state.get('learned', ())) if bounce else ''
    if bounce and reads != 'bounced':
        # A bounce says one thing: the letter did not arrive. Mail dressed as one (a "mailer-daemon" name, a delivery-report
        # part) skips the checks a reply must pass, so whatever else it says (deleted, use our form, write to another
        # address) is not acted on.
        return {'ref': ref, 'broker': broker['name'], 'kind': 'unconfirmed', 'reads_as': reads, 'subject': addresses.printable(message['Subject'])[:200], 'answer': None,
                'meaning': 'Mail from ' + (sender or 'an unknown address') + ' looks like a delivery report, but it does not plainly say your letter could not be delivered, so I changed nothing. '
                           'Read it yourself; if it answers your request, paste it with "reply".'}
    # From the broker's own domain, or, where that domain is one anyone can sign up at, from the broker's own address only.
    home = addresses.email_domain(broker.get('email'))
    theirs = sender == (broker.get('email') or '').lower() or home not in SHARED_MAIL and addresses.plain_domain(sender) == home
    if sent[ref].get('stage') and (bounce or addresses.plain_domain(sender) and theirs):
        if bounce:
            return access.receive(state, sent[ref], 'Delivery failed', raw)
        subject_refs = access.references(str(message['Subject']))
        subject = re.sub(r'^(?:re:\s*)+', '', str(message['Subject']), flags=re.I)
        if (how != 'subject' or subject.casefold() != sent[ref]['subject'].casefold() or subject_refs != {ref} or len(message.get_all('Subject', [])) != 1
                or len(message.get_all('In-Reply-To', [])) > 1
                or (message.get('In-Reply-To') and sent[ref].get('sent_ids')
                    and str(message['In-Reply-To']) not in sent[ref]['sent_ids'])
                or len(message.get_all('From', [])) != 1 or sender != sent[ref]['recipient'].lower()):
            return {'ref': ref, 'broker': broker['name'], 'kind': 'unconfirmed', 'answer': None, 'meaning': 'Reference mismatch.'}
        content = body if part and part.get_content_type() == 'text/plain' else text.partition('\n')[2]
        complete = complete and not any(piece.defects for piece in message.walk())
        return access.receive(state, sent[ref], content, raw, message, complete)
    if bounce or addresses.plain_domain(sender) and theirs:
        return replies.read_reply(state, ref, text)
    return {'ref': ref, 'broker': broker['name'], 'kind': 'stranger', 'answer': None, 'meaning': 'A reply came from ' + (sender or 'an unknown address') + ', which is not the broker\'s own address, so I changed nothing. Read it yourself; if it is theirs, paste it with "reply".'}


MISSING_FOLDERS = 'Not read, because your mailbox has no folder by this name (check FDB_IMAP_FOLDERS): '


def mail_folders():
    """The folders to read, from FDB_IMAP_FOLDERS (comma separated), INBOX when it is not set. A mail rule can file
    the brokers' replies into a folder of their own, where a look at INBOX alone never finds them."""
    return [name.strip() for name in os.environ.get('FDB_IMAP_FOLDERS', 'INBOX').split(',') if name.strip()]


def imap_folder(name):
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


def begin_scan(state):
    queued = {item['ref'] for item in state.get('mail', [])}
    active = any(r.get('mode') == access.SEQUENTIAL and r.get('stage') == 'access' and r.get('sent_at')
                 and (not state['requests'].get(r.get('deletion'), {}).get('reminded') or r.get('deletion') in queued)
                 for r in state['requests'].values())
    if active:
        if not storage.lock_available:
            raise errors.Oops('Sequential inbox scans need a local folder with working file locks.')
        if not state.get('access_scan_incomplete'):
            state['access_scan_incomplete'] = True
            storage.save(state)  # persist the hold even if a scan is interrupted


def inbox(state, password=None, connect=None, missing=None, interactive=False):
    folders = [] if missing is None else missing
    begin_scan(state)
    try:
        found = read_mail(state, password, connect, folders, interactive)
    except Exception:
        if state.get('access_scan_incomplete'):
            storage.save(state)
        raise
    if not folders and state.pop('access_scan_incomplete', None):
        storage.save(state)
    return found


def read_mail(state, password=None, connect=None, missing=None, interactive=False):
    """Read the brokers' replies straight from your own mailbox, the way a mail app does: this computer to your
    provider, nobody in between. It only looks, it changes nothing there, and it asks only for mail about your requests:
    mail whose subject carries one of your references, bounces, whose copy of your letter carries one, and mail from the
    domain of a broker with an open request, when no other open request shares that domain, since many brokers write
    back without the reference; all of it from the day the letter went out. It asks the server once for the list and
    once for the senders and subjects, and downloads only the messages it reads. A reply is acted on only when it comes from the broker's
    own mail domain and names the request, or is a bounce that names the address the letter goes to now and says the
    letter failed. Mail from the broker's domain that does not name the request, such as a receipt from a company you
    are also a customer of, is listed for you to read and changes nothing."""
    profile, out, seen = person.need_profile(state), [], set(state.get('read', []))
    mine = {address.lower() for address in person.own_emails(profile)}
    sent = {ref: r for ref, r in state['requests'].items() if r['sent_at'] and r['state'] != 'draft'}
    staged = any(r.get('stage') for r in sent.values())
    domains = {}
    for ref, request in sent.items():
        domain = addresses.email_domain(state['brokers'][request['broker']].get('email'))
        if domain and request['state'] not in CLOSED and domain not in SHARED_MAIL | {a.split('@')[-1] for a in mine}:
            domains.setdefault(domain, []).append(ref)

    def match_header(sender, subject, ident, arrived, links):
        sender = addresses.sender(sender)
        if yours(profile, mine, sender):
            return None
        ref = next((r for r in re.findall(r'req-[0-9a-f]{8}', str(subject).lower()) if r in sent), None)
        if (ident or '').strip() in seen and not staged:
            return None
        if ref and not (sent[ref].get('stage') and arrived and arrived < sent[ref]['sent_at']):
            return ref, 'subject', None
        if links:
            return min(links), 'thread', None
        if ref:
            return None
        refs = [r for r in domains.get(addresses.plain_domain(sender), []) if not arrived or arrived >= sent[r]['sent_at'] - clock.DAY]
        if sender.split('@')[0] in DAEMONS:
            return None, 'bounce', refs[0] if len(refs) == 1 else None
        for key, request in sent.items():
            if request.get('stage') and sender == request['recipient'].lower() and (not arrived or arrived >= request['sent_at']):
                return key, 'domain', None
        if len(refs) == 1:
            return refs[0], 'domain', None

    def select(sender, subject, ident, arrived, thread):
        links = {key for key in thread_links(sent, thread) if sent[key].get('stage')} if staged else set()
        pick = match_header(sender, subject, ident, arrived, links)
        if not pick:
            return None, None, None
        # Keep the header association even if parsing or decoding the body fails.
        named = access.references(str(subject))
        exact = addresses.sender(sender)
        keys = links | {key for key, r in sent.items() if r.get('stage') and
                        (r['recipient'].lower() == exact or key in named)}
        return pick, keys, links

    def hold(keys, reason):
        for key in keys:
            request = sent[key]
            access.pause(sent.get(request.get('parent'), request), reason)

    def consume(pick, raw, keys, links, complete=False):
        ref, how, fallback = pick
        if keys and len(raw) > disclosures.LIMIT:
            hold(keys, 'oversize')
            ref = min(keys)
            out.append(dict(ref=ref, broker=state['brokers'][sent[ref]['broker']]['name'],
                            kind='oversize', meaning='Large mail skipped. Review in your mailbox.', answer=None))
            return
        try:
            found = read_message(state, profile, sent, mine, seen, ref, how, raw, fallback, complete, links)
        except Exception as problem:  # one odd message never stops the rest, nor every run after it
            hold(keys, 'unreadable')
            if sent.get(ref, {}).get('stage'):
                found = dict(ref=ref, broker=state['brokers'][sent[ref]['broker']]['name'], kind='unreadable', answer=None)
            else:
                found = unreadable(state, sent, seen, ref, raw, problem)
        if found:
            if sent.get(found['ref'], {}).get('stage'):
                found.pop('subject', None)
                if found['kind'] in ('unreadable', 'unconfirmed', 'stranger', 'delayed'):
                    found['meaning'] = 'Unverified mail. Check your mailbox manually.'
                if found['kind'] in ('oversize', 'unreadable', 'unconfirmed', 'delayed', 'stranger') and how == 'subject':
                    hold({found['ref']}, found['kind'])
            out.append(found)

    first = min((r['sent_at'] for r in sent.values()), default=0)
    settings = mailsettings.load(profile)
    try:
        if settings.get('transport') in cloudmail.PROVIDERS:
            if sent:
                client = cloudmail.connect(settings, interactive)
                for sender, subject, ident, arrived, thread, download in client.messages(first - clock.DAY, staged):
                    if not addresses.sender(sender) and state.get('access_scan_incomplete'):
                        raise errors.Oops('Missing mailbox sender. Sequential deletion paused.')
                    pick, keys, links = select(sender, subject, ident, arrived, thread)
                    if pick:
                        try:
                            raw = download()
                        except Exception:
                            hold(keys, 'download failed')
                            raise
                        if not raw and state.get('access_scan_incomplete'):
                            hold(keys, 'missing reply')
                            raise errors.Oops('Missing reply. Sequential deletion paused.')
                        consume(pick, raw, keys, links)
            return out
        host = imap_host(profile)
        options = mailsettings.endpoint(profile, 'IMAP')
        password = password or mailsettings.password(profile, 'IMAP', options)
        with reach(connect, host, options) as box:
            box.login(options['user'], password)
            folders = mail_folders()
            if not folders and state.get('access_scan_incomplete'):
                raise errors.Oops('No folders selected. Sequential deletion paused.')
            for folder in folders:
                # A folder the server does not have answers NO and is passed over.
                if box.select(imap_folder(folder), readonly=True)[0] != 'OK':
                    if missing is not None:  # a typo in FDB_IMAP_FOLDERS would otherwise read nothing without a word
                        missing.append(folder)
                    continue
                # One search for everything since the first letter went out, and three header lines of each; the matching is
                # done here. Staged replies are compared by content because IDs can be reused.
                status, found_ids = box.search(None, 'SINCE', imap_day(first)) if sent else ('OK', [b''])
                if (status != 'OK' or not found_ids or found_ids[0] is None) and state.get('access_scan_incomplete'):
                    raise errors.Oops('Incomplete mailbox search. Sequential deletion paused.')
                numbers = (found_ids[0] or b'').split() if status == 'OK' and found_ids else []
                wanted = []
                for start in range(0, len(numbers), 500):
                    batch = numbers[start:start + 500]
                    fields = '(INTERNALDATE ' + ('RFC822.SIZE ' if staged else '') + 'BODY.PEEK[HEADER.FIELDS (FROM SUBJECT MESSAGE-ID)]'
                    if staged:
                        fields = fields.replace('MESSAGE-ID', 'MESSAGE-ID REFERENCES IN-REPLY-TO')
                    fields += '<0.65537>)' if staged else ')'
                    status, headers = box.fetch(b','.join(batch), fields)
                    if state.get('access_scan_incomplete') and (status != 'OK' or sum(isinstance(h, tuple) for h in headers) < len(batch)):
                        raise errors.Oops('Incomplete mailbox headers. Sequential deletion paused.')
                    for item in headers:
                        if not isinstance(item, tuple):  # a server may slip another message's flag change in
                            continue
                        try:  # header lines no parser takes are passed over, and the rest still looked at
                            if staged and len(item[1]) > 65536:
                                raise ValueError('Oversized mailbox header')
                            head, arrived = email.parser.BytesHeaderParser(policy=email.policy.default).parsebytes(item[1]), imaplib.Internaldate2tuple(item[0])
                            if state.get('access_scan_incomplete') and (head.defects or not head['From']):
                                raise ValueError('Missing mailbox metadata')
                            pick, keys, links = select(head['From'], head['Subject'], head['Message-ID'],
                                                       time.mktime(arrived) if arrived else None, thread_headers(head))
                        except Exception:
                            if state.get('access_scan_incomplete'):
                                raise errors.Oops('Unreadable mailbox header. Sequential deletion paused.') from None
                            continue
                        if pick:
                            hint = re.search(rb'RFC822\.SIZE (\d+)', item[0], re.I)
                            size = int(hint[1]) if hint else None
                            if size and size > disclosures.LIMIT and keys:
                                hold(keys, 'oversize')
                                pick = (min(keys), 'subject', None)
                                out.append(dict(ref=pick[0], broker=state['brokers'][sent[pick[0]]['broker']]['name'],
                                                kind='oversize', meaning='Large mail skipped. Review in your mailbox.', answer=None))
                                continue
                            wanted.append((pick, item[0].split()[0], size, keys, links))
                for pick, number, size, keys, links in wanted:
                    # Ask for one extra byte so truncation cannot look like a complete disclosure.
                    bounded = staged and (bool(keys) or not pick[0] or sent[pick[0]].get('stage'))
                    query = '(BODY.PEEK[]<0.' + str(disclosures.LIMIT + 1) + '>)' if bounded else '(BODY.PEEK[])'
                    status, parts = box.fetch(number, query)
                    raw = next((item[1] for item in parts if isinstance(item, tuple)), None)
                    if keys and not size:
                        hold(keys, 'unknown message length')
                    if bounded and size and raw and len(raw) != size:
                        hold(keys, 'truncated')
                        raise errors.Oops('Incomplete message. Check the original reply and repeat the inbox scan.')
                    if status == 'OK' and raw and not (bounded and not pick[0] and len(raw) > disclosures.LIMIT):
                        consume(pick, raw, keys, links, bool(size) and len(raw) == size)
                    elif bounded and state.get('access_scan_incomplete'):
                        hold(keys, 'missing reply')
                        raise errors.Oops('Missing reply. Sequential deletion paused.')
    except ssl.SSLCertVerificationError:
        raise errors.Oops(mailsettings.CERT_HELP) from None
    except imaplib.IMAP4.error as problem:
        raise errors.Oops('Your mailbox said no (' + str(problem)[:120] + '). It wants an app password, and mail-app access (IMAP) switched on in your email settings.')
    finally:  # mail already acted on stays recorded when a run stops partway; read again, a refusal would count twice
        state['read'] = sorted(seen)
    return out
