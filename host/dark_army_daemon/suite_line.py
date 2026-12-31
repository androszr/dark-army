"""Is a session's test run standing in the test line, or running from it?

`tools/suite_lock.py` lets at most two heavy test runs go at a time; the rest
wait, sometimes for more than an hour. An agent whose command waits there has
nothing to ask anybody, and only the line itself can prove it: a live ticket
in `<lock>.queue/`, or a live holder of one of the two places, that descends
from the session's own process.

Read-only, and it never takes the lock: a reader that did would be a holder
for an instant and could make a waiter lose its turn. Anything that cannot be
read is no proof, which is the old behaviour (`docs/session-state-contract.md`,
*Parked turns*).

`merge_run` is a second reader of the two holder lines: which tests a merge
check is running now, for the hold on automatic starts
(`docs/card-worktrees.md`, *Merges that keep stopping*).
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Callable, Optional

from . import paths

LOCK_ENV = "DARK_ARMY_SUITE_LOCK"
#: A waiter touches its ticket every second; `suite_lock.STALE_TICKET`.
STALE_TICKET = 60.0
#: A process may read as started this much after the line it wrote.
SLACK_SECONDS = 2.0
#: The second place's file (`suite_lock.SECOND`).
SECOND = ".2"
HOLDER_BYTES = 4096

#: `pid -> (start time, the pids above it)`, or None for no such process.
Look = Callable[[int], "Optional[tuple[float, list[int]]]"]


def lock_path() -> Path:
    override = os.environ.get(LOCK_ENV)
    return Path(override) if override else paths.STATE_DIR / "heavy-suite.lock"


def _tickets(lock: Path, now: float):
    folder = str(lock) + ".queue"
    try:
        names = os.listdir(folder)
    except OSError:
        return
    for name in names:
        tail = name.rpartition("-")[2]
        if name.startswith(".") or not tail.isdigit():
            continue
        try:
            st = os.stat(os.path.join(folder, name))
        except OSError:
            continue
        if now - st.st_mtime <= STALE_TICKET:
            # The file's birth, not the time in its name: a run that comes
            # back keeps the time it first joined, older than its process.
            yield int(tail), st.st_birthtime


def _lines(lock: Path):
    """Each place's holder line as a dict, or None for one that is there and
    cannot be read. A missing or empty file yields nothing."""
    for name in (str(lock), str(lock) + SECOND):
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK)
        except FileNotFoundError:
            continue
        except OSError:
            yield None
            continue
        try:
            raw = os.read(fd, HOLDER_BYTES)
            info = json.loads(raw.splitlines()[0]) if raw else {}
        except (OSError, ValueError, IndexError):
            info = None
        finally:
            os.close(fd)
        if info == {}:
            continue
        yield info if isinstance(info, dict) else None


def _holder(info: dict) -> "Optional[tuple[int, float]]":
    pid, since = info.get("pid"), info.get("since")
    if type(pid) is int and pid > 0 and type(since) in (int, float):
        return pid, float(since)
    return None


def _holders(lock: Path):
    for info in _lines(lock):
        named = _holder(info) if info is not None else None
        if named is not None:
            yield named


def members(now: Optional[float] = None) -> "list[tuple[int, float]]":
    """`(pid, when its mark was made)` of every waiter and every named holder.
    A holder's line stays behind after its run, so a holder counts only while
    its process lives (`in_line`)."""
    now = time.time() if now is None else now
    lock = lock_path()
    return [*_tickets(lock, now), *_holders(lock)]


def _look(pid: int) -> "Optional[tuple[float, list[int]]]":
    import psutil
    try:
        process = psutil.Process(pid)
        # `parents()` drops a parent younger than its child, which guards the
        # rest of the chain against a pid used again.
        return process.create_time(), [p.pid for p in process.parents()]
    except (psutil.Error, OSError):
        return None


def in_line(session_pid, now: Optional[float] = None,
            look: Optional[Look] = None) -> bool:
    """Whether a run of the process `session_pid` (or of anything below it)
    is in the test line now. A member started after its own mark is another
    process on the same number and proves nothing."""
    if type(session_pid) is not int or session_pid <= 1:
        return False
    look = look or _look
    for pid, stamp in members(now):
        seen = look(pid)
        if (seen is not None and seen[0] <= stamp + SLACK_SECONDS
                and session_pid in seen[1]):
            return True
    return False


def merge_run(look: Optional[Look] = None) -> str:
    """Which tests a merge check (`front`) runs now: `host`, else `panel`,
    else `unknown`, else `phone`, else `""`. A line that cannot be read, or
    one that does not say what runs, is `unknown`. A line stays behind after
    its run, so its process must live and be the one that wrote it."""
    look = look or _look
    found = set()
    for info in _lines(lock_path()):
        if info is None:
            found.add("unknown")
            continue
        if info.get("front") is not True:
            continue
        named = _holder(info)
        if named is None:
            found.add("unknown")
            continue
        seen = look(named[0])
        if seen is None or seen[0] > named[1] + SLACK_SECONDS:
            continue
        kind = info.get("kind")
        found.add(kind if kind in ("host", "panel", "phone") else "unknown")
    return next((k for k in ("host", "panel", "unknown", "phone")
                 if k in found), "")
