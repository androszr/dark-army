"""`tools/ci_rerun_dropped.py`: a run GitHub never gave a machine is tried once.

The job data is trimmed from real runs of 7 to 22 Dec 2026, so the decision
is checked against what GitHub actually answered, not a guess at its shape.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location(
    "ci_rerun_dropped", REPO_ROOT / "tools" / "ci_rerun_dropped.py")
tool = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(tool)

NOT_ACQUIRED = ("The job was not acquired by Runner of type hosted even after "
                "multiple attempts")
CAPACITY = ("Due to capacity constraints, jobs targeting macOS arm64 runners "
            "may experience longer queue times.")
SUPERSEDED = "Canceling since a higher priority waiting request exists"
TESTS = ".github/workflows/tests.yml"
TESTFLIGHT = ".github/workflows/testflight.yml"
SHA = "7d97cabcfb5b7a838ebfb94cfe6377b306627d4f"


def _run(path, *, sha=SHA, attempt=1, branch="main", conclusion="failure"):
    return {"path": path, "run_attempt": attempt, "status": "completed",
            "conclusion": conclusion, "head_branch": branch, "head_sha": sha}


def _job(ident, name, conclusion, runner_id, steps):
    return {"id": ident, "name": name, "conclusion": conclusion,
            "runner_id": runner_id, "steps": [{}] * steps}


def _tests_51001987722():
    jobs = [
        _job(157457044945, "Which surfaces changed", "success", 1000002149, 5),
        _job(157457045110, "Panel (swift build + test)", "success", 1000002158, 8),
        _job(157457045196, "Host (pytest + ruff)", "cancelled", 0, 0),
        _job(157457321179, "Phone (xcodebuild test)", "success", 1000002153, 11),
    ]
    return _run(TESTS), jobs, {157457045196: [NOT_ACQUIRED, CAPACITY]}


def _testflight_50365411498():
    jobs = [
        _job(155378100760, "Phone tests before upload / Phone (xcodebuild test)",
             "success", 1000002102, 11),
        _job(155388439848, "Archive and upload to TestFlight", "cancelled", 0, 0),
    ]
    return _run(TESTFLIGHT), jobs, {155388439848: [NOT_ACQUIRED, CAPACITY]}


def _decide(case, head=SHA):
    run, jobs, notes = case
    return tool.decide(run, jobs, notes, head)


def test_tests_51001987722_re_runs_its_failed_jobs():
    decision = _decide(_tests_51001987722())
    assert decision.rerun and decision.endpoint == "rerun-failed-jobs"
    assert "Host (pytest + ruff)" in decision.reason


def test_testflight_50365411498_re_runs_whole():
    decision = _decide(_testflight_50365411498())
    assert decision.rerun and decision.endpoint == "rerun"


def test_both_machine_kinds_dropped_re_runs_past_the_verdict_job():
    run, jobs, notes = _testflight_50365411498()
    jobs += [_job(2, "Archive and upload to TestFlight (fallback machine)",
                  "cancelled", 0, 0),
             _job(3, "A build reached TestFlight", "failure", 1000002162, 3)]
    notes[2] = [NOT_ACQUIRED]
    assert _decide((run, jobs, notes)).rerun


@pytest.mark.parametrize("name,path,jobs", [
    ("51001987667 compiler crash", TESTFLIGHT, [
        _job(157469003655, "Archive and upload to TestFlight", "failure",
             1000002161, 15),
        _job(157474486764, "A build reached TestFlight", "failure", 1000002162, 3),
        _job(157474488264, "Archive and upload to TestFlight (fallback machine)",
             "skipped", None, 0)]),
    ("50540165159 test failure", TESTS, [
        _job(155945953420, "Host (pytest + ruff)", "failure", 1000002115, 13)]),
], ids=["compiler crash", "test failure"])
def test_a_job_that_ran_and_failed_is_never_re_run(name, path, jobs):
    decision = _decide((_run(path), jobs, {}))
    assert not decision.rerun, name


def test_a_run_superseded_by_a_newer_push_is_left_alone():
    jobs = [_job(1, "Host (pytest + ruff)", "cancelled", 0, 0)]
    case = (_run(TESTS, conclusion="cancelled"), jobs, {1: [SUPERSEDED]})
    assert not _decide(case).rerun


def test_a_second_attempt_is_never_re_run():
    run, jobs, notes = _tests_51001987722()
    run["run_attempt"] = 2
    decision = _decide((run, jobs, notes))
    assert not decision.rerun and "attempt" in decision.reason


def test_a_moved_branch_is_left_alone():
    decision = _decide(_tests_51001987722(), head="0" * 40)
    assert not decision.rerun and "newest" in decision.reason


def test_a_dropped_job_beside_a_real_failure_is_left_alone():
    run, jobs, notes = _tests_51001987722()
    jobs.append(_job(9, "Panel (swift build + test)", "failure", 1000002158, 8))
    decision = _decide((run, jobs, notes))
    assert not decision.rerun and "failed" in decision.reason


def test_a_cancel_without_the_annotation_is_not_a_drop():
    run, jobs, _ = _tests_51001987722()
    assert not _decide((run, jobs, {157457045196: [CAPACITY]})).rerun


def test_an_uploaded_build_is_never_uploaded_again():
    run, jobs, notes = _testflight_50365411498()
    jobs += [_job(2, "Archive and upload to TestFlight (fallback machine)",
                  "success", 1000002170, 15),
             _job(3, "A build reached TestFlight", "cancelled", 0, 0)]
    notes[3] = [NOT_ACQUIRED]
    assert not _decide((run, jobs, notes)).rerun


@pytest.mark.parametrize("change", [
    {"conclusion": "success"}, {"status": "in_progress"},
    {"path": ".github/workflows/other.yml"},
], ids=["green", "unfinished", "another workflow"])
def test_only_a_finished_red_run_of_the_two_workflows(change):
    run, jobs, notes = _tests_51001987722()
    run.update(change)
    assert not _decide((run, jobs, notes)).rerun


class _Api:
    """`gh api` as the script calls it, over one case."""

    def __init__(self, case, head=SHA):
        self.run, self.jobs, self.notes = case
        self.head, self.asked, self.posted = head, [], []

    def __call__(self, path, *, post=False):
        self.asked.append(path)
        if post:
            self.posted.append(path)
            return {}
        if "/check-runs/" in path:
            ident = int(path.split("/check-runs/")[1].split("/")[0])
            return [{"message": m} for m in self.notes.get(ident, [])]
        if "/branches/" in path:
            return {"commit": {"sha": self.head}}
        if "/jobs" in path:
            return {"total_count": len(self.jobs), "jobs": self.jobs}
        return self.run


def test_the_run_id_is_re_run_once_and_said_in_one_line(monkeypatch, capsys):
    api = _Api(_tests_51001987722())
    monkeypatch.setattr(tool, "api", api)
    assert tool.main(["--run", "51001987722"]) == 0
    assert [p.rsplit("/", 2)[1:] for p in api.posted] == \
        [["51001987722", "rerun-failed-jobs"]]
    assert len(capsys.readouterr().out.strip().splitlines()) == 1


def test_a_dry_run_posts_nothing(monkeypatch, capsys):
    api = _Api(_testflight_50365411498())
    monkeypatch.setattr(tool, "api", api)
    assert tool.main(["--run", "50365411498", "--dry-run"]) == 0
    assert api.posted == []
    assert "RERUN" in capsys.readouterr().out


def test_a_branch_name_is_quoted_in_the_request_path(monkeypatch):
    run, jobs, notes = _tests_51001987722()
    run["head_branch"] = "card/a b;$(rm)&?#{owner}"
    api = _Api((run, jobs, notes))
    monkeypatch.setattr(tool, "api", api)
    tool.main(["--run", "1", "--dry-run"])
    asked = next(p for p in api.asked if "/branches/" in p)
    tail = asked.split("/branches/", 1)[1]
    assert tail == "card%2Fa%20b%3B%24%28rm%29%26%3F%23%7Bowner%7D"


def test_a_github_that_does_not_answer_re_runs_nothing(monkeypatch, capsys):
    def broken(path, *, post=False):
        raise tool.ApiError("HTTP 502")

    monkeypatch.setattr(tool, "api", broken)
    assert tool.main(["--run", "1"]) == 1
    assert "NO RERUN" in capsys.readouterr().out


def _branch_answers(message):
    api = _Api(_tests_51001987722())

    def answer(path, *, post=False):
        if "/branches/" in path:
            raise tool.ApiError(message)
        return api(path, post=post)

    return api, answer


def test_a_tag_or_a_deleted_branch_is_a_plain_no(monkeypatch, capsys):
    api, answer = _branch_answers("gh: Branch not found (HTTP 404)")
    monkeypatch.setattr(tool, "api", answer)
    assert tool.main(["--run", "1"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("NO RERUN") and "could not be asked" not in out
    assert api.posted == []


def test_another_error_from_the_branch_read_still_fails(monkeypatch, capsys):
    api, answer = _branch_answers("gh: Server Error (HTTP 502)")
    monkeypatch.setattr(tool, "api", answer)
    assert tool.main(["--run", "1"]) == 1
    assert "could not be asked" in capsys.readouterr().out
    assert api.posted == []
