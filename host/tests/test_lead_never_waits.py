"""A Lead never waits for a card inside its turn (`docs/chief-agent.md`, *A
Lead never waits inside its turn*).

22 Dec 2026: a Lead sat in four `sleep` loops for half an hour on a queued
card while the Chief Agent's messages waited behind them."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import (background_watch, board_queue, channel_server, chief, paths,
                              daemon as daemon_mod)
from tests.test_chief_agent import _pool
from tests.test_lead_coordinates_cards import _card, _lead, _waiting
from tests.test_mission_control import checkout, daemon  # noqa: F401 — fixtures

REPO = Path(__file__).resolve().parents[2]

WAITS = [
    "for i in $(seq 1 55); do s=$(curl -s http://127.0.0.1:19874/api/board); "
    "echo \"$s\" | grep -q in_progress && break; sleep 10; done",
    "for i in $(seq 1 20)\ndo\n  curl -s http://127.0.0.1:19874/api/state\n"
    "  sleep 10\ndone",
    "until curl -s http://127.0.0.1:19874/api/board | grep -q done; do "
    "sleep 15; done",
    "while true; do git log -1 | grep -q Merge && break; sleep \"$N\"; done",
    "sleep 90 && curl -s http://127.0.0.1:19874/api/board",
    "sleep 30; curl -s x; sleep 30",
    "sleep 2m",
    "cd /tmp && gh run watch 123",
]
NOT_WAITS = [
    "cd host && .venv/bin/pytest -q",
    "cd panel && swift build -c release",
    "sleep 5; curl -s http://127.0.0.1:19874/api/state",
    "grep -n 'sleep 90' file.py",
    "echo \"while true; do sleep 5; done\"",
    "for f in a b c; do wc -l $f; done; sleep 2",
    "cat > x.sh <<'EOF'\nwhile true; do sleep 60; done\nEOF",
    "",
]


@pytest.mark.parametrize("command", WAITS)
def test_a_wait_loop_is_recognised(command):
    assert chief.is_wait_loop(command)


@pytest.mark.parametrize("command", NOT_WAITS)
def test_work_is_not_a_wait_loop(command):
    assert not chief.is_wait_loop(command)


def _iso(at):
    return datetime.fromtimestamp(at, timezone.utc).isoformat().replace(
        "+00:00", "Z")


def _transcript(tmp_path, command, at, tool_id="toolu_1", **extra):
    path = tmp_path / "t.jsonl"
    path.write_text(json.dumps({
        "type": "assistant", "timestamp": _iso(at),
        "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": tool_id, "name": "Bash",
             "input": {"command": command, **extra}}]}}) + "\n")
    return str(path)


def test_open_command_agrees_with_open_tool_call(tmp_path):
    at = time.time() - 100
    path = _transcript(tmp_path, WAITS[0], at)
    got = background_watch.open_command(path)
    assert got[0] == "toolu_1" and got[2] == WAITS[0]
    assert abs(got[1] - background_watch.open_tool_call(path)) < 1
    with open(path, "a") as fh:
        fh.write(json.dumps({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "toolu_1"}]}}) + "\n")
    assert background_watch.open_command(path) is None
    assert background_watch.open_tool_call(path) is None
    assert background_watch.open_command("") is None


def _nudging(d, monkeypatch, tmp_path, command=WAITS[0], ago=120):
    _pool(d, monkeypatch, {"main": "l1"}, {"l1": "running"})
    monkeypatch.setattr(d, "_chief_session_id", lambda: "bob")
    typed = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "_reply_to_hosted_terminal", typed)
    events: list = []
    monkeypatch.setattr(d, "track_event",
                        lambda e, p=None, **kw: events.append((e, p)))
    path = _transcript(tmp_path, command, time.time() - ago)
    d._session_states["l1"] = {"transcript_path": path, "state": "working"}
    state = d._chief_state()
    state["delegations"]["l1"] = {"target": "mission", "at": 1.0,
                                  "submits": 3}
    line = [{"text": "x", "kind": "handoff"}, {"text": "y", "kind": "handoff"}]

    async def look():
        state.setdefault("wait_checked", {}).clear()
        await d._lead_wait_nudge("main", "l1", line)

    return state, typed, events, look


@pytest.mark.asyncio
async def test_a_waiting_lead_is_told_once_per_call(daemon, monkeypatch,
                                                    tmp_path):
    d, _ = daemon
    state, typed, events, look = _nudging(d, monkeypatch, tmp_path)
    await look()
    await look()
    assert typed.await_count == 1
    sid, text = typed.await_args.args
    assert sid == "l1"
    assert text.startswith("From Dark Army, for the card you coordinate")
    assert "2 message(s) cannot reach you" in text
    assert "\n" not in text
    assert state["delegations"]["l1"]["submits"] == 4
    assert events == [("lead_wait_nudged",
                       {"held": 2, "minutes": 2, "nth": 1})]


@pytest.mark.asyncio
async def test_the_nudge_is_not_the_persons_request_to_a_fast_track(
        daemon, monkeypatch, tmp_path):
    d, _ = daemon
    _, typed, _, look = _nudging(d, monkeypatch, tmp_path)
    d._fast_prompted("l1", "person")
    assert "l1" in d._fast_person
    await look()
    assert typed.await_count == 1
    assert "l1" not in d._fast_person
    d._fast_prompted("l1", "person")        # the nudge's own hook
    assert "l1" not in d._fast_person


@pytest.mark.asyncio
async def test_three_nudges_at_most(daemon, monkeypatch, tmp_path):
    d, _ = daemon
    _, typed, _, look = _nudging(d, monkeypatch, tmp_path)
    for n in range(5):
        _transcript(tmp_path, WAITS[0], time.time() - 120, tool_id=f"t{n}")
        await look()
    assert typed.await_count == chief.MAX_LEAD_NUDGES


@pytest.mark.asyncio
@pytest.mark.parametrize("over", ["prompt", "question", "young", "build"])
async def test_no_nudge_over_a_dialog_or_for_work(daemon, monkeypatch,
                                                  tmp_path, over):
    d, _ = daemon
    _, typed, _, look = _nudging(
        d, monkeypatch, tmp_path,
        command="swift build" if over == "build" else WAITS[0],
        ago=20 if over == "young" else 120)
    if over == "prompt":
        monkeypatch.setattr(d, "_prompts_by_session", lambda: {"l1": {}})
    if over == "question":
        d._pending_questions["l1"] = {"id": "q"}
    await look()
    assert not typed.await_count


@pytest.mark.asyncio
@pytest.mark.parametrize("target,held", [("mission", True), ("mission", False),
                                         ("support", True)])
async def test_only_a_lead_tab_holding_a_line_is_nudged(
        daemon, monkeypatch, tmp_path, target, held):
    d, _ = daemon
    _nudging(d, monkeypatch, tmp_path)
    nudge = AsyncMock()
    monkeypatch.setattr(d, "_lead_wait_nudge", nudge)
    real_sleep = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda s: real_sleep(0))
    if held:
        d._delegate_queue("bob", target, "main", "waiting work", "tab main")
    for _ in range(40):
        await real_sleep(0)
    assert bool(nudge.await_count) == (held and target == "mission")
    for task in d._chief_state().get("queue_tasks", {}).values():
        task.cancel()
    await d._chief_saves_done()


def _direct(d, monkeypatch, cards):
    events, pushed, queued = _lead(d, monkeypatch, cards)
    monkeypatch.setattr(d, "_may_review_merge", lambda sid: sid == "lead-main")
    state = d._chief_state()
    handoff = state["delegations"].pop("lead-main")
    state["handed"] = {"lead-main": {"text": handoff["text"], "submits": 5}}
    return events, queued


@pytest.mark.asyncio
async def test_a_queued_start_is_followed_and_says_stop_waiting(
        daemon, monkeypatch):
    d, _ = daemon
    card = _card()
    _lead(d, monkeypatch, [card])

    async def queued(cid, **kw):
        card["queue_state"] = "queued"
        return False, "Queued \u2014 Dark Army will start it later"

    monkeypatch.setattr(d, "dispatch_card", queued)
    ok, detail, _ = await d.handoff_action("lead-main", "start",
                                           {"card_id": "c1"})
    assert not ok and detail.startswith("Queued")
    assert detail.endswith(chief.WAKE_NOTE)
    assert d._chief_state()["coordinating"]["c1"]["tab"] == "main"


@pytest.mark.asyncio
async def test_a_plain_refusal_is_not_followed(daemon, monkeypatch):
    d, _ = daemon
    _lead(d, monkeypatch, [_card()])
    monkeypatch.setattr(d, "dispatch_card",
                        AsyncMock(return_value=(False, "kill switch")))
    _, detail, _ = await d.handoff_action("lead-main", "start",
                                          {"card_id": "c1"})
    assert detail == "kill switch"
    assert not d._chief_state()["coordinating"]


@pytest.mark.asyncio
async def test_a_machine_woken_start_is_followed(daemon, monkeypatch):
    d, _ = daemon
    _direct(d, monkeypatch, [_card()])
    d._prompt_submits["lead-main"] = 6          # the typed hand-off alone
    monkeypatch.setattr(d, "dispatch_card", AsyncMock(return_value=(True, "ok")))
    ok, detail, _ = await d.handoff_action("lead-main", "start",
                                           {"card_id": "c1"})
    assert ok and chief.WAKE_NOTE in detail
    assert "plan, start" in d._chief_state()["coordinating"]["c1"]["brief"]


@pytest.mark.asyncio
async def test_a_start_after_the_person_typed_is_not_followed(
        daemon, monkeypatch):
    d, _ = daemon
    _direct(d, monkeypatch, [_card()])
    d._prompt_submits["lead-main"] = 7
    monkeypatch.setattr(d, "dispatch_card", AsyncMock(return_value=(True, "ok")))
    ok, detail, _ = await d.handoff_action("lead-main", "start",
                                           {"card_id": "c1"})
    assert ok and chief.WAKE_NOTE not in detail
    assert not d._chief_state()["coordinating"]


@pytest.mark.asyncio
async def test_a_woken_turn_gets_no_other_right(daemon, monkeypatch):
    d, _ = daemon
    _direct(d, monkeypatch, [_card()])
    for action in ("remove", "edit", "deploy"):
        ok, _, _ = await d.handoff_action("lead-main", action,
                                          {"card_id": "c1"})
        assert not ok


@pytest.mark.asyncio
async def test_refine_and_review_merge_carry_the_note(daemon, monkeypatch):
    d, _ = daemon
    _lead(d, monkeypatch, [_card()])
    monkeypatch.setattr(d, "refine_card", AsyncMock(return_value=(True, "ok")))
    monkeypatch.setattr(d, "review_merge_card",
                        AsyncMock(return_value=(True, "review started")))
    monkeypatch.setattr(d, "_may_review_merge", lambda sid: True)
    _, detail, _ = await d.handoff_action("lead-main", "refine",
                                          {"card_id": "c1"})
    assert detail.endswith(chief.WAKE_NOTE)
    _, detail = await d.chief_review_merge("lead-main", "c1")
    assert detail.endswith(chief.WAKE_NOTE)
    _, detail = await d.chief_review_merge("bob", "c1")
    assert chief.WAKE_NOTE not in detail


async def _followed(d, monkeypatch, card):
    events, pushed, queued = _lead(d, monkeypatch, [card])
    await d._chief_pass(1000.0)
    d._chief_coordinate("lead-main", "c1")
    return events, queued


def _set(d, **kw):
    d._board_state = {"cards": [_card(**kw)]}


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [{"link_state": "ended"},
                                    {"dispatch_error": "no terminal"}])
async def test_a_run_that_stopped_is_handed_once_it_settles(
        daemon, monkeypatch, change):
    d, _ = daemon
    events, queued = await _followed(d, monkeypatch,
                                     _card(column="in_progress"))
    _set(d, column="in_progress", **change)
    await d._chief_pass(1010.0)
    assert not queued
    assert d._chief_wait_seconds(1010.0) is not None
    await d._chief_pass(1010.0 + chief.STOP_SETTLE_SECONDS)
    await d._chief_pass(1100.0)
    assert len(queued) == 1 and "stopped" in queued[0][1]
    assert ("lead_coordination_routed", {"kind": "stopped"}) in events


@pytest.mark.asyncio
async def test_merged_is_handed_once_and_ends_the_record(daemon, monkeypatch):
    d, _ = daemon
    events, queued = await _followed(d, monkeypatch, _card(column="done"))
    _set(d, column="done", merge_state="merged")
    await d._chief_pass(1010.0)
    await d._chief_pass(1020.0)
    assert len(queued) == 1 and "merged" in queued[0][1]
    assert not d._chief_state()["coordinating"]
    assert ("lead_coordination_routed", {"kind": "merged"}) in events
    assert not any(line.startswith("\u21e2")
                   for line in d._chief_state()["lines"])


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [
    {"merge_state": "conflict", "merge_stop_mark": "merge_stop:conflict:1"},
    {"merge_state": "checks_failed",
     "merge_stop_mark": "merge_stop:checks_failed:2"},
    {"review_verdict": "stop", "merge_stop_mark": "review_stop:a"}])
async def test_a_turned_down_merge_is_handed_once(daemon, monkeypatch, change):
    d, _ = daemon
    events, queued = await _followed(d, monkeypatch, _card(column="done"))
    _set(d, column="done", **change)
    await d._chief_pass(1010.0)
    await d._chief_pass(1020.0)
    assert len(queued) == 1
    assert ("lead_coordination_routed", {"kind": "merge_stopped"}) in events
    # Pressed, then stopped again the same way: handed again.
    _set(d, column="done", needs_you=False)
    d._chief_forget_stops()
    await d._chief_pass(1030.0)
    _set(d, column="done", **change)
    await d._chief_pass(1040.0)
    assert len(queued) == 2


@pytest.mark.asyncio
async def test_a_full_line_loses_nothing(daemon, monkeypatch):
    d, _ = daemon
    _, queued = await _followed(d, monkeypatch, _card(column="in_progress"))
    room = [False]

    def queue(session_id, target, tab, text, label, **kw):
        if room[0]:
            queued.append((tab, text))
        return room[0], ""

    monkeypatch.setattr(d, "_delegate_queue", queue)
    for column in ({"column": "in_progress", "session_id": "s-card",
                    "decision_question": "Which colour?",
                    "decision_session_id": "s-card",
                    "decision_mark": board_queue.routine_stamp(
                        "Which colour?")}, {"column": "done"}):
        room[0] = False
        _set(d, **column)
        await d._chief_pass(1010.0)
        room[0] = True
        before = len(queued)
        await d._chief_pass(1020.0)
        await d._chief_pass(1030.0)
        assert len(queued) == before + 1


@pytest.mark.asyncio
async def test_a_restart_keeps_the_record(daemon, monkeypatch, tmp_path):
    d, _ = daemon
    monkeypatch.setattr(paths, "CHIEF_LINES_PATH", tmp_path / "lines.json")
    await _followed(d, monkeypatch, _card(column="in_progress"))
    d._chief_save_lines()
    await d._chief_saves_done()
    before = d._chief_state()["coordinating"]["c1"]
    d.__dict__.pop("_chief")
    d._chief_load_lines()
    after = d._chief_state()["coordinating"]["c1"]
    assert after["tab"] == before["tab"] and after["brief"] == before["brief"]
    # Before the board is read, nothing is dropped.
    d._board_state = {}
    d._coordination_pass(d._chief_state(), {}, time.time(), "bob")
    assert "c1" in d._chief_state()["coordinating"]
    # Nor while the board cannot be read: its payload has no cards then.
    d._board_state = {"available": False, "cards": []}
    d._coordination_pass(d._chief_state(), {}, time.time(), "bob")
    assert "c1" in d._chief_state()["coordinating"]


def test_a_damaged_record_reads_as_nothing(tmp_path):
    path = tmp_path / "lines.json"
    path.write_text('{"v":1,"coordinating":{"a":5,"b":{"tab":""},'
                    '"c":{"tab":"main","at":"x"}}}')
    got = chief.load_lines(path)["coordinating"]
    assert list(got) == ["c"] and got["c"]["at"] == 0.0


def test_the_words_end_the_turn():
    for kind in chief.COORDINATION_KINDS:
        text = chief.coordination_text(kind, "T", "c1", "why", "brief")
        assert "then end the turn" in text
        assert len(text) <= chief.DELIVERY_CHARS
    assert "Do not wait for it." in chief.WAKE_NOTE
    assert {"stopped", "merged", "merge_stopped"} <= set(
        chief.COORDINATION_KINDS)


def test_the_briefs_say_never_wait():
    lead = " ".join(
        (REPO / "docs" / "mission-control-brief.md").read_text().split())
    assert "**Never wait inside a turn.**" in lead
    assert "**one background command**" in lead
    assert "each card on its own" not in lead
    chief_brief = " ".join(
        (REPO / "docs" / "chief-agent-brief.md").read_text().split())
    assert "`replaces`" in chief_brief
    assert "Dark Army wakes that Lead" in chief_brief
    assert "replaces" in channel_server.DELEGATE_TOOL["description"]


@pytest.mark.asyncio
async def test_a_second_stop_on_the_same_card_wakes_again(daemon, monkeypatch):
    d, _ = daemon
    events, queued = await _followed(d, monkeypatch, _card(column="done"))
    monkeypatch.setattr(d, "_merge_tip", AsyncMock(return_value=""))
    monkeypatch.setattr(d, "_consult_plan_door", AsyncMock(return_value=""))
    monkeypatch.setattr(d, "_publish_board", AsyncMock())

    async def stop(now):
        _set(d, column="done", review_verdict="stop")
        await d._review_merge_from_answer("c1", {}, "VERDICT: STOP\nno")
        await d._chief_pass(now)
        await d._chief_pass(now + 5)

    await stop(1010.0)
    assert len(queued) == 1
    # Pressed again: the old verdict is still on the card, and says nothing.
    monkeypatch.setattr(d, "review_merge_card",
                        AsyncMock(return_value=(True, "review started")))
    monkeypatch.setattr(d, "_may_review_merge", lambda sid: True)
    await d.chief_review_merge("lead-main", "c1")
    await d._chief_pass(1030.0)
    assert len(queued) == 1
    await stop(1050.0)
    assert len(queued) == 2 and "turned down" in queued[1][1]


@pytest.mark.asyncio
async def test_nothing_to_merge_promises_no_wake(daemon, monkeypatch):
    d, _ = daemon
    card = _card(column="done")
    _lead(d, monkeypatch, [card])

    async def nothing(cid):
        card["merge_state"] = "merged"
        return True, "nothing to merge"

    monkeypatch.setattr(d, "review_merge_card", nothing)
    monkeypatch.setattr(d, "_may_review_merge", lambda sid: True)
    _, detail = await d.chief_review_merge("lead-main", "c1")
    assert detail == "nothing to merge"
    assert not d._chief_state()["coordinating"]


@pytest.mark.asyncio
async def test_no_wake_is_promised_while_the_chief_is_closed(
        daemon, monkeypatch):
    d, _ = daemon
    _lead(d, monkeypatch, [_card()])
    monkeypatch.setattr(d, "_chief_session_id", lambda: "")
    monkeypatch.setattr(d, "refine_card", AsyncMock(return_value=(True, "ok")))
    monkeypatch.setattr(d, "review_merge_card",
                        AsyncMock(return_value=(True, "review started")))
    monkeypatch.setattr(d, "_may_review_merge", lambda sid: True)
    _, detail, _ = await d.handoff_action("lead-main", "refine",
                                          {"card_id": "c1"})
    assert detail == "ok"
    _, detail = await d.chief_review_merge("lead-main", "c1")
    assert detail == "review started"


@pytest.mark.asyncio
async def test_a_forgotten_session_is_not_read_as_woken(daemon, monkeypatch):
    d, _ = daemon
    _direct(d, monkeypatch, [_card()])
    d._chief_state()["nudges"]["lead-main"] = {"key": 0, "calls": []}
    d._forget_session("lead-main")
    assert "lead-main" not in d._chief_state()["handed"]
    assert "lead-main" not in d._chief_state()["nudges"]
    d._prompt_submits["lead-main"] = 1          # the person typed again
    monkeypatch.setattr(d, "dispatch_card", AsyncMock(return_value=(True, "ok")))
    ok, detail, _ = await d.handoff_action("lead-main", "start",
                                           {"card_id": "c1"})
    assert ok and chief.WAKE_NOTE not in detail
    assert not d._chief_state()["coordinating"]


def test_a_huge_command_is_not_matched():
    text = "cat <<EOF\n" + "\n" * 20000 + "while true; do sleep 90; done"
    started = time.time()
    assert not chief.is_wait_loop(text)
    assert time.time() - started < 0.2
