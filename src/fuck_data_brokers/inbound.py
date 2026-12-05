"""Reading replies straight from your own mailbox, read-only, with the same app password as sending."""

import email
import email.policy
import hashlib
import html
import imaplib
import os
import re
import socket
import ssl
import time

from . import addresses, clock, errors, outbound, person, replies


def imap_host(profile):  # the reading server is the sending server's twin: smtp.example.com, imap.example.com
    outbound.check_sign_in(profile)
    host = os.environ.get('FDB_IMAP_HOST') or outbound.smtp_host(profile).replace('smtp', 'imap', 1)
    if not host:
        raise errors.Oops('I do not know your provider\'s mail server. Set FDB_IMAP_HOST, or paste replies with "reply".')
    return host


MAILBOX_WAIT = 120  # seconds of silence from the mail server before the run gives up


def reach(connect, host):
    """The connection to your mailbox, with a limit on how long the server may stay silent. One run works at a time, so
    a server that never answers must not hold up every run after it."""
    before = socket.getdefaulttimeout()
    socket.setdefaulttimeout(MAILBOX_WAIT)  # the connection made now keeps this limit for as long as it lives
    try:
        return connect(host, ssl_context=ssl.create_default_context())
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
    profile, out, seen = person.need_profile(state), [], set(state.get('read', []))
    host, mine = imap_host(profile), {address.lower() for address in person.own_emails(profile)}
    alias = '@' + profile['alias_domain'] if profile.get('alias_domain') else '\0'  # your copies of letters sent from per-broker addresses
    sent = {ref: r for ref, r in state['requests'].items() if r['sent_at'] and r['state'] != 'draft'}
    domains = {}
    for ref, request in sent.items():
        domain = state['brokers'][request['broker']].get('email', '').split('@')[-1]
        if domain and request['state'] not in CLOSED and domain not in SHARED_MAIL | {a.split('@')[-1] for a in mine}:
            domains.setdefault(domain, []).append(ref)
    try:
        with reach(connect, host) as box:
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
                    sender, number = addresses.clean_email(head['From']), item[0].split()[0]
                    if (head['Message-ID'] or '').strip() in seen or sender in mine or sender.endswith(alias):
                        continue
                    # Most precise first: a reference in the subject, then a bounce, whose copy of the letter carries one,
                    # then the domain of a broker with an open request that no other open request shares, since many
                    # brokers write back without the reference, from the day before its letter went out.
                    ref = next((r for r in re.findall(r'req-[0-9a-f]{8}', str(head['Subject']).lower()) if r in sent), None)
                    refs = [r for r in domains.get(sender.split('@')[-1], []) if not arrived or time.mktime(arrived) >= sent[r]['sent_at'] - clock.DAY]
                    if ref or sender.split('@')[0] in ('mailer-daemon', 'postmaster') or len(refs) == 1:
                        wanted.append((ref, number, 'subject') if ref else (None, number, 'bounce') if not refs else (refs[0], number, 'domain'))
            for ref, number, how in wanted:
                raw = next((item[1] for item in box.fetch(number, '(BODY.PEEK[])')[1] if isinstance(item, tuple)), None)
                if raw is None:  # a server may send no body: try again next time
                    continue
                message = email.message_from_bytes(raw, policy=email.policy.default)
                sender, part = addresses.clean_email(message['From']), message.get_body(('plain', 'html'))
                body = part.get_content() if part else ''
                stable = '\0'.join(str(v or '') for v in (message['From'], message['Date'], message['Subject'], body))
                ident = (message['Message-ID'] or '').strip() or ('sha256:' + hashlib.sha256(stable.encode('utf-8') if stable.strip('\0') else raw).hexdigest())
                full = (raw.decode('utf-8', 'replace') + ' '.join(str(piece.get_content()) for piece in message.walk() if piece.get_content_maintype() == 'text')).lower()  # decoded, so no line break splits an address
                bounce = how == 'bounce' or sender.split('@')[0] in ('mailer-daemon', 'postmaster') or any(piece.get_content_type() == 'message/delivery-status' for piece in message.walk())
                if ref is None:  # a bounce carries a copy of the letter's headers, and so its reference, in a part of its own
                    ref = next((r for r in re.findall(r'req-[0-9a-f]{8}', full) if r in sent), '')
                if ident in seen or sender in mine or sender.endswith(alias):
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
                    out.append({'ref': ref, 'broker': broker['name'], 'kind': 'unconfirmed', 'reads_as': replies.classify(text), 'subject': str(message['Subject']), 'answer': None,
                                'meaning': 'Mail came from ' + sender + ', the broker\'s own domain, but it does not name your request, so I changed nothing: it could be about something else, such as an account you hold with them. Read it yourself; if it answers your request, paste it with "reply".'})
                elif bounce or addresses.email_domain(sender) and addresses.email_domain(sender) == addresses.email_domain(broker.get('email')):
                    out.append(replies.read_reply(state, ref, text))
                else:
                    out.append({'ref': ref, 'broker': broker['name'], 'kind': 'stranger', 'answer': None, 'meaning': 'A reply came from ' + (sender or 'an unknown address') + ', which is not the broker\'s own address, so I changed nothing. Read it yourself; if it is theirs, paste it with "reply".'})
    except imaplib.IMAP4.error as problem:
        raise errors.Oops('Your mailbox said no (' + str(problem)[:120] + '). It wants an app password, and mail-app access (IMAP) switched on in your email settings.')
    state['read'] = sorted(seen)
    return out
