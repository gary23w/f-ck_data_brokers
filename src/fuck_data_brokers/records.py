"""One request record: its reference, its log, and the mail queued for it."""

import secrets

from . import clock, errors, laws, outbound, person


def unsent(state):
    """Every email waiting to go (first letters, then follow-ups), each to the address the broker list has now: a dead one is never used again."""
    avoid = bool(state.get('avoid_apps'))
    items = [{'ref': r['ref'], 'label': 'request', 'subject': r['subject'], 'body': r['body']}
             for r in state['requests'].values()
             if r['state'] == 'draft' and r.get('via') != 'form' and not (avoid and not r.get('sent_at') and r['broker'].startswith('app-'))]
    broker = lambda item: state['brokers'][state['requests'][item['ref']]['broker']]
    return [dict(item, to=broker(item)['email'], broker=broker(item)['name']) for item in items + [m for m in state.get('mail', []) if m['ref'] in state['requests']] if broker(item).get('email')]


def mail_label(label):
    return label.replace('-', ' ').replace('_', ' ')


def new_ref():
    return 'req-' + secrets.token_hex(4)


def log(request, text):
    request.setdefault('log', []).append(clock.day(clock.now()) + '  ' + text)


def form_waiting(request):
    return request['state'] == 'form' or request['state'] == 'draft' and request.get('via') == 'form'


def queue(state, profile, broker, ref, label, subject, body):
    """Put a follow-up email in the queue and write it as a draft file too."""
    draft = outbound.write_draft(person.for_broker(profile, broker), broker['email'], subject, body, ref, label)
    state.setdefault('mail', []).append({'ref': ref, 'label': label, 'subject': subject, 'body': body})
    return draft


def clear_mail(state, match, sent=True):
    """Take mail off the queue because it went, or set it aside unsent. Mail set aside never counts: an answer in it is
    not given, a final notice starts no clock, and a reminder may be written again. Mail that went starts its clock now,
    not when it was written: a broker has its days from the reminder or final notice it got (issue 113)."""
    done, kept = [], []
    for item in state.get('mail', []):
        request = state['requests'].get(item['ref'])
        if not match(item):
            kept.append(item)
            continue
        if request and request['state'] == 'form_followup' and item['label'].startswith('answer-form_'):
            previous = request.pop('form_previous')
            request['state'] = 'answered' if sent else previous
            if sent and previous == 'form' and not request.get('reminded'):
                # Before formproblem existed, a redirect replaced the email body with form text.
                # Keep that text if necessary rather than inventing what the original letter said.
                request['body'] = request.pop('email_body', request['body'])
                request.pop('via', None)
        if request and not sent:
            kind = 'final_notice' if item['label'] == 'final-notice' else item['label'].replace('answer-', '', 1)
            request['answers'] = [k for k in request['answers'] if k != kind]
            request.pop({'final_notice': 'notice_due', 'reminder': 'reminded'}.get(kind, ''), None)
        elif request and item['label'] == 'reminder':
            request['reminded'] = clock.now()
        elif request and item['label'] == 'final-notice':
            request['notice_due'] = clock.now() + laws.NOTICE_DAYS * clock.DAY
        if request:
            log(request, mail_label(item['label']).capitalize() + (' sent.' if sent else ' set aside, not sent.'))
        done.append(item['ref'] + ' (' + item['label'] + ')')
    state['mail'] = kept
    return done


def follow_up(state, ref, label, command):
    """The follow-ups waiting to go under a request's reference, or the one LABEL names, as a match for clear_mail. The
    send page shows each as its own email, so when several wait under one reference the label must say which: the
    reference alone would take them all, and an email that did not go would be recorded as sent or set aside."""
    waiting = [item['label'] for item in state.get('mail', []) if item['ref'] == ref]
    if not label and len(waiting) > 1:
        raise errors.Oops(ref + ' has ' + str(len(waiting)) + ' emails waiting: ' + ', '.join(waiting) + '. Nothing was changed. '
                          'Say which one, for example: ' + command + ' ' + ref + ':' + waiting[0])
    return lambda item: item['ref'] == ref and label in ('', item['label'])
