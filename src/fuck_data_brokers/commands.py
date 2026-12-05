"""What each menu item and command does when a person runs it."""

import json
import os
import re
import smtplib
import sys
from pathlib import Path

from . import addresses, errors, formcheck, inbound, laws, outbound, pages, person, persona, prompts, records, registry, replies, roster, storage, tracker


def pick_place(default):
    keys = list(laws.PLACES)
    print('Which location should the tool use for your request? Choose Anywhere else for a general privacy-policy request.')
    for number, key in enumerate(keys, 1):
        print('   ' + str(number) + '. ' + laws.PLACES[key][0])
    while True:
        answer = prompts.ask('Pick a number', str(keys.index(default) + 1 if default in keys else len(keys))).lower()
        if answer in ('/back', '/forward'):
            return answer
        number = prompts.menu_number(answer, len(keys))
        if number:
            return keys[number - 1]
        for key in keys:
            if answer in (key, laws.PLACES[key][0].lower()):
                return key
        print('Pick one number from the list. If you move around, pick where you live most of the year. Not sure? Pick ' + str(len(keys)) + '.')


def region_prompt(country):
    country = ' '.join(country.casefold().replace('.', '').split())
    if country in ('uk', 'gb', 'gbr', 'united kingdom', 'great britain', 'england',
                   'scotland', 'wales', 'northern ireland',
                   'united kingdom of great britain and northern ireland'):
        return 'County or local area'
    if country in ('us', 'usa', 'united states', 'united states of america', 'au', 'aus', 'australia'):
        return 'State or territory'
    if country in ('ca', 'can', 'canada'):
        return 'Province or territory'
    if country in ('jp', 'jpn', 'japan', '日本'):
        return 'Prefecture'
    return 'County, province, state or other region'


def do_setup(state):
    old = dict(state.get('profile') or {})
    print('\nWhose details should the brokers remove? Your answers are saved on this computer.')
    print('When you send a request, the broker receives the details in that letter.')
    print('Enter to continue | Ctrl+Q to quit')
    print('Location details are optional. Leave them blank if they do not apply, or type - to clear a saved value.')
    fields = [('name', 'Your full legal name'), ('email', 'Your email address (brokers reply here)'),
              ('email2', 'Another email brokers may have (optional; - to clear)'),
              ('reply_only', 'Is your first address new, made only for these requests? Then letters give brokers only the other one (y/n)'),
              ('country', 'Country or territory (optional)'), ('city', 'Town, city, village or other locality (optional)'),
              ('region', ''), ('place', '')]
    index, back = 0, False
    while True:
        field, label = fields[index]
        if field == 'reply_only' and not old.get('email2', '').strip():
            old['reply_only'] = False  # only one address: brokers are given it whatever it is
            index += -1 if back else 1
            continue
        back = False
        if index == 1:
            print('/back for the previous field | /forward to keep an answer')
        if field == 'region':
            label = region_prompt(old.get('country', '')) + ' (optional)'
        default = ('y' if old.get(field) is True else 'n') if field == 'reply_only' else old.get(field, '')
        answer = pick_place(default) if field == 'place' else prompts.ask(label, default)
        if answer.lower() == '/back':
            if index == 0:
                print('This is the first field.')
            index, back = max(0, index - 1), True
            continue
        if answer.lower() == '/forward':
            if field not in old:
                print('Answer this field first, or press Enter to leave an optional field blank.')
                continue
        elif field == 'reply_only':
            # Kept as a real yes or no, so a "n" kept with Enter when setup asks again stays no.
            if answer.strip().lower() not in ('y', 'yes', 'n', 'no'):
                print('Answer y or n.')
                continue
            old[field] = answer.strip().lower() in ('y', 'yes')
        else:
            old[field] = '' if field in ('city', 'region', 'country', 'email2') and answer == '-' else answer
        index += 1
        if index < len(fields):
            continue
        index = 0
        try:
            person.set_profile(state, old['name'], old['email'], old['city'], old['region'], old['country'], old['place'], '' if old['email2'].strip() == '-' else old['email2'],
                               old.get('reply_only') is True)
            break
        except errors.Oops as problem:
            print('\n' + str(problem) + ' Try again; press Enter to keep an answer.\n')
    saved = state['profile']
    print('Saved. No street address, no birthday, no ID. They get the minimum.'
          + ('\nLetters give brokers only ' + saved.get('email2', '') + ' to find you by, and are sent from ' + saved['email'] + ', which they are asked not to add to your records.' if saved.get('reply_only')
             else '\nLetters will list both email addresses so brokers can find either one.' * ('email2' in saved)))
    rewritten = tracker.redraft(state)
    if rewritten:
        print(str(len(rewritten)) + ' letter' + 's' * (len(rewritten) != 1) + ' not sent yet now carry these details.')
    if old['place'] == 'california':
        print('\n' + person.DROP_TIP)


def do_import(state):
    print('\nLoading brokers and platforms from public registries and reviewed sources...')
    result = roster.load_brokers(state)
    print('Loaded {in_registry:,} entries from {from}.'.format(**result))
    print('New to your list: {new:,} | With an email address: {with_email:,} | Removed: {dropped:,}'.format(**result))
    print(registry.REGISTRY_CREDIT)


BROKER_REGIONS = {
    'Africa': {'south_africa'},
    'Asia': {'india', 'israel', 'japan', 'turkey'},  # Türkiye with Israel under Western Asia, as the UN M49 regions place them
    'Europe': {'eu', 'uk', 'switzerland'},
    'North America': {'california', 'us_other', 'quebec', 'canada_other', 'mexico'},
    'Oceania': {'australia'},
    'South America': {'argentina', 'brazil', 'chile', 'colombia', 'ecuador', 'peru', 'uruguay'},
}


def browse_brokers(state):
    options = list(BROKER_REGIONS) + ['Region unspecified', 'All brokers']
    print('\nChoose a region')
    for number, label in enumerate(options, 1):
        print('  {}. {}'.format(number, label))
    print('  0. Back to menu')
    while True:
        answer = prompts.ask('Region').strip().lower()
        if answer in ('0', 'b', 'back'):
            return
        number = int(answer) if len(answer) == 1 and answer.isdecimal() else 0
        if 1 <= number <= len(options):
            break
        print('Choose a region number, or 0 to go back.')

    label = options[number - 1]
    roster.load_brokers(state)
    known_places = set().union(*BROKER_REGIONS.values())
    matches = []
    for key, broker in state['brokers'].items():
        if key.startswith('app-') or broker.get('same_as'):
            continue
        places = set(broker.get('only') or ())
        if (label == 'All brokers' or places.intersection(BROKER_REGIONS.get(label, ()))
                or (label == 'Region unspecified' and not places.intersection(known_places))):
            matches.append(broker)
    print('\n{} ({} brokers)'.format(label, len(matches)))
    for number, broker in enumerate(sorted(matches, key=lambda b: b['name'].casefold()), 1):
        contact = broker.get('email') or addresses.form_url(broker)
        print('  {}. {}{}'.format(number, broker['name'], ' | ' + contact if contact else ''))
    if label in BROKER_REGIONS:
        print('Based on recorded coverage. Brokers without a known region are under Region unspecified.')


def do_letters(state, limit=20, match=None, everything=False):
    if person.need_profile(state) and not state['brokers']:  # no list yet (the region menu can be left without one): get it now
        print('\nGetting the list of data brokers first...')
        roster.load_brokers(state)
    if match is None:
        match = prompts.ask('\nWrite to every broker, or only names containing a word? (Enter for every broker)')
    made = tracker.prepare(state, limit, match, everything=everything)
    if everything and made:
        print('\nYou asked for everything. A platform that gets one of these letters is asked to close your account and delete all of it. Download your data first: run "apps".')
    if not made:
        print('\nNo new letters to write. Everyone ' + ('matching "' + match + '" ' if match else '') + 'has been asked, publishes no email address (see "forms", or "apps" for a platform), or you have no brokers yet (run "brokers").')
        return
    print('\nEach letter includes your name and email address, plus any second email, locality, region and country or territory you supplied.')
    print('\nWrote ' + str(len(made)) + ' letters. Drafts are in ' + str(storage.home() / 'outbox') + '\n')
    for request in made[:5]:
        broker = state['brokers'][request['broker']]
        print('  ' + request['ref'] + '  ' + broker['name'] + '  <' + broker['email'] + '>')
    if len(made) > 5:
        print('  ... and ' + str(len(made) - 5) + ' more.')
    print('\nSending costs nothing. Use the free mailbox you already have. Two ways:')
    print('  1. Open this page and click one button per letter, then run "sent all":')
    print('       ' + pages.write_send_page(state))
    print('  2. Or run "send" and let this tool send them all. ' + outbound.SMTP_HELP)
    print('\nTip: a separate free address just for this keeps their replies out of your real inbox.')


def do_forms(state, limit=10, match=''):
    tracker.prepare_forms(state, limit, match)
    waiting = [r for r in state['requests'].values() if records.form_waiting(r)]
    if not waiting:
        print('\nNo form-only brokers' + (' matching "' + match + '"' if match else '') + ' waiting. Either you did them all, or run "brokers" first.')
        return
    print('\n' + str(len(waiting)) + ' brokers insist on their own form. Of course they do.')
    print('Open this page. It has each form and your details ready to paste:\n  ' + pages.write_forms_page(state))
    print('You press submit and you do the CAPTCHA. Then run "sent" with the references you finished.')
    print('If a form demands a photo of your ID, close the tab and run "noid" with its reference. The request carries on without it.')


def do_send(state, limit=20):
    if not outbound.smtp_host(person.need_profile(state)):  # a provider it does not know (issue #44): ask, the way it asks for the password
        host = prompts.ask('Sending (SMTP) server for ' + addresses.email_domain(state['profile']['email']) + ', from your provider\'s help pages (Enter if you do not know it)')
        if host:  # never guessed; kept for this run only, so "inbox" in the same session finds it too
            os.environ['FDB_SMTP_HOST'] = host
    outbound.check_sign_in(state['profile'])
    password = None if os.environ.get('FDB_SMTP_PASS') or not outbound.smtp_host(state['profile']) else prompts.read_prompt('App password for ' + state['profile']['email'] + ' (not saved): ', secret=True)
    done = tracker.send_all(state, limit, password)
    print(('Sent: ' + ', '.join(done) + '\nThe clock is running. They hate that.') if done else 'Nothing is waiting to be sent.')


def do_reply(state, ref=None, file=None):
    if ref and not file and not re.fullmatch(r'req-[0-9a-f]{8}', ref) and Path(ref).is_file():
        ref, file = None, ref  # they gave the file and left the reference to be found in it
    if file:
        text = Path(file).read_text(encoding='utf-8', errors='replace')
    else:
        print('Paste the reply. Finish with a line containing only a dot.')
        text = ''.join(iter(lambda: (lambda line: '' if line.strip() == '.' else line)(sys.stdin.readline()), ''))
    if not ref and not replies.find_ref(state, text) and text.strip():
        ref = prompts.ask('Which request is this about (the req-... reference in the subject line)')
    result = replies.read_reply(state, ref, text)
    print('\n' + result['broker'] + ': ' + result['meaning'])
    if result['answer']:
        answer = result['answer']
        print('\nYour answer is written. Reply to their email with this text. It is also on your send page:\n  ' + pages.write_send_page(state) + '\n\n' + answer['body'])


def do_chase(state):
    out = tracker.chase(state)
    if not out['reminders'] and not out['complaints']:
        print('\nNobody to chase today. Come back when they are late. They will be late.')
    print(''.join('\nReminder for ' + item['broker'] + (' placed on your forms page.\n' if item.get('form') else ' written.\n') for item in out['reminders']), end='')
    if any(item.get('to') for item in out['reminders']):
        print('\nSend the reminders from your send page, or run "send":\n  ' + pages.write_send_page(state))
    if any(item.get('form') for item in out['reminders']):
        print('\nSubmit the form reminders from your forms page, then run "sent" with their references:\n  ' + pages.write_forms_page(state))
    for item in out['complaints']:
        print('\n' + item['broker'] + ' ' + item['why'] + '.\nComplain to ' + item['regulator'] + '. ' + item['how'] + '\nInclude: ' + item['include'])


def do_inbox(state):
    found = inbound.inbox(state, None if not inbound.imap_host(person.need_profile(state)) or os.environ.get('FDB_SMTP_PASS') else prompts.read_prompt('App password for ' + state['profile']['email'] + ' (not saved): ', secret=True))
    print('\n\n'.join(item['broker'] + ': ' + item['meaning'] for item in found) or 'No new replies.')
    if any(item['answer'] for item in found):
        print('\nYour answers are written. Send them from your send page, or run "send":\n  ' + pages.write_send_page(state))


def do_more(state):
    print('\n' + ('\n\n'.join(person.more(state)) or 'Nothing checked for where you live yet. The letters are still yours to send.'))


def attempt(action, gap=''):
    try:
        return action() and 0 or 0  # whatever a command returns, working is 0
    except errors.Oops as problem:
        print(gap + str(problem))
    except (EOFError, KeyboardInterrupt):
        print('\nStopped. Nothing was lost.')
        return 130
    except (OSError, smtplib.SMTPException) as problem:
        print(gap + outbound.explain(problem))
    return 1


def do_update_list(args):
    try:
        files = dict(item.split('=', 1) for item in args.files)
        if any(key not in [source['key'] for source in registry.SOURCES] for key in files) or any('=' not in item for item in args.files):
            raise errors.Oops('Use --from KEY=FILE with one of: ' + ', '.join(source['key'] for source in registry.SOURCES))
        report = registry.write_list(args.file, files)
    except (errors.Oops, ValueError) as problem:
        print(str(problem))
        return 1
    print(''.join(label + name + '\n' for label, key in (('new:  ', 'new'), ('gone: ', 'gone'), ('problem: ', 'problems')) for name in report[key]) + report['line'])
    return 0


def do_find(state, text):
    found = roster.find_brokers(state, text)
    print(''.join('  ' + broker['name'] + '  <' + (broker['email'] or 'no email, form only') + '>  ' + broker['status'] + '\n' for broker in found['brokers'])
          + str(found['matching']) + ' brokers match.' + (' Showing the first 50.' if found['matching'] > 50 else ''))


def do_skip(state, text, undo):
    done = roster.skip_brokers(state, text, undo)
    if 'set_aside' in done:
        return print('Set aside, not sent: ' + (', '.join(done['set_aside']) or 'nothing was waiting to go for that request') + '.')
    names = done['brokers']
    print(('No longer skipping ' if undo else 'Skipping ') + str(len(names)) + ' brokers' + (': ' + ', '.join(names[:8]) + (' ...' if len(names) > 8 else '') if names else '.'))


def do_noid(state, ref):
    result = tracker.form_demands_id(state, ref)
    print('\n' + result['broker'] + ': ' + result['meaning'])
    if result.get('answer'):
        print('\nYour answer is written and on your send page:\n  ' + pages.write_send_page(state) + '\n\n' + result['answer']['body'])


def do_checkform(state, ref, url=''):
    found = formcheck.form_check(state, ref, url)
    print('\n' + found['broker'] + ': ' + found['url'] + '\n' + found['meaning'])
    for field in found['fields']:
        if field['required'] != 'no' or field['asks'] not in ('', *formcheck.LETTER_GIVES):
            print('  ' + {'yes': 'required ', 'sometimes': 'sometimes', 'no': 'optional '}[field['required']] + '  ' + field['label'] + ('  (' + field['asks'] + ')' if field['asks'] else ''))


def do_auto(state, limit, send, read):
    done = tracker.routine(state, limit, send, read)
    for label, value, page in [('Brokers new to the list: ', done['new_brokers'], None), ('Letters written:         ', done['letters_written'], None), ('Reminders written:       ', done['reminders_written'], None),
                               ('Sent:                    ', sum('(bounced' not in s for s in done['sent']), None), ('Waiting for you to send: ', done['waiting_to_send'], 'send_page'), ('Forms waiting for you:   ', done['forms_waiting'], 'forms_page')]:
        print(label + str(value) + ('   ' + done[page] if page and value else ''))
    if done['complaints_ready']:
        print('Brokers to complain about: ' + str(done['complaints_ready']) + '   run "chase" to see where')
    print('\n'.join(done['notes']), end='\n' if done['notes'] else '')


def persona_list():
    print('\nBe someone else for the trackers. Data brokers love a profile; give them the wrong one.\n')
    people = list(persona.everyone().values())
    for number, who in enumerate(people, 1):
        print('  {}. {} ({}){}\n       {}'.format(number, who['name'], who['key'], '  [yours]' * who['yours'], who['about']))
    return people


def persona_wear(name, minutes=5, show=False):
    """One session. The state is read and saved around it, never held while the browser reads: a session takes
    minutes, and a scheduled "auto" must not be kept waiting for it."""
    with storage.one_at_a_time():
        runs = (storage.load().get('persona') or {}).get('runs', [])
    if not name and not runs:
        raise errors.Oops('Which persona? Run "persona" to see them, then "persona run NAME".')
    who = persona.get(name or runs[-1]['persona'])
    if not 1 <= minutes <= 60:
        raise errors.Oops('A session lasts 1 to 60 minutes.')
    if not runs:
        print('\n' + persona.WHAT_IT_IS)
    print('\nFor up to ' + str(minutes) + ' minute' + 's' * (minutes != 1) + ' you are: ' + who['name'] + '. Ctrl+C stops it.')
    done = persona.session(who, minutes, show)
    with storage.one_at_a_time():
        state = storage.load()
        persona.record(state, done)
        storage.save(state)
    print('Read ' + str(len(done['read'])) + ' page' + 's' * (len(done['read']) != 1) + ' as ' + who['name'] + '.' + (' ' + str(len(done['failed'])) + ' would not open.') * bool(done['failed'])
          + ' Once is a blip: put "persona run ' + who['key'] + '" on a schedule and let it pile up.')


def do_persona(action='list', name='', minutes=5, show=False):
    if action == 'list':
        persona_list()
        print('\nWear one:  persona run NAME      Add your own:  persona template, then persona add FILE\n\n' + persona.WHAT_IT_IS)
    elif action == 'template':
        print(json.dumps(persona.STARTER, indent=1))
    elif action == 'status':
        with storage.one_at_a_time():
            rows = persona.history(storage.load())
        print(''.join('  {persona}: {sessions} sessions, {pages_read} pages read, {first} to {last}\n'.format(**row) for row in rows) or 'No persona worn yet. Run "persona" to pick one.')
    elif action == 'run':
        persona_wear(name, minutes, show)
    elif not name:
        raise errors.Oops('Say which one: persona ' + action + (' FILE' if action == 'add' else ' NAME'))
    elif action == 'show':
        who = persona.get(name)
        print(who['name'] + '\n' + who['about'] + ''.join('\n  ' + url for url in who['sites']) + ('\nPages last checked ' + who['checked']) * ('checked' in who))
    elif action == 'add':
        who = persona.add(name)
        print('Added ' + who['name'] + ' with ' + str(len(who['sites'])) + ' pages. Wear it: persona run ' + who['key']
              + '\nWorth sharing? Open a pull request that puts the file in the tool\'s personas folder.')
    elif action == 'remove':
        print('Removed ' + persona.remove(name)['name'] + '.')


def persona_menu(state=None):
    people = persona_list()
    print('\n' + persona.WHAT_IT_IS)
    number = prompts.menu_number(prompts.ask('\nWear which one for 5 minutes? (number, or Enter to go back)'), len(people))
    if number:
        persona_wear(people[number - 1]['key'], show=True)
