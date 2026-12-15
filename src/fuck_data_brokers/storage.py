"""Where the tool keeps your things: one state file and an outbox folder in your home, and the lists shipped with it."""

import contextlib
import errno
import json
import os
import re
import shutil
import stat
import tempfile
import threading
import time
from pathlib import Path

from . import errors, pages, workflow


# The lists shipped with the tool: brokers.json, more_brokers.json, platforms.json and learned.json.
DATA = Path(__file__).resolve().parent / 'data'


def configured_home(value):
    """Resolve parent links such as /var on macOS while keeping the chosen data folder itself free of links."""
    requested = Path(value)
    if not requested.is_absolute() or not requested.name or '..' in requested.parts:
        raise errors.Oops('Give FDB_HOME a full path without parent steps (..).')
    parent = os.path.realpath(requested.parent)
    resolved = os.path.realpath(requested)
    if not resolved.startswith(os.path.join(parent, '')) or Path(resolved) != Path(parent) / requested.name:
        raise errors.Oops('Set FDB_HOME to the actual path instead of a link.')
    return Path(resolved)


def private_folder(path, keep_mode=False):
    """Never follow a link or Windows junction to a different profile, even to change permissions."""
    try:
        path.mkdir(mode=0o700, parents=True)
    except FileExistsError:
        info = path.lstat()
        if not stat.S_ISDIR(info.st_mode) or (os.name == 'nt' and info.st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT):
            raise errors.Oops('Use a real folder for your data. Check the folder or link at ' + str(path))
        if os.name == 'posix':
            if info.st_uid != os.geteuid() or (keep_mode and info.st_mode & 0o022):
                raise errors.Oops('Use a folder you own that other accounts cannot write to. Check ' + str(path))
            if not keep_mode and stat.S_IMODE(info.st_mode) != 0o700:
                path.chmod(0o700)
    return path


def home():
    chosen = os.environ.get('FDB_HOME')
    if chosen:
        return private_folder(configured_home(chosen), keep_mode=True)
    return private_folder(Path.home() / '.fuck_data_brokers')


def record_file(name):
    """The state and its lock must belong to this profile. A broken link is not a fresh start."""
    path = home() / name
    try:
        info = path.lstat()
    except FileNotFoundError:
        return path
    if not stat.S_ISREG(info.st_mode) or info.st_nlink > 1:
        raise errors.Oops('Expected a regular file with no links at ' + str(path))
    return path


@contextlib.contextmanager
def private_output(path):
    """Write a new private file beside its destination. Never truncate a file through an old link."""
    fd, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as output:
            yield output
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def load():
    """Your state, as the last run left it. A file that is there but cannot be read is never treated as a fresh start:
    that would forget every letter that went out, and write them all again."""
    file = record_file('state.json')
    if not file.exists():
        return {'profile': None, 'brokers': {}, 'requests': {}}
    try:
        state = json.loads(file.read_text(encoding='utf-8'))
    except ValueError:
        state = None
    if not isinstance(state, dict):
        state = damaged(file, file.with_suffix('.bak'))
    for key, empty in (('profile', None), ('brokers', {}), ('requests', {})):
        state.setdefault(key, empty)
    if any(not workflow.valid(state['requests'], ref) for ref in state['requests']):
        raise errors.Oops('Inconsistent request records. Check the original state and Sent before restoring a copy.')
    # Invalidate stale authority without losing uncertain delivery records.
    from . import access
    for request in state['requests'].values():
        if ('profile_digest' not in request and not request.get('stage')
                and state['profile'] and request.get('broker') in state['brokers']):
            access.bind_legacy(state, request)
        if request.get('stage') == 'access' and 'approved_digest' in request:
            if not workflow.approved(request, access.reviewed_copy(request)):
                request.pop('approved_digest')
    if not lock_available and any(r.get('stage') for r in state['requests'].values()):
        raise errors.Oops('Access workflows need a local folder with working file locks.')
    return state


def damaged(file, backup):
    """state.json is there and is not a state: cut short, emptied, or overwritten by something else. `backup` is the copy
    of the state as it was one save earlier, if a save has been made since this version was installed (check
    backup.exists()). Return the state to carry on with, or raise errors.Oops with what the person should do."""
    # Stop and tell. The earlier copy is one save behind: carrying on from it unasked could forget a letter that was
    # already sent and send it again. So nothing is changed here, and the person decides.
    said = 'Your record of what was sent cannot be read: ' + str(file) + ' is damaged. Nothing was changed and nothing was sent.\n'
    if backup.exists():
        raise errors.Oops(said + 'A copy from one step earlier is next to it: ' + str(backup) + '. To go back to it, keep the damaged file under another name, '
                          'then copy ' + backup.name + ' to ' + file.name + '. The copy may be missing your last step, so look at "status" before you send anything.')
    raise errors.Oops(said + 'There is no earlier copy. To start again, move that file somewhere else (keep it: it may still be readable by eye) and run "setup".')


def save(state):
    file = record_file('state.json')
    with private_output(file) as fresh:
        fresh.write(json.dumps(state, indent=1, ensure_ascii=False).encode('utf-8'))
        fresh.flush()
        os.fsync(fresh.fileno())
        if file.exists():  # keep the state from one save earlier
            with file.open('rb') as previous, private_output(file.with_suffix('.bak')) as backup:
                shutil.copyfileobj(previous, backup)
    if os.name == 'posix' and any(r.get('sending') for r in state['requests'].values()):
        directory = os.open(file.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    pages.refresh_pages(state)


process_lock = threading.RLock()
LOCK_WAIT = 10  # seconds a run waits for another to finish before it says so and stops
held = 0
lock_available = True


BUSY = {errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK, errno.EDEADLK}  # what a system says when another run holds the lock


def take(handle):
    """True when this run may go ahead, False when another run holds the lock. A system or a folder that has no such
    locks (some network drives) is as it always was: the run goes ahead."""
    global lock_available
    try:
        if os.name == 'nt':
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except ImportError:
        lock_available = False
    except OSError as problem:
        lock_available = problem.errno in BUSY
        return not lock_available
    return True


@contextlib.contextmanager
def one_at_a_time(wait=None):
    timeout = LOCK_WAIT if wait is None else wait
    if not process_lock.acquire(timeout=timeout):
        raise errors.Oops('Another run of this tool is still working.')
    try:
        with file_lock(timeout):
            yield
    finally:
        process_lock.release()


@contextlib.contextmanager
def file_lock(wait):
    """From reading the state to saving it, one run at a time. Two at once (a scheduled "auto" while you "send") would
    each save what it read, and the later save would forget what the earlier one recorded: a letter that went out
    would be a draft again, and would go out twice. The system holds the lock and lets go of it when the run ends,
    however it ends, so a run that crashed never blocks the next."""
    global held, lock_available
    if held:  # this run already has it
        yield
        return
    try:
        handle = open(record_file('state.lock'), 'a+')
    except OSError:  # a folder that takes no new file: no lock, as before, and the save says what is wrong
        handle = None
    try:
        lock_available = handle is not None
        until = time.monotonic() + wait
        while handle and not take(handle):
            if time.monotonic() >= until:
                raise errors.Oops('Another run of this tool is still working (a scheduled "auto", or a window you left open in the middle of something). '
                                  'Nothing was changed. Try again when it has finished.')
            time.sleep(0.2)
        held += 1
        try:
            yield
        finally:
            held -= 1
    finally:
        lock_available = True
        if handle:
            handle.close()  # closing the file lets go of the lock


def outbox(name):
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,95}\.(?:eml|html)', name):
        raise errors.Oops('A draft or page must have a single filename inside the outbox.')
    return private_folder(home() / 'outbox') / name
