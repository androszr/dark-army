"""The full run of every test (`tools/full_run.py`), what a release may ask of
it, and the night chore that starts it (docs/maintenance-runs.md). Nothing
here runs a suite: the check is a stub and the repositories are throwaway."""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from dark_army_daemon import board, maintenance, merges, paths

from tests.test_maintenance_runs import NIGHT, _daemon, env  # noqa: F401

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "full_run_tool", REPO / "tools/full_run.py")
fr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fr)


def _git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True,
                          capture_output=True, text=True,
                          env=merges.merge_env()).stdout.strip()


def _commit(root, rel, text="x\n"):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    _git(root, "add", rel)
    _git(root, "commit", "-q", "-m", "change " + rel)
    return _git(root, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "main"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    _commit(root, ".gitignore", ".worktrees/\n")
    return root


class Check:
    """A stand-in for `landing_check.py` in its full scope."""

    def __init__(self, status="green", code=0, red=()):
        self.status, self.code, self.red = status, code, list(red)
        self.seen: list = []

    def __call__(self, folder, env):
        self.seen.append((Path(folder), dict(env)))
        suites = {k: {"status": "green", "seconds": 60, "red": []}
                  for k in fr.GROUPS}
        suites["host_tests"] = {"status": self.status, "seconds": 60,
                                "red": self.red}
        Path(env["DARK_ARMY_FULL_RESULT"]).write_text(
            json.dumps({"suites": suites, "flaky": []}))
        return self.code


def test_a_run_is_written_down_as_green_not_proved_or_red(repo, tmp_path):
    record = tmp_path / "full-runs.jsonl"
    first = _git(repo, "rev-parse", "HEAD")
    # A folder that was deleted by hand is still registered with git.
    _git(repo, "worktree", "add", "-q", "--detach", ".worktrees/full-run")
    shutil.rmtree(repo / ".worktrees/full-run")
    ok = Check()
    assert fr.run(repo, record, check=ok) == 0
    folder, given = ok.seen[0]
    assert folder == repo / ".worktrees/full-run" and not folder.exists()
    assert given["DARK_ARMY_CHECK_SCOPE"] == "full"
    assert given["DARK_ARMY_ROOT"] == str(repo)

    tip = _commit(repo, "a.txt")
    assert fr.run(repo, record, check=Check("not_proved", 75)) == 75
    assert fr.run(repo, record, check=Check(
        "red", 1, ["tests/test_x.py::test_y"])) == 1

    rows, damaged = fr.read_rows(record)
    assert not damaged and [r["status"] for r in rows] == [
        "green", "not_proved", "red"]
    assert rows[0]["commit"] == first and rows[2]["commit"] == tip
    assert rows[2]["red"] == ["tests/test_x.py::test_y"]
    assert rows[2]["last_green"] == first and rows[2]["merges_since_green"] == 1
    assert rows[2]["since"] == ["change a.txt"]
    assert rows[2]["minutes"] == 0 and record.stat().st_mode & 0o777 == 0o600

    def breaks(folder, env):
        raise OSError("gone")

    with pytest.raises(OSError):
        fr.run(repo, record, check=breaks)
    assert fr.read_rows(record)[0][-1]["status"] == "not_proved"


def test_a_tip_that_is_already_green_is_not_run_again(repo, tmp_path):
    record = tmp_path / "full-runs.jsonl"
    check = Check()
    assert fr.run(repo, record, check=check) == 0
    assert fr.run(repo, record, check=check) == 0
    assert len(check.seen) == 1 and len(fr.read_rows(record)[0]) == 1
    assert fr.read_rows(record)[0][0]["seen_at"] > 0
    with record.open("a") as handle:
        handle.write("{half a li\n")
    assert fr.run(repo, record, check=check) == 0        # run again, rewritten
    assert len(check.seen) == 2 and fr.read_rows(record)[1] is False


def test_green_refuses_what_no_full_run_and_no_github_has_passed(
        repo, tmp_path, monkeypatch):
    record = tmp_path / "full-runs.jsonl"
    nobody = lambda root, commit: set()
    github = lambda root, commit: {"host_tests", "panel_tests"}

    def missing(commit, asked=nobody):
        return fr.green(repo, record, commit, github=asked)

    first = _git(repo, "rev-parse", "HEAD")
    assert missing(first) == list(fr.GROUPS)            # no file yet
    fr.run(repo, record, check=Check())
    assert missing(first) == []
    later = _commit(repo, "plans/x.md")                 # not the apps' matter
    assert missing(later) == ["host_tests"]
    assert missing(later, github) == []
    talk = _commit(repo, "host/dark_army_daemon/conversation.py")
    assert missing(talk) == ["host_tests", "panel_tests"]   # the panel reads it
    phone = _commit(repo, "ios/zażółć.swift")               # git would quote it
    assert missing(phone, github) == ["phone_tests"]
    fr.run(repo, record, check=Check("red", 1, ["t::a"]))
    assert missing(phone) == ["host_tests"]             # a red row is no pass
    with record.open("a") as handle:
        handle.write("{half a li\n")
    assert missing(phone) == list(fr.GROUPS)

    # GitHub's newest verdict decides: a later failed run takes a pass away.
    ran = {"event": "push", "head_sha": "c0de", "repository": {"full_name": "r"},
           "head_repository": {"full_name": "r"}}

    def job(name, conclusion, at):
        return {"name": name, "conclusion": conclusion, "completed_at": at}

    said = {1: [job(fr.JOBS["host_tests"], "success", "2026-01-01T01:00:00Z"),
                job(fr.JOBS["panel_tests"], "success", "2026-01-01T01:00:00Z")],
            2: [job(fr.JOBS["host_tests"], "failure", "2026-01-01T02:00:00Z"),
                job(fr.JOBS["panel_tests"], "skipped", "2026-01-01T02:00:00Z")]}

    def gh(argv, **kwargs):
        path = argv[2]
        told = {"jobs": said[int(path.split("/runs/")[1].split("/")[0])]} \
            if path.endswith("/jobs?per_page=100") else {
                "workflow_runs": [{**ran, "id": 2}, {**ran, "id": 1}]}
        return subprocess.CompletedProcess(argv, 0, json.dumps(told), "")

    monkeypatch.setattr(fr.subprocess, "run", gh)
    assert fr.github_passed(repo, "c0de") == {"panel_tests"}


class _Running:
    code = None

    def poll(self):
        return self.code


@pytest.mark.asyncio
async def test_the_night_run_starts_once_a_window_day(env, monkeypatch):
    script = Path(env["checkout"]) / "tools/full_run.py"
    script.parent.mkdir(parents=True)
    script.write_text("")
    monkeypatch.setattr(paths, "FULL_RUNS_PATH", env["tmp"] / "full-runs.jsonl")
    d = _daemon(env)
    d.maintenance_chores = {"full_tests": True}
    d._maintenance_reading = (99.0, NIGHT.timestamp() + 3600)  # no Claude used
    spawned = []
    proc = _Running()
    d._full_run_spawn = lambda argv, **kw: spawned.append(argv) or proc

    def line():
        return next(c["line"] for c in d.maintenance_snapshot()["chores"]
                    if c["id"] == "full_tests")

    try:
        assert await d._maintenance_tick() == "full_tests"
        assert await d._maintenance_tick() == ""
        assert "left no result" not in line()
        proc.code = 1                               # it died and wrote nothing
        await d._maintenance_tick()
        assert line().startswith("Full run started ")
        assert "left no result" in line()
    finally:
        d._store.close()
    assert len(spawned) == 1 and env["opened"] == []
    assert spawned[0][1:4] == [str(script), "run", "--why"]
    assert str(paths.FULL_RUNS_PATH) in spawned[0]
    assert maintenance.ran_on(d._maintenance_runs, "full_tests",
                              NIGHT.date().isoformat())


@pytest.mark.asyncio
async def test_a_red_night_files_one_card_and_the_same_red_files_no_second(
        env, monkeypatch):
    record = env["tmp"] / "full-runs.jsonl"
    monkeypatch.setattr(paths, "FULL_RUNS_PATH", record)
    row = {"v": 1, "at": NIGHT.timestamp(), "why": "night", "status": "red",
           "commit": "a" * 40, "red": ["tests/test_x.py::test_y"], "flaky": [],
           "suites": {k: {"status": "red" if k == "host_tests" else "green"}
                      for k in fr.GROUPS},
           "merges_since_green": 2, "since": ["Merge one", "Merge two"],
           "minutes": 31}
    record.write_text(json.dumps(row) + "\n")
    d = _daemon(env, enabled=False)
    sent = []
    d.analytics = lambda: type("A", (), {
        "track": staticmethod(lambda event, props: sent.append((event, props)))})
    try:
        await d._maintenance_tick()
        await d._maintenance_tick()
        with record.open("a") as handle:
            handle.write(json.dumps({**row, "at": row["at"] + 86400}) + "\n")
        await d._maintenance_tick()
        cards = d._store.cards()

        def night(days, names):
            at = row["at"] + days * 86400
            with record.open("a") as handle:
                handle.write(json.dumps({**row, "at": at, "red": names}) + "\n")
            return at

        # More names than a card holds: cut, filed once, not again.
        long = [f"tests/test_{i:02d}.py::test_" + "x" * 400 for i in range(50)]
        night(2, long)
        await d._maintenance_tick()
        night(3, long[::-1])
        await d._maintenance_tick()
        cut = [c["prompt"] for c in d._store.cards()]
        # Green at the second try: a card that calls nothing failed, once.
        for days in (3.2, 3.4):
            with record.open("a") as handle:
                handle.write(json.dumps({
                    **row, "at": row["at"] + days * 86400, "status": "green",
                    "red": [], "flaky": ["tests/test_f.py::test_g"],
                    "suites": {k: {"status": "green"} for k in fr.GROUPS}}) + "\n")
            await d._maintenance_tick()
        chance = [c for c in d._store.cards() if c["prompt"] not in cut]

        async def refuses(fields):
            return None, "not this card"

        d.create_card = refuses
        at = night(4, ["tests/test_new.py::test_z"])
        await d._maintenance_tick()                 # refused for good: passed
        passed = d._maintenance_runs["full_run_seen"] == at
    finally:
        d._store.close()
    assert passed and len(cut) == 2
    assert [c["title"] for c in chance] == ["Tests that fail by chance"]
    assert "did not pass" not in chance[0]["prompt"]
    assert max(map(len, cut)) <= board.MAX_PROMPT_CHARS
    assert any(" more\n" in p for p in cut)
    assert [(c["column_name"], c["title"]) for c in cards] == [
        ("prep", "Full test run failed")]
    assert "- tests/test_x.py::test_y" in cards[0]["prompt"]
    assert "- Merge two" in cards[0]["prompt"]
    assert [e for e, _ in sent] == ["full_run_ended"] * 7
    assert sent[0][1] == {"status": "red", "red_tests": 1,
                          "merges_since_green": 2, "minutes": 31}
    line = next(c["line"] for c in d.maintenance_snapshot()["chores"]
                if c["id"] == "full_tests")
    assert line.startswith("Last full run ") and "failed" in line
    assert "/" not in line and "\\" not in line
