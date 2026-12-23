"""The steps of a Start's own preparation, the memory of the one that failed,
and the resume a second press or Retry makes.

`test_dispatch_worktree.py`'s seam: a real `BoardStore` on a temp file,
`dispatch.spawn_local` recorded, a real git repository under `tmp_path`, so
every `git worktree` call is a real one. `docs/card-worktrees.md`, *Prepare,
then dispatch*; `plans/2026-12-05-background-worktree-creation.md`.
"""

import asyncio
import os
import threading
import time

import pytest

from dark_army_daemon import dispatch, trust_marks, worktrees
from tests.test_dispatch_worktree import (_git_calls, _make, _script, _settle,
                                           _stub, _trust, _worktree_calls,
                                           daemon, repo, _template_repo)

# The fixtures are re-exported so this module uses the same ones.
__all__ = ["daemon", "repo", "_template_repo"]

FAIL = "exit 3\n"


def _record_views(d, store, monkeypatch, cid) -> list:
    """The card's step view at every board publish."""
    views: list = []
    real = d._publish_board

    async def spy(*a, **k):
        views.append(d._worktree_prepare_view(store.get(cid)))
        return await real(*a, **k)

    monkeypatch.setattr(d, "_publish_board", spy)
    return views


def _record_steps(d, store, monkeypatch, cid) -> list:
    """The card's step number where it is recorded: after the preparation is
    marked and after each step it notes. A publish runs a loop turn later and
    may already read a newer step."""
    steps: list = []

    def spying(name):
        real = getattr(d, name)

        def spy(*a, **k):
            real(*a, **k)
            steps.append(_view(d, store, cid).get("step"))

        monkeypatch.setattr(d, name, spy)

    spying("_start_worktree_prepare")
    spying("_note_prepare_phase")
    return steps


def _assert_published_forward_to_the_end(views) -> None:
    """What the screen is promised: it never goes back and ends on the last
    of the three steps. It may miss one that had already passed."""
    running = [v for v in views if v]
    assert running and all(
        v["state"] == "running" and v["steps"] == 3 for v in running)
    steps = [v["step"] for v in running]
    assert steps == sorted(steps) and steps[-1] == 3, steps


def _finish_calls(d, monkeypatch) -> list:
    """The keywords `_finish_worktree` is handed, and it still runs."""
    seen: list = []
    real = d._finish_worktree

    def spy(*a, **k):
        seen.append(dict(k))
        return real(*a, **k)

    monkeypatch.setattr(d, "_finish_worktree", spy)
    return seen


def _view(d, store, cid) -> dict:
    return d._worktree_prepare_view(store.get(cid))


# --- the pure half ----------------------------------------------------------------------

def test_prepare_steps_and_view_are_pure_words():
    assert worktrees.prepare_steps(True) == ("create", "copy", "setup")
    assert worktrees.prepare_steps(False) == ("create", "copy")
    view = worktrees.prepare_view("copy", worktrees.prepare_steps(True))
    assert view == {
        "state": "running", "step": 2, "steps": 3,
        "label": "copying files in",
        "line": "Preparing workspace — step 2 of 3: copying files in"}
    failed = worktrees.prepare_view(
        "setup", worktrees.prepare_steps(True), failed=True, retry=True,
        own_terminal=True)
    assert failed["state"] == "failed" and failed["step"] == 3
    assert failed["line"] == "Stopped at step 3 of 3: running the project's " \
        "setup script"
    assert failed["retry"] is True and failed["own_terminal"] is True
    assert "retry" not in view
    steps = worktrees.prepare_steps(True)
    running = worktrees.prepare_view("setup", steps, started_at=1000.7)
    assert running["step_started_at"] == 1000
    assert type(running["step_started_at"]) is int
    for step in ("create", "copy"):
        assert "step_started_at" not in worktrees.prepare_view(
            step, steps, started_at=1000.7)
    assert "step_started_at" not in worktrees.prepare_view(
        "setup", steps, failed=True, started_at=1000.7)
    for bad in (0, -5, float("nan"), float("inf"), "x", None):
        assert "step_started_at" not in worktrees.prepare_view(
            "setup", steps, started_at=bad)
    # A step this preparation does not have, or an empty list, draws nothing.
    assert worktrees.prepare_view("setup", ("create", "copy")) == {}
    assert worktrees.prepare_view("bogus", worktrees.PREPARE_STEPS) == {}
    assert worktrees.prepare_view("create", ()) == {}


# --- the steps publish in order -----------------------------------------------------------

@pytest.mark.asyncio
async def test_steps_publish_in_order_with_a_setup_script(
        daemon, repo, monkeypatch, tmp_path):
    d, store = daemon
    opened: list = []
    _stub(d, monkeypatch, repo, opened)
    _trust(monkeypatch, tmp_path, repo)
    _script(repo, "exit 0\n")
    card = _make(store, repo)
    views = _record_views(d, store, monkeypatch, card["id"])
    recorded = _record_steps(d, store, monkeypatch, card["id"])

    ok, detail = await d.dispatch_card(card["id"], allow_unplanned=True)
    assert detail == worktrees.PREPARING_NOTE
    await _settle(d)
    assert len(opened) == 1
    assert recorded == [1, 2, 3]
    _assert_published_forward_to_the_end(views)
    assert not _view(d, store, card["id"]), "gone after the spawn"
    assert "worktree_prepare" not in d._decorate_card_for_snapshot(
        store.get(card["id"]), {})


@pytest.mark.asyncio
async def test_a_late_loop_may_skip_a_passed_step_and_loses_none(
        daemon, repo, monkeypatch, tmp_path):
    """A slow machine on purpose: the loop is held in the `copy` note until
    the executor has reported `setup`, so both notes run before a publish."""
    d, store = daemon
    opened: list = []
    _stub(d, monkeypatch, repo, opened)
    _trust(monkeypatch, tmp_path, repo)
    _script(repo, "exit 0\n")
    card = _make(store, repo)
    views = _record_views(d, store, monkeypatch, card["id"])
    recorded = _record_steps(d, store, monkeypatch, card["id"])

    # The script runs straight after `setup` is reported.
    setup_reported = threading.Event()
    real_run = d._run_worktree_setup

    def run_setup(*a, **k):
        setup_reported.set()
        return real_run(*a, **k)

    monkeypatch.setattr(d, "_run_worktree_setup", run_setup)
    waited: list = []
    real_note = d._note_prepare_phase

    def late_note(card_id, token, step):
        if step == "copy":
            # Blocks the loop on purpose. The bound only stops a fault from
            # hanging: wide, so a loaded machine never runs it out.
            waited.append(setup_reported.wait(timeout=60))
        real_note(card_id, token, step)

    monkeypatch.setattr(d, "_note_prepare_phase", late_note)

    await d.dispatch_card(card["id"], allow_unplanned=True)
    await _settle(d)
    assert waited == [True], "the loop was not late past the setup report"
    assert recorded == [1, 2, 3]
    _assert_published_forward_to_the_end(views)
    assert len(opened) == 1
    assert not _view(d, store, card["id"]), "no view left after the spawn"


@pytest.mark.asyncio
async def test_a_project_without_a_setup_script_has_two_steps(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub(d, monkeypatch, repo, opened)
    card = _make(store, repo)
    views = _record_views(d, store, monkeypatch, card["id"])

    await d.dispatch_card(card["id"], allow_unplanned=True)
    await _settle(d)
    assert len(opened) == 1
    running = [v for v in views if v]
    assert running and all(v["steps"] == 2 for v in running)
    assert [v["step"] for v in running][0] == 1
    assert max(v["step"] for v in running) == 2


@pytest.mark.asyncio
async def test_a_merge_preparation_reports_no_steps(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = _make(store, repo)
    noted: list = []
    monkeypatch.setattr(d, "_note_prepare_phase",
                        lambda *a, **k: noted.append(a))
    _p, _b, error = await d._prepare_worktree(card, repo)
    assert error == ""
    assert noted == []


# --- a failure names its step ---------------------------------------------------------------

async def _fail_at_setup(d, store, repo, monkeypatch, tmp_path):
    """A card whose setup script has failed once; returns `(card, script,
    runs file, opened)`."""
    opened: list = []
    _stub(d, monkeypatch, repo, opened)
    _trust(monkeypatch, tmp_path, repo)
    runs = tmp_path / "runs.txt"
    script = _script(repo, f'echo run >> "{runs}"\n{FAIL}')
    card = _make(store, repo)
    ok, detail = await d.dispatch_card(card["id"], allow_unplanned=True)
    assert detail == worktrees.PREPARING_NOTE
    await _settle(d)
    return card, script, runs, opened


@pytest.mark.asyncio
async def test_a_setup_failure_names_its_step_and_offers_retry(
        daemon, repo, monkeypatch, tmp_path):
    d, store = daemon
    card, _script_path, _runs, opened = await _fail_at_setup(
        d, store, repo, monkeypatch, tmp_path)
    got = store.get(card["id"])
    assert "exit 3" in got["dispatch_error"]
    assert got["dispatch_error"].startswith(
        worktrees.SETUP_FAILED_REFUSAL.split("{0}")[0])
    view = _view(d, store, card["id"])
    assert view["state"] == "failed"
    assert (view["step"], view["steps"]) == (3, 3)
    assert view["retry"] is True
    assert view["line"].startswith("Stopped at step 3 of 3")
    snap = d._decorate_card_for_snapshot(got, {})
    assert snap["worktree_prepare"] == view
    assert snap["dispatch_error"] == got["dispatch_error"]
    assert opened == []


@pytest.mark.asyncio
async def test_retry_after_a_setup_failure_runs_only_the_setup_step(
        daemon, repo, monkeypatch, tmp_path):
    d, store = daemon
    calls = _git_calls(d, monkeypatch)
    syncs: list = []
    real_sync = d._sync_pack_copies

    def sync(*a, **k):
        syncs.append(a)
        return real_sync(*a, **k)

    monkeypatch.setattr(d, "_sync_pack_copies", sync)
    marks: list = []
    real_mark = trust_marks.mark
    monkeypatch.setattr(trust_marks, "mark",
                        lambda *a, **k: (marks.append(a),
                                         real_mark(*a, **k))[1])
    finish = _finish_calls(d, monkeypatch)
    card, script, runs, opened = await _fail_at_setup(
        d, store, repo, monkeypatch, tmp_path)
    assert len(_worktree_calls(calls, "add")) == 1
    assert len(marks) == 1
    assert [k.get("resume") for k in finish] == ["create"]
    syncs_after_failure = len(syncs)

    with open(script, "w") as handle:
        handle.write(f'echo run >> "{runs}"\nexit 0\n')
    views = _record_views(d, store, monkeypatch, card["id"])
    ok, detail = await d.dispatch_card(card["id"], allow_unplanned=True)
    assert detail == worktrees.PREPARING_NOTE
    await _settle(d)

    assert [k.get("resume") for k in finish] == ["create", "setup"]
    assert len(_worktree_calls(calls, "add")) == 1, "the folder is not made twice"
    assert len(marks) == 1, "the trust copy is not taken twice"
    # The one more sync is the re-entry's own refresh of a recorded folder
    # (`_dispatch_card_locked`), never the copy step.
    assert len(syncs) == syncs_after_failure + 1
    assert runs.read_text().count("run") == 2
    path = worktrees.worktree_dir(repo, card["id"])
    assert len(opened) == 1 and opened[0]["kw"]["cwd"] == path
    steps = [v["step"] for v in views if v]
    assert steps and 2 not in steps, "the copy step did not run again"
    assert steps[-1] == 3


@pytest.mark.asyncio
async def test_a_folder_removed_by_hand_resumes_from_the_start(
        daemon, repo, monkeypatch, tmp_path):
    d, store = daemon
    calls = _git_calls(d, monkeypatch)
    finish = _finish_calls(d, monkeypatch)
    card, script, runs, opened = await _fail_at_setup(
        d, store, repo, monkeypatch, tmp_path)
    path = worktrees.worktree_dir(repo, card["id"])
    import shutil
    shutil.rmtree(path)
    with open(script, "w") as handle:
        handle.write(f'echo run >> "{runs}"\nexit 0\n')

    await d.dispatch_card(card["id"], allow_unplanned=True)
    await _settle(d)
    assert len(_worktree_calls(calls, "add")) == 2
    assert [k.get("resume") for k in finish] == ["create", "create"]
    assert len(opened) == 1 and opened[0]["kw"]["cwd"] == path


@pytest.mark.asyncio
async def test_clearing_the_reason_forgets_the_failed_step(
        daemon, repo, monkeypatch, tmp_path):
    d, store = daemon
    finish = _finish_calls(d, monkeypatch)
    card, script, runs, opened = await _fail_at_setup(
        d, store, repo, monkeypatch, tmp_path)
    assert _view(d, store, card["id"])
    got, _detail = await d.reset_card(card["id"])
    assert got is not None and got["dispatch_error"] == ""
    assert _view(d, store, card["id"]) == {}
    with open(script, "w") as handle:
        handle.write(f'echo run >> "{runs}"\nexit 0\n')

    await d.dispatch_card(card["id"], allow_unplanned=True)
    await _settle(d)
    assert [k.get("resume") for k in finish] == ["create", "create"]
    assert len(opened) == 1


@pytest.mark.asyncio
async def test_an_add_failure_is_step_one(daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub(d, monkeypatch, repo, opened)
    card = _make(store, repo)
    path = worktrees.worktree_dir(repo, card["id"])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write("in the way\n")

    await d.dispatch_card(card["id"], allow_unplanned=True)
    await _settle(d)
    assert store.get(card["id"])["dispatch_error"] == \
        worktrees.ADD_FAILED_REFUSAL
    view = _view(d, store, card["id"])
    assert view["state"] == "failed" and view["step"] == 1
    assert view["steps"] == 2 and view["retry"] is True
    assert opened == []


@pytest.mark.asyncio
async def test_a_setup_gate_refusal_is_filed_under_the_setup_step(
        daemon, repo, monkeypatch, tmp_path):
    d, store = daemon
    opened: list = []
    _stub(d, monkeypatch, repo, opened)
    _trust(monkeypatch, tmp_path, repo, claude=False)
    _script(repo, "exit 0\n")
    card = _make(store, repo)

    await d.dispatch_card(card["id"], allow_unplanned=True)
    await _settle(d)
    assert store.get(card["id"])["dispatch_error"] == \
        worktrees.SETUP_UNTRUSTED_REFUSAL
    view = _view(d, store, card["id"])
    assert (view["state"], view["step"], view["steps"]) == ("failed", 3, 3)


@pytest.mark.asyncio
async def test_a_gate_refusal_never_lets_a_retry_skip_an_unfinished_copy(
        daemon, repo, monkeypatch, tmp_path):
    """The copy step raised (the folder is there, its copies are not); the
    next press is refused by the setup gate, which is drawn under `setup`.
    The press after that must run the copy step, not skip to the script."""
    d, store = daemon
    opened: list = []
    _stub(d, monkeypatch, repo, opened)
    _trust(monkeypatch, tmp_path, repo)
    runs = tmp_path / "runs.txt"
    _script(repo, f'echo run >> "{runs}"\nexit 0\n')
    finish = _finish_calls(d, monkeypatch)
    real_mark = trust_marks.mark
    marks: list = []

    def mark_failing_once(*a, **k):
        marks.append(a)
        if len(marks) == 1:
            raise OSError("the copy broke")
        return real_mark(*a, **k)

    monkeypatch.setattr(trust_marks, "mark", mark_failing_once)
    card = _make(store, repo)
    await d.dispatch_card(card["id"], allow_unplanned=True)
    await _settle(d)
    assert _view(d, store, card["id"])["step"] == 2

    _trust(monkeypatch, tmp_path, repo, claude=False)
    await d.dispatch_card(card["id"], allow_unplanned=True)
    await _settle(d)
    assert store.get(card["id"])["dispatch_error"] == \
        worktrees.SETUP_UNTRUSTED_REFUSAL
    assert _view(d, store, card["id"])["step"] == 3

    _trust(monkeypatch, tmp_path, repo)
    await d.dispatch_card(card["id"], allow_unplanned=True)
    await _settle(d)
    assert [k.get("resume") for k in finish] == ["create", "copy"]
    assert len(marks) == 2, "the copy step ran again"
    assert len(opened) == 1


# --- Retry is Start --------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_retry_is_refused_when_dispatch_is_off(
        daemon, repo, monkeypatch, tmp_path):
    d, store = daemon
    card, _script_path, _runs, opened = await _fail_at_setup(
        d, store, repo, monkeypatch, tmp_path)
    started: list = []
    monkeypatch.setattr(d, "_start_worktree_prepare",
                        lambda *a, **k: started.append(a))
    d.board_dispatch_enabled = False

    ok, detail = await d.dispatch_card(card["id"], allow_unplanned=True)
    assert not ok and "not allowed to start sessions" in detail
    assert started == [] and opened == []
    assert _view(d, store, card["id"])["state"] == "failed"
    assert card["id"] in d._worktree_prepare_failed


@pytest.mark.asyncio
async def test_retry_on_a_full_project_queues_like_start(
        daemon, repo, monkeypatch, tmp_path):
    d, store = daemon
    card, _script_path, _runs, opened = await _fail_at_setup(
        d, store, repo, monkeypatch, tmp_path)
    other = _make(store, repo, title="another card")
    started: list = []
    monkeypatch.setattr(d, "_start_worktree_prepare",
                        lambda *a, **k: started.append(a))
    # Another card of the project is being prepared: the project is full.
    d._worktree_preparing = {other["id"]: {
        "project": card["project"], "root": repo, "since": time.time(),
        "token": "x"}}

    ok, detail = await d.dispatch_card(card["id"], allow_unplanned=True)
    assert store.get(card["id"])["queue_state"] == "queued"
    assert started == [] and opened == []


@pytest.mark.asyncio
async def test_a_batch_failure_offers_no_retry(
        daemon, repo, monkeypatch, tmp_path):
    d, store = daemon
    opened: list = []
    _stub(d, monkeypatch, repo, opened)
    _trust(monkeypatch, tmp_path, repo)
    _script(repo, FAIL)
    os.makedirs(os.path.join(repo, "plans"))
    cards = []
    for i in (1, 2):
        card = _make(store, repo, title=f"card {i}", column_name="prep")
        plan = os.path.join(repo, "plans", f"card-{i}.md")
        with open(plan, "w") as handle:
            handle.write(f"# card {i}\n")
        card, detail = store.attach_plan(card["id"], plan, "")
        assert card is not None, detail
        cards.append(card)

    ok, detail = await d.start_cards([c["id"] for c in cards])
    assert ok
    await _settle(d)
    view = _view(d, store, cards[0]["id"])
    assert view["state"] == "failed" and view["retry"] is False
    assert opened == []


# --- the memory is careful ------------------------------------------------------------------

@pytest.mark.asyncio
async def test_a_late_report_from_an_old_task_is_ignored(daemon, repo):
    d, store = daemon
    card = _make(store, repo)
    entry = {"project": "bob", "root": repo, "since": 1.0, "token": "new",
             "phase": "create", "steps": worktrees.PREPARE_STEPS,
             "resume": ""}
    d._worktree_preparing = {card["id"]: entry}
    d._note_prepare_phase(card["id"], "old", "copy")
    assert d._worktree_preparing == {card["id"]: entry}
    d._note_prepare_phase("someone-else", "new", "copy")
    assert d._worktree_preparing == {card["id"]: entry}
    d._note_prepare_phase(card["id"], "new", "copy")
    assert d._worktree_preparing[card["id"]]["phase"] == "copy"
    await _settle(d)
    # A step this preparation does not have is not taken.
    d._worktree_preparing = {card["id"]: dict(
        entry, steps=("create", "copy"))}
    d._note_prepare_phase(card["id"], "new", "setup")
    assert d._worktree_preparing[card["id"]]["phase"] == "create"


@pytest.mark.asyncio
async def test_a_restart_forgets_the_step_but_start_still_resumes_from_disk(
        daemon, repo, monkeypatch, tmp_path):
    from dark_army_daemon.daemon import BobDaemon
    d, store = daemon
    card, script, runs, _opened = await _fail_at_setup(
        d, store, repo, monkeypatch, tmp_path)
    assert _view(d, store, card["id"])

    fresh = BobDaemon(sessions_path=tmp_path / "sessions2.json")
    fresh._board = store
    opened: list = []
    _stub(fresh, monkeypatch, repo, opened)
    calls = _git_calls(fresh, monkeypatch)
    assert _view(fresh, store, card["id"]) == {}
    with open(script, "w") as handle:
        handle.write(f'echo run >> "{runs}"\nexit 0\n')

    await fresh.dispatch_card(card["id"], allow_unplanned=True)
    await _settle(fresh)
    assert not _worktree_calls(calls, "add"), "the folder on disk is reused"
    assert len(opened) == 1


@pytest.mark.asyncio
async def test_only_a_running_setup_step_carries_a_start_instant(
        daemon, repo, monkeypatch, tmp_path):
    d, store = daemon
    card, _s, _r, _o = await _fail_at_setup(
        d, store, repo, monkeypatch, tmp_path)
    failed = _view(d, store, card["id"])
    d._worktree_preparing = {card["id"]: {
        "project": "bob", "root": repo, "since": time.time(), "token": "t",
        "phase": "copy", "phase_since": 1700000000.5,
        "steps": worktrees.PREPARE_STEPS, "resume": ""}}
    running = _view(d, store, card["id"])
    for view in (failed, running):
        assert view
        assert "since" not in view
        assert "step_started_at" not in view
        assert not any(isinstance(v, float) for v in view.values())
    d._worktree_preparing = {card["id"]: dict(
        d._worktree_preparing[card["id"]], phase="setup")}
    setup = _view(d, store, card["id"])
    assert setup["step_started_at"] == 1700000000
    assert type(setup["step_started_at"]) is int


@pytest.mark.asyncio
async def test_the_setup_instant_is_stamped_once_and_never_moves(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = _make(store, repo)
    entry = {"project": "bob", "root": repo, "since": 1.0, "token": "t",
             "phase": "copy", "phase_since": 1.0,
             "steps": worktrees.PREPARE_STEPS, "resume": ""}
    d._worktree_preparing = {card["id"]: entry}
    clock = iter([5000.0, 5001.0, 5002.0])
    monkeypatch.setattr(time, "time", lambda: next(clock))
    published: list = []
    real = d._publish_board

    async def spy(*a, **k):
        published.append(1)
        return await real(*a, **k)

    monkeypatch.setattr(d, "_publish_board", spy)
    d._note_prepare_phase(card["id"], "t", "setup")
    first = d._worktree_preparing[card["id"]]["phase_since"]
    assert first == 5000.0
    d._note_prepare_phase(card["id"], "t", "setup")
    assert d._worktree_preparing[card["id"]]["phase_since"] == first
    assert _view(d, store, card["id"])["step_started_at"] == 5000
    await _settle(d)
    assert len(published) == 1


@pytest.mark.asyncio
async def test_a_real_setup_run_publishes_its_instant_once(
        daemon, repo, monkeypatch, tmp_path):
    d, store = daemon
    opened: list = []
    _stub(d, monkeypatch, repo, opened)
    _trust(monkeypatch, tmp_path, repo)
    _script(repo, "exit 0\n")
    card = _make(store, repo)
    views = _record_views(d, store, monkeypatch, card["id"])
    await d.dispatch_card(card["id"], allow_unplanned=True)
    await _settle(d)
    running = [v for v in views if v]
    third = [v for v in running if v["step"] == 3]
    assert third and all("step_started_at" in v for v in third)
    assert len({v["step_started_at"] for v in third}) == 1
    assert not any("step_started_at" in v for v in running if v["step"] < 3)


@pytest.mark.asyncio
async def test_a_resume_at_setup_stamps_the_script_s_own_start(
        daemon, repo, monkeypatch, tmp_path):
    d, store = daemon
    card, script, runs, _opened = await _fail_at_setup(
        d, store, repo, monkeypatch, tmp_path)
    with open(script, "w") as handle:
        handle.write(f'echo run >> "{runs}"\nexit 0\n')
    views = _record_views(d, store, monkeypatch, card["id"])
    pressed = int(time.time())
    await d.dispatch_card(card["id"], allow_unplanned=True)
    await _settle(d)
    third = [v for v in views if v and v["step"] == 3]
    assert third and all(v["step_started_at"] >= pressed for v in third)


class _Recorder:
    def __init__(self):
        self.events: list = []

    def track(self, name, props=None):
        self.events.append((name, dict(props or {})))


@pytest.mark.asyncio
async def test_setup_runs_are_counted_but_merge_checks_are_not(
        daemon, repo, monkeypatch, tmp_path):
    d, store = daemon
    rec = _Recorder()
    monkeypatch.setattr(d, "analytics", lambda: rec)
    opened: list = []
    _stub(d, monkeypatch, repo, opened)
    _trust(monkeypatch, tmp_path, repo)
    _script(repo, "exit 0\n")
    card = _make(store, repo)
    await d.dispatch_card(card["id"], allow_unplanned=True)
    await _settle(d)
    assert len(rec.events) == 1
    name, props = rec.events[0]
    assert name == "card_setup_ran" and props["status"] == "ok"
    assert type(props["duration_seconds"]) is int
    assert props["resumed"] is False
    rec.events.clear()
    # The merge-check path calls the runner directly and records nothing.
    path = worktrees.worktree_dir(repo, card["id"])
    d._run_worktree_setup(repo, path, card["id"], "b")
    assert rec.events == []


@pytest.mark.asyncio
async def test_a_failing_setup_run_is_counted_failed(
        daemon, repo, monkeypatch, tmp_path):
    d, store = daemon
    rec = _Recorder()
    monkeypatch.setattr(d, "analytics", lambda: rec)
    await _fail_at_setup(d, store, repo, monkeypatch, tmp_path)
    assert [(n, p["status"], p["resumed"]) for n, p in rec.events] == [
        ("card_setup_ran", "failed", False)]


@pytest.mark.asyncio
async def test_the_failure_goes_with_the_card(daemon, repo, monkeypatch,
                                              tmp_path):
    d, store = daemon
    card, _s, _r, _o = await _fail_at_setup(
        d, store, repo, monkeypatch, tmp_path)
    assert card["id"] in d._worktree_prepare_failed
    ok, _detail = await d.delete_card(card["id"])
    assert ok
    assert card["id"] not in d._worktree_prepare_failed
    await asyncio.sleep(0)
