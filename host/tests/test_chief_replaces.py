"""A hand-off the Chief Agent marks as replacing his earlier ones reaches a
working Lead at its next step (`docs/chief-agent.md`, *dark_army_delegate*).

22 Dec 2026: a changed decision waited behind five older hand-offs, each let
in as the Lead's turn ended, and was read thirty minutes late."""

from __future__ import annotations

import asyncio
import time
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import channel_server, chief, daemon as daemon_mod
from tests.test_chief_agent import _pool
from tests.test_mission_control import checkout, daemon  # noqa: F401 — fixtures


def _fast(monkeypatch):
    real_sleep = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda s: real_sleep(0))


async def _until(cond, tries: int = 20000):
    for _ in range(tries):
        if cond():
            return
        await asyncio.sleep(0)
    raise AssertionError("condition never held")


async def _spin(n: int = 40):
    for _ in range(n):
        await asyncio.sleep(0)


def _lead(d, monkeypatch, cat="running"):
    """One Lead tab, `l1`, with its reply lane and analytics recorded."""
    cats = {"l1": cat}
    _pool(d, monkeypatch, {"main": "l1"}, cats)
    monkeypatch.setattr(d, "_reconciled_categories", lambda: dict(cats))
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    events: list = []
    monkeypatch.setattr(d, "track_event",
                        lambda e, p=None, **kw: events.append((e, p)))
    monkeypatch.setattr(d, "_log_event", lambda kind, **kw: None)
    _fast(monkeypatch)
    return cats, reply, events


async def _stop(d):
    tasks = list(d._chief_state().get("queue_tasks", {}).values())
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    await d._chief_saves_done()


async def _hand(d, words, **kw):
    return await d.chief_delegate("bob", "mission", words, tab="main", **kw)


@pytest.mark.asyncio
async def test_a_replacing_hand_off_reaches_a_working_lead_past_five_older(
        daemon, monkeypatch):
    d, _ = daemon
    cats, reply, events = _lead(d, monkeypatch)
    for n in range(5):
        assert (await _hand(d, f"older repair {n}"))[0]
    ok, detail = await _hand(d, "stop, revert instead", replaces=True)
    assert ok, detail
    for n in range(5):
        assert f"older repair {n}" in detail
    assert "next step" in detail
    await _until(lambda: reply.await_count == 1)
    sid, text = reply.await_args.args
    assert sid == "l1" and "stop, revert instead" in text
    assert chief.REPLACES_LINE in text
    assert chief._DELEGATION_HEAD_RE.match(text)
    await _spin()
    assert reply.await_count == 1
    assert d._chief_state()["delegations"]["l1"]["midturn"] is True
    replaced = [p for e, p in events if e == "chief_handoff_replaced"]
    assert replaced == [{"withdrawn": 5, "how": "mid_turn", "seconds": 0}]
    await _stop(d)


@pytest.mark.asyncio
async def test_answers_milestones_and_untied_work_survive(daemon, monkeypatch):
    d, _ = daemon
    _lead(d, monkeypatch)
    monkeypatch.setattr(d, "_delegate_queued", AsyncMock())
    d._delegate_queue("bob", "mission", "main", "a hand-off", "tab main")
    d._delegate_queue("bob", "mission", "main", "the person's answer",
                      "tab main", kind="answer")
    d._delegate_queue("bob", "mission", "main", "a milestone", "tab main",
                      kind="milestone", card="c1")
    d._delegate_queue("bob", "mission", "main", "untied work", "tab main",
                      tied=False)
    ok, detail = await _hand(d, "new", replaces=True)
    assert ok, detail
    line = d._chief_state()["queued"]["main"]
    assert [e["kind"] for e in line] == ["handoff", "answer", "milestone",
                                         "handoff"]
    assert line[0]["now"] is True and line[0]["withdrawn"] == 1
    assert line[-1]["text"] == "untied work"
    await _stop(d)


@pytest.mark.asyncio
async def test_replacing_without_a_tab_is_refused(daemon, monkeypatch):
    d, _ = daemon
    _, reply, _ = _lead(d, monkeypatch)
    monkeypatch.setattr(d, "_delegate_queued", AsyncMock())
    d._delegate_queue("bob", "mission", "main", "old", "tab main")
    ok, detail = await d.chief_delegate("bob", "mission", "new",
                                        replaces=True)
    assert not ok and "name the Lead whose hand-offs this replaces" in detail
    assert len(d._chief_state()["queued"]["main"]) == 1
    assert not reply.await_count
    await _stop(d)


@pytest.mark.asyncio
async def test_too_long_withdraws_nothing(daemon, monkeypatch):
    d, _ = daemon
    _lead(d, monkeypatch)
    monkeypatch.setattr(d, "_delegate_queued", AsyncMock())
    d._delegate_queue("bob", "mission", "main", "old", "tab main")
    room = chief.message_room("mission", replaces=True)
    assert room == chief.message_room("mission") - len(chief.REPLACES_LINE)
    ok, detail = await _hand(d, "x" * (room + 1), replaces=True)
    assert not ok and str(room) in detail
    assert len(d._chief_state()["queued"]["main"]) == 1
    assert len(chief.replacing_text("mission", "x" * room)) \
        <= chief.DELIVERY_CHARS
    await _stop(d)


@pytest.mark.asyncio
async def test_a_permission_prompt_holds_it_and_it_goes_first_after(
        daemon, monkeypatch):
    d, _ = daemon
    _, reply, _ = _lead(d, monkeypatch)
    prompts = {"l1": {"request_id": "p"}}
    monkeypatch.setattr(d, "_prompts_by_session", lambda: dict(prompts))
    d._delegate_queue("bob", "mission", "main", "milestone", "tab main",
                      kind="milestone")
    assert (await _hand(d, "new decision", replaces=True))[0]
    await _spin()
    assert not reply.await_count
    prompts.clear()
    await _until(lambda: reply.await_count == 1)
    assert "new decision" in reply.await_args.args[1]
    await _stop(d)


@pytest.mark.asyncio
async def test_an_open_question_holds_it(daemon, monkeypatch):
    d, _ = daemon
    _, reply, _ = _lead(d, monkeypatch)
    d._pending_questions["l1"] = {"id": "q"}
    assert (await _hand(d, "new decision", replaces=True))[0]
    await _spin()
    assert not reply.await_count
    d._pending_questions.clear()
    await _until(lambda: reply.await_count == 1)
    await _stop(d)


@pytest.mark.asyncio
async def test_a_question_that_refuses_the_typing_is_tried_again(
        daemon, monkeypatch):
    d, _ = daemon
    _, reply, _ = _lead(d, monkeypatch)
    reply.side_effect = [(False, daemon_mod.TERMINAL_QUESTION_REFUSAL),
                         (False, daemon_mod.TERMINAL_PROMPT_REFUSAL),
                         (True, "")]
    assert (await _hand(d, "new decision", replaces=True))[0]
    await _until(lambda: reply.await_count == 3)
    await _spin()
    assert reply.await_count == 3
    assert "l1" in d._chief_state()["delegations"]
    assert not d._chief_state()["lines"]
    await _stop(d)


@pytest.mark.asyncio
async def test_typed_but_not_sent_is_never_typed_twice(daemon, monkeypatch):
    d, _ = daemon
    _, reply, _ = _lead(d, monkeypatch)
    reply.return_value = (False, daemon_mod.TERMINAL_TYPED_NOT_SENT_REFUSAL)
    assert (await _hand(d, "new decision", replaces=True))[0]
    await _until(lambda: d._chief_state()["lines"])
    await _spin()
    assert reply.await_count == 1
    assert d._chief_state()["lines"][0].startswith("\u26a0")
    await _stop(d)


@pytest.mark.asyncio
async def test_a_cleared_chat_hands_it_back(daemon, monkeypatch):
    d, _ = daemon
    _, reply, events = _lead(d, monkeypatch)
    prompts = {"l1": {"request_id": "p"}, "l2": {"request_id": "p"}}
    monkeypatch.setattr(d, "_prompts_by_session", lambda: dict(prompts))
    assert (await _hand(d, "new decision", replaces=True))[0]
    monkeypatch.setattr(d, "_delegate_pool", lambda target: [
        {"tab": "main", "session_id": "l2", "label": "tab main"}])
    await _until(lambda: d._chief_state()["lines"])
    assert "new decision" in d._chief_state()["lines"][0]
    assert not reply.await_count
    assert [p["how"] for e, p in events
            if e == "chief_handoff_replaced"] == ["returned"]
    await _stop(d)


@pytest.mark.asyncio
async def test_a_free_lead_gets_it_at_once(daemon, monkeypatch):
    d, _ = daemon
    _, reply, events = _lead(d, monkeypatch, cat="sleeping")
    ok, detail = await _hand(d, "new decision", replaces=True)
    assert ok, detail
    assert reply.await_count == 1
    assert chief.REPLACES_LINE in reply.await_args.args[1]
    assert not d._chief_state().get("queued", {}).get("main")
    assert [p["how"] for e, p in events
            if e == "chief_handoff_replaced"] == ["idle"]
    await _stop(d)


@pytest.mark.asyncio
async def test_the_old_turns_report_is_not_the_new_answer(daemon, monkeypatch):
    d, _ = daemon
    cats, _, _ = _lead(d, monkeypatch)
    assert (await _hand(d, "new decision", replaces=True))[0]
    state = d._chief_state()
    await _until(lambda: "l1" in state["delegations"])

    def row(bucket, words):
        d._agents_snapshot_cache = {bucket: [
            {"session_id": "l1", "name": "Lead", "last_text": words}]}
        cats["l1"] = bucket

    row("sleeping", "the old turn's report")
    assert d._chief_answers(state, 1000.0 + time.time()) == []
    base = time.time()
    state["delegations"]["l1"]["at"] = base
    row("running", "the old turn's report")
    assert d._chief_answers(state, base + 5) == []
    row("sleeping", "reverted, as you asked")
    assert d._chief_answers(state, base + 10) == []
    assert d._chief_wait_seconds(base + 10) is not None
    lines = d._chief_answers(state, base + 10 + chief.ANSWER_SETTLE_SECONDS)
    assert len(lines) == 1 and "reverted, as you asked" in lines[0]
    await _stop(d)


@pytest.mark.asyncio
async def test_a_coordinated_cards_quote_names_the_change(daemon, monkeypatch):
    d, _ = daemon
    _lead(d, monkeypatch)
    state = d._chief_state()
    state["coordinating"]["c1"] = {
        "tab": "main", "label": "tab main", "at": time.time(),
        "brief": chief.delegation_text("mission", "push straight to main")}
    state["coordinating"]["c2"] = {"tab": "t9", "brief": "other"}
    assert (await _hand(d, "open a branch instead", replaces=True))[0]
    brief = state["coordinating"]["c1"]["brief"]
    assert brief.startswith("Replaced at ")
    assert "open a branch instead" in brief
    assert "Before: push straight to main" in brief
    assert len(brief) <= chief.COORDINATION_BRIEF_CHARS
    assert state["coordinating"]["c2"]["brief"] == "other"
    await _stop(d)


def test_the_file_keeps_the_new_keys_and_an_old_file_reads(tmp_path):
    path = tmp_path / "lines.json"
    chief.save_lines(path, {"queued": {"main": [
        {"text": "t", "at": 1.0, "conv": "c", "target": "mission",
         "label": "l", "tied": True, "kind": "answer", "card": "c1",
         "now": True, "withdrawn": 2}]}})
    entry = chief.load_lines(path)["queued"]["main"][0]
    assert (entry["kind"], entry["card"], entry["now"], entry["withdrawn"]) \
        == ("answer", "c1", True, 2)
    path.write_text('{"v":1,"queued":{"main":[{"text":"do it"},'
                    '{"text":"From Dark Army, for the card you coordinate"}]}}')
    got = chief.load_lines(path)
    old, mile = got["queued"]["main"]
    assert old["kind"] == "handoff" and old["now"] is False
    assert old["card"] == "" and mile["kind"] == "milestone"
    assert got["coordinating"] == {}


def test_the_excerpt_drops_the_replacing_line():
    text = chief.replacing_text("mission", "revert it")
    assert chief.held_excerpt(text) == "revert it"


@pytest.mark.asyncio
async def test_the_tool_passes_replaces_through(daemon, monkeypatch):
    d, _ = daemon
    got = AsyncMock(return_value=(True, "ok"))
    monkeypatch.setattr(d, "chief_delegate", got)
    monkeypatch.setattr(d, "_board_request_session_fresh",
                        AsyncMock(return_value="bob"))
    monkeypatch.setattr(d, "_channel_proved", lambda msg: True)
    for sent, want in ((True, True), ("yes", False), (None, False)):
        await d._handle_chief_delegate_request(
            {"port": 1, "target": "mission", "message": "m", "tab": "main",
             "replaces": sent})
        assert got.await_args.kwargs["replaces"] is want
    assert channel_server.DELEGATE_TOOL["inputSchema"]["properties"][
        "replaces"]["type"] == "boolean"
    server = channel_server.ChannelServer.__new__(channel_server.ChannelServer)
    sent: list = []
    server.port, server.secret = 1, "s"
    server.call_daemon = lambda msg: sent.append(msg) or {"ok": True}
    server._call_delegate({"target": "mission", "message": "m",
                           "tab": "main", "replaces": True,
                           "cards": []})
    assert sent[0]["replaces"] is True


@pytest.mark.asyncio
async def test_a_waiting_milestone_quotes_the_change(daemon, monkeypatch):
    d, _ = daemon
    _lead(d, monkeypatch)
    monkeypatch.setattr(d, "_delegate_queued", AsyncMock())
    old = chief.delegation_text("mission", "push straight to main")
    d._chief_state()["coordinating"]["c1"] = {
        "tab": "main", "label": "tab main", "at": time.time(), "brief": old}
    d._delegate_queue("bob", "mission", "main",
                      chief.coordination_text("finished", "T" * 90, "c1",
                                              brief=old),
                      "tab main", kind="milestone", card="c1")
    assert (await _hand(d, "open a branch " + "x" * 900, replaces=True))[0]
    milestone = d._chief_state()["queued"]["main"][1]["text"]
    assert milestone.startswith("From Dark Army, for the card")
    assert "Replaced at " in milestone and "open a branch" in milestone
    assert milestone.index("Replaced at ") < milestone.index("push straight")
    assert len(milestone) <= chief.DELIVERY_CHARS
    await _stop(d)


@pytest.mark.asyncio
async def test_a_hand_off_waiting_on_its_clear_is_swapped_not_delivered(
        daemon, monkeypatch):
    d, _ = daemon
    cats, reply, events = _lead(d, monkeypatch, cat="sleeping")
    sid = ["l1"]
    monkeypatch.setattr(d, "_delegate_pool", lambda target: [
        {"tab": "main", "session_id": sid[0], "label": "tab main"}])
    d._delegate_later("bob", "mission", "main", "l1",
                      chief.delegation_text("mission", "overruled order"),
                      fresh=False)
    ok, detail = await _hand(d, "new decision", replaces=True)
    assert ok, detail
    assert "overruled order" in detail
    cats["l2"] = "sleeping"
    sid[0] = "l2"
    await _until(lambda: reply.await_count == 1)
    await _spin()
    assert reply.await_count == 1
    assert "new decision" in reply.await_args.args[1]
    assert "overruled order" not in reply.await_args.args[1]
    assert [p["how"] for e, p in events
            if e == "chief_handoff_replaced"] == ["idle"]
    await _stop(d)


@pytest.mark.asyncio
async def test_a_clear_that_fails_reroutes_only_the_new_order(
        daemon, monkeypatch):
    d, _ = daemon
    _lead(d, monkeypatch, cat="sleeping")
    monkeypatch.setattr(chief, "CLEAR_CONFIRM_SECONDS", -1)
    failed = AsyncMock()
    monkeypatch.setattr(d, "_delegate_clear_failed", failed)
    d._delegate_later("bob", "mission", "main", "l1",
                      chief.delegation_text("mission", "overruled order"),
                      fresh=False)
    assert (await _hand(d, "new decision", replaces=True))[0]
    await _until(lambda: failed.await_count)
    await _spin()
    assert failed.await_count == 1
    assert "new decision" in failed.await_args.args[4]
    await _stop(d)


@pytest.mark.asyncio
async def test_a_delivery_that_is_rerouting_is_never_cancelled(
        daemon, monkeypatch):
    d, _ = daemon
    _lead(d, monkeypatch, cat="sleeping")
    monkeypatch.setattr(chief, "CLEAR_CONFIRM_SECONDS", -1)
    started, release, finished = [], asyncio.Event(), []

    async def rerouting(*a, **kw):
        started.append(a)
        await release.wait()
        finished.append(True)

    monkeypatch.setattr(d, "_delegate_clear_failed", rerouting)
    d._delegate_later("bob", "mission", "main", "l1",
                      chief.delegation_text("mission", "overruled order"),
                      fresh=False)
    task = d._chief_state()["pending"]["main"]
    await _until(lambda: started)
    ok, detail = await _hand(d, "new decision", replaces=True)
    assert ok, detail
    assert "Being typed or re-routed right now" in detail
    assert "overruled order" in detail
    assert "Taken back" not in detail
    assert d._chief_state()["pending"]["main"] is task
    release.set()
    await task
    assert finished == [True]
    await _stop(d)


@pytest.mark.asyncio
async def test_a_rerouted_replacing_hand_off_claims_to_replace_nothing(
        daemon, monkeypatch):
    d, _ = daemon
    _, reply, _ = _lead(d, monkeypatch, cat="sleeping")
    monkeypatch.setattr(d, "_delegate_pool", lambda target: [
        {"tab": "main", "session_id": "l1", "label": "tab main"},
        {"tab": "t2", "session_id": "l2", "label": "tab t2"}])
    monkeypatch.setattr(d, "_reconciled_categories",
                        lambda: {"l1": "sleeping", "l2": "sleeping"})
    d._agents_snapshot_cache = {"sleeping": [
        {"session_id": s, "name": "Lead Agents - Ready", "last_text": ""}
        for s in ("l1", "l2")]}
    outcome = await d._delegate_reroute(
        "bob", "mission", chief.replacing_text("mission", "revert it"),
        exclude_tab="main")
    assert outcome == "rerouted"
    sid, text = reply.await_args.args
    assert sid == "l2"
    assert text == chief.delegation_text("mission", "revert it")
    await _stop(d)


@pytest.mark.asyncio
async def test_a_move_that_fails_goes_back_behind_the_change(
        daemon, monkeypatch):
    """An untied item on its way to another Lead when the changed decision
    arrives must not return to the head of the line in front of it."""
    d, _ = daemon
    line = [{"text": "old", "tied": False}]
    monkeypatch.setattr(d, "_delegate_pool", lambda target: [
        {"tab": "main", "session_id": "l1", "label": "Alpha"},
        {"tab": "t2", "session_id": "l2", "label": "Bravo"}])
    monkeypatch.setattr(d, "_delegate_pick", lambda pool, room=False: pool[0])
    monkeypatch.setattr(d, "_chief_save_lines", lambda: None)

    async def refused(*args, **kw):
        line.insert(0, {"text": "new", "now": True})
        return False, "busy"

    monkeypatch.setattr(d, "_delegate_hand_free", refused)
    assert not await d._delegate_rebalance("bob", "mission", "main", line, "")
    assert [e["text"] for e in line] == ["new", "old"]
