#!/usr/bin/env python3
"""other_mac.py: test runs on another Mac of the person's.

    python3 tools/other_mac.py check --id ID
    python3 tools/other_mac.py prepare --id ID
    python3 tools/other_mac.py trial --id ID [--kind host|panel|phone]
    python3 tools/other_mac.py follow --commit SHA --root FOLDER --verdict FILE
    python3 tools/other_mac.py project --run R --variant V -- NAME...
    python3 tools/other_mac.py project-look --id ID --root FOLDER
    python3 tools/other_mac.py trial --id ID --kind project --root FOLDER
    python3 tools/other_mac.py project-off

The last four are another project's own checks (`other_mac_projects.py`).

`tools/suite_lock.py` asks `go` before it stands in the line: a run from a work
folder goes to a free machine as one exact copy of the code, and only numbers
and test names come back, for that same copy. Anything else than a clear answer
means the run happens here. `follow` is the merge check's shadow: it tests the
same commit there while this Mac decides, and counts how often both agree. The
daemon starts the first three on a person's press and reads their JSON lines.

The machines are the person's list, `test-machines.json` beside the test line's
lock; this tool never writes it. The rules of the list, the slots and the one
ssh command are `host/dark_army_daemon/machine_link.py`; what runs there is
`machine_runner.py` beside it. The contract is `docs/testing-machines.md`.

Stdlib only and Python 3.9-compatible, like `suite_lock.py`.
"""

from __future__ import annotations

import argparse
import atexit
import contextlib
import fnmatch
import hashlib
import importlib.util
import json
import os
import queue
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "host/dark_army_daemon"


def _load(name: str, path: Path):
    wrote, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec = importlib.util.spec_from_file_location(name, str(path))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = wrote
    return module


link = _load("dark_army_machine_link", SOURCES / "machine_link.py")
rules = _load("dark_army_machine_projects", SOURCES / "machine_projects.py")


def projects():
    """`other_mac_projects.py`, reading this module's own names as they are."""
    module = _load("dark_army_other_mac_projects",
                   Path(__file__).with_name("other_mac_projects.py"))

    class Me:
        def __getattr__(self, name):
            return globals()[name]
    module.om = Me()
    return module

#: Reaching and asking together; sending; silence; one run in all.
ASK, SEND, SILENT, MOST = 20.0, 300.0, 30.0, 1920.0
#: Asking about Xcode and its simulators takes longer the first time.
ASK_XCODE = 60.0
#: How long the shadow waits for this Mac's verdict, its wait in the line
#: included. It holds no place there meanwhile and ends with the check.
VERDICT = 4 * 3600.0
#: A card's run there with a number of tests outside these shares of this Mac's
#: last merge check is no answer.
FEWEST, MOST_TESTS = 0.9, 1.25
BEAT = 5.0
GRACE = 5.0
#: How many machines are asked for one run.
ASKED = 2
#: A few red tests are run again here; more than this is a whole run here.
RED_MOST = 25
#: Test classes of the Mac app or the iPhone that run again here at most.
CLASSES_MOST = 6
KNOWN = 200
PREPARE_MOST = 1800.0
#: New files with such a name never leave this Mac (`enrollment._SECRET_GLOBS`
#: and four more), in any part of the path.
SECRET_GLOBS = (".env", ".env.*", "*.pem", "*.key", "id_rsa*", "id_ed25519*",
                "*.p12", "*.keystore", "*.p8", ".netrc", "*.mobileprovision",
                "credentials*.json")
#: The names of a trial's failed tests, in the machine's own private folder.
FAILED_NAME = "trial-failed.txt"
#: `name.Class/test`, as both Swift tools name a test.
SWIFT_NAME = re.compile(r"^[A-Za-z_]\w*\.([A-Za-z_]\w*)/([A-Za-z_]\w*)$", re.ASCII)
HOST_NAME = re.compile(r"^tests/[A-Za-z0-9_/]+\.py(::|$)")
#: A panel run as `gate.sh` and `CLAUDE.md` write it, with its classes if any.
PANEL_RUN = re.compile(r"(cd panel && )?swift build --build-tests && "
                       r"python3 \.\./tools/panel_tests\.py(?: --only((?: [A-Za-z_]\w*)+))?",
                       re.ASCII)
#: The iPhone whose runs may go. Always the same one: it may still be on after a
#: run that was cut off, and then it is used again, never a second beside it.
PHONE = "iPhone Air"
#: Options of an iPhone run that change nothing about what is tested, with
#: their number of values. Any other option keeps the run here.
PHONE_PLAIN = {"-skipPackagePluginValidation": 0, "-derivedDataPath": 1,
               "-parallel-testing-enabled": 1}
#: What says here that a test ran: Xcode's line, and the panel tool's for a class.
RAN = re.compile(r"^Test Case '-\[(\S+) (\S+)\]' (?:passed|failed|skipped)")
RAN_CLASS = re.compile(r"^panel class: (\w+) ")
SKIPPED = re.compile(r"-\[(\S+) (\S+)\](?:' skipped| : Test skipped)")
PHONE_ONLY = re.compile(r"-only-testing:([A-Za-z_]\w*(?:/[A-Za-z_]\w*){0,2})", re.ASCII)
#: Where the test classes of each kind are.
CLASSES = {"panel": "panel/Tests/%s/**/*.swift", "phone": "ios/%s/**/*.swift"}
#: A run told where to write its pictures writes them on this Mac.
ASKS_PICTURES = re.compile(
    r"^(?:DARK_ARMY_(?:LOOK_|LOCK_LOOK|QUEUE_OUT|SHOW_TEST_|FAST_TESTS)|CHAT_PICTURE_"
    r"|BOB_(?:COLLABORATION_MANUAL|DEMO_|LOCKSCREEN_)|SIGNAL_BOARD_|TEST_RUNNER_)")
REQUIREMENTS = ("host/requirements.txt", "host/requirements-dev.txt")
#: Reasons nobody needs to read again for each run.
QUIET = ("off", "kind_off", "not_now", "resting")
WORDS = {
    "not_ready": "it needs Prepare again", "unreachable": "it does not answer",
    "untrusted": "it does not know this Mac, or is not the one it was",
    "battery": "its battery is under %d %%" % link.BATTERY_LEAST,
    "would_sleep": "off its charger with the lid closed it would fall asleep",
    "unplugged": "it is off its charger and does not say how full its battery is",
    "hot": "it is too warm",
    "disk": "its disk is nearly full", "asleep": "it is asleep",
    "signed_out": "nobody is signed in on its screen", "busy": "it is busy",
    "secret_file": "a new file here looks like a key or a password",
    "lost": "the connection was lost",
    "not_built": "the code did not compile there",
    "not_started": "its tests did not start there",
    "locked": "a locked file in its build folder has to be unlocked there by hand, "
              "with chflags -h nouchg", "unclear": "its answer was not clear"}


#: Words of a Swift run only; on record and on the page all are `unclear`.
SWIFT_ONLY = ("not_built", "not_started", "locked")
#: And of a project's run only; on record they are `not_ready` or `unclear`.
PROJECT_ONLY = ("no_chrome", "no_node", "no_wall", "unknown_need", "chrome_walled")
WORDS.update({
    "no_chrome": "it has no Google Chrome. Install it there from google.com/chrome "
                 "and open it once.",
    "no_node": "it has no new enough Node. Install Node there, for example with Homebrew.",
    "no_wall": "the wall around a project's code does not hold there, so nothing of it "
               "was run",
    "unknown_need": "it does not know something this project needs",
    "chrome_walled": "Chrome cannot start inside the wall yet, so a project that needs "
                     "it runs here"})


class Nothing(Exception):
    """Nothing was proved there; its text is a word of `link.WHY_HERE`."""

    #: The tests were on their way there already.
    started = False
    #: Every word for what that Mac lacks, when it said several.
    missing: tuple = ()


class Told(Exception):
    """A signal told this program to go."""


# --- the exact copy ----------------------------------------------------------------


def _git(*args: str, env=None, raw: bool = False):
    base = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    base.update({"GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"}, **(env or {}))
    done = subprocess.run(["git", "-c", "core.fsmonitor=false", "-c",
                           "core.hooksPath=/dev/null", *args], env=base,
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, timeout=120)
    if done.returncode:
        raise Nothing("unclear")
    return done.stdout if raw else done.stdout.decode("utf-8", "surrogateescape").rstrip("\n")


def _names(text: str) -> set:
    return {n for n in text.split("\0") if n}


class Copy:
    """One commit, held in a throwaway repository that borrows the real one's
    objects. Nothing is written to the real one."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.spare = Path(tempfile.mkdtemp(prefix="dark-army-copy-"))
        self.commit = self.tree = ""
        self.stamps: dict = {}
        try:
            objects = _git("-C", str(root), "rev-parse", "--path-format=absolute",
                           "--git-path", "objects")
            _git("init", "-q", "--bare", str(self.spare))
            (self.spare / "objects/info/alternates").write_text(objects + "\n")
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        shutil.rmtree(str(self.spare), ignore_errors=True)

    def git(self, *args: str, **env: str) -> str:
        return _git("--git-dir", str(self.spare), *args, env=env)

    def take(self, commit: str) -> "Copy":
        self.commit = commit
        self.tree = self.git("rev-parse", commit + "^{tree}")
        self.git("update-ref", "refs/heads/run", commit)
        return self

    def no_secrets(self, head: str, more=()) -> None:
        """`Nothing` when a name that looks like a secret is among `more` or
        among all that `head` would carry beyond main: its commits travel too, so
        a file that a later one deleted or renamed counts."""
        since = self.git("merge-base", head, _main_commit(self.root))
        old = _names(self.git("ls-tree", "-r", "-z", "--name-only", "--full-tree",
                              since))
        # Each commit against each parent. A list of the contents would name one
        # that was renamed only once.
        sent = _names(self.git(
            "-c", "log.showRoot=true", "log", "--diff-merges=separate", "--no-renames",
            "--no-show-signature", "--diff-filter=A", "--name-only", "--format=", "-z",
            since + ".." + head))
        if any(fnmatch.fnmatchcase(part, glob) for name in {*sent, *more} - old
               for part in name.lower().split("/") for glob in SECRET_GLOBS):
            raise Nothing("secret_file")

    def freeze(self) -> "Copy":
        """The folder as it stands, new files included, as one commit: `HEAD`
        itself when nothing differs. The same files give the same id."""
        head = _git("-C", str(self.root), "rev-parse", "HEAD")
        exclude = Path(_git("-C", str(self.root), "rev-parse", "--path-format=absolute",
                            "--git-path", "info/exclude"))
        (self.spare / "info").mkdir(exist_ok=True)
        if exclude.is_file():
            shutil.copyfile(str(exclude), str(self.spare / "info/exclude"))
        self.git("read-tree", head)
        _git("-C", str(self.root), "--git-dir", str(self.spare), "--work-tree",
             str(self.root), "add", "-A")
        there = _names(self.git("ls-files", "-z"))
        real = _names(_git("-C", str(self.root), "ls-files", "-z"))
        if any(os.path.lexists(str(self.root / name)) for name in real - there):
            raise Nothing("unclear")  # added by force: the copy would lack it
        self.no_secrets(head, there)
        tree = self.git("write-tree")
        if tree == self.git("rev-parse", head + "^{tree}"):
            return self.take(head)
        when = self.git("show", "-s", "--format=%ct +0000", head)
        who = {"GIT_%s_%s" % (a, b): v for a in ("AUTHOR", "COMMITTER") for b, v in (
            ("NAME", "Dark Army"), ("EMAIL", "tests@localhost"), ("DATE", when))}
        return self.take(self.git("commit-tree", tree, "-p", head, "-m", "tested copy", **who))

    def known(self) -> list:
        return self.git("rev-list", "-n", str(KNOWN), self.commit).split()

    def stamp(self, commit: str = "") -> str:
        """The test tools this commit asks for (`machine_runner.stamp_of`)."""
        commit = commit or self.commit
        if commit not in self.stamps:  # a commit's files never change
            texts = [_git("--git-dir", str(self.spare), "show",
                          "%s:%s" % (commit, path), raw=True)
                     for path in REQUIREMENTS]
            self.stamps[commit] = hashlib.sha256(b"\0".join(texts)).hexdigest()
        return self.stamps[commit]

    def bundle(self, have: str) -> Path:
        path = self.spare / "out.bundle"
        base = ["^" + have] if have else []
        if have == self.commit:  # a bundle needs something new in it
            base = ["^" + p for p in self.git("rev-list", "--parents", "-n", "1",
                                              have).split()[1:]]
        self.git("bundle", "create", "-q", str(path), "refs/heads/run", *base)
        return path


# --- the connection --------------------------------------------------------------------


class Talk:
    """One ssh to one machine. Every read and write is on a thread of its own,
    so a silent machine costs the time limits and nothing else."""

    def __init__(self, machine: dict, folder: Path, head: dict) -> None:
        self.inbox: "queue.Queue" = queue.Queue()
        self.outbox: "queue.Queue" = queue.Queue()
        self.stderr = b""
        self.spoke = time.monotonic()
        self.proc = subprocess.Popen(
            link.ssh_argv(machine, folder), env=link.ssh_env(), cwd="/",
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            start_new_session=True)
        for work in (self._write, self._read, self._listen):
            threading.Thread(target=work, daemon=True).start()
        self.send(link.program(SOURCES, "machine_sensors", "machine_watch", "machine_link",
                               "machine_projects", "machine_wall", "machine_runner"))
        self.send((json.dumps(head) + "\n").encode())

    def send(self, data) -> None:
        """Bytes, or a file's path."""
        self.outbox.put(data)

    def _write(self) -> None:
        pipe = self.proc.stdin
        try:
            while True:
                try:
                    data = self.outbox.get(timeout=BEAT)
                except queue.Empty:
                    data = b".\n"
                if data is None:
                    break
                if isinstance(data, Path):
                    with open(data, "rb") as handle:
                        shutil.copyfileobj(handle, pipe, 1 << 16)
                else:
                    pipe.write(data)
                pipe.flush()
        except (OSError, ValueError):
            pass
        try:
            pipe.close()
        except (OSError, ValueError):
            pass

    def _read(self) -> None:
        total = 0
        while True:
            line = self.proc.stdout.readline(1 << 16)
            total += len(line)
            if not line or total > 1 << 20:
                self.inbox.put(None)
                return
            try:
                got = json.loads(line)
            except (ValueError, RecursionError):
                got = {}
            self.inbox.put(got if isinstance(got, dict) else {})

    def _listen(self) -> None:
        self.stderr = self.proc.stderr.read(4096)
        while self.proc.stderr.read(4096):
            pass

    def hear(self, wait: float, told=None) -> dict:
        """The next line. `Nothing` when none comes in time."""
        until = time.monotonic() + wait
        while True:
            if told:
                raise Told()
            left = until - time.monotonic()
            if left <= 0:
                raise Nothing("lost")
            try:
                got = self.inbox.get(timeout=min(0.5, left))
            except queue.Empty:
                continue
            if got is None:
                raise Nothing("lost")
            if "no" in got:
                why = got["no"]
                known = (*link.WHY_HERE, *SWIFT_ONLY, *PROJECT_ONLY, "tools")
                nothing = Nothing(why if why in known else "unclear")
                said = got.get("missing")
                if isinstance(said, list):
                    nothing.missing = tuple(w for w in said if w in known)
                raise nothing
            return got

    def first(self, told=None, wait=None) -> dict:
        """The first answer; a connection that failed has its own word."""
        try:
            return self.hear(ASK if wait is None else wait, told)
        except Nothing as nothing:
            if str(nothing) != "lost":
                raise
            try:
                code = self.proc.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                raise Nothing("unreachable") from None
            time.sleep(0.05)  # its last words
            raise Nothing(link.ssh_said(self.stderr.decode("utf-8", "replace"))
                          if code == 255 else "not_ready") from None

    def close(self) -> None:
        """Close the input, which ends everything there, then the ssh."""
        self.outbox.put(None)
        try:
            self.proc.wait(timeout=GRACE)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()


def _count(value) -> int:
    if type(value) is not int or not 0 <= value <= 10 ** 7:
        raise Nothing("unclear")
    return value


def result_of(line: dict, copy: Copy, exists, kind: str = "cards") -> dict:
    """The last line of a run as checked values, or `Nothing`."""
    swift = kind in link.SWIFT_KINDS
    if line.get("done") is not True or line.get("ids") != [copy.commit, copy.tree]:
        raise Nothing("unclear")
    out = {k: _count(line.get(k)) for k in ("code", "seconds", "passed", "failed",
                                            "skipped", "other")}
    names, unrun = line.get("names"), line.get("unrun", [])
    if not isinstance(names, list) or not isinstance(unrun, list) or not all(
            isinstance(n, str) and len(n) <= 500 and n.isprintable()
            and (SWIFT_NAME if swift else HOST_NAME).match(n) for n in names + unrun):
        raise Nothing("unclear")
    out["names"], out["unrun"] = names, unrun
    out["green"] = out["code"] == 0 and not out["failed"] and out["passed"] > 0
    named = len(names) == min(out["failed"], len(names)) and len(set(names)) == len(names)
    if not out["green"] and not (out["code"] == 1 and out["failed"] and named):
        raise Nothing("unclear")
    if not all(exists(n.split("/", 1)[0] if swift else n.split("::", 1)[0])
               for n in names + unrun):
        raise Nothing("unclear")
    out["total"] = sum(out[k] for k in ("passed", "failed", "skipped", "other"))
    return out


def test_there(machine: dict, state: dict, folder: Path, copy: Copy, asleep: list,
               check_tools: bool, exists, tell, told=None, swift=None, more=None,
               reader=None) -> dict:
    """One run of `copy` on this machine: the whole host suite, or what `swift`
    says. `more(talk, answer)` sends what follows the copy and `reader(line)`
    reads the last answer. `Nothing` says why there is no answer; it carries
    `started` once the tests were on their way."""
    if not swift and state.get("venv_stamp") not in (None, copy.stamp()):
        raise Nothing("not_ready")
    started, known = time.monotonic(), copy.known()
    project = bool(swift) and swift["kind"] == "project"  # it has no stamp of ours
    talk = Talk(machine, folder, {
        "do": "run", "id": secrets.token_hex(8), "commit": copy.commit,
        "tree": copy.tree, "known": known, "stamp": "" if project else copy.stamp(),
        "asleep": asleep, "workers": link.workers(machine),
        "most": 1 if swift else machine["runs_at_once"], "digest": bool(check_tools),
        **(swift or {"kind": "host", "only": []})})
    sent = False
    try:
        answer = talk.first(told, ASK_XCODE if swift else ASK)
        if answer.get("ready") is not True:
            raise Nothing("unclear")
        if check_tools and (not state["venv_digest"]
                            or answer.get("digest") != state["venv_digest"]):
            raise Nothing("not_ready")
        have = answer.get("have")
        path = copy.bundle(have if have in known else "")
        talk.send((json.dumps({"bundle": path.stat().st_size}) + "\n").encode())
        talk.send(path)
        if more:
            more(talk, answer)
        sent = True
        wait = SEND
        while True:
            if time.monotonic() - started > MOST:
                raise Nothing("lost")
            line = talk.hear(wait, told)
            wait = SILENT
            if line.get("beat") is not True:
                if reader:
                    return reader(line)
                return result_of(line, copy, exists, swift["kind"] if swift else "cards")
            percent = line.get("percent")
            tell(percent if type(percent) is int and 0 <= percent <= 100 else None)
    except Nothing as nothing:
        nothing.started = sent
        raise
    finally:
        talk.close()


# --- choosing one -------------------------------------------------------------------------


def send(folder: Path, lock: Path, kind: str, copy_of, line: dict, asleep=(),
         would_wait: bool = False, exists=lambda name: True, told=None, note=None,
         swift=None) -> "tuple[dict, dict]":
    """`(machine, result)` of a run somewhere else, or `Nothing`."""
    states, why, asked = link.read_state(folder), "off", 0
    now, listed = time.time(), link.read_list(folder)
    who = {m["id"]: _who(folder, m) for m in listed}
    for machine in link.in_order(listed, states, kind):
        state = states.get(machine["id"]) or link.state_of({}, machine["id"])
        no = link.not_now(machine, state, kind, now, would_wait)
        if no:
            why = no if why in QUIET else why
            continue
        if asked >= ASKED:
            break
        copy = copy_of()
        slot = dict(line, v=1, pid=os.getpid(), machine=machine["id"], kind=kind,
                    since=round(time.time(), 1), percent=None, commit=copy.commit)
        held = _places(lock, machine, slot)
        if not held:
            why = "busy"
            continue
        # While the place is held, its address and identity cannot change.
        if who[machine["id"]] not in [_who(folder, m) for m in link.read_list(folder)
                                      if m["on"]]:
            _free(held)
            why = "off"
            continue
        asked += 1

        def tell(percent, fd=held[0], slot=slot) -> None:
            if percent != slot["percent"]:
                slot["percent"] = percent
                link.write_slot(fd, slot)
            if note is not None:
                note()
        try:
            got = test_there(machine, state, folder, copy, list(asleep),
                             kind == "merges", exists, tell, told, swift)
            usual = state.get("here_total")
            if swift:  # the tests this very folder holds
                usual = 0 if swift["only"] else _written(copy.root, kind)
            if kind != "merges" and type(usual) is int and usual > 0 \
                    and not FEWEST * usual <= got["total"] <= MOST_TESTS * usual:
                raise _unclear()
        except Nothing as nothing:
            if told:  # a stop also ends what this program was waiting for
                raise Told() from None
            why = str(nothing)
            # Code that does not compile says nothing about the machine.
            if why != "not_built" and (swift or why != "not_ready"
                                       or not _asks_other_tools(copy, state)):
                link.rest(folder, machine["id"], "unclear" if why in SWIFT_ONLY else why, kind)
            if nothing.started:
                link.add_row(folder, machine=machine["id"], kind=kind,
                             card=line.get("card", ""), commit=copy.commit,
                             seconds=int(time.time() - slot["since"]),
                             why_here="unclear" if why in SWIFT_ONLY else why)
                raise
            continue
        finally:
            _free(held)

        def passed(state: dict, got=got) -> None:
            state["rest_until"], state["rest_why"] = 0.0, ""
            state["swift_rest"].pop(kind, None)
            if got["green"] and not (swift and swift["only"]):
                link.add_time(state, kind, got["seconds"])
        link.change_state(folder, machine["id"], passed)
        return machine, got
    raise Nothing(why)


def _places(lock: Path, machine: dict, slot: dict) -> list:
    """What a run holds there: a place, or for a Swift one every place."""
    if slot["kind"] in link.SWIFT_KINDS:
        return link.take_all(lock, machine["id"], slot)
    fd = link.take_slot(lock, machine, slot)
    return [] if fd is None else [fd]


def _free(held: list) -> None:
    for fd in held:
        os.close(fd)


def _sources(root: Path, kind: str, module: str = "*Tests") -> str:
    return "\n".join(p.read_text(encoding="utf-8", errors="replace")
                     for p in sorted(root.glob(CLASSES[kind] % module)))


def _written(root: Path, kind: str) -> int:
    """How many tests the folder's own files hold, near enough for a check."""
    return len(re.findall(r"^\s*(?:@\w+ )*func test\w*\(\)", _sources(root, kind), re.M))


def _who(folder: Path, machine: dict) -> tuple:
    """Which Mac an entry of the list stands for."""
    try:
        known = (link.key_folder(folder, machine["id"]) / "known_hosts").read_bytes()
    except OSError:
        known = b""
    return machine["id"], machine["address"], known


def _asks_other_tools(copy: Copy, state: dict) -> bool:
    """Whether only this one change asks for other test tools than the machine
    has: no reason to leave it alone."""
    try:
        return state.get("venv_stamp") == copy.stamp(
            _git("-C", str(copy.root), "rev-parse", "--verify", "main^{commit}"))
    except Nothing:
        return False


# --- a run of a card being built --------------------------------------------------------------


def wanted(tool, command: list, args, label: str = "") -> "dict | None":
    """`{kind, only}` of a run that may go to another Mac, or None: a
    whole host run, or a run of the Mac app's or the iPhone's tests, whole or by
    class, that somebody started in a work folder."""
    cwd = os.path.realpath(tool._cwd() or "/")
    folder = tool._card_folder(cwd)
    if (args.front or tool.for_review() or not tool.CARD_FOLDER.match(cwd)
            or os.path.realpath(folder) != str(ROOT)
            or os.environ.get("PYTEST_ADDOPTS")
            or os.environ.get("DARK_ARMY_TOOLING_ASLEEP") or args.run_limit is not None
            or args.idle_limit != tool.IDLE_LIMIT or args.memory_limit != tool.MEMORY_LIMIT):
        return None
    if tool.suite_of(command) == "host":
        return {"kind": "cards", "only": []} if folder != cwd else None
    words = tool._unwrapped(command)
    if len(words) != 3 or words[1] != "-c" or os.path.basename(words[0]) not in ("sh", "bash") \
            or "picture" in label.lower() or any(map(ASKS_PICTURES.match, os.environ)):
        return None
    panel = PANEL_RUN.fullmatch(words[2])
    if panel:
        here = cwd == str(ROOT) if panel.group(1) else cwd == str(ROOT / "panel")
        only = (panel.group(2) or "").split()
        # A folder from before this has no line for a test that left itself out.
        speaks = "panel skip: " in (ROOT / "tools/panel_tests.py").read_text(encoding="utf-8")
        return {"kind": "panel", "only": only} if here and speaks else None
    return _phone_run(tool, words)


def _phone_run(tool, words: list) -> "dict | None":
    """An iPhone run as its own shell would expand it, so `$IPHONE` is a name:
    this project, this scheme, the usual iPhone, and nothing that is not known."""
    check = tool._run_check()
    found = check.expanded(words) if check else None
    if found is None or os.path.realpath(found[0]) not in (str(ROOT), str(ROOT / "ios")):
        return None
    folder, rest, only, seen, build = found[0], list(found[1]), [], [], ""
    while rest:
        word = rest.pop(0)
        one = PHONE_ONLY.fullmatch(word)
        if one:
            only.append(one.group(1))
        elif word == "test":
            seen.append(word)
        elif word in ("-project", "-scheme", "-destination") and rest:
            value = rest.pop(0)
            if word == "-project":
                value = os.path.relpath(os.path.realpath(os.path.join(folder, value)), str(ROOT))
            seen.append(value)
        elif word in PHONE_PLAIN and len(rest) >= PHONE_PLAIN[word]:
            value = rest.pop(0) if PHONE_PLAIN[word] else ""
            build = os.path.join(folder, value) if word == "-derivedDataPath" else build
        else:
            return None
    if sorted(seen) != sorted(["test", "ios/BobPhone.xcodeproj", "BobPhone",
                               tool.DESTINATION + "name=" + PHONE]):
        return None
    return {"kind": "phone", "only": only, "build": build}


def _swift_head(run: dict) -> dict:
    """What a Swift run needs there: this Mac's Xcode, and the iPhone by its
    name on the newest iOS this Mac has, which is what Xcode takes here."""
    head = {"kind": run["kind"], "only": run["only"], "xcode": _xcode_here()[1]}
    if run["kind"] == "phone":
        head["phone"] = [PHONE, _runtime_here()]
    return head


def _ask_xcode(*argv: str) -> str:
    try:
        return subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=30).stdout.decode()
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError):
        return ""


def _xcode_here() -> tuple:
    found = re.search(r"^Xcode (\S+)\s+Build version (\S+)",
                      _ask_xcode("/usr/bin/xcodebuild", "-version"))
    return found.groups() if found else ("", "")


def _runtime_here() -> str:
    """The newest plain iOS a simulator here can have, by its long name. One made
    for a single model (`…iOS-27-2-iPhone19-4`) holds no other iPhone."""
    try:
        found = json.loads(_ask_xcode("/usr/bin/xcrun", "simctl", "list", "runtimes", "-j"))
        return max((tuple(int(n) for n in r["version"].split(".")), r["identifier"])
                   for r in found["runtimes"]
                   if r["isAvailable"] and re.search(r"\.iOS-[0-9-]+$", r["identifier"]))[1]
    except (ValueError, KeyError, TypeError):
        return ""


def would_wait(tool, path: Path, kind: str = "cards") -> bool:
    """Whether a run of this kind would stand in the line here now. An iPhone run
    never goes beside another."""
    mine = kind if kind in link.SWIFT_KINDS else "host"
    going = tool.going_places(path)
    if len(going) > 1 or going and kind == "phone" or any(
            tool.holder_kind(i) in (mine, "", *(["phone"] if kind == "panel" else []))
            for i in going.values()):
        return True
    try:
        return bool(os.listdir(str(path) + ".queue"))
    except OSError:
        return False


class Went:
    """What `go` answers: `code` when the run is over, else None and why it is
    this Mac's after all."""

    def __init__(self, folder: Path, card: str, kind: str = "cards") -> None:
        self.folder, self.card, self.kind = folder, card, kind
        self.code: "int | None" = None
        self.why = ""
        self.tried = False
        #: The few that failed there, as a command for this Mac's line; `settle`
        #: says at its end what both runs together mean.
        self.instead: "list | None" = None
        self.settle = lambda code: code

    def ran_here(self, code: int, seconds: float) -> None:
        """The run a machine did not take has ended here."""
        if self.why and self.why not in ("off", "kind_off", "not_now"):
            link.add_row(self.folder, kind=self.kind, card=self.card, why_here=self.why,
                         seconds=int(seconds),
                         result={0: "passed", 1: "failed"}.get(code, "nothing"))


def _say(words: str) -> None:
    print("suite lock: " + words, file=sys.stderr, flush=True)


def go(tool, command: list, label: str, args, path: Path, at: float) -> "Went | None":
    """The run on another Mac, or the word for why it happens here."""
    folder = path.parent
    run, root = wanted(tool, command, args, label), ROOT
    if run is None or not any(m["on"] for m in link.read_list(folder)):
        return None
    kind, swift = run["kind"], None
    if kind in link.SWIFT_KINDS:  # nothing is asked of Xcode for a kind that is off
        if not any(m["on"] and m["kinds"][kind] for m in link.read_list(folder)):
            return None
        known = _known(root, kind)  # a misspelled class is told here, at once
        if not all(known("*Tests." + o if kind == "panel" else o.replace("/", ".", 1).split("/")[0])
                   for o in run["only"] if kind == "panel" or "/" in o):
            return None
        swift = _swift_head(run)
        if not swift["xcode"] or not all(swift.get("phone", ["-"])):
            return None
    card = tool.card_of(tool._cwd())
    went = Went(folder, card, kind)
    told: list = []
    previous = {}
    for name in tool.LEAVE_SIGNALS:
        signum = getattr(signal, name)
        if signal.getsignal(signum) != signal.SIG_IGN:
            previous[signum] = signal.signal(signum, lambda *_: told.append(1))
    began = time.monotonic()
    copies: list = []

    def copy_of() -> Copy:
        if not copies:
            copies.append(Copy(root))
            copies[0].freeze()
        return copies[0]

    said = [began]

    def left() -> None:
        _say("left the other Mac after %s; nothing was proved — not a test failure"
             % tool._span(time.monotonic() - began))
        went.code = tool.EXIT_TIMEOUT
        tool.record(path, dict(tool._row(label, at, 0.0, "left", went.code,
                                         time.monotonic() - began, command=command), **more))

    def note() -> None:
        if time.monotonic() - said[0] >= 60:
            said[0] = time.monotonic()
            _say("other Mac: testing, %s" % tool._span(said[0] - began))
    more = {"elsewhere": True}
    try:
        machine, got = send(folder, path, kind, copy_of, {
            "card": card, "label": label, "compare": False, "trial": False},
            would_wait=would_wait(tool, path, kind), told=told, note=note,
            exists=_known(root, kind), swift=swift)
        copy, only = copies[0], 0
        more.update(machine=machine["id"], commit=copy.commit, tree=copy.tree)
        code = 0
        if swift:
            row = {"machine": machine["id"], "kind": kind, "card": card,
                   "commit": copy.commit, "seconds": got["seconds"]}
            if not got["green"] or got["unrun"]:
                went.instead = _few(command, run, got)
                if not went.instead:
                    link.rest(folder, machine["id"], "unclear", kind)
                    raise _unclear()
                if told:
                    raise Told()
                went.tried = True
                went.settle = lambda code: _settle(
                    tool, folder, root, copy, got, row, run["log"], code)
                _say("%d failed on the other Mac and %d could not run there; "
                     "running those classes here" % (got["failed"], len(got["unrun"])))
                return went
            went.code = 0
            tool.record(path, dict(tool._row(label, at, 0.0, "own", 0,
                                             time.monotonic() - began, command=command), **more))
            _passed(folder, copy, got, row)
            return went
        if not got["green"]:
            if got["failed"] > RED_MOST or len(got["names"]) != got["failed"]:
                link.rest(folder, machine["id"], "unclear")
                raise _unclear()
            code = confirm(tool, command, args, root, copy, got, told)
            only = 0 if code else got["failed"]
        over = _over_budget(root)
        if told:
            raise Told()
        code = code or int(bool(over))
        if only:
            _say("%d failed only on the other Mac and pass here" % only)
            more["there_only"] = only
        went.code = code
        link.add_row(folder, machine=machine["id"], kind="cards", card=card,
                     commit=copy.commit, seconds=got["seconds"],
                     result="failed" if code else "passed",
                     passed=got["passed"], skipped=got["skipped"])
        tool.record(path, dict(tool._row(label, at, 0.0, "own", code,
                                         time.monotonic() - began, command=command), **more))
        print("suite lock: tested on the other Mac: commit %s, tree %s"
              % (copy.commit, copy.tree), flush=True)
        if over:
            print(over, flush=True)
        if not code or over and only == got["failed"]:
            skipped = ", %d skipped" % got["skipped"] if got["skipped"] else ""
            print("%d passed%s in %.2fs" % (got["passed"] + only, skipped, got["seconds"]),
                  flush=True)
    except Told:
        left()
    except Nothing as nothing:
        if told:
            left()
            return went
        words = WORDS.get(str(nothing), str(nothing))
        went.why = "unclear" if str(nothing) in SWIFT_ONLY else str(nothing)
        went.tried = nothing.started
        if "machine" in more:  # it answered, and its answer settled nothing
            link.add_row(folder, machine=more["machine"], kind=kind, card=card,
                         commit=more["commit"], why_here=went.why)
        if went.tried:
            _say("the other Mac proved nothing (%s); running here" % words)
        elif went.why not in QUIET:
            _say("other Mac not used (%s); running here as usual" % words)
    except Exception:
        if not told:
            raise
        left()
    finally:
        for copy in copies:
            copy.close()
        for signum, handler in previous.items():
            signal.signal(signum, handler)
    if told and went.code is None:
        left()
    return went


def _known(root: Path, kind: str):
    """Whether this folder has the test file of a name, or the class of a
    `Module.Class` among that module's own files."""
    if kind not in link.SWIFT_KINDS:
        return lambda name: (root / "host" / name).is_file()
    found: dict = {}

    def known(name: str) -> bool:
        module, _, wanted = name.partition(".")
        if module not in found:
            found[module] = set(re.findall(r"\bclass (\w+)", _sources(root, kind, module)))
        return wanted in found[module]
    return known


def _few(command: list, run: dict, got: dict) -> "list | None":
    """The run's own command for just the classes that were red there, or could
    not run there: a few. None when they are many, or not all named."""
    names = got["names"] + got["unrun"]
    classes = sorted({n.rsplit("/", 1)[0].replace(".", "/") for n in names})
    if len(names) > RED_MOST or len(classes) > CLASSES_MOST \
            or len(got["names"]) != got["failed"]:
        return None
    text = command[-1]
    if run["kind"] == "panel":
        text = text.split(" --only ")[0] + " --only " + " ".join(
            c.split("/")[1] for c in classes)
    else:
        text = "cd %s && xcodebuild test -project BobPhone.xcodeproj -scheme BobPhone " \
            '-destination "platform=iOS Simulator,name=%s" -skipPackagePluginValidation%s ' \
            "-parallel-testing-enabled NO%s" % (
                shlex.quote(str(ROOT / "ios")), PHONE,
                " -derivedDataPath " + shlex.quote(run["build"]) if run["build"] else "",
                "".join(" -only-testing:" + c for c in classes))
    # Both are read at the end (`_ran_here`): Xcode is content with a class it
    # does not find, and a test may leave itself out here too.
    folder = tempfile.mkdtemp(prefix="other-mac-")
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    run["log"] = os.path.join(folder, "here.log")
    text = "set -o pipefail; { %s; } 2>&1 | tee %s" % (text, shlex.quote(run["log"]))
    return [*command[:-1], text]


def _ran_here(log: str, kind: str, names: list) -> "int | None":
    """How many of these left themselves out here too; None when one of them
    did not run here at all."""
    ran, skipped = set(), set()
    with open(log, encoding="utf-8", errors="replace") as lines:
        for line in lines:
            found = (RAN_CLASS if kind == "panel" else RAN).match(line)
            if found:
                ran.add("/".join(found.groups()))
            found = SKIPPED.search(line)
            if found:
                skipped.add("/".join(found.groups()))
    wanted = {n.split("/")[0].split(".")[1] for n in names} if kind == "panel" else set(names)
    return len(skipped.intersection(names)) if wanted <= ran else None


def _settle(tool, folder: Path, root: Path, copy: Copy, got: dict, row: dict,
            log: str, code: int) -> int:
    """The few have run here, in their turn: only this Mac's red counts, and
    only for the code that was tested there."""
    if code not in (0, 1, 65):
        return code
    again = None
    try:
        again = Copy(root)
        same = again.freeze().tree == copy.tree
    except (Nothing, OSError):
        same = False
    finally:
        if again is not None:
            again.close()
    if not same:
        link.add_row(folder, **row, why_here="unclear")
        _say("the folder has changed since the other Mac tested it: nothing was "
             "proved; start this run again")
        return tool.EXIT_STUCK
    if code:
        link.add_row(folder, **row, result="failed", passed=got["passed"],
                     skipped=got["skipped"])
        return code
    again = got["names"] + got["unrun"]
    out = _ran_here(log, row["kind"], again)
    if out is None:
        link.add_row(folder, **row, why_here="unclear")
        _say("not every test that failed on the other Mac ran here: nothing was "
             "proved; start this run again")
        return tool.EXIT_STUCK
    if got["failed"]:
        _say("%d failed only on the other Mac and pass here" % got["failed"])
    _passed(folder, copy, dict(got, passed=got["passed"] + len(again) - out,
                               skipped=max(0, got["skipped"] - len(got["unrun"])) + out), row)
    return 0


def _passed(folder: Path, copy: Copy, got: dict, row: dict) -> None:
    """A Swift run that is over and green: its row, and the last lines in the
    words its own tool ends with, for whoever reads the log."""
    link.add_row(folder, **row, result="passed", passed=got["passed"], skipped=got["skipped"])
    lines = ["suite lock: tested on the other Mac: commit %s, tree %s"
             % (copy.commit, copy.tree),
             "Executed %d tests, with %d tests skipped and 0 failures in %.1f seconds"
             % (got["passed"] + got["skipped"], got["skipped"], got["seconds"])]
    if row["kind"] == "phone":
        lines[1:1] = ["Test Suite 'All tests' passed on the other Mac"]
        lines.append("** TEST SUCCEEDED **")
    print("\n".join(lines), flush=True)


def _over_budget(root: Path) -> str:
    """What the limit on tests says against this folder, or "". A whole run
    judges itself by it (`host/tests/budget_watch.py`), but not there: main, the
    limits and the person's yes are on this Mac. It runs under the main
    checkout's Python, never under one the card's folder could have put there."""
    rule = root / "tools/suite_budget.py"
    if not rule.is_file():
        return ""
    python = Path(_git("-C", str(root), "rev-parse", "--path-format=absolute",
                       "--git-common-dir")).parent / "host/.venv/bin/python"
    try:
        done = subprocess.run([str(python) if python.exists() else sys.executable,
                               str(rule), "card"], cwd=str(root),
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=300)
    except subprocess.TimeoutExpired:
        raise _unclear() from None
    return done.stdout.decode("utf-8", "replace") + "test budget: red" \
        if done.returncode else ""


def _unclear() -> Nothing:
    """An answer that settles nothing, after a run there."""
    nothing = Nothing("unclear")
    nothing.started = True
    return nothing


def confirm(tool, command: list, args, root: Path, copy: Copy, got: dict,
            told: list) -> int:
    """A few red tests from there, run here: only this Mac's red counts. 0 or
    1, or `Nothing` when it says neither."""
    nothing = _unclear()
    again = Copy(root)
    try:
        if again.freeze().tree != copy.tree:
            raise nothing  # the folder has moved on since
    except Nothing:
        raise nothing from None
    finally:
        again.close()
    _say("%d failed on the other Mac; running them here" % got["failed"])
    if told:
        raise Told()
    code, reason, _watch, signalled = tool.run_child(
        [tool._unwrapped(command)[0], "-q", "-p", "no:cacheprovider", *got["names"]], None,
        (args.idle_limit, tool.run_limit_for(command), args.memory_limit), time.monotonic())
    if signalled:
        raise Told()
    if reason is not None or code not in (0, 1):
        raise nothing
    return code


# --- the merge check's shadow -------------------------------------------------------------------


def compared(there: "dict | None", here: "dict | None") -> str:
    """What two runs of one commit say of each other. `here` decides the merge."""
    if there is None or here is None:
        return ""
    if there["green"]:
        if not here["green"]:
            return "wrong_yes"
        return "matched" if all(there[k] == here[k] for k in (
            "total", "passed", "skipped")) else ""
    return "only_there" if here["green"] else ""


def count_trust(state: dict, word: str) -> None:
    if word == "matched":
        state["trust"] += 1
    elif word == "wrong_yes":
        state["trust"] = 0
    elif word == "only_there":
        state["only_there"] = int(state.get("only_there") or 0) + 1


def _verdict(path: Path, copy: Copy) -> "dict | None":
    """What this Mac said of the same commit, once it has said it."""
    try:
        said = json.loads(path.read_text(encoding="utf-8"))
        if [said["commit"], said["tree"]] == [copy.commit, copy.tree] \
                and type(said["green"]) is bool and all(
                    type(said[k]) is int for k in ("total", "passed", "skipped")):
            return said
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def follow(tool, lock: Path, commit: str, root: Path, verdict: Path) -> int:
    """Test the merge commit on another Mac while this one decides. The check
    never waits for this program, reads nothing of it and shares no pipe."""
    folder, parent, began = lock.parent, os.getppid(), time.monotonic()
    os.nice(10)
    told: list = []
    for name in tool.LEAVE_SIGNALS:
        signal.signal(getattr(signal, name), lambda *_: told.append(1))
    asleep = os.environ.get("DARK_ARMY_TOOLING_ASLEEP", "").split()
    copies: list = []

    def copy_of() -> Copy:
        if not copies:
            copies.append(Copy(root))
            copies[0].take(commit).no_secrets(commit)
        return copies[0]
    try:
        for old in verdict.parent.glob("verdict-*"):  # of a check that was killed
            if time.time() - old.stat().st_mtime > 86400:
                old.unlink()
        if not all(re.match(r"^test_[a-z0-9_]+\.py$", n) for n in asleep):
            return 1
        card = tool.card_of(str(root))
        machine, got = send(folder, lock, "merges", copy_of, {
            "card": card, "label": "merge", "compare": True, "trial": False},
            asleep=asleep, would_wait=True, told=told)
        here = _verdict(verdict, copies[0])
        while here is None and not told and time.monotonic() - began < VERDICT:
            alone = os.getppid() != parent  # the check is over: one last look
            here = _verdict(verdict, copies[0])
            if alone:
                break
            time.sleep(1.0)
        word = compared(got, here)
        if here is not None:
            def learn(state: dict) -> None:
                count_trust(state, word)
                if here["green"]:
                    state["here_total"] = here["total"]
            link.change_state(folder, machine["id"], learn)
        link.add_row(folder, machine=machine["id"], kind="merges", card=card,
                     commit=commit, seconds=got["seconds"],
                     result="passed" if got["green"] else "failed",
                     passed=got["passed"], skipped=got["skipped"], compared=word)
    except (Nothing, Told) as end:
        print("no comparison: %s" % (end or "stopped"))
    finally:
        for copy in copies:
            copy.close()
        try:
            verdict.unlink()
        except OSError:
            pass
    return 0


# --- the daemon's three: check, prepare, trial --------------------------------------------------


def tell(**line) -> None:
    print(json.dumps(line), flush=True)


def _machine(folder: Path, machine_id: str) -> dict:
    for machine in link.read_list(folder):
        if machine["id"] == machine_id:
            return machine
    raise Nothing("off")


#: id, the word in `facts`, what `ok` and what `bad` read, the fix.
LOOKS = (
    ("screen", "screen", "Signed in on the screen", "Not signed in on the screen",
     "Sign in to that login on the other Mac's screen, and leave it signed in."),
    ("xcode", "xcode", "Xcode", "No Xcode",
     "Install Xcode there and open it once."),
    ("python", "python", "Python", "No Python 3.11 or newer",
     "Install Python 3.12 there, for example with Homebrew."),
    ("node", "node", "Node", "No Node", "Install Node there, for example with Homebrew."),
    ("ruby", "ruby", "Ruby", "No Ruby", "Install Ruby there, for example with Homebrew."))
SLEEP_LINE = "sudo pmset -a disablesleep 1"
NETWORK = ("Is it on and awake? If so, open System Settings, Privacy & Security, "
           "Local Network on this Mac, and switch Dark Army on there.")


def swift_looks(facts: dict, here: tuple) -> list:
    """What the Mac app's and the iPhone's tests need there, never in the way of
    the Python ones: `(id, fine, good words, words for not, fix, line to paste)`.
    `here` is this Mac's Xcode version, its build and its newest iOS."""
    version, build, runtime = here
    said = facts.get("xcode_version")
    said = said if isinstance(said, str) and re.match(r"^[0-9.]{1,12}$", said) else "?"
    ios = runtime.rsplit("iOS-", 1)[-1].replace("-", ".")
    phones = facts.get("iphones")
    return [
        ("xcode_same", bool(build) and facts.get("xcode_build") == build,
         "The same Xcode as here, %s" % version,
         "Xcode %s there, %s here" % (said, version or "?"),
         "The Mac app's and the iPhone's tests go there with the same Xcode only.", ""),
        ("metal", facts.get("metal") is True, "Metal Toolchain", "No Metal Toolchain",
         "The Mac app's and the iPhone's tests need it. In Xcode there: Settings, "
         "Components, Metal Toolchain. Or paste this line in Terminal there.",
         "xcodebuild -downloadComponent MetalToolchain"),
        ("simulator", bool(runtime) and isinstance(phones, list) and runtime in phones,
         "iPhone simulator, iOS %s" % ios, "No iPhone simulator with iOS %s" % (ios or "?"),
         "The iPhone's tests need it. In Xcode there: Settings, Components.", "")]


def looks(facts: "dict | None", why: str = "", here: tuple = ("", "", "")) -> list:
    """The marks of the set-up sheet from what the machine said about itself."""
    def mark(key: str, state: str, words: str, fix: str = "", copy: str = "") -> dict:
        return {"id": key, "state": state, "words": words, "fix": fix, "copy": copy}
    if facts is None:
        trusted = why != "untrusted"
        out = [mark("reachable", "bad", "Does not answer", NETWORK) if trusted
               else mark("reachable", "ok", "Reachable"),
               mark("trusted", "waiting", "Trusted") if trusted
               else mark("trusted", "bad", "It does not let this Mac in",
                         "Paste the line from step 2 in Terminal there, signed in to "
                         "the login for tests.")]
        return out + [mark(key, "waiting", words) for key, words in (
            ("login", "Separate login"), *((l[0], l[2]) for l in LOOKS),
            ("disk", "Room on the disk"), ("sleep", "Stays awake"),
            ("battery", "Battery"))]
    out = [mark("reachable", "ok", "Reachable"), mark("trusted", "ok", "Trusted"),
           mark("login", "warn", "This login is an administrator",
                "A separate, ordinary login for tests is safer.")
           if facts.get("admin") is not False else mark("login", "ok", "Separate login")]
    for key, word, good, bad, fix in LOOKS:
        out.append(mark(key, "ok", good) if facts.get(word) is True
                   else mark(key, "bad", bad, fix))
    out += [mark(key, "ok", good) if fine else mark(key, "warn", bad, fix, copy)
            for key, fine, good, bad, fix, copy in swift_looks(facts, here)]
    room = facts.get("disk_gb")
    out.append(mark("disk", "ok", "Room on the disk")
               if type(room) is int and room >= 20 else
               mark("disk", "bad", "Too little room on the disk", "It needs 20 GB free."))
    out.append(mark("sleep", "ok", "Stays awake") if facts.get("stays_awake") is True else
               mark("sleep", "warn", "Stays awake on its charger only"
                    if facts.get("awake") is True else "May fall asleep",
                    "Off its charger with the lid closed it sleeps, and gets no tests. "
                    "Paste this line in Terminal there, signed in as an administrator. "
                    "A closed Mac must then lie open to the air.", SLEEP_LINE))
    level = facts.get("battery")
    known = type(level) is int and 0 <= level <= 100
    if known and level < link.BATTERY_LEAST:
        out.append(mark("battery", "warn", "Battery at %d %%" % level,
                        "Tests go there again from %d %%." % link.BATTERY_LEAST))
    elif known:
        out.append(mark("battery", "ok", "Battery at %d %%" % level))
    else:
        out.append(mark("battery", "ok", "On charger") if facts.get("charging") is True else
                   mark("battery", "warn", "Not on its charger", "It does not say how full "
                        "its battery is, so tests go there only while it charges."))
    return out


def check(folder: Path, machine_id: str) -> int:
    try:
        talk = Talk(_machine(folder, machine_id), folder, {"do": "check"})
        try:
            facts = talk.first(wait=ASK_XCODE).get("facts")
        finally:
            talk.close()
        facts = facts if isinstance(facts, dict) else {}
        found = looks(facts, "", (*_xcode_here(), _runtime_here()))
    except Nothing as nothing:
        facts, found = {}, looks(None, str(nothing))
    tell(checks=found, ok=all(c["state"] in ("ok", "warn") for c in found),
         **{k: facts[k] for k in ("cores", "memory_gb") if type(facts.get(k)) is int})
    return 0


def _main_commit(root: Path) -> str:
    try:
        return _git("-C", str(root), "rev-parse", "--verify", "-q", "main^{commit}")
    except Nothing:
        return _git("-C", str(root), "rev-parse", "HEAD")


FAILED = {"tools": "The test tools could not be put in place. Is that Mac on the internet?",
          "disk": "It needs 20 GB free on its disk.",
          "off": "That Mac is not on the list any more."}


def _failed(why: str) -> int:
    words = FAILED.get(why) or "Not finished: %s." % WORDS.get(why, "something went wrong")
    tell(ok=False, why=why, words=words)
    return 1


def prepare(folder: Path, lock: Path, machine_id: str, told: list) -> int:
    copy, held = None, []
    try:
        machine = _machine(folder, machine_id)
        held = link.take_all(lock, machine_id)  # no run may lose its test tools
        if not held:
            raise Nothing("busy")
        tell(percent=0, words="Copying the project")
        copy = Copy(ROOT).take(_main_commit(ROOT))
        path = copy.bundle("")
        talk = Talk(machine, folder, {"do": "prepare"})
        try:
            if talk.first(told).get("ready") is not True:
                raise Nothing("unclear")
            talk.send((json.dumps({"bundle": path.stat().st_size}) + "\n").encode())
            talk.send(path)
            began, wait = time.monotonic(), SEND
            while True:
                line = talk.hear(wait, told)
                wait = SILENT
                if line.get("done") is True:
                    break
                if time.monotonic() - began > PREPARE_MOST:
                    raise Nothing("lost")
                percent = line.get("percent")
                tell(percent=percent if type(percent) is int else None,
                     words="Putting the test tools in place")
        finally:
            talk.close()
        digest, stamp = line.get("digest"), copy.stamp()
        if not re.match(r"^[0-9a-f]{64}$", str(digest)) or line.get("stamp") != stamp:
            raise Nothing("unclear")

        def ready(state: dict) -> None:
            state.update(venv_digest=digest, venv_stamp=stamp, rest_until=0.0, rest_why="")
        link.change_state(folder, machine_id, ready)
        tell(ok=True, words="Prepared")
        return 0
    except Told:
        return _failed("lost")
    except Nothing as nothing:
        return _failed(str(nothing))
    finally:
        for fd in held:
            os.close(fd)
        if copy is not None:
            copy.close()


def failed_words(got: dict, commit: str, path: Path) -> str:
    """Which tests failed there: every name in a private file beside the
    machine's key, the first three in the words the window shows. Those hold
    letters, digits and `_` only: a parameter is the other Mac's own text."""
    names, short = got["names"], []
    for name in names:
        found = re.match(r"^(?:tests/|[A-Za-z_]\w*\.(?=\w+/))"
                         r"([A-Za-z0-9_/]+(?:\.py(?:::[A-Za-z0-9_]+)*)?)", name)
        if found and found.group(1)[:120] not in short:
            short.append(found.group(1)[:120])
    if not short:
        return ""
    words = " First: %s." % ", ".join(short[:3])
    more = got["failed"] - len(names)
    lines = ["%d tests failed there, commit %s" % (got["failed"], commit), *names]
    if more > 0:
        lines.append("and %d more that were not named" % more)
    try:
        link.write_private(path, "\n".join(lines) + "\n")
    except OSError:
        return words
    shown = str(path).replace(os.path.expanduser("~") + os.sep, "~/", 1)
    return words + " %s: %s" % ("The first %d names" % len(names) if more > 0
                                else "All names", shown)


def trial(folder: Path, lock: Path, machine_id: str, told: list, suite: str = "host") -> int:
    """One whole run of `main` there. Passed, it proves its own kind, or the
    kinds a host run stands for."""
    copy, held, began = None, [], time.time()
    kind = suite if suite in link.SWIFT_KINDS else "cards"
    row = {"machine": machine_id, "kind": kind, "trial": True}
    try:
        machine = _machine(folder, machine_id)
        copy = Copy(ROOT).take(_main_commit(ROOT))
        swift = _swift_head({"kind": kind, "only": []}) \
            if kind in link.SWIFT_KINDS else None
        slot = {"v": 1, "pid": os.getpid(), "machine": machine_id, "kind": kind,
                "card": "", "label": "trial", "since": round(began, 1), "percent": None,
                "commit": copy.commit, "compare": False, "trial": True}
        held = _places(lock, machine, slot)
        if not held:
            raise Nothing("busy")
        row["commit"] = copy.commit

        def heard(percent) -> None:
            if percent != slot["percent"]:
                slot["percent"] = percent
                link.write_slot(held[0], slot)
                tell(percent=percent, words="Testing")
        tell(percent=0, words="Sending the project")
        names = link.key_folder(folder, machine_id) / FAILED_NAME
        with contextlib.suppress(OSError):
            names.unlink()  # it told of the trial before
        got = test_there(machine, link.read_state(folder).get(machine_id)
                         or link.state_of({}, machine_id), folder, copy, [],
                         swift is None, lambda name: True, heard, told, swift)
        row.update(seconds=got["seconds"], passed=got["passed"], skipped=got["skipped"],
                   result="passed" if got["green"] else "failed")
        if got["green"]:
            def proved(state: dict) -> None:
                state["proved"] = sorted({*state["proved"], *(
                    [kind] if swift else link.HOST_KINDS)})
                link.add_time(state, kind, got["seconds"])
                state.update(rest_until=0.0, rest_why="")
                state["swift_rest"].pop(kind, None)
            link.change_state(folder, machine_id, proved)
        link.add_row(folder, **row)
        spent = "%d min %d s" % divmod(got["seconds"], 60)
        tell(ok=got["green"], seconds=got["seconds"],
             words="One whole run: passed, %s" % spent if got["green"] else
             "One whole run: %d tests failed there, %s.%s" % (
                 got["failed"], spent, failed_words(got, copy.commit, names)))
        return 0 if got["green"] else 1
    except Told:
        return _failed("lost")
    except Nothing as nothing:
        if nothing.started:
            link.add_row(folder, seconds=int(time.time() - began),
                         why_here=str(nothing), **row)
        return _failed(str(nothing))
    finally:
        _free(held)
        if copy is not None:
            copy.close()


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["project"]:  # its names follow `--`
        return projects().main(_load("dark_army_suite_lock",
                                     Path(__file__).with_name("suite_lock.py")), argv[1:])
    parser = argparse.ArgumentParser(prog="other_mac.py", description=__doc__.split("\n")[0])
    parser.add_argument("do", choices=("check", "prepare", "trial", "follow",
                                       "project-look", "project-off"))
    parser.add_argument("--id", default="")
    parser.add_argument("--kind", choices=("host", *link.SWIFT_KINDS, "project"),
                        default="host")
    parser.add_argument("--commit", default="")
    parser.add_argument("--root", type=Path)
    parser.add_argument("--verdict", type=Path)
    args = parser.parse_args(argv)
    tool = _load("dark_army_suite_lock", Path(__file__).with_name("suite_lock.py"))
    lock, told = tool.lock_path(), []
    if args.do == "follow":
        if not re.match(r"^[0-9a-f]{40}$", args.commit) or not args.root or not args.verdict:
            parser.error("follow needs --commit, --root and --verdict")
        return follow(tool, lock, args.commit, args.root, args.verdict)
    for name in tool.LEAVE_SIGNALS:
        signal.signal(getattr(signal, name), lambda *_: told.append(1))
    if args.do == "check":
        return check(lock.parent, args.id)
    if args.do == "prepare":
        return prepare(lock.parent, lock, args.id, told)
    if args.do == "project-off":
        return projects().off(lock.parent)
    if args.do == "project-look" or args.kind == "project":
        if not args.root:
            parser.error("a project needs --root")
        if args.do == "project-look":
            return projects().look(lock.parent, args.id, args.root)
        return projects().trial(tool, lock.parent, lock, args.id, args.root, told)
    return trial(lock.parent, lock, args.id, told, args.kind)


if __name__ == "__main__":
    sys.exit(main())
