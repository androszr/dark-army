#!/usr/bin/env python3
"""quiet_mac.py: running cards step back while a merge is tested.

While a merge check's run (the front run of ``suite_lock.py``) holds a place in
the test line, a small helper process puts the commands running cards started, in every
project, into the Mac's background policy
(``setpriority(PRIO_DARWIN_PROCESS, pid, PRIO_DARWIN_BG)``), and takes them out
again when the check ends. Nothing is stopped or failed. The merge check, the
merging card's own folder, assistants, the person's apps and Dark Army are left
alone (:func:`pick`). So are the check plays that already hold themselves back
while a merge is tested, a closed list (:data:`SELF_LIMITED`), each with
everything below it (:func:`play_trees`); one born below a slowed shell is given
full speed back at the next look.

The hold always ends: the helper waits on a pipe (a byte from the run, or end of
file when the run is killed) and the next run of the tool undoes what a killed
helper left (:func:`undo_left`). The record beside the lock, ``<lock>.slowed``,
is what was slowed; ``<lock>.quiet`` is held by the one helper at work.

With ``$DARK_ARMY_SUITE_LOCK`` set (tests) only programs working below that
file's folder are ever touched.

Stdlib only and Python 3.9-compatible, like ``suite_lock.py``. The contract is
``docs/machine-load.md``, *A quiet Mac while a merge is tested*.
"""

from __future__ import annotations

import ctypes
import fcntl
import importlib.util
import json
import math
import os
import re
import select
import signal
import struct
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, Optional

HOLD = "--hold"
#: Seconds between two looks. A test may shorten it (`DARK_ARMY_QUIET_LOOK`),
#: read only beside `DARK_ARMY_SUITE_LOCK`.
LOOK = 5.0
LOOK_ENV = "DARK_ARMY_QUIET_LOOK"
LOCK_ENV = "DARK_ARMY_SUITE_LOCK"
#: Seconds of slowing in one stretch, then `REST` of full speed. A gap of
#: `REST` with nothing slowed starts a new stretch.
HOLD_MOST = 2700.0
REST = 600.0
#: The preference beside the lock that turns it all off, only when `false`.
SWITCH = "quiet_merges"
RECORD = ".slowed"
HELPER_LOCK = ".quiet"
PASSES = 5

PRIO_DARWIN_PROCESS = 4
PRIO_DARWIN_BG = 0x1000
CTL_KERN = 1
KERN_PROCARGS2 = 49
ARGS_MOST = 1 << 20
PROC_PIDVNODEPATHINFO = 9
VNODE_PATHS = 2352
CWD_AT = 152

ASSISTANTS = ("claude", "codex", "grok")
SHELLS = ("sh", "bash", "zsh", "dash", "fish")
CARD_DIR = "/.worktrees/"
CARD_FOLDER = re.compile(r"^(.*/\.worktrees/[^/]+)")
CARD_ID = re.compile(r"/\.worktrees/card-([0-9a-f]{8})(?:/|$)")
#: The scripts whose runs keep full speed, by whole path. Only a command that
#: takes one of the places it halves itself while a merge is tested may be on it,
#: so the two `look` checks are named: a new one is slowed until it is added.
SELF_LIMITED = re.compile(
    r".*/model-trains/\.worktrees/[^/]+/scripts/(?:(?P<play>play/run)|look/(?:speed|same))\.mjs")


# -- what the kernel is asked ----------------------------------------------------


def folder_of(pid: int) -> "Optional[str]":
    """A program's working folder, or None when it cannot be read."""
    try:
        lib = ctypes.CDLL("/usr/lib/libproc.dylib")
        buf = ctypes.create_string_buffer(VNODE_PATHS)
        if lib.proc_pidinfo(ctypes.c_int(pid), ctypes.c_int(PROC_PIDVNODEPATHINFO),
                            ctypes.c_uint64(0), buf, ctypes.c_int(VNODE_PATHS)) != VNODE_PATHS:
            return None
        path = buf.raw[CWD_AT:CWD_AT + 1024].split(b"\0", 1)[0]
        return path.decode("utf-8", "replace") or None
    except (OSError, AttributeError, ValueError, struct.error, ctypes.ArgumentError):
        return None


def argv_of(pid: int) -> "Optional[list]":
    """A program's exact words from the kernel's own list, or None when they
    cannot be read."""
    try:
        lib = ctypes.CDLL("/usr/lib/libSystem.dylib")
        name = (ctypes.c_int * 3)(CTL_KERN, KERN_PROCARGS2, pid)
        buf = ctypes.create_string_buffer(ARGS_MOST)
        size = ctypes.c_size_t(ARGS_MOST)
        if lib.sysctl(name, ctypes.c_uint(3), buf, ctypes.byref(size), None,
                      ctypes.c_size_t(0)) != 0:
            return None
        data = ctypes.string_at(buf, size.value)
        # The count, the program's path, NULs to the next word, then the words.
        count = struct.unpack_from("=i", data)[0]
        rest = data[4:]
        rest = rest[rest.index(b"\0"):].lstrip(b"\0")
        words = rest.split(b"\0", count)
        if count < 1 or len(words) <= count:
            return None
        return [word.decode("utf-8", "replace") for word in words[:count]]
    except (OSError, AttributeError, ValueError, struct.error, ctypes.ArgumentError):
        return None


def _set_priority(pid: int, priority: int) -> None:
    if pid <= 1:
        return  # 0 would mean this process
    try:
        lib = ctypes.CDLL("/usr/lib/libSystem.dylib")
        lib.setpriority(ctypes.c_int(PRIO_DARWIN_PROCESS), ctypes.c_uint(pid),
                        ctypes.c_int(priority))
    except (OSError, AttributeError, ValueError, ctypes.ArgumentError):
        pass  # a refusal is ignored: nothing here is worth failing for


def slow(pid: int, start: str, birth) -> None:
    """Put one program in the background policy, only while it is still the one
    the look saw."""
    born = birth(pid)
    if born is not None and born[1] == start:
        _set_priority(pid, PRIO_DARWIN_BG)


def restore(pid: int) -> None:
    """Take a program out of the policy. Harmless on one never slowed, and one
    that chose the policy itself keeps it."""
    _set_priority(pid, 0)


# -- the record ------------------------------------------------------------------


def _number(value) -> float:
    try:
        out = float(value or 0)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    return out if math.isfinite(out) else 0.0


def read_record(lock: Path) -> dict:
    """The record, `{}` for a missing or broken one."""
    try:
        data = json.loads(Path(str(lock) + RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_record(lock: Path, data: dict) -> None:
    """Replaced whole, 0600."""
    path = str(lock) + RECORD
    spare = "%s.%d.tmp" % (path, os.getpid())
    try:
        fd = os.open(spare, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as handle:
            handle.write(json.dumps(data) + "\n")
        os.replace(spare, path)
    except OSError:
        pass


def slowed_of(record: dict) -> "Dict[int, str]":
    """pid -> start time of what the record says is slowed."""
    out: Dict[int, str] = {}
    entries = record.get("slowed")
    for entry in entries if isinstance(entries, list) else []:
        if (isinstance(entry, list) and len(entry) == 2 and type(entry[0]) is int
                and entry[0] > 1 and isinstance(entry[1], str)):
            out[entry[0]] = entry[1]
    return out


def switched_on(lock: Path) -> bool:
    """Only `"quiet_merges": false` in `preferences.json` beside the lock is off."""
    try:
        data = json.loads((lock.parent / "preferences.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True
    return not (isinstance(data, dict) and data.get(SWITCH) is False)


def phase(record: dict, now: float) -> dict:
    """The stretch of slowing at `now`: `resting`, `slowed_s`, `since`,
    `ended`, `rest_until`."""
    slowed_s = max(0.0, _number(record.get("slowed_s")))
    since = _number(record.get("since"))
    ended = min(_number(record.get("ended")), now)  # a clock set back
    rest_until = min(_number(record.get("rest_until")), now + REST)
    if rest_until > now:
        return {"resting": True, "slowed_s": slowed_s, "since": since, "ended": ended,
                "rest_until": rest_until}
    if rest_until > 0 or (ended and now - ended >= REST):
        slowed_s, since, ended, rest_until = 0.0, 0.0, 0.0, 0.0
    resting = slowed_s >= HOLD_MOST
    if resting:
        rest_until = now + REST
    return {"resting": resting, "slowed_s": slowed_s, "since": since, "ended": ended,
            "rest_until": rest_until}


def resting(lock: Path, now: float) -> bool:
    return phase(read_record(lock), now)["resting"]


# -- what to slow ----------------------------------------------------------------


def _name(program: str) -> str:
    return os.path.basename(program).lstrip("-")


def _under(folder: "Optional[str]", root: str) -> bool:
    return bool(folder) and (folder == root or folder.startswith(root.rstrip("/") + "/"))


def _children(table) -> "Dict[int, list]":
    children: Dict[int, list] = {}
    for pid, row in table.items():
        children.setdefault(row[0], []).append(pid)
    return children


def _below(pid: int, children: "Dict[int, list]") -> set:
    """`pid` and everything below it."""
    found, todo = set(), [pid]
    while todo:
        one = todo.pop()
        if one not in found:
            found.add(one)
            todo.extend(children.get(one, []))
    return found


def _titled(line: str) -> bool:
    """A name `node` wrote over itself (`process.title`): one line of words."""
    return line.startswith("node ")


def self_limited(argv: "Optional[list]", folder: "Optional[str]") -> bool:
    """Whether these words run a script of :data:`SELF_LIMITED`: `node` and, as
    the second word, the script. Every doubt is a no.

    A title is read from the first word alone, split on spaces: what the kernel
    gives after it is leftovers, empty words or the environment. A title cut
    short, or a script path with a space in it, matches nothing."""
    if argv and _titled(argv[0]):
        argv = argv[0].split()
    if not argv or len(argv) < 2 or _name(argv[0]) != "node":
        return False
    script = argv[1]
    if script.startswith("-"):
        return False
    if not os.path.isabs(script):
        if not folder:
            return False
        script = os.path.join(folder, script)
    found = SELF_LIMITED.fullmatch(os.path.normpath(script))
    if not found:
        return False
    # `run.mjs start` opens a hand-driven session, which takes no place.
    return not (found.group("play") and argv[2:3] == ["start"])


def play_trees(table, folder_of, argv_of, known: "Dict[int, str]") -> "Dict[int, str]":
    """pid -> start time of the programs that keep full speed: each play in a
    card folder, each one of `known` that is still the same (a helper whose
    parent has gone), and everything below them. Pure. Never kept by pid alone:
    a shell becomes the play under the same pid and start time."""
    roots = [pid for pid, start in known.items() if pid in table and table[pid][1] == start]
    for pid, row in table.items():
        if _titled(row[3]) or _name(row[3]) == "node":
            folder = folder_of(pid)
            if CARD_DIR in (folder or "") and self_limited(argv_of(pid), folder):
                roots.append(pid)
    children = _children(table)
    found: set = set()
    for pid in roots:
        found |= _below(pid, children)
    return {pid: table[pid][1] for pid in found if pid > 1 and pid in table}


def pick(table, folder_of, spare_folder: "Optional[str]", spare_pids, within: "Optional[str]"
         ) -> "Dict[int, str]":
    """pid -> start time of the programs running cards started, from
    `suite_lock.read_ps()`'s table. Pure: `folder_of` answers for a folder.

    Taken: everything below the shells an assistant working in a card folder
    started, and a card folder's programs left to `launchd` with everything
    below them (unless an assistant is below). Never an assistant, never
    anything below `spare_pids` or working in `spare_folder`, and only what
    works below `within` when one is given."""
    children = _children(table)
    assistants = {pid for pid, row in table.items() if _name(row[3]) in ASSISTANTS}

    def in_card(pid: int) -> bool:
        return CARD_DIR in (folder_of(pid) or "")

    def shells(pid: int) -> list:
        return [c for c in children.get(pid, []) if _name(table[c][3]) in SHELLS]

    blocked = {os.getpid()}
    for pid in spare_pids:
        if pid in table:
            blocked |= _below(pid, children)
    roots = []
    for pid, row in table.items():
        if pid in assistants and in_card(pid):
            roots.extend(shells(pid))
        elif row[0] == 1 and pid not in assistants and in_card(pid) \
                and not (_below(pid, children) & assistants):
            roots.append(pid)
    if spare_folder:
        for pid in assistants:
            if _under(folder_of(pid), spare_folder):
                blocked |= _below(pid, children)

    found: Dict[int, str] = {}
    seen = set()
    todo = roots
    while todo:
        pid = todo.pop()
        if pid in seen or pid <= 1 or pid in blocked or pid not in table:
            continue
        seen.add(pid)
        if pid in assistants:
            todo.extend(shells(pid))
            continue
        folder = folder_of(pid)
        if spare_folder and _under(folder, spare_folder):
            continue
        todo.extend(children.get(pid, []))
        if within is None or _under(folder, within):
            found[pid] = table[pid][1]
    return found


# -- undoing ---------------------------------------------------------------------


def _began(start: str) -> "Optional[float]":
    """A start time in `ps`'s own words as epoch seconds."""
    try:
        return time.mktime(time.strptime(start, "%a %b %d %H:%M:%S %Y"))
    except (ValueError, OverflowError):
        return None


def undo(slowed: "Dict[int, str]", read, folder_of, give, birth, children_of,
         within: "Optional[str]", first: float = 0.0) -> None:
    """Give full speed back: every recorded program that is still the same one,
    everything below it, and every program in a card folder. A child born during
    a pass inherits the policy, so look again until a pass finds nobody new.

    A program born under a slowed one whose parent left before a look is in no
    record and may work anywhere, so with `first` (when this hold first slowed
    something) everything left to `launchd` that started since is given back
    too; on one never slowed that is harmless."""
    done: set = set()
    for _ in range(PASSES):
        table = read()
        targets: set = set()
        if table is None:
            todo = [p for p, start in slowed.items()
                    if (birth(p) or (0, None))[1] == start]
            while todo:
                pid = todo.pop()
                if pid not in targets:
                    targets.add(pid)
                    todo.extend(children_of(pid))
        else:
            children: Dict[int, list] = {}
            for pid, row in table.items():
                children.setdefault(row[0], []).append(pid)
            todo = [p for p, start in slowed.items() if p in table and table[p][1] == start]
            todo.extend(done)  # what was born below them since
            if first > 0:
                for pid, row in table.items():
                    began = _began(row[1]) if row[0] == 1 else None
                    if (began is not None and began >= math.floor(first)
                            and (within is None or _under(folder_of(pid), within))):
                        todo.append(pid)
            while todo:
                pid = todo.pop()
                if pid not in targets:
                    targets.add(pid)
                    todo.extend(children.get(pid, []))
            for pid in table:
                folder = folder_of(pid)
                if folder and CARD_DIR in folder and (within is None or _under(folder, within)):
                    targets.add(pid)
        new = targets - done
        new.discard(os.getpid())
        if not new:
            return
        for pid in sorted(new):
            if pid > 1:
                give(pid)
        done |= new


def _within(lock: Path) -> "Optional[str]":
    return os.path.realpath(str(lock.parent)) if os.environ.get(LOCK_ENV) else None


def _try_flock(fd: int) -> bool:
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def undo_left(lock: Path, tool) -> None:
    """Undo what a helper that is no longer there left in the record. `tool` is
    the `suite_lock` module."""
    left = read_record(lock)
    if not slowed_of(left) and not _number(left.get("first")):
        return
    try:
        fd = os.open(str(lock) + HELPER_LOCK, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError:
        return
    try:
        if not _try_flock(fd):
            return  # a helper is at work: the record is its own
        record = read_record(lock)
        slowed = slowed_of(record)
        first = _number(record.get("first"))
        if slowed or first:
            undo(slowed, tool.read_ps, folder_of, restore, tool.birth, tool.children_of,
                 _within(lock), first=first)
            record.update(slowed=[], cards=[], first=0.0)
            write_record(lock, record)
    finally:
        os.close(fd)


# -- the helper ------------------------------------------------------------------


class Keeper:
    """One merge check's hold: a look at a time. `owner` is the run that
    started it, which is never slowed. Only the holder of `<lock>.quiet` makes
    one."""

    def __init__(self, lock: Path, tool, owner: int, spare_folder: "Optional[str]",
                 within: "Optional[str]", read=None, folder_of=folder_of, slow_one=None,
                 restore_one=None, birth=None, children_of=None,
                 argv_of=argv_of) -> None:
        self.lock = lock
        self.tool = tool
        self.owner = owner
        self.spare_folder = spare_folder
        self.within = within
        self.read = read or tool.read_ps
        self.folder_of = folder_of
        self.argv_of = argv_of
        self.birth = birth or tool.birth
        self.children_of = children_of or tool.children_of
        self.slow = slow_one or (lambda pid, start: slow(pid, start, self.birth))
        self.restore = restore_one or restore
        record = read_record(lock)
        #: What a helper that died left: kept until picked again or given back.
        self.slowed = slowed_of(record)
        #: When this hold first slowed something; 0 while nothing has been.
        self.first = _number(record.get("first"))
        self.stretch = {key: _number(record.get(key))
                        for key in ("slowed_s", "since", "ended", "rest_until")}
        self.seen: Dict[int, str] = {}
        #: The plays' trees at the last look: given full speed, and remembered.
        self.free: Dict[int, str] = {}
        self.calm_s = 0.0
        self.most = 0
        self.cards: list = []
        self.last: "Optional[float]" = None

    def spared(self) -> set:
        """The front run, and a holder that would count the slowed time against
        its own run (an old copy) or is a merge check itself."""
        pids = {self.owner}
        for info in self.tool.going_places(self.lock).values():
            pid = info.get("pid")
            if type(pid) is int and (info.get("slowable") is not True
                                     or info.get("front") is True):
                pids.add(pid)
        return pids

    def step(self) -> None:
        now, mono = time.time(), time.monotonic()
        gap = mono - self.last if self.last is not None else 0.0
        self.last = mono
        on = switched_on(self.lock)
        if self.slowed and on and gap > 0:
            self.stretch["slowed_s"] += gap
            self.stretch["ended"] = now
            self.calm_s += gap
        state = phase(self.stretch, now)
        rest = state.pop("resting")
        self.stretch = state
        if not on or rest:
            if self.slowed or self.first:
                self._give_all()
            self.seen = {}
            self._write(now)
            return
        table = self.read()
        if table is None:
            self._write(now)  # slow nobody new, keep the record
            return
        folders: Dict[int, "Optional[str]"] = {}

        def folder(pid: int) -> "Optional[str]":
            if pid not in folders:
                folders[pid] = self.folder_of(pid)
            return folders[pid]

        plays = play_trees(table, folder, self.argv_of, self.free)
        picked = pick(table, folder, self.spare_folder, self.spared() | set(plays),
                      self.within)
        # Two looks running, so a hook or a short command never is. A child of a
        # slowed program is slowed already, so it is written down at once.
        wanted = {pid: start for pid, start in picked.items()
                  if self.seen.get(pid) == start or self.slowed.get(pid) == start
                  or table[pid][0] in self.slowed}
        self.seen = picked
        gone = {pid: start for pid, start in self.slowed.items() if wanted.get(pid) != start}
        todo = [p for p, start in gone.items() if p in table and table[p][1] == start]
        given = set()
        while todo:
            pid = todo.pop()
            if pid in given or pid in wanted:
                continue
            given.add(pid)
            self.restore(pid)
            todo.extend(p for p, row in table.items() if row[0] == pid)
        for pid in gone:
            del self.slowed[pid]
        new = {pid: start for pid, start in wanted.items() if pid not in self.slowed}
        self.slowed.update(new)
        if new:
            self.first = self.first or now
        if self.slowed:
            self.stretch["since"] = self.stretch["since"] or now
            self.stretch["ended"] = now
        self.most = max(self.most, len(self.slowed))
        cards = set()
        for pid in self.slowed:
            found = CARD_ID.search(folder(pid) or "")
            if found:
                cards.add(found.group(1))
        self.cards = sorted(cards)
        self._write(now)  # before anything is slowed
        for pid, start in new.items():
            self.slow(pid, start)
        # A play born below slowed work was born slow: leaving it out is not enough.
        for pid, start in plays.items():
            if self.free.get(pid) != start and (
                    self.within is None or _under(folder(pid), self.within)):
                self.restore(pid)
        self.free = plays

    def finish(self) -> None:
        self._give_all()
        self._write(time.time())

    def _give_all(self) -> None:
        undo(self.slowed, self.read, self.folder_of, self.restore, self.birth,
             self.children_of, self.within, first=self.first)
        self.first = 0.0
        self.slowed = {}
        self.cards = []

    def _write(self, now: float) -> None:
        data = dict(self.stretch)
        data.update(pid=os.getpid(), at=now, owner=self.owner, first=self.first,
                    calm_s=round(self.calm_s, 1),
                    most=self.most, cards=self.cards,
                    slowed=[[pid, start] for pid, start in sorted(self.slowed.items())])
        write_record(self.lock, data)


def _look_every() -> float:
    if os.environ.get(LOCK_ENV):
        value = _number(os.environ.get(LOOK_ENV))
        if value > 0:
            return value
    return LOOK


def _load_tool():
    path = Path(__file__).resolve().with_name("suite_lock.py")
    spec = importlib.util.spec_from_file_location("suite_lock", str(path))
    module = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    spec.loader.exec_module(module)
    return module


def _told(seconds: float) -> bool:
    """Whether the run wrote its byte or every holder of the pipe is gone."""
    return bool(select.select([0], [], [], seconds)[0])


def hold(lock: Path, cwd: str, owner: int) -> None:
    """The helper's life: look and slow until the run says stop or is gone."""
    tool = _load_tool()
    if os.fork():
        os._exit(0)
    os.setsid()

    def leave(_signum, _frame):
        raise SystemExit(0)

    for name in ("SIGTERM", "SIGHUP", "SIGINT"):
        signal.signal(getattr(signal, name), leave)
    look = _look_every()
    fd = os.open(str(lock) + HELPER_LOCK, os.O_RDWR | os.O_CREAT, 0o600)
    while not _try_flock(fd):  # another check's helper is finishing
        if _told(min(look, 0.5)):
            return
    found = CARD_FOLDER.match(cwd)
    keeper = Keeper(lock, tool, owner, found.group(1) if found else None, _within(lock))
    try:
        while not _told(0):
            keeper.step()
            if _told(look):
                break
    finally:
        for name in ("SIGTERM", "SIGHUP", "SIGINT"):
            signal.signal(getattr(signal, name), signal.SIG_IGN)
        keeper.finish()


# -- the run's side ----------------------------------------------------------------


class Hold:
    """The run's end of a helper's pipe."""

    def __init__(self, lock: Path, fd: int) -> None:
        self.lock = lock
        self.fd: "Optional[int]" = fd
        self.owner = os.getpid()

    def figures(self) -> "tuple[float, int]":
        """(seconds others were slowed, most programs at once)."""
        record = read_record(self.lock)
        if record.get("owner") != self.owner:
            return 0.0, 0
        return round(_number(record.get("calm_s")), 1), int(_number(record.get("most")))

    def stop(self) -> None:
        if self.fd is None:
            return
        try:
            os.write(self.fd, b"x")
        except OSError:
            pass
        os.close(self.fd)
        self.fd = None


def start(lock: Path, cwd: str) -> Hold:
    """Start the helper for this run, which is in `cwd`. Raises `OSError` when
    it cannot. Neither end of the pipe is handed to the tested command."""
    read, write = os.pipe()
    try:
        # The direct child forks and leaves at once: no zombie, a short wait.
        code = subprocess.Popen(
            [sys.executable, "-B", str(Path(__file__).resolve()), HOLD, str(lock), cwd,
             str(os.getpid())],
            stdin=read, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd="/").wait()
        if code != 0:
            raise OSError("the helper would not start (%d)" % code)
    except OSError:
        os.close(write)
        raise
    finally:
        os.close(read)
    return Hold(lock, write)


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == HOLD:
        hold(Path(sys.argv[2]), sys.argv[3], int(sys.argv[4]))
    else:
        sys.exit("usage: quiet_mac.py %s <lock> <cwd> <pid>" % HOLD)
