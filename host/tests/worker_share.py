"""Share the Mac's cores between every host test run going at once.

`-n auto` asks pytest-xdist for one worker per core, and every card run asks
as though it had the Mac to itself: on 7 Dec 2026 four full suites ran at
once — 62 workers on 18 cores, a load average of 115. Each run now takes its
workers from one machine-wide budget instead. A run registers how many
workers it took in a slot folder under `/tmp` (one file per controller pid,
guarded by a lock), and the next run is given what is left of the cores,
never more than half of them and never fewer than two. Dead or stale slots
are swept on every claim. An explicit `-n N` is a ceiling, not a demand.
`DARK_ARMY_TEST_WORKERS=N` bypasses the share for one run (`0` = no workers).

Wired in by `host/conftest.py`; stdlib only.
"""

from __future__ import annotations

import fcntl
import json
import os
import time
from pathlib import Path

SLOTS_DIR = Path("/tmp") / f"dark-army-test-slots-{os.getuid()}"
STALE_AFTER_S = 2 * 60 * 60  # no full suite runs two hours; a slot that old is a leak
MIN_WORKERS = 2
OVERRIDE_ENV = "DARK_ARMY_TEST_WORKERS"


def allot(requested: int, cores: int, claimed: int) -> int:
    """Workers for a run asking `requested`, with `claimed` already out."""
    if requested <= 1:
        return requested
    cap = max(MIN_WORKERS, cores // 2)
    free = cores - claimed
    return max(MIN_WORKERS, min(requested, cap, free))


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _live_claims(slots: Path, own_pid: int, now: float) -> int:
    claimed = 0
    for slot in slots.glob("*.json"):
        try:
            pid = int(slot.stem)
            stale = now - slot.stat().st_mtime > STALE_AFTER_S
            if pid == own_pid:
                continue
            if stale or not _alive(pid):
                slot.unlink(missing_ok=True)
                continue
            claimed += int(json.loads(slot.read_text()).get("workers", 0))
        except (ValueError, OSError, AttributeError):
            slot.unlink(missing_ok=True)
    return claimed


def claim(requested: int, *, cores: int | None = None,
          slots: Path | None = None, pid: int | None = None) -> int:
    """Take a share of the cores for this run and record it; return the count.

    Any failure to reach the slot folder falls back to the cap alone, so a
    sandbox that cannot write `/tmp` still never takes every core.
    """
    cores = cores or os.cpu_count() or 2
    slots = slots or SLOTS_DIR
    pid = pid or os.getpid()
    try:
        slots.mkdir(mode=0o700, exist_ok=True)
        with open(slots / ".lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            workers = allot(requested, cores,
                            _live_claims(slots, pid, time.time()))
            (slots / f"{pid}.json").write_text(json.dumps({"workers": workers}))
            return workers
    except OSError:
        return allot(requested, cores, 0)


def release(*, slots: Path | None = None, pid: int | None = None) -> None:
    slots = slots or SLOTS_DIR
    pid = pid or os.getpid()
    try:
        (slots / f"{pid}.json").unlink(missing_ok=True)
    except OSError:
        pass


def resolve(numprocesses, cores: int | None = None) -> int | None:
    """The worker count to run with, or None to leave xdist's option alone."""
    override = os.environ.get(OVERRIDE_ENV, "").strip()
    if override.isdigit():
        return int(override)
    if numprocesses in ("auto", "logical"):
        requested = cores or os.cpu_count() or 2
    elif isinstance(numprocesses, int) and numprocesses > 1:
        requested = numprocesses
    else:
        return None
    return claim(requested, cores=cores)
