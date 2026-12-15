"""Private, inert copies of replies. Never use a sender's filename or a stored path."""

import hashlib
import os
import re
import stat
import tempfile
from pathlib import Path

from . import errors, storage


LIMIT = 10 * 1024 * 1024


def folder():
    home = storage.home()
    if any((parent / '.git').exists() for parent in (home, *home.parents)):
        raise errors.Oops('Keep disclosures outside a checkout.')
    return storage.private_folder(home / 'disclosures')


def available(key):
    if not re.fullmatch('[a-f0-9]{64}', key or ''):
        return False
    try:
        path = folder() / key
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > LIMIT:
            return False
        if os.name == 'posix' and (info.st_uid != os.geteuid() or info.st_mode & 0o077):
            return False
        flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NONBLOCK', 0)
        with os.fdopen(os.open(path, flags), 'rb') as saved:
            if not os.path.samestat(info, os.fstat(saved.fileno())):
                return False
            data = saved.read(LIMIT + 1)
            return len(data) == info.st_size and hashlib.sha256(data).hexdigest() == key
    except (OSError, errors.Oops):
        return False


def retain(raw):
    """Publish a complete file exclusively. A repeated delivery can reuse the same bytes."""
    if not raw or len(raw) > LIMIT:
        return ''
    key = hashlib.sha256(raw).hexdigest()
    try:
        directory = folder()
        fd, name = tempfile.mkstemp(dir=directory)
        try:
            with os.fdopen(fd, 'wb') as copy:
                copy.write(raw)
                copy.flush()
                os.fsync(copy.fileno())
            try:
                os.link(name, directory / key)
            except FileExistsError:
                pass
        finally:
            Path(name).unlink()
        return key if available(key) else ''
    except (OSError, errors.Oops):
        return ''
