"""A cleanly finished deploy closes its own terminal (docs/review-runs.md)."""

import pytest

from dark_army_daemon import daemon_review, dispatch, review_run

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
    ("ci: done", "ci: failed"), ("ci: done", "ci: started"),
    ("push: done", "push: skipped"), ("STEP security: done — clean\n", "")])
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
