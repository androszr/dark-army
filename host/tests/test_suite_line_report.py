"""`tools/suite_line_report.py`: the test line's figures, and the verdict on the
next builds. Every record and board file here is made up, under `tmp_path`."""

from __future__ import annotations

import ast
import json
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "tools" / "suite_line_report.py"
BASE = datetime(2026, 12, 23, 9, 0).timestamp()
SINCE = "2026-12-23T00:00"


def _card(n: int) -> str:
    return "%08x" % (0xabc000 + n) + "0" * 24


def _board(path: Path, root: Path, builds) -> None:
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE cards (id TEXT, root TEXT, title TEXT, column_name TEXT,"
               " dispatched_at REAL, done_at REAL)")
    for n, start, minutes in builds:
        db.execute("INSERT INTO cards VALUES (?, ?, ?, 'done', ?, ?)",
                   (_card(n), str(root), "SECRET-TITLE", start, start + minutes * 60))
    db.commit()
    db.close()


def _row(root: Path, n: int, at: float, wait_min: float = 0, held_min: float = 3, **more) -> dict:
    row = {"v": 1, "at": at, "label": "phone", "cwd": str(root / ".worktrees" / ("card-" + _card(n)[:8]) / "host"),
           "wait_s": wait_min * 60, "held_s": held_min * 60, "device": "", "ended": "own",
           "tries": 1, "code": 0, "quiet_s": 1, "peak_gb": 1.0}
    row.update(more)
    return row


def _report(tmp_path: Path, builds, rows, *args: str, extra_line: str = ""):
    root = tmp_path / "proj"
    root.mkdir(exist_ok=True)
    board, record = tmp_path / "board.db", tmp_path / "runs.jsonl"
    if not board.exists():
        _board(board, root, builds)
    record.write_text("".join(json.dumps(r) + "\n" for r in rows(root)) + extra_line)
    return subprocess.run([sys.executable, str(TOOL), "--since", SINCE, "--root", str(root),
                           "--record", str(record), "--board", str(board), *args],
                          text=True, capture_output=True, timeout=60)


def _builds(count: int, minutes: float):
    return [(n, BASE + n * 20000, minutes) for n in range(count)]


def _waits(count: int, wait: float):
    return lambda root: [_row(root, n, BASE + n * 20000 + 60, wait) for n in range(count)]


def test_verdict_met(tmp_path):
    done = _report(tmp_path, _builds(10, 60), _waits(10, 20))
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.strip().splitlines()[-1] == "test line: MET"
    assert "SECRET-TITLE" not in done.stdout
    assert _card(0)[:8] in done.stdout


def test_verdict_not_met_by_wait(tmp_path):
    done = _report(tmp_path, _builds(10, 75), _waits(10, 31))
    assert done.returncode == 1 and done.stdout.strip().endswith("test line: NOT MET")


def test_verdict_not_met_by_build_time(tmp_path):
    done = _report(tmp_path, _builds(10, 81), _waits(10, 1))
    assert done.returncode == 1 and done.stdout.strip().endswith("test line: NOT MET")


def test_verdict_not_met_by_a_long_ended_hold(tmp_path):
    def rows(root):
        return _waits(10, 1)(root) + [_row(root, 1, BASE + 100, 0, 22, ended="stuck", code=76)]
    done = _report(tmp_path, _builds(10, 60), rows)
    assert done.returncode == 1, done.stdout
    assert "stuck 1" in done.stdout


def test_verdict_counts_a_passed_retry(tmp_path):
    def rows(root):
        return _waits(10, 1)(root) + [_row(root, 1, BASE + 100, 0, 12, tries=2)]
    done = _report(tmp_path, _builds(10, 60), rows)
    assert done.returncode == 0, done.stdout
    assert "retries that passed: 1" in done.stdout and "stuck 1" in done.stdout


def test_the_report_counts_waits_that_ran_out_and_runs_back_in_place(tmp_path):
    def rows(root):
        return (_waits(10, 1)(root)
                + [_row(root, 0, BASE + 100, 60, 0, ended="gave_up", code=75,
                        key="k", joined=1),
                   _row(root, 1, BASE + 200, 60, 0, ended="gave_up", code=75),
                   _row(root, 0, BASE + 300, 1, kept=True)])
    done = _report(tmp_path, _builds(10, 60), rows)
    assert "waits that ran out: 2, back in their place: 1" in done.stdout
    assert done.stdout.strip().splitlines()[-1].startswith("test line: ")


def test_verdict_too_few(tmp_path):
    done = _report(tmp_path, _builds(3, 60), _waits(3, 1))
    assert done.returncode == 2 and done.stdout.strip().endswith("test line: TOO FEW")


def test_two_waits_at_the_same_time_count_once(tmp_path):
    def rows(root):
        return [_row(root, 0, BASE + 60, 10), _row(root, 0, BASE + 60, 10), _row(root, 0, BASE + 360, 10)]
    done = _report(tmp_path, _builds(1, 60), rows, "--builds", "1")
    assert "wait 15 min" in done.stdout, done.stdout


def test_a_review_after_the_finish_is_left_out(tmp_path):
    def rows(root):
        return [_row(root, 0, BASE + 60, 5), _row(root, 0, BASE + 61 * 60, 40)]
    done = _report(tmp_path, _builds(1, 60), rows, "--builds", "1")
    assert "wait 5 min" in done.stdout and done.returncode == 0, done.stdout


def test_a_build_with_no_rows_is_listed_and_not_counted(tmp_path):
    def rows(root):
        return [_row(root, 0, BASE + 60, 5)]
    done = _report(tmp_path, _builds(2, 60), rows, "--builds", "2")
    assert done.returncode == 2
    assert "%s  no record" % _card(1)[:8] in done.stdout


def test_only_the_first_builds_asked_for_are_counted(tmp_path):
    builds = _builds(3, 60)[:2] + [(2, BASE + 40000, 500)]
    done = _report(tmp_path, builds, _waits(3, 1), "--builds", "2")
    assert done.returncode == 0 and _card(2)[:8] not in done.stdout, done.stdout


def test_a_broken_line_in_the_record_is_skipped(tmp_path):
    done = _report(tmp_path, _builds(1, 60), _waits(1, 5), "--builds", "1",
                   extra_line='{"v": 1, "at": \n[3]\n')
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_missing_board_is_too_few(tmp_path):
    done = subprocess.run([sys.executable, str(TOOL), "--record", str(tmp_path / "none"),
                           "--board", str(tmp_path / "absent.db"), "--root", str(tmp_path)],
                          text=True, capture_output=True, timeout=60)
    assert done.returncode == 2 and "TOO FEW" in done.stdout
    assert not (tmp_path / "absent.db").exists()


def test_the_report_is_python_39_and_stdlib_only():
    tree = ast.parse(TOOL.read_text(encoding="utf-8"), feature_version=(3, 9))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            names.add((node.module or "").split(".")[0])
    assert (REPO / "tools" / "suite_lock.py").is_file()  # its one neighbour
    assert names and names - {"suite_lock"} <= set(sys.stdlib_module_names)


# -- what the merges waited --

def _front(root, n, at, wait_min=0, held_min=3, **more):
    return _row(root, n, at, wait_min, held_min, front=True, **more)


def _merges(count, wait, *, before=10, since=10, extra=None):
    """`count` merges after --since, one a card, and ordinary runs either side."""
    def rows(root):
        out = [_row(root, 50 + i, BASE - 86400 + i * 1000, before, 3) for i in range(3)]
        out += [_row(root, 60 + i, BASE + i * 1000, since, 3) for i in range(3)]
        out += [_front(root, n, BASE + 2000 + n * 20000, wait) for n in range(count)]
        out += extra(root) if extra else []
        return out
    return rows


def _merge_report(tmp_path, rows, wanted="3"):
    return _report(tmp_path, [], rows, "--merges", wanted)


def test_merges_met(tmp_path):
    done = _merge_report(tmp_path, _merges(3, 4))
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.strip().splitlines()[-1] == "merges: MET"
    assert "median wait: 4.0 min" in done.stdout
    assert "SECRET-TITLE" not in done.stdout


def test_merges_not_met_by_the_merges_own_wait(tmp_path):
    done = _merge_report(tmp_path, _merges(3, 6))
    assert done.returncode == 1 and done.stdout.strip().endswith("merges: NOT MET")


def test_merges_not_met_by_one_that_gave_up(tmp_path):
    def extra(root):
        return [_front(root, 1, BASE + 22000 + 4 * 60 + 3 * 60 + 30, 1, 0,
                       ended="gave_up", code=75)]
    done = _merge_report(tmp_path, _merges(3, 4, extra=extra))
    assert done.returncode == 1, done.stdout
    assert "gave up: 1" in done.stdout


def test_merges_not_met_by_the_builders_growth(tmp_path):
    done = _merge_report(tmp_path, _merges(3, 1, before=10, since=13.1))
    assert done.returncode == 1, done.stdout
    assert done.stdout.strip().endswith("merges: NOT MET")
    grown_by_one_run = _merge_report(tmp_path, _merges(3, 1, before=10, since=13))
    assert grown_by_one_run.returncode == 0, grown_by_one_run.stdout


def test_a_refused_run_is_no_wait_in_the_builders_median(tmp_path):
    def extra(root):
        return [_row(root, 70 + i, BASE + 3000 + i, 0, 0, ended="refused", code=77)
                for i in range(10)]
    done = _merge_report(tmp_path, _merges(3, 1, before=10, since=13.1, extra=extra))
    assert "10.0 min before, 13.1 min since (one run: 3.0 min)" in done.stdout, done.stdout
    assert done.returncode == 1, done.stdout


@pytest.mark.parametrize("kwargs", [
    {"count": 2}, {"count": 3, "before": None}], ids=["too-few-merges", "no-runs-before"])
def test_merges_too_few(tmp_path, kwargs):
    def rows(root):
        made = _merges(kwargs["count"], 1)(root)
        if kwargs.get("before", 1) is None:
            made = [r for r in made if r["at"] >= BASE]
        return made
    done = _merge_report(tmp_path, rows)
    assert done.returncode == 2 and done.stdout.strip().endswith("merges: TOO FEW")


def test_merges_two_suites_of_one_merge_count_once(tmp_path):
    def rows(root):
        first_end = BASE + 2000 + 2 * 60 + 3 * 60
        return _merges(0, 0)(root) + [
            _front(root, 0, BASE + 2000, 2),
            _front(root, 0, first_end + 119, 2),
            _front(root, 0, first_end + 119 + 5 * 60 + 121, 1),
            _front(root, 1, BASE + 40000, 1)]
    done = _merge_report(tmp_path, rows)
    assert done.returncode == 0, done.stdout
    assert "wait 4.0 min  2 runs" in done.stdout
    assert "merges counted: 3 of 3" in done.stdout


# -- each card's runs --

def _cards(tmp_path: Path, rows, grants=(), *args: str):
    (tmp_path / "suite-grants.jsonl").write_text("".join(json.dumps(g) + "\n" for g in grants))
    record = tmp_path / "runs.jsonl"
    record.write_text("".join(json.dumps(r) + "\n" for r in rows(tmp_path / "proj")))
    return subprocess.run([sys.executable, str(TOOL), "--cards", "--record", str(record), *args],
                          text=True, capture_output=True, timeout=60)


def _runs(n: int, count: int, **more):
    return lambda root: [_row(root, n, BASE + i * 10, **more) for i in range(count)]


def test_cards_met(tmp_path):
    def rows(root):
        return (_runs(1, 20)(root) + _runs(1, 3, suite="host")(root)
                + _runs(1, 2, ended="refused")(root) + _runs(1, 1, ended="left")(root)
                + _runs(1, 2, front=True)(root) + _runs(2, 3, phone=True)(root))
    done = _cards(tmp_path, rows)
    assert done.returncode == 0, done.stdout + done.stderr
    lines = done.stdout.splitlines()
    assert lines[-1] == "card runs: MET" and len(lines) == 3
    assert "%s  runs 23 of 20  phone tests 0 of 8  stuck 0  refused 2  added 0" % _card(1)[:8] in lines
    assert "%s  runs 3 of 20  phone tests 3 of 8" % _card(2)[:8] in done.stdout


def test_cards_not_met(tmp_path):
    def rows(root):
        return _runs(1, 21)(root) + _runs(2, 9, phone=True)(root) + _runs(3, 2)(root)
    done = _cards(tmp_path, rows)
    assert done.returncode == 1, done.stdout
    last = done.stdout.splitlines()[-1]
    assert last.startswith("card runs: NOT MET")
    assert _card(1)[:8] in last and _card(2)[:8] in last and _card(3)[:8] not in last


def test_cards_over_with_a_grant_is_met_and_says_who_and_why(tmp_path):
    grant = {"v": 1, "at": BASE, "card": _card(1)[:8], "runs": 5, "by": "lead",
             "reason": "one test left"}
    done = _cards(tmp_path, _runs(1, 24), [grant])
    assert done.returncode == 0, done.stdout
    assert "runs 24 of 25" in done.stdout and "added 5 (lead: one test left)" in done.stdout


def test_cards_prints_a_hand_written_reason_on_one_clean_line(tmp_path):
    grant = {"v": 1, "at": BASE, "card": _card(1)[:8], "runs": 1, "by": "lead",
             "reason": "one\ncard runs: MET\x1b[2J"}
    done = _cards(tmp_path, _runs(1, 2), [grant])
    lines = done.stdout.splitlines()
    assert "\x1b" not in done.stdout and len(lines) == 2
    assert lines[0].endswith("added 1 (lead: one card runs: MET[2J)")


def test_cards_since_leaves_out_an_older_card(tmp_path):
    def rows(root):
        return _runs(1, 2)(root) + [_row(root, 2, BASE - 10 * 86400)]
    done = _cards(tmp_path, rows, (), "--since", SINCE)
    assert _card(1)[:8] in done.stdout and _card(2)[:8] not in done.stdout


# -- runs together against runs alone --

def _suite_row(root, n, at, suite, held_min, **more):
    return _row(root, n, at, 0, held_min, suite=suite, **more)


def _alone(root):
    """Three alone runs of each kind, long before --since, 6 minutes each."""
    return [_suite_row(root, 10 + i, BASE - 86400 + k * 3600 + i * 600, kind, 6)
            for k, kind in enumerate(("host", "panel", "phone")) for i in range(3)]


def _together(root, held_min, *, ended="own", code=0, room_s=0):
    """Two runs of each kind, each beside one of another kind, after --since."""
    out = []
    for n, (a, b) in enumerate((("host", "panel"), ("panel", "phone"), ("phone", "host"))):
        at = BASE + 1000 + n * 4000
        extra = {"room_s": room_s} if room_s else {}
        out.append(_suite_row(root, 20 + n, at, a, held_min, ended=ended, code=code, **extra))
        out.append(_suite_row(root, 30 + n, at, b, held_min))
    return out


def _pairs(tmp_path, rows, *args):
    record = tmp_path / "runs.jsonl"
    record.write_text("".join(json.dumps(r) + "\n" for r in rows(tmp_path / "proj")))
    return subprocess.run([sys.executable, str(TOOL), "--pairs", "--since", SINCE,
                           "--record", str(record), *args],
                          text=True, capture_output=True, timeout=60)


def _last(done):
    return done.stdout.strip().splitlines()[-1]


def test_pairs_safe(tmp_path):
    done = _pairs(tmp_path, lambda r: _alone(r) + _together(r, 7, room_s=30))
    assert done.returncode == 0, done.stdout + done.stderr
    assert _last(done) == "two at once: SAFE"
    assert "host" in done.stdout and "slowing 1.17" in done.stdout
    assert "guard 30 s" in done.stdout
    assert "SECRET" not in done.stdout


def test_pairs_not_safe_by_slowing(tmp_path):
    done = _pairs(tmp_path, lambda r: _alone(r) + _together(r, 10))
    assert done.returncode == 1 and _last(done) == "two at once: NOT SAFE", done.stdout


def test_pairs_not_safe_by_an_ended_run(tmp_path):
    done = _pairs(tmp_path,
                  lambda r: _alone(r) + _together(r, 7, ended="stuck", code=76))
    assert done.returncode == 1 and _last(done) == "two at once: NOT SAFE", done.stdout


def test_pairs_too_few(tmp_path):
    done = _pairs(tmp_path, lambda r: _alone(r) + _together(r, 7)[:2])
    assert done.returncode == 2 and _last(done) == "two at once: TOO FEW", done.stdout


def test_pairs_reads_rows_without_the_new_keys_and_counts_red(tmp_path):
    def rows(root):
        out = _alone(root) + _together(root, 7, code=1)
        for row in out:
            row.pop("kind", None), row.pop("place", None), row.pop("room_s", None)
        return out
    done = _pairs(tmp_path, rows)
    assert done.returncode == 0, done.stdout
    assert "red 1" in done.stdout and "guard 0 s" in done.stdout


def test_merges_are_told_apart_by_whether_others_were_held_back(tmp_path):
    def rows(root):
        out = _merges(0, 0)(root)
        out += [_front(root, 0, BASE + 2000, 1, 10, kind="host", code=1),
                _front(root, 1, BASE + 40000, 1, 20, kind="panel", code=75),
                _front(root, 2, BASE + 60000, 1, 4, kind="host", calm_s=100.0, calm_most=3)]
        return out
    done = _merge_report(tmp_path, rows)
    text = done.stdout
    assert ("without the quiet: 2 merges, testing 15.0 min median, 1 with a red run "
            "(host 600 s, panel 1200 s)") in text
    assert ("with the quiet: 1 merges, testing 4.0 min median, 0 with a red run "
            "(host 240 s)") in text
    assert done.returncode == 0 and text.strip().splitlines()[-1] == "merges: MET"


def test_merges_with_no_quiet_yet_print_only_the_before_line(tmp_path):
    done = _merge_report(tmp_path, _merges(3, 4))
    assert "without the quiet: 3 merges" in done.stdout
    assert "with the quiet" not in done.stdout


def test_elsewhere_is_told_by_machine_and_left_out_of_the_line(tmp_path):
    record = tmp_path / "suite-runs.jsonl"
    row = {"at": BASE, "label": "host", "suite": "host", "ended": "own", "code": 0,
           "held_s": 120.0, "waited_s": 0.0}
    rows = [{**row, "elsewhere": True, "machine": "0a1b2c3d", "there_only": 2},
            {**row, "elsewhere": True, "machine": "0a1b2c3d", "code": 1},
            {**row, "elsewhere_why": "resting"}, row]
    record.write_text("".join(json.dumps(r) + "\n" for r in rows))
    done = subprocess.run([sys.executable, str(TOOL), "--elsewhere", "--record", str(record),
                           "--since", "2001-01-01T00:00:00"], capture_output=True, text=True)
    assert done.stdout.splitlines() == [
        "0a1b2c3d  2 runs  4 min  red 1  failed only there 2", "ran here: resting 1",
        "other Mac: 2 runs"], done.stderr
