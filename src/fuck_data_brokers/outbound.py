"""Sending through your own mailbox: drafts on disk, and SMTP with an app password that is never saved."""

import email
import email.utils
import os
import smtplib
import ssl
import time
from email.message import EmailMessage

from . import addresses, errors, storage


# You do not need to pay for an email service. A free mailbox sends these letters fine.
# These are the sending servers of the common free providers; the tool picks one from your address.
FREE_MAIL = {'gmail.com': 'smtp.gmail.com', 'googlemail.com': 'smtp.gmail.com', 'outlook.com': 'smtp-mail.outlook.com', 'hotmail.com': 'smtp-mail.outlook.com',
             'live.com': 'smtp-mail.outlook.com', 'yahoo.com': 'smtp.mail.yahoo.com', 'icloud.com': 'smtp.mail.me.com', 'me.com': 'smtp.mail.me.com'}
SMTP_HELP = ('Sending from here uses your own free mailbox. Create an "app password" in your email account\'s security settings '
             '(the provider needs two-step sign-in turned on first), then run "send" and paste it when asked. It is never saved. '
             'For a provider it does not know, "send" asks for the sending server too (FDB_SMTP_HOST skips that question; add FDB_SMTP_PORT=465 if the server only takes encrypted connections there). No app password? Use the send page instead; it needs nothing.')


def smtp_host(profile):
    return os.environ.get('FDB_SMTP_HOST') or FREE_MAIL.get(addresses.email_domain(profile['email']), '')


def check_sign_in(profile):
    """Outlook.com, Hotmail and Live take only Microsoft's own sign-in (Modern Auth, OAuth2), never a password or an app
    password: https://support.microsoft.com/office/d088b986-291d-42b8-9564-9c414e2aa040 (issue 52). Say so before
    asking for a password the mailbox refuses whatever it is."""
    if smtp_host(profile) == FREE_MAIL['outlook.com']:
        raise errors.Oops('Outlook.com, Hotmail and Live mailboxes take only Microsoft\'s own sign-in, not a password or app password, '
                   'so this tool cannot send or read mail there. Use the send page instead; it needs nothing.')


def make_email(profile, to, subject, body, cte=None):
    message = EmailMessage()
    message['From'], message['To'], message['Subject'] = profile['email'], to, subject
    message.set_content(body, cte=cte)
    return message


def write_draft(profile, to, subject, body, ref, label):
    # A draft is written as plain text, with none of the quoted-printable "=" line breaks that some mail programs
    # misread, showing "eras=re" for "erasure" (issue 53). Mail the tool sends itself is still encoded for the wire.
    storage.outbox(ref + '-' + label + '.eml').write_bytes(bytes(make_email(profile, to, subject, body, '8bit')))
    return str(storage.outbox(ref + '-' + label + '.eml'))


def smtp_send(profile, items, password=None, sent=lambda item, bounced=False: None):
    """Send through your own mailbox. The password is read from the environment or asked for, and never saved.
    The connection is encrypted and the server's identity is checked before the password is given.
    `sent` is called after each email the server accepts, so a failure half way never causes a second copy,
    and with bounced=True for one whose address the server says does not exist; the rest still go."""
    if not smtp_host(profile):
        raise errors.Oops('This tool does not know the sending server for ' + (addresses.email_domain(profile['email']) or 'your address') + '. Your provider\'s help pages list it (search its name and "SMTP server"). '
                   'Type it when "send" asks, or set FDB_SMTP_HOST to it. No server or app password? Use the send page instead; it needs nothing.')
    check_sign_in(profile)
    raw_port = os.environ.get('FDB_SMTP_PORT') or '587'
    try:
        port = int(raw_port)
    except ValueError:
        raise errors.Oops('FDB_SMTP_PORT must be a port number between 1 and 65535.') from None
    if not 1 <= port <= 65535:
        raise errors.Oops('FDB_SMTP_PORT must be a port number between 1 and 65535.')
    host = smtp_host(profile)
    context, implicit = ssl.create_default_context(), port == 465 or os.environ.get('FDB_SMTP_SSL') == '1'  # 465 is encrypted from the first byte (SMTPS); 587 upgrades with STARTTLS
    with (smtplib.SMTP_SSL(host, port, local_hostname='localhost', timeout=60, context=context) if implicit
          else smtplib.SMTP(host, port, local_hostname='localhost', timeout=60)) as server:  # your computer's name is never given; outlook.com also refuses some names
        if not implicit:
            server.starttls(context=context)
        server.login(os.environ.get('FDB_SMTP_USER') or profile['email'], password or os.environ.get('FDB_SMTP_PASS') or '')
        for number, item in enumerate(items):
            if number:
                time.sleep(2)  # no need to look like the spammers we are writing to
            message = make_email({**profile, 'email': item.get('sender') or profile['email']}, item['to'], item['subject'], item['body'])
            if message['From'] != profile['email']:
                message['Bcc'] = profile['email']  # sent from a per-broker address: your own copy, since SMTP mail is not filed in Sent
            # A mail app adds these to a draft; sent from here they are ours to add. Without them mail is spam or refused.
            # The Message-ID uses the sender's own domain, so the computer's name is never given.
            message['Date'], message['Message-ID'] = email.utils.formatdate(), email.utils.make_msgid(domain=message['From'].rsplit('@', 1)[-1])
            try:
                refused = server.send_message(message) or {}  # with a Bcc, a dead broker address no longer refuses the whole message
            except smtplib.SMTPRecipientsRefused:
                refused = {item['to']: None}
            if item['to'] in refused:
                sent(item, bounced=True)
            else:
                sent(dict(item, message_id=message['Message-ID']))  # a true bounce carries this ID back; see inbound.believed_bounce


def explain(problem):
    return 'Your email provider refused that password. It wants an app password, not your normal one. ' + SMTP_HELP if isinstance(problem, smtplib.SMTPAuthenticationError) else 'That did not work: ' + str(problem)
