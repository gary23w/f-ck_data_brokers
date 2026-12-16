"""Sending through your own mailbox: drafts on disk, and SMTP with an app password or Bridge password."""

import email
import email.utils
import json
import os
import re
import smtplib
import ssl
import time
from email.message import EmailMessage

from . import addresses, errors, mailsettings, storage


SMTP_HELP = ('Sending from here uses your own free mailbox. Create an "app password" in your email account\'s security settings '
             '(the provider needs two-step sign-in turned on first), then run "send" and paste it when asked. It is saved only if you choose setup --mail smtp --remember. '
             'For a provider it does not know, "send" asks for the sending server too, with an optional :port (FDB_SMTP_HOST skips that question; add FDB_SMTP_PORT=465 if the server only takes encrypted connections there). No app password? Use the send page instead; it needs nothing.')


def smtp_host(profile):
    return mailsettings.endpoint(profile, 'SMTP')['host']


# Your own provider refusing to send more is not a dead broker address (issue 139). Posteo answers a new account's 51st
# email in an hour with "521 Spamschutz: Der Versand ist auf 50 E-Mails pro Stunde begrenzt" at the recipient, the same
# step at which a server says an address does not exist. A temporary refusal (4xx) or one that speaks of a limit stops the
# run with nothing marked; what went out before it is recorded, and the rest go on the next run.
LIMIT_WORDS = r'limit|begrenzt|quota|\brate\b|too many|exceed|try again later|temporar|throttl'


class SendingLimit(smtplib.SMTPResponseException):
    """The provider refused to send this email now; it says nothing about the broker's address."""


def sending_limit(answer):
    code, text = answer if isinstance(answer, tuple) and len(answer) == 2 else (0, b'')
    text = text.decode('utf-8', 'replace') if isinstance(text, bytes) else str(text)
    return 400 <= (code or 0) < 500 or bool(re.search(LIMIT_WORDS, text, re.I))


def limited(problem):
    """Whether an error from the mail server is the provider's sending limit."""
    if isinstance(problem, smtplib.SMTPRecipientsRefused):
        return bool(problem.recipients) and all(sending_limit(answer) for answer in problem.recipients.values())
    return isinstance(problem, smtplib.SMTPResponseException) and sending_limit((problem.smtp_code, problem.smtp_error))


def check_sign_in(profile):
    """Outlook.com, Hotmail and Live take only Microsoft's own sign-in (Modern Auth, OAuth2), never a password or an app
    password: https://support.microsoft.com/office/d088b986-291d-42b8-9564-9c414e2aa040 (issue 52). Say so before
    asking for a password the mailbox refuses whatever it is."""
    if smtp_host(profile) == mailsettings.FREE_MAIL['outlook.com']:
        raise errors.Oops('Outlook.com, Hotmail and Live mailboxes take only Microsoft\'s own sign-in, not a password or app password, '
                   'so use setup --mail graph for Microsoft sign-in or use the send page.')


def make_email(profile, to, subject, body, cte=None):
    message = EmailMessage()
    message['From'], message['To'], message['Subject'] = profile['email'], to, subject
    message.set_content(body, cte=cte)
    return message


def write_draft(profile, to, subject, body, ref, label):
    # A draft is written as plain text, with none of the quoted-printable "=" line breaks that some mail programs
    # misread, showing "eras=re" for "erasure" (issue 53). Mail the tool sends itself is still encoded for the wire.
    path = storage.outbox(ref + '-' + label + '.eml')
    with storage.private_output(path) as draft:
        draft.write(bytes(make_email(profile, to, subject, body, '8bit')))
    return str(path)


def ready_message(profile, item, copy=False):
    message = make_email({**profile, 'email': item.get('sender') or profile['email']}, item['to'], item['subject'], item['body'])
    if copy and message['From'] != profile['email']:
        message['Bcc'] = profile['email']  # SMTP does not file a copy in Sent
    message['Date'] = email.utils.formatdate()
    message['Message-ID'] = email.utils.make_msgid(domain=message['From'].rsplit('@', 1)[-1])
    return message


def api_send(client, profile, items, sent):
    for number, item in enumerate(items):
        if number:
            time.sleep(2)
        message = ready_message(profile, item)
        client.send(message)
        sent(dict(item, message_id=message['Message-ID']))


def relay():
    """A sending server set up once for everyone by whoever runs the app (FDB_RELAY_HOST, _PORT, _USER, _PASS, _FROM),
    or None. Letters then go out From FDB_RELAY_FROM with your name on it and Reply-To your own address, so replies
    still reach you, and nobody needs an app password. FDB_RELAY_DAILY_LIMIT caps how many it sends a day."""
    env = {k: os.environ.get('FDB_RELAY_' + k.upper(), '').strip() for k in ('host', 'port', 'user', 'pass', 'from')}
    return env if env['host'] and env['from'] else None


def daily_left():
    """How many more emails the shared server may send today, or None for no limit."""
    try:
        cap = int(os.environ.get('FDB_RELAY_DAILY_LIMIT') or 0)
    except ValueError:
        cap = 0
    return None if cap <= 0 else max(0, cap - sent_today())


def sent_today():
    try:
        return int(json.loads(DAILY_FILE().read_text(encoding='utf-8')).get(time.strftime('%Y-%m-%d'), 0))
    except (OSError, ValueError, AttributeError):
        return 0


def count_one():
    count = sent_today() + 1
    with storage.private_output(DAILY_FILE()) as out:
        out.write(json.dumps({time.strftime('%Y-%m-%d'): count}).encode())


# Where today's count lives. The web app points it at its own folder, so every account shares one limit.
DAILY_FILE = lambda: storage.home() / 'mail-today.json'


def send_each(profile, items, sent, deliver, from_relay='', copy=True):
    """Build each email and hand it to `deliver`, which returns the addresses it refused. See smtp_send."""
    for number, item in enumerate(items):
        if number:
            time.sleep(2)  # no need to look like the spammers we are writing to
        if from_relay and daily_left() == 0:
            raise SendingLimit(421, b'The daily limit of the shared sending server is reached. Try again tomorrow.')
        own = item.get('sender') or profile['email']
        message = ready_message(profile, item, copy=copy is True and not from_relay)
        if from_relay:  # the shared server sends only as its own domain: your name on it, your address to reply to
            del message['From']
            message['From'], message['Reply-To'], message['Bcc'] = email.utils.formataddr((profile.get('name') or '', from_relay)), own, profile['email']
            message.replace_header('Message-ID', email.utils.make_msgid(domain=from_relay.rsplit('@', 1)[-1]))
        elif copy is not True and copy != own:
            message['Reply-To'] = own  # Gmail sends as the connected address; replies still go where brokers know you
        try:
            refused = deliver(message) or {}  # with a Bcc, a dead broker address no longer refuses the whole message
        except smtplib.SMTPRecipientsRefused as problem:
            refused = problem.recipients or {item['to']: None}
        if from_relay:
            count_one()
        if item['to'] in refused:
            if sending_limit(refused[item['to']]):
                code, text = refused[item['to']]
                raise SendingLimit(code, text)
            sent(item, bounced=True)
        else:
            sent(dict(item, message_id=message['Message-ID']))  # a true bounce carries this ID back; see inbound.believed_bounce


def smtp_send(profile, items, password=None, sent=lambda item, bounced=False: None, deliver=None, gmail_from=None, shared=None):
    """Send through your own mailbox. A password is saved only on explicit request in setup.
    The connection is encrypted and the server's identity is checked before the password is given.
    `sent` is called after each email the server accepts, so a failure half way never causes a second copy,
    and with bounced=True for one whose address the server says does not exist; the rest still go.
    `deliver` sends through the web app's Gmail sign-in instead (webgmail.py; `gmail_from` is that address), and
    `shared` through the server set up for everyone (relay())."""
    if deliver:
        return send_each(profile, items, sent, deliver, copy=gmail_from or '')
    if shared:
        options = mailsettings.endpoint(profile, 'SMTP', {}, {'FDB_SMTP_HOST': shared['host'], 'FDB_SMTP_PORT': shared['port'], 'FDB_SMTP_USER': shared['user']})
        password = shared['pass']
    else:
        if not smtp_host(profile):
            raise errors.Oops('This tool does not know the sending server for ' + (addresses.email_domain(profile['email']) or 'your address') + '. Your provider\'s help pages list it (search its name and "SMTP server"). '
                       'Type it when "send" asks, or set FDB_SMTP_HOST to it. No server or app password? Use the send page instead; it needs nothing.')
        check_sign_in(profile)
        options = mailsettings.endpoint(profile, 'SMTP')
        password = password or mailsettings.password(profile, 'SMTP', options)
    host, port = options['host'], options['port']
    context, implicit = mailsettings.context(options), options['implicit']
    with (smtplib.SMTP_SSL(host, port, local_hostname='localhost', timeout=60, context=context) if implicit
          else smtplib.SMTP(host, port, local_hostname='localhost', timeout=60)) as server:  # your computer's name is never given; outlook.com also refuses some names
        if not implicit:
            server.starttls(context=context)
        server.login(options['user'], password)
        send_each(profile, items, sent, server.send_message, shared['from'] if shared else '')

def explain(problem):
    if isinstance(problem, ssl.SSLCertVerificationError):
        return mailsettings.CERT_HELP
    if isinstance(problem, smtplib.SMTPAuthenticationError):
        return 'Your email provider refused that password. It wants an app password, not your normal one. ' + SMTP_HELP
    if limited(problem):
        said = problem.smtp_error if isinstance(problem, smtplib.SMTPResponseException) else next(iter(problem.recipients.values()))[1]
        said = ' '.join((said.decode('utf-8', 'replace') if isinstance(said, bytes) else str(said)).split())[:300]
        return ('Your email provider stopped sending: it limits how many emails you may send, and said "' + said + '". That email did not go out, '
                'and nothing after it was tried. A new account is often held to a few dozen an hour and a few hundred a day for its first week. '
                'Wait an hour, or until tomorrow if it speaks of a day, before sending more.')
    return 'That did not work: ' + str(problem)
