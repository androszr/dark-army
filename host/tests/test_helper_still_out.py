"""A session whose helper is still working never says it needs you.

The incident this replays (22 Dec 2026): a helper's `pytest` was moved to the
background after 180s, so the helper ended its turn and the parent was told by
an interim notification. The row kept drawing the helper; the card rung asked a
different reader, found nothing and raised "Needs you" for six minutes.

Every transcript here is synthetic.
"""

from __future__ import annotations

import asyncio
import json
import os
import signal
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import daemon as daemon_mod
from dark_army_daemon import (background_watch, chief, command_life, goals,
                             origin, subagent_watch)
from dark_army_daemon.daemon import BobDaemon
from tests.test_mission_control import checkout, daemon  # noqa: F401

GRACE = 0.02


@pytest.fixture(autouse=True)
def _quick(monkeypatch):
    monkeypatch.setattr(daemon_mod, "CARD_GRACE_SECONDS", GRACE)


# --- synthetic transcripts ----------------------------------------------------

def _iso(at):
    return datetime.fromtimestamp(at, timezone.utc).isoformat().replace(
        "+00:00", "Z")


def _launch(aid):
    return json.dumps({
        "type": "user",
        "message": {"role": "user", "content": [
            {"type": "tool_result", "content": "Async agent launched"}]},
        "toolUseResult": {"status": "async_launched", "agentId": aid}})


def _note(aid, parked):
    body = f"<task-notification>\n<task-id>{aid}</task-id>\n"
    if parked:
        body += ("<note>This agent stopped with background work of its own "
                 "still running.</note>\n")
    body += "</task-notification>"
    return json.dumps({"type": "user",
                       "message": {"role": "user", "content": body}})


def _resume(aid):
    """`SendMessage` to a finished helper: no `status`, only the id."""
    return json.dumps({
        "type": "user",
        "message": {"role": "user", "content": [
            {"type": "tool_result", "content": "Agent resumed"}]},
        "toolUseResult": {"success": True, "resumedAgentId": aid}})


def _bg(task_id, output, at=None):
    return json.dumps({
        "type": "user", "isSidechain": True,
        "timestamp": _iso(at or time.time()),
        "message": {"role": "user", "content": [{
            "type": "tool_result", "tool_use_id": "toolu_1", "content": (
                f"Command running in background with ID: {task_id}. Output is "
                f"being written to: {output}. You will be notified.")}]}})


def _at(line, at):
    return json.dumps({**json.loads(line), "timestamp": _iso(at)})


def _queued(operation, aid, at):
    """The queue's own record of a notification: an `enqueue` delivers it, a
    `remove` only quotes it."""
    return json.dumps({
        "type": "queue-operation", "operation": operation,
        "timestamp": _iso(at),
        "content": f"<task-notification>\n<task-id>{aid}</task-id>\n"
                   "</task-notification>"})


def _forked(aid, at, parked=False):
    """A forked history holds a delivery only as an attachment."""
    note = ("<note>This agent stopped with background work of its own still "
            "running.</note>\n" if parked else "")
    return json.dumps({"type": "attachment", "timestamp": _iso(at),
                       "attachment": {"type": "queued_command", "prompt": (
                           f"<task-notification>\n<task-id>{aid}</task-id>\n"
                           f"{note}</task-notification>")}})


WORKING = json.dumps({"type": "assistant",
                      "message": {"stop_reason": "tool_use"}})
ENDED = json.dumps({"type": "assistant",
                    "message": {"stop_reason": "end_turn"}})
INTERRUPTED = json.dumps({"type": "user", "message": {"content": [
    {"type": "text", "text": "[Request interrupted by user]"}]}})


class World:
    def __init__(self, tmp_path):
        self.root = tmp_path
        d = tmp_path / ".claude" / "projects" / "-x"
        (d / "s" / "subagents").mkdir(parents=True)
        self.parent = d / "s.jsonl"
        self.parent.write_text("")
        (tmp_path / "tasks").mkdir()

    def say(self, *lines):
        with open(self.parent, "a") as fh:
            for line in lines:
                fh.write(line + "\n")

    def child_path(self, aid="a1"):
        return self.parent.parent / "s" / "subagents" / f"agent-{aid}.jsonl"

    def child(self, *lines, aid="a1", age=0.0):
        p = self.child_path(aid)
        p.write_text("".join(line + "\n" for line in lines))
        _age(p, age)
        return p

    def output(self, task_id="bg1", exited=False, age=0.0):
        p = self.root / "tasks" / f"{task_id}.output"
        p.write_text("running\n" + ("[exited with code 0]\n" if exited else ""))
        _age(p, age)
        return str(p)


def _age(path, seconds):
    when = time.time() - seconds
    os.utime(path, (when, when))


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def _daemon(world, **extra):
    d = BobDaemon()
    d._schedule_notification_sound = lambda: None
    d._session_states["s"] = {
        "state": "working", "last_event": time.time(), "prompted": True,
        "subagents": set(), "transcript_path": str(world.parent), **extra}
    return d


def _msg(event="add", hook="Stop", **extra):
    return {"event": event, "hook": hook, "session_id": "s",
            "message": "Waiting for input", **extra}


async def _settled(d):
    """Until no card is held back and nothing the daemon began is still at
    work: a fixed sleep cost most of this file's time."""
    until = time.monotonic() + 5
    while time.monotonic() < until:
        await asyncio.sleep(0)
        busy = asyncio.all_tasks() - {asyncio.current_task()}
        if busy:
            await asyncio.wait(busy, timeout=GRACE * 5)
            if not d.__dict__.get("_card_grace"):
                return
        elif d.__dict__.get("_card_grace"):
            await asyncio.sleep(GRACE / 10)
        else:
            return
    raise AssertionError("the held card never settled")


def _send(d, *msgs):
    async def go():
        for msg in msgs:
            await d._handle_message(msg)
        await _settled(d)
    asyncio.run(go())


def _recheck(d, times=1):
    async def go():
        for _ in range(times):
            await d._recheck_parked_turns()
    asyncio.run(go())


def _release_now(monkeypatch):
    monkeypatch.setattr(daemon_mod, "PARK_RELEASE_SECONDS", 0.0)


def _raised(d):
    return "s" in d._active_notifications


def _row_helpers(d):
    buckets = d._enrich_agent_stubs(d._collect_agent_stubs())
    for rows in buckets.values():
        for row in rows:
            if row.get("session_id") == "s":
                return list(row.get("subagent_ids") or [])
    return []


def _parked_helper(world, *, task="running", age=0.0, note=True,
                   returned=False):
    """A launched helper that ended its turn. `task`: running, exited, none."""
    world.say(_launch("a1"))
    lines = []
    if task != "none":
        lines.append(_bg("bg1", world.output(exited=task == "exited", age=age)))
    lines.append(ENDED)
    world.child(*lines, age=age)
    if note:
        world.say(_note("a1", parked=True))
    if returned:
        world.say(_note("a1", parked=False))


# --- the incident and its opposites ------------------------------------------

def test_incident_a_helper_waiting_on_its_own_command_never_needs_you(world):
    _parked_helper(world)
    d = _daemon(world, subagents={"a1"}, subagent_event_at=time.time())
    _send(d,
          _msg("subagent_stop", "SubagentStop", agent_id="a1"),
          _msg("dismiss", "UserPromptSubmit", machine_prompt=True),
          _msg())
    assert not _raised(d)
    assert d._session_states["s"]["state"] != "idle"
    assert d._reconciled_categories()["s"] == "running"
    assert _row_helpers(d) == ["a1"]

    # The helper resumes and really returns; the parent stops with a question.
    world.child(WORKING, ENDED)
    world.say(_note("a1", parked=False))
    _send(d, _msg("dismiss", "UserPromptSubmit", machine_prompt=True), _msg())
    assert _raised(d)


def test_opposite_a_returned_helper_lets_the_card_through(world):
    """Also with a server it started still running."""
    _parked_helper(world, returned=True)
    d = _daemon(world, subagents_async={"a1": time.time() - 60})
    _send(d, _msg())
    assert _raised(d)


def test_opposite_a_dead_command_is_released_without_a_hook(world, monkeypatch):
    _parked_helper(world, task="running")
    d = _daemon(world)
    _send(d, _msg())
    assert not _raised(d)
    # The command exits and nothing resumes: still held through the settle gap.
    world.output(exited=True)
    _recheck(d, 2)
    assert not _raised(d)
    past = subagent_watch.PARKED_SETTLE_SECONDS + 5
    world.output(exited=True, age=past)
    _age(world.child_path(), past)
    _recheck(d)
    assert not _raised(d), "a release is confirmed twice, 30s apart"
    _release_now(monkeypatch)
    _recheck(d)
    assert _raised(d)
    assert "turn_parked_at" not in d._session_states["s"]
    assert d._session_states["s"]["state"] == "idle"


def test_opposite_no_visible_task_is_held_inside_the_quarter_hour(world,
                                                                  monkeypatch):
    _parked_helper(world, task="none", age=14 * 60)
    d = _daemon(world)
    _send(d, _msg())
    assert not _raised(d)
    _release_now(monkeypatch)
    _age(world.child_path(), subagent_watch.STALE_SECONDS + 30)
    _recheck(d, 2)
    assert _raised(d)


@pytest.mark.parametrize("silence", [150])
def test_a_helper_silent_inside_one_command_is_not_let_go(world, silence):
    world.say(_launch("a1"))
    world.child(WORKING, age=silence)
    d = _daemon(world, subagents_async={"a1": time.time() - silence})
    _send(d, _msg())
    assert not _raised(d)
    _age(world.child_path(), silence + 60)
    _send(d, _msg("add", "Notification"))
    assert not _raised(d)


@pytest.mark.parametrize("lines,raised", [((WORKING,), False),
                                          ((ENDED,), True)])
def test_a_long_helper_past_the_live_set_bound(world, lines, raised):
    world.child(*lines)
    d = _daemon(world, subagents={"a1"},
                subagent_event_at=time.time() - 40 * 60)
    _send(d, _msg())
    assert _raised(d) is raised
    assert _row_helpers(d) == ([] if raised else ["a1"])


SHAPES = {
    "mid-turn": (dict(lines=(WORKING,)), True),
    "mid-turn silent ten minutes": (dict(lines=(WORKING,), age=600), True),
    "mid-turn stale": (dict(lines=(WORKING,), age=16 * 60), False),
    "interrupted": (dict(lines=(WORKING, INTERRUPTED)), False),
    "ended, task running": (dict(task="running", age=40 * 60), True),
    "ended, task just exited": (dict(task="exited", age=10), True),
    "ended, task long exited": (dict(task="exited", age=300), False),
    "parked, no task": (dict(task="none", age=60), True),
    "parked, no task, old": (dict(task="none", age=16 * 60), False),
    "ended, no note": (dict(task="none", note=False), False),
    "returned": (dict(task="running", returned=True), False),
}


@pytest.mark.parametrize("name", list(SHAPES))
def test_the_row_and_the_flag_agree(world, name):
    shape, out = SHAPES[name]
    shape = dict(shape)
    if "lines" in shape:
        world.say(_launch("a1"))
        world.child(*shape["lines"], age=shape.get("age", 0))
    else:
        _parked_helper(world, **shape)
    d = _daemon(world)
    parked, _quiet = d._card_verdict("s", _msg())
    assert bool(parked) is out
    assert bool(_row_helpers(d)) is out
    _send(d, _msg())
    assert _raised(d) is not out


# --- a resumed helper -----------------------------------------------------------

def _resumed(world):
    world.say(_launch("a1"), _note("a1", parked=False), _resume("a1"))


def test_a_resumed_helper_paused_on_its_own_command_is_out(world):
    _resumed(world)
    world.child(_bg("bg1", world.output()), ENDED, age=20 * 60)
    world.say(_note("a1", parked=True))
    d = _daemon(world)
    _send(d, _msg())
    assert not _raised(d)
    assert _row_helpers(d) == ["a1"]


def test_a_resumed_helper_that_returned_lets_the_card_through(world):
    _resumed(world)
    world.child(WORKING)
    d = _daemon(world)
    assert d._async_subagent_reason("s")
    world.child(WORKING, ENDED)
    world.say(_note("a1", parked=False))
    _send(d, _msg())
    assert _raised(d)


def test_an_expired_command_still_writing_holds_nothing(world):
    """A server's output moves at every look; past the ceiling it counts for
    nothing."""
    world.say(_launch("a1"))
    old = time.time() - background_watch.PARK_MAX_SECONDS - 60
    world.child(_bg("bg1", world.output(), at=old), ENDED,
                age=subagent_watch.PARKED_SETTLE_SECONDS + 30)
    d = _daemon(world)
    _send(d, _msg())
    assert _raised(d)


def test_a_finished_foreground_helper_is_pruned_while_another_is_out(
        world, monkeypatch):
    stopped = time.time() - 30
    world.say(_launch("a1"))
    world.child(WORKING)
    world.child(WORKING, aid="fg", age=30)  # no end marker, frozen at its stop
    d = _daemon(world, subagents_async={"fg": stopped})
    _send(d, _msg())
    assert not _raised(d)
    assert "fg" not in (d._session_states["s"].get("subagents_async") or {})
    _release_now(monkeypatch)
    world.say(_note("a1", parked=False))
    _recheck(d, 2)
    assert _raised(d)


@pytest.mark.parametrize("hook,back", [("Notification", False),
                                       ("Stop", True)])
def test_a_dismissal_outlasts_an_idle_reminder_but_not_a_new_turn(
        world, monkeypatch, hook, back):
    d = _daemon(world)
    _send(d, _msg())
    _parked_helper(world)
    _send(d, _msg("add", "Notification"))
    asyncio.run(d.dismiss_notification("s"))
    _send(d, _msg("add", hook))
    _release_now(monkeypatch)
    world.say(_note("a1", parked=False))
    _recheck(d, 3)
    assert _raised(d) is back


# --- the re-ask ----------------------------------------------------------------

def _held_then_gone(world, monkeypatch, d, **extra):
    _send(d, _msg(**extra))
    assert not _raised(d)
    _release_now(monkeypatch)
    world.say(_note("a1", parked=False))
    _recheck(d, 2)


@pytest.mark.parametrize("who", ["lead tab", "goal pilot", "finished report"])
def test_a_released_turn_still_passes_the_quiet_rungs(world, monkeypatch, who):
    _parked_helper(world)
    d = _daemon(world)
    extra = {}
    if who == "lead tab":
        d._session_states["s"]["origin"] = origin.stamp("mission")
    elif who == "goal pilot":
        d._board_state = {"cards": [{
            "kind": goals.KIND_GOAL, "session_id": "s",
            "link_state": "live", "goal_on": True}]}
    else:
        extra = {"quiet_report": True}
    _send(d, _msg(**extra))
    _release_now(monkeypatch)
    world.say(_note("a1", parked=False))
    _recheck(d, 2)
    assert not _raised(d)
    assert d._session_states["s"]["state"] == "idle"
    assert "turn_parked_at" not in d._session_states["s"]
    if who == "lead tab":
        from dark_army_daemon import chief

        # A question in words raises no card either, but it is counted, and
        # not forgotten, until somebody types.
        assert d._reconciled_categories()["s"] == "sleeping"

        def line():
            d._agents_snapshot_cache = d.detailed_snapshot()
            return chief.waiting_line((), *d.open_asks_for_person())

        # A report full of asking words is no question, and is not counted.
        _send(d, _msg(asks_person=True, asks_outright=False))
        assert d._reconciled_categories()["s"] == "sleeping"
        assert line() == "No decisions wait for you."
        _send(d, _msg(asks_person=True, asks_outright=True))
        assert not _raised(d)
        assert d._reconciled_categories()["s"] == "waiting"
        assert line().startswith("1 question asked in a chat waits for you")
        # A handler from before the second verdict.
        _send(d, _msg(asks_person=True))
        assert not _raised(d)
        assert d._reconciled_categories()["s"] == "waiting"
        assert d._waiting_on_human("s", d._session_states["s"])
        _send(d, _msg("dismiss", "UserPromptSubmit"))
        assert d._reconciled_categories()["s"] == "running"


@pytest.mark.parametrize("report", [False, True])
def test_a_restart_composes_the_stop_it_no_longer_has(world, monkeypatch,
                                                      report):
    """The words are gone with the hook, so a finished report is found in the
    transcript."""
    if report:
        world.say(json.dumps({"type": "assistant", "message": {
            "role": "assistant", "content": [{"type": "text", "text": (
                "Done.\n\n## Work done\n**Asked:** x\n**Changed:** y\n"
                "**Verified:** z\n**Unchecked:** Nothing.")}]}}))
    d = _daemon(world, turn_parked_at=time.time())
    _release_now(monkeypatch)
    _recheck(d, 2)
    assert _raised(d) is not report
    assert "turn_parked_at" not in d._session_states["s"]
    if not report:
        assert d._active_notifications["s"]["hook"] == "Stop"


@pytest.mark.parametrize("msg", [
    _msg("tool_use", "PreToolUse", tool_name="AskUserQuestion"),
    _msg("permission", "PermissionRequest", tool_name="Bash"),
])
def test_a_question_or_permission_is_never_hidden(world, monkeypatch, msg):
    _parked_helper(world)
    d = _daemon(world)
    _send(d, _msg(), msg)
    assert d._session_states["s"]["state"] == "waiting"
    _release_now(monkeypatch)
    world.say(_note("a1", parked=False))
    _recheck(d, 2)
    assert d._session_states["s"]["state"] == "waiting"


@pytest.mark.parametrize("msg", [
    _msg("dismiss", "UserPromptSubmit"),
    _msg("tool_use", "PreToolUse", tool_name="Bash"),
    _msg("dismiss", "SessionEnd"),
])
def test_anything_the_session_does_cancels_the_re_ask(world, monkeypatch, msg):
    _parked_helper(world)
    d = _daemon(world)
    _send(d, _msg(), msg)
    assert "s" not in d._parked_turns
    _release_now(monkeypatch)
    world.say(_note("a1", parked=False))
    _recheck(d, 2)
    assert not _raised(d)


def test_the_grace_re_check_keeps_a_held_turn_for_the_re_ask(world,
                                                            monkeypatch):
    d = _daemon(world)

    async def go():
        await d._handle_message(_msg())
        _parked_helper(world)  # appears after the Stop, inside the grace
        await _settled(d)
    asyncio.run(go())
    assert not _raised(d)
    assert d._session_states["s"]["turn_parked_at"]
    _release_now(monkeypatch)
    world.say(_note("a1", parked=False))
    _recheck(d, 2)
    assert _raised(d)


def test_a_dismissed_card_is_not_brought_back(world, monkeypatch):
    d = _daemon(world)
    _send(d, _msg())
    assert _raised(d)
    _parked_helper(world)
    _send(d, _msg("add", "Notification"))
    asyncio.run(d.dismiss_notification("s"))
    _release_now(monkeypatch)
    world.say(_note("a1", parked=False))
    _recheck(d, 3)
    assert not _raised(d)


class _Tracker:
    def __init__(self):
        self.sent = []

    def track(self, event, props=None, **kw):
        self.sent.append((event, props))


@pytest.mark.parametrize("report,outcome", [(False, "raised"),
                                            (True, "finished")])
def test_each_settled_turn_is_counted_once(world, monkeypatch, report,
                                           outcome):
    _parked_helper(world)
    d = _daemon(world, origin=origin.stamp("card-start", "abc", "build"))
    d._analytics = tracker = _Tracker()
    _send(d, _msg(quiet_report=report))
    _release_now(monkeypatch)
    world.say(_note("a1", parked=False))
    _recheck(d, 4)
    settled = [p for e, p in tracker.sent if e == "parked_turn_settled"]
    assert len(settled) == 1
    # A whole number of seconds; how many depends on how busy the runner is.
    seconds = settled[0].pop("seconds")
    assert type(seconds) is int and 0 <= seconds < 60
    assert settled == [{"outcome": outcome, "held_on": "helper",
                        "card_run": True, "compacted": False}]


def test_a_held_session_is_not_evicted(world):
    _parked_helper(world)
    d = _daemon(world)
    _send(d, _msg())
    d._session_states["s"]["async_park_at"] = time.monotonic() - 10_000
    d._session_states["s"]["last_event_monotonic"] = time.monotonic() - 10_000
    _recheck(d)
    d._evict_stale_sessions()
    assert "s" in d._session_states


# --- hostile files and threads -------------------------------------------------

@pytest.mark.parametrize("which", ["output", "transcript"])
def test_a_fifo_returns_at_once_and_holds_nothing(world, which):
    _parked_helper(world)
    target = (world.root / "tasks" / "bg1.output" if which == "output"
              else world.child_path())
    target.unlink()
    os.mkfifo(target)

    def _bang(*_):
        raise AssertionError("blocked on a FIFO")

    old = signal.signal(signal.SIGALRM, _bang)
    signal.setitimer(signal.ITIMER_REAL, 5)
    try:
        # The helper itself ages past the settle gap, so nothing but the
        # hostile file could still hold it.
        if which == "output":
            _age(world.child_path(), 300)
        assert subagent_watch.BackgroundSpawns().running(
            str(world.parent)) == []
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)


def test_two_threads_agree_with_a_single_reader(world, monkeypatch):
    monkeypatch.setattr(subagent_watch, "SPAWN_WINDOW_BYTES", 4096)
    ids = [f"a{i}" for i in range(20)]
    for aid in ids:
        world.child(WORKING, aid=aid)
    shared = subagent_watch.BackgroundSpawns()
    errors = []
    done = threading.Event()

    def read():
        try:
            while not done.is_set():
                shared.running(str(world.parent), catch_up=True)
        except Exception as exc:  # pragma: no cover - the failure itself
            errors.append(exc)

    threads = [threading.Thread(target=read) for _ in range(2)]
    for t in threads:
        t.start()
    for i, aid in enumerate(ids):
        world.say(_launch(aid))
        if i % 2:
            world.say(_note(aid, parked=False))
    done.set()
    for t in threads:
        t.join(timeout=30)
    assert not errors
    # A fresh reader starts one window from the end: give it the whole file.
    monkeypatch.setattr(subagent_watch, "SPAWN_WINDOW_BYTES", 4 * 1024 * 1024)
    alone = subagent_watch.BackgroundSpawns().running(str(world.parent),
                                                      catch_up=True)
    assert shared.running(str(world.parent), catch_up=True) == alone
    assert alone == ids[::2]


def test_a_card_decision_reads_the_whole_parent(world, monkeypatch):
    monkeypatch.setattr(subagent_watch, "SPAWN_WINDOW_BYTES", 4096)
    world.child(WORKING)
    spawns = subagent_watch.BackgroundSpawns()
    assert spawns.running(str(world.parent)) == []
    world.say(*[json.dumps({"type": "user", "pad": "x" * 1000})] * 12,
              _launch("a1"))
    assert spawns.running(str(world.parent), catch_up=True) == ["a1"]


# --- the ceiling, and a card taken back -----------------------------------------

CEILING = background_watch.PARK_MAX_SECONDS


def _taken_back_world(world, monkeypatch, between=None, asks=False):
    """A held turn released because its work was out of sight, then seen."""
    d = _daemon(world, tool_snag={"n": 2})
    d._analytics = _Tracker()
    _parked_helper(world)
    _held_then_gone(world, monkeypatch, d, asks_person=asks)
    assert _raised(d)
    if between is not None:
        between(d)
    world.say(_resume("a1"))
    world.child(WORKING)
    _recheck(d)
    return d


def test_withdrawn_never_when_the_turn_asked(world, monkeypatch):
    """A held turn always settles on its card, whatever its last words were;
    one that asked is not taken back."""
    d = _taken_back_world(world, monkeypatch, asks=True)
    assert _raised(d)


def test_withdrawn_when_the_work_is_seen_again(world, monkeypatch):
    d = _taken_back_world(world, monkeypatch)
    assert not _raised(d)
    state = d._session_states["s"]
    assert state["state"] != "idle" and state["turn_parked_at"]
    assert [p["outcome"] for e, p in d._analytics.sent
            if e == "parked_turn_settled"] == ["raised", "withdrawn"]
    # Still watched: the work ends, and the person is told again. For good:
    # one withdrawal a turn, or the card would chime again and again.
    world.say(_note("a1", parked=False))
    _recheck(d, 2)
    assert _raised(d)
    world.say(_resume("a1"))
    world.child(WORKING)
    _recheck(d)
    assert _raised(d)


def test_withdrawn_reads_nothing_while_the_files_stand_still(world,
                                                             monkeypatch):
    import threading
    d = _daemon(world)
    _parked_helper(world)
    _held_then_gone(world, monkeypatch, d)
    looks = []
    real = d._async_subagent_reason

    def look(*args):
        looks.append(threading.current_thread() is threading.main_thread())
        return real(*args)

    d._async_subagent_reason = look
    _recheck(d, 3)
    assert looks == []              # read once as it was raised, then still
    world.child(WORKING, INTERRUPTED)
    _recheck(d, 2)
    assert looks == [False] and _raised(d)      # and never on the loop


@pytest.mark.parametrize("msg", [
    _msg("tool_use", "PreToolUse", tool_name="AskUserQuestion"),
    _msg("permission", "PermissionRequest", tool_name="Bash"),
    _msg("add", "StopFailure"),
    _msg("add", "Stop"),
])
def test_withdrawn_is_never_a_card_a_later_event_raised(world, monkeypatch,
                                                        msg):
    """The proof is the card's own identity: what another event raised, or
    a state it moved, is left alone."""
    seen = {}

    def later(d):
        _send(d, msg)
        seen["card"] = d._active_notifications.get("s")
        seen["state"] = d._session_states["s"]["state"]

    d = _taken_back_world(world, monkeypatch, later)
    assert d._active_notifications.get("s") is seen["card"]
    assert d._session_states["s"]["state"] == seen["state"]
    assert seen["card"] is not None or seen["state"] == "waiting"


@pytest.mark.parametrize("whose", ["own", "helper"])
def test_after_compact_a_held_turn_is_still_watched(world, monkeypatch, whose):
    """Held on a command or a helper, compacted, reminded: nothing is said
    while it runs, and its silent death is."""
    if whose == "helper":
        _parked_helper(world)
    else:
        world.say(_bg("bg1", world.output(), at=time.time())
                  .replace('"isSidechain": true, ', ""))
    d = _daemon(world)
    d._analytics = tracker = _Tracker()
    _send(d, _msg(), _msg("compact", "PreCompact"),
          _msg("session_start", "SessionStart", source="compact"),
          _msg("add", "Notification"))
    assert not _raised(d) and d._session_states["s"]["state"] == "working"
    assert d._parked_turns["s"]["held_on"] == (
        "task" if whose == "own" else whose)
    d._session_states["s"]["last_event_monotonic"] = time.monotonic() - 10_000
    d._evict_stale_sessions()
    assert "s" in d._session_states
    _release_now(monkeypatch)
    if whose == "own":
        world.output(exited=True)
    else:
        world.say(_note("a1", parked=False))
    _recheck(d, 3)
    assert _raised(d)
    assert [p["compacted"] for e, p in tracker.sent
            if e == "parked_turn_settled"] == [True]


# --- a helper woken again (only a delivery ends it) -----------------------------

def test_a_resumed_helper_outlasts_the_old_note_the_queue_removes(world):
    now = time.time()
    world.say(_at(_launch("a1"), now - 90), _queued("enqueue", "a1", now - 60),
              _at(_resume("a1"), now - 45), _queued("remove", "a1", now - 44),
              _forked("a1", now - 60))
    world.child(ENDED, WORKING)
    d = _daemon(world, subagents_async={"a1": now - 30})
    _send(d, _msg())
    assert not _raised(d)
    assert _row_helpers(d) == ["a1"]
    world.say(_queued("enqueue", "a1", time.time()))
    _send(d, _msg())
    assert _raised(d)


@pytest.mark.parametrize("fresh", [True, False])
def test_a_resumed_or_parked_helper_returns_only_on_a_newer_note(world, fresh):
    now = time.time()
    world.say(_at(_launch("a1"), now - 90), _forked("a1", now - 60),
              _forked("a1", now - (30 if fresh else 70), parked=True))
    world.child(WORKING)
    d = _daemon(world)
    _send(d, _msg())
    assert _raised(d) is not fresh


# --- a real ask while the turn is held ------------------------------------------

def test_a_real_ask_calls_and_stands_through_its_helpers_events(world):
    world.say(_launch("a1"))
    world.child(WORKING)
    d = _daemon(world, subagents={"a1"}, subagent_event_at=time.time())
    _send(d, _msg(closing="ask"))
    assert _raised(d)
    state = d._session_states["s"]
    assert state["state"] == "working" and state["turn_parked_at"]
    _send(d, _msg("tool_use", "PreToolUse", tool_name="Bash", agent_id="a1"),
          _msg("subagent_start", "SubagentStart", agent_id="a2"),
          _msg("subagent_stop", "SubagentStop", agent_id="a2"))
    assert _raised(d) and d._session_states["s"]["state"] == "working"
    # The wait kept its clock through them, so the hysteresis lets it show.
    assert "wait_stood_monotonic" in d._session_states["s"]
    d._session_states["s"]["wait_stood_monotonic"] = 0.0
    assert d._reconciled_categories()["s"] == "waiting"
    _send(d, _msg("tool_use", "PreToolUse", tool_name="Bash"))
    assert not _raised(d)


def test_a_real_ask_of_another_shape_still_calls_beside_a_helper(world):
    world.say(_launch("a1"))
    world.child(WORKING)
    d = _daemon(world, subagents={"a1"}, subagent_event_at=time.time())
    _send(d, _msg(), _msg("permission", "PermissionRequest", tool_name="Bash"))
    assert d._session_states["s"]["state"] == "waiting"
    _send(d, _msg("add", "StopFailure"))
    assert d._session_states["s"]["state"] == "error"


# --- a long command, held only on proof of life ---------------------------------

class Procs:
    """An injected process table and clock: shell 501 is a child of 500."""

    def __init__(self, born, cpu=5.0, shells=1):
        self.now = time.time()
        self.cpu, self.broken = cpu, False
        self.rows = {500: (1, born - 1000, 0.0)}
        for pid in range(501, 501 + shells):
            self.rows[pid] = (500, born - 1, 0.0)

    def table(self):
        if self.broken:
            raise OSError("no process table")
        return {pid: (ppid, born, self.cpu if pid != 500 else 0.0)
                for pid, (ppid, born, _cpu) in self.rows.items()}

    def life(self):
        return command_life.ProofOfLife(
            table=self.table, clock=lambda: self.now,
            in_line=lambda pid: False)


def _command(world, whose, launched):
    """A background command of the session's own, or of its helper."""
    launch = _bg("bg1", world.output(), at=launched)
    if whose == "own":
        world.say(launch.replace('"isSidechain": true, ', ""))
        return
    world.say(_launch("a1"))
    world.child(launch, ENDED, age=time.time() - launched)
    world.say(_note("a1", parked=True))


def _held_command(world, monkeypatch, *, whose="own", age=100 * 60,
                  asked=False, **procs):
    launched = time.time() - age
    _command(world, whose, launched)
    table = Procs(launched, **procs)
    extra = {"turn_asked": True} if asked else {}
    d = _daemon(world, pid=500, turn_parked_at=time.time(), **extra)
    d._command_life = table.life()
    _release_now(monkeypatch)
    return d, table


def _later(d, table, minutes=6, times=1):
    for _ in range(times):
        table.now += minutes * 60
        d._life_sampled_at = None
        _recheck(d)


@pytest.mark.parametrize("whose,age", [("own", 100), ("helper", 150)])
def test_proof_of_life_holds_a_command_seen_working(world, monkeypatch, whose,
                                                    age):
    d, table = _held_command(world, monkeypatch, whose=whose, age=age * 60)
    _recheck(d)
    table.cpu += 2.0
    _later(d, table, times=1)
    assert not _raised(d)
    assert _row_helpers(d) == ([] if whose == "own" else ["a1"])


STUCK = "Its background command is still open but has stopped working."
LOST = "Its background command is gone and never reported back."
HELPER_LOST = "A helper it was waiting for is gone and never reported back."
LONG = "Its background command has been running for more than four hours."


@pytest.mark.parametrize("how,note", [
    ("stuck", STUCK), ("lost", LOST), ("four hours", LONG), ("asked", ""),
    ("unreadable", ""), ("two shells", ""), ("lost helper", HELPER_LOST)])
def test_proof_of_life_calls_when_it_cannot_be_given(world, monkeypatch, how,
                                                     note):
    if how == "lost helper":
        _parked_helper(world, task="none")
        d = _daemon(world)
        _send(d, _msg())
        assert not _raised(d)
        _age(world.child_path(), 3 * 3600)
        _release_now(monkeypatch)
        _recheck(d, 2)
    else:
        d, table = _held_command(
            world, monkeypatch, asked=how == "asked",
            shells=2 if how == "two shells" else 1)
        table.broken = how == "unreadable"
        _recheck(d)
        if how == "stuck":
            assert not _raised(d)
            _later(d, table)
        elif how == "lost":
            del table.rows[501]
            _later(d, table)
        elif how == "four hours":
            world.parent.write_text("")
            _command(world, "own", time.time() - 4 * 3600 - 600)
            _later(d, table)
    assert _raised(d)
    assert d._session_states["s"].get("ask_note", "") == note
    _send(d, _msg("dismiss", "UserPromptSubmit"))
    assert d._session_states["s"]["ask_note"] == ""


def test_proof_of_life_asks_cpu_only_for_the_shells_tree():
    table = {500: (1, 1.0, None), 501: (500, 100.0, None),
             502: (501, 101.0, None), 503: (501, 102.0, None),
             900: (1, 100.0, None)}
    asked = []

    def cpu(pid):
        asked.append(pid)
        if pid == 503:
            raise OSError("gone")
        return 1.0

    life = command_life.ProofOfLife(table=lambda: table, clock=lambda: 110.0,
                                    cpu=cpu)
    life.sample([("s", "bg1", 500, 99.0, 100.0)])
    assert sorted(asked) == [501, 502, 503]
    assert life.state("s", "bg1") == command_life.MOVING


# --- the day the list was wrong ---------------------------------------------------

DAY = Path(__file__).parent / "fixtures" / "needs_you_day.json"


def _replay(world, monkeypatch, wait):
    """One ended turn of 28 Dec, rebuilt from record kinds alone."""
    now = time.time()
    kind = wait["records"]
    if kind == "long_command":
        d, table = _held_command(world, monkeypatch)
        _recheck(d)
        return _raised(d)
    closing = {}
    if kind.startswith("resumed_helper"):
        world.say(_at(_launch("a1"), now - 90),
                  _queued("enqueue", "a1", now - 60),
                  _at(_resume("a1"), now - 45),
                  _queued("remove", "a1", now - 44))
        world.child(WORKING)
        if kind.endswith("ask"):
            closing = {"closing": "ask"}
    d = _daemon(world)
    _send(d, _msg(**closing))
    return _raised(d)


def test_day_of_28_december(tmp_path, monkeypatch):
    waits = json.loads(DAY.read_text())["waits"]
    called, by_kind = {}, {}
    for wait in waits:
        kind = wait["records"]  # all a replay reads, so one replay a kind
        if kind not in by_kind:
            (tmp_path / kind).mkdir()
            by_kind[kind] = _replay(World(tmp_path / kind), monkeypatch, wait)
        called[wait["at"]] = by_kind[kind]
    assert called == {w["at"]: w["needed"] for w in waits}
    assert (list(called.values()).count(False),
            list(called.values()).count(True)) == (11, 7)


# --- nothing is needed ------------------------------------------------------------

def test_nothing_needed_is_quiet_and_stays_quiet_at_the_reminder(world, caplog):
    d = _daemon(world)
    d._board_state = {"cards": []}
    with caplog.at_level("INFO"):
        _send(d, _msg(closing="clear"), _msg("add", "Notification"))
    assert "No card for s \u2014 it said nothing is needed" in caplog.text
    assert not _raised(d)
    assert d._session_states["s"]["state"] == "idle"


@pytest.mark.parametrize("why", ["card not done", "held turn released"])
def test_nothing_needed_does_not_hide_unfinished_work(world, monkeypatch, why):
    d = _daemon(world)
    d._board_state = {"cards": []}
    if why == "card not done":
        d._board_state = {"cards": [{
            "id": "c1", "column_name": "in_progress", "session_id": "s",
            "link_state": "live"}]}
        _send(d, _msg(closing="clear"))
    else:
        _parked_helper(world)
        _held_then_gone(world, monkeypatch, d, closing="clear")
    assert _raised(d)


# --- a finished card --------------------------------------------------------------

#: The two ended turns of 28 Dec 2026, after the card had closed.
_CLOSE_OUT = "close-out: could not work out which session this is; nothing closed."
_IS_FINISHED = (
    "Yes, it's finished. The card is in Done, and `docs/look.md` is committed on "
    "the card branch (`ae788f4`), not yet merged into main or pushed.\n\nThe "
    "last `close-out:` line only means the script couldn't close this terminal "
    "tab by itself. You can close it yourself.")


def _says(world, words):
    world.say(json.dumps({"type": "assistant", "message": {
        "content": [{"type": "text", "text": words}]}}))


def _told(world):
    """A notice written to the record alone: it woke nobody."""
    world.say(json.dumps({
        "type": "user", "origin": {"kind": "task-notification"},
        "promptSource": "system", "queueTranscriptOnly": True,
        "message": {"content": "<task-notification>done</task-notification>"}}))


def _done_card(world, column="done"):
    d = _daemon(world, origin=origin.stamp("card-start", "c1", "bc-implementer"))
    d._board_state = {"cards": [{
        "id": "c1", "column_name": column, "session_id": "s",
        "link_state": "live"}]}
    return d


def test_a_done_cards_agent_that_asks_nothing_is_quiet(world, caplog):
    d = _done_card(world)
    with caplog.at_level("INFO"):
        _says(world, _CLOSE_OUT)
        _send(d, _msg(), _msg("add", "Notification"))
        assert not _raised(d)
        _says(world, _IS_FINISHED)
        _told(world)
        _send(d, _msg(), _msg("add", "Notification"))
        assert not _raised(d)
    assert "its card is in Done and it asked nothing" in caplog.text


@pytest.mark.parametrize("why", [
    "question", "marker", "card not done", "unreadable", "failed turn"])
def test_a_done_cards_agent_still_calls(world, why):
    d = _done_card(world, "in_progress" if why == "card not done" else "done")
    words = {"question": "Shall I delete the old table?",
             "marker": "Parked.\n\n<!-- bob-tldr: pick a format -->"}.get(
                 why, _CLOSE_OUT)
    if why != "unreadable":
        _says(world, words)
        _told(world)
    _send(d, _msg(hook="StopFailure" if why == "failed turn" else "Stop"))
    assert _raised(d)


# --- the count by cause -----------------------------------------------------------

@pytest.mark.parametrize("how,cause,row,roster", [
    ("card", "turn", "card", "busy"),
    ("permission", "permission", "chat", "unknown"),
    ("staff", "asked", "staff", "idle")])
def test_each_published_wait_is_logged_with_its_cause(world, caplog, how,
                                                      cause, row, roster):
    from dark_army_daemon import agents_poll

    caplog.set_level("INFO", logger="dark-army")
    extra = {}
    if how == "card":
        extra["origin"] = origin.stamp("card-start", "abc", "build")
    elif how == "staff":
        extra["origin"] = origin.stamp("mission")
    d = _daemon(world, **extra)
    d._analytics = tracker = _Tracker()
    if roster != "unknown":
        d._on_agent_records([agents_poll.AgentRecord(
            session_id="s", kind="interactive", activity=roster)])
    if how == "permission":
        _send(d, _msg("permission", "PermissionRequest", tool_name="Bash"),
              _msg("tool_use", "PreToolUse", tool_name="Bash"))
    else:
        asks = {"asks_person": True, "asks_outright": True}
        _send(d, _msg(**(asks if how == "staff" else {})))
        _send(d, _msg("dismiss", "UserPromptSubmit"))
    words = f"cause={cause} row={row} roster={roster}"
    assert f"Needs-you raised for s: {words}" in caplog.text
    assert f"Needs-you ended for s: person after 0s {words}" in caplog.text
    ended = [p for e, p in tracker.sent if e == "needs_you_ended"]
    assert ended == [{"outcome": "person", "seconds": 0, "cause": cause,
                      "row": row, "roster": roster,
                      "card_run": row == "card"}]


# --- a reminder that comes back with the same words ---------------------------

MARK = "ab" * 8


def _counted(d, monkeypatch):
    chimes, events = [], []
    d._schedule_notification_sound = lambda: chimes.append(1)
    monkeypatch.setattr(d, "analytics", lambda: SimpleNamespace(
        track=lambda e, p=None, **kw: events.append((e, p))))
    return chimes, lambda name: [p for e, p in events if e == name]


def _ask(mark=MARK):
    return _msg(closing="ask", ask_mark=mark, quiet_report=False)


def _reported(**extra):
    return _msg("dismiss", "UserPromptSubmit", machine_prompt=True, **extra)


def test_repeated_reminder_is_announced_once(world, monkeypatch):
    d = _daemon(world)
    chimes, sent = _counted(d, monkeypatch)
    row = {"waiting": [{"session_id": "s", "waiting_reason": "turn"}]}
    for _ in range(6):
        _send(d, _ask())
        assert _raised(d)
        d._note_waiting_reasons(row)
        _send(d, _reported())
        d._note_waiting_reasons({})
        # A turn that asks nothing stands between them.
        _send(d, _msg(quiet_report=True), _reported())
    assert len(chimes) == 1
    assert len(sent("session_wait_started")) == 1
    assert len(sent("needs_you_ended")) == 1
    assert [p["row"] for p in sent("needs_you_reminder_repeated")] == ["chat"] * 5
    assert "ask_mark" not in d._active_notifications.get("s", {})
    assert "s" in d._reminders


def test_repeated_reminder_is_told_again_after_the_person_typed(world,
                                                                monkeypatch):
    d = _daemon(world)
    chimes, _sent = _counted(d, monkeypatch)
    monkeypatch.setattr(d, "_channel_for_session", lambda sid: {"port": 1})
    monkeypatch.setattr(d, "_send_to_channel", AsyncMock(return_value=True))
    typed = (
        lambda: _send(d, _msg("dismiss", "UserPromptSubmit")),
        lambda: asyncio.run(d.push_channel_event("s", "ok", {"kind": "user"})),
        lambda: d.note_person_reply("s"),
    )
    _send(d, _ask())
    # A reply with the card still up releases nothing: no second buzz.
    d._card_rearm.clear()
    typed[1]()
    typed[2]()
    assert "s" not in d._card_rearm and "s" not in d._reminders
    for n, answer in enumerate(typed, start=2):
        _send(d, _reported())
        answer()
        _send(d, _reported(), _ask())
        assert len(chimes) == n, n


def test_repeated_reminder_with_new_words_is_told_again(world, monkeypatch):
    d = _daemon(world)
    chimes, _sent = _counted(d, monkeypatch)
    _send(d, _ask())
    _send(d, _reported())
    d._card_rearm.clear()
    _send(d, _ask("cd" * 8))
    assert len(chimes) == 2 and "s" in d._card_rearm
    # New words, or none, while a quiet repeat is still up are told.
    _send(d, _reported())
    _send(d, _ask("cd" * 8))
    assert "s" in d._repeat_waits and len(chimes) == 2
    _send(d, _ask("ef" * 8))
    assert "s" not in d._repeat_waits and len(chimes) == 3
    assert d._reminders["s"]["mark"] == "ef" * 8
    _send(d, _reported())
    _send(d, _ask("ef" * 8))
    _send(d, _msg(closing="ask", quiet_report=False))
    assert "s" not in d._repeat_waits and len(chimes) == 4


def test_repeated_reminder_never_quiets_another_wait(world, monkeypatch):
    d = _daemon(world)
    chimes, _sent = _counted(d, monkeypatch)
    for _ in range(2):
        _send(d, _ask())
        _send(d, _reported())
    for cause, msg in (
            ("permission", _msg("permission", "Notification",
                                tool_name="Bash")),
            ("question", _msg("tool_use", "PreToolUse",
                              tool_name="AskUserQuestion")),
            ("failure", _msg(hook="StopFailure"))):
        d._card_rearm.clear()
        _send(d, msg)
        assert d._wait_cause("s") == cause and "s" in d._card_rearm, cause
        assert "s" not in d._repeat_waits, cause
        _send(d, _reported())
    assert len(chimes) == 2
    _send(d, _ask())
    assert len(chimes) == 2


def test_repeated_reminder_cancelled_in_its_grace_was_not_told(world,
                                                               monkeypatch):
    d = _daemon(world)
    chimes, _sent = _counted(d, monkeypatch)
    _send(d, _ask(), _reported())
    assert not chimes and "s" not in d._reminders
    _send(d, _ask())
    assert len(chimes) == 1


@pytest.mark.asyncio
async def test_repeated_reminder_reaches_the_chief_once(daemon, monkeypatch):
    d, _store = daemon
    pushed = []

    async def push(sid, text, meta=None):
        pushed.append(text)
        return True

    monkeypatch.setattr(d, "push_channel_event", push)
    monkeypatch.setattr(d, "_mission_session_ids", lambda: set())
    monkeypatch.setattr(d, "_chief_session_id", lambda: "bob")
    d._board_state = {"cards": []}
    d._agents_snapshot_cache = {"waiting": []}
    clock = [1000.0]

    async def look(*rows):
        d._agents_snapshot_cache = {"waiting": list(rows)}
        clock[0] += chief.DIGEST_SECONDS + 1
        await d._chief_pass(clock[0])

    async def turn(mark):
        d.__dict__.setdefault("_ask_marks", {})["s1"] = mark
        d._begin_wait("s1", "asked")
        await look({"session_id": "s1", "name": "fixer", "project": "p"})
        d._end_needs_you("s1", "machine_prompt")
        await look()

    await look()
    for _ in range(3):
        await turn(MARK)
    assert len(pushed) == 1 and "fixer" in pushed[0]
    await turn("cd" * 8)
    assert len(pushed) == 2
    # A newly started Chief Agent was told nothing: he hears it once.
    monkeypatch.setattr(d, "_chief_session_id", lambda: "bob-2")
    await look()
    for _ in range(2):
        await turn("cd" * 8)
    assert len(pushed) == 3 and "fixer" in pushed[-1]
