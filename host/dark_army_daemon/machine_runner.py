"""Sent to a testing machine and run there: look it over, prepare it, test one
exact commit on it (`docs/testing-machines.md`). Never run on this Mac.

Standard library only, Python 3.9: it runs under the other Mac's own
`/usr/bin/python3`, after the text of `machine_watch.py`. Everything it keeps is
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
import select
import shutil
import signal
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

if __package__:
    from . import machine_watch
else:
    import machine_watch

SILENT = 30.0
BEAT = 5.0
LOOK = 1.0
GIT = "/usr/bin/git"
MOST_BYTES = 500 * 1024 * 1024
#: Free gigabytes a run needs, and a preparation.
RUN_GB, PREPARE_GB = 10, 20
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
_LAST = re.compile(r"^=* ?\d+ (?:passed|failed|skipped|error|deselected|xfailed|xpassed)")


class Stop(Exception):
    """Nothing further happens here; its text is the word for why."""


def home() -> Path:
    return Path(os.path.expanduser("~")) / ".dark-army-tests"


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
        with open(path, "wb") as out:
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


def git(*args: str, **kwargs) -> str:
    done = subprocess.run(
        [GIT, "-c", "core.hooksPath=/dev/null", "-C",
         str(home() / "repo.git"), *args],
        env=tool_env(GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1",
                     GIT_TERMINAL_PROMPT="0"),
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        timeout=kwargs.get("timeout", 120), umask=kwargs.get("umask", -1))
    if done.returncode:
        raise Stop("not_ready")
    return done.stdout.decode("utf-8", "replace").strip()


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


def facts() -> dict:
    """What the checks of a new machine look at."""
    settings = machine_watch.said("/usr/bin/pmset", "-g", "custom")
    charger = settings.split("AC Power:", 1)[-1].split("Battery Power:", 1)[0]
    never = re.search(r"^ *sleep +0\b", charger, re.M)
    kept = re.search(r"SleepDisabled\s+1\b", machine_watch.said("/usr/bin/pmset", "-g"))
    charging, _percent = machine_watch.power()
    groups = machine_watch.said("/usr/bin/id", "-Gn").split()
    return {"admin": "admin" in groups, "screen": machine_watch.on_screen(),
            "xcode": bool(machine_watch.said("/usr/bin/xcrun", "--find", "xctest").strip()),
            "python": bool(python()), "node": bool(find("node")),
            "ruby": bool(find("ruby")), "disk_gb": machine_watch.disk_gb(),
            "awake": bool(never or kept), "charging": charging,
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


def end_strays(run: str) -> None:
    """End this login's programs that name the run's own folder."""
    listed = machine_watch.said("/bin/ps", "-x", "-U", str(os.getuid()), "-o", "pid=,command=")
    for line in listed.splitlines():
        pid, _, command = line.strip().partition(" ")
        if "/runs/%s/" % run in command and pid.isdigit() and int(pid) != os.getpid():
            try:
                os.kill(int(pid), signal.SIGKILL)
            except OSError:
                pass


def clear(folder: Path) -> None:
    end_strays(folder.name)
    shutil.rmtree(str(folder), ignore_errors=True)


def sweep() -> int:
    """Clear what an ended run left; answer how many runs go on now."""
    going = 0
    with os.scandir(str(home() / "runs")) as found:
        entries = [e for e in found if _RUN.match(e.name)]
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
        git("worktree", "prune")
    return going


# --- one run -----------------------------------------------------------------------------


def ready(head: dict) -> None:
    """Raise the word for why not, in the order that is cheapest to put right."""
    base = home()
    if not (base / "repo.git").is_dir() or not os.access(str(base / ".venv/bin/pytest"), os.X_OK):
        raise Stop("not_ready")
    (base / "runs").mkdir(mode=0o700, exist_ok=True)
    going = sweep()
    if going >= head["most"]:
        raise Stop("busy")
    try:
        stamp = (base / ".venv" / STAMP).read_text(encoding="utf-8").strip()
    except OSError:
        stamp = ""
    if stamp != head["stamp"] or not all(map(find, ("node", "ruby"))) \
            or not machine_watch.said("/usr/bin/xcrun", "--find", "swiftc").strip():
        raise Stop("not_ready")
    if (machine_watch.disk_gb() or 0) < RUN_GB:
        raise Stop("disk")
    if machine_watch.power()[0] is not True:
        raise Stop("unplugged")
    if not machine_watch.on_screen():
        raise Stop("signed_out")
    if machine_watch.thermal() in ("hot", "critical"):
        raise Stop("hot")
    if not going:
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
    git("fetch", "-q", "--no-tags", "--force", str(path), "refs/heads/run:" + ref,
        timeout=300)
    path.unlink()


def keep(commit: str) -> None:
    """The last commits stay, so the next copy is a small one."""
    git("update-ref", "refs/kept/%d" % time.time_ns(), commit)
    refs = git("for-each-ref", "--format=%(refname)", "refs/kept").split()
    for ref in refs[:-KEPT]:
        git("update-ref", "-d", ref)


def testing(tree: Path, folder: Path, head: dict) -> tuple:
    """The command there is, and its small clean environment. A name that
    changes what a test sees does not belong here: `DARK_ARMY_ANALYTICS` is
    left out, for no test reads the file that holds a real key."""
    env = tool_env(DARK_ARMY_SUITE_LOCK=str(folder / "line" / "suite.lock"),
                   PYTHONPYCACHEPREFIX=str(folder / "pycache"))
    if head["asleep"]:
        env["DARK_ARMY_TOOLING_ASLEEP"] = " ".join(head["asleep"])
    env["DARK_ARMY_BUDGET_ELSEWHERE"] = "1"  # judged where main and the limits are
    (folder / "line").mkdir()
    return (["/usr/bin/caffeinate", "-i", "/usr/bin/nice", "-n", "10",
             "/usr/bin/python3", str(tree / "tools/suite_lock.py"), "--",
             str(home() / ".venv/bin/pytest"), "-q", "-n", str(head["workers"]),
             "-p", "no:cacheprovider"], env)


class Run:
    """The tests while they go."""

    def __init__(self, tree: Path, folder: Path, head: dict) -> None:
        argv, env = testing(tree, folder, head)
        self.percent, self.last, self.names, self.why = 0, "", [], ""
        self.proc = subprocess.Popen(argv, cwd=str(tree / "host"), env=env,
                                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, start_new_session=True,
                                     umask=OPEN)
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()

    def read(self) -> None:
        for raw in iter(lambda: self.proc.stdout.readline(1 << 16), b""):
            line = raw.decode("utf-8", "replace").rstrip()
            found = _PERCENT.search(line)
            if found:
                self.percent = min(100, int(found.group(1)))
            elif line.startswith(("FAILED ", "ERROR ")) and "::" in line:
                name = line.split(" ", 1)[1].split(" - ", 1)[0]
                if len(self.names) < NAMED and name not in self.names:
                    self.names.append(name[:500])
            elif _LAST.match(line):
                self.last = line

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
        def number(words: str) -> int:
            return sum(int(n) for n in re.findall(r"(\d+) (?:%s)\b" % words, self.last))
        return {"passed": number("passed"), "failed": number("failed|errors?"),
                "skipped": number("skipped"), "other": number("xfailed|xpassed")}


def run(head: dict, ear: Ear) -> None:
    ready(head)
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
        if here() != ids:
            raise Stop("unclear")
        keep(head["commit"])
        began = time.monotonic()
        going = Run(tree, folder, head)
        threading.Thread(target=ear.listen, args=(lambda: going.end("lost"),),
                         daemon=True).start()
        looked = began
        while going.proc.poll() is None:
            say(beat=True, percent=going.percent)
            with contextlib.suppress(subprocess.TimeoutExpired):
                going.proc.wait(timeout=BEAT)
            if time.monotonic() - looked > 60:
                looked = time.monotonic()
                charging, percent = machine_watch.power()
                if charging is False and (percent or 0) <= 15:
                    going.end("lost")
        going.reader.join(timeout=5.0)
        if going.why:
            raise Stop(going.why)
        say(done=True, code=going.proc.returncode, names=going.names,
            seconds=int(time.monotonic() - began), ids=here(), **going.counts())
    finally:
        if going is not None:
            going.end()
        clear(folder)
        for args in (("worktree", "prune"), ("update-ref", "-d", "refs/runs/" + head["id"])):
            try:
                git(*args)
            except (Stop, OSError, subprocess.SubprocessError):
                pass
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
    base.resolve().chmod(0o700)
    for name in ("runs", "venvs"):
        (base / name).mkdir(mode=0o700, exist_ok=True)
    return base


def stamp_of(texts: list) -> str:
    return hashlib.sha256(b"\0".join(texts)).hexdigest()


def pip(argv: list, ear_gone: list) -> None:
    proc = subprocess.Popen(argv, env=tool_env(PIP_DISABLE_PIP_VERSION_CHECK="1"),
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
    if not repo.is_dir():
        subprocess.run([GIT, "init", "-q", "--bare", str(repo)], check=True,
                       env=tool_env(), stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
        git("config", "gc.auto", "0")
    if sweep():
        raise Stop("busy")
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
                                env=tool_env(), stdout=subprocess.PIPE, check=True).stdout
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
        if os.path.lexists(str(spare)):
            spare.unlink()
        spare.symlink_to(os.path.join("venvs", fresh.name))
        os.replace(str(spare), str(link))
        for old in (base / "venvs").iterdir():
            if old.name != fresh.name:
                shutil.rmtree(str(old), ignore_errors=True)
        try:  # what earlier runs left; no run is there now
            git("gc", "-q", "--prune=now", timeout=600)
        except (Stop, subprocess.SubprocessError):
            pass
        say(done=True, digest=digest(fresh), stamp=stamp)
    finally:
        stop.set()


# --- the door ----------------------------------------------------------------------------------


def valid(head) -> bool:
    if not isinstance(head, dict) or head.get("do") not in ("check", "prepare", "run"):
        return False
    if head["do"] != "run":
        return True
    known, asleep = head.get("known"), head.get("asleep")
    return bool(
        _RUN.match(str(head.get("id"))) and _COMMIT.match(str(head.get("commit")))
        and _COMMIT.match(str(head.get("tree"))) and isinstance(head.get("stamp"), str)
        and isinstance(known, list) and isinstance(asleep, list)
        and all(_ASLEEP.match(str(n)) for n in asleep)
        and type(head.get("workers")) is int and 2 <= head["workers"] <= 12
        and type(head.get("most")) is int and 1 <= head["most"] <= 4
        and isinstance(head.get("digest"), bool))


def main() -> None:
    os.umask(0o077)
    signal.signal(signal.SIGHUP, signal.SIG_IGN)  # the input's end is what counts
    ear = Ear()
    try:
        head = json.loads(ear.line())
        if not valid(head):
            raise Stop("unclear")
        if head["do"] == "check":
            say(facts=facts())
        elif head["do"] == "prepare":
            prepare(head, ear)
        else:
            run(head, ear)
    except Stop as stop:
        why = str(stop)
    except (OSError, ValueError, subprocess.SubprocessError):
        why = "unclear"
    else:
        return
    try:
        say(no=why)
    except OSError:  # nobody hears it
        sys.exit(1)
