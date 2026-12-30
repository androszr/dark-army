"""Sent to a testing machine and run there: look it over, prepare it, test one
exact commit on it (`docs/testing-machines.md`). Never run on this Mac.

Standard library only, Python 3.9: it runs under the other Mac's own
`/usr/bin/python3`, after the texts of `machine_watch.py` and `machine_link.py`. Everything it keeps is
under `~/.dark-army-tests`. It reads a header line, then a bundle of commits,
then a beat every few seconds; the end of the input, or `SILENT` seconds without
one, ends what it started. It answers in JSON lines of closed words, numbers and
test names; nothing a test prints is passed on.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import secrets
import select
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

if __package__:
    from . import machine_link, machine_projects, machine_wall, machine_watch
else:
    import machine_link
    import machine_projects
    import machine_wall
    import machine_watch

SILENT = 30.0
BEAT = 5.0
LOOK = 1.0
#: How often a run that goes looks at the battery.
POWER_EVERY = 60.0
GIT = "/usr/bin/git"
MOST_BYTES = 500 * 1024 * 1024
#: Free gigabytes a run needs, and a preparation.
RUN_GB, PREPARE_GB = 10, 20
#: A run ends this long after its program began here, tests, compiling and all:
#: before the other side stops waiting (`other_mac.MOST`).
RUN_MOST = 1800.0
#: In a build folder while it is built. Still there, that build was cut off.
BUILDING = "dark-army-building"
KINDS = ("host", "panel", "phone")
#: How long a run waits for a clearing that goes on.
ROOM_WAIT = 10.0
KEPT = 20
PATH = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
REQUIREMENTS = ("host/requirements.txt", "host/requirements-dev.txt")
STAMP = "dark-army-stamp"
#: Most failed tests named: more are never looked at one by one.
NAMED = 50
#: What a checkout and its tests have on any Mac. The program itself keeps 077,
#: so this counts only below a run's own 0700 folder.
OPEN = 0o022
_RUN = re.compile(r"^[0-9a-f]{16}$")
_COMMIT = re.compile(r"^[0-9a-f]{40}$")
_ASLEEP = re.compile(r"^test_[a-z0-9_]+\.py$")
_PERCENT = re.compile(r"\[ *(\d{1,3})%\]")
#: A class, or a class and one of its tests, as both tools name them.
_CLASS = re.compile(r"^[A-Za-z_]\w*(?:/[A-Za-z_]\w*){0,2}$", re.ASCII)
_PHONE = re.compile(r"^iPhone[A-Za-z0-9 ().-]{0,40}$")
_RUNTIME = re.compile(r"^com\.apple\.CoreSimulator\.SimRuntime\.iOS-[0-9-]{1,10}$")
_SUM = re.compile(r"^[0-9a-f]{64}$")
_UDID = re.compile(r"[0-9A-F-]{36}")
_XCODE = re.compile(r"^[0-9A-Za-z]{1,12}$")
_RED = (re.compile(r"^panel tests: (?:failed|no result): (\S+)$"),
        re.compile(r"^Test Case '-\[(\S+) (\S+)\]' failed \("))
#: A test that left itself out. One that was not asked for names the variable
#: that asks; any other reason is this Mac's, so the test still has to run.
_SKIPPED = re.compile(r"-\[(\S+) (\S+)\] : Test skipped(?: - |: )?(.*)$")
_NOT_ASKED = re.compile(r"\b(?:DARK_ARMY|BOB|CHAT|SIGNAL)_[A-Z_]+")
#: Red that no name of a test explains: then the names are not the whole story.
_STRANGE = re.compile(r"^panel tests: (?:not in the list: |ran \d+ times: |the built bundle )")
#: One that died in the middle has its open tests named; any other has not.
_DIED = re.compile(r"^panel tests: process \d+ ended with code (?!1$)(?!.* before its last test$)")
_BEGAN = re.compile(r"^Test Case '-\[(\S+) (\S+)\]' (started|passed|failed|skipped)")
_UNCOMPILED = re.compile(r"\.(?:swift|metal|m|mm|c|cpp|h):\d+:\d+: (?:fatal )?error: "
                         r"|^Undefined symbols|: error: link command failed")
_GOES = re.compile(r"^panel tests: \d+ tests in \d+ processes")
_OF = re.compile(r"^panel tests: (\d+) of (\d+) after ")
_EXECUTED = re.compile(r"Executed (\d+) tests?, with (?:(\d+) tests? skipped and )?(\d+) failures?")
_LAST = re.compile(r"^=* ?\d+ (?:passed|failed|skipped|error|deselected|xfailed|xpassed)")


class Stop(Exception):
    """Nothing further happens here; its text is the word for why."""


home = machine_watch.home


def tool_env(**more: str) -> dict:
    env = {k: os.environ[k] for k in ("HOME", "USER", "LOGNAME", "TMPDIR")
           if k in os.environ}
    return {**env, "PATH": PATH, "LANG": "en_US.UTF-8", **more}


_mouth = threading.Lock()


def say(**line) -> None:
    data = (json.dumps(line) + "\n").encode("utf-8")
    with _mouth:
        while data:
            data = data[os.write(1, data):]


class Ear:
    """The input: lines and counted bytes, never waiting past `SILENT`."""

    def __init__(self) -> None:
        self.held = b""

    def more(self) -> None:
        ready, _, _ = select.select([0], [], [], SILENT)
        got = os.read(0, 1 << 16) if ready else b""
        if not got:
            raise Stop("lost")
        self.held += got

    def line(self) -> bytes:
        while b"\n" not in self.held:
            if len(self.held) > 1 << 16:
                raise Stop("unclear")
            self.more()
        line, self.held = self.held.split(b"\n", 1)
        return line

    def into(self, path: Path, size: int) -> None:
        machine_watch.remove(path.parent.resolve(), path.name)
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as out:
            while size > 0:
                if not self.held:
                    self.more()
                part, self.held = self.held[:size], self.held[size:]
                out.write(part)
                size -= len(part)

    def listen(self, gone) -> None:
        """On a thread of its own: beats, until there are none."""
        try:
            while True:
                self.line()
        except (Stop, OSError):
            gone()


def git_env() -> dict:
    return tool_env(GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1",
                    GIT_ATTR_NOSYSTEM="1", GIT_NO_REPLACE_OBJECTS="1", GIT_TERMINAL_PROMPT="0")


def git(*args: str, **kwargs) -> str:
    done = subprocess.run(
        [GIT, "-c", "core.hooksPath=/dev/null", "-c", "core.attributesFile=/dev/null", "-C",
         str(home() / "repo.git"), *args],
        env=git_env(),
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        timeout=kwargs.get("timeout", 120), umask=kwargs.get("umask", -1))
    if done.returncode:
        raise Stop("not_ready")
    return done.stdout.decode("utf-8", "replace").strip()


def new_repo(base: Path) -> None:
    machine_watch.remove(base, "repo.git")
    subprocess.run([GIT, "init", "-q", "--bare", str(base / "repo.git")], check=True,
                   env=git_env(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not machine_watch.plain_repo(base):
        raise Stop("not_ready")


def tree_of(folder: Path) -> str:
    """Git's id for the files as they lie there. The commit's own id proves only
    what git was asked for, not what a filter or a spoilt copy put on the disk."""
    rows = []
    for entry in os.scandir(str(folder)):
        if entry.name == ".git":
            continue
        name = os.fsencode(entry.name)
        if entry.is_dir(follow_symlinks=False):
            rows.append((name + b"/", b"40000 " + name, tree_of(Path(entry.path))))
            continue
        link = entry.is_symlink()
        data = os.fsencode(os.readlink(entry.path)) if link else Path(entry.path).read_bytes()
        mode = b"120000 " if link else b"100755 " \
            if entry.stat(follow_symlinks=False).st_mode & 0o100 else b"100644 "
        rows.append((name, mode + name,
                     hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()))
    body = b"".join(line + b"\0" + bytes.fromhex(found) for _, line, found in sorted(rows))
    return hashlib.sha1(b"tree %d\0" % len(body) + body).hexdigest()


# --- what is here ------------------------------------------------------------------


def find(tool: str) -> str:
    return shutil.which(tool, path=PATH) or ""


def python() -> str:
    """A Python of 3.11 or newer, "" with none."""
    for name in ("python3.13", "python3.12", "python3.11", "python3.14", "python3"):
        path = find(name)
        said = machine_watch.said(path, "-c", "import sys; print(sys.version_info >= (3, 11))") \
            if path else ""
        if said.strip() == "True":
            return path
    return ""


def xcode() -> tuple:
    """`(version, build)` of the Xcode in use, two empty words with none."""
    found = re.search(r"^Xcode (\S+)\s+Build version (\S+)",
                      machine_watch.said("/usr/bin/xcodebuild", "-version"))
    return found.groups() if found else ("", "")


def metal() -> bool:
    """Whether Xcode's Metal Toolchain is here: a download of its own, and both
    apps draw their terminals with it."""
    return bool(machine_watch.said("/usr/bin/xcrun", "metal", "--version").strip())


def iphones() -> dict:
    """The iPhones there are, `{runtime: {name: id}}`."""
    try:
        found = json.loads(machine_watch.said(
            "/usr/bin/xcrun", "simctl", "list", "devices", "available", "-j"))["devices"]
        return {runtime: {d["name"]: d["udid"] for d in rows if d["name"].startswith("iPhone")
                          and _UDID.fullmatch(d["udid"])}
                for runtime, rows in found.items() if _RUNTIME.fullmatch(runtime)}
    except (ValueError, KeyError, TypeError, AttributeError):
        return {}


def facts() -> dict:
    """What the checks of a new machine look at."""
    settings = machine_watch.said("/usr/bin/pmset", "-g", "custom")
    charger = settings.split("AC Power:", 1)[-1].split("Battery Power:", 1)[0]
    never = re.search(r"^ *sleep +0\b", charger, re.M)
    kept = machine_watch.stays_awake()
    charging, battery = machine_watch.power()
    groups = machine_watch.said("/usr/bin/id", "-Gn").split()
    return {"admin": "admin" in groups, "screen": machine_watch.on_screen(),
            "xcode": bool(machine_watch.said("/usr/bin/xcrun", "--find", "xctest").strip()),
            "xcode_version": xcode()[0], "xcode_build": xcode()[1], "metal": metal(),
            "iphones": sorted(r for r, found in iphones().items() if found),
            "python": bool(python()), "node": bool(find("node")),
            "ruby": bool(find("ruby")), "disk_gb": machine_watch.disk_gb(),
            "awake": bool(never or kept), "stays_awake": kept, "charging": charging,
            "battery": battery, "lid_closed": machine_watch.lid_closed(),
            "cores": os.cpu_count() or 0,
            "memory_gb": round(os.sysconf("SC_PHYS_PAGES")
                               * os.sysconf("SC_PAGE_SIZE") / 2 ** 30)}


def digest(folder: Path) -> str:
    """One number for every file of the test tools, their compiled copies left
    out: those are never read from here."""
    total = hashlib.sha256()
    for where, folders, files in os.walk(str(folder)):
        folders[:] = sorted(f for f in folders if f != "__pycache__")
        links = [f for f in folders if os.path.islink(os.path.join(where, f))]
        for name in sorted(files + links):
            path = os.path.join(where, name)
            total.update(os.path.relpath(path, str(folder)).encode() + b"\0")
            if os.path.islink(path):
                total.update(b"link " + os.fsencode(os.readlink(path)))
            else:
                with open(path, "rb") as handle:
                    total.update(hashlib.sha256(handle.read()).digest())
    return total.hexdigest()


# --- runs: each a folder with a held lock ----------------------------------------------


def _locked(path: Path) -> "int | None":
    """The run's lock, held by us, or None while somebody holds it."""
    fd = os.open(str(path), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except BlockingIOError:
        os.close(fd)
        return None


def end_strays(mark: str) -> None:
    """End this login's programs that name this part of a path: a run's own
    folder, or the one the Swift runs share."""
    listed = machine_watch.said("/bin/ps", "-x", "-U", str(os.getuid()), "-o", "pid=,command=")
    for line in listed.splitlines():
        pid, _, command = line.strip().partition(" ")
        if mark in command and pid.isdigit() and int(pid) != os.getpid():
            try:
                os.kill(int(pid), signal.SIGKILL)
            except OSError:
                pass


def node_major(path: str) -> int:
    found = re.match(r"v(\d+)\.", machine_watch.said(path, "--version"))
    return int(found.group(1)) if found else 0


def probe(needs: dict, base: Path, box: Path) -> tuple:
    """`(found, wall)`: every thing a project's run needs here with the word for
    what is wrong with it, "" when nothing is, never the first alone; and the
    wall that was just tried in `box`, None when it does not hold. No probe's
    text comes from a project."""
    node, chrome = find("node"), needs.get("chrome") is True
    found = [("node", "" if node and not machine_wall.hidden(node)
              and node_major(node) >= needs["node"] else "no_node")]
    if chrome:
        # Refused whether or not it is installed: never ask for an install first.
        found.append(("chrome", "chrome_walled" if not machine_wall.CHROME_SERVICES_PROVEN
                      else "" if os.path.isfile(machine_wall.CHROME) else "no_chrome"))
    try:
        wall = machine_wall.build(box, chrome)
        machine_wall.check(wall, base.resolve(), base / "repo.git/HEAD",
                           Path(os.path.expanduser("~")))
    except (machine_wall.WallError, OSError):
        wall = None
    found.append(("wall", "" if wall else "no_wall"))
    found += [
        ("screen", "" if machine_watch.on_screen() else "signed_out"),
        ("power", machine_link.power_says(*machine_watch.power(), machine_watch.lid_closed(),
                                          machine_watch.stays_awake())),
        ("heat", "hot" if machine_watch.thermal() in ("hot", "critical") else ""),
        ("disk", "" if (machine_watch.disk_gb() or 0) >= RUN_GB else "disk")]
    return found, wall


def clear_chrome() -> None:
    """Chrome's own temporary and cache names in the test login's folders: the
    only places outside its own that a walled run can write."""
    for folder in machine_wall.chrome_folders():
        with contextlib.suppress(OSError):
            for name in os.listdir(folder):
                if name.startswith(("com.google.Chrome", ".com.google.Chrome")):
                    machine_watch.remove(Path(folder).resolve(), name)


def clear(folder: Path) -> None:
    end_strays("/runs/%s/" % folder.name)
    machine_watch.remove(folder.parents[1].resolve(), "runs", folder.name)


def sweep() -> int:
    """Clear what an ended run left; answer how many runs go on now."""
    going = 0
    with os.scandir(str(home() / "runs")) as found:
        entries = [e for e in found if _RUN.fullmatch(e.name)]
    for entry in entries:
        info = entry.stat(follow_symlinks=False)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
            continue
        if not os.path.lexists(entry.path + "/lock") and time.time() - info.st_mtime < 60:
            going += 1  # it is starting at this moment
            continue
        fd = _locked(Path(entry.path) / "lock")
        if fd is None:
            going += 1
            continue
        clear(Path(entry.path))
        os.close(fd)
    if entries and not going:
        end_strays(shared_mark())
        # Never `git worktree prune`: it empties what a link there names.
        machine_watch.remove(home().resolve(), "repo.git", "worktrees")
    return going


# --- the Swift tests ---------------------------------------------------------------------


def shared(name: str) -> Path:
    """A folder that stays between Swift runs: `tree`, the code at one same path,
    or nothing compiled before would count; and one build folder a kind."""
    return machine_watch.real_folder(home().resolve(), "swift", name)


def shared_mark() -> str:
    """What every path of a Swift build holds, and nothing else of this login's."""
    return str(home().resolve() / "swift") + "/"


def swift_ready(head: dict) -> None:
    if xcode()[1] != head["xcode"] or not metal():
        raise Stop("not_ready")
    if head["kind"] == "phone":
        name, runtime = head["phone"]
        head["udid"] = iphones().get(runtime, {}).get(name, "")
        if not head["udid"]:
            raise Stop("not_ready")


def _same(one: Path, two: Path) -> bool:
    a, b = os.lstat(str(one)), os.lstat(str(two))
    if a.st_mode != b.st_mode:
        return False
    if stat.S_ISLNK(a.st_mode):
        return os.readlink(str(one)) == os.readlink(str(two))
    return a.st_size == b.st_size and one.read_bytes() == two.read_bytes()


def holds(new: Path, kept: Path) -> bool:
    """Whether every file of `new` is still the same in `kept`. What a build adds
    beside them is its own business."""
    for entry in os.scandir(str(new)):
        other = kept / entry.name
        if entry.name == ".git":
            continue
        if not os.path.lexists(str(other)):
            return False
        if entry.is_dir(follow_symlinks=False):
            if other.is_symlink() or not other.is_dir() or not holds(Path(entry.path), other):
                return False
        elif not _same(Path(entry.path), other):
            return False
    return True


def mirror(new: Path, base: Path, *parts: str) -> None:
    """Make `base/parts…` hold exactly what `new` holds. A file that is the same
    stays untouched, date and all: only what changed is compiled again."""
    kept = machine_watch.real_folder(base, *parts)
    kept.chmod(0o755)
    wanted = {e.name for e in os.scandir(str(new))} - {".git"}
    for entry in list(os.scandir(str(kept))):
        path, other = Path(entry.path), new / entry.name
        folder = entry.is_dir(follow_symlinks=False)
        if entry.name in wanted and folder == (other.is_dir() and not other.is_symlink()) \
                and (folder or _same(other, path)):
            continue
        machine_watch.remove(base, *parts, entry.name)
        if os.path.lexists(entry.path):
            raise Stop("not_ready")
    for name in wanted:
        source, target = new / name, kept / name
        if source.is_dir() and not source.is_symlink():
            mirror(source, base, *parts, name)
        elif not os.path.lexists(str(target)):
            shutil.copy(str(source), str(target), follow_symlinks=False)


def swift_command(kind: str, build: Path, only: list, udid: str) -> str:
    """What a shell runs in `panel` or in the checkout: the commands of
    `CLAUDE.md` with the kept build folder, one iPhone and no copies of it."""
    where = shlex.quote(str(build))
    if kind == "panel":
        return "swift build --build-tests --scratch-path %s && " \
            "python3 ../tools/panel_tests.py --scratch-path %s%s" % (
                where, where, " --only " + " ".join(only) if only else "")
    return "cd ios && xcodebuild test -project BobPhone.xcodeproj -scheme BobPhone " \
        '-destination "platform=iOS Simulator,id=%s" -skipPackagePluginValidation ' \
        "-derivedDataPath %s -parallel-testing-enabled NO%s" % (
            udid, where, "".join(" -only-testing:" + name for name in only))


# --- one run -----------------------------------------------------------------------------


def ready(head: dict) -> None:
    """Raise the word for why not, in the order that is cheapest to put right."""
    base = home()
    if not machine_watch.plain_repo(base.resolve()) \
            or not os.access(str(base / ".venv/bin/pytest"), os.X_OK):
        raise Stop("not_ready")
    machine_watch.real_folder(base.resolve(), "runs")
    going = sweep()
    if going >= head["most"]:
        raise Stop("busy")
    if head["kind"] != "host":
        swift_ready(head)
    try:
        stamp = (base / ".venv" / STAMP).read_text(encoding="utf-8").strip()
    except OSError:
        stamp = ""
    if head["kind"] == "host" and (
            stamp != head["stamp"] or not all(map(find, ("node", "ruby")))) \
            or not machine_watch.said("/usr/bin/xcrun", "--find", "swiftc").strip():
        raise Stop("not_ready")
    if (machine_watch.disk_gb() or 0) < RUN_GB:
        raise Stop("disk")
    power = machine_link.power_says(*machine_watch.power(), machine_watch.lid_closed(),
                                    machine_watch.stays_awake())
    if power:
        raise Stop(power)
    if not machine_watch.on_screen():
        raise Stop("signed_out")
    if machine_watch.thermal() in ("hot", "critical"):
        raise Stop("hot")
    if not going:
        quiet()


def quiet() -> None:
    """Somebody else's work on that Mac is not slowed by ours."""
    for _look in range(2):
        before = machine_watch.ticks()
        time.sleep(LOOK)
        if (machine_watch.busy(before, machine_watch.ticks()) or 0) > 50:
            raise Stop("busy")


def receive(ear: Ear, folder: Path, ref: str) -> None:
    """The bundle that follows on the input, fetched as `ref`."""
    line = ear.line()
    while line == b".":  # it is still being made
        line = ear.line()
    size = json.loads(line).get("bundle")
    if type(size) is not int or not 0 < size <= MOST_BYTES:
        raise Stop("unclear")
    path = folder / "in.bundle"
    ear.into(path, size)
    if not machine_watch.plain_repo(home().resolve()):
        raise Stop("not_ready")
    git("fetch", "-q", "--no-tags", "--force", str(path), "refs/heads/run:" + ref,
        timeout=300)
    path.unlink()


def keep(commit: str) -> None:
    """The last commits stay, so the next copy is a small one."""
    git("update-ref", "refs/kept/%d" % time.time_ns(), commit)
    refs = git("for-each-ref", "--format=%(refname)", "refs/kept").split()
    for ref in refs[:-KEPT]:
        git("update-ref", "-d", ref)


def leads_out(build: Path) -> bool:
    """Whether a link in a kept build folder leads out of it, or a file has a
    second name that may be outside: the next build would write there. A build of
    either app leaves only links inside (`debug`), and no second names. What
    cannot be read may hide one."""
    inside = os.path.realpath(str(build)) + os.sep

    def out(path: str) -> bool:
        info = os.lstat(path)
        if stat.S_ISLNK(info.st_mode):
            return not os.path.realpath(path).startswith(inside)
        return stat.S_ISREG(info.st_mode) and info.st_nlink > 1

    def closed(error: OSError) -> None:
        raise error
    try:
        return any(out(os.path.join(where, name))
                   for where, folders, files in os.walk(str(build), onerror=closed)
                   for name in folders + files)
    except OSError:
        return True


def testing(tree: Path, folder: Path, head: dict) -> tuple:
    """The command there is, where, and its small clean environment. A name that
    changes what a test sees does not belong here: `DARK_ARMY_ANALYTICS` is
    left out, for no test reads the file that holds a real key."""
    if head["kind"] == "project":
        return (["/usr/bin/caffeinate", "-i", "/usr/bin/nice", "-n", "10",
                 *machine_wall.walled(head["argv"], head["wall"])], tree, head["env"])
    env = tool_env(TMPDIR=str(home().resolve() / "tmp") + "/",
                   DARK_ARMY_SUITE_LOCK=str(folder / "line" / "suite.lock"),
                   DARK_ARMY_SWIFT_TEST_CACHE=str(folder / "swift-cache"),
                   PYTHONPYCACHEPREFIX=str(folder / "pycache"))
    if head["asleep"]:
        env["DARK_ARMY_TOOLING_ASLEEP"] = " ".join(head["asleep"])
    env["DARK_ARMY_BUDGET_ELSEWHERE"] = "1"  # judged where main and the limits are
    (folder / "line").mkdir(exist_ok=True)
    start = ["/usr/bin/caffeinate", "-i", "/usr/bin/nice", "-n", "10",
             "/usr/bin/python3", str(tree / "tools/suite_lock.py")]
    if head["kind"] == "host":
        return (start + ["--", str(home() / ".venv/bin/pytest"), "-q", "-n",
                         str(head["workers"]), "-p", "no:cacheprovider"],
                tree / "host", env)
    build = shared(head["kind"])
    if os.path.lexists(str(build / BUILDING)) or leads_out(build):
        machine_watch.remove(home().resolve(), "swift", head["kind"])
        if os.path.lexists(str(build)):
            raise Stop("locked")
        build = shared(head["kind"])
    machine_watch.write_new(build, BUILDING, "")
    os.utime(str(build))  # used now: the oldest goes first when room is short
    machine_watch.remove(build, "Logs")  # each run adds one
    return (start + ["--run-limit", str(int(RUN_MOST)), "--", "sh", "-c", swift_command(
        head["kind"], build, head["only"], head.get("udid", ""))],
        tree / "panel" if head["kind"] == "panel" else tree, env)


class Run:
    """The tests while they go."""

    def __init__(self, tree: Path, folder: Path, head: dict) -> None:
        argv, cwd, env = testing(tree, folder, head)
        self.kind = head["kind"]
        self.percent, self.last, self.names, self.why = 0, "", [], ""
        self.red, self.unrun, self.top = 0, [], False
        self.strange, self.open, self.uncompiled = False, 0, False
        self.ran: set = set()  # what began: an iPhone test, or the panel's tool
        self.said: list = []  # a project's result lines
        self.asked = len(head.get("names") or ())
        self.proc = subprocess.Popen(argv, cwd=str(cwd), env=env,
                                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, start_new_session=True,
                                     umask=OPEN)
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()

    def read(self) -> None:
        for raw in iter(lambda: self.proc.stdout.readline(1 << 16), b""):
            line = raw.decode("utf-8", "replace").rstrip()
            if self.kind == "project":
                if line.startswith(("ok ", "FAILED ", "NOT PLAYED ")) and len(self.said) < 500:
                    self.said.append(line[:300])
                    self.percent = min(100, 100 * len(self.said) // max(1, self.asked))
                continue
            if self.kind != "host":
                self.swift(line)
                continue
            found = _PERCENT.search(line)
            if found:
                self.percent = min(100, int(found.group(1)))
            elif line.startswith(("FAILED ", "ERROR ")) and "::" in line:
                name = line.split(" ", 1)[1].split(" - ", 1)[0]
                if len(self.names) < NAMED and name not in self.names:
                    self.names.append(name[:500])
            elif _LAST.match(line):
                self.last = line

    def swift(self, line: str) -> None:
        """A line of the Mac app's test tool, or of Xcode."""
        phone = self.kind == "phone"
        red, skipped = _RED[phone].search(line), _SKIPPED.search(line)
        if _STRANGE.match(line) or _DIED.match(line):
            self.strange = True
        if not self.ran and _UNCOMPILED.search(line):
            self.uncompiled = True
        if _GOES.match(line) or line.startswith("panel tests: no such test class"):
            self.ran.add("panel")
        began = _BEGAN.match(line) if phone else None
        if began:  # one that crashed starts and never ends
            self.open += 1 if began.group(3) == "started" else -1
            self.ran.add("/".join(began.groups()[:2]).replace(".", "/"))
        if red:
            name = "/".join(red.groups())[:500]
            if name not in self.names:
                self.red += 1
                if len(self.names) < NAMED:
                    self.names.append(name)
        elif skipped and not _NOT_ASKED.search(skipped.group(3)):
            name = "/".join(skipped.groups()[:2])[:500]
            if name not in self.unrun and len(self.unrun) < NAMED:
                self.unrun.append(name)
        elif line.startswith("Test Suite '"):
            self.top = line.startswith(("Test Suite 'All tests'", "Test Suite 'Selected tests'"))
        elif _OF.match(line):
            done, of = map(int, _OF.match(line).groups())
            self.percent = min(100, 100 * done // max(1, of))
        elif _EXECUTED.search(line) and (self.top or not phone):
            # Xcode's totals nest, and it says one a test bundle.
            self.last += line + "\n" if phone else ""
            self.last = self.last if phone else line

    def end(self, why: str = "") -> None:
        """End everything the run started; SIGKILL after ten seconds."""
        self.why = self.why or why
        for signum, wait in ((signal.SIGTERM, 10.0), (signal.SIGKILL, 5.0)):
            try:
                os.killpg(self.proc.pid, signum)
            except OSError:
                return
            until = time.monotonic() + wait
            while time.monotonic() < until and self.proc.poll() is None:
                time.sleep(0.1)

    def counts(self) -> dict:
        if self.kind != "host":
            ran = [[int(n or 0) for n in found] for found in _EXECUTED.findall(self.last)]
            total, skipped = sum(r[0] for r in ran), sum(r[1] for r in ran)
            failed = max(self.red, sum(r[2] for r in ran) if self.kind == "panel" else 0)
            return {"passed": max(0, total - skipped - failed), "failed": failed,
                    "skipped": skipped, "other": 0, "unrun": self.unrun}

        def number(words: str) -> int:
            return sum(int(n) for n in re.findall(r"(\d+) (?:%s)\b" % words, self.last))
        return {"passed": number("passed"), "failed": number("failed|errors?"),
                "skipped": number("skipped"), "other": number("xfailed|xpassed")}


def follow(going: Run, until: float, built) -> None:
    """Wait for the tests, saying a beat, and end them late or on a battery that
    is nearly flat. `built` is told once they have begun."""
    looked = time.monotonic()
    while going.proc.poll() is None:
        say(beat=True, percent=going.percent)
        with contextlib.suppress(subprocess.TimeoutExpired):
            going.proc.wait(timeout=BEAT)
        if going.ran and built is not None:
            built()
            built = None
        if time.monotonic() > until:
            going.end("unclear")
        if time.monotonic() - looked > POWER_EVERY:
            looked = time.monotonic()
            charging, percent = machine_watch.power()
            if charging is False and (percent or 0) <= machine_link.BATTERY_STOP:
                going.end("lost")
    going.reader.join(timeout=5.0)
    if going.why:
        raise Stop(going.why)


def all_asked(going: Run, tree: Path, head: dict) -> bool:
    """Whether every test bundle, or every class asked for, had a test that began:
    Xcode says nothing red of one it did not find or could not load."""
    asked = head["only"] or [p.name for p in (tree / "ios").glob("*Tests") if p.is_dir()]
    return all(any(name == a or name.startswith(a + "/") for name in going.ran) for a in asked)


def receive_packages(ear: Ear, folder: Path, base: Path, total: str) -> None:
    """The tar of the packages that follows the bundle, unpacked into a folder
    named by its checksum, which the project's code never sees."""
    line = ear.line()
    while line == b".":
        line = ear.line()
    size = json.loads(line).get("packages")
    if type(size) is not int or not 0 < size <= MOST_BYTES:
        raise Stop("unclear")
    path = folder / "in.tar"
    ear.into(path, size)
    packages = machine_watch.real_folder(base, "packages")
    spare = packages / (".new-" + folder.name)
    spare.mkdir(mode=0o700)
    machine_projects.unpack(path, spare, total)
    machine_watch.remove(base, "packages", total)
    os.replace(str(spare), str(packages / total))
    path.unlink()


def _real_file(tree: Path, name: str) -> Path:
    """`tree/name`, a file of the checked-out tree with no link on the way."""
    path = tree / name
    if os.path.realpath(str(path)) != os.path.join(os.path.realpath(str(tree)), name) \
            or not path.is_file():
        raise Stop("unclear")
    return path


def _prepared(tree: Path, box: Path, base: Path, head: dict, tag: str) -> None:
    """The declaration of the checked-out tree, its packages beside it, and the
    command and environment of the walled run, put into `head`."""
    with open(_real_file(tree, machine_projects.FILE), "rb") as handle:
        text = handle.read(machine_projects.MOST_BYTES + 1).decode("utf-8")
    found = machine_projects.declared(text, head["run"])
    if found["needs"] != head["needs"] or head["variant"] not in found["variants"] \
            or set(head["names"]) & set(found["here"]) \
            or bool(found["packages"]) != bool(head["packages"]):
        raise Stop("unclear")
    _real_file(tree, found["command"][1])
    if head["packages"]:
        kept, clone = base / "packages" / head["packages"], tree / "node_modules"
        if os.path.lexists(str(clone)) or kept.is_symlink() or not kept.is_dir():
            raise Stop("unclear")
        os.utime(str(kept))  # used now
        subprocess.run(["/bin/cp", "-cR", str(kept), str(clone)], env=tool_env(),
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=True, timeout=300)
        if machine_projects.checksum(clone) != head["packages"]:
            machine_watch.remove(base, "packages", head["packages"])
            raise Stop("unclear")
    # Git runs outside the wall: it must never read what the project could write.
    machine_watch.remove(box, "tree", ".git")
    own = {name: box / name for name in ("home", "tmp", "line")}
    own.update((name, box / ("folder-%d" % at)) for at, name in enumerate(found["folders"]))
    for path in own.values():
        path.mkdir(mode=0o700, exist_ok=True)
    env = tool_env(HOME=str(own["home"]), CFFIXED_USER_HOME=str(own["home"]),
                   TMPDIR=str(own["tmp"]) + "/", DARK_ARMY_RUN_TAG=tag,
                   DARK_ARMY_SUITE_LOCK=str(own["line"] / "suite.lock"),
                   **{name: str(own[name]) for name in found["folders"]})
    if head["needs"].get("chrome"):
        machine_wall.chrome_script(box / "chrome")
        env["CHROME_PATH"] = str(box / "chrome")
    jobs = max(1, min(4, (os.cpu_count() or 1) // 3))
    argv = machine_projects.command(found, head["variant"], jobs, head["names"])
    head.update(env=env, argv=[find("node"), *argv[1:]])


def _run_folder(base: Path, name: str) -> tuple:
    """A new run folder with its held lock, and inside it `box`: all the wall
    opens, so the lock itself is out of a project's reach."""
    machine_watch.real_folder(base, "runs")
    folder = base / "runs" / name
    folder.mkdir(mode=0o700)
    lock = _locked(folder / "lock")
    (folder / "box").mkdir(mode=0o700)
    return folder, folder / "box", lock


def look(head: dict, ear: Ear) -> None:
    """What a project would need here: no project, and only our own checks."""
    base = home().resolve()
    folder, box, lock = _run_folder(base, secrets.token_hex(8))
    try:
        found, _wall = probe(head["needs"], base, box)
        say(looked=found,
            secrets=machine_wall.possible_secrets(os.path.expanduser("~")))
    finally:
        clear(folder)
        if lock is not None:
            os.close(lock)


def run_project(head: dict, ear: Ear) -> None:
    """One run of another project's checks, behind the wall."""
    base = home().resolve()
    if not machine_watch.plain_repo(base):
        raise Stop("not_ready")
    machine_watch.real_folder(base, "runs")
    if sweep():
        raise Stop("busy")
    folder, box, lock = _run_folder(base, head["id"])
    tree, tag, going = box / "tree", secrets.token_hex(16), None
    chrome = head["needs"].get("chrome") is True
    try:
        if chrome:
            clear_chrome()
        found, wall = probe(head["needs"], base, box)
        missing = [word for _thing, word in found if word]
        if missing:
            stop = Stop(missing[0])
            stop.missing = missing
            raise stop
        quiet()
        seen = set(git("rev-list", "--all").split())
        kept = base / "packages" / head["packages"]
        have = bool(head["packages"]) and kept.is_dir() and not kept.is_symlink()
        say(ready=True, have=next((c for c in head["known"] if c in seen), ""), packages=have)
        receive(ear, folder, "refs/runs/" + head["id"])
        if head["packages"] and not have:
            receive_packages(ear, folder, base, head["packages"])
        git("worktree", "add", "-q", "--detach", str(tree), head["commit"], umask=OPEN)
        ids = git("--git-dir", str(tree / ".git"), "rev-parse", "HEAD", "HEAD^{tree}").split()
        if ids != [head["commit"], head["tree"]] or tree_of(tree) != head["tree"]:
            raise Stop("unclear")
        keep(head["commit"])
        head["wall"] = wall
        _prepared(tree, box, base, head, tag)
        began, cut = time.monotonic(), []

        def lost() -> None:
            cut.append(True)
            if going is not None:
                going.end("lost")
        threading.Thread(target=ear.listen, args=(lost,), daemon=True).start()
        going = Run(tree, folder, head)
        if cut:
            going.end("lost")
        follow(going, head["until"], None)
        code = going.proc.returncode
        # From here nothing in the run's folder is read or run, only deleted.
        said = machine_projects.answer(going.said, head["names"], head["variant"], code)
        if said is None:
            raise Stop("unclear")
        say(done=True, code=code, seconds=int(time.monotonic() - began), ids=ids, **said)
    finally:
        if going is not None:
            going.end()
        machine_wall.end_strays("/runs/%s/" % head["id"], tag)
        clear(folder)
        if chrome:
            clear_chrome()
        with contextlib.suppress(Stop, OSError, subprocess.SubprocessError):
            if machine_watch.plain_repo(base):
                git("update-ref", "-d", "refs/runs/" + head["id"])
        if lock is not None:
            os.close(lock)


def run(head: dict, ear: Ear) -> None:
    if head["kind"] == "project":
        run_project(head, ear)
        return
    ready(head)
    machine_watch.real_folder(home().resolve(), "tmp")
    seen = set(git("rev-list", "--all").split())
    answer = {"ready": True, "have": next((c for c in head["known"] if c in seen), "")}
    if head["digest"]:
        answer["digest"] = digest((home() / ".venv").resolve())
    folder = home() / "runs" / head["id"]
    folder.mkdir(mode=0o700)
    lock = _locked(folder / "lock")
    tree = folder / "tree"
    going = None
    try:
        say(**answer)
        receive(ear, folder, "refs/runs/" + head["id"])
        git("worktree", "add", "-q", "--detach", str(tree), head["commit"],
            umask=OPEN)
        ids = [head["commit"], head["tree"]]

        def here() -> list:
            return git("--git-dir", str(tree / ".git"), "rev-parse", "HEAD", "HEAD^{tree}").split()
        if here() != ids or tree_of(tree) != head["tree"]:
            raise Stop("unclear")
        keep(head["commit"])
        began = time.monotonic()
        swift, base, cut = head["kind"] != "host", home().resolve(), []
        if swift:
            mirror(tree, base, "swift", "tree")

        def lost() -> None:
            cut.append(True)
            if going is not None:
                going.end("lost")
        threading.Thread(target=ear.listen, args=(lost,), daemon=True).start()
        going = Run(shared("tree") if swift else tree, folder, head)
        if cut:
            going.end("lost")

        def built() -> None:
            if swift:
                machine_watch.remove(base, "swift", head["kind"], BUILDING)
        follow(going, head["until"], built)
        code = going.proc.returncode
        if swift and code and not going.ran:
            if code in (1, 65):  # it ended by itself
                built()
            raise Stop("not_built" if going.uncompiled else "not_started")
        built()
        if going.strange or going.open \
                or head["kind"] == "phone" and not all_asked(going, tree, head) \
                or swift and not (tree_of(tree) == head["tree"] and holds(tree, shared("tree"))):
            raise Stop("unclear")
        if code == 65 and going.names:  # Xcode's word for red tests
            code = 1
        say(done=True, code=code, names=going.names,
            seconds=int(time.monotonic() - began), ids=here(), **going.counts())
    finally:
        if going is not None:
            going.end()
            if head["kind"] != "host":
                end_strays(shared_mark())
        clear(folder)
        with contextlib.suppress(Stop, OSError, subprocess.SubprocessError):
            if machine_watch.plain_repo(home().resolve()):  # the tests were here
                git("update-ref", "-d", "refs/runs/" + head["id"])
        if lock is not None:
            os.close(lock)


# --- preparing ------------------------------------------------------------------------------


def make_home() -> Path:
    """`~/.dark-army-tests`, a link to a folder Spotlight leaves alone."""
    base = home()
    if not os.path.lexists(str(base)):
        real = base.with_name(".dark-army-tests.noindex")
        real.mkdir(mode=0o700, exist_ok=True)
        base.symlink_to(real.name)
    if machine_watch.own_folder() is None:
        raise Stop("not_ready")
    base.resolve().chmod(0o700)
    for name in ("runs", "venvs"):
        machine_watch.real_folder(base.resolve(), name)
    return base


def stamp_of(texts: list) -> str:
    return hashlib.sha256(b"\0".join(texts)).hexdigest()


def pip(argv: list, ear_gone: list) -> None:
    proc = subprocess.Popen(argv, env=tool_env(
        PIP_DISABLE_PIP_VERSION_CHECK="1", PIP_CONFIG_FILE="/dev/null", PIP_NO_CACHE_DIR="1"),
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True)
    while proc.poll() is None:
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=0.2)
        if ear_gone:
            with contextlib.suppress(ProcessLookupError):  # it just ended
                os.killpg(proc.pid, signal.SIGKILL)
            raise Stop("lost")
    if proc.returncode:
        raise Stop("tools")


def prepare(head: dict, ear: Ear) -> None:
    if (machine_watch.disk_gb() or 0) < PREPARE_GB:
        raise Stop("disk")
    interpreter = python()
    if not interpreter:
        raise Stop("not_ready")
    base = make_home()
    repo = base / "repo.git"
    if not machine_watch.plain_repo(base.resolve()):
        new_repo(base.resolve())
    if sweep():
        raise Stop("busy")
    new_repo(base.resolve())  # all of it is sent, so nothing damaged stays
    say(ready=True, have="")
    receive(ear, base, "refs/heads/main")
    say(beat=True, step="tools", percent=40)
    gone: list = []
    threading.Thread(target=ear.listen, args=(lambda: gone.append(True),),
                     daemon=True).start()
    stop = threading.Event()

    def beats() -> None:
        while not stop.wait(BEAT):
            say(beat=True, step="tools", percent=60)
    threading.Thread(target=beats, daemon=True).start()
    try:
        texts = [subprocess.run([GIT, "-C", str(repo), "show", "refs/heads/main:" + p],
                                env=git_env(), stdout=subprocess.PIPE, check=True).stdout
                 for p in REQUIREMENTS]
        stamp, link = stamp_of(texts), base / ".venv"
        fresh = base / "venvs" / ("%s-%d" % (stamp[:12], time.time()))
        # At its last path from the start: its programs name it.
        pip([interpreter, "-m", "venv", str(fresh)], gone)
        wanted = fresh / "wanted"
        wanted.mkdir()
        for path, text in zip(REQUIREMENTS, texts):
            (wanted / Path(path).name).write_bytes(text)
        pip([str(fresh / "bin/python"), "-m", "pip", "install", "-q", "--no-compile",
             "-r", str(wanted / Path(REQUIREMENTS[-1]).name)], gone)
        (fresh / STAMP).write_text(stamp + "\n", encoding="utf-8")
        if link.is_dir() and not link.is_symlink():
            link.rename(base / "venvs" / ("old-%d" % time.time()))
        spare = base / ".venv.new"
        machine_watch.remove(base.resolve(), spare.name)
        spare.symlink_to(os.path.join("venvs", fresh.name))
        os.replace(str(spare), str(link))
        for old in os.listdir(str(base / "venvs")):
            if old != fresh.name:
                machine_watch.remove(base.resolve(), "venvs", old)
        try:  # what earlier runs left; no run is there now
            git("gc", "-q", "--prune=now", timeout=600)
        except (Stop, subprocess.SubprocessError):
            pass
        say(done=True, digest=digest(fresh), stamp=stamp)
    finally:
        stop.set()


# --- the door ----------------------------------------------------------------------------------


def valid(head) -> bool:
    if not isinstance(head, dict) \
            or head.get("do") not in ("check", "prepare", "run", "look"):
        return False
    if head["do"] == "look":
        return machine_projects.valid_needs(head.get("needs")) and "node" in head["needs"]
    if head["do"] != "run":
        return True
    known, asleep = head.get("known"), head.get("asleep")
    return bool(
        _RUN.fullmatch(str(head.get("id"))) and _COMMIT.fullmatch(str(head.get("commit")))
        and _COMMIT.fullmatch(str(head.get("tree"))) and isinstance(head.get("stamp"), str)
        and isinstance(known, list) and isinstance(asleep, list)
        and all(_ASLEEP.fullmatch(str(n)) for n in asleep)
        and type(head.get("workers")) is int and 2 <= head["workers"] <= 12
        and type(head.get("most")) is int and 1 <= head["most"] <= 4
        and isinstance(head.get("digest"), bool)
        and (_valid_project(head) if head.get("kind") == "project" else _valid_swift(head)))


def _valid_project(head: dict) -> bool:
    names, needs = head.get("names"), head.get("needs")
    return bool(
        head.get("project") in machine_projects.SWITCHED_ON and head["most"] == 1
        and machine_projects.NAME.fullmatch(str(head.get("run")))
        and machine_projects.VARIANT.fullmatch(str(head.get("variant")))
        and isinstance(names, list) and 1 <= len(names) <= machine_projects.MOST_NAMES
        and all(isinstance(n, str) and machine_projects.NAME.fullmatch(n) for n in names)
        and len(set(names)) == len(names)
        and (head.get("packages") == "" or _SUM.fullmatch(str(head.get("packages"))))
        and machine_projects.valid_needs(needs) and "node" in needs)


def _valid_swift(head: dict) -> bool:
    """Every word of these ends in a shell's text, so each is of a closed
    alphabet."""
    only, phone = head.get("only"), head.get("phone")
    return bool(
        head.get("kind") in KINDS and isinstance(only, list) and len(only) <= 200
        and all(isinstance(n, str) and _CLASS.fullmatch(n) for n in only)
        and (head["kind"] == "host" or _XCODE.fullmatch(str(head.get("xcode"))))
        and (head["kind"] != "phone" or isinstance(phone, list) and len(phone) == 2
             and _PHONE.fullmatch(str(phone[0])) and _RUNTIME.fullmatch(str(phone[1]))))


def main() -> None:
    os.umask(0o077)
    signal.signal(signal.SIGHUP, signal.SIG_IGN)  # the input's end is what counts
    ear, until = Ear(), time.monotonic() + RUN_MOST
    try:
        head = json.loads(ear.line())
        if not valid(head):
            raise Stop("unclear")
        head["until"] = until
        if head["do"] == "check":
            say(facts=facts())
        else:
            base = make_home() if head["do"] == "prepare" else machine_watch.own_folder()
            if base is None:
                raise Stop("not_ready")
            if (machine_watch.disk_gb() or 0) < machine_watch.ROOM_GB:
                machine_watch.clear_up(False)
            there = machine_watch.hold_room(base, fcntl.LOCK_SH, ROOM_WAIT)
            if there is None:
                raise Stop("busy")
            try:
                {"prepare": prepare, "look": look}.get(head["do"], run)(head, ear)
            finally:
                os.close(there)
                with contextlib.suppress(OSError):
                    machine_watch.clear_up(False)
    except Stop as stop:
        why, missing = str(stop), getattr(stop, "missing", [])
    except (OSError, ValueError, subprocess.SubprocessError):
        why, missing = "unclear", []
    else:
        return
    try:
        say(no=why, **({"missing": missing} if missing else {}))
    except OSError:  # nobody hears it
        sys.exit(1)
