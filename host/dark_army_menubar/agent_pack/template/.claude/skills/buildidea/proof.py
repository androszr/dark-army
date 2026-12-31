#!/usr/bin/env python3
"""Test proof: somebody other than the author breaks the feature on purpose and
looks whether the new test notices.

    proof.py list    --scratch S
    proof.py before  --scratch S [--cwd FOLDER] -- <test command>
    proof.py plant   --scratch S [--cwd FOLDER] --file F --old T --new T
                     --aim NAME [--aim NAME] [--harmless] -- <test command>
    proof.py report  --scratch S [--weak ID=reason] [--unproven ID=reason]
                     [--promise ID]
    proof.py figures [--days 30]

Used by the verifier, never by the author of the tests
(`references/good-tests.md` is the standard it judges by). `before` runs the
card's test files against the code as it was; `plant` changes one text in a
product file the card changed and runs the tests again. It proves only the
checkout it sits in; `--cwd` names the test folder under it. Both work in a
throwaway copy that holds only what git lists, sealed by `sandbox-exec`: it
writes only inside itself, talks only to this Mac, signals nothing outside and
reads no key. Where the seal cannot be applied the test is `NOT PROVEN
no_build`; nothing is ever run unsealed on the Mac. The iPhone simulator cannot
be sealed: an `xcodebuild test` of the fixed shape below runs in the copy
through the copy's own `gate.sh`. That run builds and runs the card's own app
and test code unsealed, so it is refused where the card changed the project
file, a scheme or a package manifest.

Verdicts per test: `PROVEN before`, `PROVEN planted`, `WEAK <reason>`,
`NOT PROVEN <reason>`, both reason lists closed. A test that reads source or
document text is never proven by being red before: it needs one harmless change
that leaves it green and one mistake that turns it red, unless the text is
itself the promise (`--promise`).

Standard library only, Python 3.9. The pack ships this file byte for byte, so
it carries no double brace.
"""

from __future__ import annotations

import argparse
import ast
import ctypes
import hashlib
import importlib.util
import json
import os
import pwd
import re
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import textwrap
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def _sibling(name, path=None):
    """A module by its file, leaving no `__pycache__` beside it."""
    spec = importlib.util.spec_from_file_location(
        "proof_" + name, path or os.path.join(HERE, name + ".py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    was, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = was
    return module


tf = _sibling("tests_first")

SANDBOX = "/usr/bin/sandbox-exec"
MISTAKES = 5
CARD_SECONDS = 600.0
RUN_SECONDS = 120.0
WEAK_REASONS = ("survived", "wording", "fixed_wait", "own_copy")
UNPROVEN_REASONS = ("time", "unreadable", "no_build", "no_safe_mistake",
                    "not_tried")
#: The longest folder a copy may sit in and still leave room for a socket path.
SHORT_PARENT = 40
#: The running app's doors, which a sealed run may not reach.
APP_PORTS = (19874, 19875, 19876, 19877)
#: Above this the kernel hands ports to the tests' own servers.
EPHEMERAL = 49152
PRIVATE_HOME = (".dark-army", ".bob-companion", ".ssh", "Library/Keychains",
                ".codex", ".grok", ".aws", ".netrc", ".config/gh", ".gnupg",
                ".npmrc", ".git-credentials", ".docker", ".kube",
                ".config/gcloud")
#: The refusals of Dark Army's `tools/fault_box.py`, for a project without one.
FORBIDDEN_PROGRAMS = ("/bin/launchctl", "/usr/bin/osascript", "/usr/bin/open",
                      "/usr/bin/security", "/usr/bin/pkill", "/usr/bin/killall",
                      "/sbin/shutdown")
SIMULATOR_SERVICE = "com.apple.CoreSimulator.CoreSimulatorService"
DENIED_SERVICES = (
    "com.apple.pasteboard.1", "com.apple.SecurityServer",
    "com.apple.securityd.xpc", SIMULATOR_SERVICE,
    "com.apple.coreservices.launchservicesd", "com.apple.usernoted.client",
    "com.apple.usernoted.daemon_client",
    "com.apple.usernotifications.usernotificationservice")
TOOLCHAINS = (".blood", ".nvm", ".cargo", ".rustup")
NEVER_COPIED = (".git", ".dark-army", ".bob-companion", ".worktrees")
KEEP_ENV = ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "USER", "LOGNAME", "SHELL",
            "TERM", "DEVELOPER_DIR", "SDKROOT", "CI")


class Refused(Exception):
    """The request breaks a rule of the proof; nothing ran."""


class NoSeal(Exception):
    """No sealed copy could be made."""


# --- the card -------------------------------------------------------------------

def _git(root, *args, check=False):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    done = subprocess.run(["git", "-C", root, "-c", "core.quotePath=false"]
                          + list(args), capture_output=True, env=env, timeout=120)
    if done.returncode and check:
        raise Refused("git %s failed: %s" % (
            args[0], done.stderr.decode("utf-8", "replace").strip()[:200]))
    return done.stdout if done.returncode == 0 else b""


def _top(folder):
    top = _git(folder, "rev-parse", "--show-toplevel").decode().strip()
    return os.path.realpath(top) if top else ""


def _root():
    """The checkout this file sits in. No other may be named: its `tools/` and
    its tests are what gets run."""
    home = _top(HERE)
    if not home or _top(os.getcwd()) != home:
        raise Refused("proof.py proves only the checkout it sits in: run that "
                      "checkout's own copy from inside it")
    return home


def _head(scratch):
    try:
        with open(os.path.join(scratch, "pre-ship-head.txt"),
                  encoding="utf-8") as fh:
            head = fh.read().strip()
    except OSError:
        head = ""
    if not re.match(r"^[0-9a-f]{7,64}$", head):
        raise Refused("pre-ship-head.txt in the scratch folder names no commit")
    return head


def _delta(root, head):
    found = set()
    for out in (_git(root, "diff", "-z", "--name-only", head, check=True),
                _git(root, "ls-files", "-z", "--others", "--exclude-standard")):
        found.update(os.fsdecode(p) for p in out.split(b"\0") if p)
    return sorted(found)


def _read(path):
    try:
        if os.path.islink(path):
            return None
        with open(path, "rb") as fh:
            return fh.read()
    except OSError:
        return None


_READS = re.compile(r"read_text\(|read_bytes\(|readFileSync\(|readFile\("
                    r"|String\(contentsOf|\bopen\(|include_str")
_SOURCE_MARK = re.compile(
    r"\.(?:py|swift|js|mjs|cjs|ts|tsx|css|html|md|blood|sh|toml|yml)\b"
    r"|__file__|__dirname|import\.meta|\b[A-Z][A-Z_]{2,}\b")
_WAITS = re.compile(r"\btime\.sleep\(|Thread\.sleep|Task\.sleep|setTimeout\("
                    r"|waitForTimeout\(|asyncio\.sleep\((?!0\))|\busleep\(")


def _reads_source(body):
    for line in body.split("\n"):
        if _READS.search(line) and not re.search(r"tmp|scratch", line, re.I):
            if _SOURCE_MARK.search(line) or _SOURCE_MARK.search(body):
                return True
    return False


def _module_texts(path, text):
    """A Python module's names that hold a file's text, and its helpers that
    read one."""
    if not path.endswith(".py"):
        return set()
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return set()
    lines, found = text.split("\n"), set()
    for node in tree.body:
        body = "\n".join(lines[node.lineno - 1:node.end_lineno])
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if not node.name.startswith("test_") and _reads_source(body):
                found.add(node.name)
        elif isinstance(node, ast.Assign) and _READS.search(body):
            found.update(t.id for t in node.targets if isinstance(t, ast.Name))
    return found


def _rows_apart(body):
    """A Python test's shape without its parameter rows, and the rows."""
    try:
        node = ast.parse(textwrap.dedent(body)).body[0]
    except (SyntaxError, ValueError, IndexError):
        return None, []
    rows = []
    for mark in getattr(node, "decorator_list", []):
        for part in ast.walk(mark):
            if isinstance(part, (ast.List, ast.Tuple)) and part is not mark:
                rows += [ast.dump(e) for e in part.elts]
                part.elts = []
    return ast.dump(node), rows


def _only_rows_taken(was, now):
    """Whether rows left a table and nothing else changed: that is how the
    test budget is paid, and it leaves nothing new to prove."""
    if was is None:
        return False
    before, after = _rows_apart(was), _rows_apart(now)
    return (before[0] is not None and before[0] == after[0]
            and len(after[1]) < len(before[1])
            and set(after[1]) <= set(before[1]))


def _baseline(root, scratch, head, path):
    """The file as this run found it: the commit before it, plus what was
    already uncommitted then."""
    data = _git(root, "show", "%s:%s" % (head, path))
    listing = os.path.join(scratch, "pre-ship-status.txt")
    for line in (_read(listing) or b"").decode("utf-8", "replace").split("\n"):
        name = line[3:].strip('"')
        if not line.startswith("?? ") or not (
                path == name or name.endswith("/") and path.startswith(name)):
            continue
        # No bytes were kept: untouched since the snapshot means unchanged.
        current = os.path.join(root, path)
        try:
            if os.path.getmtime(current) <= os.path.getmtime(listing):
                return _read(current) or b""
        except OSError:
            pass
    patches = [os.path.join(os.path.realpath(scratch), n)
               for n in ("pre-ship-staged.patch", "pre-ship.patch")]
    patches = [p for p in patches if os.path.exists(p) and os.path.getsize(p)]
    if not patches:
        return data
    with tempfile.TemporaryDirectory() as folder:
        target = os.path.join(folder, path)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if data:
            with open(target, "wb") as fh:
                fh.write(data)
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env["GIT_CEILING_DIRECTORIES"] = os.path.dirname(os.path.realpath(folder))
        only = "--include=" + re.sub(r"([*?\[])", r"\\\1", path)
        for patch in patches:
            subprocess.run(["git", "apply", only, patch], cwd=folder, env=env,
                           capture_output=True, timeout=120)
        return _read(target) or b""


def card_tests(root, head, scratch):
    """This card's new and changed tests against the tree it started from."""
    found = []
    for path in _delta(root, head):
        data = _read(os.path.join(root, path))
        if data is None or not tf.is_test_path(path):
            continue
        text = data.decode("utf-8", "replace")
        was = tf.list_tests(path, _baseline(root, scratch, head, path)
                            .decode("utf-8", "replace"))
        texts = _module_texts(path, text)
        for name, body in tf.list_tests(path, text).items():
            if was.get(name) == body or (path.endswith(".py")
                                         and _only_rows_taken(was.get(name), body)):
                continue
            hints = []
            if _reads_source(body) or any(
                    re.search(r"\b%s\b" % re.escape(t), body) for t in texts):
                hints.append("reads_text")
            if _WAITS.search(body):
                hints.append("fixed_wait")
            found.append({
                "id": "%s::%s" % (path, name), "name": name,
                "kind": "changed" if name in was else "new", "hints": hints,
                "digest": hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]})
    return found


# --- the sealed copy ------------------------------------------------------------

def _quoted(path):
    return '"%s"' % str(path).replace("\\", "\\\\").replace('"', '\\"')


def real_home():
    """The person's home by the user database, not by `$HOME`."""
    return pwd.getpwuid(os.getuid()).pw_dir


def _source_rules(source):
    """No key and no `.env` of the checkout being proved, its main checkout
    and its card folders included."""
    roots = {os.path.realpath(source)}
    common = _git(source, "rev-parse", "--git-common-dir").decode().strip()
    if os.path.basename(common) == ".git":
        roots.add(os.path.dirname(os.path.realpath(
            os.path.join(source, common))))
    rules = []
    for root in sorted(roots):
        top = "^%s/(.*/)?" % re.sub(r'([.^$*+?()\[\]{}|\\])', r"\\\1", root)
        rules += ['(regex #"%s(\\.dark-army|\\.bob-companion)(/|$)")' % top,
                  '(regex #"%s\\.env[^/]*(/|$)")' % top]
    return "(deny file-read* file-write* %s)\n" % " ".join(rules)


def _listening_ports():
    """Ports of real services on this Mac, which a run may not reach. Raises
    when they cannot be listed: an empty answer would drop the refusals."""
    try:
        done = subprocess.run(
            ["/usr/sbin/lsof", "-nP", "-iTCP", "-sTCP:LISTEN", "-Fn"],
            capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as error:
        raise NoSeal("the listening ports cannot be listed: %s" % error)
    nothing = done.returncode == 1 and not done.stdout.strip() and all(
        line.startswith(("lsof: WARNING:", " "))
        for line in done.stderr.splitlines() if line.strip())
    if done.returncode and not nothing:
        raise NoSeal("the listening ports cannot be listed")
    ports = set()
    for line in done.stdout.splitlines():
        tail = line.rpartition(":")[2]
        if line.startswith("n") and tail.isdigit() and int(tail) < EPHEMERAL:
            ports.add(int(tail))
    return sorted(ports)


def _profile(box, ports=()):
    inside = "(subpath %s)" % _quoted(box)
    home = real_home()
    private = ["(subpath %s)" % _quoted(p) for p in sorted(
        {path for name in PRIVATE_HOME
         for path in (os.path.join(home, name),
                      os.path.realpath(os.path.join(home, name)))})]
    private.append('(subpath "/Library/Keychains")')
    sockets = " ".join(private)
    private.append('(regex #"^%s/\\.claude")' % re.escape(home))
    lines = [
        "(version 1)", "(allow default)", "(deny file-write*)",
        "(allow file-write* %s (literal \"/dev/null\") (literal \"/dev/tty\")"
        " (literal \"/dev/ptmx\") (literal \"/dev/dtracehelper\")"
        " (regex #\"^/dev/fd/\"))" % inside,
        # A terminal the run opened itself, never somebody else's.
        "(allow pseudo-tty)",
        "(allow file-read* file-write* file-ioctl (require-all"
        " (regex #\"^/dev/ttys[0-9]+$\") (extension \"com.apple.sandbox.pty\")))",
        "(deny file-read-data file-write* file-ioctl (require-all"
        " (regex #\"^/dev/ttys[0-9]+$\")"
        " (require-not (extension \"com.apple.sandbox.pty\"))))",
        "(deny signal)", "(allow signal (target same-sandbox))",
        "(deny network*)",
        "(allow network-bind network-inbound (local ip \"localhost:*\"))",
        "(allow network-outbound (remote ip \"localhost:*\"))",
        "(allow network-bind network-inbound (local unix-socket %s))" % inside,
        "(allow network-outbound (remote unix-socket %s))" % inside,
    ]
    lines += ["(deny network-outbound (remote ip \"localhost:%d\"))" % p
              for p in sorted(set(APP_PORTS) | set(ports))]
    lines += ["(deny network-bind (local ip \"localhost:%d\"))" % p
              for p in APP_PORTS]
    lines += [
        "(deny file-read* file-write* %s)" % " ".join(private),
        "(deny network-outbound %s)" % sockets,
        "(deny appleevent-send)", "(deny lsopen)", "(deny job-creation)",
        "(deny user-preference-write)",
        "(deny mach-lookup %s (xpc-service-name \"%s\"))" % (
            " ".join('(global-name "%s")' % n for n in DENIED_SERVICES),
            SIMULATOR_SERVICE),
        "(deny process-exec %s)" % " ".join(
            "(literal %s)" % _quoted(p) for p in FORBIDDEN_PROGRAMS),
        # `ps` is setuid, which a sandbox refuses to start; it only lists.
        "(allow process-exec (literal \"/bin/ps\") (with no-sandbox))",
    ]
    return "\n".join(lines) + "\n"


def _clone(source, target):
    libc = ctypes.CDLL(None, use_errno=True)
    clonefile = getattr(libc, "clonefile", None)
    if clonefile is None or clonefile(os.fsencode(source),
                                      os.fsencode(target), 0):
        if os.path.isdir(source):
            shutil.copytree(source, target, symlinks=True)
        else:
            shutil.copy2(source, target)


def _copy_working(root, tree):
    listed = _git(root, "ls-files", "-z", "--cached", "--others",
                  "--exclude-standard", check=True)
    for raw in listed.split(b"\0"):
        name = os.fsdecode(raw)
        if not name or set(name.split("/")) & set(NEVER_COPIED):
            continue
        origin, target = os.path.join(root, name), os.path.join(tree, name)
        if os.path.islink(origin):
            os.makedirs(os.path.dirname(target), exist_ok=True)
            os.symlink(os.readlink(origin), target)
        elif os.path.isfile(origin):
            os.makedirs(os.path.dirname(target), exist_ok=True)
            _clone(origin, target)


def _copy_commit(root, commit, tree):
    with tempfile.TemporaryFile() as archive:
        archive.write(_git(root, "archive", "--format=tar", commit, check=True))
        archive.seek(0)
        subprocess.run(["/usr/bin/tar", "-x", "-C", tree], stdin=archive,
                       check=True)


def _installed(root, tree):
    """What the project installed: `.venv` linked (read only under the seal),
    `node_modules` cloned."""
    folders = [""] + sorted(
        n for n in os.listdir(root) if n not in NEVER_COPIED
        and os.path.isdir(os.path.join(root, n)))
    for folder in folders:
        for name in (".venv", "node_modules"):
            source = os.path.join(root, folder, name)
            target = os.path.join(tree, folder, name)
            if not os.path.isdir(source) or os.path.lexists(target) \
                    or not os.path.isdir(os.path.dirname(target)):
                continue
            if name == ".venv":
                os.symlink(os.path.realpath(source), target)
            else:
                _clone(os.path.realpath(source), target)


class _Done:
    def __init__(self, returncode, timed_out, output):
        self.returncode, self.timed_out, self.output = returncode, timed_out, output


class _Plain:
    """The seal for a project that ships no fault box of its own."""

    def __init__(self, parent, source):
        self.rules = _source_rules(source)
        self.ports = _listening_ports()
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="proof-", dir=parent))
        self.tree = os.path.join(self.root, "w")
        for name in ("w", "h", "t"):
            os.mkdir(os.path.join(self.root, name), 0o700)

    def run(self, argv, cwd=".", env=None, timeout=None):
        home = os.path.join(self.root, "h")
        for name in TOOLCHAINS:
            source = os.path.join(real_home(), name)
            target = os.path.join(home, name)
            if os.path.isdir(source) and not os.path.lexists(target):
                os.symlink(source, target)
        full = {k: os.environ[k] for k in KEEP_ENV if k in os.environ}
        full.update({"HOME": home, "TMPDIR": os.path.join(self.root, "t"),
                     "PYTHONDONTWRITEBYTECODE": "1"})
        full.update(env or {})
        with tempfile.TemporaryFile() as log:
            proc = subprocess.Popen(
                [SANDBOX, "-p", _profile(self.root, self.ports) + self.rules]
                + list(argv),
                cwd=os.path.join(self.tree, cwd), env=full,
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                start_new_session=True)
            timed_out = False
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
            finally:
                # Everything this run started is in its own process group.
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except OSError:
                    pass
                proc.wait()
            size = log.seek(0, os.SEEK_END)
            log.seek(max(0, size - (8 << 20)))
            return _Done(proc.returncode, timed_out, log.read())

    def close(self):
        shutil.rmtree(self.root, ignore_errors=True)


def _fault_box(root, head):
    """The project's own `tools/fault_box.py`, only while it is the file the
    commit before the card and `HEAD` both hold. A card that changed its seal
    gets no weaker one in its place."""
    had = any(_git(root, "show", "%s:tools/fault_box.py" % rev)
              for rev in (head, "HEAD"))
    if not had and _read(os.path.join(root, "tools", "fault_box.py")) is None:
        return None
    for name in ("tools/fault_box.py", "tools/suite_lock.py"):
        data = _read(os.path.join(root, name))
        if data is None or any(_git(root, "show", "%s:%s" % (rev, name)) != data
                               for rev in (head, "HEAD")):
            raise NoSeal("this card changed the project's own seal (%s)" % name)
    return _sibling("fault_box", os.path.join(root, "tools", "fault_box.py"))


def _parent(scratch):
    """Under the scratch folder; a path too long for a test's socket takes the
    system's short temporary folder instead."""
    want = os.path.join(os.path.realpath(scratch), "proof", "copies")
    if len(want) <= SHORT_PARENT:
        os.makedirs(want, exist_ok=True)
        return want
    short = os.path.realpath(tempfile.gettempdir())
    return short if len(short) <= SHORT_PARENT else os.path.realpath("/tmp")


class open_box:
    """A sealed copy: the tree as it stands, or as `commit` has it. `.tree`,
    `.run(argv, cwd, env, timeout)`, `.write(path, bytes)`; gone on exit."""

    def __init__(self, root, scratch, commit=None):
        self.source, self.scratch, self.commit = root, scratch, commit

    def __enter__(self):
        if not os.path.exists(SANDBOX):
            raise NoSeal("sandbox-exec is not here")
        head = _head(self.scratch)
        self._box = None
        fault = _fault_box(self.source, head)
        try:
            if fault is not None:
                fault.require_proof(out=None, parent=_parent(self.scratch))
                self._box = fault.make(self.commit, source=fault.Path(self.source),
                                       parent=_parent(self.scratch))
                self.tree = self._box.tree
                box, rules = self._box.profile, _source_rules(self.source)
                self._box.profile = lambda **kw: box(**kw) + rules
            else:
                self._box = _Plain(_parent(self.scratch), self.source)
                tree = self._box.tree
                if self.commit:
                    _copy_commit(self.source, self.commit, tree)
                else:
                    _copy_working(self.source, tree)
                _git(tree, "init", "-q", "--template=")
                _git(tree, "add", "-A", "-f")
                _git(tree, "-c", "user.name=proof", "-c",
                     "user.email=proof@localhost", "-c", "commit.gpgsign=false",
                     "-c", "core.hooksPath=" + os.devnull, "commit", "-q",
                     "--allow-empty", "-m", "copy")
                check = self._box.run(["/usr/bin/true"], timeout=60)
                if check.returncode:
                    raise NoSeal("the seal cannot be applied")
            _installed(self.source, str(self._box.tree))
        except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
            self.__exit__()
            if isinstance(exc, NoSeal):
                raise
            raise NoSeal(str(exc)[:300])
        except BaseException:
            self.__exit__()
            raise
        self.root = str(self._box.root)
        self.tree = _Tree(str(self._box.tree))
        return self

    def __exit__(self, *_exc):
        if self._box is not None:
            self._box.close()
            self._box = None

    def path(self, name):
        """`name` in the copy, refused when it leads out of it."""
        tree = os.path.realpath(self.tree.path)
        target = os.path.join(tree, name)
        parent = os.path.realpath(os.path.dirname(target))
        if (parent != tree and not parent.startswith(tree + os.sep)) \
                or os.path.islink(target):
            raise Refused("that path leaves the copy: %s" % name)
        return os.path.join(parent, os.path.basename(target))

    def write(self, name, data):
        target = self.path(name)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        fd, temporary = tempfile.mkstemp(dir=os.path.dirname(target))
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.chmod(temporary, 0o755 if os.access(target, os.X_OK) else 0o644)
        os.replace(temporary, target)

    def remove(self, name):
        try:
            os.unlink(self.path(name))
        except FileNotFoundError:
            pass

    def run(self, argv, cwd=".", env=None, timeout=None):
        tree = self.tree.path
        full = {"COLUMNS": "1000",
                "BLOOD_CACHE_DIR": os.path.join(self.root, "cache"),
                # The copy's own code first, whatever is installed editable.
                "PYTHONPATH": os.pathsep.join(
                    [os.path.normpath(os.path.join(tree, cwd)), tree])}
        full.update(env or {})
        return self._box.run(_inside(argv, self.source, tree), cwd=cwd,
                             env=full, timeout=timeout)


class _Tree(os.PathLike):
    """The copy's folder, joinable with `/`."""

    def __init__(self, path):
        self.path = path

    def __fspath__(self):
        return self.path

    def __str__(self):
        return self.path

    def __truediv__(self, other):
        from pathlib import Path
        return Path(self.path) / other

    def exists(self):
        return os.path.exists(self.path)


def _inside(argv, root, tree):
    """The command with the real folder's path turned into the copy's, so it
    cannot test the real code; installed packages stay where they are."""
    pattern = re.compile(
        re.escape(root) + r"(?=$|[/\s'\";:])(?!/(?:[^\s'\"]*/)?(?:\.venv|node_modules)\b)")
    return [pattern.sub(lambda _m: tree, str(word)) for word in argv]


# --- running ---------------------------------------------------------------------

def _bound(name, default):
    try:
        return min(float(os.environ.get(name) or default), default)
    except ValueError:
        return default


def _compiled(argv):
    text = " ".join(argv)
    return bool(re.search(r"\bxcodebuild\b|\bswift (?:build|test)\b", text))


def _phone(argv):
    return bool(argv) and os.path.basename(argv[0]) == "xcodebuild"


_PHONE_VALUE = ("-project", "-workspace", "-scheme", "-destination",
                "-parallel-testing-enabled")
_UNSAFE_PHONE = re.compile(r"send|delet|stop|sign|pair", re.I)
#: What says how a build runs: a card that changed one gets no unsealed run.
_BUILD_FILE = re.compile(r"\.(?:pbxproj|xcscheme|xcconfig|xctestplan)$"
                         r"|(?:^|/)Package(?:@[^/]*)?\.swift$")


def _phone_command(argv):
    """The one unsealed shape: an `xcodebuild test` on a simulator, taking no
    word of the caller's that names a program, a script or a setting. The
    build still runs the card's own code."""
    if argv[1:2] != ["test"]:
        raise Refused("an iPhone run is `xcodebuild test`")
    words, out, i = argv[2:], ["xcodebuild", "test"], 0
    while i < len(words):
        word = words[i]
        if word in _PHONE_VALUE and i + 1 < len(words):
            value = words[i + 1]
            if word in ("-project", "-workspace") and (
                    os.path.isabs(value) or ".." in value.split("/")):
                raise Refused("the project is named inside the copy")
            if word == "-destination" and "Simulator" not in value:
                raise Refused("an iPhone run is on a simulator")
            out += [word, value]
            i += 2
        elif word == "-skipPackagePluginValidation" \
                or re.match(r"^-only-testing:[\w/]+$", word):
            out.append(word)
            i += 1
        else:
            raise Refused("an iPhone run takes no %r" % word[:40])
    return out


def _run(box, argv, cwd, root, head, seconds):
    """One run of the tests in the copy: `(done, read)`."""
    if _phone(argv):
        gate = ".claude/skills/buildidea/gate.sh"
        if _read(os.path.join(root, gate)) != _git(root, "show",
                                                   "%s:%s" % (head, gate)):
            raise NoSeal("this card changed gate.sh, so no iPhone run")
        if any(_BUILD_FILE.search(p) for p in _delta(root, head)):
            raise NoSeal("this card changed how the app is built, so no "
                         "iPhone run")
        words = _phone_command(argv) + [
            "-derivedDataPath", os.path.join(box.root, "derived")]
        with tempfile.TemporaryFile() as log:
            proc = subprocess.Popen(
                ["bash", os.path.join(box.tree.path, gate), "simulator", "--"]
                + words, cwd=os.path.join(box.tree.path, cwd), stdout=log,
                stderr=subprocess.STDOUT, start_new_session=True)
            timed_out = False
            try:
                proc.wait(timeout=seconds)
            except subprocess.TimeoutExpired:
                timed_out = True
            finally:
                if proc.poll() is None:
                    try:
                        os.killpg(proc.pid, signal.SIGTERM)
                    except OSError:
                        pass
                    proc.wait()
            log.seek(0)
            done = _Done(proc.returncode, timed_out, log.read())
    else:
        words = tf._with_names(argv)
        if any(os.path.basename(w) == "vitest" for w in words) \
                and not any(w.startswith("--reporter") for w in words):
            words.append("--reporter=verbose")
        done = box.run(words, cwd=cwd, timeout=seconds)
    return done, tf.read_run(done.output.decode("utf-8", "replace"))


def _same(runner_name, test):
    """Whether a runner's name is this test (XCTest and Blood prefix theirs
    with a class or a namespace). Where the runner names the file, and for
    Python the class, those must be this test's too: two tests may share a
    name."""
    path, _, own = test["id"].partition("::")
    where, named, rest = str(runner_name).partition("::")
    if named and re.search(r"\.(?:py|[cm]?[jt]sx?)$", where):
        # The runner counts its paths from its own folder.
        if path != where and not path.endswith("/" + where):
            return False
        if where.endswith(".py"):
            return rest.split("[", 1)[0] == own
    short, name = tf.short_name(runner_name), tf.short_name(test["name"])
    # Vitest puts the `describe` in front, with ` > `; a name may hold one too.
    return short == name or short.endswith(("." + name, " > " + name))


def _among(names, test):
    return any(_same(n, test) for n in names or [])


# --- the state -------------------------------------------------------------------

def _state_path(scratch):
    return os.path.join(scratch, "proof", "state.json")


def _load(scratch):
    try:
        with open(_state_path(scratch), encoding="utf-8") as fh:
            state = json.load(fh)
    except (OSError, ValueError):
        state = {}
    if not isinstance(state, dict):
        state = {}
    state.setdefault("tests", {})
    state.setdefault("plants", [])
    state.setdefault("seconds", 0.0)
    return state


def _save(scratch, state):
    os.makedirs(os.path.dirname(_state_path(scratch)), exist_ok=True)
    with open(_state_path(scratch), "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=1)


def _entry(state, test):
    """What is known about a test, forgotten once its body changes."""
    entry = state["tests"].get(test["id"])
    if not isinstance(entry, dict) or entry.get("digest") != test["digest"]:
        entry = state["tests"][test["id"]] = {"digest": test["digest"]}
    return entry


def _plants(state, test, harmless):
    return [p["results"][test["id"]] for p in state["plants"]
            if p["harmless"] is harmless and test["id"] in p["results"]
            and p["digests"].get(test["id"]) == test["digest"]]


def _planted(state):
    """Every mistake planted in this run, whatever became of the tests it was
    aimed at and whether or not it gave a result."""
    return max(state.get("planted", 0),
               sum(1 for p in state["plants"] if not p["harmless"]))


def verdict(test, state):
    entry = _entry(state, test)
    reads = "reads_text" in test["hints"] and not entry.get("promise")
    if entry.get("weak"):
        return "WEAK " + entry["weak"]
    harmless, mistakes = _plants(state, test, True), _plants(state, test, False)
    if "red" in harmless:
        return "WEAK wording"
    if entry.get("before") == "failed" and not reads:
        return "PROVEN before"
    if "caught" in mistakes and (not reads or "green" in harmless):
        return "PROVEN planted"
    if "survived" in mistakes and "caught" not in mistakes:
        return "WEAK survived"
    return "NOT PROVEN " + entry.get("reason", "not_tried")


# --- the verbs -------------------------------------------------------------------

def cmd_list(args, out):
    root = _root()
    tests = card_tests(root, _head(args.scratch), args.scratch)
    for test in tests:
        out("%s  %s  %s" % (test["id"], test["kind"], " ".join(test["hints"])))
    out("%d new or changed test(s)" % len(tests))
    return 0


def _unproven(state, args, tests, reason, out, why=""):
    for test in tests:
        _entry(state, test)["reason"] = reason
        out("NOT PROVEN %s: %s%s" % (reason, test["id"], why))
    _save(args.scratch, state)
    return 0


def _setup(args):
    root = _root()
    argv = list(args.argv)
    if argv and argv[0] == "--":
        argv = argv[1:]
    if not argv:
        raise Refused("no test command after --")
    folder = os.path.realpath(os.path.join(root, args.cwd) if args.cwd
                              else os.getcwd())
    cwd = os.path.relpath(folder, root)
    if cwd.split(os.sep)[0] == ".." or not os.path.isdir(folder):
        raise Refused("the tests run from a folder inside the project")
    head = _head(args.scratch)
    return root, argv, cwd, head, card_tests(root, head, args.scratch)


def _seconds_left(state, argv):
    left = _bound("PROOF_CARD_SECONDS", CARD_SECONDS) - state["seconds"]
    each = left if _compiled(argv) else _bound("PROOF_RUN_SECONDS", RUN_SECONDS)
    if "PROOF_RUN_SECONDS" in os.environ:
        each = _bound("PROOF_RUN_SECONDS", RUN_SECONDS)
    return left, min(left, each)


def _timed(state, box, argv, cwd, root, head):
    left, each = _seconds_left(state, argv)
    if left <= 0:
        return None, None
    started = time.monotonic()
    done, read = _run(box, argv, cwd, root, head, each)
    state["seconds"] = round(state["seconds"] + time.monotonic() - started, 3)
    return done, read


def cmd_before(args, out):
    root, argv, cwd, head, tests = _setup(args)
    state = _load(args.scratch)
    if not tests:
        out("no new or changed test")
        return 0
    try:
        with open_box(root, args.scratch, commit=head) as box:
            tree = box.tree.path
            for name in ("pre-ship-staged.patch", "pre-ship.patch"):
                patch = os.path.join(os.path.realpath(args.scratch), name)
                if os.path.getsize(patch) if os.path.exists(patch) else 0:
                    env = {k: v for k, v in os.environ.items()
                           if not k.startswith("GIT_")}
                    if subprocess.run(["git", "-C", tree, "apply", patch],
                                      env=env, capture_output=True).returncode:
                        return _unproven(state, args, tests, "unreadable", out,
                                         " (%s does not apply)" % name)
            for path in _delta(root, head):
                if not tf.is_test_path(path):
                    continue
                source = os.path.join(root, path)
                data = _read(source)
                if data is not None:
                    box.write(path, data)
                elif not os.path.lexists(source):
                    box.remove(path)
            done, read = _timed(state, box, argv, cwd, root, head)
    except NoSeal as exc:
        return _unproven(state, args, tests, "no_build", out, " (%s)" % exc)
    if done is None or done.timed_out:
        return _unproven(state, args, tests, "time", out)
    if not read["readable"]:
        reason = "no_build" if _compiled(argv) else "unreadable"
        return _unproven(state, args, tests, reason, out)
    for test in tests:
        if _among(read["failed"], test):
            word = "failed"
        elif read["broke"] or _among(read["never_ran"], test):
            word = "never_ran"
        elif _among(read["passed"], test) or (read["passed"] is None
                                              and done.returncode == 0):
            word = "green"
        else:
            out("before: not seen: %s" % test["id"])
            continue
        _entry(state, test)["before"] = word
        out("before: %s: %s" % ({"failed": "failed by its own check",
                                 "never_ran": "never ran",
                                 "green": "already green"}[word], test["id"]))
    _save(args.scratch, state)
    return 0


def cmd_plant(args, out):
    root, argv, cwd, head, tests = _setup(args)
    state = _load(args.scratch)
    aimed = []
    for aim in args.aim:
        found = [t for t in tests if aim in (t["id"], t["name"])
                 or t["id"].endswith(("::" + aim, "/" + aim))]
        if not found:
            raise Refused("no new or changed test is called %r" % aim)
        aimed += [t for t in found if t not in aimed]
    path = args.file
    if path not in _delta(root, head):
        raise Refused("%s is not a file this card changed" % path)
    if tf.is_test_path(path):
        raise Refused("a mistake is never planted in a test")
    data = _read(os.path.join(root, path))
    if data is None:
        raise Refused("%s cannot be read" % path)
    old, new = args.old.encode("utf-8"), args.new.encode("utf-8")
    if not old or old == new:
        raise Refused("--old and --new must differ")
    if data.count(old) != 1:
        raise Refused("--old must occur exactly once in %s (found %d)"
                      % (path, data.count(old)))
    if _phone(argv) and (not path.endswith(".swift") or _BUILD_FILE.search(path)):
        raise Refused("on the iPhone, a mistake goes in an app .swift source")
    if _phone(argv) and _UNSAFE_PHONE.search(" ".join((path, args.old, args.new))):
        raise Refused("on the iPhone, never plant in code that sends, deletes, "
                      "stops, signs or pairs")
    if args.harmless and any(_plants(state, t, True) for t in aimed):
        raise Refused("one harmless change a test")
    if not args.harmless and _planted(state) >= MISTAKES:
        return _unproven(state, args, aimed, "time", out,
                         " (%d mistakes already planted)" % MISTAKES)
    try:
        with open_box(root, args.scratch) as box:
            done, read = _timed(state, box, argv, cwd, root, head)
            if done is None or done.timed_out:
                return _unproven(state, args, aimed, "time", out)
            if done.returncode != 0 or read["failed"]:
                reason = "no_build" if _compiled(argv) or read["broke"] \
                    else "unreadable"
                return _unproven(state, args, aimed, reason, out,
                                 " (the unplanted run is not green)")
            if read["passed"] is not None:
                unrun = [t for t in aimed if not _among(read["passed"], t)]
                if unrun:
                    raise Refused("the unplanted run did not run %s" % unrun[0]["id"])
            elif not read["ran"] or any(
                    not any(t["name"] in word for word in argv) for t in aimed):
                # Nothing printed says the aimed test ran; the command must.
                return _unproven(state, args, aimed, "unreadable", out,
                                 " (this runner prints no passing names: name "
                                 "the aimed test in the command)")
            box.write(path, data.replace(old, new))
            if not args.harmless:
                state["planted"] = _planted(state) + 1
            done, read = _timed(state, box, argv, cwd, root, head)
    except NoSeal as exc:
        return _unproven(state, args, aimed, "no_build", out, " (%s)" % exc)
    if done is None or done.timed_out:
        return _unproven(state, args, aimed, "time", out)
    if done.returncode != 0 and not read["failed"]:
        reason = "no_safe_mistake" if read["broke"] or read["never_ran"] \
            else "unreadable"
        return _unproven(state, args, aimed, reason, out,
                         " (the change stopped the run)")
    results, lines = {}, []
    for test in aimed:
        red = _among(read["failed"], test)
        if not red and _among(read["never_ran"], test):
            _entry(state, test)["reason"] = "no_safe_mistake"
            lines.append("NOT PROVEN no_safe_mistake: %s" % test["id"])
            continue
        if not red and read["passed"] is not None \
                and not _among(read["passed"], test):
            # Stopped at another test (`-x`), say: green was never seen.
            _entry(state, test)["reason"] = "unreadable"
            lines.append("NOT PROVEN unreadable: %s (it did not run)" % test["id"])
            continue
        if args.harmless:
            results[test["id"]] = "red" if red else "green"
            lines.append("%s on a harmless change: %s"
                         % ("RED" if red else "GREEN", test["id"]))
        else:
            results[test["id"]] = "caught" if red else "survived"
            lines.append("%s: %s" % ("CAUGHT" if red else "SURVIVED", test["id"]))
    if results:
        state["plants"].append({
            "harmless": bool(args.harmless), "file": path, "results": results,
            "digests": {t["id"]: t["digest"] for t in aimed
                        if t["id"] in results}})
    _save(args.scratch, state)
    for line in lines:
        out(line)
    return 0


def _stated(pairs, tests, allowed):
    for pair in pairs or []:
        name, _, reason = pair.rpartition("=")
        found = [t for t in tests if name in (t["id"], t["name"])]
        if not found or reason not in allowed:
            raise Refused("%r: a listed test and one of %s" % (pair, ", ".join(allowed)))
        for test in found:
            yield test, reason


def cmd_report(args, out):
    root = _root()
    tests = card_tests(root, _head(args.scratch), args.scratch)
    state = _load(args.scratch)
    for test, reason in _stated(args.weak, tests, WEAK_REASONS):
        _entry(state, test)["weak"] = reason
    for test, reason in _stated(args.unproven, tests, UNPROVEN_REASONS):
        _entry(state, test)["reason"] = reason
    for name in args.promise or []:
        found = [t for t in tests if name in (t["id"], t["name"])]
        if not found:
            raise Refused("no new or changed test is called %r" % name)
        for test in found:
            _entry(state, test)["promise"] = True
    rows = [(t, verdict(t, state)) for t in tests]
    count = lambda word: sum(1 for _, v in rows if v.startswith(word))
    # Every mistake and every weak finding of the run, so a weak test later
    # repaired or taken out still counts.
    planted = [p for p in state["plants"] if not p["harmless"]]
    caught = sum(1 for p in planted if "caught" in p["results"].values())
    state["found_weak"] = sorted(set(state.get("found_weak") or []) | {
        t["id"] for t, v in rows if v.startswith("WEAK")})
    record = {
        "v": 1, "at": int(time.time()), "new": len(rows),
        "before": count("PROVEN before"), "planted": count("PROVEN planted"),
        "weak": count("WEAK"), "not_proven": count("NOT PROVEN"),
        "first_weak": len(state["found_weak"]),
        "mistakes": len(planted), "caught": caught,
        "survived": len(planted) - caught,
        "seconds": int(round(state["seconds"])),
        "tests": [{"id": t["id"], "verdict": v} for t, v in rows]}
    _save(args.scratch, state)
    with open(os.path.join(args.scratch, "proof.json"), "w",
              encoding="utf-8") as fh:
        json.dump(record, fh, indent=1)
    shutil.rmtree(os.path.join(args.scratch, "proof", "copies"), ignore_errors=True)
    for test, word in rows:
        out("%s: %s%s" % (word, test["id"], " (the text is the promise)"
                          if _entry(state, test).get("promise") else ""))
    out("Test proof: %d new, %d proven, %d weak, %d not proven; %d of %d "
        "mistakes caught" % (record["new"], record["before"] + record["planted"],
                             record["weak"], record["not_proven"],
                             record["caught"], record["mistakes"]))
    return 0


def cmd_figures(args, out):
    """A line per project from the run records (`ship-runs.jsonl`)."""
    loop = _sibling("loop")
    since = time.time() - args.days * 86400
    projects = {}
    for row in loop._rows(args.ledger or loop.ship_runs_path(os.environ)):
        at = row.get("at")
        if isinstance(at, (int, float)) and at >= since:
            # An older row names only where the run ran: a card's folder
            # belongs to the project above it.
            where = str(row.get("project") or row.get("root") or "?")
            projects.setdefault(where.split("/.worktrees/")[0], []).append(row)
    if not projects:
        out("not recorded: no build run in the last %d days" % args.days)
    num = lambda p, k: p[k] if isinstance(p.get(k), (int, float)) else 0
    for project in sorted(projects):
        rows = projects[project]
        proofs = [r["test_proof"] for r in rows
                  if isinstance(r.get("test_proof"), dict)]
        name = os.path.basename(project.rstrip("/")) or project
        if not proofs:
            out("%s: not recorded (0 of %d cards with a proof)" % (name, len(rows)))
            continue
        total = lambda key: sum(num(p, key) for p in proofs)
        out("%s: %d of %d cards with a proof; %d of %d new tests proven; %d of "
            "%d mistakes caught; %d not proven; median %d s"
            % (name, len(proofs), len(rows), total("before") + total("planted"),
               total("new"), total("caught"), total("mistakes"),
               total("not_proven"),
               statistics.median([num(p, "seconds") for p in proofs])))
    return 0


def main(argv=None, out=print):
    words = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(prog="proof.py", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("list", "before", "plant", "report"):
        p = sub.add_parser(name)
        p.add_argument("--scratch", required=True)
        if name in ("before", "plant"):
            p.add_argument("--cwd", default="")
            p.add_argument("argv", nargs=argparse.REMAINDER)
        if name == "plant":
            p.add_argument("--file", required=True)
            p.add_argument("--old", required=True)
            p.add_argument("--new", required=True)
            p.add_argument("--aim", action="append", required=True)
            p.add_argument("--harmless", action="store_true")
        if name == "report":
            p.add_argument("--weak", action="append")
            p.add_argument("--unproven", action="append")
            p.add_argument("--promise", action="append")
    figures = sub.add_parser("figures")
    figures.add_argument("--days", type=int, default=30)
    figures.add_argument("--ledger", default="")
    args = ap.parse_args(words)
    if not all(hasattr(tf, n) for n in ("read_run", "list_tests", "short_name")):
        out("REFUSED: the tests_first.py beside proof.py is an older one; take "
            "the pack's copy")
        return 2
    try:
        # A compiled build waits its turn like any other (`tools/suite_lock.py`).
        if args.cmd in ("before", "plant") and _compiled(args.argv) \
                and not os.environ.get("PROOF_LOCKED"):
            root = _root()
            try:
                fault = _fault_box(root, _head(args.scratch))
            except NoSeal:
                fault = None  # the verb itself reports it
            if fault is not None:
                waiting = subprocess.Popen(
                    [sys.executable, os.path.join(root, "tools", "suite_lock.py"),
                     "--label", "proof", "--", sys.executable,
                     os.path.abspath(__file__)] + words,
                    env=dict(os.environ, PROOF_LOCKED="1"))
                try:
                    return waiting.wait()
                finally:
                    if waiting.poll() is None:
                        waiting.terminate()
        return {"list": cmd_list, "before": cmd_before, "plant": cmd_plant,
                "report": cmd_report, "figures": cmd_figures}[args.cmd](args, out)
    except Refused as exc:
        out("REFUSED: %s" % exc)
        return 2


if __name__ == "__main__":
    # A stopped proof takes its test run with it: every `finally` above runs.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    sys.exit(main())
