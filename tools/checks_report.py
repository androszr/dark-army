#!/usr/bin/env python3
"""checks_report.py: did the leaner checks keep their promise?

    python3 tools/checks_report.py [--since ISO] [--builds 20]
        [--root PATH] [--runs FILE] [--record FILE] [--board FILE]

Reads, and writes nothing: the board's finished cards of one project, the
run records (`ship-runs.jsonl`), the test line's record (`suite-runs.jsonl`)
and `main`'s merges. It takes the first 20 finished cards dispatched after
`--since` (by default, the moment this file reached `main`) and merged, prints
one line a build and the figures, and ends on `checks: MET` (exit 0),
`NOT MET` (1) or `TOO FEW` (2). `NOT MET` names each figure past its line and
what to turn back. No title and no command is printed.

A card with no row in `ship-runs.jsonl` for its folder is listed as `no
record` and not counted.

Stdlib only and Python 3.9-compatible.
"""

from __future__ import annotations

import argparse
import os
import re
import sqlite3
import statistics
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.request import pathname2url

from suite_line_report import default_record, default_root, read_builds, read_record, rows_of

MAX_MEAN_FULL = 1.4
MAX_MEDIAN_FULL = 1
MAX_RED_SHARE = 1 / 4
MAX_INTEGRATION_SHARE = 1 / 2
MAX_FIX_SHARE = 3 / 4
VERDICTS = ("MET", "NOT MET", "TOO FEW")
TOOL = "tools/checks_report.py"
MERGE = re.compile(r"Merge card/([0-9a-z]{8}):")


def _git(root: Path, *args: str) -> Optional[str]:
    try:
        done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                              env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"), timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def reached_main(root: Path) -> Optional[float]:
    """The commit time at which this tool was added to `main`."""
    out = _git(root, "log", "main", "--first-parent", "-m", "--diff-filter=A",
               "--format=%ct", "--", TOOL)
    times = (out or "").split()
    return float(times[-1]) if times else None


def merges(root: Path) -> Dict[str, str]:
    """`{short card id: newest merge commit}` on `main`."""
    out = _git(root, "log", "main", "--first-parent", "--merges", "--format=%H%x09%s") or ""
    found: Dict[str, str] = {}
    for line in out.splitlines():
        sha, _, subject = line.partition("\t")
        match = MERGE.match(subject)
        if match:
            found.setdefault(match.group(1), sha)
    return found


def fix_commits(root: Path, merge: str) -> int:
    """The branch's own non-merge commits that the merge brought in."""
    out = _git(root, "log", "--first-parent", "--no-merges", "--format=%H",
               "%s^1..%s^2" % (merge, merge))
    return len((out or "").split())


def read_steps(board: Path, card: str) -> List[Tuple[str, str, str]]:
    """`(step, verdict, reason)` of the card's run reports, oldest first."""
    uri = "file:%s?mode=ro" % pathname2url(str(board.resolve()))
    try:
        db = sqlite3.connect(uri, uri=True)
        try:
            found = db.execute("SELECT step, verdict, reason FROM card_run_steps"
                               " WHERE card_id = ? ORDER BY ts", (card,)).fetchall()
        finally:
            db.close()
    except sqlite3.Error:
        return []
    return [(str(a), str(b), str(c)) for a, b, c in found]


def full_runs(card: str, runs: List[dict], root: Path) -> Optional[int]:
    """Whole runs the card's folder recorded; `None` with no record."""
    folder = os.path.join(os.path.realpath(str(root)), ".worktrees", "card-" + card[:8])
    mine = [r for r in runs if os.path.realpath(str(r.get("root") or "")) == folder]
    if not mine:
        return None
    total = 0
    for row in mine:
        attempts = row.get("gate_attempts")
        value = attempts.get("pytest-full") if isinstance(attempts, dict) else None
        total += value if isinstance(value, int) else 0
    return total


def red_full(card: str, record: List[dict], root: Path, start: float, finish: float) -> bool:
    return any(r.get("label") == "pytest-full" and r.get("ended") == "own"
               and r.get("code") not in (0, None)
               for r in rows_of(card, record, root, start, finish))


def _first(steps: List[Tuple[str, str, str]], step: str) -> str:
    return next((verdict for name, verdict, _ in steps if name == step), "")


def _too_few(why: str) -> int:
    print(why)
    print("checks: TOO FEW")
    return 2


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="checks_report.py",
                                     description="Did the leaner checks keep their promise?")
    parser.add_argument("--since", default="", help="ISO time; builds dispatched from then on")
    parser.add_argument("--builds", type=int, default=20)
    parser.add_argument("--root", type=Path, default=None, help="the project's folder")
    parser.add_argument("--runs", type=Path, default=None, help="ship-runs.jsonl")
    parser.add_argument("--record", type=Path, default=None, help="suite-runs.jsonl")
    parser.add_argument("--board", type=Path, default=None)
    args = parser.parse_args(argv)
    root = args.root or default_root()
    wanted = max(1, args.builds)
    if args.since:
        try:
            since = datetime.fromisoformat(args.since).timestamp()
        except ValueError:
            parser.error("--since is not an ISO time")
    else:
        found = reached_main(root)
        if found is None:
            return _too_few("this report has not reached main yet, so no build counts")
        since = found
    state = Path.home() / ".dark-army"
    board = args.board or state / "board.db"
    runs = read_record(args.runs or state / "ship-runs.jsonl")
    record = read_record(args.record or default_record())
    try:
        builds = read_builds(board, root, since)
    except (OSError, sqlite3.Error) as err:
        return _too_few("cannot read the board (%s)" % err)

    merged = merges(root)
    counted: List[dict] = []
    for card, start, finish in builds:
        if len(counted) >= wanted:
            break
        short = card[:8]
        merge = merged.get(short)
        if not merge:
            continue
        full = full_runs(card, runs, root)
        if full is None:
            print("%s  no record" % short)
            continue
        steps = read_steps(board, card)
        reports = [verdict for name, verdict, _ in steps if name == "integration"]
        build = {
            "full": full,
            "red": red_full(card, record, root, start, finish),
            "integration": None if not reports else any(v != "skipped" for v in reports),
            "fixes": fix_commits(root, merge),
            "fast": any(reason == "fast_lane" for _, _, reason in steps),
            "verify_back": _first(steps, "verify") == "block",
            "audit_back": _first(steps, "audit") == "block",
        }
        counted.append(build)
        print("%s  whole runs %d  red %s  integration %s  fix commits %d  lane %s" % (
            short, full, "yes" if build["red"] else "no",
            {None: "not reported", True: "ran", False: "skipped"}[build["integration"]],
            build["fixes"], "fast" if build["fast"] else "full"))

    n = len(counted)
    print("builds counted: %d of %d" % (n, wanted))
    if not n:
        return _too_few("no build to count")
    fulls = [b["full"] for b in counted]
    mean, median = sum(fulls) / n, statistics.median(fulls)
    red = sum(b["red"] for b in counted)
    reporting = [b for b in counted if b["integration"] is not None]
    ran = sum(b["integration"] for b in reporting)
    fixed = sum(b["fixes"] > 1 for b in counted)
    print("whole runs a build: mean %.1f, median %g (at most %.1f and %d)"
          % (mean, median, MAX_MEAN_FULL, MAX_MEDIAN_FULL))
    print("builds with a red whole run: %d of %d (at most 1 in 4)" % (red, n))
    print("integration review ran: %d of %d reporting (at most half)" % (ran, len(reporting)))
    print("cards with fix commits at Review & merge: %d of %d (at most 3 in 4)" % (fixed, n))
    print("short review: %d of %d; first verify sent back: %d; first audit sent back: %d" % (
        sum(b["fast"] for b in counted), n,
        sum(b["verify_back"] for b in counted), sum(b["audit_back"] for b in counted)))
    if n < wanted:
        return _too_few("fewer builds than asked for")
    if not reporting:
        return _too_few("no build reported its integration review")

    past = []
    if mean > MAX_MEAN_FULL or median > MAX_MEDIAN_FULL:
        past.append("whole runs a build — turn back step 1 (the quick run stays quick)")
    if red / n > MAX_RED_SHARE:
        past.append("builds with a red whole run — turn back step 1 (the quick run stays quick)")
    if ran / len(reporting) > MAX_INTEGRATION_SHARE:
        past.append("integration review ran — turn back the step 3 floors")
    if fixed / n > MAX_FIX_SHARE:
        past.append("cards with fix commits — turn back the looks door first, then the step 3 floors")
    for line in past:
        print("past: " + line)
    verdict = "NOT MET" if past else "MET"
    print("checks: %s" % verdict)
    return VERDICTS.index(verdict)


if __name__ == "__main__":
    sys.exit(main())
