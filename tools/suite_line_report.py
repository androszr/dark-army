#!/usr/bin/env python3
"""suite_line_report.py: what the test line cost the latest builds.

    python3 tools/suite_line_report.py [--since ISO] [--builds 10]
        [--root PATH] [--record FILE] [--board FILE]
    python3 tools/suite_line_report.py --merges 10 --since ISO [--record FILE]
    python3 tools/suite_line_report.py --cards [--since ISO] [--record FILE]
    python3 tools/suite_line_report.py --pairs [--since ISO] [--record FILE]
    python3 tools/suite_line_report.py --elsewhere [--since ISO] [--record FILE]

Reads the line's record (`suite-runs.jsonl`, written by `tools/suite_lock.py`)
and, read-only, the board's finished cards of one project. Prints one line a
build, the medians, the longest hold, the ended runs, how many waits ran out
and how many runs came back to their place, and a verdict: `test line:
MET` (exit 0), `NOT MET` (1) or `TOO FEW` (2). No title and no command is
printed.

A build's wait is the time covered by the waits of the rows from its card
folder between its start and its finish. A build with no rows (an older folder)
is listed as `no record` and not counted.

With `--merges N` it reads the record alone and reports the first N merges
since `--since` (the `front` rows `tools/landing_check.py` leaves, one merge a
card folder while the next run starts within 120 s of the last one's end):
`merges: MET` (exit 0), `NOT MET` (1) or `TOO FEW` (2).

With `--cards` it reads the record and the grants beside it and prints, per card
with a row since `--since`, the runs and phone tests it has used (over the whole
record), stuck ends, refusals and added runs with who and why. It ends `card
runs: MET` (exit 0), or `NOT MET` (1) naming each card with more ordinary runs
(not a whole suite) than its allowance.

With `--pairs` it reads the record alone and compares the whole suites of each
kind run alone (no other run on the line at the same time, past a few seconds
of the record's own skew; from the whole record) with those run together (from `--since`, at least half their held time
beside another row): medians, red and ended runs, seconds the room guard held,
and the slowing `O / (A - H + O)` (O the overlapped seconds, H the held, A the
alone median). It ends `two at once: SAFE` (0), `NOT SAFE` (1: a kind's median
slowing over 1.5, or a run together ended by the line) or `TOO FEW` (2).

With `--elsewhere` it reads the record alone: per other Mac (by its id) the runs
finished there, their minutes and the tests that failed only there, then how
many whole runs stayed here and why. Such a run held no place here, so the
other reports leave its time out. It ends `other Mac: <n> runs` (exit 0).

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

import suite_lock  # beside this file: the allowance's own numbers and count

MAX_MEDIAN_WAIT_MIN = 30.0
MAX_MEDIAN_BUILD_MIN = 80.0
MAX_ENDED_HOLD_MIN = 21.0
ENDED = ("stuck", "over_time", "memory")
VERDICTS = ("MET", "NOT MET", "TOO FEW")
PAIR_VERDICTS = ("SAFE", "NOT SAFE", "TOO FEW")
PAIR_KINDS = suite_lock.KINDS
MAX_SLOWING = 1.5
MIN_TOGETHER = 2
MIN_ALONE = 3
#: A row's turn is dated from the start of the tool, not of its wait, so two
#: runs that took turns can seem to meet for a few seconds. That is alone.
ALONE_SLACK_S = 30.0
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


def _report_quiet(merges: List[List[dict]]) -> None:
    """Testing time and red runs of the merges tested without and with the other
    cards held back (a row with `calm_s`). It changes no verdict."""
    for name, group_has in (("without the quiet", False), ("with the quiet", True)):
        chosen = [g for g in merges if any("calm_s" in r for r in g) is group_has]
        if not chosen:
            continue
        ran = [[r for r in g if r.get("ended") not in suite_lock.NOT_RUN] for g in chosen]
        testing = [sum(_number(r.get("held_s")) for r in g) / 60.0 for g in ran]
        red = sum(any(r.get("ended") == "own" and r.get("code") not in (0, 75, 76)
                      for r in g) for g in ran)
        kinds: dict = {}
        for g in ran:
            for r in g:
                if r.get("kind") in suite_lock.KINDS:
                    kinds.setdefault(r["kind"], []).append(_number(r.get("held_s")))
        each = ", ".join("%s %.0f s" % (k, statistics.median(kinds[k]))
                         for k in suite_lock.KINDS if k in kinds)
        print("%s: %d merges, testing %.1f min median, %d with a red run%s"
              % (name, len(chosen), statistics.median(testing), red,
                 " (%s)" % each if each else ""))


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
           and r.get("ended") not in suite_lock.NOT_RUN]
    before = [_number(r.get("wait_s")) / 60.0 for r in ran if r["at"] < since]
    after = [r for r in ran if since <= r["at"] <= until]

    print("merges counted: %d of %d  gave up: %d" % (len(merges), wanted, gave_up))
    if waits:
        print("median wait: %.1f min" % statistics.median(waits))
    _report_quiet(merges)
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


def report_cards(rows: List[dict], folder: Path, since: float) -> int:
    cards: dict = {}
    for row in sorted(rows, key=lambda r: r["at"]):
        card = suite_lock.card_of(str(row.get("cwd") or ""))
        if card and row.get("front") is not True and _end(row) >= since:
            cards.setdefault(card, None)
    over = []
    for card in cards:
        mine = [r for r in rows
                if suite_lock.card_of(str(r.get("cwd") or "")) == card
                and r.get("front") is not True]
        tally = suite_lock.card_tally(folder, card, rows=mine)
        # The tally of the ordinary rows alone: whole suites may pass the limit.
        plain = suite_lock.card_tally(folder, card, rows=[r for r in mine if not r.get("suite")])
        grants = suite_lock.read_grants(folder, card)
        allowed = suite_lock.CARD_RUNS + tally["added"]
        phones = suite_lock.CARD_PHONE_RUNS + tally["added"]
        why = "; ".join(suite_lock.one_line("%s: %s" % (g.get("by"), g.get("reason")))
                        for g in grants)
        print("%s  runs %d of %d  phone tests %d of %d  stuck %d  refused %d  added %d%s"
              % (card, tally["runs"], allowed, tally["phone"], phones,
                 sum(r.get("ended") == "stuck" for r in mine),
                 sum(r.get("ended") == "refused" for r in mine),
                 tally["added"], " (%s)" % why if why else ""))
        if plain["runs"] > allowed or plain["phone"] > phones:
            over.append("%s (%d ordinary runs of %d, %d phone of %d)"
                        % (card, plain["runs"], allowed, plain["phone"], phones))
    print("card runs: NOT MET \u2014 %s" % ", ".join(over) if over else "card runs: MET")
    return 1 if over else 0


def _span_of(row: dict) -> Tuple[float, float]:
    begin = row["at"] + _number(row.get("wait_s"))
    return begin, begin + _number(row.get("held_s"))


def overlapped(row: dict, others: List[dict]) -> float:
    """Seconds of this row's turn spent beside another row's."""
    begin, end = _span_of(row)
    spans = []
    for other in others:
        if other is row:
            continue
        a, b = _span_of(other)
        a, b = max(a, begin), min(b, end)
        if b > a:
            spans.append((a, b))
    return covered(spans)


def slowing(alone: float, held: float, beside: float) -> float:
    """How much slower it ran while overlapped: alone it needs `alone` seconds
    of work, of which `held - beside` were done at full speed."""
    left = alone - held + beside
    if beside <= 0:
        return 1.0
    return beside / left if left > 0 else float("inf")


def report_pairs(rows: List[dict], since: float) -> int:
    ran = [r for r in rows if r.get("ended") not in suite_lock.NOT_RUN
           and _number(r.get("held_s")) > 0]
    beside = {id(r): overlapped(r, ran) for r in ran}
    unsafe = few = False
    for kind in PAIR_KINDS:
        mine = [r for r in ran if r.get("suite") == kind]
        alone = [_number(r.get("held_s")) for r in mine
                 if beside[id(r)] <= ALONE_SLACK_S and r.get("ended") == "own"
                 and not suite_lock._turned_back(r)]
        together = [r for r in mine if r["at"] >= since
                    and beside[id(r)] >= _number(r.get("held_s")) / 2.0]
        ended = sum(1 for r in together
                    if r.get("ended") in ENDED or _number(r.get("tries")) > 1)
        own = [r for r in together if r.get("ended") == "own"
               and not suite_lock._turned_back(r)]
        red = sum(1 for r in own if suite_lock._test_failure(r))
        guard = sum(_number(r.get("room_s")) for r in rows
                    if r.get("suite") == kind and r["at"] >= since)
        base = statistics.median(alone) if alone else 0.0
        factor = None
        if base and own:
            factor = statistics.median(
                slowing(base, _number(r.get("held_s")), beside[id(r)]) for r in own)
        unsafe = unsafe or bool(ended)
        if len(own) < MIN_TOGETHER or len(alone) < MIN_ALONE:
            few = True
        elif factor is not None and factor > MAX_SLOWING:
            unsafe = True
        print("%-5s  alone %d, median %.0f s  together %d, median %.0f s  slowing %s  "
              "red %d  ended %d  guard %.0f s"
              % (kind, len(alone), base, len(together),
                 statistics.median([_number(r.get("held_s")) for r in together]) if together
                 else 0.0,
                 "%.2f" % factor if factor is not None else "unknown", red, ended, guard))
    verdict = "NOT SAFE" if unsafe else "TOO FEW" if few else "SAFE"
    print("two at once: %s" % verdict)
    return PAIR_VERDICTS.index(verdict)


def _held_here(rows: List[dict]) -> List[dict]:
    """The rows that stood in this Mac's line, a whole run's few red classes left
    out: their minutes are no suite's."""
    return [r for r in rows if r.get("elsewhere") is not True and r.get("few") is not True]


def report_elsewhere(rows: List[dict], since: float) -> int:
    there: dict = {}
    here: dict = {}
    for row in rows:
        if row["at"] < since:
            continue
        if row.get("elsewhere") is True and row.get("ended") == "own":
            there.setdefault(str(row.get("machine") or "")[:8], []).append(row)
        elif isinstance(row.get("elsewhere_why"), str) and row["elsewhere_why"]:
            why = suite_lock.one_line(row["elsewhere_why"])[:20]
            here[why] = here.get(why, 0) + 1
    for machine, mine in sorted(there.items()):
        print("%s  %d runs  %.0f min  red %d  failed only there %d"
              % (machine, len(mine), sum(_number(r.get("held_s")) for r in mine) / 60.0,
                 sum(r.get("code") != 0 for r in mine),
                 sum(int(_number(r.get("there_only"))) for r in mine)))
    for why, count in sorted(here.items()):
        print("ran here: %s %d" % (why, count))
    print("other Mac: %d runs" % sum(map(len, there.values())))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="suite_line_report.py",
                                     description="What the test line cost the latest builds.")
    parser.add_argument("--since", default="", help="ISO time; builds started from then on")
    parser.add_argument("--builds", type=int, default=10)
    parser.add_argument("--merges", type=int, default=None,
                        help="report the first N merges since --since instead")
    parser.add_argument("--cards", action="store_true",
                        help="report each card's test runs against its allowance instead")
    parser.add_argument("--pairs", action="store_true",
                        help="compare whole suites run together with runs alone")
    parser.add_argument("--elsewhere", action="store_true",
                        help="report the whole runs tested on another Mac instead")
    parser.add_argument("--root", type=Path, default=None, help="the project's folder")
    parser.add_argument("--record", type=Path, default=None)
    parser.add_argument("--board", type=Path, default=None)
    args = parser.parse_args(argv)
    try:
        since = datetime.fromisoformat(args.since).timestamp() if args.since else 0.0
    except ValueError:
        parser.error("--since is not an ISO time")
    record = args.record or default_record()
    if args.elsewhere:
        return report_elsewhere(read_record(record), since)
    if args.pairs:
        return report_pairs(_held_here(read_record(record)), since)
    if args.cards:
        return report_cards(read_record(record), record.parent, since)
    if args.merges is not None:
        return report_merges(_held_here(read_record(record)), since, max(1, args.merges))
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
    window = [r for r in _held_here(rows) if r["at"] >= since and (not last_finish or r["at"] <= last_finish)]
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
    print("waits that ran out: %d, back in their place: %d"
          % (sum(r.get("ended") == "gave_up" for r in window),
             sum(r.get("kept") is True for r in window)))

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
