#!/usr/bin/env python3
"""suite_lock.py: two big test runs at most on this Mac.

    python3 tools/suite_lock.py [--timeout SECONDS] [--label NAME] [--front]
        [--idle-limit S] [--run-limit S] [--memory-limit GB] -- <command...>
    python3 tools/suite_lock.py --watch-only [--idle-limit S] -- <pytest...>

Takes an exclusive ``fcntl.flock`` on a place, ``~/.dark-army/heavy-suite.lock``
(``$DARK_ARMY_SUITE_LOCK`` overrides it) or the second one, ``<lock>.2``,
writes a holder line, runs the command and exits with its code. Two runs go
side by side only when they are of different kinds (host tests, panel tests,
phone tests), Settings says two (``suite_parallel`` in ``preferences.json``
beside the lock) and the Mac has room. A phone run, or one the tool cannot
recognise, only ever takes the first place. A run that must wait says which run
it is waiting for, since when, how many are ahead and why, and starts in its
turn: first come, first served, by a ticket in ``<lock>.queue/``, though a
later run of another kind passes a waiter that may not start yet. The kernel
locks decide who runs; a ticket only decides who may ask for one. Choosing and
locking happen under ``<lock>.turn``. The kernel releases a flock when its
holder dies, so a killed run never strands the queue. A waiter that has not had
``<lock>.turn`` for ``TURN_HELD`` seconds (a program paused while it looks)
looks without it, and then takes both places at once, so it runs alone and
nothing can start beside it. The paused program is only passed over, never
stopped or removed.

``--front`` is the merge check's alone (``tools/landing_check.py``): its ticket
goes first, except that straight after another front run it stands behind the
ordinary waiter that joined first. The place is only a file name, so a copy of
this tool that knows nothing of it honours it too
(``docs/card-worktrees.md``, *Review and merge*).

While a front run goes, the commands of running cards are slowed by a helper it
starts (``tools/quiet_mac.py``) and a new ordinary run waits for it, unless the
helper is resting. A run slowed this way does not have that time counted against
its own limits.

An app build with no tests takes a short lane by the same means: it goes next
after the current run, and after a front or short run it stands behind the
ordinary waiter that joined first, so at most one build goes ahead of a waiting
test run each time. Nobody asks for the lane; the
command is read (``tools/phone_run_check.py``). The same reading turns away,
before the line, an ``xcodebuild`` command that cannot start.

While the command runs its own programs are watched (and, while it tests a
phone, the app on that simulator): a run doing no processor
work, running too long or holding too much memory in one program is ended
(only the programs it started, matched by pid and start time). A stuck
``xcodebuild test`` is tried once more on another booted iPhone. One line per
run or wait goes to ``suite-runs.jsonl`` beside the lock.

A run from a card's folder is counted against that card's run allowance: the
record says how many it has used, every run prints the count, and past the limit
(or after a second stuck end of one kind) an ordinary run is refused. The exact
whole-suite commands are never refused for the count. The Lead Agent adds runs:

    python3 tools/suite_lock.py --grant N --by lead|person --reason "<why>"

A run that only waited and comes back keeps its place: when the wait of an
ordinary run ran out (`gave_up`) or was cut off (`left`), the same run started
again within `KEEP_PLACE` seconds takes a ticket with the time it first joined,
so it stands where it stood. Nobody waits for it while it is away. After
`WAIT_MOST` seconds since it first joined the closing line says `STILL
WAITING`: that is no failure.

A whole host run from a work folder may go to another Mac of the person's
instead of standing here (`tools/other_mac.py`, `docs/testing-machines.md`).

``--watch-only`` is for a small pytest run that does not queue (`gate.sh`'s
touched and guard runs): no place, ticket, allowance or row, and the stuck rule
alone, so a frozen one ends as exit 76 and a slow one that works is left alone.
It refuses any command but `pytest`.

Exit 75 means the wait ran out (default 3600 s) or the waiter was told to
leave: nothing ran. Exit 77 means nothing ran either: the command was not queued,
or the card's allowance refused it (`CARD RUNS USED`, `STUCK TWICE ON THIS
CARD`). Exit 76 means the run was ended: not a pass and not a failure. None of
them is a test failure. A lock that cannot be opened at all runs the command
unlocked.

The command gets a temporary folder of its own as `TMPDIR`, removed once the
turn is given up (`tools/run_tmp.py`).

Stdlib only and Python 3.9-compatible: it runs under whatever ``python3`` the
agent's shell has. The contract is ``docs/machine-load.md``, *Two test runs at
most*.
"""

from __future__ import annotations

import argparse
import collections
import ctypes
import fcntl
import hashlib
import importlib.util
import json
import os
import plistlib
import re
import signal
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

DEFAULT_TIMEOUT = 3600.0
LOCK_ENV = "DARK_ARMY_SUITE_LOCK"
HELD_ENV = "DARK_ARMY_SUITE_LOCK_HELD"
TIMEOUT_ENV = "DARK_ARMY_SUITE_LOCK_TIMEOUT"
EXIT_TIMEOUT = 75
EXIT_STUCK = 76
EXIT_REFUSED = 77
#: A card's run allowance, counted over all its rounds and sessions.
CARD_RUNS = 20
CARD_PHONE_RUNS = 8
CARD_RUNS_WARN = 12
GRANT_NAME = "suite-grants.jsonl"
GRANT_MOST = 5
GRANT_BY = ("lead", "person")
GRANT_REASON_MOST = 200
#: What Dark Army sets on the terminal of a Review & merge helper. Its runs are
#: the merge's, not the build's: written down, never counted on the card.
ORIGIN_ENV = "BOB_COMPANION_ORIGIN"
REVIEW_ORIGIN = "card-review-merge|"
#: Row endings where nothing ran, so nothing is counted.
NOT_RUN = ("left", "gave_up", "refused")
CARD_ID = re.compile(r"/\.worktrees/card-([0-9a-f]{8})(?:/|$)")
#: The whole-suite commands, as `gate.sh`'s `CANON_*` texts have them.
HOST_SUITE_ARGS = ["-q", "-n", "8", "-p", "no:cacheprovider"]
PANEL_SUITE = "swift build --build-tests && python3 ../tools/panel_tests.py"
PHONE_SUITE = re.compile(
    r'cd ios && xcodebuild test -project BobPhone\.xcodeproj -scheme BobPhone '
    r'-destination "platform=iOS Simulator,name=iPhone[A-Za-z0-9 ().-]*" '
    r'-skipPackagePluginValidation '
    r'''-derivedDataPath (?:"[^"]*"|'[^']*'|[^\s;&|]+)''')
#: How long after a wait ran out or was cut off the same run may take its old
#: place back.
KEEP_PLACE = 900.0
#: Seconds since a run first joined from which it is reported as still waiting.
WAIT_MOST = 10800.0
#: A first join older than this is never taken back.
KEEP_OLDEST = 86400.0
REPEAT_EVERY = 60.0
#: A front ticket standing first: ordinary names start "01", so it sorts before.
FRONT_FIRST = "00-front-"
FRONT_MARK = "-front-"
#: An app build's ticket: after the front names, ahead of the ordinary ones.
SHORT_FIRST = "00-short-"
SHORT_MARK = "-short-"
#: A card whose last app build held longer than this waits in the ordinary line.
SHORT_HELD = 300.0
CARD_FOLDER = re.compile(r"^(.*/\.worktrees/[^/]+)")
ORDINARY_TICKET = re.compile(r"^\d{20}-\d+$")
#: A ticket not touched for this long belongs to a suspended waiter.
STALE_TICKET = 60.0
#: A waiter kept from the turn lock this long looks without it.
TURN_HELD = STALE_TICKET
#: How long `record()` waits for the turn lock before it appends without it.
RECORD_WAIT = 2.0
#: Why a run waits when it may only take a place alone, and what it says instead
#: once the turn lock has been held for `TURN_HELD`.
ALONE = "this run goes alone"
HELD_UP = "another program has held up the line for over a minute, so runs go one at a time"

#: The second place and the short lock that choosing is done under.
SECOND = ".2"
TURN = ".turn"
#: When the last front and short runs started, and the last run that was the
#: oldest ordinary waiter (`turn`), where a run passing into the other place
#: cannot overwrite them.
STARTS = ".last"
KINDS = ("host", "panel", "phone")
#: Kinds that may take the second place. A phone run and an unknown one use the
#: first only, so two phone runs exclude each other by the kernel lock alone.
PAIRABLE = ("host", "panel")
#: What a command's words say, when it is not one of the whole suites.
KIND_WORDS = (
    ("host", re.compile(r"(?<![\w-])pytest(?![\w-])")),
    ("phone", re.compile(r"(?<!\w)(?:xcodebuild|simctl|simulator)(?!\w)", re.I)),
    ("panel", re.compile(r"(?<![\w-])(?:swift (?:build|test)|panel_tests\.py)(?![\w-])")),
)
#: A holder line with no `kind` is an old copy's: only these labels say one.
OLD_LABELS = {"pytest": "host", "pytest-full": "host", "pytest-fast": "host",
              "swift": "panel"}
#: `suite_parallel` in `preferences.json`, beside the lock. Absent is this.
SUITE_PARALLEL_DEFAULT = 2
#: The room a second run needs: the 1-minute load under this share of the
#: cores, this much memory free (percent) with normal pressure, and this long
#: since the newest start so both have caught up.
ROOM_LOAD = 0.8
ROOM_FREE = 45
ROOM_SETTLE = 60
#: A changed reason for waiting is said again no more often than this.
WHY_AGAIN = 10.0

#: A run's turn: seconds waited, the descriptor holding its place, which place
#: (1 or 2), how long the room guard alone held it, and `also`, the second
#: place's descriptor when a run that passed the turn lock holds both.
Turn = collections.namedtuple("Turn", "waited fd place room_s also", defaults=(None,))

CHECK_EVERY = 10.0
#: How often the run's own programs are noted between two looks.
NOTE_EVERY = 0.5
IDLE_LIMIT = 300.0
IDLE_CPU = 1.0
RUN_LIMIT = 1200.0
PYTEST_RUN_LIMIT = 1800.0
#: Tools that build the phone app from nothing. Past
#: `phone_archive_check.BUILD_TIMEOUT`, so that tool's own limit speaks first.
LONG_RUN_LIMIT = 3000.0
LONG_TOOLS = ("phone_archive_check.py",)
#: The look pictures build and test on a phone of their own: the longest of them
#: on record held 627 s, and no run may hold the line long after its work ends.
PICTURE_RUN_LIMIT = 1800.0
PICTURE_TOOL = "phone_look_pictures.py"
#: GB (1024**3) of physical footprint in one program, on two looks running.
MEMORY_LIMIT = 12.0
END_GRACE = 15.0
SIMCTL_TIMEOUT = 20.0
#: Makes each run's temporary folder. Loaded by path; a copy of this tool
#: without it beside it runs in the shared folder, saying nothing.
RUN_TMP = Path(__file__).resolve().parent / "run_tmp.py"
#: Words that name a Swift or Xcode build, whose lock files stay shared.
SWIFT_WORDS = ("swift", "xcodebuild", "phone_")
#: Slows other cards while a merge is tested. Loaded by path; a copy of this
#: tool without it does nothing new.
QUIET_MAC = Path(__file__).resolve().parent / "quiet_mac.py"
SIMULATOR_HELPER = (Path(__file__).resolve().parents[1]
                    / ".claude" / "skills" / "buildidea" / "gate.sh")

RECORD_NAME = "suite-runs.jsonl"
RECORD_KEEP = 2000
RECORD_TRIM_PAST = 3000

LEAVE_SIGNALS = ("SIGINT", "SIGTERM", "SIGHUP")
XCODEBUILD_TEST = re.compile(r"\bxcodebuild\b.*\btest\b", re.S)
DESTINATION = "platform=iOS Simulator,"
DESTINATION_NAME = re.compile(DESTINATION + r"""name=([^,"'\n]+)""")
TEST_ACTIONS = ("test", "test-without-building")
#: A destination's fields as `ps` shows them, unquoted: they end at the next
#: option, at an action, at a `WORD=` build setting or at the end.
PHONE_DESTINATION = re.compile(
    re.escape(DESTINATION)
    + r"(.*?)(?= -| (?:test|test-without-building|build|build-for-testing|clean)(?: |$)"
    r"| \w+(?:\[[^\]]*\])?=|$)")
#: What Xcode calls the copies it makes of a phone to test on several at once.
CLONE_NAME = re.compile(r"^Clone \d+ of ")
#: An app's own program on a simulator, or on such a copy. A widget (`PlugIns/…appex/`) is not one.
SIMULATOR_APP = re.compile(
    r"(?P<phone>.*/(?:CoreSimulator/Devices|XCTestDevices)/(?P<udid>[^/]+))"
    r"/data/Containers/Bundle/Application/[^/]+/[^/]+\.app/[^/]+$")

#: pid -> (ppid, start time, processor seconds, program)
Table = Dict[int, Tuple[int, str, float, str]]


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


def holder_kind(info: dict) -> str:
    """The kind of the run a holder line names, "" when unknown: a dead pid
    (between a lock and its line), or an old copy's line its label says
    nothing about."""
    pid = info.get("pid")
    if not isinstance(pid, int) or pid <= 0 or not _alive(pid):
        return ""
    kind = info.get("kind")
    if isinstance(kind, str):
        return kind if kind in KINDS else ""
    label = info.get("label")
    return OLD_LABELS.get(label, "") if isinstance(label, str) else ""


def _began(info: dict) -> float:
    return _seconds(info.get("began", info.get("since")))


def _open_side(path: str) -> "Optional[int]":
    """A descriptor on the second place or the turn lock, or None."""
    try:
        return os.open(path, os.O_RDWR | os.O_CREAT, 0o600)  # not inherited
    except OSError:
        return None


def _try_lock(fd: int) -> bool:
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _in_use(fd: int) -> bool:
    """Whether somebody holds the exclusive lock, asked without taking one, so
    a program paused in the middle of asking holds nothing."""
    try:
        asked = struct.pack("qqihh", 0, 0, 0, fcntl.F_RDLCK, 0)
        got = fcntl.fcntl(fd, fcntl.F_GETLK, asked)
        return struct.unpack("qqihh", got)[3] != fcntl.F_UNLCK
    except (OSError, struct.error):
        pass
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except OSError:
        return True
    return False


def going_places(path: Path) -> "Dict[int, dict]":
    """The places in use, each with its holder line."""
    going: Dict[int, dict] = {}
    for place, name in ((1, str(path)), (2, str(path) + SECOND)):
        try:
            fd = os.open(name, os.O_RDONLY)
        except OSError:
            continue
        try:
            if _in_use(fd):
                going[place] = holder(fd)
        finally:
            os.close(fd)
    return going


def holder_lines(lock_fd: int, path: Path) -> "List[dict]":
    """The holder lines of the two places."""
    lines = [holder(lock_fd)]
    try:
        fd = os.open(str(path) + SECOND, os.O_RDONLY)
    except OSError:
        pass
    else:
        try:
            lines.append(holder(fd))
        finally:
            os.close(fd)
    return lines


def read_starts(path: Path) -> dict:
    """{"front": when, "short": when, "turn": when}; a missing or broken file
    reads as empty."""
    try:
        data = json.loads(Path(str(path) + STARTS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def note_start(path: Path, mark: str) -> None:
    """Remember that a `front`, `short` or `turn` run started now. Written
    whole, under the turn lock. Never why a run fails: without it the holder lines decide."""
    spare = str(path) + STARTS + ".tmp"
    try:
        out = os.open(spare, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(out, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(dict(read_starts(path), **{mark: time.time()})))
        os.replace(spare, str(path) + STARTS)
    except (OSError, ValueError, TypeError):
        pass


def both_places(lock: Path) -> bool:
    """Whether Settings allows two, read at every look. No file or no key is
    the default; only the number 1 or 2 is itself; anything else is one."""
    try:
        data = json.loads((lock.parent / "preferences.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return SUITE_PARALLEL_DEFAULT == 2
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict):
        return False
    value = data.get("suite_parallel", SUITE_PARALLEL_DEFAULT)
    return type(value) is int and value == 2


def read_sysctl(name: str) -> "Optional[int]":
    """One integer the kernel keeps, or None."""
    try:
        lib = ctypes.CDLL("/usr/lib/libSystem.dylib")
        value = ctypes.c_int(0)
        size = ctypes.c_size_t(ctypes.sizeof(value))
        if lib.sysctlbyname(name.encode("ascii"), ctypes.byref(value), ctypes.byref(size),
                            None, ctypes.c_size_t(0)) != 0:
            return None
        return value.value
    except (OSError, AttributeError, ValueError, ctypes.ArgumentError):
        return None


def room(newest: float) -> "Optional[str]":
    """Why the Mac has no room for a second run, or None. `newest` is when the
    last run going started. A figure that cannot be read is no room. The words
    are fixed, so a moving figure does not print the wait line again."""
    if time.time() - newest < ROOM_SETTLE:
        return "a run has only just started"
    try:
        load = os.getloadavg()[0]
    except OSError:
        return "the load cannot be read"
    cores = os.cpu_count()
    if not cores or load >= ROOM_LOAD * cores:
        return "the Mac is busy"
    pressure = read_sysctl("kern.memorystatus_vm_pressure_level")
    free = read_sysctl("kern.memorystatus_level")
    if pressure is None or free is None:
        return "memory cannot be read"
    if pressure != 1 or free < ROOM_FREE:
        return "memory is short"
    return None


def turn(mine: str, ahead: "List[str]", going: "Dict[int, str]", both: bool,
         room) -> "Tuple[Optional[int], str]":
    """(the place this run may take, "") or (None, why it waits). `ahead` holds
    the live waiters' kinds in order, `going` the kind in each place in use,
    `room` answers why there is none, asked only when all else fits."""
    asked: "List[Optional[str]]" = []

    def fits(kind: str, kept: bool) -> "Tuple[Optional[int], str]":
        if going:
            if len(going) >= 2:
                return None, "two runs are going"
            if not both:
                return None, "Settings allows one at a time"
            other = next(iter(going.values()))
            if not kind:
                return None, ALONE
            if not other:
                return None, "the run going goes alone"
            if kind == other:
                return None, "another %s run is going" % kind
            if not asked:
                asked.append(room())
            if asked[0]:
                return None, asked[0]
        place = 2 if both and kind in PAIRABLE and 2 not in going else 1
        if place in going:
            return None, "the first place is taken"
        if place == 1 and kept:
            return None, "the run ahead starts first"
        return place, ""

    kept = False
    for kind in ahead:
        if fits(kind, kept)[0] is not None:
            return None, "the run ahead starts first"
        if not (both and kind in PAIRABLE):
            kept = True  # it can use only the first place, so that is its own
    return fits(mine, kept)


def write_holder(fd: int, label: str, front: bool = False, short: bool = False,
                 kind: str = "") -> None:
    info = {"pid": os.getpid(), "label": label, "kind": kind,
            "since": int(time.time()), "began": time.time(), "cwd": os.getcwd(),
            "slowable": True,  # this copy leaves slowed time out of its limits
            **SAYS}
    if front:
        info["front"] = True  # read by the next front waiter; absent is ordinary
    if short:
        info["short"] = True  # read by the next short waiter, the same way
    line = json.dumps(info) + "\n"
    try:
        os.ftruncate(fd, 0)
        os.pwrite(fd, line.encode("utf-8"), 0)
    except OSError:
        pass  # a read-only descriptor cannot write its line; it still holds the lock


def _span(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return "%dm %ds" % (seconds // 60, seconds % 60)


def _waiting_line(info: dict, path: Path, again: bool) -> str:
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


class _Left(Exception):
    """A waiter was told to stop waiting."""


#: What this run's holder line and ticket also say: `use`, by `use_of`.
SAYS: dict = {}


class Ticket:
    """One waiter's place: a file it holds an exclusive flock on for as long
    as it waits. It is made under a dot name and renamed once locked, so
    nobody ever sees a live ticket unlocked. A front or short ticket's name
    moves with the last run's kind (`target`); its `stamp` never changes."""

    def __init__(self, folder: Path, front: bool = False, short: bool = False,
                 kind: str = "", joined: "Optional[int]" = None) -> None:
        self.folder = folder
        self.lock = Path(str(folder)[:-len(".queue")])
        self.kind = kind
        self.front = front
        self.short = short and not front
        #: When it first joined, in nanoseconds; an ordinary run that comes
        #: back brings its old time, and so its old place.
        self.joined = time.time_ns() if joined is None else joined
        self.stamp = "%020d-%d" % (self.joined, os.getpid())
        first = FRONT_FIRST if front else SHORT_FIRST if self.short else ""
        self.name = first + self.stamp
        self.fd: Optional[int] = None

    def write(self) -> None:
        hidden = self.folder / ("." + self.name)
        fd = os.open(str(hidden), os.O_RDWR | os.O_CREAT, 0o600)  # not inherited
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            os.write(fd, json.dumps(
                {"kind": self.kind, "cwd": _cwd(), **SAYS}).encode("utf-8"))
            os.rename(str(hidden), str(self.folder / self.name))
        except OSError:
            os.close(fd)
            raise
        self.fd = fd

    def touch(self) -> None:
        try:
            os.utime(str(self.folder / self.name))
        except FileNotFoundError:
            self.close()
            try:
                self.write()  # under the same name: the place is kept
            except OSError:
                pass  # no folder any more; the kernel lock still decides
        except OSError:
            pass

    def _names(self) -> "List[str]":
        try:
            names = os.listdir(str(self.folder))
        except OSError:
            return []
        return sorted(n for n in names if not n.startswith("."))

    def _live(self, name: str) -> bool:
        """Whether somebody is still waiting on this ticket. A dead one's is
        removed; a suspended one is passed over and left where it is."""
        other = str(self.folder / name)
        try:
            fd = os.open(other, os.O_RDONLY)
        except OSError:
            return False
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except OSError:
                return time.time() - os.fstat(fd).st_mtime <= STALE_TICKET
            try:
                os.unlink(other)
            except OSError:
                pass
            return False
        finally:
            os.close(fd)

    def kind_at(self, name: str) -> str:
        """The kind written in a ticket; an old copy's is empty, so unknown."""
        try:
            data = json.loads((self.folder / name).read_text(encoding="utf-8"))
            kind = data.get("kind")
        except (OSError, ValueError, AttributeError):
            return ""
        return kind if kind in KINDS else ""

    def target(self, lock_fd: int) -> str:
        """Where a front ticket stands: first, unless an ordinary waiter is
        there and the last run to start was a front run, or one has gone ahead
        of the ordinary waiter that joined first (started since it joined, and
        since the last such waiter got in): then it stands right behind that
        waiter. A short ticket does the same, after a front run or a short one.
        A run that passes into the other place resets neither."""
        marks = ("front", "short") if self.short else ("front",)
        lines = holder_lines(lock_fd, self.lock)
        marked = [info for info in lines if any(info.get(m) is True for m in marks)]
        last = max(lines, key=_began)
        behind = any(last.get(m) is True for m in marks)
        starts = read_starts(self.lock)
        went = max([_seconds(starts.get(m)) for m in marks] + [_began(i) for i in marked])
        # An old copy's line has no `kind`, and it only starts in its turn.
        turned = max([_seconds(starts.get("turn"))]
                     + [_began(i) for i in lines
                        if "kind" not in i and not (i.get("front") or i.get("short"))])
        for name in self._names():
            if ORDINARY_TICKET.match(name) and self._live(name):
                if behind or went > max(turned, int(name.split("-")[0]) / 1e9):
                    return name + (FRONT_MARK if self.front else SHORT_MARK) + self.stamp
                break
        return (FRONT_FIRST if self.front else SHORT_FIRST) + self.stamp

    def place(self, lock_fd: int) -> None:
        """Rename a front or short ticket to where it stands now. The rename
        keeps the file's lock; one that fails keeps the old name."""
        if not (self.front or self.short):
            return
        wanted = self.target(lock_fd)
        if wanted == self.name:
            return
        try:
            os.rename(str(self.folder / self.name), str(self.folder / wanted))
        except OSError:
            return
        self.name = wanted

    def ahead(self) -> int:
        return len(self.before())

    def before(self) -> "List[str]":
        """Live waiters before this one, in order: the names that sort lower. Between two
        front tickets, or two short ones, the one that joined first goes first,
        wherever each stands, so a place not yet moved can never hold both.
        A short ticket also waits for every live front one: a front waiter that
        has not yet moved from behind a run now over sorts after it."""
        found = []
        mark = FRONT_MARK if self.front else SHORT_MARK if self.short else None
        for name in self._names():
            if name == self.name:
                continue
            if self.short and FRONT_MARK in name:
                earlier = True  # merges stay ahead, wherever their name stands
            elif mark and mark in name:
                earlier = name.rsplit(mark, 1)[1] < self.stamp
            else:
                earlier = name < self.name
            if earlier and self._live(name):
                found.append(name)
        return found

    def close(self) -> None:
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def remove(self) -> None:
        try:
            os.unlink(str(self.folder / self.name))
        except OSError:
            pass
        self.close()


def join_line(path: Path, front: bool = False, lock_fd: "Optional[int]" = None,
              short: bool = False, kind: str = "",
              joined: "Optional[int]" = None) -> "Optional[Ticket]":
    folder = Path(str(path) + ".queue")
    try:
        folder.mkdir(mode=0o700, exist_ok=True)
        ticket = Ticket(folder, front, short, kind, joined)
        if (ticket.front or ticket.short) and lock_fd is not None:
            ticket.name = ticket.target(lock_fd)
        ticket.write()
    except OSError as err:
        print("suite lock: no queue folder (%s); taking turns as before"
              % (err.strerror or err), file=sys.stderr, flush=True)
        return None
    return ticket


_quiet_module: list = []


def _quiet():
    """`tools/quiet_mac.py`, or None: a missing or broken one does nothing."""
    if not _quiet_module:
        module = None
        if QUIET_MAC.is_file():
            wrote = sys.dont_write_bytecode
            sys.dont_write_bytecode = True
            try:
                spec = importlib.util.spec_from_file_location("dark_army_quiet_mac",
                                                              str(QUIET_MAC))
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
            except Exception:  # never the reason a run cannot happen
                module = None
            finally:
                sys.dont_write_bytecode = wrote
        _quiet_module.append(module)
    return _quiet_module[0]


def merge_holds(path: Path, going: "Dict[int, dict]") -> bool:
    """Whether a merge is being tested, so a new ordinary run waits: a living
    front holder, the switch on and the hold not resting."""
    front = any(info.get("front") is True and type(info.get("pid")) is int
                and info["pid"] > 0 and _alive(info["pid"]) for info in going.values())
    if not front:
        return False
    quiet = _quiet()
    return quiet is not None and quiet.switched_on(path) and not quiet.resting(path, time.time())


def _slowed_now(lock: Path) -> bool:
    """Whether a living helper says this very process is slowed."""
    quiet = _quiet()
    if quiet is None:
        return False
    record = quiet.read_record(lock)
    helper = record.get("pid")
    return (type(helper) is int and helper > 0 and _alive(helper)
            and os.getpid() in quiet.slowed_of(record))


def _undo_left(lock: Path) -> None:
    """Undo a hold whose helper is gone. Never why a run fails."""
    try:
        quiet = _quiet()
        if quiet is not None:
            tool = argparse.Namespace(read_ps=read_ps, birth=birth, children_of=children_of)
            quiet.undo_left(lock, tool)
    except Exception:
        pass


def place_key(command: "List[str]", cwd: str) -> str:
    """Which run a row was, without writing the command: a whole suite by its
    card folder, anything else by its exact words and folder."""
    suite = suite_of(command)
    words = [_card_folder(cwd), suite] if suite else [cwd] + list(command)
    return hashlib.sha256(json.dumps(words).encode("utf-8")).hexdigest()[:16]


def kept_place(lock: Path, key: str, now: float) -> "Optional[int]":
    """The time this run first joined, when it may stand there again: the
    newest row with its key ended `gave_up` or `left` at most `KEEP_PLACE`
    ago, and no live ticket has that time already. Else None: the end of the
    line."""
    try:
        for line in reversed((lock.parent / RECORD_NAME).read_bytes().splitlines()):
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not isinstance(row, dict) or row.get("key") != key:
                continue
            joined = row.get("joined")
            if row.get("ended") not in ("gave_up", "left") or type(joined) is not int:
                return None
            ended = sum(_seconds(row.get(k)) for k in ("at", "wait_s", "held_s"))
            if now - ended > KEEP_PLACE or not 0 < now - joined / 1e9 <= KEEP_OLDEST:
                return None
            probe = Ticket(Path(str(lock) + ".queue"))
            prefix = "%020d-" % joined
            if any(name.startswith(prefix) and ORDINARY_TICKET.match(name)
                   and probe._live(name) for name in probe._names()):
                return None  # somebody took it back
            return joined
    except Exception:  # never why a run cannot happen: it joins at the end
        return None
    return None


def next_step(joined: int, now: float) -> str:
    """What a wait that ended says: start it again, or still waiting."""
    waited = max(0, int(now - joined / 1e9))
    span = "%dh %dm" % (waited // 3600, waited % 3600 // 60)
    if waited < WAIT_MOST:
        said = ("start the same command again: its place is kept for %d minutes. A slow "
                "line is no failure and no reason to stop (waited %s of at most %dh %dm)"
                % (KEEP_PLACE // 60, span, WAIT_MOST // 3600, WAIT_MOST % 3600 // 60))
    else:
        said = ("STILL WAITING: %s since it joined and nothing ran. Nothing is wrong with "
                "the change: report it as still waiting, never as a failure, and start it "
                "again later" % span)
    return "suite lock: %s; a call moved to the background keeps its place" % said


def _look(path: Path, lock_fd: int, second: "Optional[int]", ticket: "Optional[Ticket]",
          kind: str, label: str, front: bool, short: bool, writable: bool,
          turned: bool = True):
    """One look: the live tickets first and the places second, so a run that has
    just taken a place and dropped its ticket is seen. `turned` says the turn
    lock is held; without it the first place is only kept together with the
    second. Returns (place taken or None, its descriptor, why not, the places
    going, waiters ahead, whether the room guard alone held it, the second
    place's descriptor when both are held)."""
    before: "List[str]" = []
    if ticket is not None:
        ticket.touch()
        ticket.place(lock_fd)
        before = ticket.before()
    going = going_places(path)
    if 1 in going and going.get(2) == {}:
        del going[2]  # one run holding both places wrote its line in the first
    newest = max([_began(info) for info in going.values()] or [0.0])
    guard: "List[Optional[str]]" = []

    def ask():
        guard.append(room(newest))
        return guard[-1]

    def decide(waiting: "List[str]"):
        kinds = [ticket.kind_at(name) for name in waiting] if ticket is not None else []
        return turn(kind, kinds, {p: holder_kind(i) for p, i in going.items()},
                    both_places(path), ask)

    if not front and merge_holds(path, going):
        return (None, None, "a merge is being tested, so this run starts after it",
                going, len(before), False, None)
    place, why = decide(before)
    if place is None:
        return None, None, why, going, len(before), bool(why) and why in guard, None
    target = lock_fd if place == 1 else second
    if target is None or not _try_lock(target):
        return None, None, why, going, len(before), False, None
    also = None
    if not turned and place == 1 and second is not None:
        if not _try_lock(second):
            fcntl.flock(target, fcntl.LOCK_UN)
            return None, None, why, going, len(before), False, None
        also = second
    if ticket is not None and (ticket.front or ticket.short):
        # A short run may have ended between the look and the lock: the holder
        # line is now the one that counts.
        ticket.place(lock_fd)
        now_before = ticket.before()
        if now_before != before and decide(now_before)[0] != place:
            fcntl.flock(target, fcntl.LOCK_UN)
            if also is not None:
                fcntl.flock(also, fcntl.LOCK_UN)
            return (None, None, "the run ahead starts first", going, len(now_before), False,
                    None)
    if writable:
        write_holder(target, label, front, short, kind)
        if also is not None:
            try:
                os.ftruncate(also, 0)  # one run, listed once, in the first place
            except OSError:
                pass
        if front or short:
            note_start(path, "front" if front else "short")
        elif ticket is not None and not any(ORDINARY_TICKET.match(n) for n in before):
            note_start(path, "turn")  # the oldest ordinary waiter has had its turn
    return place, target, "", going, len(before), False, also


def acquire(fd: int, path: Path, timeout: float, label: str, front: bool = False,
            short: bool = False, kind: str = "", writable: bool = True,
            joined: "Optional[int]" = None,
            mark: "Optional[dict]" = None) -> "Optional[Turn]":
    """Wait for this run's turn. Returns it (the holder line written), or None
    on timeout; raises `_Left` when a signal tells the waiter to go. The
    caller closes the turn's descriptors (its `fd` and `also`) and `fd`.
    `joined` is the old place an ordinary run takes back; `mark` is told when
    its ticket was made."""
    started = time.monotonic()
    began = time.time_ns()
    deadline = started + timeout
    announced: Optional[float] = None
    ticket: Optional[Ticket] = None
    second = turnstile = None
    taken: "Optional[int]" = None
    also: "Optional[int]" = None
    if writable:
        second = _open_side(str(path) + SECOND)
        turnstile = _open_side(str(path) + TURN)
    if second is None or turnstile is None:
        kind = ""  # it cannot take turns with a second run, so it goes alone

    def leave(_signum, _frame):
        raise _Left()

    previous = {}
    try:
        for name in LEAVE_SIGNALS:
            signum = getattr(signal, name)
            if signal.getsignal(signum) == signal.SIG_IGN:
                continue  # started under `nohup`: it keeps its place
            previous[signum] = signal.signal(signum, leave)
        ticket = join_line(path, front, fd, short, kind, joined)
        if ticket is None:
            kind = ""  # no line: the first place only, and alone
        elif not (ticket.front or ticket.short):
            if mark is not None:
                mark["joined"] = ticket.joined
            if joined is not None:
                print("suite lock: back in its place in the line, first joined %s"
                      % time.strftime("%H:%M:%S", time.localtime(joined / 1e9)),
                      file=sys.stderr, flush=True)
        told = why = ""
        going: "Dict[int, dict]" = {}
        ahead, held, looked = 0, False, False
        room_s, last = 0.0, started
        blocked: "Optional[float]" = None  # first failed try since it last had the lock
        passing = False
        while True:
            now = time.monotonic()
            if held:
                room_s += now - last
            last = now
            turned = turnstile is not None and _try_lock(turnstile)
            if turned or turnstile is None:
                blocked = None
            elif blocked is None:
                blocked = now
            held_up = blocked is not None and now - blocked >= TURN_HELD
            if blocked is not None and not held_up:
                if ticket is not None:
                    ticket.touch()  # still waiting, so nobody passes it over
            else:
                if held_up and not passing:
                    passing = True
                    print("suite lock: %s" % HELD_UP, file=sys.stderr, flush=True)
                try:
                    place, target, why, going, ahead, held, also = _look(
                        path, fd, second, ticket, "" if held_up else kind, label, front,
                        short, writable, turned)
                finally:
                    if turned:
                        fcntl.flock(turnstile, fcntl.LOCK_UN)
                if held_up and why == ALONE:
                    why = HELD_UP
                looked = True
                if place is not None:
                    taken = target
                    return Turn(time.monotonic() - started, target, place, room_s, also)
            earliest = min(going.values(), key=_began) if going else holder(fd)
            again = announced is not None
            if looked and (not again or now - announced >= REPEAT_EVERY
                           or (why != told and now - announced >= WHY_AGAIN)):
                line = _waiting_line(earliest, path, again)
                head, _, tail = line.rpartition(" — ")
                if ticket is not None:
                    head = "%s, %d ahead of you" % (head, ahead)
                if why:
                    head = "%s: %s" % (head, why)
                print("%s — %s" % (head, tail), file=sys.stderr, flush=True)
                announced, told = now, why
            if now >= deadline:
                print("suite lock: gave up after %s waiting for pid %s (%s); nothing ran — "
                      "not a test failure" % (_span(now - started), earliest.get("pid", "unknown"),
                                              earliest.get("label", "unknown")),
                      file=sys.stderr, flush=True)
                if not front:  # the merge check comes back by itself
                    print(next_step(ticket.joined if ticket is not None else began,
                                    time.time()), file=sys.stderr, flush=True)
                return None
            time.sleep(1.0)
    finally:
        if ticket is not None:
            ticket.remove()
        if turnstile is not None:
            os.close(turnstile)
        if second is not None and second not in (taken, also):
            os.close(second)
        for signum, handler in previous.items():
            signal.signal(signum, handler)


# --- the watch -------------------------------------------------------------------


def _cpu_seconds(text: str) -> float:
    days, _, clock = text.rpartition("-")
    seconds = 0.0
    for part in clock.split(":"):
        seconds = seconds * 60 + float(part)
    return seconds + 86400 * int(days or 0)


def read_ps() -> "Optional[Table]":
    """pid -> (ppid, start time, processor seconds, program), or None when `ps`
    is refused."""
    try:
        done = subprocess.run(["/bin/ps", "-ww", "-axo", "pid=,ppid=,lstart=,time=,comm="],
                              capture_output=True, text=True, errors="replace",
                              timeout=10, env=dict(os.environ, LC_ALL="C"))
    except (OSError, subprocess.SubprocessError):
        return None
    table: Table = {}
    for line in done.stdout.splitlines():
        words = line.split(None, 8)  # the program comes last: it may hold spaces
        if len(words) < 8:
            continue
        try:
            table[int(words[0])] = (int(words[1]), " ".join(words[2:7]), _cpu_seconds(words[7]),
                                    words[8] if len(words) > 8 else "")
        except ValueError:
            continue
    return table if done.returncode == 0 and table else None


def read_args(pid: int) -> "Optional[str]":
    """One program's arguments, or None when they cannot be read."""
    try:
        done = subprocess.run(["/bin/ps", "-ww", "-o", "args=", "-p", str(pid)],
                              capture_output=True, text=True, errors="replace", timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() or None if done.returncode == 0 else None


def phones_in(args: "Optional[str]") -> "Optional[Tuple[set, set]]":
    """The simulators an `xcodebuild` with these arguments tests, as (ids,
    names); both empty when that cannot be told. None: it runs no test."""
    if args is None:
        return set(), set()
    if not any(word in TEST_ACTIONS for word in args.split()):
        return None
    ids, names = set(), set()
    for found in PHONE_DESTINATION.finditer(args):
        fields = dict(f.partition("=")[::2] for f in found.group(1).split(","))
        if fields.get("id"):
            ids.add(fields["id"].strip())
        elif fields.get("name"):
            names.add(fields["name"].strip())
    return ids, names


def phones_of(pid: int) -> "Optional[Tuple[set, set]]":
    return phones_in(read_args(pid))


def footprint(pid: int) -> "Optional[int]":
    """A program's physical footprint in bytes. `ps` says far less than a
    program really holds, so this asks `proc_pid_rusage` (RUSAGE_INFO_V2)."""
    try:
        lib = ctypes.CDLL("/usr/lib/libproc.dylib")
        buf = ctypes.create_string_buffer(512)
        if lib.proc_pid_rusage(ctypes.c_int(pid), ctypes.c_int(2), buf) != 0:
            return None
        return struct.unpack_from("=Q", buf.raw, 72)[0]  # ri_phys_footprint
    except (OSError, AttributeError, ValueError, struct.error, ctypes.ArgumentError):
        return None


def birth(pid: int) -> "Optional[Tuple[int, str]]":
    """(parent, start time in `ps`'s own words) of a living program, asked of
    the kernel, so it is quick while `ps` is slow (PROC_PIDTBSDINFO)."""
    try:
        lib = ctypes.CDLL("/usr/lib/libproc.dylib")
        buf = ctypes.create_string_buffer(136)
        if lib.proc_pidinfo(ctypes.c_int(pid), ctypes.c_int(3), ctypes.c_uint64(0), buf,
                            ctypes.c_int(136)) != 136:
            return None
        parent = struct.unpack_from("=I", buf.raw, 16)[0]  # pbi_ppid
        began = struct.unpack_from("=Q", buf.raw, 120)[0]  # pbi_start_tvsec
        return parent, " ".join(time.asctime(time.localtime(began)).split())
    except (OSError, AttributeError, ValueError, struct.error, ctypes.ArgumentError):
        return None


def children_of(pid: int) -> "List[int]":
    try:
        lib = ctypes.CDLL("/usr/lib/libproc.dylib")
        pids = (ctypes.c_int * 4096)()
        count = lib.proc_listchildpids(ctypes.c_int(pid), pids, ctypes.c_int(ctypes.sizeof(pids)))
        return [child for child in pids[:max(0, count)] if child > 1]
    except (OSError, AttributeError, ValueError, ctypes.ArgumentError):
        return []


class Watch:
    """What one run's own programs are doing: everything below the child by
    parent, plus any program seen there before, known by pid and start time."""

    def __init__(self, root_pid: int, idle_limit: float, run_limit: float,
                 memory_limit: float, started: float, born: "Optional[float]" = None) -> None:
        self.root_pid = root_pid
        self.idle_limit = idle_limit
        self.run_limit = run_limit
        self.memory_limit = memory_limit
        #: When the turn began (the time limit) and when this try did.
        self.started = started
        self.known: Dict[int, str] = {}
        #: The living programs noted between looks (`note`), replaced whole.
        self.noted: Dict[int, str] = {}
        self.quiet_s = 0.0
        self.peak_gb = 0.0
        self.held_gb = 0.0
        self._seconds: Dict[Tuple[int, str], float] = {}
        self._work = 0.0
        self._samples = collections.deque([(started if born is None else born, 0.0)])
        self._over: set = set()
        #: What each `xcodebuild` member tests, asked once.
        self._phones: "Dict[Tuple[int, str], Optional[Tuple[set, set]]]" = {}
        self._app_seconds: Dict[Tuple[int, str], float] = {}
        self._names: Dict[str, str] = {}
        #: Seconds this run was slowed for a merge: not counted by its limits.
        self.paused_s = 0.0
        #: The busiest load seen while this run went.
        self.load_most = 0.0
        self.note_load()

    def note_load(self) -> None:
        try:
            self.load_most = max(self.load_most, os.getloadavg()[0])
        except OSError:
            pass

    def pause(self, gap: float, now: float) -> None:
        """`gap` seconds were slowed: leave them out of the time limit and start
        the idle window again."""
        self.started += gap
        self.paused_s += gap
        self._samples = collections.deque([(now, self._work)])

    def _phone_name(self, folder: str) -> "Optional[str]":
        if folder not in self._names:
            try:
                with open(os.path.join(folder, "device.plist"), "rb") as handle:
                    self._names[folder] = str(plistlib.load(handle)["name"])
            except Exception:  # unreadable or not a property list: unknown, so counted
                return None
        return self._names[folder]

    def _on(self, phones: "Tuple[set, set]", udid: str, folder: str) -> bool:
        """Whether that phone may be one the test names: left out only when it
        is known to be another."""
        ids, names = phones
        if udid in ids or not (ids or names):
            return True
        copy = "/XCTestDevices/" in folder
        if not names:
            return copy  # a copy has an id of its own: it may be this phone's
        name = self._phone_name(folder)
        return name is None or (CLONE_NAME.sub("", name) if copy else name) in names

    def app_work(self, table: Table, members: "Dict[int, str]") -> float:
        """What the app on the phone under test gained since the last look. A
        test runs in an app the simulator starts, nobody's child here: without
        it a long healthy run reads as stuck. The app is only counted, never a
        member, so never signalled or measured; its first look is no work."""
        testing = []
        for pid, start in members.items():
            if os.path.basename(table[pid][3]) != "xcodebuild":
                continue
            if (pid, start) not in self._phones:
                self._phones[(pid, start)] = phones_of(pid)
            if self._phones[(pid, start)] is not None:
                testing.append(self._phones[(pid, start)])
        if not testing:
            return 0.0
        gained = 0.0
        for pid, row in table.items():
            found = SIMULATOR_APP.match(row[3])
            if pid in members or found is None:
                continue
            if not any(self._on(p, found.group("udid"), found.group("phone")) for p in testing):
                continue
            key = (pid, row[1])
            gained += max(0.0, row[2] - self._app_seconds.get(key, row[2]))
            self._app_seconds[key] = row[2]
        return gained

    def note(self) -> None:
        """Note every living program below the ones already noted. One whose
        parent came and went between two looks is left to launchd, where no
        later look could tell it is the run's own."""
        found: Dict[int, str] = {}
        todo = [pid for pid, start in list(self.noted.items())
                if (birth(pid) or (0, ""))[1] == start]
        while todo:
            pid = todo.pop()
            if pid in found or pid <= 1 or pid == os.getpid():
                continue
            born = birth(pid)
            if born is None:
                continue
            found[pid] = born[1]
            todo.extend(child for child in children_of(pid)
                        if (birth(child) or (0, ""))[0] == pid)
        self.noted = found

    def keep_noting(self, done: "threading.Event") -> None:
        while not done.wait(NOTE_EVERY):
            self.note()

    def members(self, table: Table, root_alive: bool = True) -> "Dict[int, str]":
        children: Dict[int, List[int]] = {}
        for pid, row in table.items():
            children.setdefault(row[0], []).append(pid)
        todo = [pid for pid, start in list(self.known.items()) + list(self.noted.items())
                if pid in table and table[pid][1] == start]
        if root_alive and self.root_pid in table:
            todo.append(self.root_pid)
        found: Dict[int, str] = {}
        while todo:
            pid = todo.pop()
            if pid in found or pid <= 1 or pid == os.getpid():
                continue
            found[pid] = table[pid][1]
            todo.extend(children.get(pid, []))
        self.known = found
        return found

    def look(self, table: "Optional[Table]", now: float) -> "Optional[str]":
        """One look: `over_time`, `memory`, `stuck` or None."""
        self.note_load()
        over_time = bool(self.run_limit) and now - self.started >= self.run_limit
        if table is None:
            # Nothing is known: neither rule may fire across the gap.
            self._samples = collections.deque([(now, self._work)])
            self._over = set()
            return "over_time" if over_time else None
        over = set()
        members = self.members(table)
        self._work += self.app_work(table, members)
        for pid, start in members.items():
            seconds = table[pid][2]
            self._work += max(0.0, seconds - self._seconds.get((pid, start), 0.0))
            self._seconds[(pid, start)] = seconds
            size = footprint(pid)
            if size is None:
                continue
            gb = size / 1024.0 ** 3
            self.peak_gb = max(self.peak_gb, round(gb, 2))
            if self.memory_limit and gb > self.memory_limit:
                over.add((pid, start))
                if (pid, start) in self._over:
                    self.held_gb = gb
        runaway = bool(over & self._over)
        self._over = over
        self._samples.append((now, self._work))
        while self._work - self._samples[0][1] >= IDLE_CPU:
            self._samples.popleft()
        quiet = now - self._samples[0][0]
        self.quiet_s = max(self.quiet_s, quiet)
        if over_time:
            return "over_time"
        if runaway:
            return "memory"
        if self.idle_limit and quiet >= self.idle_limit:
            return "stuck"
        return None

    def why(self, reason: str) -> str:
        if reason == "stuck":
            return "no processor work for %s" % _span(self.idle_limit)
        if reason == "over_time":
            return "ran past %s" % _span(self.run_limit)
        return "one program held %.1f GB" % self.held_gb


def signal_known(known: "Dict[int, str]", signum: int) -> None:
    """Signal the listed programs, each only while its start time still
    matches: `ps` is read again right before, since a pid comes round."""
    table = read_ps()
    if table is None:
        return
    for pid, start in known.items():
        if pid in table and table[pid][1] == start:
            try:
                os.kill(pid, signum)
            except OSError:
                pass  # gone, or no longer ours to signal


def end_run(proc: "subprocess.Popen", watch: Watch) -> None:
    """SIGTERM to the run's own programs, then SIGKILL to those left. With
    `ps` refused, only the direct child, which is ours until it is reaped."""
    table = read_ps()
    if table is not None:
        watch.members(table, proc.poll() is None)
        signal_known(watch.known, signal.SIGTERM)
    else:
        proc.terminate()
    deadline = time.monotonic() + END_GRACE
    while time.monotonic() < deadline:
        table = read_ps()
        left = watch.members(table, proc.poll() is None) if table is not None else {}
        if not left and proc.poll() is not None:
            break
        time.sleep(0.2)
    signal_known(watch.known, signal.SIGKILL)
    if proc.poll() is None:
        proc.kill()
    proc.wait()


def watch_run(proc: "subprocess.Popen", watch: Watch,
              label: str = "", lock: "Optional[Path]" = None) -> "Tuple[int, Optional[str]]":
    """Wait for the child, looking every `CHECK_EVERY` seconds (sooner under a
    short limit). Returns (its return code, why it was ended or None)."""
    limits = [v for v in (watch.idle_limit, watch.run_limit) if v]
    every = min([CHECK_EVERY] + [max(0.2, v / 4.0) for v in limits])
    # The child is not reaped yet, so its pid is surely its own.
    root = birth(proc.pid)
    watch.noted = {proc.pid: root[1]} if root is not None else {}
    done = threading.Event()
    noting = threading.Thread(target=watch.keep_noting, args=(done,), daemon=True)
    noting.start()
    looked = time.monotonic()
    try:
        while True:
            try:
                return proc.wait(timeout=every), None
            except subprocess.TimeoutExpired:
                pass
            now = time.monotonic()
            if lock is not None and _slowed_now(lock):
                watch.pause(now - looked, now)
            looked = now
            reason = watch.look(read_ps(), time.monotonic())
            # A child that ended by itself keeps its own code.
            if reason is None or proc.poll() is not None:
                continue
            print("suite lock: ended a stuck run (%s, pid %d) after %s: %s — not a test failure"
                  % (label, proc.pid, _span(time.monotonic() - watch.started), watch.why(reason)),
                  file=sys.stderr, flush=True)
            end_run(proc, watch)
            return proc.returncode, reason
    finally:
        done.set()
        noting.join(timeout=5)


# --- the repeat on another iPhone ------------------------------------------------


def iphone_of(command: "List[str]") -> str:
    """The simulator a phone test names by `name=`, or ''."""
    for word in command:
        found = DESTINATION_NAME.search(word)
        if found:
            return found.group(1)
    return ""


def retryable(command: "List[str]") -> bool:
    text = " ".join(command)
    return bool(XCODEBUILD_TEST.search(text)) and DESTINATION + "id=" not in text


def another_iphone(name: str) -> "Optional[str]":
    """A booted iPhone of another name in the newest runtime holding `name`,
    asked of the gate helper's picker. One that is off is never used: a cold
    start crashes the home screen. No helper, no answer or none: no repeat."""
    if not SIMULATOR_HELPER.is_file():
        return None
    try:
        done = subprocess.run(
            ["/bin/bash", str(SIMULATOR_HELPER), "simulator-pick", "--not", name, "--booted"],
            capture_output=True, text=True, timeout=SIMCTL_TIMEOUT)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    lines = done.stdout.strip().splitlines()
    return lines[-1] if done.returncode == 0 and lines else None


def renamed(command: "List[str]", old: str, new: str) -> "List[str]":
    pattern = re.compile("(%sname=)%s(?=[,\"'\\n]|$)" % (re.escape(DESTINATION), re.escape(old)))
    return [pattern.sub(lambda m: m.group(1) + new, word) for word in command]


# --- a card's run allowance ------------------------------------------------------


def for_review() -> bool:
    return os.environ.get(ORIGIN_ENV, "").startswith(REVIEW_ORIGIN)


def card_of(cwd: str) -> str:
    """The card whose folder `cwd` is in (8 hex), or "". No card, no limit."""
    found = CARD_ID.search(cwd or "")
    return found.group(1) if found else ""


def _unwrapped(command: "List[str]") -> "List[str]":
    """The command without the priority and simulator wrappers before it."""
    words = list(command)
    while words:
        if os.path.basename(words[0]) == "low-priority.sh":
            words = words[1:]
        elif (len(words) > 4 and os.path.basename(words[0]) == "bash"
              and os.path.basename(words[1]) == "gate.sh"
              and words[2:4] == ["simulator", "--"]):
            words = words[4:]
        else:
            break
    return words


def suite_of(command: "List[str]") -> str:
    """`host`, `panel` or `phone` when the command is exactly that whole suite,
    else "". One word added or changed is not a whole suite."""
    words = _unwrapped(command)
    if not words:
        return ""
    if words[0].endswith(".venv/bin/pytest") and words[1:] == HOST_SUITE_ARGS:
        return "host"
    if len(words) != 3 or words[1] != "-c" or os.path.basename(words[0]) not in ("sh", "bash"):
        return ""
    if words[2] == PANEL_SUITE:
        return "panel"
    return "phone" if PHONE_SUITE.fullmatch(words[2]) else ""


def kind_of(command: "List[str]") -> str:
    """`host`, `panel` or `phone`, read from the command, or "" when it says
    none or several. The look pictures and the phone's release build fill the
    Mac by themselves, so they are unknown too and go alone."""
    if any(tool in word for word in command for tool in LONG_TOOLS + (PICTURE_TOOL,)):
        return ""
    suite = suite_of(command)
    if suite:
        return suite
    text = " ".join(command)
    found = [kind for kind, pattern in KIND_WORDS if pattern.search(text)]
    return found[0] if len(found) == 1 else ""


def use_of(command: "List[str]") -> str:
    """`review`, `tests` or `build`: what a run is for, for the page that says
    why it is here."""
    text = " ".join(command)
    if for_review():
        return "review"
    return "tests" if kind_of(command) == "host" or is_phone_test(command) \
        or "panel_tests.py" in text or "swift test" in text else "build"


def is_phone_test(command: "List[str]") -> bool:
    return bool(XCODEBUILD_TEST.search(" ".join(command)))


def _phone_row(row: dict) -> bool:
    # A row without the key is an older tool's: its device says it.
    return bool(row["phone"]) if "phone" in row else bool(row.get("device"))


def _seconds(value) -> float:
    return float(value) if isinstance(value, (int, float)) else 0.0


def _lines(path: Path) -> "List[dict]":
    """The JSON objects of a file, [] when there is none. Raises on a file that
    cannot be read or a line that is not an object."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    rows = [json.loads(line) for line in text.splitlines() if line.strip()]
    if not all(isinstance(row, dict) for row in rows):
        raise ValueError("not an object")
    return rows


def read_grants(folder: Path, card: str) -> "List[dict]":
    """The card's grants. A missing or unreadable file means none; a bad line
    is skipped on its own."""
    try:
        data = (folder / GRANT_NAME).read_bytes()
    except OSError:
        return []
    grants = []
    for line in data.splitlines():
        try:
            grant = json.loads(line.decode("utf-8"))
        except ValueError:
            continue
        if (isinstance(grant, dict) and grant.get("card") == card
                and isinstance(grant.get("runs"), int)):
            grants.append(grant)
    return grants


def _empty_tally() -> dict:
    return {"runs": 0, "phone": 0, "added": 0, "stuck": {"phone": 0, "other": 0},
            "red": {"host": 0, "panel": 0, "phone": 0}}


def _test_failure(row: dict) -> bool:
    """Whether the run itself went red. A run the queue ended or turned back, a
    command that could not start and a signal prove nothing about the code."""
    code = row.get("code")
    return (row.get("ended") == "own" and isinstance(code, int) and 0 < code < 128
            and code not in (EXIT_TIMEOUT, EXIT_STUCK, 126, 127))


def _turned_back(row: dict) -> bool:
    # A phone run that waited for its simulator, or met a looping one, exits 75
    # with nothing run. Its row ends `own`, and names a phone or is a picture run.
    return row.get("code") == EXIT_TIMEOUT and bool(
        _phone_row(row) or row.get("device") or row.get("pictures"))


def card_tally(folder: Path, card: str, rows: "Optional[List[dict]]" = None) -> dict:
    """What the card has used, from the record in `folder`: `runs` and `phone`
    (rows that ran, not the merge check's), `added` by grants, the stuck ends of
    each kind since the last grant, and per whole suite the test failures in a
    row since then among runs started past the limit. A record that cannot be
    read gives an empty tally marked `unread`, so the run goes ahead."""
    tally = _empty_tally()
    try:
        if rows is None:
            rows = _lines(folder / RECORD_NAME)
        grants = read_grants(folder, card)
        tally["added"] = sum(g["runs"] for g in grants)
        since = max([_seconds(g.get("at")) for g in grants] or [0.0])
        for row in rows:
            if (card_of(str(row.get("cwd") or "")) != card or row.get("front") is True
                    or row.get("ended") in NOT_RUN or _turned_back(row)):
                continue
            phone = _phone_row(row)
            suite = row.get("suite")
            past = (tally["runs"] >= CARD_RUNS + tally["added"]
                    or (suite == "phone"
                        and tally["phone"] >= CARD_PHONE_RUNS + tally["added"]))
            if row.get("review") is not True:
                tally["runs"] += 1
                tally["phone"] += phone
            ended = sum(_seconds(row.get(key)) for key in ("at", "wait_s", "held_s"))
            if since and ended <= since:
                continue
            if row.get("ended") == "stuck":
                tally["stuck"]["phone" if phone else "other"] += 1
            elif suite in tally["red"]:
                if row.get("code") == 0:
                    tally["red"][suite] = 0
                elif past and _test_failure(row):
                    tally["red"][suite] += 1
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        return dict(_empty_tally(), unread=True)
    return tally


def count_line(tally: dict, this_run: bool = False, phone: bool = False) -> str:
    if tally.get("unread"):
        return "card runs: unknown \u2014 the record cannot be read"
    runs = tally["runs"] + this_run
    line = "card runs: %d of %d, phone tests %d of %d" % (
        runs, CARD_RUNS + tally["added"], tally["phone"] + (this_run and phone),
        CARD_PHONE_RUNS + tally["added"])
    if this_run and runs >= CARD_RUNS_WARN:
        line += (" \u2014 more than most cards ever need; say what is still red before "
                 "the next run")
    return line


def refusal(tally: dict, command: "List[str]") -> "Optional[str]":
    """Why this run may not start, or None. The first line begins `CARD RUNS
    USED` or `STUCK TWICE ON THIS CARD`."""
    phone = is_phone_test(command)
    suite = suite_of(command)
    grant = ('the Lead Agent adds runs: python3 tools/suite_lock.py --grant %d --by lead '
             '--reason "<why>"' % GRANT_MOST)
    if tally["stuck"]["phone" if phone else "other"] >= 2:
        return ("STUCK TWICE ON THIS CARD: the queue has ended two %s on this card, so no more "
                "of them start.\nThe build stops here: report a fault in the tools and do not "
                "look for the cause in the card. If the hang is the card's own, %s."
                % ("phone tests" if phone else "runs of other kinds", grant))
    used = count_line(tally)
    if suite:
        if tally["red"].get(suite, 0) < 2:
            return None
        return ("CARD RUNS USED: the whole %s suite has been red twice past the limit, so the "
                "code is not final (%s).\nThe build stops here: ask the Lead Agent; %s."
                % (suite, used, grant))
    if tally["runs"] >= CARD_RUNS + tally["added"]:
        what = "this card's test runs are used up"
    elif phone and tally["phone"] >= CARD_PHONE_RUNS + tally["added"]:
        what = "this card's phone test runs are used up"
    else:
        return None
    return ("CARD RUNS USED: %s (%s).\nThe build stops here. Two ways on: %s; or, for finished "
            "code only, run the exact whole-suite command, which is never refused for the count."
            % (what, used, grant))


def one_line(text: str) -> str:
    """Typed words as one printable line: control characters dropped."""
    return " ".join("".join(c for c in text if c.isprintable() or c.isspace()).split())


def add_grant(folder: Path, card: str, runs: int, by: str, reason: str) -> bool:
    """One line in the grants file (0600). False when it could not be written or
    does not read back."""
    grant = {"v": 1, "at": round(time.time(), 1), "card": card, "runs": runs, "by": by,
             "reason": reason[:GRANT_REASON_MOST]}
    try:
        fd = os.open(str(folder / GRANT_NAME), os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.fchmod(fd, 0o600)
            line = (json.dumps(grant) + "\n").encode("utf-8")
            size = os.fstat(fd).st_size
            if size and os.pread(fd, 1, size - 1) != b"\n":
                line = b"\n" + line  # a half-written line must not swallow this one
            os.write(fd, line)
        finally:
            os.close(fd)
    except OSError:
        return False
    return grant in read_grants(folder, card)


def _cwd() -> str:
    try:
        return os.getcwd()
    except OSError:
        return ""


# --- the record ------------------------------------------------------------------


def record(lock: Path, row: dict, trim: bool = False) -> None:
    """One line per run or per waiter that left, never the command. `trim` is
    for a run holding a place. Appending and trimming happen under the turn
    lock, so two holders cannot lose a row; without it the row is appended and
    nothing is trimmed. The record is never why a run fails."""
    turnstile = _open_side(str(lock) + TURN)
    alone = False
    try:
        if turnstile is not None:
            deadline = time.monotonic() + RECORD_WAIT
            alone = _try_lock(turnstile)
            while not alone and time.monotonic() < deadline:
                time.sleep(0.05)
                alone = _try_lock(turnstile)
        path = lock.parent / RECORD_NAME
        fd = os.open(str(path), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, (json.dumps(row) + "\n").encode("utf-8"))
        finally:
            os.close(fd)
        if not (trim and alone):
            return
        lines = path.read_bytes().splitlines(True)
        if len(lines) > RECORD_TRIM_PAST:
            spare = path.with_name(RECORD_NAME + ".tmp")
            out = os.open(str(spare), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(out, "wb") as handle:
                handle.write(b"".join(lines[-RECORD_KEEP:]))
            os.replace(str(spare), str(path))
    except (OSError, ValueError, TypeError):
        pass
    finally:
        if turnstile is not None:
            os.close(turnstile)


def _row(label: str, at: float, wait_s: float, ended: str, code: int, held_s: float = 0.0,
         device: str = "", tries: int = 0, quiet_s: float = 0.0, peak_gb: float = 0.0,
         front: bool = False, build: str = "", command: "Tuple[str, ...]" = (),
         place: int = 1, room_s: float = 0.0, slowed_s: float = 0.0,
         calm: "Optional[Tuple[float, int]]" = None, load_most: float = 0.0) -> dict:
    row = {"v": 1, "at": round(at, 1), "label": label, "cwd": _cwd(),
           "wait_s": round(wait_s, 1), "held_s": round(held_s, 1), "device": device,
           "ended": ended, "tries": tries, "code": code,
           "quiet_s": round(quiet_s, 1), "peak_gb": peak_gb}
    if front:
        row["front"] = True
    if calm is not None:
        row["calm_s"], row["calm_most"] = calm  # what the merge held others back
    if round(slowed_s, 1) > 0:
        row["slowed_s"] = round(slowed_s, 1)
    if for_review():
        row["review"] = True
    if build:
        row["build"] = build  # an app build: `lane` or `line`
    # What kind of run it was, never the command itself.
    words = list(command)
    kind = kind_of(words)
    if kind:
        row["kind"] = kind
        if load_most:  # a test run's alone: what `flaky_list.py` reads
            row["load_most"] = round(load_most, 1)
    if place == 2:
        row["place"] = 2
    if round(room_s, 1) > 0:
        row["room_s"] = round(room_s, 1)
    suite = suite_of(words)
    if suite:
        row["suite"] = suite
    if words and is_phone_test(words):
        row["phone"] = True
    elif words and iphone_of(words):
        row["phone"] = False  # a build that names a phone is not a phone test
    if any(PICTURE_TOOL in word for word in words):
        row["pictures"] = True
    return row


# --- another Mac ----------------------------------------------------------------


def _elsewhere(command: "List[str]", label: str, args, path: Path, at: float):
    """A run on another Mac of the person's (`tools/other_mac.py`), or None: not
    one that may go, no machine is listed, or the module is missing or broken.
    Then nothing is printed and nothing differs (`docs/testing-machines.md`)."""
    if suite_of(command) != "host" and kind_of(command) not in ("panel", "phone") or not (path.parent / "test-machines.json").is_file():
        return None
    wrote, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec = importlib.util.spec_from_file_location(
            "dark_army_other_mac", Path(__file__).with_name("other_mac.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.go(sys.modules[__name__], command, label, args, path, at)
    except Exception:  # never the reason a run cannot happen
        return None
    finally:
        sys.dont_write_bytecode = wrote


def _ran_here(away, code: int, seconds: float) -> int:
    """The run's code. When only the few that failed on the other Mac ran here,
    it is what both runs together say; that unsaid, nothing is proved."""
    try:
        if away.instead:
            return away.settle(code)
        away.ran_here(code, seconds)
    except Exception:  # a line for the page, never why a run fails
        return EXIT_STUCK if getattr(away, "instead", None) else code
    return code


# --- the check before the line, and the short lane -----------------------------


def _run_check():
    """`tools/phone_run_check.py` from beside this file, or None: a missing or
    broken one means no check and no short lane."""
    try:
        path = Path(__file__).with_name("phone_run_check.py")
        spec = importlib.util.spec_from_file_location("phone_run_check", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except Exception:  # never the reason a run cannot happen
        return None


def why_not(command: "List[str]") -> "Optional[str]":
    try:
        return _run_check().why_not(command)
    except Exception:  # no check, or one that failed: the run goes ahead
        return None


def only_builds(command: "List[str]") -> bool:
    try:
        return bool(_run_check().only_builds(command))
    except Exception:  # unknown is not a build
        return False


def _card_folder(cwd: str) -> str:
    found = CARD_FOLDER.match(cwd)
    return found.group(1) if found else cwd


def overran(lock: Path) -> bool:
    """Whether this card folder's newest app build held past `SHORT_HELD`."""
    try:
        lines = (lock.parent / RECORD_NAME).read_bytes().splitlines()
        mine = _card_folder(os.getcwd())
    except OSError:
        return False
    for line in reversed(lines):
        try:
            row = json.loads(line)
            if "build" in row and _card_folder(row["cwd"]) == mine:
                return float(row["held_s"]) > SHORT_HELD
        except (ValueError, KeyError, TypeError):
            continue
    return False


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


def run_folder(command: "List[str]"):
    """This run's own temporary folder (`tools/run_tmp.py`), or None: an outer
    run already made one, the module is not there, or it could not be made."""
    if not RUN_TMP.is_file():
        return None
    spec = importlib.util.spec_from_file_location("dark_army_run_tmp", str(RUN_TMP))
    module = importlib.util.module_from_spec(spec)
    wrote = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = wrote
    if module.inherited():
        return None
    folder = module.make()
    if folder is not None and any(w in word for word in command for w in SWIFT_WORDS):
        folder.link_swift_locks(_cwd())
    return folder


def run_child(argv: List[str], holder_pid: Optional[int], limits=None,
              started: float = 0.0, label: str = "", folder=None,
              lock: "Optional[Path]" = None):
    """(exit code, why it was ended or None, the watch or None, was it
    signalled). Without `limits` the child is only waited for. With a `folder`
    the child gets it as its temporary folder and holds its helper's pipe."""
    env = dict(os.environ)
    if holder_pid is not None:
        env[HELD_ENV] = str(holder_pid)
    pipes = ()
    if folder is not None:
        env.update(folder.env())
        pipes = (folder.fd,)
    try:
        proc = subprocess.Popen(child_argv(argv), env=env, pass_fds=pipes)
    except OSError as err:
        print("suite lock: cannot run %s: %s" % (argv[0], err.strerror or err), file=sys.stderr)
        return 127, None, None, False
    previous = {}
    signalled = []

    def forward(signum, _frame):
        signalled.append(signum)
        try:
            proc.send_signal(signum)
        except OSError:
            pass

    for name in LEAVE_SIGNALS:
        signum = getattr(signal, name)
        previous[signum] = signal.signal(signum, forward)
    watch, reason = None, None
    try:
        if limits is None:
            code = proc.wait()
        else:
            watch = Watch(proc.pid, *limits, started=started, born=time.monotonic())
            code, reason = watch_run(proc, watch, label, lock)
            watch.note_load()
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)
    return (128 - code if code < 0 else code), reason, watch, bool(signalled)


def say_proved_nothing() -> None:
    print("suite lock: this run proved nothing — not a pass and not a failure; "
          "start it again once", file=sys.stderr, flush=True)


def run_limit_for(command: "List[str]") -> float:
    if any(tool in word for word in command for tool in LONG_TOOLS):
        return LONG_RUN_LIMIT
    if any(PICTURE_TOOL in word for word in command):
        return PICTURE_RUN_LIMIT
    return PYTEST_RUN_LIMIT if any("pytest" in word for word in command) else RUN_LIMIT


def take_turn(command: "List[str]", holder_pid: Optional[int], label: str, args,
              path: Path, at: float, waited: float, locked: bool, build: str = "",
              folder=None, place: int = 1, room_s: float = 0.0,
              line: "Optional[dict]" = None, asked: "Optional[List[str]]" = None) -> int:
    """Run the command under its turn: watched, tried once more when a phone
    test is stuck, and written down. A merge check also holds other cards back
    while it goes."""
    hold = None
    if args.front:
        try:
            quiet = _quiet()
            if quiet is not None:
                hold = quiet.start(path, _cwd())
        except Exception as err:
            print("quiet Mac: cannot hold others back (%s)" % err, file=sys.stderr, flush=True)
    try:
        run_limit = run_limit_for(command) if args.run_limit is None else args.run_limit
        limits = (max(0.0, args.idle_limit), max(0.0, run_limit), max(0.0, args.memory_limit))
        began = time.monotonic()
        #: `began` moved on by the time this run was slowed: what limits count.
        started = began
        device = iphone_of(command)
        tries, quiet_s, peak, slowed = 0, 0.0, 0.0, 0.0
        busiest = 0.0
        while True:
            tries += 1
            code, reason, watch, signalled = run_child(command, holder_pid, limits, started,
                                                       label, folder, path)
            if watch is not None:
                quiet_s, peak = max(quiet_s, watch.quiet_s), max(peak, watch.peak_gb)
                slowed += watch.paused_s
                started += watch.paused_s
                busiest = max(busiest, watch.load_most)
            out_of_time = limits[1] and time.monotonic() - started >= limits[1]
            if reason != "stuck" or tries > 1 or signalled or out_of_time:
                break
            other = another_iphone(device) if device and retryable(command) else None
            if other is None:
                break
            print("suite lock: trying once more on %s instead of %s" % (other, device),
                  file=sys.stderr, flush=True)
            command, device = renamed(command, device, other), other
        if reason is not None:
            say_proved_nothing()
            code = EXIT_STUCK
        # Switched off, the row says nothing: the report counts it without.
        calm = (hold.figures() if hold is not None and _quiet().switched_on(path)
                else None)
        row = _row(label, at, waited, reason or "own", code, time.monotonic() - began,
                   device, tries, quiet_s, peak, args.front, build, asked or command, place,
                   room_s, slowed, calm, busiest)
        record(path, dict(row, **(line or {})), trim=locked)
        return code
    finally:
        if hold is not None:
            hold.stop()
            _undo_left(path)


def admitted(path: Path, command: "List[str]", label: str, at: float, waited: float,
             announce: bool) -> bool:
    """Ask the card's allowance. A refusal is printed and written down; with
    `announce` an admitted run says the count. No card folder: always admitted."""
    card = card_of(_cwd())
    if not card:
        return True
    tally = card_tally(path.parent, card)
    if for_review():
        # Only the stuck rule and two reds in a row still stop a review.
        tally.update(runs=0, phone=0)
        announce = False
    why = refusal(tally, command)
    if why is None:
        if announce:
            print(count_line(tally, True, is_phone_test(command)), file=sys.stderr, flush=True)
        return True
    print(why, file=sys.stderr, flush=True)
    record(path, _row(label, at, waited, "refused", EXIT_REFUSED, command=command))
    return False


def grant_runs(parser: argparse.ArgumentParser, args) -> int:
    card = card_of(_cwd())
    if args.command:
        parser.error("--grant takes no command")
    if not card:
        parser.error("--grant is run in the card's own folder")
    if not 1 <= args.grant <= GRANT_MOST:
        parser.error("--grant takes 1 to %d runs" % GRANT_MOST)
    if args.by is None:
        parser.error("--grant needs --by %s" % " or ".join(GRANT_BY))
    reason = one_line(args.reason or "")
    if not reason:
        parser.error("--grant needs a --reason")
    folder = lock_path().parent
    if not add_grant(folder, card, args.grant, args.by, reason):
        print("suite lock: the grant could not be written", file=sys.stderr)
        return 1
    print(count_line(card_tally(folder, card)))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="suite_lock.py",
        description="Run a big test run in the Mac's test line, two at most.",
        usage="suite_lock.py [--timeout SECONDS] [--label NAME] -- COMMAND [ARG ...]")
    try:
        default_timeout = float(os.environ.get(TIMEOUT_ENV, DEFAULT_TIMEOUT))
    except ValueError:
        default_timeout = DEFAULT_TIMEOUT
    parser.add_argument("--timeout", type=float, default=default_timeout,
                        help="seconds to wait for another suite (default 3600)")
    parser.add_argument("--label", default=None, help="name written on the holder line")
    parser.add_argument("--watch-only", action="store_true",
                        help="do not queue a pytest run: only end it when it is stuck")
    parser.add_argument("--front", action="store_true",
                        help="stand at the front of the line: for the merge check only")
    parser.add_argument("--idle-limit", type=float, default=IDLE_LIMIT,
                        help="end a run with no processor work for this long (0: off)")
    parser.add_argument("--run-limit", type=float, default=None,
                        help="end a run after this long (default 1200, pytest and the "
                             "look pictures 1800, a phone release build 3000; 0: off)")
    parser.add_argument("--memory-limit", type=float, default=MEMORY_LIMIT,
                        help="end a run when one program holds this many GB (0: off)")
    parser.add_argument("--grant", type=int, default=None,
                        help="add this many runs (1 to 5) to the card whose folder this is")
    parser.add_argument("--by", choices=GRANT_BY, default=None, help="who adds them")
    parser.add_argument("--reason", default=None, help="why, written beside the grant")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    if args.grant is not None:
        return grant_runs(parser, args)
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("no command after --")
    label = args.label or os.path.basename(command[0])

    if _already_held():
        return run_child(command, None)[0]

    if args.watch_only:
        # Only pytest: this must never carry a phone or app run past the line.
        if os.path.basename(command[0]) != "pytest":
            parser.error("--watch-only is for pytest runs only")
        # No time or memory limit: a slow run that still works is left alone.
        code, reason = run_child(command, None, (max(0.0, args.idle_limit), 0.0, 0.0),
                                 time.monotonic(), label, None, lock_path())[:2]
        if reason is None:
            return code
        say_proved_nothing()
        return EXIT_STUCK

    path = lock_path()
    _undo_left(path)
    at = time.time()
    # The merge check writes its own command, so it is never read.
    phone = not args.front and any("xcodebuild" in word for word in command)
    why = why_not(command) if phone else None
    if why is not None:
        print("suite lock: not queued: %s; nothing ran — not a test failure" % why.rstrip("."),
              file=sys.stderr, flush=True)
        record(path, _row(label, at, 0.0, "refused", EXIT_REFUSED))
        return EXIT_REFUSED
    # The card's allowance. The merge check's `--front` is never asked; nor is a
    # re-entrant run, which left above.
    if not args.front and not admitted(path, command, label, at, 0.0, False):
        return EXIT_REFUSED
    away = None if args.front else _elsewhere(command, label, args, path, at)
    asked = command  # what the card's allowance, its place and its row go by
    SAYS["use"] = use_of(command)
    few = {}
    if away is not None and away.code is not None:
        return away.code
    if away is not None and getattr(away, "instead", None):
        command, few = away.instead, {"few": True}  # no whole suite was timed here
    build, short = "", False
    if phone and only_builds(command):
        short = not overran(path)
        build = "lane" if short else "line"
    fd, writable = open_lock(path)
    if fd is None:
        if not args.front and not admitted(path, asked, label, at, 0.0, True):
            return EXIT_REFUSED
        folder = run_folder(command)
        try:
            code = take_turn(command, None, label, args, path, at, 0.0, False, build, folder,
                             line=few, asked=asked)
            return _ran_here(away, code, 0.0) if few else code
        finally:
            if folder is not None:
                folder.remove()
    folder = None
    mine = None
    try:
        joined = time.monotonic()
        key, back = "", None
        if not (args.front or short):
            key = place_key(asked, _cwd())
            back = kept_place(path, key, time.time())
            if back is None and away is not None and away.tried:
                back = int(at * 1e9)  # it stands where it would have stood
        mark: dict = {}

        def line() -> dict:
            """What an ordinary run that joined the line writes on its row."""
            if not (key and mark):
                return dict(few)
            found = {**few, "key": key, "joined": mark["joined"]}
            if away is not None:
                found["elsewhere_why"] = away.why
            if back is not None:
                found["kept"] = True
            return found

        try:
            mine = acquire(fd, path, args.timeout, label, args.front, short,
                           kind_of(command), writable, back, mark)
        except _Left:
            gone = time.monotonic() - joined
            print("suite lock: left the line after %s; nothing ran — not a test failure"
                  % _span(gone), file=sys.stderr, flush=True)
            if not args.front:
                first = mark.get("joined") or int((time.time() - gone) * 1e9)
                print(next_step(first, time.time()), file=sys.stderr, flush=True)
            record(path, dict(_row(label, at, gone, "left", EXIT_TIMEOUT, front=args.front),
                              **line()))
            return EXIT_TIMEOUT
        if mine is None:
            record(path, dict(_row(label, at, time.monotonic() - joined, "gave_up",
                                   EXIT_TIMEOUT, front=args.front, command=command),
                              **line()))
            return EXIT_TIMEOUT
        waited = mine.waited
        # A front run always says when its turn began: the merge check times
        # its wait and its tests apart from that line.
        if waited >= 1.0 or args.front:
            print("suite lock: acquired (%s) after %s" % (label, _span(waited)),
                  file=sys.stderr, flush=True)
        # Asked again: other runs of this card may have ended while it waited.
        if not args.front and not admitted(path, asked, label, at, waited, True):
            return EXIT_REFUSED
        folder = run_folder(command)
        began = time.monotonic()
        said = line()
        if mine.also is not None:
            said["no_turn"] = True  # it passed a held turn lock and ran alone
        code = take_turn(command, os.getpid(), label, args, path, at, waited, True, build,
                         folder, mine.place, mine.room_s, said, asked)
        if away is not None:
            code = _ran_here(away, code, time.monotonic() - began)
        return code
    finally:
        # The places first: the next run does not wait for the clearing.
        if mine is not None:
            if mine.also is not None:
                os.close(mine.also)
            if mine.fd != fd:
                os.close(mine.fd)
        os.close(fd)
        if folder is not None:
            folder.remove()


if __name__ == "__main__":
    sys.exit(main())
