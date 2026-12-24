"""`tools/checks_report.py`: whether the leaner checks kept their promise over
the next 20 finished builds, and which part to turn back if they did not.

Every case runs on a throwaway repository, board and records.
"""
from __future__ import annotations

import ast
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "tools/checks_report.py"
SINCE = "2027-01-01T00:00:00"
T0 = 1_800_000_000  # 2027-01-15, after SINCE


def _git(cwd: Path, *args: str, when: int = T0) -> str:
    env = dict(os.environ, GIT_AUTHOR_DATE=f"{when} +0000", GIT_COMMITTER_DATE=f"{when} +0000")
    return subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "-c", "maintenance.auto=false", *args],
        cwd=cwd, check=True, capture_output=True, text=True, env=env).stdout


def _id(n: int) -> str:
    return "%08x%s" % (0xabc00000 + n, "0" * 24)


class World:
    def __init__(self, tmp: Path):
        self.root = tmp / "repo"
        self.root.mkdir()
        self.runs = tmp / "ship-runs.jsonl"
        self.record = tmp / "suite-runs.jsonl"
        self.board = tmp / "board.db"
        self.n = 0
        _git(self.root, "init", "-q", "-b", "main", ".")
        (self.root / "a.txt").write_text("a\n", encoding="utf-8")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-qm", "init")
        self.runs.write_text("", encoding="utf-8")
        self.record.write_text("", encoding="utf-8")
        db = sqlite3.connect(self.board)
        db.execute("CREATE TABLE cards (id TEXT, root TEXT, column_name TEXT,"
                   " dispatched_at REAL, done_at REAL, title TEXT)")
        db.execute("CREATE TABLE card_run_steps (card_id TEXT, session_id TEXT, ts REAL,"
                   " step TEXT, verdict TEXT, round INTEGER, cause TEXT, reason TEXT,"
                   " repairs INTEGER, gate_attempts INTEGER)")
        db.commit()
        db.close()

    def card(self, *, full=1, red=False, integration="skipped", fixes=1, merged=True,
             recorded=True, start=None, lane=False) -> str:
        self.n += 1
        card = _id(self.n)
        short = card[:8]
        start = T0 + 1000 * self.n if start is None else start
        done = start + 500
        folder = os.path.join(os.path.realpath(self.root), ".worktrees", "card-" + short)
        db = sqlite3.connect(self.board)
        db.execute("INSERT INTO cards VALUES (?,?,?,?,?,?)",
                   (card, str(self.root), "done", start, done, "A secret title"))
        if integration:
            db.execute("INSERT INTO card_run_steps VALUES (?,?,?,?,?,?,?,?,?,?)",
                       (card, "s", start, "integration", integration, 0, "",
                        "fast_lane" if lane else "", None, None))
        db.execute("INSERT INTO card_run_steps VALUES (?,?,?,?,?,?,?,?,?,?)",
                   (card, "s", start + 1, "verify", "block" if red else "pass", 1, "", "", None, None))
        db.commit()
        db.close()
        if recorded:
            with open(self.runs, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"v": 1, "at": done, "root": folder,
                                     "gate_attempts": {"pytest-full": full}}) + "\n")
        with open(self.record, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"v": 1, "at": start + 10, "label": "pytest-full",
                                 "cwd": folder + "/host", "wait_s": 0, "held_s": 60,
                                 "ended": "own", "tries": 1, "code": 1 if red else 0}) + "\n")
        branch = "card/" + short
        _git(self.root, "checkout", "-qb", branch)
        for i in range(fixes):
            (self.root / f"{short}-{i}.txt").write_text("x\n", encoding="utf-8")
            _git(self.root, "add", "-A")
            _git(self.root, "commit", "-qm", "work %d" % i)
        _git(self.root, "checkout", "-q", "main")
        if merged:
            _git(self.root, "merge", "-q", "--no-ff", "-m", f"Merge {branch}: a thing", branch)
        return card

    def report(self, *args: str, since: "str | None" = SINCE):
        argv = [sys.executable, str(TOOL), "--root", str(self.root), "--runs", str(self.runs),
                "--record", str(self.record), "--board", str(self.board)]
        if since:
            argv += ["--since", since]
        done = subprocess.run(argv + list(args), capture_output=True, text=True, timeout=120)
        assert "secret title" not in done.stdout
        return done.returncode, done.stdout.splitlines()


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def _met(world, n=4, **changed):
    for i in range(n):
        kw = dict(full=1, integration="pass" if i == 0 else "skipped")
        kw.update(changed)
        world.card(**kw)


def test_the_promise_kept_is_met(world):
    _met(world)
    code, out = world.report("--builds", "4")
    assert out[-1] == "checks: MET" and code == 0, out
    text = "\n".join(out)
    assert "builds counted: 4 of 4" in text and "mean 1.0" in text


@pytest.mark.parametrize("change, figure, advice", [
    (dict(full=2), "whole runs a build", "step 1"),
    (dict(red=True), "builds with a red whole run", "step 1"),
    (dict(integration="warn"), "integration review ran", "step 3 floors"),
    (dict(fixes=3), "fix commits", "looks door first"),
], ids=["whole-runs", "red-runs", "integration", "fix-commits"])
def test_each_line_past_names_what_to_turn_back(world, change, figure, advice):
    _met(world, **change)
    code, out = world.report("--builds", "4")
    assert out[-1] == "checks: NOT MET" and code == 1, out
    past = [l for l in out if l.startswith("past: ")]
    assert any(figure in l and advice in l for l in past), out


def test_too_few_builds(world):
    _met(world, n=2)
    code, out = world.report("--builds", "4")
    assert out[-1] == "checks: TOO FEW" and code == 2, out


def test_no_record_takes_no_place_among_the_counted(world):
    lost = world.card(recorded=False)
    _met(world, n=2)
    code, out = world.report("--builds", "2")
    assert f"{lost[:8]}  no record" in out and "builds counted: 2 of 2" in out, out


def test_a_card_dispatched_before_since_and_an_unmerged_one_are_left_out(world):
    early = world.card(start=1_700_000_000)
    unmerged = world.card(merged=False)
    _met(world, n=2)
    code, out = world.report("--builds", "2")
    text = "\n".join(out)
    assert early[:8] not in text and unmerged[:8] not in text, out
    assert "builds counted: 2 of 2" in text


def test_missing_files_are_too_few(world):
    _met(world)
    world.board.unlink()
    code, out = world.report("--builds", "4")
    assert code == 2 and out[-1] == "checks: TOO FEW", out
    assert not world.board.exists()
    world.runs.unlink()
    world.record.unlink()
    assert world.report()[1][-1] == "checks: TOO FEW"
    assert not world.runs.exists() and not world.record.exists()


def test_with_no_commit_of_the_tool_on_main_it_is_too_few(world):
    _met(world)
    code, out = world.report("--builds", "4", since=None)
    assert code == 2 and out[-1] == "checks: TOO FEW", out


def test_since_defaults_to_when_the_tool_reached_main(world):
    early = world.card(start=T0 - 5000)
    (world.root / "tools").mkdir()
    shutil.copy(TOOL, world.root / "tools/checks_report.py")
    _git(world.root, "add", "-A")
    _git(world.root, "commit", "-qm", "tool", when=T0)
    _met(world)
    code, out = world.report("--builds", "4", since=None)
    assert out[-1] == "checks: MET", out
    assert early[:8] not in "\n".join(out)


def test_no_integration_report_at_all_is_too_few(world):
    _met(world, integration="")
    code, out = world.report("--builds", "4")
    assert code == 2 and out[-1] == "checks: TOO FEW", out


def test_the_inputs_are_left_as_they_were(world):
    _met(world)
    files = [world.board, world.runs, world.record]
    before = [f.read_bytes() for f in files]
    head = _git(world.root, "rev-parse", "HEAD")
    world.report("--builds", "4")
    assert [f.read_bytes() for f in files] == before
    assert _git(world.root, "rev-parse", "HEAD") == head
    assert _git(world.root, "status", "--porcelain") == ""


def test_the_report_is_stdlib_only_and_parses_as_python_39():
    tree = ast.parse(TOOL.read_text(encoding="utf-8"), feature_version=(3, 9))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module]
        else:
            continue
        for name in names:
            top = name.split(".")[0]
            assert top in sys.stdlib_module_names or top == "suite_line_report", name
