"""Sent to a testing machine and run there: how busy, how warm, on what power,
and the room our tests take, which it keeps small (`docs/testing-machines.md`).
Never run on this Mac but for its thermal state.

Standard library only, Python 3.9: it runs under the other Mac's own
`/usr/bin/python3`, after the text of `machine_sensors.py`. It writes one JSON
line per reading and nothing else, and clears only Dark Army's own folder there
(`clear_up`). On its input each line
is its pace in seconds, and a new line is answered with a reading at once. The
end of the input, or `SILENT` seconds without a line, ends it.
"""

from __future__ import annotations

import contextlib
import ctypes
import fcntl
import json
import os
import re
import select
import shutil
import stat
import subprocess
import threading
import time
from pathlib import Path

if __package__:
    from . import machine_sensors
else:
    import machine_sensors

SILENT = 660.0
THERMAL = ("normal", "warm", "hot", "critical")


def ticks() -> "tuple | None":
    """The processor's `(user, system, idle, nice)` ticks since it started."""
    lib = ctypes.CDLL(None)
    found = (ctypes.c_uint32 * 4)()
    count = ctypes.c_uint32(4)
    lib.mach_host_self.restype = ctypes.c_uint32
    if lib.host_statistics(ctypes.c_uint32(lib.mach_host_self()), 3,
                           found, ctypes.byref(count)):
        return None
    return tuple(found)


def busy(before, after) -> "float | None":
    """The busy percent between two readings of `ticks`."""
    if not before or not after:
        return None
    spent = [(b - a) % 2 ** 32 for a, b in zip(before, after)]
    return 100.0 * (sum(spent) - spent[2]) / sum(spent) if sum(spent) else None


def thermal() -> str:
    """The system's own word for its heat: an index of `THERMAL`, or ""."""
    try:
        objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
        ctypes.CDLL("/System/Library/Frameworks/Foundation.framework/Foundation")
        objc.objc_getClass.restype = objc.sel_registerName.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = objc.sel_registerName.argtypes = [ctypes.c_char_p]
        at = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value
        ask = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(at)
        info = ask(objc.objc_getClass(b"NSProcessInfo"),
                   objc.sel_registerName(b"processInfo"))
        state = ctypes.CFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p)(at)(
            info, objc.sel_registerName(b"thermalState"))
        return THERMAL[state] if 0 <= state < len(THERMAL) else ""
    except (OSError, AttributeError, TypeError, ValueError):
        return ""


def said(*argv: str, wait: float = 10) -> str:
    """What a small program of the system prints, "" when it fails."""
    try:
        return subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=wait).stdout.decode(
                                  "utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return ""


def power(text: "str | None" = None) -> tuple:
    """`(on the charger or None, battery percent or None)`. A Mac with no
    battery is on the charger."""
    text = said("/usr/bin/pmset", "-g", "batt") if text is None else text
    source = re.search(r"drawing from '([^']*)'", text)
    percent = re.search(r"(\d{1,3})%", text)
    return (source.group(1) == "AC Power" if source else None,
            int(percent.group(1)) if percent else None)


def memory(text: "str | None" = None, total: "int | None" = None) -> "float | None":
    """The percent of memory in use: neither free, inactive nor speculative."""
    try:
        text = said("/usr/bin/vm_stat") if text is None else text
        total = total or os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
        page = int(re.search(r"page size of (\d+)", text).group(1))
        spare = sum(int(re.search(r"Pages %s:\s+(\d+)" % k, text).group(1))
                    for k in ("free", "inactive", "speculative"))
        return max(0.0, min(100.0, 100.0 * (1 - spare * page / total)))
    except (AttributeError, ValueError, OSError, ZeroDivisionError):
        return None


def lid_closed() -> "bool | None":
    found = re.search(r'"AppleClamshellState" = (Yes|No)',
                      said("/usr/sbin/ioreg", "-r", "-k", "AppleClamshellState", "-d", "1"))
    return found.group(1) == "Yes" if found else None


def stays_awake() -> bool:
    """Whether sleep is switched off altogether, its lid closed or not."""
    return bool(re.search(r"SleepDisabled\s+1\b", said("/usr/bin/pmset", "-g")))


def disk_gb() -> "int | None":
    try:
        return int(shutil.disk_usage(os.path.expanduser("~")).free / 1e9)
    except OSError:
        return None


def disk_total_gb() -> "int | None":
    try:
        return int(shutil.disk_usage(os.path.expanduser("~")).total / 1e9)
    except OSError:
        return None


def on_screen() -> bool:
    """Whether this login is the one signed in at the screen."""
    try:
        return os.stat("/dev/console").st_uid == os.getuid()
    except OSError:
        return False


# --- the room our tests take -----------------------------------------------------------


#: Above this all of our folder there loses its oldest build folder first; with
#: less than the second free on the disk, every build folder goes.
MOST_GB, ROOM_GB = 15.0, 20
DAY = 86400.0
#: A build folder or an old commit nobody used for this long goes.
UNUSED = 7 * DAY
#: How often the folder is measured and looked over, at most.
ROOM_EVERY = 600.0
KINDS = ("panel", "phone")
#: What stays: the copy of the project, the test tools, the build folders, and
#: our notes. A run's own folder is in `runs`, its temporary files in `tmp`.
KEPT = {"repo.git", "runs", "venvs", ".venv", "swift", "tmp", "packages", "room.lock",
        "room.json"}
#: How many projects' package folders stay, the newest used.
PACKAGES_KEPT = 2
RUN = re.compile(r"^[0-9a-f]{16}$")


def home() -> Path:
    return Path(os.path.expanduser("~")) / ".dark-army-tests"


def own_folder() -> "Path | None":
    """Our folder itself, or None unless it is surely that: under this login's
    home, by its name, a real folder of this login's."""
    real = home().resolve()
    try:
        info = os.lstat(str(real))
    except OSError:
        return None
    ours = (real.name in (".dark-army-tests", ".dark-army-tests.noindex")
            and real.parent == Path(os.path.expanduser("~")).resolve())
    return real if ours and stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() else None


_FOLDER = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def _empty(fd: int) -> None:
    with os.scandir(fd) as found:
        entries = list(found)
    for entry in entries:
        with contextlib.suppress(OSError):
            _take_out(fd, entry.name)


def _take_out(at: int, name: str) -> None:
    info = os.lstat(name, dir_fd=at)
    if not stat.S_ISDIR(info.st_mode):
        os.unlink(name, dir_fd=at)  # a link goes itself, never what it names
        return
    if info.st_dev != os.fstat(at).st_dev:
        raise OSError("another disk")  # something is mounted there: not ours
    try:
        fd = os.open(name, _FOLDER, dir_fd=at)
    except PermissionError:  # one that lets nobody in goes as well
        os.chmod(name, 0o700, dir_fd=at, follow_symlinks=False)
        fd = os.open(name, _FOLDER, dir_fd=at)
    try:
        os.fchmod(fd, 0o700)
        _empty(fd)
    finally:
        os.close(fd)
    os.rmdir(name, dir_fd=at)


def remove(base: Path, *parts: str) -> None:
    """Delete `base/parts…`. Every folder on the way is opened from the one
    before and must be a real one, so no link leads out of `base`, not even one
    put there at this moment."""
    if any(not p or p in (".", "..") or "/" in p for p in parts) or not parts:
        raise ValueError("not a name")
    with contextlib.suppress(OSError):
        fds = [os.open(str(base), _FOLDER)]
        try:
            for part in parts[:-1]:
                fds.append(os.open(part, _FOLDER, dir_fd=fds[-1]))
            _take_out(fds[-1], parts[-1])
        finally:
            for fd in fds:
                os.close(fd)


def real_folder(base: Path, *parts: str) -> Path:
    """`base/parts…` as real folders of this login's, each made new where it is
    anything else: a test may have left a link there."""
    path = base
    for at, part in enumerate(parts, 1):
        path = path / part
        for again in (True, False):
            with contextlib.suppress(FileNotFoundError):
                info = os.lstat(str(path))
                if stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() \
                        and info.st_dev == os.lstat(str(base)).st_dev:
                    break
                if not again:
                    raise OSError("not a folder of ours")
                remove(base, *parts[:at])
            path.mkdir(mode=0o700)
    return path


def write_new(base: Path, name: str, text: str) -> None:
    """Put a new file at `base/name`, in one step: two runs may do it at once. A
    link that stood there is replaced itself."""
    spare = base / ("%s.%s.lock" % (name, os.urandom(8).hex()))
    fd = os.open(str(spare), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        out.write(text)
    if (base / name).is_dir() and not (base / name).is_symlink():
        remove(base, name)
    os.replace(str(spare), str(base / name))


#: All the settings the copy of the project has.
CONFIG = """[core]
\trepositoryformatversion = 0
\tfilemode = true
\tbare = true
\tignorecase = true
\tprecomposeunicode = true
[gc]
\tauto = 0
[maintenance]
\tauto = false
"""
#: All that may stand at the top of it. Git reads other names there too, one of
#: which (`commondir`) sends it to settings anywhere else.
REPO = {"HEAD", "config", "objects", "refs", "packed-refs", "worktrees"}


def plain_repo(base: Path) -> bool:
    """Before any git command there: our own settings again, and nothing else that
    changes how git reads the copy, for a run's tests could write there. False
    when it is no copy any more: a part is missing, or a link stands anywhere in
    it. Git makes none, and follows some when it writes or deletes."""
    repo = base / "repo.git"
    try:
        if not all(stat.S_ISDIR(os.lstat(str(p)).st_mode)
                   for p in (repo, repo / "objects", repo / "refs")):
            return False
        for part in ("objects", "refs", "worktrees", "packed-refs"):
            if (repo / part).is_symlink():
                return False
            for where, folders, files in os.walk(str(repo / part)):
                if any(os.path.islink(os.path.join(where, f)) for f in folders + files):
                    return False
        for name in _names(repo):
            # A lock may be another run's, at this moment.
            if name not in REPO and not (name.endswith(".lock")
                                             and 0 <= _age(repo / name) < 600):
                remove(base, "repo.git", name)
        remove(base, "repo.git", "refs", "replace")
        remove(base, "repo.git", "objects", "info", "alternates")
        write_new(repo, "config", CONFIG)
        write_new(repo, "HEAD", "ref: refs/heads/main\n")
    except OSError:
        return False
    return True


def hold_room(base: Path, how: int, wait: float = 0.0) -> "int | None":
    """`room.lock`: shared by a run for as long as it is there, whole for a
    clearing. None when that cannot be now."""
    fd = os.open(str(base / "room.lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    until = time.monotonic() + wait
    while True:
        try:
            fcntl.flock(fd, how | fcntl.LOCK_NB)
            return fd
        except BlockingIOError:
            if time.monotonic() >= until:
                os.close(fd)
                return None
            time.sleep(0.2)


def _names(path: Path) -> list:
    try:
        return sorted(os.listdir(str(path))) if not path.is_symlink() else []
    except OSError:
        return []


def _age(path: Path) -> float:
    try:
        return time.time() - os.lstat(str(path)).st_mtime
    except OSError:
        return 0.0


def left_behind(base: Path) -> "list | None":
    """The run folders whose run is over, or None while one goes on."""
    out = []
    for name in _names(base / "runs"):
        folder = base / "runs" / name
        if not RUN.fullmatch(name) or folder.is_symlink():
            out.append(name)
            continue
        try:
            fd = os.open(str(folder / "lock"), os.O_RDWR | os.O_NOFOLLOW)
        except OSError:
            if _age(folder) < 60:
                return None  # it is starting at this moment
            out.append(name)
            continue
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            out.append(name)
        except BlockingIOError:
            return None
        finally:
            os.close(fd)
    return out


def size_gb(base: Path) -> "float | None":
    words = said("/usr/bin/du", "-skx", str(base)).split()
    return int(words[0]) / 1024 ** 2 if words and words[0].isdigit() else None


def notes(base: Path) -> dict:
    """What the last clearing wrote: `at`, `freed_gb`, `whole_at`."""
    try:
        got = json.loads((base / "room.json").read_text(encoding="utf-8"))
        return {k: got[k] for k in ("at", "freed_gb", "whole_at")
                if type(got.get(k)) in (int, float)}
    except (OSError, ValueError, AttributeError):
        return {}


def _old_commits(base: Path) -> None:
    """Let go of what only old runs needed; the last few make the next copy small."""
    remove(base, "repo.git", "worktrees")  # no run is there
    if not plain_repo(base):
        return
    git = ("/usr/bin/env", "GIT_CONFIG_GLOBAL=/dev/null", "GIT_CONFIG_NOSYSTEM=1",
           "/usr/bin/git", "-c", "core.hooksPath=/dev/null", "-C", str(base / "repo.git"))
    refs = said(*git, "for-each-ref", "--format=%(refname)", "refs/kept", "refs/runs").split()
    kept = [r for r in refs if r.startswith("refs/kept/")]
    for ref in refs:
        stamp = ref.rsplit("/", 1)[1]
        if ref.startswith("refs/runs/") or ref not in kept[-3:] and stamp.isdigit() \
                and time.time() - int(stamp) / 1e9 > UNUSED:
            said(*git, "update-ref", "-d", ref)
    said(*git, "gc", "-q", "--prune=now", wait=600)


def clear_up(whole: bool) -> bool:
    """Take away what tests left in our folder, while no run is there. `whole`
    is the daily one, which goes over the commits and stray files too."""
    base = own_folder()
    lock = hold_room(base, fcntl.LOCK_EX) if base else None
    if lock is None:
        return False
    try:
        over = left_behind(base)
        if over is None:
            return False
        before = size_gb(base)
        for name in over:
            remove(base, "runs", name)
        try:
            tools = os.path.basename(os.readlink(str(base / ".venv")))
        except OSError:
            tools = ""
        for name in _names(base / "venvs"):
            if tools and name != tools:
                remove(base, "venvs", name)
        for name in _names(base / "tmp"):
            remove(base, "tmp", name)
        packages = sorted(_names(base / "packages"), key=lambda k: _age(base / "packages" / k))
        whole_ones = [k for k in packages if not k.startswith(".")]
        for name in packages:
            if name not in whole_ones[:PACKAGES_KEPT] \
                    or _age(base / "packages" / name) > UNUSED:
                remove(base, "packages", name)
        builds = sorted((k for k in _names(base / "swift") if k in KINDS),
                        key=lambda k: -_age(base / "swift" / k))
        for kind in list(builds):
            remove(base, "swift", kind, "Logs")
            if _age(base / "swift" / kind) > UNUSED:
                builds.remove(kind)
                remove(base, "swift", kind)
        if whole:
            for name in _names(base):
                if name not in KEPT and _age(base / name) > DAY:
                    remove(base, name)
            _old_commits(base)
        while builds and ((size_gb(base) or 0) > MOST_GB or (disk_gb() or 0) < ROOM_GB):
            remove(base, "swift", builds.pop(0))
        if not builds:
            remove(base, "swift", "tree")
        after, now = size_gb(base), round(time.time())
        freed = round(max(0.0, (before or 0) - (after or 0)), 1)
        said_so = {**notes(base), "at": now, "freed_gb": freed, **({"whole_at": now} if whole else {})}
        write_new(base, "room.json", json.dumps(said_so))
        return True
    finally:
        os.close(lock)


class Room:
    """What a reading says of our folder: `tests_gb`, `cleared_at`, `cleared_gb`.
    Looked at on a thread of its own, so no reading waits for it."""

    def __init__(self) -> None:
        self.line: dict = {}
        self.due = 0.0
        self.work: "threading.Thread | None" = None

    def look(self) -> None:
        base = own_folder()
        if base is None:
            self.line = {}
            return
        with contextlib.suppress(OSError):
            whole = time.time() - notes(base).get("whole_at", 0) > DAY
            if whole or left_behind(base) or (disk_gb() or 0) < ROOM_GB:
                clear_up(whole)
        size, last = size_gb(base), notes(base)
        self.line = {**({} if size is None else {"tests_gb": round(size, 1)}),
                     **({"cleared_at": last["at"], "cleared_gb": last.get("freed_gb", 0.0)}
                        if "at" in last else {})}

    def reading(self) -> dict:
        if time.monotonic() >= self.due and not (self.work and self.work.is_alive()):
            self.due = time.monotonic() + ROOM_EVERY
            self.work = threading.Thread(target=self.look, daemon=True)
            self.work.start()
        return self.line


def main() -> None:
    reader = machine_sensors.SensorReader()
    reader.read()  # the first never has a temperature
    before = ticks()
    time.sleep(1.0)
    pace, buffer, room = 300.0, b"", Room()
    spoke = due = time.monotonic()
    while True:
        now = time.monotonic()
        if now >= due:
            after = ticks()
            charging, battery = power()
            line = {"cpu": busy(before, after), "chip_c": reader.read()["chip_c"],
                    "memory": memory(), "thermal": thermal(), "charging": charging,
                    "battery": battery, "disk_gb": disk_gb(),
                    "disk_total_gb": disk_total_gb(),
                    "lid_closed": lid_closed(), "stays_awake": stays_awake(),
                    "screen": on_screen(), **room.reading()}
            before = after
            os.write(1, (json.dumps(line) + "\n").encode())
            due = now + pace
        if now - spoke > SILENT:
            return
        ready, _, _ = select.select([0], [], [], max(0.1, min(due - now, 30.0)))
        if not ready:
            continue
        got = os.read(0, 256)
        if not got:
            return
        buffer = (buffer + got)[-256:]
        *lines, buffer = buffer.split(b"\n")
        for word in lines:
            if word.strip() in (b"30", b"300"):
                spoke = now
                if float(word) != pace:
                    pace, due = float(word), min(due, now + 1.0)
