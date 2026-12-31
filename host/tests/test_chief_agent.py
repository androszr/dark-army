"""The Chief Agent (`plans/2026-12-20-chief-agent.md`, `docs/chief-agent.md`):
his tab, his two verbs and his briefing."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import mission
from dark_army_daemon import (analytics, cast, channel_server, chief, identity, merges,
                              lead_fresh)
from dark_army_daemon.api_server import ApiServer
from tests.test_mission_control import (  # noqa: F401 — fixtures
    _close_all, _enrol, _real_spawn, checkout, daemon)
from tests.test_mission_local import _ready

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def chief_checkout(checkout):
    (checkout / "docs" / "chief-agent-brief.md").write_text(
        (REPO / "docs" / "chief-agent-brief.md").read_text())
    return checkout


# --- the tab -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_chief_opens_once_with_his_own_brief_and_grant(
        daemon, chief_checkout, monkeypatch, tmp_path):
    d, _store = daemon
    opened: list = []
    _enrol(monkeypatch, chief_checkout)
    _real_spawn(monkeypatch, d, opened)
    diary: list = []
    monkeypatch.setattr(d, "_log_event",
                        lambda kind, **kw: diary.append((kind, kw)))
    try:
        await d.open_mission()
        _ready(d)
        n = len(opened)
        ok, tab = await d.open_mission_tab(chief=True)
        assert ok, tab
        assert len(opened) == n + 1
        argv = opened[-1]["argv"]
        assert argv[-1] == chief.OPENING_PROMPT
        assert argv[argv.index("--agent") + 1] == chief.AGENT_NAME
        assert argv[argv.index("--name") + 1] == chief.DISPLAY_NAME
        assert chief.CHANNEL_RULE in argv
        assert not any(r.startswith(("Edit", "Write", "Bash(*"))
                       for r in argv)
        snap = d.mission_snapshot()
        entry = next(t for t in snap["tabs"] if t["id"] == tab)
        assert entry["chief"] is True and entry["support"] is False
        assert ("mission_tab_opened", {"detail": {"kind": "chief"}}) in diary
        # Kept, so the panel never asks about him again; and what was opened
        # before the record was kept is read off each agent's own file.
        assert "chief" in snap["opened"]
        assert d._mission["opened"] == ["chief"]
        files = scout, fixes, queue = (
            tmp_path / "scout", tmp_path / "fixes", tmp_path / "queue")
        assert mission.opened_before(*files) == frozenset()
        scout.write_text('{"on": false}', encoding="utf-8")
        fixes.write_text('{"first_on": 5}', encoding="utf-8")
        queue.write_text('{"items": [{"source": "chief"}]}', encoding="utf-8")
        assert mission.opened_before(*files) == {"scout", "delivery", "chief"}
        # A second press finds him alive and spawns nothing.
        _ready(d)
        assert await d.open_mission_tab(chief=True) == (True, tab)
        assert len(opened) == n + 1
        # He is a Lead Agents session for the board verbs, and his own.
        sid = entry["session_id"]
        assert d._is_chief_session(sid)
        assert d._is_mission_session(sid)
        assert not d._is_chief_session(snap["session_id"])
    finally:
        await _close_all(d)


@pytest.mark.asyncio
async def test_the_verbs_refuse_every_session_but_his(daemon, monkeypatch):
    d, _store = daemon
    card, detail = await d.chief_start_card("someone-else", "abcdef12")
    assert card is None and "Chief Agent" in detail
    ok, detail = await d.chief_delegate("someone-else", "mission", "fix it")
    assert not ok and "Chief Agent" in detail
    card, detail = await d.chief_review_merge("someone-else", "abcdef12")
    assert card is None and "Chief Agent" in detail


@pytest.mark.asyncio
async def test_a_review_is_the_ordinary_review_and_merge_press(daemon, monkeypatch):
    d, _store = daemon
    monkeypatch.setattr(d, "_is_chief_session", lambda sid: sid == "bob")
    monkeypatch.setattr(d, "_board_call", AsyncMock(
        return_value={"id": "c1", "title": "T", "project": "p"}))
    press = AsyncMock(return_value=(True, "reviewing"))
    monkeypatch.setattr(d, "review_merge_card", press)
    card, detail = await d.chief_review_merge("bob", "c1")
    assert card["id"] == "c1" and detail == "reviewing"
    press.assert_awaited_once_with("c1")
    press.return_value = (False, "nothing to merge")
    card, detail = await d.chief_review_merge("bob", "c1")
    assert card is None and detail == "nothing to merge"


@pytest.mark.asyncio
async def test_lead_agents_may_press_review_and_merge_but_support_may_not(
        daemon, monkeypatch):
    """The Chief Agent hands Review & merge down to Lead Agents by design; the gate
    once let only him through, so the hand-off had no hands."""
    d, _store = daemon
    monkeypatch.setattr(d, "_is_chief_session", lambda sid: False)
    monkeypatch.setattr(d, "mission_snapshot", lambda: {
        "session_id": "lead-main", "alive": True,
        "tabs": [{"id": "t1", "session_id": "lead-tab"},
                 {"id": "t2", "session_id": "support-tab", "support": True}]})
    monkeypatch.setattr(d, "_board_call", AsyncMock(
        return_value={"id": "c1", "title": "T", "project": "p"}))
    press = AsyncMock(return_value=(True, "reviewing"))
    monkeypatch.setattr(d, "review_merge_card", press)
    for sid in ("lead-main", "lead-tab"):
        card, detail = await d.chief_review_merge(sid, "c1")
        assert card["id"] == "c1" and detail == "reviewing"
    for sid in ("support-tab", "someone-else", ""):
        card, detail = await d.chief_review_merge(sid, "c1")
        assert card is None and "Lead Agents" in detail
    assert press.await_count == 2


@pytest.mark.asyncio
async def test_only_lead_agents_on_a_chief_hand_off_may_press_done(
        daemon, monkeypatch):
    """Done on a named card is the person's press, lent to Lead Agents only
    while it carries a hand-off of the Chief Agent's."""
    d, _store = daemon
    monkeypatch.setattr(d, "_is_chief_session", lambda sid: sid == "bob")
    monkeypatch.setattr(d, "mission_snapshot", lambda: {
        "session_id": "lead-main", "alive": True,
        "tabs": [{"id": "t1", "session_id": "lead-tab"},
                 {"id": "t2", "session_id": "support-tab", "support": True}]})
    monkeypatch.setattr(d, "_board", object())
    monkeypatch.setattr(d, "_publish_board", AsyncMock())
    calls: list = []

    async def board_call(verb, *args):
        calls.append((verb,) + args)
        return {"id": "c1", "title": "T", "project": "p",
                "column_name": "in_progress"}

    monkeypatch.setattr(d, "_board_call", board_call)
    press = AsyncMock(return_value=({"id": "c1", "title": "T"}, "updated"))
    monkeypatch.setattr(d, "update_card", press)
    diary: list = []
    monkeypatch.setattr(d, "_log_event",
                        lambda kind, **kw: diary.append((kind, kw)))
    state = d._chief_state()
    state["delegations"]["lead-main"] = {"target": "mission"}
    state["delegations"]["support-tab"] = {"target": "support"}
    # No hand-off, the wrong delegate, the Chief Agent himself, a stranger: refused.
    for sid in ("lead-tab", "support-tab", "bob", "someone-else", ""):
        card, detail = await d.chief_done_card(sid, "c1", "done")
        assert card is None and ("hand-off" in detail
                                 or "has not handed it" in detail)
    assert press.await_count == 0
    card, detail = await d.chief_done_card("lead-main", "c1", "   ")
    assert card is None and "why" in detail
    card, detail = await d.chief_done_card(
        "lead-main", "c1", "Built and pushed.", "Open the app on the phone.")
    assert card["id"] == "c1" and detail == "moved to Done"
    press.assert_awaited_once_with("c1", {"column_name": "done"})
    notes = [c for c in calls if c[0] == "add_message"]
    assert [n[2] for n in notes] == ["bob", "bob"]
    assert "Built and pushed." in notes[0][3]
    assert "Open the app on the phone." in notes[1][3]
    assert diary[-1][0] == "chief_card_done"
    assert diary[-1][1]["detail"] == {"manual_check": True}


@pytest.mark.asyncio
async def test_done_refuses_a_card_already_in_done(daemon, monkeypatch):
    d, _store = daemon
    monkeypatch.setattr(d, "_is_chief_session", lambda sid: False)
    monkeypatch.setattr(d, "mission_snapshot", lambda: {
        "session_id": "lead-main", "alive": True, "tabs": []})
    monkeypatch.setattr(d, "_board", object())
    monkeypatch.setattr(d, "_board_call", AsyncMock(
        return_value={"id": "c1", "column_name": "done"}))
    press = AsyncMock()
    monkeypatch.setattr(d, "update_card", press)
    d._chief_state()["delegations"]["lead-main"] = {"target": "mission"}
    card, detail = await d.chief_done_card("lead-main", "c1", "done")
    assert card is None and "already done" in detail
    assert press.await_count == 0


def test_the_done_tool_is_lead_agents_on_a_hand_off():
    words = channel_server.DONE_CARD_TOOL["description"]
    assert "Lead Agents" in words and "hand-off" in words
    assert channel_server.DONE_CARD_TOOL["inputSchema"]["required"] == [
        "card_id", "note"]


def test_the_review_and_merge_tool_names_lead_agents():
    words = channel_server.REVIEW_MERGE_TOOL["description"]
    assert "Lead Agents" in words and "Only the Chief Agent" not in words


@pytest.mark.asyncio
async def test_a_start_is_the_ordinary_dispatch(daemon, monkeypatch):
    d, store = daemon
    monkeypatch.setattr(d, "_is_chief_session", lambda sid: sid == "bob")
    monkeypatch.setattr(d, "_board_call", AsyncMock(
        return_value={"id": "c1", "title": "T", "project": "p"}))
    dispatch = AsyncMock(return_value=(True, "starting"))
    monkeypatch.setattr(d, "dispatch_card", dispatch)
    card, detail = await d.chief_start_card("bob", "c1")
    assert card["id"] == "c1" and detail == "starting"
    dispatch.assert_awaited_once_with("c1")
    dispatch.return_value = (False, "Dark Army is not allowed to start sessions")
    card, detail = await d.chief_start_card("bob", "c1")
    assert card is None and "not allowed" in detail
    assert chief.NO_PLAN_HINT not in detail      # not a Prep card


@pytest.mark.asyncio
async def test_an_unplanned_prep_card_refusal_says_plan_it_first(
        daemon, monkeypatch):
    d, _store = daemon
    monkeypatch.setattr(d, "_is_chief_session", lambda sid: sid == "bob")
    board = AsyncMock(return_value={"id": "c1", "title": "T", "project": "p",
                                    "column_name": "prep", "plan_path": ""})
    monkeypatch.setattr(d, "_board_call", board)
    monkeypatch.setattr(d, "dispatch_card", AsyncMock(
        return_value=(False, "the card has no plan yet")))
    card, detail = await d.chief_start_card("bob", "c1")
    assert card is None and detail.endswith(chief.NO_PLAN_HINT)
    # A scout starts without a plan: its refusal is never about one.
    board.return_value = {**board.return_value, "kind": "scout"}
    card, detail = await d.chief_start_card("bob", "c1")
    assert chief.NO_PLAN_HINT not in detail


def _pool(d, monkeypatch, tabs, cats, names=None):
    """A Lead Agents pool of `tabs` ({tab: sid}), each session's category
    and row name."""
    monkeypatch.setattr(d, "_is_chief_session", lambda sid: sid == "bob")
    monkeypatch.setattr(d, "_delegate_pool", lambda target: [
        {"tab": t, "session_id": sid, "label": f"tab {t}"}
        for t, sid in tabs.items()])
    monkeypatch.setattr(d, "_reconciled_categories", lambda: dict(cats))
    monkeypatch.setattr(d, "_prompts_by_session", lambda: {})
    d._agents_snapshot_cache = {"sleeping": [
        {"session_id": sid, "name": (names or {}).get(sid, "Lead Agents - Ready"),
         "last_text": ""} for sid in tabs.values()]}
    handed_before(d, tabs)


def handed_before(d, tabs):
    """Dark Army handed each tab work before, so none reads as the person's
    (`docs/chief-agent.md`, *A new job starts afresh*)."""
    d._chief_state()["leads"] = {
        t: dict(lead_fresh.new_record(""), handed_at=1.0, conv=sid)
        for t, sid in tabs.items()}


@pytest.mark.asyncio
async def test_a_delegation_is_the_persons_reply_lane(daemon, monkeypatch):
    d, _store = daemon
    _pool(d, monkeypatch, {"main": "lead-1"}, {"lead-1": "sleeping"})
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    ok, detail = await d.chief_delegate("bob", "mission", "run the tests")
    assert ok, detail
    sid, text = reply.await_args.args
    assert sid == "lead-1"
    assert text.startswith(f"From {chief.PERSONA}, the Chief Agent") and "run the tests" in text
    assert chief.ASK_MARKER in text and "AskUserQuestion" in text
    assert d._chief_state()["delegations"]["lead-1"]["label"] == "tab main"
    ok, detail = await d.chief_delegate("bob", "elsewhere", "x")
    assert not ok
    ok, detail = await d.chief_delegate("bob", "mission", "")
    assert not ok


@pytest.mark.asyncio
async def test_a_busy_tab_is_passed_over_for_a_free_one(daemon, monkeypatch):
    d, _store = daemon
    _pool(d, monkeypatch, {"main": "lead-1", "t2": "lead-2"},
          {"lead-1": "running", "lead-2": "waiting"})
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    ok, detail = await d.chief_delegate("bob", "mission", "look at X")
    assert ok and "t2" in detail
    assert reply.await_args.args[0] == "lead-2"
    # The tab now carries his hand-off, so the next piece goes elsewhere.
    ok, detail = await d.chief_delegate("bob", "mission", "look at Y")
    assert not ok


@pytest.mark.asyncio
async def test_a_used_tab_is_cleared_before_the_hand_off(daemon, monkeypatch):
    d, _store = daemon
    tabs = {"main": "lead-1"}
    cats = {"lead-1": "sleeping"}
    _pool(d, monkeypatch, tabs, cats, names={"lead-1": "[Lead]: Old work"})
    monkeypatch.setattr(d, "_reconciled_categories", lambda: dict(cats))
    wrap = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "wrap_up_session", wrap)
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    monkeypatch.setattr(chief, "DELIVERY_WAIT_SECONDS", 30)
    real_sleep = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda s: real_sleep(0))
    ok, detail = await d.chief_delegate("bob", "mission", "fix Z")
    assert ok and "cleared" in detail
    assert wrap.await_args.args == ("lead-1",)
    assert not reply.await_count
    # The /clear successor comes up in the same tab and takes the words.
    tabs["main"] = "lead-1b"
    cats["lead-1b"] = "sleeping"
    task = d._chief_state()["pending"]["main"]
    await task
    assert reply.await_args.args[0] == "lead-1b"
    assert "lead-1b" in d._chief_state()["delegations"]
    assert "main" not in d._chief_state()["pending"]


@pytest.mark.asyncio
async def test_every_tab_busy_opens_one_more_up_to_four(daemon, monkeypatch):
    d, _store = daemon
    tabs = {"main": "l1", "a": "l2", "b": "l3"}
    cats = {"l1": "running", "l2": "running", "l3": "running"}
    _pool(d, monkeypatch, tabs, cats)
    opened = AsyncMock(return_value=(True, "c"))
    monkeypatch.setattr(d, "open_mission_tab", opened)
    monkeypatch.setattr(d, "_delegate_later", lambda *a, **k: None)
    ok, detail = await d.chief_delegate("bob", "mission", "do W")
    assert ok and "opened a new one" in detail
    assert opened.await_count == 1
    tabs["c"] = "l4"
    cats["l4"] = "running"
    ok, detail = await d.chief_delegate("bob", "mission", "do V")
    # Four open and all busy: it joins the shortest line, untied, instead
    # of the old "all 4 busy" refusal (`test_chief_delegate_balance.py`).
    assert ok and "shortest line" in detail
    assert opened.await_count == 1
    for task in list(d._chief_state().get("queue_tasks", {}).values()):
        task.cancel()


@pytest.mark.asyncio
async def test_a_named_tab_continues_uncleared(daemon, monkeypatch):
    d, _store = daemon
    _pool(d, monkeypatch, {"main": "l1", "t2": "l2"},
          {"l1": "sleeping", "l2": "sleeping"},
          names={"l2": "[Lead]: Asked a question"})
    wrap = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "wrap_up_session", wrap)
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    ok, detail = await d.chief_delegate("bob", "mission", "Push this", tab="t2")
    assert ok, detail
    assert reply.await_args.args[0] == "l2" and not wrap.await_count
    ok, detail = await d.chief_delegate("bob", "mission", "x", tab="nope")
    assert not ok


def test_a_question_for_bob_is_carried_once(daemon, monkeypatch):
    d, _store = daemon
    _pool(d, monkeypatch, {"main": "l1"}, {"l1": "sleeping"})
    state = d._chief_state()
    d._chief_asks(state, baseline=True)
    d._agents_snapshot_cache = {"sleeping": [{"session_id": "l1",
        "last_text": "Done. Question for the Chief Agent: push? 1. Push this 2. Finish off"}]}
    lines = d._chief_asks(state)
    assert len(lines) == 1 and lines[0].startswith("\u2753")
    assert "tab main" in lines[0] and lines[0].count("Question for the Chief Agent") == 1
    assert d._chief_asks(state) == []


def test_a_delegated_answer_with_a_question_splits_in_two():
    from dark_army_daemon.daemon_chief import ChiefMixin
    lines = ChiefMixin._delegate_lines(
        "mission", "Built it. Question for the Chief Agent: push now?", "tab a")
    assert lines[0].startswith("\u21a9") and "Built it." in lines[0]
    assert lines[1].startswith("\u2753") and "push now?" in lines[1]


# --- the briefing --------------------------------------------------------------


def _card(cid, column, health="typical", title="A card"):
    return {"id": cid, "column_name": column, "title": title, "project": "p",
            "link_state": "", "run_health": {"class": health}}


def test_the_diff_names_what_changed_and_what_is_urgent():
    before = chief.card_marks([_card("a", "backlog"), _card("b", "in_progress"),
                               _card("gone", "prep")])
    after = chief.card_marks([_card("a", "in_progress"),
                              _card("b", "done"), _card("c", "prep")])
    lines, urgent = chief.diff(before, after, {}, {})
    text = "\n".join(lines)
    assert "Started: A card" in text and "Done: A card" in text
    assert "New card in Prep" in text and "Removed" in text
    assert not urgent
    wait = chief.waiting_marks({"waiting": [
        {"session_id": "s", "name": "autopilot", "project": "p",
         "origin_title": "fixer", "question": {"text": "May I push?"}},
        {"session_id": "bob"}]}, skip={"bob"})
    lines, urgent = chief.diff(after, after, {}, wait)
    assert urgent and "NEEDS YOU: fixer (p)" in lines[0]
    # One wait is told once; a new ask in it, or one gone and back, is told.
    def told(before_asks, now_asks, prev=wait):
        return bool(chief.diff(after, after, prev, wait, (), before_asks,
                               now_asks)[0])
    assert not told({"s": "q1"}, {"s": "q1"})
    assert not told({}, {"s": "q1"}) and not told({"s": "q1"}, {})
    assert told({"s": "turn"}, {"s": "p1"}) and told({"s": "q1"}, {"s": "q2"})
    assert told({"s": "q1"}, {"s": "q1"}, prev={})
    assert chief.ask_ids({"waiting": [
        {"session_id": "a", "question": {"id": "q"}, "waiting_reason": "question"},
        {"session_id": "b", "question": {"id": "q"}},
        {"session_id": "c", "waiting_reason": "failure"},
        {"session_id": "d"}]}, {"b": [{"request_id": "p"}]}) == {
            "a": "q", "b": "p", "c": "failure"}
    # Permission questions: the card and the command, each new one told.
    stopped = {"waiting": [{"session_id": "s", "project": "p",
                            "origin_title": "Fix the pump"}]}
    one = {"request_id": "r2", "session_id": "s", "tool_name": "Bash",
           "description": "make\n\x1b[2Jdeploy"}
    two = {**one, "request_id": "r1", "description": "rm -rf build"}
    asks = chief.asks_by_session([one])
    first = chief.waiting_marks(stopped, asks=asks)
    assert first["s"] == ("Fix the pump", "p",
                          "asks permission for Bash: make [2Jdeploy")
    # A channel relay (no `via`): the command comes from its arguments,
    # whole or cut short; a hook row's description already is the command.
    def said(preview, via=""):
        row = {**one, "description": "Run tests", "input_preview": preview,
               "via": via}
        asks = chief.asks_by_session([row])
        words = chief.waiting_marks(stopped, asks=asks)["s"][2]
        return words.removeprefix("asks permission for Bash: ")
    assert said('{"command": "make\\ndeploy", "description": "x"}') == "make deploy"
    assert said('{"command": "rm -rf \\"a b\\" \\u00\u2026') == 'rm -rf "a b" \u2026'
    assert said('{"command": "ls -la') == "ls -la\u2026"
    assert said('{"url": "x"}') == "Run tests"
    assert said('{"command": "other"}', "hook") == "Run tests"
    both = chief.asks_by_session([one, two])
    second = chief.waiting_marks(stopped, asks=both)
    assert second["s"][2] == (
        "asks permission for Bash: rm -rf build (and 1 more)")
    assert chief.ask_ids(stopped, both) == {"s": "r1|r2"}
    lines, urgent = chief.diff(after, after, first, second, (),
                               chief.ask_ids(stopped, asks),
                               chief.ask_ids(stopped, both))
    assert urgent and "Fix the pump" in lines[0] and "rm -rf build" in lines[0]
    worrying = chief.card_marks([_card("a", "in_progress", "worrying")])
    lines, urgent = chief.diff(after, worrying, {}, {})
    assert urgent and any("Worrying" in line for line in lines)


def test_the_briefing_follows_a_review_and_merge_step_by_step():
    def card(**kw):
        return {**_card("a", "done", title="Waveform"), **kw}
    steps = [card(), card(review_merge_phase="waiting"),
             card(review_merge_phase="reviewing"),
             card(review_merge_phase="approved", review_verdict="ship"),
             card(merge_state="merged", review_verdict="ship")]
    marks = [chief.card_marks([c]) for c in steps]
    said = []
    for before, after in zip(marks, marks[1:]):
        lines, urgent = chief.diff(before, after, {}, {})
        assert not urgent and len(lines) == 1
        said.append(lines[0])
    assert "waiting its turn: Waveform (p)" in said[0]
    assert "reviewing: Waveform" in said[1]
    assert "SHIP" in said[2] and said[3].endswith("Merged: Waveform (p)")
    stops = [card(review_verdict="stop", merge_stop_mark="review_stop:a"),
             card(merge_state="conflict",
                  merge_stop_mark="merge_stop:conflict:1"),
             card(merge_state="checks_failed",
                  merge_stop_mark="merge_stop:checks_failed:2")]
    for stop in stops:
        lines, urgent = chief.diff(marks[2], chief.card_marks([stop]), {}, {})
        assert urgent and any("the person's call" in line for line in lines)
    # A second STOP (no mark while the review ran) is told, and so is a stop
    # on an old card that only now joins the frame.
    again = chief.card_marks([card(needs_you=False, review_verdict="stop")])
    for before in (again, {}):
        lines, urgent = chief.diff(before, chief.card_marks(stops[:1]), {}, {})
        assert urgent and [x for x in lines if "STOP" in x] == lines
    # Nothing moved, nothing said.
    assert chief.diff(marks[4], marks[4], {}, {}) == ([], False)


@pytest.mark.parametrize("note,words", [
    (merges.REVIEW_LIMIT_STOPPED_NOTE, "Merge stopped on a usage limit"),
    (merges.REVIEW_UNJUDGED_NOTE,
     "Merge stopped on a review with no verdict"),
    (merges.REVIEW_SLOW_LINE_NOTE,
     "Merge stopped on a slow test line, nothing wrong with the change"),
])
def test_an_unjudged_stop_names_its_reason_once(note, words):
    card = dict(_card("a", "done", title="Waveform"),
                merge_unjudged=merges.unjudged_cause(note),
                merge_state="blocked",
                merge_stop_mark="merge_stop:blocked:1")
    before = chief.card_marks([_card("a", "done", title="Waveform")])
    after = chief.card_marks([card])
    lines, urgent = chief.diff(before, after, {}, {})
    assert urgent and len(lines) == 1 and words in lines[0]
    assert chief.diff(after, chief.card_marks([card]), {}, {}) == ([], False)


def test_an_unjudged_cause_survives_the_pressable_latch():
    card = dict(_card("a", "done"), merge_state="blocked",
                merge_unjudged="usage limit")
    marks = chief.card_marks([card])
    held = {"a": marks["a"][:9] + (True,) + marks["a"][10:]}
    latched = chief.latch_pressable(held, marks)
    assert latched["a"][9] is True and latched["a"][10] == "usage limit"
    assert chief.diff(latched, chief.latch_pressable(latched, marks),
                      {}, {}) == ([], False)


def test_a_blocked_merge_with_another_note_is_not_called_unjudged():
    card = dict(_card("a", "done"), merge_state="blocked")
    lines, _ = chief.diff(chief.card_marks([_card("a", "done")]),
                          chief.card_marks([card]), {}, {})
    assert any("Merge stopped on blocked" in line for line in lines)


@pytest.mark.asyncio
async def test_a_stop_from_while_he_was_away_is_told_once(daemon, monkeypatch):
    d, _store = daemon
    pushed: list = []
    ok = [True]

    async def deliver(sid, text):
        pushed.extend(x for x in text.split("\n") if "\u26d4" in x)
        return ok[0]

    monkeypatch.setattr(d, "_chief_deliver", deliver)
    monkeypatch.setattr(d, "_mission_session_ids", lambda: set())
    bob = {"sid": ""}
    monkeypatch.setattr(d, "_chief_session_id", lambda: bob["sid"])
    stopped = dict(_card("a", "done"), merge_state="conflict",
                   merge_stop_mark="merge_stop:conflict:1", needs_you=False)
    d._board_state = {"cards": [stopped]}
    d._agents_snapshot_cache = {"waiting": []}
    clock = [1000.0]

    async def passes(sid):
        bob["sid"] = sid
        for _ in range(3):
            clock[0] += chief.DIGEST_SECONDS + 1
            await d._chief_pass(clock[0])

    ok[0] = False                                   # not delivered
    await passes("bob")
    assert pushed and d._chief_state().get("stops_told", {}) == {}
    ok[0] = True
    await passes("bob")
    assert d._chief_state()["stops_told"] == {"a": "merge_stop:conflict:1"}
    pushed.clear()
    await passes("bob-2")                           # a new session
    await d._chief_saves_done()
    d._chief_state()["stops_told"] = {}
    d._chief_load_lines()
    await passes("bob-3")
    assert pushed == []
    # He closes and the card stands in the person's list: told again.
    d._board_state = {"cards": [dict(stopped, needs_you=True)]}
    await passes("")
    await passes("bob-4")
    assert len(pushed) == 1 and "Merge stopped on a conflict" in pushed[0]
    # The stop leaves the card: forgotten.
    d._board_state = {"cards": [_card("a", "done")]}
    d._chief_forget_stops()
    assert d._chief_state()["stops_told"] == {}


@pytest.mark.asyncio
async def test_the_briefing_pushes_only_into_his_session(daemon, monkeypatch):
    d, _store = daemon
    pushed: list = []

    async def push(sid, text, meta=None):
        pushed.append((sid, text, meta))
        return True

    monkeypatch.setattr(d, "push_channel_event", push)
    monkeypatch.setattr(d, "_mission_session_ids", lambda: set())
    bob = {"sid": ""}
    monkeypatch.setattr(d, "_chief_session_id", lambda: bob["sid"])
    d._board_state = {"cards": [_card("a", "backlog")]}
    d._agents_snapshot_cache = {"waiting": []}
    # Not alive: nothing gathered, nothing pushed.
    await d._chief_pass(1000.0)
    d._board_state = {"cards": [_card("a", "done")]}
    await d._chief_pass(1010.0)
    assert pushed == []
    # He appears: the first look is a baseline only.
    bob["sid"] = "bob"
    await d._chief_pass(1020.0)
    assert pushed == []
    # A session waits on the person: pushed on the pass that sees it.
    d._agents_snapshot_cache = {"waiting": [
        {"session_id": "s1", "name": "fixer", "project": "p"}]}
    await d._chief_pass(1030.0)
    assert len(pushed) == 1
    sid, text, meta = pushed[0]
    assert sid == "bob" and meta == {"kind": "fleet"}
    assert text.startswith(chief.BRIEFING_HEAD) and "NEEDS YOU" in text
    sent = 1030.0
    # Nothing new: nothing more.
    await d._chief_pass(sent + 10)
    assert len(pushed) == 1
    # A finished card waits for company, at most ten minutes.
    d._board_state = {"cards": [_card("a", "done"), _card("b", "backlog")]}
    d._chief_state()["cards"] = chief.card_marks(d._board_state["cards"])
    d._board_state = {"cards": [_card("a", "done"), _card("b", "done")]}
    await d._chief_pass(sent + 20)
    assert len(pushed) == 1
    await d._chief_pass(sent + 20 + chief.NEWS_SECONDS)
    assert len(pushed) == 2 and "Done: " in pushed[1][1]


@pytest.mark.asyncio
async def test_the_briefing_is_typed_when_his_tab_has_no_channel(daemon, monkeypatch):
    """The Chief Agent's tab is never started with the channel flag: the briefing goes
    into his hosted terminal instead, and a refused line stays gathered."""
    d, _store = daemon
    typed: list = []
    answer = {"reply": (False, "a permission prompt is open")}

    async def no_channel(sid, text, meta=None):
        return False

    async def hosted(sid, text):
        typed.append((sid, text))
        return answer["reply"]

    monkeypatch.setattr(d, "push_channel_event", no_channel)
    monkeypatch.setattr(d, "_reply_to_hosted_terminal", hosted)
    monkeypatch.setattr(d, "_mission_session_ids", lambda: set())
    monkeypatch.setattr(d, "_chief_session_id", lambda: "bob")
    d._board_state = {"cards": [_card("a", "backlog")]}
    d._agents_snapshot_cache = {"waiting": []}
    await d._chief_pass(1000.0)
    d._agents_snapshot_cache = {"waiting": [
        {"session_id": "s1", "name": "fixer", "project": "p"}]}
    await d._chief_pass(1060.0)
    assert len(typed) == 1 and d._chief_state()["lines"]
    answer["reply"] = (True, "")
    await d._chief_pass(1070.0)
    assert len(typed) == 2 and typed[1][0] == "bob"
    assert "NEEDS YOU" in typed[1][1] and d._chief_state()["lines"] == []


@pytest.mark.asyncio
async def test_a_delegates_answer_travels_back(daemon, monkeypatch):
    d, _store = daemon
    state = d._chief_state()
    state["delegations"]["lead-1"] = {"target": "mission", "at": 100.0,
                                      "seen_working": False, "before": ""}
    d._agents_snapshot_cache = {"running": [{"session_id": "lead-1"}]}
    assert d._chief_answers(state, 110.0) == []
    d._agents_snapshot_cache = {"sleeping": [
        {"session_id": "lead-1", "last_text": "All tests pass."}]}
    lines = d._chief_answers(state, 140.0)
    assert lines == ["\u21a9 Lead Agents answered: All tests pass."]
    assert state["delegations"] == {}


@pytest.mark.asyncio
async def test_words_before_a_permission_prompt_are_not_the_answer(
        daemon, monkeypatch):
    d, _store = daemon
    state = d._chief_state()
    state["delegations"]["lead-1"] = {"target": "mission", "at": 100.0,
                                      "seen_working": True, "before": ""}
    stopped = {"lead-1": object()}
    monkeypatch.setattr(d, "_prompts_by_session", lambda: stopped)
    d._agents_snapshot_cache = {"waiting": [
        {"session_id": "lead-1", "last_text": "Now I will run the tests."}]}
    assert d._chief_answers(state, 110.0) == []
    assert "lead-1" in state["delegations"]
    stopped.clear()
    d._agents_snapshot_cache = {"sleeping": [
        {"session_id": "lead-1", "last_text": "All tests pass."}]}
    assert d._chief_answers(state, 140.0) == [
        "\u21a9 Lead Agents answered: All tests pass."]


# --- the doors, the face, the words ----------------------------------------


@pytest.mark.asyncio
async def test_chief_open_reads_no_field_and_the_bot_never_opens_him():
    class _Daemon:
        open_mission_tab = AsyncMock(return_value=(True, "abcd"))
    server = ApiServer(_Daemon())
    assert "chief_open" in ApiServer.MISSION_ACTIONS
    status, _c, _b = await server._mission("chief_open", None)
    assert status == 200
    _Daemon.open_mission_tab.assert_awaited_once_with(chief=True)
    assert "chief_open" in ApiServer.LAN_ACTIONS
    assert "chief_open" in ApiServer.REMOTE_ACTIONS
    assert "chief_open" in ApiServer.BOT_NEVER_ACTIONS


def test_his_face_is_his_alone():
    assert identity.CHIEF_FACE not in identity.NAMES
    assert identity.CHIEF_FACE.lower() not in identity.ART_ONLY
    assert cast.character_for(identity.CHIEF_FACE, "x") == "chief"
    for tree in ("assets/brand", "panel/Sources/BobPanel/Resources/brand",
                 "ios/BobPhone/Resources/brand"):
        assert (REPO / tree / "chief-agent.png").is_file(), tree
    for swift in ("panel/Sources/BobPanel/Cast.swift", "ios/BobPhone/Cast.swift"):
        text = (REPO / swift).read_text()
        assert 'if nick == "chief" { return nick }' in text
    # The file's name: the Mac's in `Cast`, the phone's in the rule its three
    # targets share.
    for swift in ("panel/Sources/BobPanel/Cast.swift", "ios/Shared/FaceFile.swift"):
        assert "chief-agent.png" in (REPO / swift).read_text(), swift


def test_the_three_verbs_are_on_the_channel_and_measured():
    verbs = ("dark_army_start_card", "dark_army_delegate", "dark_army_review_merge")
    names = [t["name"] for t in channel_server.tools_for_host(channel_server.HOST_CLAUDE)]
    assert all(v in names for v in verbs)
    codex = [t["name"] for t in channel_server.tools_for_host(channel_server.HOST_CODEX)]
    assert not any(v in codex for v in verbs)
    for event in ("chief_card_started", "chief_card_reviewed",
                  "chief_card_done",
                  "chief_delegated", "chief_briefing_sent"):
        assert analytics.DIARY_EVENTS[event] == event
    catalogue = (REPO / "analytics" / "events.md").read_text()
    for event in ("chief_card_started", "chief_card_reviewed", "chief_delegated",
                  "chief_card_done", "chief_briefing_sent", "chief_opened"):
        assert f"`{event}`" in catalogue


def test_the_brief_says_he_never_writes_code():
    brief = (REPO / "docs" / "chief-agent-brief.md").read_text()
    assert "never write code" in brief
    assert len(brief.encode()) < 32768
    assert "dark_army_delegate" in brief and "dark_army_start_card" in brief
    assert "dark_army_review_merge" in brief


def test_the_briefing_says_whether_a_card_has_a_plan():
    """20 Dec 2026: the Chief Agent pressed Start on an unplanned Prep card and asked
    the person what to do; the briefing now tells him first."""
    bare = {**_card("a", "prep", title="Quote fix"), "plan_path": ""}
    lines, _ = chief.diff({}, chief.card_marks([bare]), {}, {})
    assert lines == [f"\uff0b New card in Prep: Quote fix (p){chief.NO_PLAN_WORDS}"]
    for card in ({**bare, "plan_path": "plans/x.md"}, {**bare, "kind": "scout"},
                 {**bare, "column_name": "backlog"}):
        lines, _ = chief.diff({}, chief.card_marks([card]), {}, {})
        assert chief.NO_PLAN_WORDS not in lines[0]
    planned = {**bare, "plan_path": "plans/x.md"}
    lines, urgent = chief.diff(chief.card_marks([bare]),
                               chief.card_marks([planned]), {}, {})
    assert lines == [f"{chief.PLAN_ATTACHED_PREFIX}Quote fix (p)"] and not urgent
    # Unchanged, or a mark from before the field existed: nothing said.
    assert chief.diff(chief.card_marks([planned]),
                      chief.card_marks([planned]), {}, {}) == ([], False)
    old = {"a": chief.card_marks([bare])["a"][:8]}
    assert chief.diff(old, chief.card_marks([planned]), {}, {}) == ([], False)
