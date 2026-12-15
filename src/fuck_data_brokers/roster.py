"""Your copy of the broker list: who is on it, who you skip, and what changed since your copy was made."""

import json
import secrets

from . import addresses, clock, errors, laws, outbound, person, records, registry, templates


def import_registry(state, text=None):
    """With text: read one California registry file (used by the tests). Without: fetch every source."""
    if text is None:
        return load_brokers(state)
    found = registry.read_registry(text)
    if len(found) < 20:
        raise errors.Oops('The registry returned almost nothing, so nothing was imported.')
    return take(state, found)


def take(state, found):
    added = sum(1 for key in found if key not in state['brokers'])
    old_addresses = {key: broker.get('email') for key, broker in state['brokers'].items()}
    old_subjects = {key: broker.get('request_subject') for key, broker in state['brokers'].items()}
    for key, broker in found.items():
        state['brokers'][key] = {**state['brokers'].get(key, {}), **broker}
        if 'request_subject' not in broker:
            state['brokers'][key].pop('request_subject', None)
        if not broker.get('email'):
            records.clear_mail(state, lambda item, k=key: item['ref'] in state['requests'] and state['requests'][item['ref']]['broker'] == k, sent=False)
    state['lists'] = registry.shipped()  # the lists this copy was brought up to date with: see keep_current
    # A company the list now reaches only through its own page gets each first letter still waiting for it as a form sheet,
    # so no letter is left addressed to nobody.
    for request in state['requests'].values():
        if request.get('stage'):
            continue
        broker = found.get(request['broker'])
        if broker and not broker['email'] and addresses.form_url(broker) and request['state'] == 'draft' and request.get('via') != 'form':
            request.pop('draft', None)
            request.update(via='form', subject=laws.LAW_NAME[request['law']] + ' [' + request['ref'] + ']',
                           body=templates.form_text(person.need_profile(state), request['law'], request['ref'], request['broker']))
            records.log(request, 'The list now gives only their form: written as a form sheet.')
        elif broker and broker['email'] and request['state'] == 'draft' and (
                old_addresses.get(request['broker']) != broker['email'] or old_subjects.get(request['broker']) != broker.get('request_subject')):
            profile = person.for_broker(person.need_profile(state), broker)
            if request.get('via') == 'form':
                # Only a first, unsent form can switch to a newly published address. A broker may have
                # explicitly sent someone to a form after a letter, and a submitted form needs no second copy.
                if (request['sent_at'] or old_addresses.get(request['broker']) != '' or request['broker'] in state.get('skip', ())
                        or is_app(request['broker']) or (broker.get('business') and not state.get('business'))
                        or profile['place'] not in broker.get('only', laws.PLACES)):
                    continue
                subject, body = templates.first_letter(profile, broker, request['law'], request['ref'])
                request['draft'] = outbound.write_draft(profile, broker['email'], subject, body, request['ref'], 'request')
                request.update(subject=subject, body=body)
                request.pop('via')
                records.log(request, 'The broker now accepts email. Replaced the unsent form with a letter.')
                continue
            if not request['sent_at'] and old_subjects.get(request['broker']) != broker.get('request_subject'):
                request['subject'] = templates.first_letter(profile, broker, request['law'], request['ref'])[0]
            request['draft'] = outbound.write_draft(profile, broker['email'], request['subject'], request['body'], request['ref'], 'request')
    return {'in_registry': len(found), 'new': added, 'with_email': sum(1 for b in found.values() if b['email'])}


def load_brokers(state):
    """Get the broker list: live from every registry, with the copy shipped with this tool standing in for any
    registry that cannot be reached."""
    shipped = json.loads(registry.BUNDLED_LIST.read_text(encoding='utf-8')) if registry.BUNDLED_LIST.exists() else {}
    data, problems = registry.gather(shipped, conditional=False)
    found = registry.usable(data['brokers'])
    if not found:
        raise errors.Oops('Could not reach any registry and there is no bundled list. Check your connection and try again.')
    live = [source for source in registry.SOURCES if source['url']]
    where = 'the live registry and the list shipped with this tool' if len(problems) < len(live) else 'the list shipped with this tool'
    taken = take(state, found)
    gone = {key: broker.get('same_as', '') for key, broker in data['brokers'].items() if broker.get('same_as')}
    gone.update({key: '' for key in registry.corrections().get('left_out', {}) if key not in gone})
    dropped = forget(state, gone)
    unwanted_business(state)  # a company the list now marks as a seller of work contacts: its unsent first letter goes, unless turned on
    unwanted_apps(state)  # when avoiding all app-* platforms, any unsent draft or form for one is discarded on refresh
    return {**taken, 'dropped': dropped, 'from': where}


def keep_current(state):
    """Issue 104: your copy of the list is what letters are written from and sent to, and only "brokers" and "auto" used
    to bring it up to date. Someone who updated the tool and went on with "letters" and "send" kept writing to addresses
    the new lists had found dead. Now the copy is brought up to date first, whenever outdated() says so."""
    if outdated(state):
        try:
            load_brokers(state)
        except Exception:  # the copy you have still works, and the next run tries again
            pass
    return state


def outdated(state):
    """Whether your copy of the list must be brought up to date before this run uses it. Bringing it up to date
    downloads California's registry again (the other lists come with the tool), so it costs a few seconds and a
    connection. state['lists'] is registry.shipped() as it was when the copy was last brought up to date, if ever:
    a copy made by a version older than this fix has none. state['brokers'] is empty before the first list, and holds
    only keys starting 'me-' when the person added brokers by hand ("add") and never loaded the list."""
    # After a change of lists only, never on a timer: corrections (a dead address and its replacement, a company left out)
    # live in more_brokers.json and arrive only with the tool, and "brokers" or "auto" fetch California's registry whenever asked.
    return any(not key.startswith('me-') for key in state['brokers']) and state.get('lists') != registry.shipped()


def discard_draft(state, ref):
    request = state['requests'].pop(ref)
    if request.get('parent'):
        parent = state['requests'][request['parent']]
        parent.pop('reviewed', None)
        for key in ('approval', 'approved_at', 'deletion', 'reason', 'reviewed_copy', 'approved_digest', 'automatic', 'auto_delete'):
            parent.pop(key, None)
        records.log(parent, 'Deletion draft discarded. New manual approval required.')


def forget(state, gone):
    """A company found to be one already listed, or left out on purpose, after your copy of the list was made leaves
    your copy too, so it is not written to twice. A letter for it not yet sent is thrown away. One that already went out
    keeps the broker's record, for its replies, and marks the company it is one with as asked."""
    dropped = 0
    for key, same in sorted(gone.items()):
        if key not in state['brokers']:
            continue
        for ref in [ref for ref, r in state['requests'].items() if r['broker'] == key and r['state'] == 'draft' and not r['sent_at'] and not r.get('sending')]:
            discard_draft(state, ref)
        if any(r['broker'] == key for r in state['requests'].values()):
            if same:
                state['brokers'][key]['same_as'] = same
        else:
            del state['brokers'][key]
            dropped += 1
    return dropped


def add_broker(state, name, email, website='', by_assistant=False):
    """A company on no list. One an AI assistant adds is `unseen`: its letter carries your name, email and city to an address
    nobody has checked, so the tool never sends it on its own. It waits on your send page, where you see the address and
    press send yourself; adding the same address yourself ("add") says you have seen it."""
    name, email = ' '.join(addresses.printable(name).split())[:200], addresses.clean_email(email)
    if not name or not email:
        raise errors.Oops('A broker needs a name and a privacy email address.')
    if not by_assistant:
        for key, broker in state['brokers'].items():
            if broker.get('unseen') and broker.get('email') == email:
                del broker['unseen']
                return key
    key = 'me-' + secrets.token_hex(4)
    state['brokers'][key] = {'name': name, 'email': email, 'website': str(website).strip(), 'rights_url': '', 'source': 'added by an assistant' if by_assistant else 'added by you', **({'unseen': True} if by_assistant else {})}
    return key


APP_PLATFORMS = ('Social media, shops and big tech (entries starting "app-", such as X (Twitter), Discord and Spotify) '
                 'are platforms where you may hold an account, not data brokers. Normally they are written to only when you name '
                 'one with --match. Turn app emails off to stop new letters and forms to every app-* entry (even with --match) and '
                 'discard unsent app-* drafts; requests already sent carry on. Their privacy, data download and account deletion links '
                 'stay available under "apps".')


def is_app(key):
    return str(key or '').startswith('app-')


def apps_avoided(state):
    return bool(state.get('avoid_apps'))


def unwanted_apps(state):
    """When app-* platforms are avoided, discard only unsent first-letter drafts and form sheets for them.
    Requests that already went out (and any queued answers or reminders for them) carry on."""
    if not apps_avoided(state):
        return 0
    gone = [ref for ref, r in state.get('requests', {}).items()
            if is_app(r.get('broker')) and not r.get('sent_at') and not r.get('sending') and r.get('state') in ('draft', 'form', 'form_blocked')]
    for ref in gone:
        discard_draft(state, ref)
    return len(gone)


def app_policy(state, avoid=None):
    """Say whether app-* platforms are avoided, or turn avoiding all app-* emails and forms on or off."""
    if avoid is not None:
        state['avoid_apps'] = bool(avoid)
    removed = unwanted_apps(state) if avoid is True else 0
    brokers = state.get('brokers') or {}
    platforms = sum(1 for k, b in brokers.items() if is_app(k) and not b.get('same_as'))
    with_email = sum(1 for k, b in brokers.items() if is_app(k) and not b.get('same_as') and b.get('email'))
    return {
        'avoid_apps': apps_avoided(state),
        'written_to': not apps_avoided(state),
        'platforms': platforms,
        'with_email': with_email,
        'removed_drafts': removed,
        'what': APP_PLATFORMS,
    }


def apps(state, text=''):
    """Social media, shops and big tech. Nothing is ever written to one of these unless you name it: letters --match NAME.
    That letter leaves your account alone. With --everything it asks for all of it, account included; download your data first.
    When avoid_apps is enabled, all app-* entries are excluded from letters and forms even if named."""
    avoided = apps_avoided(state)
    return [{'name': b['name'],
             'letter': ('excluded (app-* emails are off; use their page, or run "apps on" to allow)' if avoided
                        else 'letters --match "' + b['name'] + '"' if b.get('email') else 'they publish no privacy email; use their page'),
             'their_privacy_page': addresses.form_url(b),
             'download_your_data_first': b.get('export_url', ''), 'close_your_account_yourself': b.get('delete_url', '')}
            for key, b in sorted(state['brokers'].items(), key=lambda item: item[1]['name'].lower()) if is_app(key) and str(text).strip().lower() in b['name'].lower()]


def find_brokers(state, text='', limit=50):
    """Look through the list by name, so you can see who is on it before you write to anyone."""
    skipped, want = set(state.get('skip', [])), str(text).strip().lower()
    went = lambda r: r['state'] != 'draft' or bool(r['sent_at'])
    # A first letter or form sheet only written still waits on your send or forms page. Sorted, so that a request that
    # went out has the last word for its broker.
    asked = {r['broker']: 'already asked' if went(r) else 'form sheet written, not submitted' if r.get('via') == 'form' else 'letter written, not sent'
             for r in sorted(state['requests'].values(), key=went)}
    later = 'not asked yet' if state.get('business') else 'sells work contacts; written to only after "business on"'
    app_status = 'platform (app-*); excluded while app emails are off' if apps_avoided(state) else 'platform (app-*); written to only when named with --match'
    letters = {}  # issue 115: the reference a reply needs, when the broker rewrote the subject line
    for r in sorted(state['requests'].values(), key=lambda r: r.get('sent_at') or 0):
        letters.setdefault(r['broker'], []).append({'ref': r['ref'], 'state': r['state'], 'sent': clock.day(r['sent_at']) if r.get('sent_at') else '', 'theirs': r.get('their_ref', '')})
    found = [{'name': b['name'], 'email': b.get('email', ''), 'website': b.get('website', ''), 'from': b.get('source', ''),
              'status': 'skipped by you' if key in skipped else asked.get(key, app_status if is_app(key) else later if b.get('business') else 'not asked yet'), 'requests': letters.get(key, [])}
             for key, b in sorted(state['brokers'].items(), key=lambda item: item[1]['name'].lower()) if want in b['name'].lower()]
    return {'matching': len(found), 'brokers': found[:limit]}


WORK_CONTACTS = ('Some companies sell the contact details of people at work: name, job, work email and phone, to sales teams. '
                 'They are on the list, but nobody writes to them unless they choose to. Turn it on if a work address of yours could be in such a list.')


def business(state, on=None):
    """Companies that sell work contacts (issue #94): say where things stand, or turn letters to them on or off.
    Turned off, a first letter written for one of them and not yet sent is thrown away, as skip does; one that went out carries on."""
    if on is not None:
        state['business'] = bool(on)
    if on is False:
        unwanted_business(state)
    return {'written_to': bool(state.get('business')), 'companies': sum(1 for b in state['brokers'].values() if b.get('business') and not b.get('same_as')), 'what': WORK_CONTACTS}


def unwanted_business(state):
    """Unless the person turned work-contact sellers on, a first letter to one that nobody has seen yet is thrown away:
    after "business off", and after a list update marks a company already on their list as one. Returns how many."""
    if state.get('business'):
        return 0
    gone = [ref for ref, r in state['requests'].items() if state['brokers'].get(r['broker'], {}).get('business') and r['state'] == 'draft' and not r['sent_at'] and not r.get('sending')]
    for ref in gone:
        discard_draft(state, ref)
    return len(gone)


def skip_brokers(state, text, undo=False):
    """Leave brokers out. You decide who gets a letter: a broker you skip is never written to, and a letter
    already written for it but not yet sent is thrown away. Given a request's reference instead: a first letter not yet
    sent leaves that one broker out the same way; after that, it sets aside only the answer, reminder or notice written
    for that request and not yet sent, and does not count it as sent. REF:LABEL sets aside one of several."""
    want = str(text).strip().lower()
    ref, label = want.partition(':')[::2]
    request = state['requests'].get(ref)
    if request and (label or request['state'] != 'draft' or request['sent_at']):
        return {'set_aside': records.clear_mail(state, records.follow_up(state, ref, label, 'skip'), sent=False)}
    if not want:
        raise errors.Oops('Say which brokers: a word from their name.')
    keys = [request['broker']] if request else [key for key, b in state['brokers'].items() if want in b['name'].lower()]
    skipped = set(state.get('skip', []))
    skipped = skipped - set(keys) if undo else skipped | set(keys)
    state['skip'] = sorted(skipped)
    if not undo:
        for ref in [ref for ref, r in state['requests'].items() if r['broker'] in keys and r['state'] == 'draft' and not r['sent_at'] and not r.get('sending')]:
            discard_draft(state, ref)
        records.clear_mail(state, lambda item: item['ref'] in state['requests'] and state['requests'][item['ref']]['broker'] in keys, sent=False)
    return {'brokers': sorted(state['brokers'][key]['name'] for key in keys), 'skipped_now': not undo}
