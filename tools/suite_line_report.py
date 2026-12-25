#!/usr/bin/env python3
"""suite_line_report.py: what the test line cost the latest builds.

    python3 tools/suite_line_report.py [--since ISO] [--builds 10]
        [--root PATH] [--record FILE] [--board FILE]
    python3 tools/suite_line_report.py --merges 10 --since ISO [--record FILE]

Reads the line's record (`suite-runs.jsonl`, written by `tools/suite_lock.py`)
and, read-only, the board's finished cards of one project. Prints one line a
build, the medians, the longest hold, the ended runs and a verdict: `test line:
MET` (exit 0), `NOT MET` (1) or `TOO FEW` (2). No title and no command is
printed.

A build's wait is the time covered by the waits of the rows from its card
folder between its start and its finish. A build with no rows (an older folder)
is listed as `no record` and not counted.

With `--merges N` it reads the record alone and reports the first N merges
since `--since` (the `front` rows `tools/landing_check.py` leaves, one merge a
card folder while the next run starts within 120 s of the last one's end):
`merges: MET` (exit 0), `NOT MET` (1) or `TOO FEW` (2).

Stdlib only and Python 3.9-compatible.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import statistics
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple
from urllib.request import pathname2url

MAX_MEDIAN_WAIT_MIN = 30.0
MAX_MEDIAN_BUILD_MIN = 80.0
MAX_ENDED_HOLD_MIN = 16.0
ENDED = ("stuck", "over_time", "memory")
VERDICTS = ("MET", "NOT MET", "TOO FEW")
MAX_MEDIAN_MERGE_WAIT_MIN = 5.0
#: A front run this long after the last one's end, in the same folder, is
#: the same merge's next suite.
SAME_MERGE_GAP_S = 120.0


def default_record() -> Path:
    lock = os.environ.get("DARK_ARMY_SUITE_LOCK")
    folder = Path(lock).parent if lock else Path.home() / ".dark-army"
    return folder / "suite-runs.jsonl"


def default_root() -> Path:
    """The main checkout: the folder holding the common `.git`."""
    here = Path(__file__).resolve().parent.parent
    try:
        done = subprocess.run(
            ["git", "-C", str(here), "rev-parse", "--path-format=absolute", "--git-common-dir"],
            capture_output=True, text=True, timeout=30)
        if done.returncode == 0 and done.stdout.strip():
            return Path(done.stdout.strip()).parent
    except (OSError, subprocess.SubprocessError):
        pass
    return here


def _number(value) -> float:
    return float(value) if isinstance(value, (int, float)) else 0.0


def read_record(path: Path) -> List[dict]:
    rows = []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return rows
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and isinstance(row.get("at"), (int, float)):
            rows.append(row)
    return rows


def read_builds(board: Path, root: Path, since: float) -> List[Tuple[str, float, float]]:
    """(card id, start, finish) of the project's finished cards, oldest finish
    first. The board is opened read-only and never created."""
    uri = "file:%s?mode=ro" % pathname2url(str(board.resolve()))
    db = sqlite3.connect(uri, uri=True)
    try:
        found = db.execute(
            "SELECT id, root, dispatched_at, done_at FROM cards"
            " WHERE column_name = 'done' AND dispatched_at IS NOT NULL"
            " AND done_at IS NOT NULL AND dispatched_at >= ?"
            " ORDER BY done_at", (since,)).fetchall()
    finally:
        db.close()
    wanted = os.path.realpath(str(root))
    return [(str(card), float(start), float(finish))
            for card, where, start, finish in found
            if where and os.path.realpath(where) == wanted and finish > start]


def rows_of(card: str, rows: List[dict], root: Path, start: float, finish: float) -> List[dict]:
    short = re.sub(r"[^a-z0-9]", "", card.lower())[:8]
    folder = os.path.join(os.path.realpath(str(root)), ".worktrees", "card-" + short)
    mine = []
    for row in rows:
        cwd = os.path.realpath(str(row.get("cwd") or ""))
        if cwd != folder and not cwd.startswith(folder + os.sep):
            continue
        end = row["at"] + _number(row.get("wait_s")) + _number(row.get("held_s"))
        if row["at"] <= finish and end >= start:
            mine.append(row)
    return mine


def covered(spans: List[Tuple[float, float]]) -> float:
    """Seconds covered by the spans: two at once count once."""
    total, reached = 0.0, float("-inf")
    for begin, end in sorted(spans):
        if end > reached:
            total += end - max(begin, reached)
            reached = end
    return total


def _end(row: dict) -> float:
    return row["at"] + _number(row.get("wait_s")) + _number(row.get("held_s"))


def _folder(row: dict) -> str:
    """The card folder a row ran in, or its cwd where it names none."""
    cwd = str(row.get("cwd") or "")
    found = re.match(r"^(.*?%s\.worktrees%scard-[^%s]+)" % ((re.escape(os.sep),) * 3), cwd)
    return found.group(1) if found else cwd


def merges_of(rows: List[dict], since: float) -> List[List[dict]]:
    """The front rows from `since`, grouped one list a merge, oldest first."""
    found: List[List[dict]] = []
    last: dict = {}
    front = [r for r in rows if r.get("front") is True and r["at"] >= since]
    for row in sorted(front, key=lambda r: r["at"]):
        group = last.get(_folder(row))
        if group is not None and row["at"] - _end(group[-1]) <= SAME_MERGE_GAP_S:
            group.append(row)
        else:
            group = [row]
            last[_folder(row)] = group
            found.append(group)
    return found


def report_merges(rows: List[dict], since: float, wanted: int) -> int:
    merges = merges_of(rows, since)[:wanted]
    waits = []
    gave_up = 0
    for group in merges:
        waits.append(sum(_number(r.get("wait_s")) for r in group) / 60.0)
        gave_up += any(r.get("ended") == "gave_up" for r in group)
        print("%s  %s  wait %.1f min  %d runs"
              % (os.path.basename(_folder(group[0])),
                 datetime.fromtimestamp(group[0]["at"]).strftime("%d %b %H:%M"),
                 waits[-1], len(group)))
    until = max((_end(r) for g in merges for r in g), default=since)
    ran = [r for r in rows if r.get("front") is not True
           and r.get("ended") not in ("gave_up", "left", "refused")]
    before = [_number(r.get("wait_s")) / 60.0 for r in ran if r["at"] < since]
    after = [r for r in ran if since <= r["at"] <= until]

    print("merges counted: %d of %d  gave up: %d" % (len(merges), wanted, gave_up))
    if waits:
        print("median wait: %.1f min" % statistics.median(waits))
    enough = len(merges) >= wanted and before and after
    if before and after:
        was = statistics.median(before)
        now = statistics.median(_number(r.get("wait_s")) / 60.0 for r in after)
        run = statistics.median(_number(r.get("held_s")) / 60.0 for r in after)
        print("builders' median wait: %.1f min before, %.1f min since (one run: %.1f min)"
              % (was, now, run))
    if not enough:
        verdict = "TOO FEW"
    elif (statistics.median(waits) <= MAX_MEDIAN_MERGE_WAIT_MIN and not gave_up
          and now - was <= run + 1e-9):
        verdict = "MET"
    else:
        verdict = "NOT MET"
    print("merges: %s" % verdict)
    return VERDICTS.index(verdict)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="suite_line_report.py",
                                     description="What the test line cost the latest builds.")
    parser.add_argument("--since", default="", help="ISO time; builds started from then on")
    parser.add_argument("--builds", type=int, default=10)
    parser.add_argument("--merges", type=int, default=None,
                        help="report the first N merges since --since instead")
    parser.add_argument("--root", type=Path, default=None, help="the project's folder")
    parser.add_argument("--record", type=Path, default=None)
    parser.add_argument("--board", type=Path, default=None)
    args = parser.parse_args(argv)
    try:
        since = datetime.fromisoformat(args.since).timestamp() if args.since else 0.0
    except ValueError:
        parser.error("--since is not an ISO time")
    record = args.record or default_record()
    if args.merges is not None:
        return report_merges(read_record(record), since, max(1, args.merges))
    root = args.root or default_root()
    board = args.board or Path.home() / ".dark-army" / "board.db"
    wanted = max(1, args.builds)

    rows = read_record(record)
    try:
        builds = read_builds(board, root, since)
    except (OSError, sqlite3.Error) as err:
        print("cannot read the board (%s)" % err)
        print("test line: TOO FEW")
        return 2

    minutes, waits, last_finish = [], [], 0.0
    for card, start, finish in builds:
        if len(minutes) >= wanted:
            break
        mine = rows_of(card, rows, root, start, finish)
        if not mine:
            print("%s  no record" % card[:8])
            continue
        spans = [(max(start, r["at"]), min(finish, r["at"] + _number(r.get("wait_s"))))
                 for r in mine]
        wait = covered([(a, b) for a, b in spans if b > a]) / 60.0
        minutes.append((finish - start) / 60.0)
        waits.append(wait)
        last_finish = max(last_finish, finish)
        print("%s  %.0f min  wait %.0f min  %d runs" % (card[:8], minutes[-1], wait, len(mine)))

    # The line is shared by the whole Mac, so holds are read from every row.
    window = [r for r in rows if r["at"] >= since and (not last_finish or r["at"] <= last_finish)]
    longest = max([_number(r.get("held_s")) for r in window] or [0.0]) / 60.0
    ended = {reason: 0 for reason in ENDED}
    passed, long_ended = 0, 0.0
    for row in window:
        retried = _number(row.get("tries")) > 1
        reason = row.get("ended")
        if reason in ended:
            ended[reason] += 1
        elif retried:
            ended["stuck"] += 1  # only a stuck run is tried again
        if retried and reason == "own" and row.get("code") == 0:
            passed += 1
        if retried or reason in ENDED:
            long_ended = max(long_ended, _number(row.get("held_s")) / 60.0)

    print("builds counted: %d of %d" % (len(minutes), wanted))
    if minutes:
        print("median wait: %.0f min  median build: %.0f min"
              % (statistics.median(waits), statistics.median(minutes)))
    print("longest hold: %.0f min  (ended or retried: %.0f min)" % (longest, long_ended))
    print("runs ended: %s; retries that passed: %d"
          % (", ".join("%s %d" % (k, ended[k]) for k in ENDED), passed))

    if len(minutes) < wanted:
        verdict = "TOO FEW"
    elif (statistics.median(waits) <= MAX_MEDIAN_WAIT_MIN
          and statistics.median(minutes) <= MAX_MEDIAN_BUILD_MIN
          and long_ended <= MAX_ENDED_HOLD_MIN):
        verdict = "MET"
    else:
        verdict = "NOT MET"
    print("test line: %s" % verdict)
    return VERDICTS.index(verdict)


if __name__ == "__main__":
    sys.exit(main())
