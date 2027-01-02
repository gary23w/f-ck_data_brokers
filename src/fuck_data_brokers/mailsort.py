"""File broker mail into a parent folder, one subfolder per request status. Off unless the person turns it on."""

from __future__ import annotations

import email
import email.policy
import hashlib
import os
import re
from collections.abc import Iterable
from typing import Any

from . import errors, mailsettings
from .shapes import MailSettings, Profile, State


DEFAULT_PARENT = 'Data brokers'
LEAF = re.compile(r'^[a-z][a-z0-9_]{0,39}$')
# Listed for the person, or still waiting on them. Sorting never moves these out of the inbox or spam. A bounce leaves
# the next move to the person (find another address), and so does a refusal the tool could not answer: those are marked
# "leave" when read, and may_file keeps them where they are too.
STAY = ('unconfirmed', 'stranger', 'unreadable', 'unclear', 'delayed',
        'click_link', 'use_form', 'wants_id', 'wants_details', 'moved', 'bounced')
# Request states that still need the person, even if an earlier accepted reply could otherwise be filed.
STAY_STATES = ('draft', 'form', 'id_wall', 'form_blocked', 'form_followup')


def parent_name(value: object) -> str:
    """A folder name a person typed: no path steps, no line breaks, and not empty."""
    name = str(value or '').strip()
    if not name or len(name) > 80 or any(letter in name for letter in '\r\n\0') or name in ('.', '..') or '/' in name or '\\' in name:
        raise errors.Oops('Enter a folder name of up to 80 letters, with no slash or line break.')
    return name


def kept(settings: MailSettings) -> dict[str, Any]:
    """The sort settings that were saved, whatever the environment says for this run."""
    stored = settings.get('sort') or {}
    return {'enabled': bool(stored.get('enabled')), 'parent': parent_name(stored.get('parent') or DEFAULT_PARENT)}


def overrides() -> dict[str, tuple[str, Any]]:
    """The settings the environment decides for this run, each with the variable that does."""
    found: dict[str, tuple[str, Any]] = {}
    flag = os.environ.get('FDB_SORT', '').strip().lower()
    if flag in ('on', '1', 'true', 'yes'):
        found['enabled'] = ('FDB_SORT', True)
    elif flag in ('off', '0', 'false', 'no'):
        found['enabled'] = ('FDB_SORT', False)
    named = os.environ.get('FDB_SORT_FOLDER', '').strip()
    if named:
        found['parent'] = ('FDB_SORT_FOLDER', parent_name(named))
    return found


def config(settings: MailSettings | None = None) -> dict[str, Any]:
    """Whether sorting is on, and the parent folder. Environment values override the saved ones for this run."""
    if settings is None:
        try:
            settings = mailsettings.load()
        except errors.Oops:
            settings = {}
    try:
        chosen = overrides()
    except errors.Oops:
        return dict(kept(settings), enabled=False)
    return dict(kept(settings), **{key: value for key, (_name, value) in chosen.items()})


def env_problem() -> str:
    """What is wrong with FDB_SORT_FOLDER, or empty. A bad value turns sorting off for the run rather than stopping it:
    no mail goes to a folder the person did not choose, and reading mail still works."""
    try:
        overrides()
    except errors.Oops as problem:
        return 'FDB_SORT_FOLDER is not a usable folder name (' + str(problem) + '), so sorting is off for this run.'
    return ''


def write_needed(settings: MailSettings | None = None) -> bool:
    """OAuth mail needs a write permission only while sorting is on."""
    return bool(config(settings)['enabled'])


def save(profile: Profile, enabled: bool | None = None, parent: str | None = None) -> dict[str, Any]:
    """Save the sort settings given and leave the others as they were saved. Returns what holds for this run."""
    saved = dict(mailsettings.load(profile))
    stored = dict(saved.get('sort') or {})
    if enabled is not None:
        stored['enabled'] = bool(enabled)
    if parent is not None:
        stored['parent'] = parent_name(parent)
    saved['sort'] = stored
    if set(saved) == {'sort'} and kept(saved) == kept({}):
        saved = {}  # nothing but the defaults needs no file
    mailsettings.save(saved)
    return config(saved)


def may_file(item: dict[str, Any]) -> bool:
    """Whether this message was accepted as an answer and does not still need the person."""
    return bool(item.get('ref')) and item.get('kind') not in STAY and not item.get('leave')


def status_folder(state: State, item: dict[str, Any]) -> str:
    """The subfolder for one accepted answer, or empty when the message should stay where it is."""
    if not may_file(item):
        return ''
    ref = item.get('ref')
    request = state.get('requests', {}).get(ref) if ref else None
    key = str((request or {}).get('state') or '')
    # An answer, final notice or reminder still to go out keeps the request in front of the person.
    if any(isinstance(waiting, dict) and waiting.get('ref') == ref for waiting in state.get('mail') or ()):
        return ''
    if key in status_keys():
        return key
    return ''


def folder_path(parent: str, leaf: str, delimiter: str = '/') -> str:
    if not delimiter or not LEAF.fullmatch(leaf):
        return ''
    clean = parent_name(parent)
    if delimiter in clean:
        return ''
    return clean + delimiter + leaf


def status_keys() -> tuple[str, ...]:
    """Every subfolder sorting may create or touch. "answer_waiting" is only a label status shows, never a request's state."""
    from . import tracker  # tracker imports this module
    return tuple(key for key in tracker.STATE_WORDS if key not in STAY_STATES and key != 'answer_waiting')


def status_line(settings: MailSettings | None = None) -> str:
    problem = env_problem()
    if problem:
        return 'off for now: ' + problem
    now = config(settings)
    if now['enabled']:
        return 'on, into "' + now['parent'] + '" by request status (run "sort off" to change it)'
    return 'off (run "sort on" to file broker mail by request status)'


def filed_line(count: int, parent: object) -> str:
    return 'Filed ' + str(count) + ' message' + 's' * (count != 1) + ' into "' + str(parent or DEFAULT_PARENT) + '" by status.'


def oauth_note(transport: str) -> str:
    if transport == 'gmail':
        return 'Gmail sign-in must include permission to change mail. Run "setup --mail gmail" again so Google asks for it.'
    if transport == 'graph':
        return 'Microsoft sign-in must include Mail.ReadWrite. Run "setup --mail graph" again so Microsoft asks for it. Add that permission on your app registration too.'
    return ''


def digest(*parts: object) -> str:
    return hashlib.sha256('\0'.join(str(part or '') for part in parts).encode('utf-8', 'replace')).hexdigest()[:20]


def content_print(raw: bytes) -> str:
    """What a message says, to know it again after a move gave it a new number. Headers a server adds on the way are
    left out; everything the reading goes by is in."""
    try:
        message = email.message_from_bytes(raw, policy=email.policy.default)
        heads = [' '.join(str(value).split()) for name in ('From', 'Date', 'Subject', 'Message-ID', 'In-Reply-To', 'References', 'Authentication-Results')
                 for value in message.get_all(name, ())]
    except Exception:
        heads = []
    body = re.split(rb'\r?\n\r?\n', raw, maxsplit=1)[-1].replace(b'\r\n', b'\n').strip()
    return digest(*heads, hashlib.sha256(body).hexdigest())


class Memory:
    """What sorting knows about each exact message, by the name the mailbox itself gives it: an IMAP folder, UIDVALIDITY
    and UID, or the provider's own id. Never by Message-ID, which whoever writes a mail chooses."""

    def __init__(self, state: State, mailbox: str) -> None:
        saved = state.get('sort_seen')
        owner = digest(mailbox.lower())
        kept: dict[str, Any] = saved if isinstance(saved, dict) and saved.get('mailbox') == owner else {'mailbox': owner}
        for part in ('mail', 'filed', 'unreadable'):
            old = kept.get(part)
            kept[part] = {key: value for key, value in old.items() if isinstance(value, dict)} if isinstance(old, dict) else {}
        old_ids = kept.get('ids')
        kept['ids'] = {key: value for key, value in old_ids.items() if isinstance(value, str)} if isinstance(old_ids, dict) else {}
        state['sort_seen'] = kept
        self.mail: dict[str, dict[str, Any]] = kept['mail']
        self.filed: dict[str, dict[str, Any]] = kept['filed']  # by content, since a move can change the name
        self.filed_ids = {record.get('id') for record in self.filed.values()}
        self.listed: set[str] = set()
        self.taken: set[str] = set()  # Message-IDs some message already stands for
        self.unreadable: dict[str, dict[str, Any]] = kept['unreadable']  # messages too large or unreadable, by id
        # Every Message-ID sorting has seen, tied to what that message said. Kept after the message is gone, so a later
        # message reusing the ID is known to be another one. An empty value means the message was never seen by sorting.
        self.ids: dict[str, str] = kept['ids']
        self.ids_listed: set[str] = set()
        self.fresh: set[str] = set()
        self.whole = True  # whether every folder was listed in full

    def get(self, key: str, mark: str) -> dict[str, Any] | None:
        entry = self.mail.get(key) if key else None
        if entry is None or entry.get('mark') != mark:
            return None
        self.listed.add(key)
        self.taken.add(entry.get('id', ''))
        return entry

    def put(self, key: str, mark: str, ident: str, item: dict[str, Any] | None, raw: bytes = b'') -> dict[str, Any]:
        entry: dict[str, Any] = {'mark': mark, 'id': digest(ident)}
        self.taken.add(entry['id'])
        if ident and raw:
            self.ids.setdefault(entry['id'], content_print(raw))
            self.ids_listed.add(entry['id'])
        if item and may_file(item):
            entry.update(ref=item['ref'], kind=item.get('kind'), print=content_print(raw))
        if key:
            self.mail[key] = entry
            self.listed.add(key)
        return entry

    def was_filed(self, ident: str) -> bool:
        return bool(self.filed_ids) and digest(ident) in self.filed_ids

    def claimed(self, ident: str) -> bool:
        return digest(ident) in self.taken or self.was_filed(ident)

    def reused(self, ident: str, raw: bytes) -> bool:
        """Whether a message sorting saw before under this Message-ID said something else, so this is another message."""
        known = self.ids.get(digest(ident)) if ident else None
        return known is not None and known != content_print(raw)

    def remember_gone(self, read: Iterable[str]) -> None:
        """IDs read before that no listed message carries: their messages are gone, and whatever they said is unknown."""
        for ident in read:
            key = digest(ident)
            if key not in self.ids_listed:
                self.ids.setdefault(key, '')

    def again(self, key: str, mark: str, ident: str, raw: bytes, inside: bool) -> dict[str, Any] | None:
        """A message filed before and met under a new name. Outside the status folders the person put it there, and
        there it stays."""
        mark_of = content_print(raw)
        record = self.filed.get(mark_of)
        if record is None:
            return None
        if any(self.mail.get(other, {}).get('print') == mark_of for other in self.listed):  # one that could not be downloaded is listed only
            return self.put(key, mark, ident, None)
        entry = self.put(key, mark, ident, record, raw)
        entry['filed'] = True
        if not inside:
            entry['kept'] = True
        return entry

    def moved(self, key: str, new_key: str) -> None:
        entry = self.mail.pop(key, None)
        if entry is None:
            return
        self.listed.discard(key)
        entry['filed'] = True
        self.filed[entry['print']] = {'ref': entry['ref'], 'kind': entry['kind'], 'id': entry['id']}
        self.fresh.add(entry['print'])
        self.filed_ids.add(entry['id'])
        if new_key:
            self.mail[new_key] = entry
            self.listed.add(new_key)

    def prune(self) -> None:
        if not self.whole:
            return
        for key in [key for key in self.unreadable if key not in self.listed]:
            del self.unreadable[key]
        for key in [key for key in self.mail if key not in self.listed]:
            del self.mail[key]
        held = self.fresh | {entry.get('print') for entry in self.mail.values()}
        for mark_of in [mark_of for mark_of in self.filed if mark_of not in held]:
            del self.filed[mark_of]


def to_file(entry: dict[str, Any] | None, inside: bool) -> bool:
    """Whether a remembered message may be moved now. One that was filed and is back outside stays where it was put."""
    if not entry or not entry.get('ref') or entry.get('kept'):
        return False
    if entry.get('filed') and not inside:
        entry['kept'] = True
        return False
    return True
