"""One command at a time on a run: ``run.lock``.

Two commands working on the same run folder at once (a double click in the
app, two windows, the CLI next to the app) could create the same paid clip
tasks twice or write the same files. Every command that changes a run takes
an exclusive, non-blocking lock on ``<run>/run.lock`` first; a second attempt
fails at once with a clear message.

The lock is an ``flock`` held by the process: the operating system releases it
when the process ends, even after a crash or a kill, so a stale lock never
blocks a run. The file itself stays (deleting lock files is racy); its content
(command and process id) is only informative.

The lock is re-entrant within a thread (``generate`` calls ``resume``); another thread
of the same process is refused like another process.
"""

from __future__ import annotations

import fcntl
import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import IO

LOCK_FILE = "run.lock"

_held: dict[tuple[Path, int], tuple[IO[str], int]] = {}
_guard = threading.Lock()


class RunLockedError(RuntimeError):
    """Another command is already working on this run."""


def is_locked(run_dir: Path) -> bool:
    """Whether another process (or this one) currently holds the lock of ``run_dir``."""
    run_dir = run_dir.resolve()
    if any(held == run_dir for held, _ in _held):
        return True
    path = run_dir / LOCK_FILE
    if not path.exists():
        return False
    with path.open("a+", encoding="utf-8") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
        fcntl.flock(handle, fcntl.LOCK_UN)
    return False


def locked_by(run_dir: Path) -> str:
    """The command holding the lock of ``run_dir`` (``auto``…), or an empty string when nothing does."""
    if not is_locked(run_dir):
        return ""
    try:
        return (run_dir / LOCK_FILE).read_text(encoding="utf-8").split(" ", 1)[0]
    except OSError:
        return ""


@contextmanager
def run_lock(run_dir: Path, command: str = "") -> Iterator[None]:
    """Hold the lock of ``run_dir`` while the block runs; released even on error.

    Raises:
        RunLockedError: if another command holds it.
    """
    run_dir = run_dir.resolve()
    key = (run_dir, threading.get_ident())
    with _guard:
        if key in _held:
            handle, depth = _held[key]
            _held[key] = (handle, depth + 1)
            reentered = True
        else:
            reentered = False
    if not reentered:
        run_dir.mkdir(parents=True, exist_ok=True)
        handle = (run_dir / LOCK_FILE).open("a+", encoding="utf-8")
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            raise RunLockedError(
                f"Ce run est déjà en cours de traitement ({run_dir.name}) : attendez la fin de la tâche en cours, "
                "puis relancez."
            ) from None
        handle.seek(0)
        handle.truncate()
        started = datetime.now().isoformat(timespec="seconds")
        handle.write(f"{command or 'commande'} pid={os.getpid()} depuis {started}\n")
        handle.flush()
        with _guard:
            _held[key] = (handle, 1)
    try:
        yield
    finally:
        with _guard:
            handle, depth = _held[key]
            if depth > 1:
                _held[key] = (handle, depth - 1)
            else:
                del _held[key]
                fcntl.flock(handle, fcntl.LOCK_UN)
                handle.close()
