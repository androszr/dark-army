#!/usr/bin/env python3
"""suite_lock.py: one whole test run at a time on this Mac.

    python3 tools/suite_lock.py [--timeout SECONDS] [--label NAME] [--front]
        [--idle-limit S] [--run-limit S] [--memory-limit GB] -- <command...>

Takes an exclusive ``fcntl.flock`` on ``~/.dark-army/heavy-suite.lock``
(``$DARK_ARMY_SUITE_LOCK`` overrides it), writes a holder line, runs the
command and exits with its code. A second run waits, says which run it is
waiting for and since when and how many are ahead, and starts in its turn:
first come, first served, by a ticket in ``<lock>.queue/``. The kernel lock
decides who runs; a ticket only decides who may ask for it. The kernel
releases a flock when its holder dies, so a killed run never strands the queue.

``--front`` is the merge check's alone (``tools/landing_check.py``): its ticket
goes first, except that straight after another front run it stands behind the
ordinary waiter that joined first. The place is only a file name, so a copy of
this tool that knows nothing of it honours it too
(``docs/card-worktrees.md``, *Review and merge*).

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

Exit 75 means the wait ran out (default 3600 s) or the waiter was told to
leave: nothing ran. Exit 77 means the command was not queued: nothing ran.
Exit 76 means the run was ended: not a pass and not a
failure. Neither is a test failure. A lock that cannot be opened at all runs
the command unlocked.

Stdlib only and Python 3.9-compatible: it runs under whatever ``python3`` the
agent's shell has. The contract is ``docs/machine-load.md``, *One suite at a
time*.
"""

from __future__ import annotations

import argparse
import collections
import ctypes
import fcntl
import importlib.util
import json
import os
import plistlib
import re
import signal
import struct
import subprocess
import sys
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
NEXT_STEP = ("suite lock: run the same command once more; if that wait runs out too, stop and "
             "report it. No retry loop: a call moved to the background keeps its place")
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

CHECK_EVERY = 10.0
IDLE_LIMIT = 300.0
IDLE_CPU = 1.0
RUN_LIMIT = 900.0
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
#: An app's own program on a simulator. A widget (`PlugIns/…appex/`) is not one.
SIMULATOR_APP = re.compile(
    r"(?P<phone>.*/CoreSimulator/Devices/(?P<udid>[^/]+))"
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


def write_holder(fd: int, label: str, front: bool = False, short: bool = False) -> None:
    info = {"pid": os.getpid(), "label": label,
            "since": int(time.time()), "cwd": os.getcwd()}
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


class _Left(Exception):
    """A waiter was told to stop waiting."""


class Ticket:
    """One waiter's place: a file it holds an exclusive flock on for as long
    as it waits. It is made under a dot name and renamed once locked, so
    nobody ever sees a live ticket unlocked. A front or short ticket's name
    moves with the last run's kind (`target`); its `stamp` never changes."""

    def __init__(self, folder: Path, front: bool = False, short: bool = False) -> None:
        self.folder = folder
        self.front = front
        self.short = short and not front
        self.stamp = "%020d-%d" % (time.time_ns(), os.getpid())
        first = FRONT_FIRST if front else SHORT_FIRST if self.short else ""
        self.name = first + self.stamp
        self.fd: Optional[int] = None

    def write(self) -> None:
        hidden = self.folder / ("." + self.name)
        fd = os.open(str(hidden), os.O_RDWR | os.O_CREAT, 0o600)  # not inherited
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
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

    def target(self, lock_fd: int) -> str:
        """Where a front ticket stands: first, unless the last run to hold the
        lock was a front run and an ordinary waiter is there, when it stands
        right behind the one that joined first. A short ticket does the same,
        after a front run or a short one."""
        last = holder(lock_fd)
        behind = last.get("front") is True or (self.short and last.get("short") is True)
        if behind:
            for name in self._names():
                if ORDINARY_TICKET.match(name) and self._live(name):
                    return name + (FRONT_MARK if self.front else SHORT_MARK) + self.stamp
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
        """Live waiters before this one: the names that sort lower. Between two
        front tickets, or two short ones, the one that joined first goes first,
        wherever each stands, so a place not yet moved can never hold both.
        A short ticket also waits for every live front one: a front waiter that
        has not yet moved from behind a run now over sorts after it."""
        count = 0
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
                count += 1
        return count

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
              short: bool = False) -> "Optional[Ticket]":
    folder = Path(str(path) + ".queue")
    try:
        folder.mkdir(mode=0o700, exist_ok=True)
        ticket = Ticket(folder, front, short)
        if (ticket.front or ticket.short) and lock_fd is not None:
            ticket.name = ticket.target(lock_fd)
        ticket.write()
    except OSError as err:
        print("suite lock: no queue folder (%s); taking turns as before"
              % (err.strerror or err), file=sys.stderr, flush=True)
        return None
    return ticket


def acquire(fd: int, path: Path, timeout: float, label: str,
            front: bool = False, short: bool = False) -> "Optional[float]":
    """Wait for this run's turn. Returns the seconds waited, or None on
    timeout; raises `_Left` when a signal tells the waiter to go."""
    started = time.monotonic()
    deadline = started + timeout
    announced: Optional[float] = None
    ticket: Optional[Ticket] = None

    def leave(_signum, _frame):
        raise _Left()

    previous = {}
    try:
        for name in LEAVE_SIGNALS:
            signum = getattr(signal, name)
            if signal.getsignal(signum) == signal.SIG_IGN:
                continue  # started under `nohup`: it keeps its place
            previous[signum] = signal.signal(signum, leave)
        ticket = join_line(path, front, fd, short)
        while True:
            ahead = 0
            if ticket is not None:
                ticket.touch()
                ticket.place(fd)
                ahead = ticket.ahead()
            if ahead == 0:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    pass
                else:
                    if ticket is not None and (ticket.front or ticket.short):
                        # A short run may have ended between the look and the
                        # lock: the holder line is now the one that counts.
                        ticket.place(fd)
                        ahead = ticket.ahead()
                    if ahead == 0:
                        return time.monotonic() - started
                    fcntl.flock(fd, fcntl.LOCK_UN)
            now = time.monotonic()
            if announced is None or now - announced >= REPEAT_EVERY:
                line = _waiting_line(fd, path, announced is not None)
                if ticket is not None:
                    head, _, tail = line.rpartition(" — ")
                    line = "%s, %d ahead of you — %s" % (head, ahead, tail)
                print(line, file=sys.stderr, flush=True)
                announced = now
            if now >= deadline:
                info = holder(fd)
                print("suite lock: gave up after %s waiting for pid %s (%s); nothing ran — "
                      "not a test failure" % (_span(now - started), info.get("pid", "unknown"),
                                              info.get("label", "unknown")),
                      file=sys.stderr, flush=True)
                print(NEXT_STEP, file=sys.stderr, flush=True)
                return None
            time.sleep(1.0)
    finally:
        if ticket is not None:
            ticket.remove()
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
        if not names:
            return False
        name = self._phone_name(folder)
        return name is None or name in names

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

    def members(self, table: Table, root_alive: bool = True) -> "Dict[int, str]":
        children: Dict[int, List[int]] = {}
        for pid, row in table.items():
            children.setdefault(row[0], []).append(pid)
        todo = [pid for pid, start in self.known.items()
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
              label: str = "") -> "Tuple[int, Optional[str]]":
    """Wait for the child, looking every `CHECK_EVERY` seconds (sooner under a
    short limit). Returns (its return code, why it was ended or None)."""
    limits = [v for v in (watch.idle_limit, watch.run_limit) if v]
    every = min([CHECK_EVERY] + [max(0.2, v / 4.0) for v in limits])
    while True:
        try:
            return proc.wait(timeout=every), None
        except subprocess.TimeoutExpired:
            pass
        reason = watch.look(read_ps(), time.monotonic())
        # A child that ended by itself keeps its own code.
        if reason is None or proc.poll() is not None:
            continue
        print("suite lock: ended a stuck run (%s, pid %d) after %s: %s — not a test failure"
              % (label, proc.pid, _span(time.monotonic() - watch.started), watch.why(reason)),
              file=sys.stderr, flush=True)
        end_run(proc, watch)
        return proc.returncode, reason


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


# --- the record ------------------------------------------------------------------


def record(lock: Path, row: dict, trim: bool = False) -> None:
    """One line per run or per waiter that left, never the command. `trim` is
    for the run holding the lock. The record is never why a run fails."""
    try:
        path = lock.parent / RECORD_NAME
        fd = os.open(str(path), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, (json.dumps(row) + "\n").encode("utf-8"))
        finally:
            os.close(fd)
        if not trim:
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


def _row(label: str, at: float, wait_s: float, ended: str, code: int, held_s: float = 0.0,
         device: str = "", tries: int = 0, quiet_s: float = 0.0, peak_gb: float = 0.0,
         front: bool = False, build: str = "") -> dict:
    try:
        cwd = os.getcwd()
    except OSError:
        cwd = ""
    row = {"v": 1, "at": round(at, 1), "label": label, "cwd": cwd,
           "wait_s": round(wait_s, 1), "held_s": round(held_s, 1), "device": device,
           "ended": ended, "tries": tries, "code": code,
           "quiet_s": round(quiet_s, 1), "peak_gb": peak_gb}
    if front:
        row["front"] = True
    if build:
        row["build"] = build  # an app build: `lane` or `line`
    return row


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


def run_child(argv: List[str], holder_pid: Optional[int], limits=None,
              started: float = 0.0, label: str = ""):
    """(exit code, why it was ended or None, the watch or None, was it
    signalled). Without `limits` the child is only waited for."""
    env = dict(os.environ)
    if holder_pid is not None:
        env[HELD_ENV] = str(holder_pid)
    try:
        proc = subprocess.Popen(child_argv(argv), env=env)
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
            code, reason = watch_run(proc, watch, label)
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)
    return (128 - code if code < 0 else code), reason, watch, bool(signalled)


def run_limit_for(command: "List[str]") -> float:
    if any(tool in word for word in command for tool in LONG_TOOLS):
        return LONG_RUN_LIMIT
    if any(PICTURE_TOOL in word for word in command):
        return PICTURE_RUN_LIMIT
    return PYTEST_RUN_LIMIT if any("pytest" in word for word in command) else RUN_LIMIT


def take_turn(command: "List[str]", holder_pid: Optional[int], label: str, args,
              path: Path, at: float, waited: float, locked: bool, build: str = "") -> int:
    """Run the command under its turn: watched, tried once more when a phone
    test is stuck, and written down."""
    run_limit = run_limit_for(command) if args.run_limit is None else args.run_limit
    limits = (max(0.0, args.idle_limit), max(0.0, run_limit), max(0.0, args.memory_limit))
    started = time.monotonic()
    device = iphone_of(command)
    tries, quiet, peak = 0, 0.0, 0.0
    while True:
        tries += 1
        code, reason, watch, signalled = run_child(command, holder_pid, limits, started, label)
        if watch is not None:
            quiet, peak = max(quiet, watch.quiet_s), max(peak, watch.peak_gb)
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
        print("suite lock: this run proved nothing — not a pass and not a failure; "
              "start it again once", file=sys.stderr, flush=True)
        code = EXIT_STUCK
    record(path, _row(label, at, waited, reason or "own", code, time.monotonic() - started,
                      device, tries, quiet, peak, args.front, build), trim=locked)
    return code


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
                        help="seconds to wait for another suite (default 3600)")
    parser.add_argument("--label", default=None, help="name written on the holder line")
    parser.add_argument("--front", action="store_true",
                        help="stand at the front of the line: for the merge check only")
    parser.add_argument("--idle-limit", type=float, default=IDLE_LIMIT,
                        help="end a run with no processor work for this long (0: off)")
    parser.add_argument("--run-limit", type=float, default=None,
                        help="end a run after this long (default 900, pytest and the "
                             "look pictures 1800, a phone release build 3000; 0: off)")
    parser.add_argument("--memory-limit", type=float, default=MEMORY_LIMIT,
                        help="end a run when one program holds this many GB (0: off)")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("no command after --")
    label = args.label or os.path.basename(command[0])

    if _already_held():
        return run_child(command, None)[0]

    path = lock_path()
    at = time.time()
    # The merge check writes its own command, so it is never read.
    phone = not args.front and any("xcodebuild" in word for word in command)
    why = why_not(command) if phone else None
    if why is not None:
        print("suite lock: not queued: %s; nothing ran — not a test failure" % why.rstrip("."),
              file=sys.stderr, flush=True)
        record(path, _row(label, at, 0.0, "refused", EXIT_REFUSED))
        return EXIT_REFUSED
    build, short = "", False
    if phone and only_builds(command):
        short = not overran(path)
        build = "lane" if short else "line"
    fd, writable = open_lock(path)
    if fd is None:
        return take_turn(command, None, label, args, path, at, 0.0, False, build)
    try:
        joined = time.monotonic()
        try:
            waited = acquire(fd, path, args.timeout, label, args.front, short)
        except _Left:
            gone = time.monotonic() - joined
            print("suite lock: left the line after %s; nothing ran — not a test failure"
                  % _span(gone), file=sys.stderr, flush=True)
            print(NEXT_STEP, file=sys.stderr, flush=True)
            record(path, _row(label, at, gone, "left", EXIT_TIMEOUT, front=args.front))
            return EXIT_TIMEOUT
        if waited is None:
            record(path, _row(label, at, time.monotonic() - joined, "gave_up",
                              EXIT_TIMEOUT, front=args.front))
            return EXIT_TIMEOUT
        # A front run always says when its turn began: the merge check times
        # its wait and its tests apart from that line.
        if waited >= 1.0 or args.front:
            print("suite lock: acquired (%s) after %s" % (label, _span(waited)),
                  file=sys.stderr, flush=True)
        if writable:
            write_holder(fd, label, args.front, short)
        return take_turn(command, os.getpid(), label, args, path, at, waited, True, build)
    finally:
        os.close(fd)


if __name__ == "__main__":
    sys.exit(main())
