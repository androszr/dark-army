"""A Lead Agents tab coordinates the card it was handed, end to end, and
answers its agents' questions itself (`docs/chief-agent.md`, *The Lead
Agents tab coordinates the card it was handed*; the person's word, 21 Dec
2026)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import channel_server, chief, daemon_handoff_verbs as hv
from tests.test_mission_control import (  # noqa: F401 — fixtures
    checkout, daemon)

REPO = Path(__file__).resolve().parents[2]

LEAD = {"tab": "main", "session_id": "lead-main", "label": "main tab"}


def _card(cid="c1", column="backlog", session_id="", **kw):
    return {"id": cid, "title": f"Card {cid}", "column_name": column,
            "project": "p", "session_id": session_id, "plan_path": "plans/x.md",
            "decision_question": "", "decision_answer": "", **kw}


def _lead(d, monkeypatch, cards):
    monkeypatch.setattr(d, "_is_chief_session", lambda sid: sid == "bob")
    monkeypatch.setattr(d, "_chief_session_id", lambda: "bob")
    monkeypatch.setattr(d, "_mission_session_ids", lambda: {"lead-main"})
    monkeypatch.setattr(d, "mission_snapshot", lambda: {
        "session_id": "lead-main", "alive": True, "tabs": []})
    monkeypatch.setattr(d, "_delegate_pool",
                        lambda target: [dict(LEAD)] if target == "mission" else [])
    monkeypatch.setattr(d, "_board", object())
    monkeypatch.setattr(d, "_board_call", AsyncMock(
        side_effect=lambda verb, cid, *a: next(
            (c for c in d._board_state["cards"] if c["id"] == cid), None)))
    monkeypatch.setattr(d, "_log_event", lambda kind, **kw: None)
    events: list = []
    monkeypatch.setattr(d, "track_event",
                        lambda e, p=None, **kw: events.append((e, p)))
    pushed: list = []

    async def push(sid, text, meta=None):
        pushed.append((sid, text))
        return True

    monkeypatch.setattr(d, "push_channel_event", push)
    queued: list = []

    def queue(session_id, target, tab, text, label, **kw):
        queued.append((tab, text))
        return True, "queued"

    monkeypatch.setattr(d, "_delegate_queue", queue)
    d._board_state = {"cards": cards}
    d._agents_snapshot_cache = {"waiting": []}
    d._chief_state()["delegations"]["lead-main"] = {
        "target": "mission", "text": "From the Chief Agent: plan, start, review and "
                                     "merge card c1"}
    return events, pushed, queued


def _waiting(sid, text="Which colour?"):
    return {"waiting": [{"session_id": sid, "name": "card agent",
                         "project": "p", "question": {"text": text}}]}


# --- pick ---------------------------------------------------------------------


@pytest.mark.asyncio
async def test_pick_answers_the_card_sessions_dialog_one_based(daemon, monkeypatch):
    d, _ = daemon
    _lead(d, monkeypatch, [_card(column="in_progress", session_id="s-card")])
    answer = AsyncMock(return_value=(True, "answered"))
    monkeypatch.setattr(d, "answer_questions", answer)
    d._questions["s-card"] = {"id": "q-7", "questions": [
        {"text": "A?", "options": ["x", "y"]},
        {"text": "B?", "options": ["u", "v", "w"], "multi_select": True}]}
    ok, detail, _ = await d.handoff_action(
        "lead-main", "pick", {"card_id": "c1", "picks": [[2], [1, 3]]})
    assert ok, detail
    answer.assert_awaited_with("s-card", "q-7", [[1], [0, 2]])


@pytest.mark.asyncio
async def test_pick_refuses_without_a_dialog_or_with_bad_picks(daemon, monkeypatch):
    d, _ = daemon
    _lead(d, monkeypatch, [_card(column="in_progress", session_id="s-card")])
    answer = AsyncMock(return_value=(True, "answered"))
    monkeypatch.setattr(d, "answer_questions", answer)
    ok, detail, _ = await d.handoff_action(
        "lead-main", "pick", {"card_id": "c1", "picks": [[1]]})
    assert not ok and detail == hv.NO_DIALOG_REFUSAL
    d._questions["s-card"] = {"id": "q", "questions": []}
    for bad in (None, [], "x", [["a"]], [[1]] * 5):
        ok, detail, _ = await d.handoff_action(
            "lead-main", "pick", {"card_id": "c1", "picks": bad})
        assert not ok and detail == hv.PICKS_REFUSAL
    assert answer.await_count == 0


def test_pick_is_on_the_channel_tool():
    assert "pick" in channel_server.HANDOFF_ACTIONS
    assert "pick" in hv.CARD_ACTIONS
    assert "picks" in channel_server.HANDOFF_TOOL["inputSchema"]["properties"]
    assert set(channel_server.HANDOFF_ACTIONS) == set(hv.ACTIONS)


# --- coordination ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_press_on_a_card_makes_the_tab_its_coordinator(daemon, monkeypatch):
    d, _ = daemon
    _lead(d, monkeypatch, [_card(), _card("c2")])
    monkeypatch.setattr(d, "dispatch_card", AsyncMock(return_value=(True, "ok")))
    monkeypatch.setattr(d, "delete_card", AsyncMock(return_value=(True, "ok")))
    assert (await d.handoff_action("lead-main", "start", {"card_id": "c1"}))[0]
    assert (await d.handoff_action("lead-main", "remove", {"card_id": "c2"}))[0]
    coord = d._chief_state()["coordinating"]
    assert set(coord) == {"c1"}
    assert coord["c1"]["tab"] == "main"
    assert "plan, start, review and merge" in coord["c1"]["brief"]
    # A coordinating tab is not free for the Chief Agent's untargeted hand-offs.
    assert d._coordinates("main")


@pytest.mark.asyncio
async def test_a_coordinated_cards_question_goes_to_its_lead_not_to_bob(
        daemon, monkeypatch):
    d, _ = daemon
    events, pushed, queued = _lead(d, monkeypatch, [
        _card(column="in_progress", session_id="s-card"),
        _card("c9", column="in_progress", session_id="s-other")])
    await d._chief_pass(1000.0)                      # baseline
    d._chief_coordinate("lead-main", "c1")
    d._questions["s-card"] = {"id": "q-1", "questions": [
        {"text": "Which colour?", "options": ["Red", "Blue"],
         "details": ["warm", ""]}]}
    d._agents_snapshot_cache = _waiting("s-card")
    await d._chief_pass(1010.0)
    assert len(queued) == 1
    tab, text = queued[0]
    assert tab == "main"
    assert "card c1" in text and 'action "pick"' in text
    assert "1) Red \u2014 warm" in text and "2) Blue" in text
    assert chief.ASK_MARKER in text and "critical" in text
    assert "plan, start, review and merge" in text
    lines = d._chief_state()["lines"]
    assert not any("NEEDS YOU" in line for line in lines)
    assert any(line.startswith("\u21e2") for line in lines)
    assert ("lead_coordination_routed", {"kind": "question"}) in events
    # Seen once: the same dialog is not handed over again.
    await d._chief_pass(1020.0)
    assert len(queued) == 1
    # A card nobody coordinates still reaches the Chief Agent as NEEDS YOU.
    d._agents_snapshot_cache = {"waiting": _waiting("s-card")["waiting"]
                                + _waiting("s-other")["waiting"]}
    await d._chief_pass(1030.0)
    assert len(queued) == 1
    assert any("NEEDS YOU" in line for line in d._chief_state()["lines"]
               + [p[1] for p in pushed])


@pytest.mark.asyncio
async def test_plan_attached_and_finished_go_to_the_lead(daemon, monkeypatch):
    d, _ = daemon
    _, _, queued = _lead(d, monkeypatch, [_card(column="prep", plan_path="")])
    await d._chief_pass(1000.0)
    d._chief_coordinate("lead-main", "c1")
    d._board_state = {"cards": [_card(column="prep")]}
    await d._chief_pass(1010.0)
    assert len(queued) == 1 and 'action "start"' in queued[0][1]
    d._board_state = {"cards": [_card(column="in_progress", session_id="s")]}
    await d._chief_pass(1020.0)
    assert len(queued) == 1
    d._board_state = {"cards": [_card(column="done")]}
    await d._chief_pass(1030.0)
    assert len(queued) == 2 and "dark_army_review_merge" in queued[1][1]
    assert "it needs nobody's word" in queued[1][1]
    # Merged: the coordination ends.
    d._board_state = {"cards": [_card(column="done", merge_state="merged")]}
    await d._chief_pass(1040.0)
    assert d._chief_state()["coordinating"] == {}
    assert not d._coordinates("main")


@pytest.mark.asyncio
async def test_a_parked_question_goes_to_the_lead_as_answer(daemon, monkeypatch):
    d, _ = daemon
    _, _, queued = _lead(d, monkeypatch, [_card(column="in_progress")])
    await d._chief_pass(1000.0)
    d._chief_coordinate("lead-main", "c1")
    d._board_state = {"cards": [_card(column="in_progress",
                                      decision_question="Ship to beta?")]}
    await d._chief_pass(1010.0)
    assert len(queued) == 1
    assert 'action "answer"' in queued[0][1] and "Ship to beta?" in queued[0][1]
    await d._chief_pass(1020.0)
    assert len(queued) == 1


@pytest.mark.asyncio
async def test_a_gone_tab_leaves_the_question_with_bob(daemon, monkeypatch):
    d, _ = daemon
    _, pushed, queued = _lead(d, monkeypatch, [
        _card(column="in_progress", session_id="s-card")])
    await d._chief_pass(1000.0)
    d._chief_coordinate("lead-main", "c1")
    monkeypatch.setattr(d, "_delegate_pool", lambda target: [])
    d._agents_snapshot_cache = _waiting("s-card")
    await d._chief_pass(1010.0)
    assert queued == []
    assert any("NEEDS YOU" in p[1] for p in pushed)


# --- the words ------------------------------------------------------------------


def test_the_lead_brief_says_it_answers_and_coordinates():
    flat = " ".join((REPO / "docs" / "mission-control-brief.md").read_text().split())
    assert "**Most questions never go up: you answer them.**" in flat
    assert "## A card you coordinate, end to end" in flat
    assert '`action: "pick"`' in flat
    assert "Only a **critical** question goes to the Chief Agent" in flat


def test_the_chief_brief_hands_a_whole_run_in_one_delegation():
    flat = " ".join((REPO / "docs" / "chief-agent-brief.md").read_text().split())
    assert "hand a card's whole run in **one** delegation" in flat
    assert "a `\u21e2` line is never yours to act on" in flat


def test_the_contract_names_every_kind():
    doc = (REPO / "docs" / "chief-agent.md").read_text()
    for kind in chief.COORDINATION_KINDS:
        assert f"| `{kind}` |" in doc
    events = (REPO / "analytics" / "events.md").read_text()
    assert "`lead_coordination_routed`" in events
    row, = [line for line in events.splitlines()
            if line.startswith("| `lead_coordination_routed`")]
    for kind in chief.COORDINATION_KINDS:
        assert f"`{kind}`" in row
