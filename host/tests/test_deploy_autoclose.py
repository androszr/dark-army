"""A cleanly finished deploy closes its own terminal (docs/review-runs.md)."""

import time

import pytest

from dark_army_daemon import daemon_review, deploys, dispatch, review_run

from tests.test_review_run_api import (  # noqa: F401 — fixtures
    FINDINGS, _observe, _write, daemon, project)

CLEAN = ("STEP fix: skipped — none\nSTEP version: done — 1\n"
         "STEP security: done — clean\nSTEP commit: skipped — nothing\n"
         "STEP push: done — pushed\nSTEP ci: done — green\nDONE\n")


async def _finished(daemon, project, monkeypatch, steps=CLEAN):
    ok, run_id = await daemon.start_deploy(str(project))
    assert ok, run_id
    daemon._pty.terms["h-1"].session_id = "s-1"
    _write(run_id, "findings.md", FINDINGS)
    _write(run_id, "steps.md", steps)
    _observe(daemon)
    _observe(daemon)
    assert daemon._review_find(run_id)["state"] == "done"
    _category(daemon, monkeypatch, "sleeping")
    return run_id


def _category(daemon, monkeypatch, name):
    monkeypatch.setattr(daemon, "_reconciled_categories",
                        lambda: {"s-1": name} if name else {})


async def _pass(daemon, monkeypatch, idle=0.0):
    monkeypatch.setattr(daemon_review, "DEPLOY_CLOSE_IDLE_SECONDS", idle)
    await daemon._flush_finished_deploys()
    task = getattr(daemon, "_deploy_close_task", None)
    if task is not None:
        await task


@pytest.mark.asyncio
@pytest.mark.parametrize("category", ["sleeping", ""])
async def test_a_clean_deploy_closes_its_terminal(
        daemon, project, monkeypatch, category):
    run_id = await _finished(daemon, project, monkeypatch)
    _category(daemon, monkeypatch, category)   # "" : evicted, no row at all
    await _pass(daemon, monkeypatch, idle=30.0)
    assert daemon._pty.closed == []            # the idle spell has just begun
    await _pass(daemon, monkeypatch)
    assert daemon._pty.closed == ["h-1"]
    assert daemon._review_find(run_id)["state"] == "ended"
    daemon._deploy_note_terminals()
    assert not daemon._deploy_stale_terms      # nothing left to End
    await _pass(daemon, monkeypatch)
    assert daemon._pty.closed == ["h-1"]


@pytest.mark.asyncio
@pytest.mark.parametrize("category", ["running", "waiting"])
async def test_a_busy_or_asking_session_is_left_open_and_restarts_the_clock(
        daemon, project, monkeypatch, category):
    run_id = await _finished(daemon, project, monkeypatch)
    await _pass(daemon, monkeypatch, idle=30.0)
    _category(daemon, monkeypatch, category)
    await _pass(daemon, monkeypatch)
    assert daemon._pty.closed == []
    assert run_id not in daemon._deploy_idle_since


@pytest.mark.asyncio
@pytest.mark.parametrize("old,new", [
    ("ci: done", "ci: started"), ("push: done", "push: skipped"),
    ("STEP security: done — clean\n", "")])
async def test_a_deploy_with_something_to_read_stays_open(
        daemon, project, monkeypatch, old, new):
    await _finished(daemon, project, monkeypatch, CLEAN.replace(old, new))
    await _pass(daemon, monkeypatch)
    assert daemon._pty.closed == []


@pytest.mark.asyncio
async def test_a_terminal_somebody_typed_into_afterwards_is_theirs(
        daemon, project, monkeypatch):
    run_id = await _finished(daemon, project, monkeypatch)
    after = daemon._review_find(run_id)["finished_at"] + 5
    # The snapshot's own shape: rows under their bucket, beside plain counts.
    daemon._agents_snapshot_cache = {
        "total": 1, "running": [],
        "sleeping": [{"session_id": "s-1", "prompt_at": after}]}
    await _pass(daemon, monkeypatch)
    daemon._agents_snapshot_cache = {}         # evicted later: still theirs
    await _pass(daemon, monkeypatch)
    assert daemon._pty.closed == []
    assert daemon._review_find(run_id)["keep_open"] is True


@pytest.mark.asyncio
async def test_another_runs_terminal_is_never_closed(daemon, project, monkeypatch):
    run_id = await _finished(daemon, project, monkeypatch)
    daemon._pty.terms["h-1"].name = "someone else"
    await _pass(daemon, monkeypatch)
    assert daemon._pty.closed == []
    assert daemon._review_find(run_id)["state"] == "done"


def test_a_review_or_merge_run_never_ends_itself():
    run = {"state": "done", "steps": [{"id": "push"}],
           "ledger": [{"id": "push", "status": "done"}]}
    assert review_run.finished_clean({**run, "mode": "deploy"})
    assert not review_run.finished_clean({**run, "mode": ""})
    assert not review_run.finished_clean({**run, "mode": "merge"})


MERGE_DONE = {"mode": "merge", "state": "done", "steps": [{"id": "merge"}],
              "ledger": [{"id": "review", "status": "done"},
                         {"id": "fix", "status": "skipped"},
                         {"id": "merge", "status": "done"}]}


def test_a_merge_is_clean_only_when_its_merge_step_landed():
    assert review_run.merge_finished_clean(MERGE_DONE)
    assert not review_run.merge_finished_clean({**MERGE_DONE, "mode": ""})
    assert not review_run.merge_finished_clean({**MERGE_DONE,
                                                "state": "reviewing"})
    failed = [dict(ln, status="failed") if ln["id"] == "merge" else ln
              for ln in MERGE_DONE["ledger"]]
    assert not review_run.merge_finished_clean({**MERGE_DONE,
                                                "ledger": failed})
    assert not review_run.merge_finished_clean({**MERGE_DONE,
                                                "ledger": failed[:2]})


async def _as_merge(daemon, project, monkeypatch):
    run_id = await _finished(daemon, project, monkeypatch)
    daemon._review_set(run_id, mode="merge", steps=MERGE_DONE["steps"],
                       ledger=[dict(ln) for ln in MERGE_DONE["ledger"]])
    return run_id


@pytest.mark.asyncio
async def test_a_clean_merge_closes_while_merge_all_waits_on_it(
        daemon, project, monkeypatch):
    """Merge all's chain waits on TERMINAL_OPEN_REFUSAL; a clean merge's
    terminal must close or the next branch never starts."""
    run_id = await _as_merge(daemon, project, monkeypatch)
    root = dispatch.normalise_root(str(project))
    daemon._merge_all_queue = {root: ["card/next"]}
    await _pass(daemon, monkeypatch)
    assert daemon._pty.closed == ["h-1"]
    assert daemon._review_find(run_id)["state"] == "ended"


@pytest.mark.asyncio
async def test_a_lone_merge_keeps_its_terminal(daemon, project, monkeypatch):
    await _as_merge(daemon, project, monkeypatch)
    daemon._merge_all_queue = {}
    await _pass(daemon, monkeypatch)
    assert daemon._pty.closed == []


LINK = "https://github.com/me/app/actions/runs/123456/job/789"
CI_WORDS = "the macOS job went red " + "x" * 260 + " " + LINK
CHECK_FAILED = CLEAN.replace("STEP ci: done — green",
                             f"STEP ci: failed — {CI_WORDS}")
CHECK_WAITING = CLEAN.replace(
    "STEP ci: done — green",
    f"STEP ci: waiting — waiting for a GitHub machine: Tests {LINK}")


def _row(daemon):
    daemon._deploy_note_terminals()
    daemon._deploy_forget()
    daemon._reconcile_deploy()
    projects = daemon.deploy_snapshot()["projects"]
    return projects[0] if projects else None


def _ci(entry):
    return next(s for s in entry["run"]["steps"] if s["id"] == "ci")


@pytest.mark.asyncio
async def test_check_failed_closes_after_the_idle_wait(
        daemon, project, monkeypatch):
    run_id = await _finished(daemon, project, monkeypatch, CHECK_FAILED)
    await _pass(daemon, monkeypatch, idle=30.0)
    assert daemon._pty.closed == []
    await _pass(daemon, monkeypatch)
    assert daemon._pty.closed == ["h-1"]
    rec = daemon._review_find(run_id)
    assert rec["state"] == "ended" and rec["closed_itself"] is True


@pytest.mark.asyncio
async def test_check_failed_stays_on_the_row_with_its_words_and_link(
        daemon, project, monkeypatch):
    run_id = await _finished(daemon, project, monkeypatch, CHECK_FAILED)
    await _pass(daemon, monkeypatch)
    later = time.time() - deploys.SHOW_FINISHED_SECONDS - 60
    daemon._review_set(run_id, finished_at=later)
    entry = _row(daemon)
    assert entry["held_run"] == ""
    assert entry["run"]["id"] == run_id
    assert _ci(entry)["status"] == "failed"
    assert _ci(entry)["words"].startswith("the macOS job went red")
    assert _ci(entry)["url"] == LINK
    published = next(r for r in daemon.review_snapshot()["runs"]
                     if r["id"] == run_id)
    assert [s["url"] for s in published["steps"] if s["id"] == "ci"] == [LINK]
    assert [s["url"] for s in published["ledger"] if s["id"] == "ci"] == [LINK]


@pytest.mark.asyncio
async def test_check_failed_line_goes_after_a_week(
        daemon, project, monkeypatch):
    run_id = await _finished(daemon, project, monkeypatch, CHECK_FAILED)
    await _pass(daemon, monkeypatch)
    old = time.time() - deploys.SHOW_FAILED_CHECK_SECONDS - 60
    daemon._review_set(run_id, finished_at=old)
    entry = _row(daemon)
    assert entry is None or entry["run"] == {}


@pytest.mark.asyncio
async def test_check_failed_line_goes_on_the_persons_end(
        daemon, project, monkeypatch):
    run_id = await _finished(daemon, project, monkeypatch, CHECK_FAILED)
    ok, detail = await daemon.end_review(run_id)
    assert ok, detail
    assert daemon._review_find(run_id)["closed_itself"] is False
    entry = _row(daemon)
    assert entry is None or entry["run"] == {}


@pytest.mark.asyncio
async def test_check_failed_line_is_replaced_by_a_newer_deploy(
        daemon, project, monkeypatch):
    run_id = await _finished(daemon, project, monkeypatch, CHECK_FAILED)
    await _pass(daemon, monkeypatch)
    old = daemon._review_find(run_id)
    newer = review_run.new_record(
        run_id="feedc0de", root=old["root"], project=old["project"],
        tool="claude", scope="", scope_line="", upstream="", steps=[],
        now=old["started_at"] + 60)
    newer["mode"] = "deploy"
    with daemon._review_lock:
        daemon._review_runs.append(newer)
    assert _row(daemon)["run"]["id"] == "feedc0de"


@pytest.mark.asyncio
@pytest.mark.parametrize("category", ["running", "waiting"])
async def test_check_failed_busy_session_is_left_open(
        daemon, project, monkeypatch, category):
    await _finished(daemon, project, monkeypatch, CHECK_FAILED)
    _category(daemon, monkeypatch, category)
    await _pass(daemon, monkeypatch)
    assert daemon._pty.closed == []


@pytest.mark.asyncio
async def test_check_failed_typed_into_afterwards_stays_open(
        daemon, project, monkeypatch):
    run_id = await _finished(daemon, project, monkeypatch, CHECK_FAILED)
    after = daemon._review_find(run_id)["finished_at"] + 5
    daemon._agents_snapshot_cache = {
        "sleeping": [{"session_id": "s-1", "prompt_at": after}]}
    await _pass(daemon, monkeypatch)
    assert daemon._pty.closed == []


@pytest.mark.asyncio
async def test_check_failed_another_terminal_is_never_closed(
        daemon, project, monkeypatch):
    run_id = await _finished(daemon, project, monkeypatch, CHECK_FAILED)
    daemon._pty.terms["h-1"].name = "someone else"
    await _pass(daemon, monkeypatch)
    assert daemon._pty.closed == []
    assert daemon._review_find(run_id)["closed_itself"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("old,new", [
    ("push: done", "push: failed"), ("push: done", "push: skipped"),
    ("fix: skipped", "fix: failed"), ("version: done", "version: failed"),
    ("security: done", "security: failed"),
    ("commit: skipped", "commit: failed"),
    ("fix: skipped", "fix: started"),
    ("STEP security: done — clean\n", "")])
async def test_check_failed_with_anything_else_wrong_stays_open(
        daemon, project, monkeypatch, old, new):
    steps = CHECK_FAILED.replace(old, new)
    assert steps != CHECK_FAILED
    await _finished(daemon, project, monkeypatch, steps)
    await _pass(daemon, monkeypatch)
    assert daemon._pty.closed == []


def test_check_failed_predicate_is_a_deploys_alone():
    run = {"state": "done", "steps": [{"id": "push"}, {"id": "ci"}],
           "ledger": [{"id": "push", "status": "done"},
                      {"id": "ci", "status": "failed"}]}
    assert review_run.finished_check_failed({**run, "mode": "deploy"})
    assert not review_run.finished_clean({**run, "mode": "deploy"})
    assert not review_run.finished_check_failed({**run, "mode": ""})
    assert not review_run.finished_check_failed({**run, "mode": "merge"})
    assert not review_run.finished_check_failed(
        {**run, "mode": "deploy", "state": "fixing"})
    assert not review_run.finished_check_failed(
        {**run, "mode": "deploy", "ledger": run["ledger"][:1]})


@pytest.mark.asyncio
async def test_check_waiting_closes_itself_and_stays_a_day(
        daemon, project, monkeypatch):
    run_id = await _finished(daemon, project, monkeypatch, CHECK_WAITING)
    await _pass(daemon, monkeypatch, idle=30.0)
    assert daemon._pty.closed == []
    await _pass(daemon, monkeypatch)
    assert daemon._pty.closed == ["h-1"]
    rec = daemon._review_find(run_id)
    assert rec["state"] == "ended" and rec["closed_itself"] is True
    daemon._review_set(run_id, finished_at=time.time()
                       - deploys.SHOW_WAITING_CHECK_SECONDS + 600)
    entry = _row(daemon)
    assert _ci(entry)["status"] == "waiting" and _ci(entry)["url"] == LINK
    daemon._review_set(run_id, finished_at=time.time()
                       - deploys.SHOW_WAITING_CHECK_SECONDS - 60)
    entry = _row(daemon)
    assert entry is None or entry["run"] == {}


@pytest.mark.asyncio
async def test_check_waiting_typed_into_afterwards_stays_open(
        daemon, project, monkeypatch):
    run_id = await _finished(daemon, project, monkeypatch, CHECK_WAITING)
    after = daemon._review_find(run_id)["finished_at"] + 5
    daemon._agents_snapshot_cache = {
        "sleeping": [{"session_id": "s-1", "prompt_at": after}]}
    await _pass(daemon, monkeypatch)
    assert daemon._pty.closed == []


def test_check_waiting_predicate_is_a_deploys_alone():
    run = {"state": "done", "steps": [{"id": "push"}, {"id": "ci"}],
           "ledger": [{"id": "push", "status": "done"},
                      {"id": "ci", "status": "waiting"}]}
    deploy = {**run, "mode": "deploy"}
    assert review_run.finished_check_waiting(deploy)
    assert not review_run.finished_check_failed(deploy)
    assert not review_run.finished_clean(deploy)
    assert not review_run.finished_check_waiting({**run, "mode": ""})
    assert not review_run.finished_check_waiting({**deploy, "state": "fixing"})


@pytest.mark.asyncio
@pytest.mark.parametrize("steps,outcome", [
    (CLEAN, "clean"), (CHECK_FAILED, "check_failed"),
    (CHECK_WAITING, "check_waiting")])
async def test_closing_itself_is_counted(
        daemon, project, monkeypatch, steps, outcome):
    sent = []

    class Sink:
        def track(self, event, props=None, **_kw):
            sent.append((event, props))

        def __getattr__(self, _name):
            return lambda *a, **k: None

    monkeypatch.setattr(daemon, "analytics", lambda: Sink())
    await _finished(daemon, project, monkeypatch, steps)
    await _pass(daemon, monkeypatch)
    assert [p for e, p in sent if e == "deploy_closed_itself"] \
        == [{"outcome": outcome}]


@pytest.mark.asyncio
@pytest.mark.parametrize("steps,kept", [
    (CHECK_FAILED, True), (CHECK_WAITING, True), (CLEAN, False)])
async def test_check_failed_line_survives_the_next_presses_stale_close(
        daemon, project, monkeypatch, steps, kept):
    """A review or a later-refused Deploy closes the idle terminal first;
    nothing replaced the deploy, so its failed check stays on the row."""
    sent = []

    class Sink:
        def track(self, event, props=None, **_kw):
            sent.append(event)

        def __getattr__(self, _name):
            return lambda *a, **k: None

    monkeypatch.setattr(daemon, "analytics", lambda: Sink())
    run_id = await _finished(daemon, project, monkeypatch, steps)

    def refused(**_kw):
        return False, "guarded"

    monkeypatch.setattr(dispatch, "adhoc_guard", refused)
    assert await daemon.start_review(str(project), "claude", []) \
        == (False, "guarded")
    assert daemon._pty.closed == ["h-1"]
    assert daemon._review_find(run_id)["state"] == "ended"
    assert daemon._review_find(run_id)["closed_itself"] is kept
    assert "deploy_closed_itself" not in sent
    entry = _row(daemon)
    shown = entry["run"].get("id") if entry else None
    # A clean run that is ended leaves the row, as before.
    assert shown == (run_id if kept else None)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode,marked", [("merge", True), ("deploy", False)])
async def test_a_landed_branch_merge_asks_whether_the_app_is_behind(
        daemon, project, monkeypatch, mode, marked):
    ok, run_id = await daemon.start_deploy(str(project))
    assert ok, run_id
    daemon._review_set(run_id, mode=mode)
    _write(run_id, "findings.md", FINDINGS)
    _write(run_id, "steps.md", CLEAN)
    _observe(daemon)
    _observe(daemon)
    assert daemon._review_find(run_id)["state"] == "done"
    assert bool(daemon._rb_stale_first) is marked
