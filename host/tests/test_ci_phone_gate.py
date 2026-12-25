"""`tools/ci_phone_gate.py`: TestFlight takes the phone tests' pass from Tests
only when Tests really ran them, on exactly this commit, from this repository.

Every case but a real pass must leave `tests=passed` unwritten: TestFlight then
runs the phone tests itself, or ships nothing when they failed.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location(
    "ci_phone_gate", REPO_ROOT / "tools" / "ci_phone_gate.py")
tool = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(tool)

SHA = "7cf04b8745fe38fb2dbc09a9a26e4687b8f1bbca"
REPO = "androszr/dark-army"
PHONE = "Phone (xcodebuild test) / Phone (xcodebuild test)"


def _run(**change):
    run = {"id": 5, "path": ".github/workflows/tests.yml", "event": "push",
           "head_branch": "main", "head_sha": SHA, "status": "completed",
           "conclusion": "failure",
           "repository": {"full_name": REPO},
           "head_repository": {"full_name": REPO}}
    run.update(change)
    return run


def _job(name=PHONE, conclusion="success", status="completed", runner=4,
         steps=11):
    return {"name": name, "conclusion": conclusion, "status": status,
            "runner_id": runner, "steps": [{}] * steps}


_HOST_DROPPED = _job("Host (pytest + ruff)", "cancelled", runner=0, steps=0)


class _Gh:
    """`gh api` over one Tests run; `clock` moves only when the tool sleeps."""

    def __init__(self, run, jobs, *, total=None, broken=False):
        self.run, self.jobs, self.total = run, jobs, total
        self.broken, self.asks, self.now = broken, 0, 0.0

    def __call__(self, path):
        if self.broken:
            raise tool.ApiError("HTTP 502")
        if "/workflows/tests.yml/runs" in path:
            self.asks += 1
            runs = [] if self.run is None else [self.run]
            return {"total_count": len(runs), "workflow_runs": runs}
        assert "/jobs" in path, path
        total = len(self.jobs) if self.total is None else self.total
        return {"total_count": total, "jobs": self.jobs}

    def sleep(self, seconds):
        self.now += seconds


def _gate(monkeypatch, tmp_path, gh, *args, sha=SHA):
    out = tmp_path / "output"
    out.write_text("")
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.setattr(tool, "api", gh)
    monkeypatch.setattr(tool, "sleep", gh.sleep)
    monkeypatch.setattr(tool, "clock", lambda: gh.now)
    code = tool.main(["--commit", sha, *args])
    return code, out.read_text()


def test_a_pass_beside_dropped_host_jobs_counts(monkeypatch, tmp_path, capsys):
    gh = _Gh(_run(), [_HOST_DROPPED, _job()])
    code, written = _gate(monkeypatch, tmp_path, gh, "--once")
    assert (code, written) == (0, "tests=passed\n")
    assert capsys.readouterr().out.strip() == "passed"


def test_the_bare_job_name_counts_too(monkeypatch, tmp_path):
    gh = _Gh(_run(), [_job("Phone (xcodebuild test)")])
    assert _gate(monkeypatch, tmp_path, gh)[1] == "tests=passed\n"


@pytest.mark.parametrize("jobs", [
    [_job("Phone (xcodebuild test)", "skipped", runner=None, steps=0)],
    [_job(conclusion="cancelled")],
    [_job(conclusion="cancelled", runner=0, steps=0)],
    [_job(conclusion="failure", runner=0, steps=0)],
    [_job(runner=0, steps=0)],
    [_job("Host (pytest + ruff)")],
    [_job(), _job()],
    [_job("Phone (xcodebuild test) extra")],
], ids=["skipped", "cancelled", "dropped", "dropped red", "no machine",
        "missing", "two jobs", "another job"])
def test_only_a_job_that_ran_and_passed_counts(monkeypatch, tmp_path, jobs):
    gh = _Gh(_run(), jobs)
    code, written = _gate(monkeypatch, tmp_path, gh)
    assert (code, written) == (0, "tests=none\n")
    assert gh.asks == 1


def test_a_listing_that_is_not_complete_is_none(monkeypatch, tmp_path):
    gh = _Gh(_run(), [_job()], total=101)
    assert _gate(monkeypatch, tmp_path, gh)[1] == "tests=none\n"


@pytest.mark.parametrize("conclusion", ["failure", "timed_out"])
def test_phone_tests_that_ran_and_failed_ship_nothing(
        monkeypatch, tmp_path, capsys, conclusion):
    gh = _Gh(_run(), [_job(conclusion=conclusion)])
    code, written = _gate(monkeypatch, tmp_path, gh)
    assert (code, written) == (1, "")


@pytest.mark.parametrize("change", [
    {"event": "pull_request"},
    {"head_repository": {"full_name": "somebody/dark-army"}},
    {"repository": {"full_name": "somebody/dark-army"}},
    {"head_repository": None},
    {"head_branch": "card/abc"},
    {"path": ".github/workflows/other.yml"},
    {"head_sha": "0" * 40},
], ids=["pull request", "fork", "other repository", "no head repository",
        "other branch", "other workflow", "other commit"])
def test_a_run_that_is_not_ours_cannot_supply_a_pass(
        monkeypatch, tmp_path, change):
    gh = _Gh(_run(**change), [_job()])
    assert _gate(monkeypatch, tmp_path, gh)[1] == "tests=none\n"


@pytest.mark.parametrize("jobs", [
    [_job(conclusion=None, status="in_progress")], []],
    ids=["still running", "not listed yet"])
def test_a_run_that_never_finishes_is_given_up_after_fifty_asks(
        monkeypatch, tmp_path, jobs):
    gh = _Gh(_run(status="in_progress", conclusion=None), jobs)
    code, written = _gate(monkeypatch, tmp_path, gh)
    assert (code, written) == (0, "tests=none\n")
    assert gh.asks == 50 and gh.now <= 50 * 60


def test_a_pass_that_arrives_while_waiting_counts(monkeypatch, tmp_path):
    job = _job(conclusion=None, status="queued")
    gh = _Gh(_run(status="queued", conclusion=None), [job])

    def later(seconds):
        gh.now += seconds
        if gh.now >= 300:
            job.update(status="completed", conclusion="success")

    gh.sleep = later
    assert _gate(monkeypatch, tmp_path, gh)[1] == "tests=passed\n"


def test_a_run_that_does_not_exist_gets_three_minutes(monkeypatch, tmp_path):
    gh = _Gh(None, [])
    assert _gate(monkeypatch, tmp_path, gh)[1] == "tests=none\n"
    assert gh.now == 180


def test_a_github_that_never_answers_is_none(monkeypatch, tmp_path):
    gh = _Gh(_run(), [_job()], broken=True)
    code, written = _gate(monkeypatch, tmp_path, gh)
    assert (code, written) == (0, "tests=none\n")
    assert gh.now <= 50 * 60


def test_once_asks_once_and_never_sleeps(monkeypatch, tmp_path):
    gh = _Gh(_run(status="in_progress"), [_job(status="in_progress")])
    assert _gate(monkeypatch, tmp_path, gh, "--once")[1] == "tests=none\n"
    assert (gh.asks, gh.now) == (1, 0)


def test_a_short_commit_is_refused(monkeypatch, tmp_path):
    with pytest.raises(SystemExit) as stop:
        _gate(monkeypatch, tmp_path, _Gh(_run(), [_job()]), sha="7cf04b87")
    assert stop.value.code == 2
