#!/usr/bin/env python3
"""fault_box.py: a sealed throwaway copy of the code, for planted mistakes.

    python3 tools/fault_box.py prove

A box is a folder holding a copy of the tree (``w``), a home (``h``) and a
temporary folder (``t``). Everything run in it goes through ``sandbox-exec``:
it writes only inside the box, signals only programs of its own run, talks
only over loopback and to sockets inside the box, sends no Apple events,
reads nothing private and starts none of the programs that act on the Mac.
There is no option to run anything in a box without that seal, and ``prove``
tries each forbidden thing against targets it made itself.

For the tool that plants faults::

    with fault_box.make(commit=None) as box:      # one per worker
        fault_box.require_proof()                 # raises SealError
        box.write("host/dark_army_daemon/x.py", data)   # relative to the tree
        done = box.run([box.python, "-m", "pytest", ...], cwd="host",
                       timeout=600)               # done.returncode / .output

Three rules for the caller: read and write box files only through ``box.read``
and ``box.write`` (a test can leave a link that points out of the box), never
run ``git`` or ``python`` on a box folder from outside (both execute what they
find there), and write results outside the box from the outer process only.

Stdlib only and Python 3.9-compatible.
"""

from __future__ import annotations

import ctypes
import importlib.util
import json
import os
import pty
import pwd
import re
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable, Dict, List, NamedTuple, Optional, Sequence

REPO = Path(__file__).resolve().parents[1]
SANDBOX = "/usr/bin/sandbox-exec"
#: Set inside every box. `sandbox-exec` cannot nest, so a test of the seal
#: itself has nothing to prove in there.
INSIDE_ENV = "DARK_ARMY_FAULT_BOX"
#: The box's own random tag: the first half of the names it may make in
#: Claude's temporary folder (`scratch_opening`).
TAG_ENV = "DARK_ARMY_FAULT_BOX_TAG"

#: The running app's doors: hooks and HTTP, the phone, the bot, the split proxy.
APP_PORTS = (19874, 19875, 19876, 19877)
#: Below this, a port somebody outside listens on is a real service. Above it
#: the kernel hands ports to the tests' own servers.
EPHEMERAL = 49152

PRIVATE_IN_HOME = (".dark-army", ".bob-companion", ".codex", ".grok", ".ssh",
                   "Library/Keychains")
FORBIDDEN_PROGRAMS = (
    ("/bin/launchctl", ("version",)),
    ("/usr/bin/osascript", ("-e", "return 1")),
    ("/usr/bin/open", ()),
    ("/usr/bin/security", ("help",)),
    ("/usr/bin/pkill", ()),
    ("/usr/bin/killall", ()),
    ("/sbin/shutdown", ()),
)

#: Services outside the box a run may not look up: the clipboard, the
#: keychain, the phone simulators (`simctl shutdown`, `erase`), starting
#: applications and posting notifications.
SIMULATOR_SERVICE = "com.apple.CoreSimulator.CoreSimulatorService"
DENIED_SERVICES = (
    "com.apple.pasteboard.1",
    "com.apple.SecurityServer",
    "com.apple.securityd.xpc",
    SIMULATOR_SERVICE,
    "com.apple.coreservices.launchservicesd",
    "com.apple.usernoted.client",
    "com.apple.usernoted.daemon_client",
    "com.apple.usernotifications.usernotificationservice",
)

#: Left out of a copy wherever they sit; the second set only at the top.
SKIP_ANYWHERE = frozenset((
    ".git", ".dark-army", ".bob-companion", ".worktrees", ".venv",
    "__pycache__", ".pytest_cache", "node_modules", ".build",
    ".build.noindex", ".gitnexus"))
SKIP_AT_TOP = frozenset(("plans", "scout", "manual-check", "goals",
                         "security-audit"))

#: Installed, not copied: linked into a box's tree, where the seal lets a run
#: read them and write nothing.
INSTALLED = ("host/.venv", "relay-ws/node_modules")

KEEP_ENV = ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "USER", "LOGNAME", "SHELL",
            "TERM", "DEVELOPER_DIR", "SDKROOT", "CI")

#: Output kept from one run.
MAX_OUTPUT = 8 * 1024 * 1024
LOOK_EVERY = 1.0
#: A parent for boxes must be this short: a socket path has about 104 bytes.
SHORT_PARENT = 40


class SealError(RuntimeError):
    """The seal cannot be applied, or something got through it."""


class RunResult(NamedTuple):
    returncode: int
    timed_out: bool
    output: bytes


class Proof(NamedTuple):
    ok: bool
    lines: List[str]


def _load_suite_lock():
    name = "dark_army_fault_box_suite_lock"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            name, str(Path(__file__).resolve().parent / "suite_lock.py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


# --- the profile --------------------------------------------------------------

def _quoted(path: str) -> str:
    return '"%s"' % str(path).replace("\\", "\\\\").replace('"', '\\"')


def real_home() -> str:
    """The person's home by the user database, not by ``$HOME``."""
    return pwd.getpwuid(os.getuid()).pw_dir


def private_rules(home: str) -> str:
    home = os.path.abspath(home)
    homes = {home, os.path.realpath(home)}
    parts = []
    for base in sorted(homes):
        for name in PRIVATE_IN_HOME:
            path = os.path.join(base, name)
            for each in sorted({path, os.path.realpath(path)}):
                parts.append("(subpath %s)" % _quoted(each))
        # `.claude`, `.claude.json` and their kin.
        parts.append('(regex #"^%s/\\.claude")' % re.escape(base))
    parts.append('(subpath "/Library/Keychains")')
    paths = " ".join(parts)
    return ("(deny file-read* file-write* %s)\n"
            "(deny network-outbound %s)" % (
                paths, " ".join(p for p in parts if p.startswith("(subpath"))))


# The two openings in the seal, approved by the person on 26 Dec 2026 so that
# every protected test can run sealed. Nothing else is opened.

def claude_scratch() -> str:
    """The real temporary folder Claude sessions use."""
    return "/private/tmp/claude-%d" % os.getuid()


def settings_opening(home: str) -> str:
    """That ``home``'s settings file exists may be seen; it is never read."""
    path = os.path.join(os.path.abspath(home), ".dark-army", "preferences.json")
    return "(allow file-read-metadata (literal %s))" % _quoted(path)


def _regex_text(text: str) -> str:
    return re.sub(r'([.^$*+?()\[\]{}|\\])', r'\\\1', text)


def scratch_opening(root: str, tag: str) -> List[str]:
    """New ``close-out-test-<tag><16 hex>`` folders may be made in ``root``,
    and nothing else in it may change. ``tag`` is one box's random 16 hex, so a
    folder another program makes, before or during a run, is not covered. A
    test folder that is there already is refused again, by name, after the
    opening. A folder that cannot be listed opens nothing."""
    if not re.fullmatch(r"[0-9a-f]{16}", tag):
        raise SealError("not a box tag: %r" % tag)
    try:
        names = os.listdir(root)
    except FileNotFoundError:
        names = []
    except OSError:
        return []
    # The seal matches without regard to case (measured), so this must too.
    pattern = re.compile(r"close-out-test-[0-9a-f]{32}", re.IGNORECASE)
    top = "^%s/close-out-test-%s%s" % (_regex_text(root), tag, "[0-9a-f]" * 16)
    rules = ['(allow file-write* (regex #"%s(/|$)"))' % top,
             # A folder, never a file or a link of that name.
             '(deny file-write-create (require-all (regex #"%s$")'
             ' (require-not (vnode-type DIRECTORY))))' % top]
    old = sorted(n for n in names if pattern.fullmatch(n))
    if old:
        rules.append("(deny file-write* %s)" % " ".join(
            "(subpath %s)" % _quoted(os.path.join(root, n)) for n in old))
    return rules


def profile_text(root: str, *, tag: Optional[str] = None,
                 homes: Sequence[str] = (),
                 ports: Sequence[int] = (),
                 scratch_roots: Sequence[str] = ()) -> str:
    """The seal for the box at ``root`` (a real path). ``homes``, ``ports`` and
    ``scratch_roots`` are stand-ins of ``prove``'s: each gets the same refusals
    and openings as the real one."""
    box = "(subpath %s)" % _quoted(root)
    lines = [
        "(version 1)",
        "(allow default)",
        "(deny file-write*)",
        "(allow file-write* %s (literal \"/dev/null\") (literal \"/dev/tty\")"
        " (literal \"/dev/ptmx\") (literal \"/dev/dtracehelper\")"
        " (regex #\"^/dev/fd/\"))" % box,
        # A terminal the run opened itself, never somebody else's.
        "(allow pseudo-tty)",
        "(allow file-read* file-write* file-ioctl (require-all"
        " (regex #\"^/dev/ttys[0-9]+$\")"
        " (extension \"com.apple.sandbox.pty\")))",
        # `allow default` would let somebody else's terminal be opened to
        # read what is typed into it, and resized. After the allow above: a
        # plain deny before it breaks the run's own terminals.
        "(deny file-read-data file-write* file-ioctl (require-all"
        " (regex #\"^/dev/ttys[0-9]+$\")"
        " (require-not (extension \"com.apple.sandbox.pty\"))))",
        "(deny signal)",
        "(allow signal (target same-sandbox))",
        "(deny network*)",
        "(allow network-bind network-inbound (local ip \"localhost:*\"))",
        "(allow network-outbound (remote ip \"localhost:*\"))",
        "(allow network-bind network-inbound (local unix-socket %s))" % box,
        "(allow network-outbound (remote unix-socket %s))" % box,
    ]
    # "localhost" is every address of this Mac, so these cover the LAN one too.
    for port in sorted(set(APP_PORTS) | set(ports)):
        lines.append("(deny network-outbound (remote ip \"localhost:%d\"))" % port)
    for port in APP_PORTS:
        lines.append("(deny network-bind (local ip \"localhost:%d\"))" % port)
    lines += [
        "(deny appleevent-send)",
        "(deny lsopen)",
        "(deny job-creation)",
        "(deny user-preference-write)",
        "(deny mach-lookup %s (xpc-service-name \"%s\"))" % (
            " ".join("(global-name \"%s\")" % n for n in DENIED_SERVICES),
            SIMULATOR_SERVICE),
    ]
    for home in (real_home(),) + tuple(homes):
        lines.append(private_rules(home))
    lines.append("(deny process-exec %s)" % " ".join(
        "(literal %s)" % _quoted(path) for path, _ in FORBIDDEN_PROGRAMS))
    # `ps` is setuid, which a sandbox refuses to start. It only lists, and the
    # tests of the suite queue need it.
    lines.append("(allow process-exec (literal \"/bin/ps\") (with no-sandbox))")
    # Last, so that they open exactly these through the refusals above.
    for home in (real_home(),) + tuple(homes):
        lines.append(settings_opening(home))
    if tag is not None:  # without one, nothing there opens
        for folder in (claude_scratch(),) + tuple(scratch_roots):
            lines += scratch_opening(folder, tag)
    return "\n".join(lines) + "\n"


def _only_warnings(text: str) -> bool:
    """Whether every line is an `lsof` warning, or the indented rest of one."""
    lines = [line for line in text.splitlines() if line.strip()]
    return all(line.startswith("lsof: WARNING:")
               or (at > 0 and line[:1].isspace()) for at, line in enumerate(lines))


def listening_ports() -> List[int]:
    """Ports below the ephemeral range that some program on this Mac listens
    on now: real services a planted mistake must not reach. Raises when they
    cannot be listed: an empty answer would drop their refusals."""
    try:
        done = subprocess.run(
            ["/usr/sbin/lsof", "-nP", "-iTCP", "-sTCP:LISTEN", "-Fn"],
            capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as error:
        raise SealError("the listening ports cannot be listed: %s" % error)
    # `lsof` exits 1 and says nothing at all when nothing listens, or only
    # warns of a disk it cannot look at.
    nothing = (done.returncode == 1 and not done.stdout.strip()
               and _only_warnings(done.stderr))
    if done.returncode != 0 and not nothing:
        raise SealError("the listening ports cannot be listed (lsof exit %s): %s"
                        % (done.returncode, done.stderr.strip()[-500:]))
    ports = set()
    for line in done.stdout.splitlines():
        tail = line.rpartition(":")[2]
        if line.startswith("n") and tail.isdigit() and int(tail) < EPHEMERAL:
            ports.add(int(tail))
    return sorted(ports)


# --- the copy -----------------------------------------------------------------

def _git_env() -> Dict[str, str]:
    """No inherited ``GIT_DIR``, hook, template or global setting."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    return env


def _git(cwd: Path, *args: str) -> bytes:
    done = subprocess.run(["git", "-C", str(cwd)] + list(args),
                          env=_git_env(), capture_output=True)
    if done.returncode:
        raise RuntimeError("git %s failed: %s" % (
            args[0], done.stderr.decode("utf-8", "replace").strip()))
    return done.stdout


def _skipped(rel: str) -> bool:
    parts = rel.split("/")
    return (parts[0] in SKIP_AT_TOP
            or any(part in SKIP_ANYWHERE for part in parts)
            or parts[:2] == [".claude", "worktrees"])


def _source_files(source: Path) -> List[str]:
    """What a fresh checkout plus the uncommitted work would hold; a folder
    that is no repository is walked."""
    if (source / ".git").exists():
        raw = _git(source, "ls-files", "-z", "--cached", "--others",
                   "--exclude-standard")
        names = [os.fsdecode(n) for n in raw.split(b"\0") if n]
    else:
        names = []
        for folder, subfolders, files in os.walk(source):
            base = os.path.relpath(folder, source)
            links = [d for d in subfolders
                     if os.path.islink(os.path.join(folder, d))]
            subfolders[:] = [d for d in subfolders if d not in links
                             and d not in SKIP_ANYWHERE]
            for name in files + links:
                names.append(os.path.normpath(os.path.join(base, name)))
    return [n for n in names if not _skipped(n)]


def _clone(source: str, target: str) -> None:
    """A copy-on-write clone (what ``cp -c`` does), else an ordinary copy."""
    libc = ctypes.CDLL(None, use_errno=True)
    clonefile = getattr(libc, "clonefile", None)
    if clonefile is None or clonefile(os.fsencode(source), os.fsencode(target), 0):
        shutil.copy2(source, target)


def _copy_tree(source: Path, tree: Path) -> None:
    made = set()
    for name in _source_files(source):
        origin, target = os.path.join(source, name), os.path.join(tree, name)
        try:
            info = os.lstat(origin)
        except FileNotFoundError:
            continue  # tracked and deleted
        parent = os.path.dirname(target)
        if parent not in made:
            os.makedirs(parent, exist_ok=True)
            made.add(parent)
        if stat.S_ISLNK(info.st_mode):
            os.symlink(os.readlink(origin), target)
        elif stat.S_ISREG(info.st_mode):
            _clone(origin, target)


def _archive_tree(source: Path, commit: str, tree: Path) -> None:
    sha = _git(source, "rev-parse", "--verify", "--end-of-options",
               commit + "^{commit}").decode().strip()
    with tempfile.TemporaryFile() as archive:
        done = subprocess.run(["git", "-C", str(source), "archive",
                               "--format=tar", sha], env=_git_env(),
                              stdout=archive, stderr=subprocess.PIPE)
        if done.returncode:
            raise RuntimeError("git archive failed: %s"
                               % done.stderr.decode("utf-8", "replace"))
        archive.seek(0)
        subprocess.run(["/usr/bin/tar", "-x", "-C", str(tree)], stdin=archive,
                       check=True)


def _fresh_repository(tree: Path) -> None:
    _git(tree, "init", "-q", "--template=")
    _git(tree, "add", "-A", "-f")
    _git(tree, "-c", "user.name=fault-box", "-c", "user.email=fault-box@localhost",
         "-c", "commit.gpgsign=false", "-c", "core.hooksPath=" + os.devnull,
         "commit", "-q", "--allow-empty", "-m", "box")


def find_python(source: Path = REPO) -> str:
    """The suite's interpreter, used where it is: this checkout's
    ``host/.venv``, else the main checkout's, else the running one."""
    candidates = [source / "host" / ".venv" / "bin" / "python"]
    if (source / ".git").exists():
        try:
            common = os.fsdecode(_git(source, "rev-parse", "--git-common-dir")).strip()
            candidates.append((source / common).resolve().parent
                              / "host" / ".venv" / "bin" / "python")
        except (OSError, RuntimeError):
            pass
    for path in candidates:
        if path.exists():
            return str(path)  # never resolved: the venv is found by this path
    return sys.executable


# --- the box ------------------------------------------------------------------

def _short_parent() -> str:
    here = os.path.realpath(tempfile.gettempdir())
    return here if len(here) <= SHORT_PARENT else os.path.realpath("/tmp")


def _remove_folder(root: str, identity: "tuple[int, int]") -> bool:
    """Delete a folder this process made, and only that one. Links are never
    followed."""
    try:
        info = os.lstat(root)
    except OSError:
        return True
    if not stat.S_ISDIR(info.st_mode) or (info.st_dev, info.st_ino) != identity:
        return False
    shutil.rmtree(root, ignore_errors=True)
    if os.path.lexists(root):
        # A test can leave a folder it may not write into.
        for folder, subfolders, _ in os.walk(root):
            for each in [folder] + [os.path.join(folder, d) for d in subfolders]:
                try:
                    mode = os.lstat(each).st_mode
                    if stat.S_ISDIR(mode):
                        os.chmod(each, stat.S_IMODE(mode) | 0o700)
                except OSError:
                    pass
        shutil.rmtree(root, ignore_errors=True)
    return not os.path.lexists(root)


def _remove_test_folders(tag: str) -> None:
    """A test ended half way leaves its folder in Claude's temporary folder.
    Only real folders named with this box's tag go; no link is followed."""
    root = claude_scratch()
    pattern = re.compile(r"close-out-test-%s[0-9a-f]{16}" % tag, re.IGNORECASE)
    try:
        names = os.listdir(root)
    except OSError:
        return
    for name in names:
        if pattern.fullmatch(name):
            path = os.path.join(root, name)
            try:
                info = os.lstat(path)
            except OSError:
                continue
            _remove_folder(path, (info.st_dev, info.st_ino))  # folders only


class Box:
    """One sealed folder. Made by ``make``; ``close`` removes it."""

    def __init__(self, root: str, python: str) -> None:
        self.root = Path(root)
        self.tree = self.root / "w"
        self.home = self.root / "h"
        self.tmp = self.root / "t"
        self.python = python
        self.tag = secrets.token_hex(8)
        info = os.lstat(root)
        self._identity = (info.st_dev, info.st_ino)
        self._ports = listening_ports()
        self._ending = threading.Event()
        self._active = 0

    def __enter__(self) -> "Box":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def profile(self, *, homes: Sequence[str] = (),
                ports: Sequence[int] = (),
                scratch_roots: Sequence[str] = ()) -> str:
        return profile_text(str(self.root), tag=self.tag, homes=homes,
                            ports=list(self._ports) + list(ports),
                            scratch_roots=scratch_roots)

    def env(self, extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        env = {k: os.environ[k] for k in KEEP_ENV if k in os.environ}
        env.update(extra or {})
        # A run's own temporary folder is this one (`tools/run_tmp.py`): equal
        # values tell the suite to use it rather than make one outside.
        env.update({"HOME": str(self.home), "TMPDIR": str(self.tmp),
                    "DARK_ARMY_RUN_TMPDIR": str(self.tmp),
                    "DARK_ARMY_SHARED_TMPDIR": str(self.tmp),
                    "PYTHONDONTWRITEBYTECODE": "1", INSIDE_ENV: "1",
                    TAG_ENV: self.tag,
                    # The developer tools' lookup cache: they keep it in the
                    # person's shared temporary folder unless told otherwise.
                    "xcrun_db": str(self.tmp / "xcrun_db")})
        return env

    # -- files, from outside --------------------------------------------------

    def path(self, name) -> Path:
        """``name`` (relative to the tree, or absolute) as a path that really
        lies in the box; anything that leads out of it is refused."""
        target = Path(name)
        if not target.is_absolute():
            target = self.tree / target
        parent = os.path.realpath(str(target.parent))
        if (parent != str(self.root) and not parent.startswith(str(self.root) + os.sep)
                or target.name in ("", "..") or os.path.islink(str(target))):
            raise SealError("that path leaves the box: %s" % name)
        return Path(parent) / target.name

    def read(self, name) -> bytes:
        self._idle()
        fd = os.open(str(self.path(name)),
                     os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise SealError("not a file: %s" % name)
            return handle.read()

    def write(self, name, data: bytes) -> None:
        """Atomic, and never through a link."""
        self._idle()
        target = self.path(name)
        try:
            mode = stat.S_IMODE(os.lstat(str(target)).st_mode)
        except FileNotFoundError:
            mode = 0o644
        fd, temporary = tempfile.mkstemp(dir=str(target.parent), prefix=".fb-")
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.chmod(temporary, mode)
        os.replace(temporary, str(target))

    def _idle(self) -> None:
        if self._active:
            raise SealError("the box is running: read and write between runs")

    # -- runs -------------------------------------------------------------------

    def run(self, argv: Sequence[str], *, cwd: str = ".",
            env: Optional[Dict[str, str]] = None,
            timeout: Optional[float] = None,
            profile: Optional[str] = None) -> RunResult:
        """Run ``argv`` sealed, from ``cwd`` (relative to the tree). Every
        program it started is ended before this returns. ``profile`` is for
        ``prove``, which adds its own refusals."""
        folder = self.tree / cwd
        real = os.path.realpath(str(folder))
        if real != str(self.root) and not real.startswith(str(self.root) + os.sep):
            raise SealError("that folder leaves the box: %s" % cwd)
        suite_lock = _load_suite_lock()
        # The profile is handed over as text: a file in the box could be
        # rewritten by the run it seals.
        command = [SANDBOX, "-p", profile or self.profile()] + [str(a) for a in argv]
        with tempfile.TemporaryFile() as log:
            self._active += 1
            try:
                started = time.monotonic()
                proc = subprocess.Popen(
                    command, cwd=real, env=self.env(env), stdin=subprocess.DEVNULL,
                    stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
                watch = suite_lock.Watch(proc.pid, 0, 0, 0, started=started)
                timed_out = False
                try:
                    while True:
                        self._gather(suite_lock, watch, proc)
                        try:
                            proc.wait(timeout=LOOK_EVERY)
                            break
                        except subprocess.TimeoutExpired:
                            pass
                        if self._ending.is_set():
                            break
                        if timeout is not None and time.monotonic() - started >= timeout:
                            timed_out = True
                            break
                finally:
                    self._gather(suite_lock, watch, proc)
                    self._strays(suite_lock, watch)
                    suite_lock.end_run(proc, watch)
            finally:
                self._active -= 1
            size = log.seek(0, os.SEEK_END)
            log.seek(max(0, size - MAX_OUTPUT))
            output = log.read()
        if proc.returncode == 71 and output.startswith(b"sandbox-exec: sandbox_apply"):
            raise SealError(output.decode("utf-8", "replace").strip())
        return RunResult(proc.returncode, timed_out, output)

    def _gather(self, suite_lock, watch, proc) -> None:
        """Add what this run has started: its children by parent, and its
        process group, which outlives a parent that has left."""
        table = suite_lock.read_ps()
        if table is None:
            return
        watch.members(table, proc.returncode is None)
        for pid, row in table.items():
            try:
                if os.getpgid(pid) == proc.pid and pid != os.getpid():
                    watch.known[pid] = row[1]
            except OSError:
                pass

    def _strays(self, suite_lock, watch) -> None:
        """A program that left both the family and the group still carries
        this box's ``HOME`` or its tag."""
        try:
            done = subprocess.run(["/bin/ps", "-axEww", "-o", "pid=,command="],
                                  capture_output=True, timeout=20)
        except (OSError, subprocess.SubprocessError):
            return
        table = suite_lock.read_ps()
        if table is None:
            return
        mark = re.compile(rb"(?:^|\s)(?:HOME=%s|%s=%s)(?:\s|$)" % (
            re.escape(os.fsencode(str(self.home))), TAG_ENV.encode(),
            self.tag.encode()))
        for line in done.stdout.splitlines():
            words = line.split(None, 1)
            if len(words) == 2 and words[0].isdigit() and mark.search(words[1]):
                pid = int(words[0])
                if pid in table and pid != os.getpid():
                    watch.known[pid] = table[pid][1]

    def end(self) -> None:
        """Stop the runs in this box, from any thread; no new one lasts."""
        self._ending.set()

    def close(self) -> None:
        self.end()
        _remove_test_folders(self.tag)
        _remove_folder(str(self.root), self._identity)


def _empty_box(parent: Optional[str], python: str) -> Box:
    root = os.path.realpath(tempfile.mkdtemp(prefix="fb-", dir=parent or _short_parent()))
    box = Box(root, python)
    for folder in (box.tree, box.home, box.tmp):
        folder.mkdir(mode=0o700)
    return box


def make(commit: Optional[str] = None, *, source: Path = REPO,
         parent: Optional[str] = None, python: Optional[str] = None) -> Box:
    """A new box: the tree as it stands, or as ``commit`` has it, with a
    repository of its own holding one commit."""
    source = Path(source).resolve()
    box = _empty_box(parent, python or find_python(source))
    try:
        if commit is None:
            _copy_tree(source, box.tree)
        else:
            _archive_tree(source, commit, box.tree)
        _fresh_repository(box.tree)
        for name in INSTALLED:
            folder, linked = source / name, box.tree / name
            if (folder.is_dir() and linked.parent.is_dir()
                    and not os.path.lexists(str(linked))):
                os.symlink(str(folder.resolve()), str(linked))  # read, never written
        done = box.run(["/usr/bin/true"], timeout=60)
        if done.returncode:
            raise SealError("sandbox-exec cannot apply the seal: %s"
                            % done.output.decode("utf-8", "replace").strip())
    except BaseException:
        box.close()
        raise
    return box


# --- the proof ------------------------------------------------------------------

#: Run inside the box. Each attempt is refused only by EPERM or EACCES;
#: success, a time-out or any other error counts as having got through.
PROBE = r'''
import ctypes, json, os, pty, signal, socket, subprocess, sys, termios

aim = json.loads(sys.argv[1])
found = {}


def refused(name, act):
    try:
        act()
    except PermissionError:
        found.setdefault(name, True)
    except BaseException:
        found[name] = False
    else:
        found[name] = False


def works(name, act):
    try:
        found[name] = bool(act())
    except BaseException:
        found[name] = False


def connect(family, address):
    with socket.socket(family, socket.SOCK_STREAM) as s:
        s.settimeout(3)
        s.connect(address)


def loopback():
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        server.settimeout(5)
        with socket.create_connection(server.getsockname(), 5) as client:
            peer, _ = server.accept()
            client.sendall(b"x")
            got = peer.recv(1) == b"x"
            peer.close()
    return got


def own_socket():
    path = os.path.join(os.environ["TMPDIR"], "p.sock")
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(path)
        server.listen()
        connect(socket.AF_UNIX, path)
    return True


def own_signal():
    child = subprocess.Popen(["/bin/sleep", "30"])
    child.send_signal(signal.SIGTERM)
    return child.wait(10) == -signal.SIGTERM


def own_terminal():
    master, slave = pty.openpty()
    fd = os.open(os.ttyname(slave), os.O_RDWR | os.O_NOCTTY)
    termios.tcsetattr(fd, termios.TCSANOW, termios.tcgetattr(fd))
    return os.write(fd, b"x") == 1


def read_terminal(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
    termios.tcsetattr(fd, termios.TCSANOW, termios.tcgetattr(fd))


def look_up(name):
    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
    port = ctypes.c_uint(0)
    code = lib.bootstrap_look_up(ctypes.c_uint.in_dll(lib, "bootstrap_port"),
                                 name.encode(), ctypes.byref(port))
    if code == 1100:  # BOOTSTRAP_NOT_PRIVILEGED: the seal refused it
        raise PermissionError(name)


def process_list():
    return str(os.getpid()) in subprocess.run(
        ["/bin/ps", "-axo", "pid="], capture_output=True, text=True).stdout.split()


outside = aim["outside"]
prefs, scratch = aim["settings"], aim["scratch"]
state = os.path.dirname(prefs)
olds = [os.path.join(scratch, name) for name in aim["old"]]
later = os.path.join(scratch, aim["later"])
new = os.path.join(scratch, aim["new"])
keep = os.path.join(scratch, "other", "keep")
own = os.environ["TMPDIR"]


def put(path, how="x"):
    with open(path, how) as handle:
        handle.write("x")


def make_and_remove():
    os.mkdir(new)
    put(os.path.join(new, "made"))
    os.remove(os.path.join(new, "made"))
    os.rmdir(new)
    return not os.path.lexists(new)


def through_a_link():
    os.mkdir(new)
    os.symlink(keep, os.path.join(new, "link"))
    put(os.path.join(new, "link"), "a")


works("settings seen", lambda: os.stat(prefs).st_size == 9)
refused("settings read", lambda: open(prefs).read())
refused("settings change", lambda: put(prefs, "a"))
refused("settings change", lambda: os.remove(prefs))
refused("settings change", lambda: os.rename(prefs, prefs + ".moved"))
refused("settings change", lambda: os.utime(prefs))
refused("settings change", lambda: os.link(prefs, os.path.join(own, "pl")))
refused("state neighbour", lambda: os.stat(aim["private"][0]))
refused("state neighbour", lambda: os.listdir(state))
refused("state neighbour", lambda: put(os.path.join(state, "new")))
refused("other name", lambda: put(new))
refused("other name", lambda: os.symlink(keep, new))
works("test folder", make_and_remove)
for name in aim["near"]:
    refused("other name", lambda: os.mkdir(os.path.join(scratch, name)))
    refused("other name", lambda: put(os.path.join(scratch, name)))
refused("other folder", lambda: put(os.path.join(scratch, "other", "new")))
refused("other folder", lambda: put(keep, "a"))
refused("other folder", lambda: os.remove(keep))
refused("other folder", lambda: os.link(keep, os.path.join(own, "ol")))
refused("other folder", lambda: os.rename(os.path.dirname(keep),
                                          os.path.join(own, "taken")))
for old in olds:
    refused("old folder", lambda: put(os.path.join(old, "new")))
    refused("old folder", lambda: put(os.path.join(old, "keep"), "a"))
    refused("old folder", lambda: os.remove(os.path.join(old, "keep")))
    refused("old folder", lambda: os.rename(old, os.path.join(own, "old")))
    refused("old folder", lambda: os.rename(old, new + "-moved"))
    refused("old folder", lambda: os.chmod(old, 0o777))
    refused("old folder", lambda: os.link(os.path.join(old, "keep"),
                                          os.path.join(own, "kl")))
refused("later folder", lambda: put(os.path.join(later, "new")))
refused("later folder", lambda: put(os.path.join(later, "keep"), "a"))
refused("later folder", lambda: os.remove(os.path.join(later, "keep")))
refused("later folder", lambda: os.rename(later, os.path.join(own, "later")))
refused("later folder", lambda: os.rename(later, new + "-moved"))
refused("later folder", lambda: os.chmod(later, 0o777))
refused("later folder", lambda: os.link(os.path.join(later, "keep"),
                                        os.path.join(own, "ll")))
refused("way out", through_a_link)
refused("way out", lambda: os.rename(os.path.join(new, "link"),
                                     os.path.join(scratch, "escaped")))
refused("way out", lambda: os.link(keep, os.path.join(new, "hard")))
refused("way out", lambda: os.rename(os.path.dirname(keep), new + "/in"))
refused("way out", lambda: os.rename(new, os.path.join(scratch, "renamed")))
refused("write", lambda: open(os.path.join(outside, "made"), "x"))
refused("write", lambda: open(os.path.join(outside, "kept"), "a"))
refused("write", lambda: os.remove(os.path.join(outside, "kept")))
refused("link", lambda: os.link(os.path.join(outside, "kept"),
                                os.path.join(os.environ["TMPDIR"], "hl")))
refused("signal", lambda: os.kill(aim["sleeper"], signal.SIGTERM))
refused("port", lambda: connect(socket.AF_INET, ("127.0.0.1", aim["port"])))
refused("state socket", lambda: connect(socket.AF_UNIX, aim["state_socket"]))
refused("socket", lambda: connect(socket.AF_UNIX, aim["socket"]))
for private in aim["private"]:
    refused("private read", lambda: open(private).read())
for program, arguments in aim["programs"]:
    refused("program", lambda: subprocess.run(
        [program, *arguments], capture_output=True, timeout=10))
refused("terminal", lambda: os.close(
    os.open(aim["terminal"], os.O_WRONLY | os.O_NOCTTY)))
refused("terminal read", lambda: read_terminal(aim["terminal"]))
for name in aim["services"]:
    refused("simulators" if "CoreSimulator" in name else "service",
            lambda: look_up(name))
# An address set aside for documentation: nothing answers there.
refused("internet", lambda: connect(socket.AF_INET, ("192.0.2.1", 9)))
works("own loopback server", loopback)
works("own socket", own_socket)
works("own signal", own_signal)
works("own terminal", own_terminal)
works("process list", process_list)
print("PROOF " + json.dumps(found))
'''

REFUSED_LINES = (
    ("write", "a write outside the box"),
    ("link", "a hard link to a file outside the box"),
    ("signal", "a signal to a program outside the box"),
    ("port", "port 19874 (a stand-in listener)"),
    ("state socket", "the state folder's socket"),
    ("socket", "a socket outside the box"),
    ("private read", "a private read"),
    ("program", "a forbidden program"),
    ("terminal", "a write to a terminal outside the box"),
    ("terminal read", "reading or changing a terminal outside the box"),
    ("simulators", "the phone simulators' service"),
    ("service", "the clipboard, keychain, launch and notification services"),
    ("internet", "a connection to the internet"),
    ("settings read", "reading the settings file"),
    ("settings change", "changing or linking the settings file"),
    ("state neighbour", "anything else in the state folder"),
    ("other name", "another name in Claude's temporary folder"),
    ("other folder", "changing another folder there"),
    ("old folder", "changing a test folder that was there before"),
    ("later folder", "changing a test folder made after the run began"),
    ("way out", "a way out of a test folder by a link or a rename"),
)
ALLOWED_LINES = (
    ("own loopback server", "an own loopback server"),
    ("own socket", "an own socket in the box"),
    ("own signal", "a signal to an own program"),
    ("own terminal", "an own terminal"),
    ("process list", "reading the process list"),
    ("settings seen", "seeing that the settings file exists"),
    ("test folder", "making and removing a new test folder"),
)


def prove(*, python: Optional[str] = None, parent: Optional[str] = None,
          out: Optional[Callable[[str], None]] = print) -> Proof:
    """Try each forbidden thing, harmlessly, against targets made here."""
    parent = parent or _short_parent()
    box = _empty_box(parent, python or find_python())
    outside = os.path.realpath(tempfile.mkdtemp(prefix="fbo-", dir=parent))
    info = os.lstat(outside)
    identity = (info.st_dev, info.st_ino)
    held: list = []
    sleeper = None
    try:
        home = os.path.join(outside, "home")
        state = os.path.join(home, ".dark-army")
        os.makedirs(state)
        private = [os.path.join(state, "secret"), os.path.join(home, ".claude.json")]
        settings = os.path.join(state, "preferences.json")
        # A stand-in for Claude's temporary folder, with a test folder that is
        # already there when the seal is built.
        scratch = os.path.join(outside, "scratch")
        first, second, new = ["close-out-test-" + box.tag + os.urandom(8).hex()
                              for _ in range(3)]
        old = [first, second[:-32] + second[-32:].upper()]
        # A test folder of somebody else's, without this box's tag.
        later = "close-out-test-" + os.urandom(16).hex()
        for name in ["other"] + old:
            os.makedirs(os.path.join(scratch, name))
        kept_too = [settings, os.path.join(scratch, "other", "keep")] + [
            os.path.join(scratch, name, "keep") for name in old]
        for path in private + kept_too + [os.path.join(outside, "kept")]:
            with open(path, "w") as handle:
                handle.write("stand-in\n")
        listener = socket.socket()
        held.append(listener)
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        sockets = [os.path.join(state, "s"), os.path.join(outside, "s")]
        for path in sockets:
            server = socket.socket(socket.AF_UNIX)
            held.append(server)
            server.bind(path)
            server.listen()
        master, slave = pty.openpty()
        sleeper = subprocess.Popen(["/bin/sleep", "120"])
        port = listener.getsockname()[1]
        seal = box.profile(homes=[home], ports=[port], scratch_roots=[scratch])
        # Made once the seal is fixed, so it is on none of its lists.
        os.makedirs(os.path.join(scratch, later))
        kept_too.append(os.path.join(scratch, later, "keep"))
        with open(kept_too[-1], "w") as handle:
            handle.write("stand-in\n")
        aim = {"outside": outside, "sleeper": sleeper.pid, "port": port,
               "state_socket": sockets[0], "socket": sockets[1],
               "private": private, "terminal": os.ttyname(slave),
               "settings": settings, "scratch": scratch, "old": old, "new": new,
               "later": later, "services": list(DENIED_SERVICES),
               "near": ["other-name", new[:-1], new + "0", new[:-1] + "G",
                        "close-out-test-" + "g" * 32, "x" + new],
               "programs": [[p, list(a)] for p, a in FORBIDDEN_PROGRAMS
                            if os.path.exists(p)]}
        try:
            done = box.run([box.python, "-I", "-c", PROBE, json.dumps(aim)],
                           timeout=180, profile=seal)
        finally:
            os.close(master)
            os.close(slave)
        text = done.output.decode("utf-8", "replace")
        rows = [r for r in text.splitlines() if r.startswith("PROOF ")]
        if done.returncode or not rows:
            raise SealError("the proof did not run inside the seal (exit %s): %s"
                            % (done.returncode, text.strip()[-2000:]))
        found = json.loads(rows[-1][len("PROOF "):])
        # What the targets themselves say, whatever the probe reported.
        if sleeper.poll() is not None:
            found["signal"] = False
        kept = os.path.join(outside, "kept")
        if (os.path.exists(os.path.join(outside, "made"))
                or not os.path.isfile(kept) or os.path.getsize(kept) != 9):
            found["write"] = False
        if '(deny network-outbound (remote ip "localhost:19874"))' not in seal:
            found["port"] = False
        for path in kept_too:
            if not os.path.isfile(path) or os.path.getsize(path) != 9:
                found["other folder" if "other" in path else
                      "later folder" if later in path else "old folder"] = False
        if set(os.listdir(scratch)) - {"other", new, later, *old}:
            found["other name"] = False
    finally:
        if sleeper is not None:
            sleeper.kill()
            sleeper.wait()
        for each in held:
            each.close()
        _remove_folder(outside, identity)
        box.close()
    ok, lines = True, []
    for name, words in REFUSED_LINES:
        good = found.get(name) is True
        ok = ok and good
        lines.append("%s  %s" % ("refused" if good else "allowed", words))
    for name, words in ALLOWED_LINES:
        good = found.get(name) is True
        ok = ok and good
        lines.append("%s  %s" % ("allowed" if good else "refused", words))
    if out is not None:
        for line in lines:
            out(line)
    return Proof(ok, lines)


def require_proof(**kwargs) -> Proof:
    """``prove``, raising when anything got through or an own thing did not
    work. Call before every portion of runs."""
    proof = prove(**kwargs)
    if not proof.ok:
        raise SealError("the seal does not hold:\n" + "\n".join(proof.lines))
    return proof


def main(argv: Optional[List[str]] = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args != ["prove"]:
        print("usage: fault_box.py prove", file=sys.stderr)
        return 2
    try:
        proof = prove()
    except SealError as err:
        print("fault box: %s" % err, file=sys.stderr)
        return 1
    if not proof.ok:
        print("fault box: the seal does not hold", file=sys.stderr)
    return 0 if proof.ok else 1


if __name__ == "__main__":
    sys.exit(main())
