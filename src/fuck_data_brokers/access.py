"""Access workflows share the ordinary request queue. Only authorize() can create stage two."""

import calendar
import datetime
import hashlib
import json
import re

from . import clock, disclosures, errors, laws, person, records, storage, templates, workflow


SEQUENTIAL = workflow.SEQUENTIAL
MODES = ('delete', 'access', SEQUENTIAL)


def configure(state, mode):
    if mode not in MODES:
        raise errors.Oops('Choose delete, access or access-then-delete.')
    state['request_mode'] = mode
    state.pop('auto_delete', None)  # obsolete preference, never used for approval


def identity(profile):
    return hashlib.sha256(json.dumps(profile, sort_keys=True).encode()).hexdigest()


def binding(state, broker):
    profile = state['profile']
    return identity([profile, person.for_broker(profile, broker)['email']])


def relay_binding(state, key):
    config = state.get('simplelogin')
    alias = state.get('simplelogin_aliases', {}).get(key) if config and config['choice'] == 'auto' else None
    return identity([config, alias])


def same_identity(state, request):
    key = request['broker']
    if key not in state['brokers'] or not state.get('profile'):
        return False
    return (('profile_digest' not in request or request['profile_digest'] == binding(state, state['brokers'][key]))
            and ('relay_digest' not in request or request['relay_digest'] == relay_binding(state, key)))


def bind_legacy(state, request):
    # Old deletion letters carry their lookup details in the original body.
    broker = state['brokers'][request['broker']]
    mine = person.for_broker(state['profile'], broker)
    body = request.get('email_body') or request.get('body', '')
    if '  Full legal name: ' in body:
        details = '\n'.join(templates.details(mine))
        if (details + '\n\n' not in body or person.reply_only_note(mine) not in body
                or request['law'] != person.law_of(state)):
            request['profile_digest'] = None
            return
    request['profile_digest'] = binding(state, broker)


def eligible(state, request):
    broker = state['brokers'].get(request['broker'], {})
    profile = state['profile']
    return (same_identity(state, request) and broker.get('email') and broker['email'] == request['recipient'] and not broker.get('same_as')
            and request['broker'] not in state.get('skip', ()) and profile['place'] in broker.get('only', laws.PLACES)
            and not (state.get('avoid_apps') and request['broker'].startswith('app-'))
            and identity(person.for_broker(profile, broker)) == request['identity'])


def deadline(request):
    sent = request['sent_at']
    if request['law'] != 'gdpr':
        return sent + 45 * clock.DAY  # voluntary check-in
    date = datetime.datetime.fromtimestamp(sent, datetime.timezone.utc)
    year, month = date.year + (date.month == 12), date.month % 12 + 1
    day = min(date.day, calendar.monthrange(year, month)[1])
    return int(date.replace(year=year, month=month, day=day, hour=23, minute=59, second=59).timestamp())


def classify(text, stage, lookup=()):
    """Hints for a person. None of these labels constitutes evidence."""
    body = re.split(r'(?im)^[ \t]*(?:>|on .+ wrote:|from:|-----original message)', text, maxsplit=1)[0].strip().lower()
    for pattern, kind in [
        (r'^delivery failed$', 'bounced'),
        (r'verif|identity|confirm your', 'verification required'),
        (r'partial|incomplete|more to follow|remaining|not yet|only some', 'partial'),
        (r'extension|extend|additional time', 'extension reported'),
        (r'cannot|unable|refus|denied|declin|will not|not deleted', 'refused'),
        (r'no (?:matching )?(?:records?|data|information)|do not (?:hold|have|process)', 'no data reported'),
        (r'https?://|download link', 'link for review'),
    ]:
        if re.search(pattern, body):
            return kind
    if re.fullmatch(r'(?:we (?:have )?deleted your (?:personal )?(?:data|information)|your (?:personal )?data (?:has been|was) deleted)[.!]?', body):
        return 'done' if stage == 'delete' else 'premature deletion reported'
    if stage == 'delete' and re.fullmatch(r'(?:you (?:are|have|have been) opted out|we (?:have )?suppressed your (?:data|record))[.!]?', body):
        return 'suppressed'
    if re.search(r'received|acknowledge|will (?:send|respond)', body):
        return 'acknowledged'
    # Require a labelled value matching an identifier supplied in the request.
    values = {line.partition(':')[2].strip() for line in body.splitlines() if ':' in line}
    if stage == 'access' and 'complete disclosure.' in body and any(address.lower() in values for address in lookup):
        return 'potential disclosure'
    return 'response received'


def references(text):
    return set(re.findall(r'(?<![\w-])req-[0-9a-f]{8}(?![\w-])', text.lower()))


def receive(state, request, text, raw=None, message=None, complete=False):
    if not request['sent_at']:
        raise errors.Oops('Record submission with "sent REF" before processing a reply.')
    source = 'paste' if raw is None else 'size matched' if complete else 'unverified'
    raw = raw or text.encode()
    digest = hashlib.sha256(raw).hexdigest()
    history = request.setdefault('responses', [])
    event = next((item for item in history if item['digest'] == digest), None)
    kind = classify(text[:65536], request['stage'], person.lookup_emails(state['profile']))
    if source == 'paste' and kind == 'response received' and request['stage'] == 'access':
        heading, _, contents = text.partition('\n')
        if heading.strip() == 'Disclosure for ' + request['ref'] and contents.strip():
            kind = 'potential disclosure'
    if (source == 'paste' and kind == 'potential disclosure'
            and ('review_hold' in request or (event and event.get('assessment') != 2))):
        event = None  # explicit resubmission after resolving a hold needs a new review
    if event and request['stage'] == 'access' and not disclosures.available(event.get('copy')):
        if event is history[-1]:
            request.pop('approved_digest', None)
            request.pop('reviewed', None)
        event['copy'] = disclosures.retain(raw)
        if event['copy'] and event['kind'] == 'copy unavailable':
            event['kind'] = kind
            if len(history) == 1:
                request['state'] = event['kind']
    if not event:
        if kind == 'done' and (len(text) > 65536 or (message and message.get_content_type() != 'text/plain')):
            kind = 'response received'
        event = dict(digest=digest, kind=kind, at=clock.now())
        if request['stage'] == 'access':
            event['source'] = source
            event['assessment'] = 2
            event['copy'] = disclosures.retain(raw)
            if not event['copy']:
                kind = 'copy unavailable'
        event['kind'] = kind
        history.append(event)
        request.pop('approved_digest', None)
        if source == 'paste' and kind == 'potential disclosure':
            request.pop('review_hold', None)
        request.pop('reviewed', None)
        if not request.get('sending'):
            records.clear_mail(state, lambda m: m['ref'] == request['ref'], sent=False)
        request['state'] = workflow.outcome(request)
        records.log(request, 'Reply: ' + kind + '.')
    return dict(ref=request['ref'], broker=state['brokers'][request['broker']]['name'], answer=None,
                kind=event['kind'], meaning=event['kind'] + '. Check the original reply and run review ' + request['ref'] + '.')


def pause(request, reason):
    if request.get('stage') == 'access':
        request['review_hold'] = reason
        request.pop('reviewed', None)
        request.pop('approved_digest', None)


def reviewed_copy(request):
    responses = request.get('responses')
    if (responses and 'review_hold' not in request and request['state'] == workflow.outcome(request)
            and responses[-1].get('assessment') == 2):
        latest = responses[-1]
        if latest['kind'] != 'potential disclosure' or latest.get('source') not in ('paste', 'size matched'):
            return None
        key = latest.get('copy')
        if key and key == latest.get('digest') and disclosures.available(key):
            return key
    return None


def queued(state, item, delivering=False):
    request = state['requests'][item['ref']]
    if not allowed(state, request, delivering):
        return False
    if not request.get('stage'):
        return item['label'] != 'reminder' or item['body'].rstrip().endswith('\n' + state['profile']['name'])
    if item['label'] == 'request':
        return request['state'] == 'draft' and (item['subject'], item['body']) == (request['subject'], request['body'])
    return (item['label'] == 'reminder' and request['state'] == 'sent' and workflow.timestamp(request.get('reminded'))
            and (item['subject'], item['body']) == templates.stage_reminder(state['profile'], request))


def allowed(state, request, delivering=False):
    if not workflow.valid(state['requests'], request['ref']):
        return False
    if not request.get('stage'):
        return same_identity(state, request)
    if not storage.lock_available or (request.get('sending') and not delivering) or not eligible(state, request):
        return False
    if request['stage'] == 'access':
        return not request.get('deletion') and request['state'] in ('draft', 'sent') and not request.get('responses') and 'review_hold' not in request
    parent = state['requests'][request['parent']]
    return (request['state'] in ('draft', 'sent') and not request.get('responses')
            and 'access_scan_incomplete' not in state and not parent.get('sending')
            and eligible(state, parent) and workflow.approved(parent, reviewed_copy(parent)))


def renewable(state, child):
    return (child['state'] == 'sent' and child['sent_at'] and not child.get('responses')
            and any(m['ref'] == child['ref'] and m['label'] == 'reminder' for m in state.get('mail', [])))


def pending(state):
    for ref, request in state['requests'].items():
        if request.get('stage') != 'access' or not (request.get('responses') or request.get('review_hold')):
            continue
        if request['mode'] == 'access' and request.get('reviewed'):
            continue
        child = state['requests'].get(request.get('deletion'))
        if not child or ((not child['sent_at'] or renewable(state, child)) and not child.get('sending') and not allowed(state, child)):
            yield ref


def confirm_review(request, digest):
    if request.get('stage') != 'access' or not digest or digest != reviewed_copy(request):
        raise errors.Oops('Review the latest intact disclosure for an access request.')
    request['reviewed'] = digest


def authorize(state, ref):
    request = state['requests'].get(ref, {})
    if not storage.lock_available:
        raise errors.Oops('Deletion approval needs a local folder with working file locks.')
    if 'access_scan_incomplete' in state:
        raise errors.Oops('Finish a successful inbox scan before approving deletion.')
    if (not workflow.valid(state['requests'], ref) or request.get('mode') != SEQUENTIAL or request.get('stage') != 'access' or not request.get('responses')
            or not request['sent_at'] or request.get('sending') or not eligible(state, request)
            or state['brokers'][request['broker']].get('unseen')):
        raise errors.Oops('Choose a sent access-then-delete request with a reply and unchanged details and recipient.')
    copy = reviewed_copy(request)
    if not copy:
        raise errors.Oops('Check review. The latest reply must be an eligible, intact local copy.')
    if request.get('reviewed') != copy:
        raise errors.Oops('Run review --confirm ' + ref + ' and confirm the current disclosure first.')
    broker = state['brokers'][request['broker']]
    child = state['requests'].get(request.get('deletion'))
    if child:
        if child.get('sending') or (child['state'] != 'draft' and not renewable(state, child)):
            raise errors.Oops('Deletion already started. Check list.')
    else:
        if request.get('deletion') or any(r['broker'] == request['broker'] and r is not request for r in state['requests'].values()):
            raise errors.Oops('Another request exists for this broker. Check list.')
        mine = person.for_broker(state['profile'], broker)
        new = records.new_ref(state)
        subject, body = templates.after_access(mine, broker, request, new)
        child = dict(ref=new, parent=ref, broker=request['broker'], law=request['law'], mode=SEQUENTIAL, stage='delete',
                     recipient=broker['email'], identity=request['identity'], profile_digest=binding(state, broker), state='draft', drafted_at=clock.now(),
                     sent_at=0, due_at=0, subject=subject, body=body, answers=[])
        state['requests'][new] = child
        request['deletion'] = new
    if workflow.approved(request, copy):
        return child
    request.pop('auto_delete', None)
    request.pop('automatic', None)
    request.update(approved_digest=copy, approval='manual', approved_at=clock.now(), reason='Explicit user approval')
    records.log(request, request['reason'] + '. Deletion ' + child['ref'] + '.')
    return child
