"""The Chief Agent's Rebuild & restart in the daemon (`daemon_rebuild.py`).

A temp git repository stands in for Dark Army's own checkout, a temp board for
the board and a stub observer for the menu-bar app. Nothing here builds,
installs or restarts anything.
"""

from __future__ import annotations

import asyncio
import inspect
import os
import subprocess
import time

import pytest

from dark_army_daemon import (channel_server, chief_rebuild as cr, daemon_board,
                              event_log,
                              daemon_handoff_verbs as hv, deploys, merges,
                              paths, rebuild_state)
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon
from tests.gate_setup import commit_all, copy_repo


def _git(root, *args) -> str:
    done = subprocess.run(["git", *args], cwd=str(root), capture_output=True,
                          text=True, env=merges.merge_env())
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def _write(root, rel, text):
    path = os.path.join(str(root), rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write(text)


def _commit(root, rel, text, message="work"):
    _write(root, rel, text)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", message)


class _Clock:
    def __init__(self):
        self.now = 1_000_000.0
        self.step = 0.0


class _App:
    """The menu-bar app: records what it is told; the test answers for it."""

    def __init__(self):
        self.builds = 0
        self.restarts = []
        self.on_build = None
        self.on_restart = None

    def on_standing_build(self):
        self.builds += 1
        if self.on_build:
            self.on_build()

    def on_standing_restart(self, commit):
        self.restarts.append(commit)
        if self.on_restart:
            self.on_restart(commit)


class _World:
    def __init__(self, tmp_path, monkeypatch, template):
        self.tmp = tmp_path
        self.clock = _Clock()
        self.mp = monkeypatch
        template, self.running = template
        self.root = copy_repo(template, tmp_path / "checkout")
        monkeypatch.setattr(paths, "CHIEF_REBUILD_PATH",
                            tmp_path / "chief-rebuild.json")
        monkeypatch.setattr(paths, "REBUILD_STAMP_PATH",
                            tmp_path / "rebuild-stamp.json")
        monkeypatch.setattr(daemon_board, "_find_own_checkout",
                            lambda: str(self.root))
        self.store = BoardStore(tmp_path / "board.db")
        self.store.connect()
        self.app = _App()
        self.daemons = []

    def daemon(self, version=None):
        d = BobDaemon(sessions_path=self.tmp / f"s{len(self.daemons)}.json")
        d._board = self.store
        d._running_version = f"main+0@{version or self.running}"
        d._rebuild = {**rebuild_state.snapshot_defaults(), "available": True}
        d.add_observer(self.app)
        d.events, d.diary = [], []
        self.mp.setattr(d, "track_event",
                        lambda e, p=None, **kw: d.events.append((e, p)))
        self.mp.setattr(d, "_log_event",
                        lambda kind, **kw: d.diary.append((kind, kw)))
        self.mp.setattr(d, "_carries_chief_handoff", lambda sid: sid == "lead")
        self.mp.setattr(d, "_lead_of", lambda sid: None)
        d._standing_now = lambda: self.clock.now

        async def sleep(_seconds):
            await asyncio.sleep(0.001)
            self.clock.now += self.clock.step

        d._standing_sleep = sleep
        self.daemons.append(d)
        return d

    def merge(self, title="Quiet icons", rel="host/dark_army_daemon/b.py",
              card=True):
        """A card's branch merged into main, as Review & merge leaves it."""
        cid = ""
        if card:
            made, detail = self.store.create({
                "title": title, "project": "bob", "root": str(self.root),
                "prompt": "go", "tool": "claude", "column_name": "done"})
            assert made, detail
            cid = made["id"]
        name = f"card/{len(os.listdir(self.root))}-{title[:4]}".replace(" ", "")
        name += cid[:6]
        _git(self.root, "checkout", "-q", "-b", name)
        _commit(self.root, rel, title + cid + "\n")
        _git(self.root, "checkout", "-q", "main")
        message = f"Merge {name}: {title}"
        if cid:
            message += f"\n\nCard: {cid}\nReview: SHIP"
        _git(self.root, "merge", "-q", "--no-ff", name, "-m", message)
        return cid

    def head(self):
        return _git(self.root, "rev-parse", "HEAD")


@pytest.fixture(scope="module")
def _checkout(tmp_path_factory):
    """The checkout every test starts from, built once and copied, and its commit."""
    root = tmp_path_factory.mktemp("rebuild-template")
    _write(root, "host/dark_army_daemon/a.py", "one\n")
    commit_all(root)
    return root, _git(root, "rev-parse", "--short", "HEAD")


@pytest.fixture
def world(tmp_path, monkeypatch, _checkout):
    w = _World(tmp_path, monkeypatch, _checkout)
    try:
        yield w
    finally:
        for d in w.daemons:
            if d._rb_task is not None:
                d._rb_task.cancel()
        w.store.close()


async def _until(check, seconds=60.0):
    """Wait by the clock. A guard against a hang, never a speed check: a press
    runs some twenty real git processes before its build, and a loaded Mac
    took over 5 s for them."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return
        await asyncio.sleep(0.005)
    raise AssertionError("never happened")


async def _finished(d):
    await _until(lambda: d._rb_task is None or d._rb_task.done())


def _notes(d):
    return list(d._chief_state().get("held_notes") or [])


def _build_ok(d, world, ok=True, error=""):
    world.app.on_build = lambda: asyncio.get_running_loop().call_soon(
        d.standing_build_done, ok, error)


def _restart_answer(d, world, answer="restarting"):
    world.app.on_restart = lambda _c: asyncio.get_running_loop().call_soon(
        d.standing_restart_answer, answer)


async def _press(d):
    return await d.handoff_action("lead", "rebuild",
                                  {"standing_decision": True})


# -- the offer ------------------------------------------------------------------

@pytest.mark.asyncio
async def test_two_merges_minutes_apart_give_one_line(world):
    d = world.daemon()
    world.merge("Quiet icons")
    d._standing_merge_landed()
    world.clock.now += 300
    await d._standing_offer_tick()
    assert _notes(d) == []
    world.merge("Remote control")
    d._standing_merge_landed()
    world.clock.now += cr.SETTLE_SECONDS
    await d._standing_offer_tick()
    notes = _notes(d)
    assert len(notes) == 1
    assert "Quiet icons" in notes[0] and "Remote control" in notes[0]
    # No second line for the same tip.
    d._standing_mark_stale()
    world.clock.now += cr.SETTLE_SECONDS
    await d._standing_offer_tick()
    assert len(_notes(d)) == 1


@pytest.mark.asyncio
async def test_a_steady_stream_of_merges_is_offered_after_half_an_hour(world):
    d = world.daemon()
    world.merge("Quiet icons")
    for _ in range(4):
        d._standing_merge_landed()
        world.clock.now += 500
        await d._standing_offer_tick()
    assert len(_notes(d)) == 1


@pytest.mark.parametrize("rel", ["docs/x.md", "plans/x.md",
                                 "host/tests/test_x.py", "ios/BobPhone/x.swift"])
@pytest.mark.asyncio
async def test_no_offer_for_work_that_is_not_the_app(world, rel):
    d = world.daemon()
    world.merge("Notes only", rel=rel)
    d._standing_merge_landed()
    world.clock.now += cr.SETTLE_SECONDS
    await d._standing_offer_tick()
    assert _notes(d) == []


@pytest.mark.asyncio
async def test_no_offer_with_the_switch_off_then_one_when_on(world):
    d = world.daemon()
    d.chief_rebuilds_enabled = False
    world.merge()
    d._standing_merge_landed()
    world.clock.now += cr.SETTLE_SECONDS
    await d._standing_offer_tick()
    assert _notes(d) == []
    d.chief_rebuilds_enabled = True
    await d._standing_offer_tick()
    assert len(_notes(d)) == 1


@pytest.mark.asyncio
async def test_within_the_hour_the_offer_waits_for_the_hour(world):
    d = world.daemon()
    d._standing_record()["last_attempt_at"] = world.clock.now
    world.merge()
    d._standing_merge_landed()
    world.clock.now += cr.SETTLE_SECONDS
    await d._standing_offer_tick()
    assert _notes(d) == []
    world.clock.now += cr.MIN_BETWEEN_SECONDS
    await d._standing_offer_tick()
    assert len(_notes(d)) == 1


# -- the press -------------------------------------------------------------------

@pytest.mark.asyncio
async def test_the_marker_on_a_live_hand_off_is_accepted_not_done(world):
    d = world.daemon()
    world.merge()
    ok, detail, _ = await _press(d)
    assert ok and detail == cr.ACCEPTED
    await _until(lambda: world.app.builds == 1)
    kind, fields = next(x for x in d.diary if x[0] == "handoff_action")
    assert fields["detail"]["standing_decision"] is True
    assert fields["detail"]["persons_word"] == ""


@pytest.mark.asyncio
async def test_a_second_press_is_busy(world):
    d = world.daemon()
    world.merge()
    assert (await _press(d))[0]
    ok, detail, _ = await _press(d)
    assert not ok and detail == cr.WORDS["busy"]


@pytest.mark.asyncio
async def test_no_hand_off_no_press(world):
    d = world.daemon()
    world.merge()
    ok, detail, _ = await d.handoff_action(
        "stranger", "rebuild", {"standing_decision": True})
    assert not ok and detail == hv.HANDOFF_REFUSAL
    assert world.app.builds == 0 and d._rb_task is None


@pytest.mark.parametrize("args", [{}, {"standing_decision": "true"},
                                  {"standing_decision": 1}])
@pytest.mark.asyncio
async def test_without_the_exact_marker_or_a_word_it_names_both_ways(
        world, args):
    d = world.daemon()
    world.merge()
    ok, detail, _ = await d.handoff_action("lead", "rebuild", args)
    assert not ok and detail == hv.REBUILD_WORD_REFUSAL
    assert "persons_word" in detail and "standing_decision" in detail


@pytest.mark.asyncio
async def test_the_marker_opens_nothing_else(world, monkeypatch):
    d = world.daemon()
    started = []

    async def deploy(root):
        started.append(root)
        return True, "x"

    monkeypatch.setattr(d, "start_deploy", deploy)
    for action in ("deploy", "delete_done", "hide_live"):
        ok, detail, _ = await d.handoff_action(
            "lead", action, {"standing_decision": True, "root": "/r"})
        assert not ok and detail == hv.WORD_REFUSAL
    entries = [{"id": "send:restart", "section": "", "title": "Restart",
                "kind": "button", "crumb": ""}]
    monkeypatch.setattr(d, "_setting_inventory_entries", lambda: entries)
    ok, detail, _ = await d.handoff_action(
        "lead", "setting", {"row": "send:restart", "standing_decision": True})
    assert not ok and detail == hv.WORD_REFUSAL
    assert started == []


@pytest.mark.parametrize("how", ["tracked", "staged", "untracked"])
@pytest.mark.asyncio
async def test_unsaved_edits_under_app_paths_refuse_and_are_named(world, how):
    d = world.daemon()
    world.merge()
    rel = ("host/dark_army_daemon/a.py" if how != "untracked"
           else "host/dark_army_daemon/new.py")
    _write(world.root, rel, "changed\n")
    if how == "staged":
        _git(world.root, "add", rel)
    ok, detail, _ = await _press(d)
    assert not ok and rel in detail
    assert d.events[-2][1]["reason"] == "unsaved_edits"


@pytest.mark.asyncio
async def test_a_scratch_file_in_the_root_blocks_nothing(world):
    d = world.daemon()
    world.merge()
    _write(world.root, "scratch", "x\n")
    assert (await _press(d))[0]


@pytest.mark.asyncio
async def test_a_checkout_off_main_is_refused(world):
    d = world.daemon()
    world.merge()
    _git(world.root, "checkout", "-q", "-b", "side", "HEAD~1")
    ok, detail, _ = await _press(d)
    assert not ok and detail == cr.WORDS["not_on_main"]


@pytest.mark.asyncio
async def test_an_unreadable_version_is_never_nothing_new(world):
    d = world.daemon()
    d._running_version = "unknown"
    ok, detail, _ = await _press(d)
    assert not ok and detail == cr.WORDS["unknown_build"]


# -- the line makes room ----------------------------------------------------------

@pytest.mark.asyncio
async def test_a_merge_under_way_finishes_first_and_no_new_one_starts(world):
    d = world.daemon()
    world.merge()
    d._merging = {"other": {"root": "/x", "token": "t", "since": 0}}
    assert (await _press(d))[0]
    await asyncio.sleep(0.05)
    assert world.app.builds == 0 and d._restart_hold() == "waiting"
    assert await d._review_merge_turn_taken("c1", "/x")
    d._merging = {}
    await _until(lambda: world.app.builds == 1)
    assert d._restart_hold() == "building"


@pytest.mark.asyncio
async def test_a_running_review_helper_finishes_first(world):
    d = world.daemon()
    world.merge()
    d._consults["c9"] = {"purpose": "review_merge", "root": "/x"}
    assert (await _press(d))[0]
    await asyncio.sleep(0.05)
    assert world.app.builds == 0
    d._consults.clear()
    await _until(lambda: world.app.builds == 1)


@pytest.mark.asyncio
async def test_a_live_branch_merge_in_this_checkout_is_waited_for(
        world, monkeypatch):
    d = world.daemon()
    world.merge()
    runs = {os.path.realpath(str(world.root)): {"state": "reviewing"}}
    monkeypatch.setattr(d, "_deploy_runs_by_root", lambda mode=deploys.MODE: runs)
    assert (await _press(d))[0]
    await asyncio.sleep(0.05)
    assert world.app.builds == 0
    runs.clear()
    await _until(lambda: world.app.builds == 1)


@pytest.mark.asyncio
async def test_no_gap_in_half_an_hour_releases_the_line(world):
    d = world.daemon()
    world.merge()
    d._merging = {"other": {"root": "/x"}}
    assert (await _press(d))[0]
    world.clock.step = 600
    await _finished(d)
    assert world.app.builds == 0 and d._restart_hold() == ""
    assert d._standing_record()["outcome"] == "no_gap"
    assert len([n for n in _notes(d) if "No restart" in n]) == 1


@pytest.mark.asyncio
async def test_switching_it_off_while_waiting_installs_nothing(world):
    d = world.daemon()
    world.merge()
    d._merging = {"other": {"root": "/x"}}
    assert (await _press(d))[0]
    d.chief_rebuilds_enabled = False
    await _finished(d)
    assert world.app.builds == 0 and d._restart_hold() == ""


@pytest.mark.asyncio
async def test_switching_it_off_while_building_installs_nothing(world):
    d = world.daemon()
    world.merge()
    assert (await _press(d))[0]
    await _until(lambda: world.app.builds == 1)
    d.chief_rebuilds_enabled = False
    d.standing_build_done(True, "")
    await _finished(d)
    assert world.app.restarts == [] and d._restart_hold() == ""


@pytest.mark.asyncio
async def test_the_persons_own_press_ends_a_waiting_one(world):
    d = world.daemon()
    world.merge()
    d._merging = {"other": {"root": "/x"}}
    assert (await _press(d))[0]
    d.set_rebuild_state({"available": True, "rebuilding": True})
    await asyncio.sleep(0.02)
    assert d._rb_task is None and world.app.builds == 0
    record = d._standing_record()
    assert record["state"] == "" and record["decided_by"] == "person"
    assert record["last_attempt_at"] == world.clock.now


@pytest.mark.asyncio
async def test_a_merge_waits_during_the_persons_own_rebuild(world):
    d = world.daemon()
    d.set_rebuild_state({"available": True, "rebuilding": True})
    assert d._restart_hold() == "building"
    ok, detail = await d.merge_cards([("x", "y")])
    assert not ok and detail == merges.BATCH_HELD_REFUSAL
    d.set_rebuild_state({"available": True, "rebuilding": False})
    assert d._restart_hold() == ""


# -- the quiet moment ---------------------------------------------------------------

async def _to_ready(d, world):
    world.merge()
    _build_ok(d, world)
    assert (await _press(d))[0]


@pytest.mark.parametrize("what", ["prompt", "typing", "answering", "launch"])
@pytest.mark.asyncio
async def test_each_keeps_the_restart_waiting_then_five_minutes_end_it(
        world, monkeypatch, what):
    d = world.daemon()
    if what == "prompt":
        d._permission_requests = {"r1": {}}
    elif what == "typing":
        _restart_answer(d, world, "typing")
    elif what == "answering":
        d._answering = {"s1"}
    else:
        monkeypatch.setattr(d, "_launch_inflight", lambda cards: [{"id": "c"}])
    world.merge()
    _build_ok(d, world)
    # A prompt is not looked at before the build: ask the daemon directly.
    ok, _ = await d.request_standing_rebuild("lead")
    if what == "prompt":
        assert not ok
        d._permission_requests = {}
        assert (await _press(d))[0]
        d._permission_requests = {"r1": {}}
    await _until(lambda: world.app.builds == 1)
    await asyncio.sleep(0.05)
    assert d._rb_task is not None and not d._rb_task.done()
    if what != "typing":
        assert world.app.restarts == []
    world.clock.step = 100
    await _finished(d)
    record = d._standing_record()
    assert record["outcome"] == "no_gap" and record["failed_commit"] == ""
    assert d._restart_hold() == ""


@pytest.mark.asyncio
async def test_a_failed_build_tells_once_and_is_never_retried(world):
    d = world.daemon()
    world.merge()
    _build_ok(d, world, ok=False, error="boom")
    assert (await _press(d))[0]
    await _finished(d)
    record = d._standing_record()
    assert record["outcome"] == "build_failed"
    assert record["failed_commit"] == world.head()
    assert len([n for n in _notes(d) if n.startswith("\u26a0")]) == 1
    assert d._restart_hold() == "" and world.app.restarts == []
    world.clock.now += cr.MIN_BETWEEN_SECONDS + 1
    ok, detail, _ = await _press(d)
    assert not ok and detail == cr.WORDS["same_failed"]
    # A docs merge does not open it again; an app merge does.
    world.merge("Docs", rel="docs/y.md")
    assert (await _press(d))[1] == cr.WORDS["same_failed"]
    world.merge("Fix", rel="host/dark_army_daemon/fix.py")
    assert (await _press(d))[0]
    await _until(lambda: world.app.builds == 2)


@pytest.mark.asyncio
async def test_a_commit_made_during_the_build_installs_nothing(world):
    d = world.daemon()
    world.merge()
    assert (await _press(d))[0]
    await _until(lambda: world.app.builds == 1)
    _commit(world.root, "host/dark_army_daemon/late.py", "late\n")
    d.standing_build_done(True, "")
    await _finished(d)
    record = d._standing_record()
    assert record["outcome"] == "moved" and record["failed_commit"] == ""
    assert world.app.restarts == [] and d._restart_hold() == ""


@pytest.mark.asyncio
async def test_a_failed_install_is_a_failure(world):
    d = world.daemon()
    _restart_answer(d, world, "install_failed")
    await _to_ready(d, world)
    await _finished(d)
    record = d._standing_record()
    assert record["outcome"] == "install_failed"
    assert record["failed_commit"] == world.head()


@pytest.mark.parametrize("phase", ["line", "build", "ready"])
@pytest.mark.asyncio
async def test_an_exception_in_any_phase_leaves_the_line_free(
        world, monkeypatch, phase):
    d = world.daemon()
    world.merge()
    _build_ok(d, world)
    if phase == "line":
        def boom(root):
            raise RuntimeError("x")
        monkeypatch.setattr(d, "_standing_line_free", boom)
    elif phase == "build":
        def boom():
            raise RuntimeError("x")
        world.app.on_build = None
        monkeypatch.setattr(d, "_standing_build_answer", boom)
    else:
        def boom(cards):
            raise RuntimeError("x")
        monkeypatch.setattr(d, "_standing_unquiet", boom)
    assert (await _press(d))[0]
    await _finished(d)
    assert d._restart_hold() == ""


# -- after the restart -----------------------------------------------------------

async def _run_to_restart(world, d):
    _build_ok(d, world)
    _restart_answer(d, world)
    ok, detail, _ = await _press(d)
    assert ok, detail
    await _until(lambda: world.app.restarts)
    await asyncio.sleep(0.02)


@pytest.mark.asyncio
async def test_merge_to_line_without_the_persons_word(world):
    d = world.daemon()
    cid = world.merge("Quiet icons on the Dashboard")
    d._standing_merge_landed()
    world.clock.now += cr.SETTLE_SECONDS
    await d._standing_offer_tick()
    assert "Quiet icons on the Dashboard" in _notes(d)[0]
    await _run_to_restart(world, d)
    assert world.app.restarts == [world.head()]
    assert d._restart_hold() == "restarting"
    new = world.daemon(version=_git(world.root, "rev-parse", "--short", "HEAD"))
    await new._standing_start()
    line = next(n for n in _notes(new) if "restarted at" in n)
    assert "Quiet icons on the Dashboard" in line
    assert cid
    kinds = [(k, f["detail"]) for k, f in new.diary]
    assert kinds == [("app_rebuilt", {"decided_by": "chief", "cards": 1})]
    ended = [p for e, p in new.events if e == "app_rebuild_ended"]
    assert ended[0]["outcome"] == "restarted"
    assert ended[0]["decided_by"] == "chief"


@pytest.mark.asyncio
async def test_a_second_restart_before_delivery_keeps_the_line(world):
    d = world.daemon()
    world.merge("Quiet icons")
    await _run_to_restart(world, d)
    short = _git(world.root, "rev-parse", "--short", "HEAD")
    second = world.daemon(version=short)
    await second._standing_start()
    third = world.daemon(version=short)
    await third._standing_start()
    assert len([n for n in _notes(third) if "restarted at" in n]) == 1
    assert third.diary == []
    third._standing_briefed(_notes(third))
    await asyncio.sleep(0.05)
    fourth = world.daemon(version=short)
    await fourth._standing_start()
    assert _notes(fourth) == []


@pytest.mark.asyncio
async def test_the_old_commit_still_running_is_told_and_cannot_loop(world):
    d = world.daemon()
    world.merge()
    await _run_to_restart(world, d)
    new = world.daemon()
    await new._standing_start()
    record = new._standing_record()
    assert record["outcome"] == "old_build"
    assert record["failed_commit"] == world.head()
    assert any("old version" in n for n in _notes(new))
    assert new.diary == []


@pytest.mark.parametrize("state", ["waiting", "building", "ready"])
@pytest.mark.asyncio
async def test_a_cut_short_attempt_is_told_and_not_retried(world, state):
    cr.save({"state": state, "decided_by": "chief", "to_commit": "a" * 40})
    d = world.daemon()
    await d._standing_start()
    assert d._standing_record()["outcome"] == "interrupted"
    assert len(_notes(d)) == 1 and d._rb_task is None


@pytest.mark.asyncio
async def test_no_entry_on_the_first_launch_after_the_upgrade(world):
    rebuild_state.write_stamp(1.0, 2.0, True)
    d = world.daemon()
    await d._standing_start()
    assert d.diary == [] and _notes(d) == []


@pytest.mark.parametrize("by,expected", [("person", "person"),
                                         ("person_word", "person_word")])
@pytest.mark.asyncio
async def test_whose_decision_for_the_persons_presses(world, by, expected):
    d = world.daemon()
    if by == "person_word":
        d._rb_next_by = "person_word"
    d.set_rebuild_state({"available": True, "rebuilding": True})
    await asyncio.sleep(0.05)
    rebuild_state.write_stamp(world.clock.now, world.clock.now + 1, True)
    world.clock.now += 30
    new = world.daemon()
    await new._standing_start()
    assert [(k, f["detail"]) for k, f in new.diary] == [
        ("app_rebuilt", {"decided_by": expected, "cards": 0})]
    third = world.daemon()
    await third._standing_start()
    assert third.diary == []


@pytest.mark.asyncio
async def test_a_leads_press_on_the_persons_word_is_theirs(world, monkeypatch):
    d = world.daemon()
    monkeypatch.setattr(d, "request_rebuild",
                        lambda: (True, rebuild_state.REBUILD_STARTED))
    ok, _, _ = await d.handoff_action(
        "lead", "rebuild", {"persons_word": "rebuild",
                            "standing_decision": True})
    assert ok and d._rb_next_by == "person_word" and d._rb_task is None


# -- the diary --------------------------------------------------------------------

@pytest.mark.asyncio
async def test_the_rebuild_reaches_the_real_diary(world, monkeypatch):
    """`run()`'s order: the diary opens, then the record is read."""
    monkeypatch.setattr(event_log, "EVENT_LOG_PATH", world.tmp / "events.jsonl")
    d = world.daemon()
    world.merge()
    await _run_to_restart(world, d)
    new = world.daemon(version=_git(world.root, "rev-parse", "--short", "HEAD"))
    world.mp.setattr(new, "_log_event", BobDaemon._log_event.__get__(new))
    new._open_diary()
    await new._standing_start()

    def written():
        return [e for e in new._event_log.recent()
                if e.get("kind") == "app_rebuilt"]
    await _until(lambda: written())
    assert len(written()) == 1


def test_run_opens_the_diary_before_it_reads_the_record():
    """Driving `run()` would open every door, so the order is read off its
    source, as the backup keeper's test does."""
    source = inspect.getsource(BobDaemon.run)
    assert source.index("self._open_diary()") \
        < source.index("self._standing_start()")


# -- the offer is told when delivered ----------------------------------------------

async def _offered(world, d):
    world.merge("Quiet icons")
    d._standing_merge_landed()
    world.clock.now += cr.SETTLE_SECONDS
    await d._standing_offer_tick()
    return _notes(d)[0]


@pytest.mark.asyncio
async def test_an_undelivered_offer_survives_a_new_session_and_a_restart(world):
    d = world.daemon()
    line = await _offered(world, d)
    assert d._standing_record()["offered_commit"] == ""
    d._chief_state().update(held_notes=[], lines=[])   # a new Chief session
    await d._standing_offer_tick()
    assert _notes(d) == [line]
    new = world.daemon()                                # and a restart
    await new._standing_start()
    world.clock.now += cr.SETTLE_SECONDS
    await new._standing_offer_tick()
    assert _notes(new) == [line]
    new._standing_briefed([line])
    assert new._standing_record()["offered_commit"] == world.head()
    new._chief_state().update(held_notes=[], lines=[])
    new._standing_mark_stale()
    world.clock.now += cr.SETTLE_SECONDS
    await new._standing_offer_tick()
    assert _notes(new) == []


# -- merges past their gate ---------------------------------------------------------

@pytest.mark.parametrize("what", ["starting", "consult", "merge_all"])
@pytest.mark.asyncio
async def test_a_merge_begun_during_the_build_holds_the_restart(world, what):
    d = world.daemon()
    world.merge()
    _restart_answer(d, world)
    assert (await _press(d))[0]
    await _until(lambda: world.app.builds == 1)
    if what == "starting":
        d._rb_starting = 1
    elif what == "consult":
        # Bound to its session: no longer a launch, still a running review.
        d._consults["c9"] = {"purpose": "review_merge", "root": "/x",
                             "session_id": "s9"}
    else:
        d._merge_all_queue = {"/x": ["b"]}
    d.standing_build_done(True, "")
    # Past the re-read of git, at the quiet wait itself.
    await _until(lambda: d._standing_record()["state"] == "ready")
    await asyncio.sleep(0.1)
    assert world.app.restarts == []
    d._rb_starting = 0
    d._consults.clear()
    d._merge_all_queue = {}
    await _until(lambda: world.app.restarts)


@pytest.mark.asyncio
async def test_a_review_spawn_under_way_is_not_a_free_line(world, monkeypatch):
    d = world.daemon()
    seen = []

    async def gate(*a, **k):
        return "", {}, "", "", ""

    async def spawn(cid):
        seen.append(d._standing_line_free("/x"))
        return True, "ok"

    monkeypatch.setattr(d, "_helper_gate", gate)
    monkeypatch.setattr(d, "_spawn_review_merge_locked", spawn)
    await d.review_merge_card("c1")
    assert seen == [False] and d._standing_line_free("/x")


# -- a failed read, and the person's own press ------------------------------------

@pytest.mark.asyncio
async def test_an_unreadable_version_after_the_restart_says_nothing(world):
    d = world.daemon()
    world.merge()
    await _run_to_restart(world, d)
    new = world.daemon()
    new._running_version = ""
    await new._standing_start()
    record = new._standing_record()
    assert record["state"] == "restarting" and record["failed_commit"] == ""
    assert _notes(new) == [] and new.events == []


@pytest.mark.asyncio
async def test_an_old_build_is_not_counted_as_the_persons_restart_next(world):
    d = world.daemon()
    world.merge()
    await _run_to_restart(world, d)
    rebuild_state.write_stamp(world.clock.now, world.clock.now, True)
    new = world.daemon()
    await new._standing_start()
    third = world.daemon()
    await third._standing_start()
    assert third.diary == [] and third.events == []


@pytest.mark.asyncio
async def test_the_persons_press_after_the_build_keeps_its_own_record(world):
    d = world.daemon()
    world.merge()
    assert (await _press(d))[0]
    await _until(lambda: world.app.builds == 1)
    # The build answers; the person presses before the task has resumed.
    d.standing_build_done(True, "")
    d.set_rebuild_state({"available": True, "rebuilding": True})
    await asyncio.sleep(0.1)
    record = d._standing_record()
    assert record["decided_by"] == "person" and record["state"] == ""
    assert d._rb_task is None and world.app.restarts == []


@pytest.mark.asyncio
async def test_the_persons_press_while_the_titles_are_read_stays_theirs(
        world, monkeypatch):
    d = world.daemon()
    world.merge()
    read = d._standing_titles

    async def titles(changes):
        d.set_rebuild_state({"available": True, "rebuilding": True})
        return await read(changes)

    monkeypatch.setattr(d, "_standing_titles", titles)
    assert await _press(d) == (False, cr.WORDS["busy"], "")
    record = d._standing_record()
    # Not `waiting`: the restart they asked for would read as cut short.
    assert record["state"] == "" and record["decided_by"] == "person"
    assert d._rb_task is None and d._rb_phase == ""


@pytest.mark.asyncio
async def test_the_persons_press_at_the_restart_itself_stays_theirs(world):
    d = world.daemon()

    def pressed(_commit):
        d.set_rebuild_state({"available": True, "rebuilding": True})
        asyncio.get_running_loop().call_soon(d.standing_restart_answer, "busy")

    world.app.on_restart = pressed
    await _to_ready(d, world)
    await _finished(d)
    record = d._standing_record()
    assert record["state"] == "" and record["decided_by"] == "person"
    assert len(world.app.restarts) == 1 and _notes(d) == []


@pytest.mark.parametrize("answer", [rebuild_state.REBUILD_ALREADY,
                                    rebuild_state.REBUILD_REPLAYED])
@pytest.mark.asyncio
async def test_a_press_that_started_no_build_names_nobody(world, monkeypatch,
                                                          answer):
    d = world.daemon()
    monkeypatch.setattr(d, "request_rebuild", lambda: (True, answer))
    assert (await d.handoff_action("lead", "rebuild",
                                   {"persons_word": "rebuild"}))[0]
    assert d._rb_next_by == ""


@pytest.mark.asyncio
async def test_the_app_finding_it_switched_off_installs_nothing(world):
    d = world.daemon()
    _restart_answer(d, world, "switched_off")
    await _to_ready(d, world)
    await _finished(d)
    record = d._standing_record()
    assert record["outcome"] == "refused" and record["failed_commit"] == ""


def test_the_leads_reply_does_not_say_done(monkeypatch):
    server = object.__new__(channel_server.ChannelServer)
    server.port, server.secret = 1, "s"
    monkeypatch.setattr(server, "call_daemon",
                        lambda msg: {"ok": True, "detail": cr.ACCEPTED},
                        raising=False)
    result = server._call_handoff_action({"action": "rebuild",
                                          "standing_decision": True})
    text = str(result)
    assert "Accepted, not done yet" in text and "rebuild done" not in text
