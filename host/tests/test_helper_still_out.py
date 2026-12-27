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

import pytest

from dark_army_daemon import daemon as daemon_mod
from dark_army_daemon import background_watch, goals, origin, subagent_watch
from dark_army_daemon.daemon import BobDaemon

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


def _send(d, *msgs):
    async def go():
        for msg in msgs:
            await d._handle_message(msg)
        await asyncio.sleep(GRACE * 5)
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


def test_a_server_left_running_by_a_returned_helper_holds_nothing(world):
    _parked_helper(world, task="running", returned=True)
    d = _daemon(world, subagents_async={"a1": time.time() - 60})
    _send(d, _msg())
    assert _raised(d)


@pytest.mark.parametrize("silence", [150, 210])
def test_a_helper_silent_inside_one_command_is_not_let_go(world, silence):
    world.say(_launch("a1"))
    world.child(WORKING, age=silence)
    d = _daemon(world, subagents_async={"a1": time.time() - silence})
    _send(d, _msg())
    assert not _raised(d)
    _age(world.child_path(), silence + 60)
    _send(d, _msg("add", "Notification"))
    assert not _raised(d)


def test_an_interrupted_helper_is_not_out(world):
    world.say(_launch("a1"))
    world.child(WORKING, INTERRUPTED)
    d = _daemon(world)
    _send(d, _msg())
    assert _raised(d)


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


# --- a resumed helper -----------------------------------------------------------

def _resumed(world):
    world.say(_launch("a1"), _note("a1", parked=False), _resume("a1"))


def test_a_resumed_helper_mid_turn_is_out(world):
    _resumed(world)
    world.child(ENDED, WORKING)
    d = _daemon(world, subagents_async={"a1": time.time() - 30})
    _send(d, _msg())
    assert not _raised(d)
    assert _row_helpers(d) == ["a1"]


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
        # A question in words raises no card either, but it is counted, and
        # not forgotten, until somebody types.
        assert d._reconciled_categories()["s"] == "sleeping"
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
        await asyncio.sleep(GRACE * 5)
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


# --- the test line, and a card taken back -------------------------------------

HOUR = background_watch.PARK_MAX_SECONDS
FOUR = background_watch.LINE_PARK_MAX_SECONDS


@pytest.mark.parametrize("age, in_line, raised", [
    (HOUR + 600, True, False),
    (HOUR + 600, False, True),      # hung, and not in the line
    (FOUR + 60, True, True),        # the line's own end
])
@pytest.mark.parametrize("whose", ["own", "helper"])
def test_line_a_run_past_the_hour_holds_only_while_it_is_there(
        world, monkeypatch, whose, age, in_line, raised):
    at = time.time() - age
    launch = _bg("bg1", world.output(), at=at)
    if whose == "own":
        world.say(launch.replace('"isSidechain": true, ', ""))
    else:
        world.say(_launch("a1"))
        world.child(launch, ENDED, age=age)
        world.say(_note("a1", parked=True))
    monkeypatch.setattr(BobDaemon, "_in_test_line",
                        staticmethod(lambda state: in_line))
    d = _daemon(world, pid=500)
    _send(d, _msg())
    assert _raised(d) is raised
    if not raised:
        # It leaves the line (a run that ended or hung): the wait is told.
        monkeypatch.setattr(BobDaemon, "_in_test_line",
                            staticmethod(lambda state: False))
        _release_now(monkeypatch)
        _recheck(d, 2)
        assert _raised(d)


def _taken_back_world(world, monkeypatch, between=None, asks=True):
    """A held turn released because its work was out of sight, then seen."""
    d = _daemon(world, tool_snag={"n": 2})
    d._analytics = _Tracker()
    _parked_helper(world)
    _held_then_gone(world, monkeypatch, d, asks_nothing=asks)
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
    d = _taken_back_world(world, monkeypatch, asks=False)
    assert _raised(d)
    monkeypatch.setattr("dark_army_daemon.suite_line.in_line",
                        lambda pid: True)
    assert d._in_test_line({"pid": 5}) is True
    assert d._in_test_line(d._session_states["s"]) is False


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
    _held_then_gone(world, monkeypatch, d, asks_nothing=True)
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


@pytest.mark.parametrize("whose", ["own", "helper", "line"])
def test_after_compact_a_held_turn_is_still_watched(world, monkeypatch, whose):
    """Held on a command or a helper, compacted, reminded: nothing is said
    while it runs, and its silent death is."""
    line = {"in": whose == "line"}
    monkeypatch.setattr(BobDaemon, "_in_test_line",
                        staticmethod(lambda state: line["in"]))
    if whose == "helper":
        _parked_helper(world)
    else:
        at = time.time() - (HOUR + 600 if whose == "line" else 0)
        world.say(_bg("bg1", world.output(), at=at)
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
    line["in"] = False
    if whose == "own":
        world.output(exited=True)
    elif whose == "helper":
        world.say(_note("a1", parked=False))
    _recheck(d, 3)
    assert _raised(d)
    assert [p["compacted"] for e, p in tracker.sent
            if e == "parked_turn_settled"] == [True]
