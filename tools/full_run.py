#!/usr/bin/env python3
"""full_run.py: every test on the main line, and whether a release may go.

    python3 tools/full_run.py run [--why night|release] [--suites a,b]
    python3 tools/full_run.py green --commit SHA

`run` checks main's tip out in its own folder (`.worktrees/full-run`), runs
that commit's own `tools/landing_check.py` there in its `full` scope (all
three suites, nothing asleep, at the back of the test queue) and appends one
row to `~/.dark-army/full-runs.jsonl`. A tip that is already green there is
not run again. Exit 0 is green, 1 red, 75 nothing proved.

`green` answers the release, one suite at a time: GitHub passed it on this
commit, or a full run passed it on an earlier commit since which nothing the
suite tests has changed. Exit 0 only when all three are proved; a missing or
damaged record proves nothing.

The contract is `docs/maintenance-runs.md`, *The full test run*. Stdlib only
and Python 3.9-compatible.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

GROUPS = ("host_tests", "panel_tests", "phone_tests")
RECORD_ENV = "DARK_ARMY_FULL_RUNS"
#: The record keeps the newest this many runs.
KEEP = 200
#: Titles of the merges since the last green run, and failed names, per row.
SINCE_MOST = 40
RED_MOST = 50
EXIT_RED = 1
EXIT_NOT_PROVED = 75
FOLDER = ".worktrees/full-run"
#: What a change must touch to take a suite's earlier pass away; None is any
#: file at all, since the host's tests read the whole repository.
TESTS = {
    "host_tests": None,
    "panel_tests": ("panel/", "ios/", "host/tests/fixtures/",
                    "tools/panel_tests.py",
                    "host/dark_army_daemon/conversation.py"),
    "phone_tests": ("ios/", "host/tests/fixtures/", "panel/Tests/Fixtures/"),
}
#: The job of `.github/workflows/tests.yml` that runs each suite.
JOBS = {"host_tests": "Host (pytest + ruff)",
        "panel_tests": "Panel (swift build + test)",
        "phone_tests": "Phone (xcodebuild test)"}


def record_path() -> Path:
    return Path(os.environ.get(RECORD_ENV)
                or Path.home() / ".dark-army" / "full-runs.jsonl")


def git(root: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(root), *args], check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          timeout=300)
    return done.stdout.decode("utf-8", "replace").strip()


def main_checkout(start: Path) -> Path:
    """The main checkout behind `start`, a linked worktree included."""
    return Path(git(start, "rev-parse", "--path-format=absolute",
                    "--git-common-dir")).parent


def read_rows(record: Path) -> "tuple[list, bool]":
    """`(rows, damaged)`, oldest first."""
    try:
        text = record.read_text(encoding="utf-8")
    except FileNotFoundError:
        return [], False
    except (OSError, ValueError):
        return [], True
    rows, damaged = [], False
    for line in text.splitlines():
        try:
            row = json.loads(line)
            good = isinstance(row["commit"], str) \
                and isinstance(row["suites"], dict) \
                and isinstance(float(row["at"]), float)
        except (ValueError, KeyError, TypeError):
            good = False
        if good:
            rows.append(row)
        else:
            damaged = True
    return rows, damaged


def append_row(record: Path, row: dict) -> None:
    write_rows(record, read_rows(record)[0] + [row])


def write_rows(record: Path, rows: list) -> None:
    spare = record.with_name("%s.%d.tmp" % (record.name, os.getpid()))
    out = os.open(str(spare), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(out, "w", encoding="utf-8") as handle:
        for one in rows[-KEEP:]:
            handle.write(json.dumps(one) + "\n")
    os.replace(str(spare), str(record))


def _status(row: dict, group: str) -> str:
    suite = row["suites"].get(group)
    return str(suite.get("status")) if isinstance(suite, dict) else ""


def all_green(row: dict) -> bool:
    return all(_status(row, g) == "green" for g in GROUPS)


def unchanged(root: Path, before: str, commit: str, group: str) -> bool:
    """Whether `commit` is `before`, or follows it with nothing the group tests
    changed. False on any doubt."""
    try:
        git(root, "merge-base", "--is-ancestor", before, commit)
        changed = [p for p in git(root, "diff", "--name-only", "--no-renames",
                                  "-z", before, commit).split("\0") if p]
    except (OSError, subprocess.SubprocessError):
        return False
    wakes = TESTS[group]
    return not any(wakes is None or p.startswith(wakes) for p in changed)


def github_passed(root: Path, commit: str) -> set:
    """The suites GitHub's Tests run passed on exactly this commit; empty when
    GitHub cannot be asked."""
    def api(path: str) -> dict:
        done = subprocess.run(["gh", "api", path], cwd=str(root), check=True,
                              capture_output=True, text=True, timeout=60)
        return json.loads(done.stdout)

    #: `{group: (completed_at, conclusion)}`, the newest verdict of each.
    newest: dict = {}
    try:
        runs = api("repos/{owner}/{repo}/actions/workflows/tests.yml/runs"
                   "?head_sha=%s&per_page=20" % commit)["workflow_runs"]
        for run_ in runs:
            ours = (run_.get("head_repository") or {}).get("full_name") \
                == (run_.get("repository") or {}).get("full_name")
            if run_.get("event") != "push" or run_.get("head_sha") != commit \
                    or not ours:
                continue
            jobs = api("repos/{owner}/{repo}/actions/runs/%d/jobs?per_page=100"
                       % int(run_["id"]))["jobs"]
            for job in jobs:
                said = job.get("conclusion")
                if said not in ("success", "failure", "timed_out"):
                    continue
                for group, name in JOBS.items():
                    if str(job.get("name", "")).split(" / ")[0] == name:
                        one = (str(job.get("completed_at") or ""), said)
                        # A failure wins a tie.
                        if group not in newest or (one[0], said != "success") \
                                > (newest[group][0], newest[group][1] != "success"):
                            newest[group] = one
    except (OSError, ValueError, KeyError, TypeError, AttributeError,
            subprocess.SubprocessError):
        return set()
    return {g for g, (_at, said) in newest.items() if said == "success"}


def green(root: Path, record: Path, commit: str, *, github=None) -> list:
    """The suites with no full green run behind `commit`."""
    rows, damaged = read_rows(record)
    rows = [] if damaged else sorted(rows, key=lambda r: r["at"], reverse=True)
    there = (github or github_passed)(root, commit)
    missing = []
    for group in GROUPS:
        if group in there:
            continue
        # The newest verdict that still speaks for this commit decides.
        verdict = next((_status(row, group) for row in rows
                        if _status(row, group) in ("green", "red")
                        and unchanged(root, row["commit"], commit, group)), "")
        if verdict != "green":
            missing.append(group)
    return missing


def checked(folder: Path, env: dict) -> int:
    """The commit's own merge check, its output passed straight on."""
    return subprocess.call(
        [sys.executable, str(folder / "tools/landing_check.py")],
        cwd=str(folder), env=env, stdin=subprocess.DEVNULL)


def _remove(root: Path, folder: Path) -> None:
    try:
        git(root, "worktree", "remove", "--force", str(folder))
    except (OSError, subprocess.SubprocessError):
        shutil.rmtree(folder, ignore_errors=True)
        try:
            git(root, "worktree", "prune")
        except (OSError, subprocess.SubprocessError):
            pass


def _result(path: Path) -> "tuple[dict, list]":
    try:
        told = json.loads(path.read_text(encoding="utf-8"))
        return dict(told["suites"]), list(told.get("flaky") or [])
    except (OSError, ValueError, KeyError, TypeError):
        return {}, []


def _row(root: Path, record: Path, why: str, commit: str, wanted: list,
         code: int, suites: dict, flaky: list, seconds: float) -> dict:
    states = [str((suites.get(g) or {}).get("status")) for g in wanted]
    # A check that ended any other way than it says proves nothing.
    status = "red" if "red" in states and code != EXIT_NOT_PROVED \
        else "green" if code == 0 and set(states) == {"green"} \
        else "not_proved"
    last = next((r["commit"] for r in reversed(read_rows(record)[0])
                 if all_green(r)), "")
    since, merges = [], 0
    if last:
        try:
            span = "%s..%s" % (last, commit)
            merges = int(git(root, "rev-list", "--first-parent", "--count", span))
            since = git(root, "log", "--first-parent", "--format=%s",
                        "-n", str(SINCE_MOST), span).splitlines()
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    red = [n for g in wanted for n in (suites.get(g) or {}).get("red") or []]
    return {"v": 1, "at": round(time.time(), 1), "why": why, "commit": commit,
            "status": status, "seconds": round(seconds),
            "minutes": int(seconds // 60), "suites": suites,
            "red": red[:RED_MOST], "flaky": flaky[:RED_MOST],
            "last_green": last, "merges_since_green": merges, "since": since}


def run(root: Path, record: Path, *, why: str = "night", suites=None,
        commit: str = "", check=None) -> int:
    root = main_checkout(root)
    wanted = [g for g in GROUPS if not suites or g in suites]
    record.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = os.open(str(record.with_name(record.name + ".lock")),
                   os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("full run: one is already going")
            return EXIT_NOT_PROVED
        commit = git(root, "rev-parse", "--verify",
                     (commit or "refs/heads/main") + "^{commit}")
        rows, damaged = read_rows(record)
        done = next((r for r in reversed(rows) if r["commit"] == commit
                     and all(_status(r, g) == "green" for g in wanted)), None)
        if done is not None and not damaged:
            done["seen_at"] = round(time.time(), 1)
            write_rows(record, rows)
            print("full run: %s is already green" % commit[:12])
            return 0
        folder = root / FOLDER
        if folder.exists():
            _remove(root, folder)
        started = time.monotonic()
        code, told, flaky = EXIT_NOT_PROVED, {}, []
        try:
            git(root, "worktree", "prune")
            git(root, "worktree", "add", "--detach", str(folder), commit)
            with tempfile.TemporaryDirectory(prefix="dark-army-full-") as held:
                result = Path(held, "result.json")
                env = dict(os.environ, DARK_ARMY_WORKTREE=str(folder),
                           DARK_ARMY_ROOT=str(root),
                           DARK_ARMY_CHECK_SCOPE="full",
                           DARK_ARMY_FULL_RESULT=str(result),
                           DARK_ARMY_FULL_SUITES=" ".join(wanted))
                env.pop("DARK_ARMY_BRANCH", None)
                code = (check or checked)(folder, env)
                told, flaky = _result(result)
        finally:
            # Whatever ended it, the run leaves a row.
            _remove(root, folder)
            row = _row(root, record, why, commit, wanted, code, told, flaky,
                       time.monotonic() - started)
            append_row(record, row)
    finally:
        os.close(lock)
    print("full run: %s on %s" % (row["status"].replace("_", " "), commit[:12]))
    return {"green": 0, "red": EXIT_RED}.get(row["status"], EXIT_NOT_PROVED)


def prove_flaky(root: Path) -> None:
    """After a green night, try the tests suspected of failing only on a busy
    Mac (`tools/flaky_list.py`), as a child of this run. Never its verdict."""
    try:
        root = main_checkout(root)
        script = root / "tools/flaky_list.py"
        if script.is_file():
            subprocess.call([sys.executable, str(script), "--root", str(root), "prove"],
                            cwd=str(root), stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as error:
        print("full run: the flaky list was not proved: %s" % error)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument("--record", default="")
    verbs = parser.add_subparsers(dest="verb", required=True)
    going = verbs.add_parser("run")
    going.add_argument("--why", choices=("night", "release"), default="night")
    going.add_argument("--suites", default="")
    going.add_argument("--commit", default="")
    asked = verbs.add_parser("green")
    asked.add_argument("--commit", required=True)
    args = parser.parse_args(argv)
    if args.verb == "run" and argv is None:  # a polite end still writes its row
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(EXIT_NOT_PROVED))
    record = Path(args.record) if args.record else record_path()
    root = Path(args.root)
    try:
        if args.verb == "run":
            suites = [s for s in args.suites.split(",") if s]
            if set(suites) - set(GROUPS):
                parser.error("suites are " + ", ".join(GROUPS))
            code = run(root, record, why=args.why, suites=suites,
                       commit=args.commit)
            if code == 0 and args.why == "night" and argv is None:
                sys.stdout.flush()
                prove_flaky(root)
            return code
        commit = git(root, "rev-parse", "--verify", args.commit + "^{commit}")
        missing = green(root, record, commit)
    except (OSError, subprocess.SubprocessError) as error:
        print("full run: %s" % error)
        return EXIT_NOT_PROVED if args.verb == "run" else EXIT_RED
    for group in missing:
        print("no full green run for %s on %s" % (group, commit[:12]))
    if missing:
        print("prove it: python3 tools/full_run.py run --why release --suites "
              + ",".join(missing))
        return EXIT_RED
    print("every suite is green for %s" % commit[:12])
    return 0


if __name__ == "__main__":
    sys.exit(main())
