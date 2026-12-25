"""Why the terminal keeper (`pty_broker`) stopped, written down.

One small private file, `pty-stops.json`, beside the keeper's pid file, holds
the last `MAX_STOPS` stops. Three writers add to it: the keeper's own last
word before it closes itself, the kill switch just before it signals, and the
daemon when it sees the link drop or finds a stop nobody watched. Entries
with the same pid that nobody has been told about (`noted` false) are one stop
and are merged (`record`).

Also here: the exit watch that reads a reparented process's wait status, the
rules that name a cause, the finder for a stop that happened while Dark Army
was closed, and the bounded `log show` call that names a Force Quit. Imports
`paths` and never `ptyhost` or `daemon`, so all three writers can use it.
"""
from __future__ import annotations

import json
import math
import os
import re
import select
import threading
import time

from . import paths

#: Newest last; the oldest goes first.
MAX_STOPS = 20

CAUSES = ("idle", "stranded", "shutdown", "kill_switch", "crashed",
          "force_quit", "signal", "exited", "mac_restart", "unknown")
#: Recorded, and interrupting nobody.
QUIET_CAUSES = ("idle", "shutdown", "kill_switch", "mac_restart")

#: Who said why: a cause from one of these wins over one read off a status.
_OWN_VIAS = ("self", "kill_switch")

#: `<sys/event.h>`: put the wait status in `event.data`. Python's `select`
#: does not name it.
NOTE_EXITSTATUS = 0x04000000

#: The system log reader. A module global so no test ever reads the real log;
#: empty means never read.
LOG_TOOL = "/usr/bin/log"
#: Set on the app a person picked in the Force Quit window; the processes
#: macOS takes with it log the same call with the key at 0.
_PICKED = "PresentFirstForceQuitDialogKey = 1"
LOG_PREDICATE = ('process == "loginwindow" AND (eventMessage CONTAINS '
                 '"Forcequit confirmed" OR eventMessage CONTAINS '
                 '"calling back to client to terminate" OR (eventMessage '
                 'CONTAINS "_LSForceQuitApplication(asn=" AND eventMessage '
                 f'CONTAINS "{_PICKED}"))')
MAX_APP_NAME = 64
#: A notice names a few apps, not a list.
MAX_APPS = 3
_QUIT_LINE = re.compile(
    r"^(.+) \[\d+\] calling back to client to terminate$")
_QUIT_CALL = re.compile(
    r'^_LSForceQuitApplication\(asn=\S+ "(.+?)" \(\d+\) options=')
#: No `at` outside this is a clock time (year 5000).
_MAX_AT = 1e11

_LOCK = threading.Lock()


def beside(pidfile: str) -> str:
    """The stops file in the pid file's folder, so a test keeper writes beside
    its own pid file and never beside the live one."""
    return os.path.join(os.path.dirname(str(pidfile)) or ".",
                        paths.PTY_STOPS_PATH.name)


def load(path: str) -> list:
    """The recorded stops, oldest first. A missing or damaged file is empty;
    unknown keys are kept."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            stops = json.load(fh).get("stops")
    except (OSError, ValueError, AttributeError):
        return []
    if not isinstance(stops, list):
        return []
    return [_clean(entry) for entry in stops if isinstance(entry, dict)]


def _clean(entry: dict) -> dict:
    """An `at` that is no clock time is dropped, so no reader can trip on it."""
    entry = dict(entry)
    at = entry.get("at")
    if "at" in entry and not (
            isinstance(at, (int, float)) and not isinstance(at, bool)
            and math.isfinite(at) and 0 <= at < _MAX_AT):
        del entry["at"]
    return entry


def _is_own(entry: dict) -> bool:
    return entry.get("via") in _OWN_VIAS or entry.get("own") is True


def _merge(old: dict, new: dict) -> dict:
    merged = dict(old)
    for key, value in new.items():
        if value is None or (key == "app" and not value):
            continue
        merged[key] = value
    if _is_own(old):
        # The keeper's (or the press's) word: its cause, count and time stay.
        for key in ("cause", "terminals", "at"):
            if old.get(key) is not None:
                merged[key] = old[key]
    if _is_own(old) or _is_own(new):
        merged["own"] = True
    return merged


def _save(path: str, stops: list) -> None:
    paths.atomic_write_json(path, {"stops": stops[-MAX_STOPS:]})


def record(path: str, entry: dict) -> dict:
    """Add or merge one stop and return what is now stored. Raises `OSError`
    when the file cannot be written."""
    with _LOCK:
        stops = load(path)
        merged = dict(entry)
        pid = entry.get("pid")
        for index in range(len(stops) - 1, -1, -1):
            if pid and stops[index].get("pid") == pid \
                    and not stops[index].get("noted"):
                merged = _merge(stops.pop(index), entry)
                break
        stops.append(merged)
        _save(path, stops)
        return dict(merged)


def discard(path: str, pid) -> None:
    """Drop the un-noted entries of a keeper that turns out to be running."""
    with _LOCK:
        stops = load(path)
        kept = [e for e in stops if e.get("noted") or e.get("pid") != pid]
        if len(kept) != len(stops):
            _save(path, kept)


def cause_of(own, signal, exit_code) -> str:
    """The keeper's (or the kill switch's) word, else what the status says."""
    if own in CAUSES:
        return own
    if signal:
        return "signal"
    if exit_code is not None:
        return "exited"
    return "unknown"


def should_tell(entry: dict) -> bool:
    """Whether the person is interrupted: live terminals were cut off by
    something other than their own press or a quiet, expected end."""
    terminals = entry.get("terminals")
    return bool(isinstance(terminals, int) and terminals > 0
                and entry.get("cause") not in QUIET_CAUSES)


def decode_status(status) -> tuple:
    """`(signal, exit_code)` of a raw wait status; unknown is `None`."""
    if status is None:
        return None, None
    if os.WIFSIGNALED(status):
        return os.WTERMSIG(status), None
    return None, os.WEXITSTATUS(status)


class ExitWatch:
    """The end of one process, child of ours or not.

    A `kqueue` watch is on the process and not on its number, so a recycled
    pid cannot fire it. `gone` means it had ended before the watch could
    attach; `refused` means macOS would not let us watch it.
    """

    def __init__(self, pid: int):
        self.pid = pid
        self.gone = False
        self.refused = False
        self.status = None
        self._queue = None
        try:
            queue = select.kqueue()
            self._queue = queue
            queue.control([select.kevent(
                pid, filter=select.KQ_FILTER_PROC,
                flags=select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                fflags=select.KQ_NOTE_EXIT | NOTE_EXITSTATUS)], 0, 0)
        except ProcessLookupError:
            self.gone = True
        except OSError:
            self.refused = True

    @property
    def closed(self) -> bool:
        return self._queue is None

    def poll(self):
        """The raw wait status once the process has ended, else `None`. Never
        blocks."""
        if self.status is None and self._queue is not None \
                and not (self.gone or self.refused):
            try:
                events = self._queue.control(None, 1, 0)
            except OSError:
                self.refused = True
                return None
            if events:
                self.status = events[0].data
        return self.status

    def close(self) -> None:
        queue, self._queue = self._queue, None
        if queue is not None:
            queue.close()


def find_missed(pid_path: str, stops_path: str, is_broker, boot_time) -> list:
    """Every stop nobody has been told about: the un-noted entries, and one
    new one for the pid file's keeper when it is gone and unrecorded.

    `is_broker(pid)` answers True, False (gone, or the number now names
    something else) or None (cannot tell, which finds nothing). The new
    entry's `at` is only a lower bound (the pid file's mtime), marked
    `estimated`.
    """
    stops = load(stops_path)
    found = [e for e in stops if not e.get("noted")]
    try:
        with open(pid_path, "r", encoding="utf-8") as fh:
            pid = int(fh.read().strip())
        written = os.stat(pid_path).st_mtime
    except (OSError, ValueError):
        return found
    if pid <= 0 or is_broker(pid) is not False:
        return found
    for entry in stops:
        at = entry.get("at")
        if entry.get("pid") == pid and isinstance(at, (int, float)) \
                and at >= written:
            return found
    found.append({
        "pid": pid, "at": written, "estimated": True, "via": "startup",
        "cause": "mac_restart" if boot_time and written < boot_time
        else "unknown",
        "signal": None, "exit_code": None, "terminals": None, "app": "",
        "noted": False})
    return found


def force_quit_argv(start: float, end: float) -> list:
    """The `log show` call over `[start, end]`, in local time; `[]` when the
    log is never to be read."""
    if not LOG_TOOL:
        return []

    def stamp(value: float) -> str:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(value))

    return [LOG_TOOL, "show", "--style", "ndjson", "--info",
            "--start", stamp(start), "--end", stamp(end + 1),
            "--predicate", LOG_PREDICATE]


def parse_force_quit(text: str) -> str:
    """The app (or apps) force-quit, or `""`. Apple's wording is private, so
    anything unexpected names nobody."""
    confirmed = False
    names: list = []
    for line in str(text or "").splitlines():
        try:
            message = json.loads(line).get("eventMessage")
        except (ValueError, AttributeError):
            continue
        if not isinstance(message, str):
            continue
        if "Forcequit confirmed" in message:
            confirmed = True
        if not confirmed:
            continue
        # loginwindow leads a line with its method and a bar.
        text_part = message.rsplit("|", 1)[-1].strip()
        match = _QUIT_LINE.match(text_part)
        if not match and _PICKED in text_part:
            match = _QUIT_CALL.match(text_part)
        if match:
            name = match.group(1).strip()[:MAX_APP_NAME]
            if name and name not in names and len(names) < MAX_APPS:
                names.append(name)
    return ", ".join(names)
