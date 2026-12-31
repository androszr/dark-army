#!/usr/bin/env python3
"""The checks a landing runs, on the merge commit itself.

Dark Army's merge check (`project_scripts.LANDING_TEXT`) runs this in the
card's folder, detached at the merge commit, before the main line moves
(`docs/card-worktrees.md`, *The checks*):

- the whole host suite, always, but for the tests of our own test tools that
  nothing in the change wakes (`host/tests/tooling_tier.py`);
- the Mac app's suite when the card changed `panel/` or `ios/`, the phone's
  when it changed `ios/`: the merge commit against the main line it lands on
  (`HEAD^1`). The review runs only the affected tests, so this is the whole
  run at merge. A `HEAD` that is not a merge runs all three.

A fast track (`DARK_ARMY_CHECK_SCOPE=fast`, `docs/fast-track.md`) checks one
single-parent commit against `HEAD^` instead: `ruff check .`, the host tests
`tools/touched_tests.py` picks for it (the whole suite when the picker says
`full`), the Mac app's whole suite when `panel/` or `ios/` changed and the
phone's when `ios/` did. Any other value of the variable runs everything.

Before any suite, in every scope, the test budget is checked on the commit
(`tools/suite_budget.py landing --base HEAD^1`, `docs/test-budget.md`), and a
green Swift suite's times are checked after it. Both run the main line's own
copy of that tool, so no change is judged by a rule it wrote.

It says which check is running in the words `merges.CheckProgress` reads.
The phone's suite also takes its simulator's own lock, once it has its turn
(`docs/machine-load.md`, *One simulator at a time*).

The nightly and release run (`DARK_ARMY_CHECK_SCOPE=full`,
`tools/full_run.py`, `docs/maintenance-runs.md`) runs all three suites whole on
whatever `HEAD` is: nothing asleep or carried, no test budget, at the back of
the queue, with a second try of its own (`second_try`). It writes what each
suite came to into `DARK_ARMY_FULL_RESULT`.

Every suite stands at the front of the queue (`--front`), and waiting is
timed apart from testing: `WAIT_SECONDS` of the one and `TEST_SECONDS` of the
other for the whole check. Tests still running at the testing limit are red.

A failing test is run again only when the Mac was overloaded (`second_chance`):
at most `RERUN_MOST` of them, none whose own file or subject the card changed,
each three times alone, and all green. It is said in the output and written
down (`docs/machine-load.md`, *A test that failed on an overloaded Mac*).
A suite that passed whole on an earlier merge commit of the same branch is not
run whole again for a small change since (`carried`): an app the change does not
touch is left out, and the host runs what `tools/touched_tests.py` picks beside
the tests that were red. Any doubt runs the whole suite.

While a whole host run goes, another Mac of the person's may test the same
commit (`shadow`, `docs/testing-machines.md`). This Mac alone decides, and
never waits for it.

A merge train (`DARK_ARMY_LANDS_ON`, the main line's tip under several merge
commits) is checked whole, once, and judged against that tip. When it is red,
`blame` says which card's commit is at fault.
Exit 0 is green; 75 means nothing was proved
(the test queue gave up or ended a stuck run, or another run held the
simulator) and only those locks can cause it; anything else is red, and red
wins over a 75.

Stdlib only and Python 3.9-compatible: it runs under whatever `python3` the
app's shell has.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from math import ceil
from pathlib import Path

import suite_lock  # beside this file, so the merge commit's own copy

EXIT_RED = 1
#: `tools/suite_lock.py`'s two "nothing was proved" codes; both leave as 75.
EXIT_TIMEOUT = 75
EXIT_STUCK = 76
#: The whole check's two budgets, all suites together: time in the queue, and
#: time on a turn.
WAIT_SECONDS = 3000
TEST_SECONDS = 2400
#: The two budgets of a full run, which waits at the back of the queue.
FULL_WAIT_SECONDS = 4 * 3600
FULL_TEST_SECONDS = 5400
#: A test red by chance this often in a week is named for a card by a full run.
FULL_CARD_AT = 2
ALL_GATES = ("host_tests", "panel_tests", "phone_tests")
#: A run is on an overloaded Mac past this many waiting programs per core.
OVERLOAD_PER_CORE = 2.0
LOAD_EVERY = 5.0
#: More failures than this are a fault, never the load.
RERUN_MOST = 5
RERUN_TIMES = 3
#: How long one round of a few host tests, run again outside the queue, may take.
RERUN_SECONDS = 600
#: Tests whose verdict is a stopwatch's: red on a slow Mac with nothing broken.
#: A red here is said and noted on the card, and never stops a merge. Each name
#: is one test, with what was seen. Never a test of access, secrets, lost data
#: or a destructive press, and never more than `TIMING_MOST`
#: (`test_guard_tier.py`): one more in means one repaired and out. Empty since
#: 30 Dec 2026: the four that were on it were repaired or taken out.
TIMING_MOST = 8
TIMING: dict = {}
#: One line per test that passed only when run again, beside the test queue's
#: record; so many in a week and the test needs a card of its own.
RERUN_NAME = "overload-reruns.jsonl"
RERUN_WEEK = 7 * 86400.0
RERUN_CARD_AT = 3
RERUN_KEEP = 500
#: One line per suite that stopped a merge, with the failed tests and whether
#: each is the card's own (`tools/flaky_list.py`), beside the test queue's record.
STOPS_NAME = "merge-stops.jsonl"
#: Which merge commits a suite ran whole on, beside the test queue's record. A
#: later check of the same branch may build on one this long, over at most so
#: many changed files.
CARRY_NAME = "landing-passes.json"
CARRY_SECONDS = 86400.0
CARRY_FILES = 25
CARRY_KEEP = 200
#: Red tests a repair may be checked by name; more than this runs it all.
CARRY_RED = 20
#: A change to these decides what a check proves, so nothing is carried over.
_CARRY_NEVER = ("tools/", ".claude/skills/buildidea/", "host/requirements",
                "host/pyproject", "host/tests/conftest.py", "host/tests/guard_tier.py",
                "host/tests/tooling_tier.py",
                "host/tests/slow_tier.py")
#: How many failed tests a red train is searched with.
BLAME_MOST = 8
#: Files that no test's subject is.
_NOT_CODE = (".md", ".json", ".txt", ".jsonl", ".png", ".html")
_ID = re.compile(r"^[A-Za-z0-9_./-]+$")
_TIMED = re.compile(r"Test [Cc]ase '.*seconds\)|^panel (?:time|class): ")
#: The wait under an app that has not said it allows both (it kills the whole
#: check at 1,800 s).
OLD_DAEMON_WAIT_SECONDS = 900
#: What the queue prints when a turn begins, and when a wait ended without one.
_TURN_LINE = b"suite lock: acquired"
_NO_TURN_LINES = (b"suite lock: gave up", b"suite lock: left the line")
#: The lines the queue, or the simulator's watch, prints when it, and not the
#: tests, ended a run. An exit
#: code alone is not proof: `xcodebuild` has a 75 of its own.
_QUEUE_LINES = {
    EXIT_TIMEOUT: (b"suite lock: gave up", b"suite lock: left the line",
                   b"SIMULATOR LOOPING"),
    EXIT_STUCK: (b"suite lock: this run proved nothing",),
}
#: What `lockf` says when another run kept the simulator the whole wait.
_SIMULATOR_BUSY = re.compile(rb"^lockf: .*simulator-.*: already locked\s*$")
#: Where `node`, `git` and friends live when the app's PATH is launchd's.
_TOOL_DIRS = ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin")


def environment(env) -> dict:
    """The checks' environment: the merge script's own `DARK_ARMY_*` names
    and the daemon's two git settings taken out (the suite runs as it does in
    a shell), a usable `PATH` and a UTF-8 locale."""
    out = {k: v for k, v in env.items()
           if k not in ("DARK_ARMY_ROOT", "DARK_ARMY_WORKTREE",
                        "DARK_ARMY_CARD_ID", "DARK_ARMY_BRANCH",
                        "DARK_ARMY_CHECK_SECONDS", "DARK_ARMY_LANDS_ON",
                        "DARK_ARMY_BUDGET_BASE",
                        "GIT_OPTIONAL_LOCKS", "GIT_TERMINAL_PROMPT")}
    path = [p for p in out.get("PATH", "").split(os.pathsep) if p]
    out["PATH"] = os.pathsep.join(
        path + [d for d in _TOOL_DIRS if d not in path])
    if not (out.get("LANG") or out.get("LC_ALL")):
        out["LANG"] = "en_US.UTF-8"
    return out


def lands_on(env) -> str:
    """The commit this landing is judged against: a train's main line tip,
    else the one merge commit's first parent."""
    told = str(env.get("DARK_ARMY_LANDS_ON") or "")
    return told if re.match(r"^[0-9a-f]{40,64}$", told) else "HEAD^1"


def differs(root: Path, *paths: str, base: str = "HEAD^1") -> bool:
    """Whether the merge changes these folders on the main line. True on any
    doubt, a `HEAD` that is not a merge included."""
    def git(*args):
        return subprocess.run(["git", "-C", str(root), *args],
                              stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=120).returncode
    try:
        if git("rev-parse", "-q", "--verify", "HEAD^2") != 0:
            return True
        return git("diff", "--quiet", base, "HEAD", "--", *paths) != 0
    except (OSError, subprocess.SubprocessError):
        return True


def gates(root: Path, base: str = "HEAD^1") -> list:
    keys = ["host_tests"]
    if differs(root, "panel", "ios", base=base):
        keys.append("panel_tests")
    if differs(root, "ios", base=base):
        keys.append("phone_tests")
    return keys


def changed_from_parent(root: Path, *paths: str) -> bool:
    """Whether this commit changes these folders against `HEAD^`. True on any
    doubt."""
    try:
        return subprocess.run(
            ["git", "-C", str(root), "diff", "--quiet", "HEAD^", "HEAD", "--",
             *paths], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=120).returncode != 0
    except (OSError, subprocess.SubprocessError):
        return True


def fast_gates(root: Path) -> list:
    keys = ["ruff", "host_tests"]
    if changed_from_parent(root, "panel", "ios"):
        keys.append("panel_tests")
    if changed_from_parent(root, "ios"):
        keys.append("phone_tests")
    return keys


def touched_args(root: Path) -> list:
    """The pytest arguments for this commit: what the picker names against
    `HEAD^`, the whole suite on eight workers when it cannot."""
    whole = ["-q", "-n", "8", "-p", "no:cacheprovider"]
    scratch = tempfile.mkdtemp(prefix="dark-army-fast-check-")
    try:
        parent = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--verify", "HEAD^"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=120).stdout
        # Imported here: an ordinary landing does not depend on the picker.
        import touched_tests

        Path(scratch, "pre-ship-head.txt").write_bytes(parent)
        first, why, command = touched_tests.pick(root, Path(scratch))
        print("\n".join(["merge check: " + first] + why))
        words = shlex.split(command)
        if first.startswith("TOUCHED: full") or len(words) < 2:
            return whole
        return words[1:]
    except (OSError, ValueError, subprocess.SubprocessError):
        return whole
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def asleep_env(root: Path, env: dict, base: str) -> dict:
    """`env` for a whole run of the host's tests on a merge commit that lands on
    `base`. The tests of the test tools sleep while nothing they read changed;
    any doubt, a `HEAD` that is no merge included, runs them all."""
    try:
        import touched_tests

        _git_out(root, "rev-parse", "-q", "--verify", "HEAD^2")
        names = touched_tests.asleep(root, _git_out(
            root, "rev-parse", "--verify", base + "^{commit}"))
    except Exception:
        return env
    if not names:
        return env
    print("merge check: %d test file(s) of the test tools left out, nothing they "
          "read changed" % len(names), flush=True)
    return dict(env, DARK_ARMY_TOOLING_ASLEEP=" ".join(names))


def _git_out(root: Path, *args: str) -> str:
    """Git's answer, or an error for the caller's one `except`."""
    done = subprocess.run(["git", "-C", str(root), *args], check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          timeout=120)
    return done.stdout.decode("utf-8", "surrogateescape").strip()


def _carry_rows() -> list:
    """The whole runs on record, oldest first; `[]` when unreadable."""
    try:
        rows = json.loads((suite_lock.lock_path().parent / CARRY_NAME)
                          .read_text(encoding="utf-8"))["rows"]
        now = time.time()
        return [row for row in rows if isinstance(row, dict)
                and isinstance(row.get("commit"), str)
                and re.match(r"^[0-9a-f]{40,64}$", row["commit"])
                and isinstance(row.get("branch"), str)
                and isinstance(row.get("red"), list)
                and all(isinstance(n, str) for n in row["red"])
                and 0 <= now - float(row["at"]) <= CARRY_SECONDS]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def note_whole(root: Path, key: str, branch: str, red: "list | None") -> None:
    """This merge commit of `branch` ran `key` whole, and only `red` failed.
    With None, what failed is not known, and no earlier run of the branch may
    speak for the suite any more. Never the reason a check fails."""
    if not branch:
        return
    try:
        commit = _git_out(root, "rev-parse", "--verify", "HEAD")
        _git_out(root, "rev-parse", "--verify", "HEAD^2")
        rows = [r for r in _carry_rows()
                if (r["branch"], r.get("suite")) != (branch, key)]
        if red is not None:
            rows.append({"commit": commit, "suite": key, "branch": branch,
                         "red": list(red), "at": time.time()})
        path = suite_lock.lock_path().parent / CARRY_NAME
        spare = path.with_name("%s.%d.tmp" % (CARRY_NAME, os.getpid()))
        out = os.open(str(spare), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(out, "w", encoding="utf-8") as handle:
            json.dump({"version": 1, "rows": rows[-CARRY_KEEP:]}, handle)
        os.replace(str(spare), str(path))
    except (OSError, ValueError, subprocess.SubprocessError):
        pass


def carried(root: Path, key: str, branch: str) -> "list | None":
    """What is left to run of a suite that ran whole on an earlier merge commit
    of this branch: `[]` nothing, pytest arguments, or None for all of it. Only
    a whole run is built on, never a carried one, so doubts do not add up."""
    if not branch:
        return None
    try:
        parents = [_git_out(root, "rev-parse", "--verify", one)
                   for one in ("HEAD^1", "HEAD^2")]
        for row in reversed(_carry_rows()):
            if (row["branch"], row.get("suite")) != (branch, key):
                continue
            before = row["commit"]
            try:
                # The same branch, further on, over the same main line.
                for parent, now in zip(("^1", "^2"), parents):
                    _git_out(root, "merge-base", "--is-ancestor", before + parent, now)
            except subprocess.CalledProcessError:
                continue
            try:
                # Landed already: this is new work under an old name.
                _git_out(root, "merge-base", "--is-ancestor", before + "^2",
                         parents[0])
                return None
            except subprocess.CalledProcessError:
                pass
            return _left_since(root, key, before, row["red"])
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def _left_since(root: Path, key: str, before: str, red: list) -> "list | None":
    changed = [p for p in _git_out(root, "diff", "--name-only", "--no-renames",
                                   "-z", before, "HEAD").split("\0") if p]
    if len(changed) > CARRY_FILES or any(
            p.startswith(_CARRY_NEVER) for p in changed):
        return None
    if key != "host_tests":
        apps = ("panel/", "ios/") if key == "panel_tests" else ("ios/",)
        return None if red or any(p.startswith(apps) for p in changed) else []
    if not changed and not red:
        return []
    scratch = tempfile.mkdtemp(prefix="dark-army-landing-carry-")
    try:
        import touched_tests

        Path(scratch, "pre-ship-head.txt").write_text(before + "\n", encoding="utf-8")
        first, why, command = touched_tests.pick(root, Path(scratch))
        words = shlex.split(command)
        # The picker's "unsure" leans on a whole run later; there is none here.
        if first.startswith("TOUCHED: full") or len(words) < 2 \
                or any(line.startswith("unsure:") for line in why):
            return None
        # A red test that is gone, or renamed, cannot be run by name.
        if any(not (root / "host" / n.split("::", 1)[0]).is_file() for n in red):
            return None
        return words[1:] + red
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def venv_of(root: Path, main_root: str) -> "Path | None":
    """The host's venv: the folder's own, else the main checkout's."""
    for base in (str(root), main_root):
        if base and os.access(os.path.join(base, "host/.venv/bin/pytest"),
                              os.X_OK):
            return Path(base) / "host/.venv"
    return None


def wait_budget(env) -> int:
    """How long the whole check may wait in the queue: the long wait only
    where `DARK_ARMY_CHECK_SECONDS` says the app's own limit holds both."""
    try:
        told = float(env.get("DARK_ARMY_CHECK_SECONDS", ""))
    except ValueError:
        return OLD_DAEMON_WAIT_SECONDS
    return WAIT_SECONDS if told >= WAIT_SECONDS + TEST_SECONDS \
        else OLD_DAEMON_WAIT_SECONDS


def queued(root: Path, label: str, command: list,
           left: "tuple[float, float]", front: bool = True) -> list:
    """`command` at the front of the test queue, at normal priority: a merge
    check is what the other runs step back for. `left` is the check's
    `(waiting, testing)` seconds still to spend. A full run is not `front`."""
    waiting, testing = left
    limit = min(suite_lock.run_limit_for(command), testing)
    argv = [sys.executable, str(root / "tools/suite_lock.py"),
            *(["--front"] if front else []),
            "--timeout", str(max(1, ceil(waiting))),
            "--run-limit", str(max(1, ceil(limit)))]
    if label:
        argv += ["--label", label]
    argv += ["--", *command]
    return argv


def on_simulator(root: Path, command: list) -> list:
    """`command` under the lock of the simulator it names. It goes inside the
    test queue, so a run still in line holds no iPhone."""
    gate = root / ".claude/skills/buildidea/gate.sh"
    return ["/bin/bash", str(gate), "simulator", "--", *command] \
        if gate.is_file() else command


class Proof:
    """What a run left to judge a failure by: the busiest minute of the Mac
    while it tested, and the lines that name what failed."""

    KEPT = re.compile(r"^(FAILED |ERROR |panel tests: |test budget: red|"
                      r"test budget: \w+ is over: |"
                      r"merge check: at fault: |=* ?\d+ (failed|passed|error))")

    def __init__(self) -> None:
        self.load = 0.0
        self.lines: list = []
        #: The lines that time a Swift test (`suite_budget.TIME_LINE`).
        self.times: list = []
        self.phone: "list | None" = None

    def hear(self, line: bytes) -> None:
        text = line.decode("utf-8", "replace").rstrip()
        if self.KEPT.match(text):
            self.lines.append(text)
        if _TIMED.search(text):
            self.times.append(text)

    def watch(self, over: threading.Event) -> None:
        while True:
            try:
                self.load = max(self.load, os.getloadavg()[0])
            except OSError:
                return
            if over.wait(LOAD_EVERY):
                return

    def overloaded(self) -> bool:
        return self.load >= OVERLOAD_PER_CORE * (os.cpu_count() or 1)


def failed_tests(key: str, proof: Proof) -> "list | None":
    """The names of every test that failed, or None when they cannot all be
    named (a crash, a build error, a cut output)."""
    if key == "host_tests":
        if "test budget: red" in proof.lines:
            return None
        names = [line.split(" ", 1)[1].split(" - ", 1)[0] for line in proof.lines
                 if line.startswith(("FAILED ", "ERROR ")) and "::" in line]
        end = next((line for line in reversed(proof.lines)
                    if re.match(r"^=* ?\d+ ", line)), "")
        count = sum(int(n) for n in re.findall(r"(\d+) (?:failed|errors?)\b", end))
    elif key == "panel_tests":
        said = [line[len("panel tests: "):] for line in proof.lines
                if line.startswith("panel tests: ")]
        if any(s.startswith(("no result:", "not in the list:", "ran ",
                             "no such", "no built")) for s in said):
            return None
        names = [s[len("failed: "):] for s in said if s.startswith("failed: ")]
        count = len(names)
    else:
        names = proof.phone or []
        count = len(names)
    names = list(dict.fromkeys(names))
    return names if names and len(names) == count else None


def card_changes(root: Path, base: str = "HEAD^1") -> "list | None":
    """What the merge brings to the main line, or None when git cannot say."""
    try:
        if subprocess.run(["git", "-C", str(root), "rev-parse", "-q", "--verify",
                           "HEAD^2"], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, timeout=120).returncode:
            return None
        done = subprocess.run(
            ["git", "-C", str(root), "diff", "--name-only", "-z", base, "HEAD"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode:
        return None
    return [p for p in done.stdout.decode("utf-8", "replace").split("\0") if p]


def test_file(key: str, root: Path, name: str) -> "Path | None":
    """The file a failed test is written in."""
    if key == "host_tests":
        path = root / "host" / name.split("::", 1)[0]
        return path if path.is_file() else None
    kind = name.split("/", 1)[0].rsplit(".", 1)[-1]
    if key == "phone_tests":
        kind = name.split("/")[1] if name.count("/") >= 2 else kind
    base = root / ("panel/Tests" if key == "panel_tests" else "ios")
    said = re.compile(r"\bclass\s+%s\b" % re.escape(kind))
    for path in sorted(base.rglob("*.swift")):
        if kind in path.stem or path.stem in kind:
            if said.search(path.read_text(encoding="utf-8", errors="replace")):
                return path
    for path in sorted(base.rglob("*.swift")):
        if said.search(path.read_text(encoding="utf-8", errors="replace")):
            return path
    return None


def the_cards_own(root: Path, changed: list, path: Path) -> str:
    """The changed file that makes this failure the card's own, or `""`: the
    test's file itself, or a source file the test names."""
    try:
        rel = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return "its own file"
    if rel in changed:
        return rel
    words = set(re.findall(r"[A-Za-z0-9_]+", text))
    for one in changed:
        if one.endswith(_NOT_CODE) or one.startswith(("docs/", "plans/")):
            continue
        stem = Path(one).name.split(".", 1)[0]
        if stem and stem != "__init__" and stem in words:
            return one
    return ""


def second_chance(key: str, root: Path, proof: "Proof | None", again,
                  base: str = "HEAD^1") -> bool:
    """Whether a red run is green after all: the Mac was overloaded, a few
    tests failed, none of them the card's own, and each passes three times
    alone. `again(names)` runs them once and answers whether all passed. One
    line says why not, except on a Mac that was not overloaded. A test on
    `TIMING` is told and left out of the verdict before any of that."""
    if proof is None:
        return False
    names = failed_tests(key, proof)
    timing = [n for n in names or () if n.split("[", 1)[0] in TIMING]
    for name in timing:
        print("merge check: timing test failed, not counted: %s" % name, flush=True)
    if timing:
        names = [n for n in names if n not in timing]
        if not names:
            return True
    if not proof.overloaded():
        return False
    why = ""
    if names is None:
        why = "the failed tests could not all be named"
    elif len(names) > RERUN_MOST:
        why = "%d tests failed, too many to be the load" % len(names)
    else:
        changed = card_changes(root, base)
        if changed is None:
            why = "the card's changes could not be read"
        for name in names if changed is not None else ():
            path = test_file(key, root, name)
            own = the_cards_own(root, changed, path) if path else "its own file"
            if own:
                why = "%s covers what the card changed (%s)" % (name, own)
                break
    if why:
        print("merge check: the Mac was overloaded (load %d), not run again: %s"
              % (proof.load, why), flush=True)
        return False
    print("merge check: the Mac was overloaded (load %d); running %d failed "
          "test(s) again, alone, %d times" % (proof.load, len(names), RERUN_TIMES),
          flush=True)
    for name in names:
        print("merge check: again: %s" % name, flush=True)
    if not again(names):
        print("merge check: failed again", flush=True)
        return False
    weeks = write_down(names, proof.load, root)
    for name in names:
        print("merge check: passed on rerun: %s" % name, flush=True)
        if weeks.get(name, 0) >= RERUN_CARD_AT:
            print("merge check: needs its own card: %s" % name, flush=True)
    return True


def second_try(key: str, proof: "Proof | None", again, flaky: list,
               root: "Path | None" = None) -> bool:
    """A full run's own second try: there is no card to blame and nobody
    waiting, so a few named failures are run again whatever the load, and all
    must pass. What keeps needing it is added to `flaky`."""
    names = failed_tests(key, proof) if proof else None
    if names is None:
        return False
    if len(names) > RERUN_MOST or not again(names):
        return False
    weeks = write_down(names, proof.load, root)
    for name in names:
        print("merge check: passed on rerun: %s" % name, flush=True)
        if weeks.get(name, 0) >= FULL_CARD_AT:
            print("merge check: needs its own card: %s" % name, flush=True)
            flaky.append(name)
    return True


#: The relay doors' own `node --test` suites, part of the host suite's job.
RELAYS = ("relay", "relay-ws")


def relay_tests(root: Path, main_root: str, env: dict, runner) -> "tuple[str, list]":
    """`(status, red)` of the relay doors in a full run. `relay-ws` borrows the
    main checkout's modules for the run; without them or `node` nothing is
    proved."""
    status, red = "green", []
    node = shutil.which("node", path=env.get("PATH"))
    for name in RELAYS:
        folder = root / name
        files = sorted(str(p) for p in (folder / "tests").glob("*.test.mjs"))
        if not files:
            continue
        link = folder / "node_modules"
        borrowed = None
        if (folder / "package.json").is_file() and not link.exists():
            borrowed = Path(main_root or str(root)) / name / "node_modules"
        if node is None or (borrowed is not None and not borrowed.is_dir()):
            print("merge check: %s not run: no node or no node_modules" % name,
                  flush=True)
            status = status if status == "red" else "not_proved"
            continue
        print("merge check: %s node tests" % name, flush=True)
        if borrowed is not None:
            link.symlink_to(borrowed)
        try:
            code = runner(["/usr/bin/perl", "-e",
                           "alarm shift; exec @ARGV or exit 1",
                           str(RERUN_SECONDS), node, "--test", *files],
                          folder, env)[0]
        finally:
            if borrowed is not None:
                link.unlink()
        if code != 0:
            status = "red"
            red.append("%s node tests" % name)
            print("merge check: %s node tests failed (exit %d)" % (name, code),
                  flush=True)
    return status, red


def full_check(root: Path, main_root: str, env, child: dict, runner) -> int:
    """Every suite whole, for the night and a release (`tools/full_run.py`)."""
    result = str(env.get("DARK_ARMY_FULL_RESULT") or "")
    asked = str(env.get("DARK_ARMY_FULL_SUITES") or "").split()
    keys = [k for k in ALL_GATES if not asked or k in asked]
    for name in ("DARK_ARMY_FULL_RESULT", "DARK_ARMY_FULL_SUITES",
                 "DARK_ARMY_TOOLING_ASLEEP"):
        child.pop(name, None)
    try:
        # The host run's own budget look compares the commit with itself.
        child["DARK_ARMY_BUDGET_BASE"] = _git_out(root, "rev-parse", "HEAD")
    except (OSError, subprocess.SubprocessError):
        pass
    suites: dict = {}
    flaky: list = []
    waited = tested = 0.0
    print("merge check: %d gate(s) to check" % len(keys))
    for key in keys:
        print("merge check: %s" % key, flush=True)

        def left() -> tuple:
            return FULL_WAIT_SECONDS - waited, FULL_TEST_SECONDS - tested

        def again(names: list, key=key) -> bool:
            nonlocal waited, tested
            for _ in range(RERUN_TIMES if key == "host_tests" else 1):
                if min(left()) <= 0:
                    return False
                code, _ended, waiting, testing, *_proof = check(
                    key, root, main_root, child, runner, left(),
                    names=names, front=False)
                waited += waiting
                tested += testing
                if code != 0:
                    return False
            return True

        code, ended, waiting, testing, *proof = check(
            key, root, main_root, child, runner, left(), front=False)
        waited += waiting
        tested += testing
        status, red = "green", []
        if code != 0:
            too_long = ended and code == EXIT_STUCK and tested >= FULL_TEST_SECONDS
            if not proof:  # nothing ran: no venv, no iPhone
                status = "not_proved"
            elif ended and not too_long and code in (EXIT_TIMEOUT, EXIT_STUCK):
                status = "not_proved"
            elif ended or not second_try(key, proof[0] if proof else None,
                                         again, flaky, root):
                status = "red"
                red = (failed_tests(key, proof[0]) or []) if not ended else []
                print("merge check: %s failed (exit %d)" % (key, code), flush=True)
        if key == "host_tests":
            relays, broken = relay_tests(root, main_root, child, runner)
            if relays == "red" or (relays != "green" and status == "green"):
                status = relays
            red = red + broken
        suites[key] = {"status": status, "seconds": round(testing), "red": red}
    if result:
        Path(result).write_text(json.dumps({"suites": suites, "flaky": flaky}),
                                encoding="utf-8")
    states = {s["status"] for s in suites.values()}
    return EXIT_RED if "red" in states \
        else EXIT_TIMEOUT if "not_proved" in states else 0


def write_down(names: list, load: float, root: "Path | None" = None) -> dict:
    """Each name noted; how often each has needed this in the last week. Never
    the reason a check fails."""
    now = time.time()
    path = suite_lock.lock_path().parent / RERUN_NAME
    rows: list = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and isinstance(row.get("at"), (int, float)) \
                    and isinstance(row.get("test"), str):
                rows.append(row)
    except OSError:
        pass
    try:  # the tree that ran them, for the flaky list
        commit = _git_out(root, "rev-parse", "HEAD") if root else ""
    except (OSError, subprocess.SubprocessError):
        commit = ""
    rows += [{"v": 1, "at": round(now, 1), "test": n, "load": round(load),
              "commit": commit} for n in names]
    try:
        spare = path.with_name(RERUN_NAME + ".tmp")
        out = os.open(str(spare), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(out, "w", encoding="utf-8") as handle:
            for row in rows[-RERUN_KEEP:]:
                handle.write(json.dumps(row) + "\n")
        os.replace(str(spare), str(path))
    except OSError:
        pass
    return {n: sum(1 for row in rows if row["test"] == n
                   and now - row["at"] <= RERUN_WEEK) for n in names}


def note_stop(key: str, root: Path, proof: "Proof | None", base: str,
              branch: str = "") -> None:
    """The failed tests of a suite that stopped this merge. A name is the
    card's own when its file or subject changed, or when that cannot be said.
    Never the reason a check fails."""
    try:
        names = failed_tests(key, proof) if proof else None
        if not names:
            return
        changed = card_changes(root, base)
        rows = []
        for name in names:
            path = test_file(key, root, name)
            own = changed is None or path is None \
                or bool(the_cards_own(root, changed, path))
            rows.append({"test": name, "own": own})
        record = suite_lock.lock_path().parent / STOPS_NAME
        try:
            kept = record.read_text(encoding="utf-8").splitlines()[-(RERUN_KEEP - 1):]
        except OSError:
            kept = []
        kept.append(json.dumps({
            "v": 1, "at": round(time.time(), 1), "load": round(proof.load),
            "commit": _git_out(root, "rev-parse", "HEAD"), "branch": branch,
            "tests": rows}))
        spare = record.with_name("%s.%d.tmp" % (STOPS_NAME, os.getpid()))
        out = os.open(str(spare), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(out, "w", encoding="utf-8") as handle:
            handle.write("".join(line + "\n" for line in kept))
        os.replace(str(spare), str(record))
    except (OSError, ValueError, subprocess.SubprocessError):
        pass


def phone_failures(build: str) -> "list | None":
    """`Bundle/Class/test` of every failure in the newest result bundle. The
    printed lines of several iPhones run into each other, so they are not
    read. None on any doubt."""
    found = sorted(Path(build).glob("Logs/Test/*.xcresult"),
                   key=lambda p: p.stat().st_mtime)
    if not found:
        return None
    try:
        done = subprocess.run(
            ["xcrun", "xcresulttool", "get", "test-results", "summary",
             "--path", str(found[-1])], stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, timeout=120)
        told = json.loads(done.stdout)
        names = list(dict.fromkeys(
            "%s/%s" % (f["targetName"], f["testIdentifierString"].rstrip("()"))
            for f in told["testFailures"]))
        good = done.returncode == 0 and len(names) == told["failedTests"] \
            and all(n.count("/") == 2 and _ID.match(n) for n in names)
        return names if good else None
    except (OSError, ValueError, KeyError, TypeError, AttributeError,
            subprocess.SubprocessError):
        return None


def run(argv: list, cwd: Path, env: dict) -> "tuple[int, bool, float, float, Proof]":
    """Run one check, its output passed straight on. `(exit, the queue or the
    simulator's lock said it was the one that ended it, seconds waited,
    seconds tested)`. The turn begins at the first `acquired` line; a run
    with none waited the whole time where the queue gave up or was left, and
    tested the whole time otherwise. Last, its `Proof`."""
    proof = Proof()
    over = threading.Event()
    sys.stdout.flush()
    started = time.monotonic()
    try:
        proc = subprocess.Popen(argv, cwd=str(cwd), env=env,
                                stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT)
    except OSError as err:
        print("merge check: could not run %s: %s" % (argv[0], err.strerror))
        return EXIT_RED, False, 0.0, 0.0, proof
    seen: set = set()
    turn: list = []
    no_turn: list = []

    def pass_on() -> None:
        out = sys.stdout.buffer
        for line in iter(proc.stdout.readline, b""):
            if not turn and line.startswith(_TURN_LINE):
                turn.append(time.monotonic())
                threading.Thread(target=proof.watch, args=(over,),
                                 daemon=True).start()
            proof.hear(line)
            if line.startswith(_NO_TURN_LINES):
                no_turn.append(True)
            for code, words in _QUEUE_LINES.items():
                if line.startswith(words):
                    seen.add(code)
            if _SIMULATOR_BUSY.match(line):
                seen.add(EXIT_TIMEOUT)
            out.write(line)
            out.flush()

    reader = threading.Thread(target=pass_on, daemon=True)
    reader.start()
    code = proc.wait()
    ended = time.monotonic()
    over.set()
    # A program the check left behind may hold the pipe open.
    reader.join(timeout=5.0)
    spent = ended - started
    if turn:
        waited = max(0.0, turn[0] - started)
        return code, code in seen, waited, max(0.0, spent - waited), proof
    if no_turn:
        return code, code in seen, spent, 0.0, proof
    return code, code in seen, 0.0, spent, proof


def shadow(root: Path, env: dict) -> "Path | None":
    """Start `tools/other_mac.py follow` for this commit when a machine of the
    person's may test merges, and answer the file it waits for. It has its own
    session and no pipe of ours, everything slow is its own, and no fault of
    it is one of the check."""
    try:
        folder = suite_lock.lock_path().parent
        listed = json.loads((folder / "test-machines.json").read_text(encoding="utf-8"))
        if not any(m.get("on") is True and m["kinds"].get("merges") is True
                   for m in listed["machines"]):
            return None
        commit = _git_out(root, "rev-parse", "--verify", "HEAD")
        home = folder / "test-machines"
        verdict = home / ("verdict-%s-%d.json" % (commit[:12], os.getpid()))
        log = os.open(str(home / "follow.log"),
                      os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            subprocess.Popen(
                [sys.executable, str(root.resolve() / "tools/other_mac.py"), "follow",
                 "--commit", commit, "--root", str(root.resolve()),
                 "--verdict", str(verdict)],
                env=env, cwd="/", stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                start_new_session=True)
        finally:
            os.close(log)
        return verdict
    except Exception:  # no machine is ever a reason
        return None


def leave_verdict(path: "Path | None", root: Path, green: bool,
                  proof: "Proof | None") -> None:
    """What this Mac said of the commit, for the shadow to compare."""
    if path is None or proof is None:
        return
    try:
        end = next(line for line in reversed(proof.lines) if re.match(r"^=* ?\d+ ", line))
        commit, tree = _git_out(root, "rev-parse", "HEAD", "HEAD^{tree}").split()
        spare = path.with_suffix(".tmp")
        counts = {word: int(n) for n, word in re.findall(
            r"(\d+) (passed|failed|error|skipped|xfailed|xpassed)", end)}
        if not green and not counts.keys() & {"failed", "error"}:
            return  # red on the test budget alone, which is judged only here
        # A green with a red in it passed at its second chance.
        spare.write_text(json.dumps({
            "commit": commit, "tree": tree, "green": green,
            "total": sum(counts.values()), "skipped": counts.get("skipped", 0),
            "passed": sum(counts.get(k, 0) for k in ("passed", "failed", "error"))}),
            encoding="utf-8")
        os.replace(str(spare), str(path))
    except Exception:  # no machine is ever a reason
        pass


def iphone(env: dict, root: "Path | None" = None) -> str:
    """The iPhone to test on, `""` with none. The gate helper names it, since
    it leaves out a phone that keeps crashing; its refusal is final. Without
    the helper: an available one, a booted one first."""
    gate = root / ".claude/skills/buildidea/gate.sh" if root else None
    if gate is not None and gate.is_file():
        try:
            picked = subprocess.run(
                ["/bin/bash", str(gate), "simulator-pick"], env=env,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        except (OSError, subprocess.SubprocessError):
            return ""
        if picked.returncode != 0:
            print("merge check: %s" % picked.stderr.decode(errors="replace").strip())
            return ""
        return picked.stdout.decode(errors="replace").strip()
    try:
        done = subprocess.run(
            ["xcrun", "simctl", "list", "devices", "available", "--json"],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=60)
        runtimes = json.loads(done.stdout).get("devices") or {}
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
        return ""
    found = [d for runtime, devices in sorted(runtimes.items(), reverse=True)
             if "iOS" in runtime for d in devices
             if str(d.get("name", "")).startswith("iPhone")]
    found.sort(key=lambda d: d.get("state") != "Booted")
    return str(found[0]["name"]) if found else ""


def check(key: str, root: Path, main_root: str, env: dict,
          runner, left: "tuple[float, float]", fast: bool = False,
          names: "list | None" = None, args: "list | None" = None,
          front: bool = True) -> tuple:
    """One gate: `run`'s answer. With `names`, those tests alone; with `args`,
    the host's tests by those arguments."""
    back = {} if front else {"front": False}
    if key == "ruff":
        venv = venv_of(root, main_root)
        if venv is None or not (venv / "bin/ruff").is_file():
            print("merge check: no ruff in the host's venv")
            return EXIT_RED, False, 0.0, 0.0
        return runner([str(venv / "bin/ruff"), "check", "."], root, env)
    if key == "host_tests":
        venv = venv_of(root, main_root)
        if venv is None:
            print("merge check: no host/.venv here or in the main checkout")
            return EXIT_RED, False, 0.0, 0.0
        if names:  # a few seconds' work: no turn in the queue, a limit of its own
            return runner(["/usr/bin/perl", "-e", "alarm shift; exec @ARGV or exit 1",
                           str(max(1, min(RERUN_SECONDS, ceil(left[1])))),
                           str(venv / "bin/pytest"), "-q", "-p", "no:cacheprovider",
                           *names], root / "host", env)
        args = args if args \
            else touched_args(root) if fast \
            else ["-q", "-n", "8", "-p", "no:cacheprovider"]
        return runner(queued(root, "", [str(venv / "bin/pytest"), *args],
                             left, **back), root / "host", env)
    if key == "panel_tests" and names:
        kinds = list(dict.fromkeys(
            n.split("/", 1)[0].rsplit(".", 1)[-1] for n in names))
        return runner(queued(root, "", [
            "sh", "-c", "for n in %s; do python3 ../tools/panel_tests.py --only "
            '"$@" || exit 1; done' % " ".join(map(str, range(RERUN_TIMES))),
            "sh", *kinds], left, **back),
            root / "panel", env)
    if key == "panel_tests":
        return runner(queued(root, "", [
            "sh", "-c", "swift build --build-tests && python3 ../tools/panel_tests.py"
        ], left, **back), root / "panel", env)
    name = iphone(env, root)
    if not name:
        print("merge check: no iPhone simulator is available")
        return EXIT_RED, False, 0.0, 0.0
    # The gate helper starts a phone that is off, inside its lock, and waits
    # for its home screen. A boot here would hide the cold start from it.
    build = tempfile.mkdtemp(prefix="dark-army-landing-phone-")
    try:
        shape = []
        if names:  # one build, then every test three times, each a cold start
            shape = ["-test-iterations", str(RERUN_TIMES),
                     "-test-repetition-relaunch-enabled", "YES",
                     *["-only-testing:" + n for n in names]]
        answer = runner(queued(root, "phone", on_simulator(root, [
            "xcodebuild", "test", "-project", "BobPhone.xcodeproj",
            "-scheme", "BobPhone", "-destination",
            "platform=iOS Simulator,name=" + name,
            "-skipPackagePluginValidation", "-derivedDataPath", build,
            *shape,
        ]), left, **back), root / "ios", env)
        if answer[0] != 0 and len(answer) > 4:
            answer[4].phone = phone_failures(build)
        return answer
    finally:
        shutil.rmtree(build, ignore_errors=True)


def budget_tool(root: Path, base: str = "HEAD^1") -> "str | None":
    """The main line's own `suite_budget.py`, or the commit's where git says
    main has none yet. None when there is neither. Git failing is an error,
    never a reason to take the commit's own."""
    first = len(_git_out(root, "rev-list", "--parents", "-n1", "HEAD").split()) == 1
    if not first and _git_out(root, "ls-tree", "--name-only", base, "--", "tools/suite_budget.py"):
        return _git_out(root, "show", base + ":tools/suite_budget.py")
    try:
        return (root / "tools/suite_budget.py").read_text(encoding="utf-8")
    except OSError:
        return None


def over_budget(root: Path, env: dict, runner, rule: str = "HEAD^1",
                main_root: str = "") -> bool:
    """The test budget's own gate (`docs/test-budget.md`): a gate and no
    test, so never run again and never carried over. `rule` is the commit
    whose copy of the tool judges. It reads the tests' source, so it runs under
    the main checkout's Python: an older one cannot read newer syntax, and one in
    the card's own folder is the card's to swap."""
    try:
        tool = budget_tool(root, rule)
    except (OSError, subprocess.SubprocessError) as error:
        print("merge check: test_budget failed (%s)" % error, flush=True)
        return True
    if tool is None:
        return False
    python = Path(main_root, "host/.venv/bin/python") if main_root else None
    print("merge check: test budget", flush=True)
    with tempfile.TemporaryDirectory(prefix="dark-army-budget-") as held:
        script = Path(held, "suite_budget.py")
        script.write_text(tool, encoding="utf-8")
        code = runner([str(python) if python and python.exists()
                       else sys.executable, str(script), "--root", str(root),
                       "landing", "--base", "HEAD^1"], root, env)[0]
    if code != 0:
        print("merge check: test_budget failed (exit %d)" % code, flush=True)
    return code != 0


def train_over_budget(root: Path, env: dict, runner, base: str,
                      main_root: str = "") -> bool:
    """The same gate for a train: every card's merge commit against its own
    first parent, by main's rule, so none rides on what another took out. The
    lines name who owes; the folder is put back where it stood."""
    env = {**env, "PYTHONDONTWRITEBYTECODE": "1"}
    over: list = []
    try:
        stood = _git_out(root, "rev-parse", "HEAD")
        cards = _git_out(root, "rev-list", "--first-parent", "--reverse",
                         base + "..HEAD").split()
        if not cards:
            raise OSError("no card to judge")
        try:
            for commit in cards:
                _git_out(root, "checkout", "-q", "--detach", commit)
                if over_budget(root, env, runner, base, main_root):
                    over.append(commit)
        finally:
            _git_out(root, "checkout", "-q", "--detach", stood)
    except (OSError, subprocess.SubprocessError) as error:
        print("merge check: test_budget failed (%s)" % error, flush=True)
        return True
    for commit in over:
        print("merge check: at fault: %s" % commit, flush=True)
    return bool(over)


_OWES = re.compile(r"test budget: \w+ is over: ")


def over_time(root: Path, key: str, proof: list, base: str = "HEAD^1",
              owed: "list | None" = None) -> bool:
    """After a green Swift suite, the budget's time rule on the lines it
    passed on. What is owed is added to `owed`."""
    times = getattr(proof[0], "times", None) if proof else None
    try:
        tool = budget_tool(root, base) if times else None
    except (OSError, subprocess.SubprocessError):
        return True
    if tool is None:
        return False
    rule: dict = {"__name__": "main_lines_budget", "__file__": "suite_budget.py"}
    exec(compile(tool, "suite_budget.py", "exec"), rule)
    red, said = rule["swift_time"](
        root, "panel" if key == "panel_tests" else "phone", times, base)
    for line in said:
        print("merge check: %s" % line)
    if red and owed is not None:
        owed += [line for line in said if _OWES.match(line)]
    if red:
        print("merge check: test_budget failed (more test time added than "
              "removed in %s)" % key, flush=True)
    return red


def blame(key: str, root: Path, main_root: str, env: dict, runner,
          left: "tuple[float, float]", base: str,
          names: "list | None") -> tuple:
    """Which merge commit of a red train is at fault: `(lines for the log,
    seconds waited, seconds tested)`. The host's failed tests run again on each
    of them (`train_blame.py`, one turn in the queue). A red app is its one
    card's that touches it; of several, each may be. No line blames nobody."""
    import train_blame

    try:
        if key != "host_tests":
            found = train_blame.touching(
                base, str(root), "ios", *(["panel"] if key == "panel_tests" else []))
            sure = "at" if len(found) == 1 else "may be at"
            return ["merge check: %s fault: %s" % (sure, c) for c in found], 0.0, 0.0
        venv = venv_of(root, main_root)
        if not names or venv is None or min(left) <= 0:
            return [], 0.0, 0.0
        _code, _ended, waited, tested, *proof = runner(queued(
            root, "train-blame", [
                sys.executable, str(root / "tools/train_blame.py"), base,
                str(venv / "bin/pytest"), *names[:BLAME_MOST]], left),
            root / "host", env)
        # Its own last words only: a test can print such a line as well.
        lines = list(proof[0].lines) if proof else []
        told: list = []
        while lines and lines[-1].startswith("merge check: at fault: "):
            told.insert(0, lines.pop())
        return told, waited, tested
    except (OSError, ValueError, subprocess.SubprocessError):
        return [], 0.0, 0.0


def main(root: "Path | None" = None, env=None, runner=run) -> int:
    env = os.environ if env is None else env
    root = Path(root or env.get("DARK_ARMY_WORKTREE") or os.getcwd())
    main_root = env.get("DARK_ARMY_ROOT", "")
    branch = str(env.get("DARK_ARMY_BRANCH") or "")
    child = environment(env)
    fast = env.get("DARK_ARMY_CHECK_SCOPE") == "fast"
    child.pop("DARK_ARMY_CHECK_SCOPE", None)
    if env.get("DARK_ARMY_CHECK_SCOPE") == "full":
        return full_check(root, main_root, env, child, runner)
    base = lands_on(env)
    train = base != "HEAD^1"
    keys = fast_gates(root) if fast else gates(root, base)
    print("merge check: %d gate(s) to check" % len(keys))
    if train:
        child["DARK_ARMY_BUDGET_BASE"] = base  # for the host run's own look
    if train_over_budget(root, child, runner, base, main_root) if train \
            else over_budget(root, child, runner, main_root=main_root):
        return EXIT_RED
    red = untested = False
    blamed: list = []
    owed: list = []
    wait_limit = wait_budget(env)
    waited = tested = 0.0
    for key in keys:
        left = None if fast or train else carried(root, key, branch)
        if left == []:
            print("merge check: skipped %s (passed on this branch's last check, "
                  "and nothing it covers changed since)" % key, flush=True)
            continue
        print("merge check: %s" % key, flush=True)
        if left:
            print("merge check: carried %s (only what changed since its last "
                  "whole run)" % key, flush=True)

        def again(names: list, key=key) -> bool:
            nonlocal waited, tested
            for _ in range(RERUN_TIMES if key == "host_tests" else 1):
                if TEST_SECONDS - tested <= 0 or wait_limit - waited <= 0:
                    return False
                code, _ended, waiting, testing, *_proof = check(
                    key, root, main_root, child, runner,
                    (wait_limit - waited, TEST_SECONDS - tested), names=names)
                waited += waiting
                tested += testing
                if code != 0:
                    return False
            return True

        tests_env = child if fast or left or key != "host_tests" else asleep_env(
            root, child, str(env.get("DARK_ARMY_LANDS_ON") or "HEAD^1"))
        beside = shadow(root, tests_env) \
            if key == "host_tests" and not fast and not left else None
        code, queue_ended, waiting, testing, *proof = check(
            key, root, main_root, tests_env, runner,
            (wait_limit - waited, TEST_SECONDS - tested), fast, args=left)
        waited += waiting
        tested += testing
        whole = not fast and not left and not train

        def passed(key=key, whole=whole, left=left, proof=proof,
                   beside=beside) -> None:
            """A green suite is timed before it is written down as green, so a
            second check never carries over a run the budget refused. A fast
            track runs a Swift suite whole too."""
            nonlocal red
            leave_verdict(beside, root, True, proof[0] if proof else None)
            slow = key != "host_tests" and not left \
                and over_time(root, key, proof, base, owed)
            red = red or slow
            if slow and train:
                blamed.extend(blame(key, root, main_root, child, runner,
                                    (0.0, 0.0), base, None)[0])
            if whole:
                note_whole(root, key, branch, None if slow else [])

        if code == 0:
            passed()
            continue
        # Ended with the testing budget spent: the tests ran too long.
        too_long = queue_ended and code == EXIT_STUCK and tested >= TEST_SECONDS
        if queue_ended and not too_long and code in (EXIT_TIMEOUT, EXIT_STUCK):
            untested = True
            print("merge check: %s not run: the test queue or the simulator's "
                  "lock did not let it finish" % key, flush=True)
        elif not queue_ended and second_chance(
                key, root, proof[0] if proof else None, again, base):
            passed()
            continue
        else:
            red = True
            if not queue_ended:
                leave_verdict(beside, root, False, proof[0] if proof else None)
                note_stop(key, root, proof[0] if proof else None, base, branch)
            if whole:
                names = failed_tests(key, proof[0]) if proof \
                    and not queue_ended and key == "host_tests" else None
                note_whole(root, key, branch, names if names
                           and len(names) <= CARRY_RED else None)
            owed += [line for line in (proof[0].lines if proof else ())
                     if _OWES.match(line)]
            print("merge check: %s failed (exit %d)" % (key, code), flush=True)
            if too_long:
                print("merge check: the tests ran past %d minutes"
                      % (TEST_SECONDS // 60), flush=True)
            elif train:
                told, waiting, testing = blame(
                    key, root, main_root, child, runner,
                    (wait_limit - waited, TEST_SECONDS - tested), base,
                    failed_tests(key, proof[0]) if proof else None)
                blamed += told
                waited += waiting
                tested += testing
    if red:
        # Last, where the app reads them, below every suite's own output.
        for line in [*owed, *blamed]:
            print(line, flush=True)
        return EXIT_RED
    if untested:
        return EXIT_TIMEOUT
    print("merge check: %d gate(s) passed" % len(keys))
    return 0


if __name__ == "__main__":
    sys.exit(main())
