#!/usr/bin/env python3
"""deploy_suites.py: a deploy's test work in one command.

    python3 tools/deploy_suites.py [--suite lint|host|panel|all]

``lint`` is ``ruff check .``, always run. ``host`` is the whole host suite on
eight workers in the shared queue, unless ``gate.sh reuse pytest-full`` proves
that a full green run exists for exactly the same code; then the guard set
alone runs. ``panel`` is the panel's build and test, or a reused green run of
it. Anything but a readable ``REUSE`` runs the suite.

Every run and every proof is ``gate.sh``'s, with ``SCRATCH`` set to one fixed
folder, ``~/.dark-army/deploy-suites``, so that one deploy finds the last
one's log. No second cache and no identity rule of its own. ``classify`` is
never called: a red test in a deploy blocks it, whoever caused it.

One result line per suite. Exit 0 only when all are green, 1 when one is red,
75 when the queue's wait ran out (nothing ran), 76 when the queue ended a
stuck run (nothing was proved). Stdlib only. The contract is
``docs/deploy.md``, *The deploy run*.
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

GATE = ".claude/skills/buildidea/gate.sh"
HOST_ARGV = [".venv/bin/pytest", "-q", "-n", "8", "-p", "no:cacheprovider"]
PANEL_ARGV = ["sh", "-c", "swift build --build-tests && python3 ../tools/panel_tests.py"]
SUITES = ("lint", "host", "panel")
KEEP_CALLS = 10
EXIT_WAITED = 75
EXIT_STUCK = 76
TAIL_LINES = 40
RED_LINES = 50

_LOG_NAME = re.compile(r"gate-(.+)-d(\d+)-a(\d+)(?:\.stuck\d+)?\.log")
_ACQUIRED = re.compile(r"^suite lock: acquired .* after (\d+m \d+s)$")


def default_scratch() -> Path:
    return Path.home() / ".dark-army" / "deploy-suites"


def prepare(scratch: Path) -> None:
    scratch.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not scratch.is_symlink():
        os.chmod(scratch, 0o700)


def find_ruff(root: Path) -> "str | None":
    """The project's own ruff (this checkout's venv, else the main
    checkout's), else whatever the PATH holds."""
    places = [root]
    try:
        done = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--path-format=absolute",
             "--git-common-dir"], capture_output=True, text=True, timeout=30)
        if done.returncode == 0 and done.stdout.strip():
            places.append(Path(done.stdout.strip()).parent)
    except (OSError, subprocess.SubprocessError):
        pass
    for place in places:
        ruff = place / "host" / ".venv" / "bin" / "ruff"
        if os.access(ruff, os.X_OK):
            return str(ruff)
    return shutil.which("ruff")


def run_lint(root: Path) -> "tuple[int, str]":
    ruff = find_ruff(root)
    if ruff is None:
        return 1, "RED lint — ruff was not found, so the check did not run"
    try:
        code = subprocess.run([ruff, "check", "."], cwd=str(root)).returncode
    except OSError as error:
        return 1, "RED lint — ruff did not start (%s)" % error
    if code != 0:
        return 1, "RED lint — ruff check . exit %d" % code
    return 0, "PASSED lint — ruff check ."


def _head(root: Path) -> "str | None":
    try:
        done = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"],
                              capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def reuse(root: Path, scratch: Path, gate: str) -> "dict | None":
    """``gate.sh reuse``'s answer when it is a readable ``REUSE`` of a run on
    this very commit, else None. ``reuse`` itself accepts an earlier commit
    with the same file contents; a deploy does not, because a test that lists
    tracked files answers differently once a new file is committed."""
    try:
        done = subprocess.run(
            ["bash", str(root / GATE), "reuse", gate], cwd=str(root),
            env=dict(os.environ, SCRATCH=str(scratch)), capture_output=True,
            text=True, errors="replace", timeout=600)
    except (OSError, subprocess.SubprocessError):
        return None
    lines = done.stdout.splitlines()
    if done.returncode != 0 or not lines or not lines[0].startswith("REUSE "):
        return None
    passed = [re.fullmatch(r"passed: (\d+)", line) for line in lines]
    passed = [int(m.group(1)) for m in passed if m]
    if not passed or passed[-1] <= 0:
        return None
    log = Path(lines[0][len("REUSE "):])
    try:
        when = log.stat().st_mtime
        with open(log, encoding="utf-8", errors="replace") as fh:
            ran_on = next((line[len("head: "):].strip() for line in fh
                           if line.startswith("head: ")), None)
    except OSError:
        return None
    if ran_on is None or ran_on != _head(root):
        return None
    return {"when": time.strftime("%Y-%m-%d %H:%M", time.localtime(when)),
            "tests": passed[-1]}


def gate_run(root: Path, scratch: Path, gate: str, number: int,
             command: "list[str]", extra: "tuple[str, ...]" = ()) -> dict:
    """One ``gate.sh run``. The queue's and the helper's own lines are passed
    on as they come; a red run's failing lines and tail are printed after."""
    argv = ["bash", str(root / GATE), "run", gate, str(number)] + list(extra)
    if command:
        argv += ["--"] + command
    tail = collections.deque(maxlen=TAIL_LINES)
    red, waited, tests, log = [], "0m 0s", None, None
    try:
        child = subprocess.Popen(
            argv, cwd=str(root), env=dict(os.environ, SCRATCH=str(scratch)),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            errors="replace")
    except OSError as error:
        print("gate.sh did not start: %s" % error, flush=True)
        return {"code": 1, "waited": waited, "tests": None, "log": None}
    for line in child.stdout:
        line = line.rstrip("\n")
        tail.append(line)
        if line.startswith(("suite lock:", "gate ", "LOCK TIMEOUT", "STUCK")):
            print(line, flush=True)
        if line.startswith(("FAILED ", "ERROR ")) and len(red) < RED_LINES:
            red.append(line)
        found = _ACQUIRED.match(line)
        if found:
            waited = found.group(1)
        found = (re.search(r"(\d+) passed\b.* in [0-9.]+s", line)
                 or re.search(r"Executed (\d+) tests?, with", line))
        if found:
            tests = int(found.group(1))
        if line.startswith("gate ") and " · log " in line:
            log = line.split(" · log ", 1)[1]
    code = child.wait()
    if code not in (0, EXIT_WAITED, EXIT_STUCK):
        for line in red:
            print(line)
        print("--- the last lines of the red run ---")
        for line in tail:
            print(line)
        sys.stdout.flush()
    return {"code": code, "waited": waited, "tests": tests, "log": log}


def _verdict(name: str, result: dict, how: str) -> "tuple[int, str]":
    code = result["code"]
    if code == EXIT_WAITED:
        return code, ("WAITED OUT %s — the queue's wait ran out and nothing "
                      "ran: not a pass, run it again" % name)
    if code == EXIT_STUCK:
        return code, ("STUCK %s — the queue ended the run and nothing was "
                      "proved: run it once more" % name)
    if code != 0:
        log = (", log %s" % result["log"]) if result["log"] else ""
        return 1, "RED %s — %s, exit %d%s" % (name, how, code, log)
    tests = ", %d tests" % result["tests"] if result["tests"] else ""
    return 0, "PASSED %s — %s, waited %s%s" % (
        name, how, result["waited"], tests)


def over_limits(root: Path) -> bool:
    """Whether main holds more tests than its limit (`docs/test-budget.md`):
    no merge check judged a commit made on main by hand, and a reused green
    run would not count again."""
    tool = root / "tools" / "suite_budget.py"
    return tool.is_file() and subprocess.run(
        [sys.executable, str(tool), "check"], cwd=str(root)).returncode != 0


def run_host(root: Path, scratch: Path, number: int) -> "tuple[int, str]":
    if over_limits(root):
        return 1, "RED host — more tests than the limit; take the rest out"
    proof = reuse(root, scratch, "pytest-full")
    if proof is None:
        # --closing: the helper runs a whole suite only with it.
        result = gate_run(root, scratch, "pytest-full", number, HOST_ARGV,
                          extra=("--closing",))
        return _verdict("host", result, "8 helpers in the queue")
    reused = "REUSED host — passed %s, %d tests, same code" % (
        proof["when"], proof["tests"])
    guard = gate_run(root, scratch, "pytest-guard", number, [])
    if guard["code"] != 0:
        print(reused)
        return _verdict("host", guard, "the guard set")
    return 0, reused + "; guard set passed"


def run_panel(root: Path, scratch: Path, number: int) -> "tuple[int, str]":
    proof = reuse(root, scratch, "swift")
    if proof is not None:
        return 0, "REUSED panel — passed %s, %d tests, same code" % (
            proof["when"], proof["tests"])
    result = gate_run(root, scratch, "swift", number, PANEL_ARGV)
    return _verdict("panel", result, "built and tested in the queue")


def _ledger_logs(scratch: Path) -> "set[str]":
    """The log names of each gate's newest ledger row: what ``reuse`` reads."""
    newest = {}
    try:
        with open(scratch / "ship-attempts.json", encoding="utf-8") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and row.get("attempt") is not None:
                    newest[row.get("gate")] = row
    except OSError:
        pass
    return {"gate-%s-d%s-a%s.log" % (gate, row.get("dispatch"), row.get("attempt"))
            for gate, row in newest.items()}


def prune(scratch: Path) -> None:
    """Keep the logs of the newest ``KEEP_CALLS`` calls and each gate's newest
    run. Only regular files with a gate log's name, directly inside the folder,
    and only when the folder is no link."""
    real = os.path.join(os.path.realpath(scratch.parent), scratch.name)
    if os.path.islink(scratch) or os.path.realpath(scratch) != real:
        print("deploy_suites: not pruning %s: it is a linked folder" % scratch)
        return
    try:
        with os.scandir(scratch) as entries:
            logs = [(e.name, _LOG_NAME.fullmatch(e.name)) for e in entries
                    if e.is_file(follow_symlinks=False)]
    except OSError:
        return
    logs = [(name, int(m.group(2))) for name, m in logs if m]
    keep = set(sorted({number for _, number in logs}, reverse=True)[:KEEP_CALLS])
    needed = _ledger_logs(scratch)
    for name, number in logs:
        if number in keep or name in needed:
            continue
        try:
            os.unlink(os.path.join(scratch, name))
        except OSError:
            pass


def main(argv=None, *, root: "Path | None" = None,
         scratch: "Path | None" = None, number: "int | None" = None) -> int:
    parser = argparse.ArgumentParser(description="A deploy's test work.")
    parser.add_argument("--suite", choices=SUITES + ("all",), default="all")
    args = parser.parse_args(argv)
    root = root or Path(__file__).resolve().parent.parent
    scratch = scratch or default_scratch()
    # Its own attempt budget and log names, call by call.
    number = int(time.time()) if number is None else number
    prepare(scratch)
    results = []
    for name in SUITES if args.suite == "all" else (args.suite,):
        sys.stdout.flush()
        if name == "lint":
            results.append(run_lint(root))
        elif name == "host":
            results.append(run_host(root, scratch, number))
        else:
            results.append(run_panel(root, scratch, number))
        print(results[-1][1], flush=True)
    prune(scratch)
    if len(results) > 1:
        print("--- deploy suites ---")
        for _, line in results:
            print(line)
    codes = [code for code, _ in results]
    for code in (1, EXIT_STUCK, EXIT_WAITED):
        if code in codes:
            return code
    return 0


if __name__ == "__main__":
    sys.exit(main())
