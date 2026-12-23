#!/usr/bin/env python3
"""suite_lock.py: one whole test run at a time on this Mac.

    python3 tools/suite_lock.py [--timeout SECONDS] [--label NAME] -- <command...>

Takes an exclusive ``fcntl.flock`` on ``~/.dark-army/heavy-suite.lock``
(``$DARK_ARMY_SUITE_LOCK`` overrides it), writes a holder line, runs the
command and exits with its code. A second run waits, says which run it is
waiting for and since when, and starts the moment the first ends. The kernel
releases a flock when its holder dies, so a killed run never strands the queue.

Exit 75 means the wait ran out (default 900 s): nothing ran and it is not a
test failure. A lock that cannot be opened at all runs the command unlocked.

Stdlib only and Python 3.9-compatible: it runs under whatever ``python3`` the
agent's shell has. The contract is ``docs/machine-load.md``, *One suite at a
time*.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Optional

DEFAULT_TIMEOUT = 900.0
LOCK_ENV = "DARK_ARMY_SUITE_LOCK"
HELD_ENV = "DARK_ARMY_SUITE_LOCK_HELD"
TIMEOUT_ENV = "DARK_ARMY_SUITE_LOCK_TIMEOUT"
EXIT_TIMEOUT = 75
REPEAT_EVERY = 60.0


def lock_path() -> Path:
    override = os.environ.get(LOCK_ENV)
    if override:
        return Path(override)
    folder = Path.home() / ".dark-army"
    try:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError:
        pass  # open_lock reports the failure and falls back to unlocked
    return folder / "heavy-suite.lock"


def open_lock(path: Path) -> "tuple[Optional[int], bool]":
    """(descriptor, writable). A read-only descriptor still queues; None means
    the lock is unavailable and the command runs without it."""
    try:
        return os.open(str(path), os.O_RDWR | os.O_CREAT, 0o600), True
    except OSError:
        pass
    try:
        return os.open(str(path), os.O_RDONLY), False
    except OSError as err:
        print("suite lock: unavailable (%s); running without it" % (err.strerror or err),
              file=sys.stderr)
        return None, False


def holder(fd: int) -> dict:
    """The holder line, read fresh; an empty or partial file reads as unknown."""
    try:
        raw = os.pread(fd, 4096, 0).decode("utf-8", "replace").strip()
        data = json.loads(raw.splitlines()[0]) if raw else {}
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, IndexError):
        return {}


def write_holder(fd: int, label: str) -> None:
    line = json.dumps({"pid": os.getpid(), "label": label,
                       "since": int(time.time()), "cwd": os.getcwd()}) + "\n"
    try:
        os.ftruncate(fd, 0)
        os.pwrite(fd, line.encode("utf-8"), 0)
    except OSError:
        pass  # a read-only descriptor cannot write its line; it still holds the lock


def _span(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return "%dm %ds" % (seconds // 60, seconds % 60)


def _waiting_line(fd: int, path: Path, again: bool) -> str:
    info = holder(fd)
    pid = info.get("pid", "unknown")
    label = info.get("label", "unknown")
    since = info.get("since")
    if isinstance(since, (int, float)):
        when = "%s, %s ago" % (time.strftime("%H:%M:%S", time.localtime(since)),
                               _span(time.time() - since))
    else:
        when = "unknown"
    lead = "still waiting" if again else "waiting for another suite"
    if again:
        lead += " for"
    return "suite lock: %s (pid %s, %s, since %s) — %s" % (lead, pid, label, when, path)


def acquire(fd: int, path: Path, timeout: float, label: str) -> "Optional[float]":
    """Wait for the lock. Returns the seconds waited, or None on timeout."""
    started = time.monotonic()
    deadline = started + timeout
    announced: Optional[float] = None
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return time.monotonic() - started
        except OSError:
            pass
        now = time.monotonic()
        if announced is None or now - announced >= REPEAT_EVERY:
            print(_waiting_line(fd, path, announced is not None), file=sys.stderr, flush=True)
            announced = now
        if now >= deadline:
            info = holder(fd)
            print("suite lock: gave up after %s waiting for pid %s (%s); nothing ran — "
                  "not a test failure" % (_span(now - started), info.get("pid", "unknown"),
                                          info.get("label", "unknown")),
                  file=sys.stderr, flush=True)
            return None
        time.sleep(1.0)


def child_argv(argv: List[str]) -> List[str]:
    # The one place the command line is shaped: a later change that runs suites
    # at lower priority adds `nice` here and nowhere else.
    return list(argv)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _already_held() -> bool:
    raw = os.environ.get(HELD_ENV, "")
    return raw.isdigit() and int(raw) > 0 and _alive(int(raw))


def run_child(argv: List[str], holder_pid: Optional[int]) -> int:
    env = dict(os.environ)
    if holder_pid is not None:
        env[HELD_ENV] = str(holder_pid)
    try:
        proc = subprocess.Popen(child_argv(argv), env=env)
    except OSError as err:
        print("suite lock: cannot run %s: %s" % (argv[0], err.strerror or err), file=sys.stderr)
        return 127
    previous = {}

    def forward(signum, _frame):
        try:
            proc.send_signal(signum)
        except OSError:
            pass

    for name in ("SIGINT", "SIGTERM", "SIGHUP"):
        signum = getattr(signal, name)
        previous[signum] = signal.signal(signum, forward)
    try:
        code = proc.wait()
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)
    return 128 - code if code < 0 else code


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="suite_lock.py",
        description="Run a whole test suite one at a time per Mac.",
        usage="suite_lock.py [--timeout SECONDS] [--label NAME] -- COMMAND [ARG ...]")
    try:
        default_timeout = float(os.environ.get(TIMEOUT_ENV, DEFAULT_TIMEOUT))
    except ValueError:
        default_timeout = DEFAULT_TIMEOUT
    parser.add_argument("--timeout", type=float, default=default_timeout,
                        help="seconds to wait for another suite (default 900)")
    parser.add_argument("--label", default=None, help="name written on the holder line")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("no command after --")
    label = args.label or os.path.basename(command[0])

    if _already_held():
        return run_child(command, None)

    path = lock_path()
    fd, writable = open_lock(path)
    if fd is None:
        return run_child(command, None)
    try:
        waited = acquire(fd, path, args.timeout, label)
        if waited is None:
            return EXIT_TIMEOUT
        if waited >= 1.0:
            print("suite lock: acquired (%s) after %s" % (label, _span(waited)),
                  file=sys.stderr, flush=True)
        if writable:
            write_holder(fd, label)
        return run_child(command, os.getpid())
    finally:
        os.close(fd)


if __name__ == "__main__":
    sys.exit(main())
