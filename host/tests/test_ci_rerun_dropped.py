"""`tools/ci_rerun_dropped.py`: a run GitHub never gave a machine is tried again,
for a day and no longer.

The job data is trimmed from real runs of 7 to 22 Dec 2026, so the decision
is checked against what GitHub actually answered, not a guess at its shape.
"""
from __future__ import annotations

import importlib.util
from datetime import datetime, timezone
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


def _iso(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


#: The clock every case is judged against: a run first started ten minutes ago.
NOW = 1_797_000_000.0
RUN_ID = 77


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    monkeypatch.setattr(tool, "clock", lambda: NOW)


def _run(path, *, sha=SHA, attempt=1, branch="main", conclusion="failure",
         created=NOW - 600, started=NOW - 600, ident=RUN_ID):
    return {"id": ident, "path": path, "run_attempt": attempt,
            "status": "completed", "conclusion": conclusion,
            "head_branch": branch, "head_sha": sha,
            "created_at": _iso(created), "run_started_at": _iso(started),
            "html_url": f"https://github.com/o/r/actions/runs/{ident}",
            "repository": {"full_name": "o/r"},
            "head_repository": {"full_name": "o/r"}}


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


def _decide(case, head=SHA, *, newest=RUN_ID, compare="identical", now=NOW):
    run, jobs, notes = case
    return tool.decide(run, jobs, notes, head, now,
                       newest_id=newest, compare=compare)


def test_tests_51001987722_re_runs_its_failed_jobs():
    decision = _decide(_tests_51001987722())
    assert decision.rerun and decision.endpoint == "rerun-failed-jobs"
    assert "Host (pytest + ruff)" in decision.reason


def test_testflight_50365411498_re_runs_only_the_dropped_upload():
    decision = _decide(_testflight_50365411498())
    assert decision.rerun
    assert decision.endpoint == "jobs/155388439848/rerun"
    assert decision.state == "restart"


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


@pytest.mark.parametrize("attempt", [1, 2, 3])
def test_the_first_three_tries_start_at_once(attempt):
    run, jobs, notes = _tests_51001987722()
    run.update(run_attempt=attempt, run_started_at=_iso(NOW))
    assert _decide((run, jobs, notes)).state == "restart"


@pytest.mark.parametrize("since,state", [
    (0, "wait"), (1679, "wait"), (1680, "restart"), (4000, "restart")])
def test_later_tries_are_spaced_by_half_an_hour(since, state):
    run, jobs, notes = _tests_51001987722()
    run.update(run_attempt=4, created_at=_iso(NOW - 5000),
               run_started_at=_iso(NOW - since))
    decision = _decide((run, jobs, notes))
    assert decision.state == state
    assert decision.rerun == (state == "restart")


@pytest.mark.parametrize("started", [None, "yesterday", 5, "2026-12-24T10:00"])
def test_a_later_try_with_an_unreadable_start_stops(started):
    run, jobs, notes = _tests_51001987722()
    run.update(run_attempt=4, run_started_at=started)
    assert _decide((run, jobs, notes)).state == "stop"


@pytest.mark.parametrize("change,stops", [
    ({"run_attempt": 48}, False),
    ({"run_attempt": 49}, True),
    ({"run_attempt": 0}, True),
    ({"run_attempt": True}, True),
    ({"run_attempt": "2"}, True),
    ({"run_attempt": None}, True),
    ({"created_at": _iso(NOW - 86399)}, False),
    ({"created_at": _iso(NOW - 86400)}, True),
    ({"created_at": _iso(NOW + 299)}, False),
    ({"created_at": _iso(NOW + 301)}, True),
    ({"created_at": None}, True),
    ({"created_at": "soon"}, True),
])
def test_the_hard_end(change, stops):
    run = _run(TESTS)
    run.update(change)
    assert bool(tool.hard_end(run, NOW)) == stops
    _, jobs, notes = _tests_51001987722()
    assert (_decide((run, jobs, notes)).state == "stop") == stops


def test_a_moved_branch_is_left_alone_for_tests():
    decision = _decide(_tests_51001987722(), head="0" * 40)
    assert not decision.rerun and "newest" in decision.reason


def test_a_later_push_that_built_no_phone_app_leaves_testflight_retrying():
    decision = _decide(_testflight_50365411498(), head="0" * 40,
                       compare="ahead")
    assert decision.rerun


def test_a_newer_testflight_run_ends_the_older_ones_retries():
    decision = _decide(_testflight_50365411498(), newest=RUN_ID + 1,
                       compare="ahead")
    assert not decision.rerun and "newer" in decision.reason


@pytest.mark.parametrize("compare", ["behind", "diverged", "", None])
def test_a_commit_that_left_the_branch_is_not_shipped(compare):
    decision = _decide(_testflight_50365411498(), compare=compare)
    assert not decision.rerun and "branch" in decision.reason


@pytest.mark.parametrize("name", [
    "Did the phone tests pass in Tests?",
    "Phone tests before upload / Phone (xcodebuild test)"])
def test_a_dropped_gate_or_phone_job_re_runs_the_whole_run(name):
    jobs = [_job(5, name, "cancelled", 0, 0),
            _job(6, "A build reached TestFlight", "skipped", None, 0)]
    decision = _decide((_run(TESTFLIGHT), jobs, {5: [NOT_ACQUIRED]}))
    assert decision.rerun and decision.endpoint == "rerun"


def test_a_dropped_verdict_alone_is_left_alone():
    jobs = [_job(1, "Phone tests before upload / Phone (xcodebuild test)",
                 "success", 7, 4),
            _job(3, "A build reached TestFlight", "cancelled", 0, 0)]
    decision = _decide((_run(TESTFLIGHT), jobs, {3: [NOT_ACQUIRED]}))
    assert decision.state == "stop" and "build may have gone up" in decision.reason


def test_a_real_failure_beside_a_dropped_upload_is_never_tried_again():
    run, jobs, notes = _testflight_50365411498()
    jobs.append(_job(9, "Did the phone tests pass in Tests?", "failure", 12, 3))
    decision = _decide((run, jobs, notes))
    assert not decision.rerun and "failed" in decision.reason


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

    def __init__(self, case, head=SHA, *, newest=RUN_ID, compare="identical"):
        self.run, self.jobs, self.notes = case
        self.head, self.newest, self.compare = head, newest, compare
        self.asked, self.posted = [], []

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
        if "/compare/" in path:
            return {"status": self.compare}
        if "/workflows/testflight.yml/runs?branch=" in path:
            return {"total_count": 1,
                    "workflow_runs": [dict(self.run, id=self.newest)]}
        if "/jobs" in path:
            return {"total_count": len(self.jobs), "jobs": self.jobs}
        return self.run


def test_the_run_id_is_re_run_once_and_said_in_one_line(monkeypatch, capsys):
    run, jobs, notes = _tests_51001987722()
    run["id"] = 51001987722
    api = _Api((run, jobs, notes))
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


def test_a_restart_github_refuses_is_reported_and_not_sent_twice(monkeypatch,
                                                                capsys):
    api = _Api(_tests_51001987722())

    def refused(path, *, post=False):
        answer = api(path, post=post)
        if post:
            raise tool.ApiError("HTTP 403")
        return answer

    monkeypatch.setattr(tool, "api", refused)
    assert tool.main(["--run", "1"]) == 1
    assert len(api.posted) == 1
    assert "could not" in capsys.readouterr().out


def test_an_old_run_is_stopped_before_its_jobs_are_read(monkeypatch, capsys):
    run, jobs, notes = _tests_51001987722()
    run["created_at"] = _iso(NOW - 90000)
    api = _Api((run, jobs, notes))
    monkeypatch.setattr(tool, "api", api)
    assert tool.main(["--run", "1"]) == 0
    assert api.posted == [] and not any("/jobs" in p for p in api.asked)


class _Sweep:
    """Several runs, listed by workflow, for `--sweep` and `--status`."""

    def __init__(self, *cases, head=SHA, broken=()):
        self.cases = {case[0]["id"]: _Api(case, head=head) for case in cases}
        self.broken, self.posted, self.asked = set(broken), [], []

    def __call__(self, path, *, post=False):
        self.asked.append(path)
        if post:
            self.posted.append(path)
            return {}
        if "/workflows/" in path:
            workflow = path.split("/workflows/")[1].split("/")[0]
            runs = [a.run for a in self.cases.values()
                    if a.run["path"].endswith(workflow)]
            if "branch=" in path and "created=" not in path:
                runs = sorted(runs, key=lambda r: -r["id"])
            return {"total_count": len(runs), "workflow_runs": runs}
        for ident, one in self.cases.items():
            if f"/runs/{ident}" in path:
                if ident in self.broken:
                    raise tool.ApiError("HTTP 502")
                return one(path)
            if any(f"/check-runs/{j['id']}/" in path for j in one.jobs):
                return one(path)
        return next(iter(self.cases.values()))(path)


def _case(ident, **change):
    run, jobs, notes = _tests_51001987722()
    run.update(id=ident, **change)
    return run, jobs, notes


def test_the_sweep_restarts_each_dropped_run_once(monkeypatch, capsys):
    tf_run, tf_jobs, tf_notes = _testflight_50365411498()
    tf_run["id"] = 3
    api = _Sweep(_case(1), (tf_run, tf_jobs, tf_notes),
                 _case(2, conclusion="success"),
                 _case(4, status="in_progress"),
                 _case(5, created_at=_iso(NOW - 90000)))
    monkeypatch.setattr(tool, "api", api)
    assert tool.main(["--sweep"]) == 0
    assert sorted(p.split("/actions/")[1] for p in api.posted) == [
        "jobs/155388439848/rerun", "runs/1/rerun-failed-jobs"]
    listed = [p for p in api.asked if "created=" in p]
    assert len(listed) == 2
    for ident in (2, 4, 5):
        assert not any(f"/runs/{ident}/" in p for p in api.asked)


def test_one_unreadable_run_does_not_stop_the_sweep(monkeypatch, capsys):
    api = _Sweep(_case(1), _case(2), broken=[1])
    monkeypatch.setattr(tool, "api", api)
    assert tool.main(["--sweep"]) == 1
    assert [p.split("/actions/")[1] for p in api.posted] == [
        "runs/2/rerun-failed-jobs"]


class _Day:
    """GitHub with no free Mac: every attempt is dropped after 15 minutes."""

    DROP_AFTER = 900

    def __init__(self, path=TESTS, *, attempt_moves=True, stamps_move=True,
                 attempt=1, created="real", clock_frozen_at=None):
        self.now = self.start = NOW
        self.frozen = clock_frozen_at
        self.attempt_moves, self.stamps_move = attempt_moves, stamps_move
        run, self.jobs, self.notes = (
            _tests_51001987722() if path == TESTS
            else _testflight_50365411498())
        self.run = run
        run.update(created_at=_iso(NOW), run_started_at=_iso(NOW),
                   run_attempt=attempt)
        if created != "real":
            run["created_at"] = created
        self.finishes = NOW + self.DROP_AFTER
        self.restarts = []

    def __call__(self, path, *, post=False):
        if post:
            self.restarts.append(self.now - self.start)
            self.finishes = self.now + self.DROP_AFTER
            self.run.update(status="in_progress", conclusion=None)
            if self.attempt_moves:
                self.run["run_attempt"] += 1
            if self.stamps_move:
                self.run["run_started_at"] = _iso(self.now)
            return {}
        if "/workflows/" in path:
            workflow = path.split("/workflows/")[1].split("/")[0]
            runs = [self.run] if self.run["path"].endswith(workflow) else []
            return {"total_count": len(runs), "workflow_runs": runs}
        return _Api((self.run, self.jobs, self.notes))(path)

    def clock(self):
        return self.frozen if self.frozen is not None else self.now

    def live(self, monkeypatch, hours=48):
        """A call on every finish and every half hour."""
        monkeypatch.setattr(tool, "api", self)
        monkeypatch.setattr(tool, "clock", self.clock)
        sweep_at = self.now + 420
        end = self.start + hours * 3600
        while self.now < end:
            running = self.run["status"] == "in_progress"
            self.now = min(sweep_at, self.finishes) if running else sweep_at
            if running and self.now >= self.finishes:
                self.run.update(status="completed", conclusion="failure")
                tool.main(["--sweep"])
            if self.now >= sweep_at:
                sweep_at += 1800
                tool.main(["--sweep"])
        return self.restarts


@pytest.mark.parametrize("path", [TESTS, TESTFLIGHT])
def test_a_day_without_macs_ends(monkeypatch, capsys, path):
    day = _Day(path)
    restarts = day.live(monkeypatch)
    assert 3 < len(restarts) <= 48
    assert max(restarts) < 86400
    # The first three at once, then about every half hour, well into the day.
    assert restarts[2] < 3600 and max(restarts) > 20 * 3600
    before = len(restarts)
    day.live(monkeypatch, hours=96)
    assert len(day.restarts) == before


def test_a_day_without_macs_ends_on_the_count_when_the_clock_is_stuck(
        monkeypatch, capsys):
    day = _Day(stamps_move=False, clock_frozen_at=NOW + 3600)
    restarts = day.live(monkeypatch)
    assert len(restarts) == 48 and day.run["run_attempt"] == 49


def test_a_day_without_macs_ends_on_the_time_when_the_count_is_stuck(
        monkeypatch, capsys):
    day = _Day(attempt_moves=False, attempt=4)
    restarts = day.live(monkeypatch)
    assert restarts and max(restarts) < 86400
    assert len(restarts) < 60


@pytest.mark.parametrize("change", [
    {"attempt": None}, {"attempt": "1"}, {"created": None},
    {"created": "not a time"}],
    ids=["no attempt", "text attempt", "no first start", "bad first start"])
def test_a_day_without_macs_never_starts_on_unreadable_figures(
        monkeypatch, capsys, change):
    change = dict(change)
    if "attempt" in change:
        change["attempt_moves"] = False
    assert _Day(**change).live(monkeypatch) == []


_STATUS_SHA = "a" * 40


def _status(monkeypatch, capsys, *cases, sha=_STATUS_SHA, head=SHA):
    api = _Sweep(*cases, head=head)
    monkeypatch.setattr(tool, "api", api)
    code = tool.main(["--status", "--commit", sha])
    assert api.posted == [], "--status must never restart anything"
    lines = capsys.readouterr().out.strip().splitlines()
    assert [ln.split(":", 1)[0] for ln in lines] == ["Tests", "TestFlight"]
    return code, lines, api


@pytest.mark.parametrize("change,jobs,word", [
    ({"conclusion": "success"}, None, "PASSED"),
    ({"conclusion": "skipped"}, None, "NOT RUN"),
    ({}, None, "WAITING FOR A GITHUB MACHINE"),
    ({"run_attempt": 9}, None, "WAITING FOR A GITHUB MACHINE"),
    ({"created_at": _iso(NOW - 90000)}, None, "GAVE UP"),
    ({"run_attempt": 49}, None, "GAVE UP"),
    ({}, [("failure", 4, 8)], "FAILED"),
    ({"status": "in_progress", "conclusion": None},
     [("success", 4, 8), (None, 0, 0)], "WAITING FOR A GITHUB MACHINE"),
    ({"status": "in_progress", "conclusion": None},
     [("running", 4, 8), (None, 0, 0)], "RUNNING"),
    ({"status": "queued", "conclusion": None}, [],
     "RUNNING"),
], ids=["passed", "skipped", "waiting", "waiting spaced", "too old",
        "too many tries", "failed", "queued only", "running", "no jobs yet"])
def test_each_status_word(monkeypatch, capsys, change, jobs, word):
    run, old_jobs, notes = _case(1, **change)
    if jobs is not None:
        states = {None: "queued", "running": "in_progress"}
        old_jobs = [
            {"id": 100 + i, "name": f"Job {i}",
             "status": states.get(c, "completed"),
             "conclusion": None if c in states else c,
             "runner_id": r, "steps": [{}] * s}
            for i, (c, r, s) in enumerate(jobs)]
        notes = {}
    code, lines, _ = _status(monkeypatch, capsys, (run, old_jobs, notes))
    assert code == 0
    assert lines[0].startswith(f"Tests: {word} — "), lines[0]
    assert lines[0].endswith(run["html_url"])
    assert lines[1].startswith("TestFlight: NOT RUN — ")


def test_a_waiting_line_names_the_try_and_the_end(monkeypatch, capsys):
    run, jobs, notes = _case(1, run_attempt=4)
    _, lines, _ = _status(monkeypatch, capsys, (run, jobs, notes))
    assert "try 4" in lines[0]
    assert datetime.fromtimestamp(NOW - 600 + 86400, timezone.utc).strftime(
        "%Y-%m-%d %H:%M UTC") in lines[0]


def test_status_asks_each_workflow_by_name_for_that_commit(monkeypatch, capsys):
    _, _, api = _status(monkeypatch, capsys, _case(1, conclusion="success"))
    listed = [p for p in api.asked if "head_sha=" in p]
    assert len(listed) == 2
    assert all(_STATUS_SHA in p and "/workflows/" in p for p in listed)


def test_status_exits_1_when_github_does_not_answer(monkeypatch, capsys):
    def broken(path, *, post=False):
        assert not post
        raise tool.ApiError("HTTP 502")

    monkeypatch.setattr(tool, "api", broken)
    assert tool.main(["--status", "--commit", _STATUS_SHA]) == 1


def test_status_refuses_a_short_commit(monkeypatch, capsys):
    monkeypatch.setattr(tool, "api", lambda *a, **k: pytest.fail("asked"))
    with pytest.raises(SystemExit) as stop:
        tool.main(["--status", "--commit", "7cf04b87"])
    assert stop.value.code == 2


def _forked(ident, head_repository):
    run, jobs, notes = _testflight_50365411498()
    run.update(id=ident, head_repository=head_repository)
    return run, jobs, notes


@pytest.mark.parametrize("head", [{"full_name": "someone/r"}, None],
                         ids=["a fork", "a deleted fork"])
def test_a_forks_newer_run_does_not_stop_the_real_runs_retry(
        monkeypatch, capsys, head):
    real = _testflight_50365411498()
    api = _Sweep(real, _forked(RUN_ID + 1, head))
    monkeypatch.setattr(tool, "api", api)
    assert tool.main(["--sweep"]) == 0
    assert [p.split("/actions/")[1] for p in api.posted] == [
        "jobs/155388439848/rerun"]
    assert not any(f"/runs/{RUN_ID + 1}/" in p for p in api.asked)


def test_status_reads_past_a_forks_run(monkeypatch, capsys):
    fork = _case(2, head_repository={"full_name": "someone/r"})
    _, lines, _ = _status(monkeypatch, capsys, fork,
                          _case(1, conclusion="success"))
    assert lines[0].startswith("Tests: PASSED")


def _queued(**change):
    run, _, _ = _case(1, status="in_progress", conclusion=None, **change)
    jobs = [{"id": 100, "name": "Host", "status": "queued",
             "conclusion": None, "runner_id": 0, "steps": []}]
    return run, jobs, {}


@pytest.mark.parametrize("change,head,promised", [
    ({}, SHA, True),
    ({}, "0" * 40, False),
    ({"created_at": _iso(NOW - 90000)}, SHA, False),
    ({"run_attempt": 49}, SHA, False),
], ids=["the newest", "superseded", "past its day", "out of tries"])
def test_a_queued_run_promises_a_retry_only_when_one_would_be_made(
        monkeypatch, capsys, change, head, promised):
    _, lines, _ = _status(monkeypatch, capsys, _queued(**change), head=head)
    assert lines[0].startswith("Tests: WAITING FOR A GITHUB MACHINE — ")
    assert "is in the queue" in lines[0]
    assert ("tried again by itself until" in lines[0]) == promised


def test_a_queued_tag_run_promises_no_retry(monkeypatch, capsys):
    api = _Sweep(_queued(head_branch="v0.5.0"))

    def answer(path, *, post=False):
        if "/branches/" in path:
            raise tool.ApiError("gh: Branch not found (HTTP 404)")
        return api(path, post=post)

    monkeypatch.setattr(tool, "api", answer)
    assert tool.main(["--status", "--commit", _STATUS_SHA]) == 0
    out = capsys.readouterr().out
    assert "is in the queue" in out and "tried again" not in out
