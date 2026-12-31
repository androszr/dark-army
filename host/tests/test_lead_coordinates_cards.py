"""A Lead Agents tab coordinates the card it was handed, end to end, and
answers its agents' questions itself (`docs/chief-agent.md`, *The Lead
Agents tab coordinates the card it was handed*; the person's word, 21 Dec
2026)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import (agent_wakes, board_queue, channel_server, chief,
                              daemon_handoff_verbs as hv, merges)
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


def _routine(question="Which colour?", **kw):
    """The fields of a card whose parked question is marked routine."""
    kw.setdefault("session_id", "s-card")
    return _card(column="in_progress", decision_question=question,
                 decision_session_id=kw["session_id"],
                 decision_mark=board_queue.routine_stamp(question), **kw)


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
async def test_a_coordinated_cards_routine_question_goes_to_its_lead(
        daemon, monkeypatch):
    d, _ = daemon
    events, pushed, queued = _lead(d, monkeypatch, [
        _card(column="in_progress", session_id="s-card")])
    await d._chief_pass(1000.0)                      # baseline
    d._chief_coordinate("lead-main", "c1")
    d._board_state = {"cards": [_routine()]}
    d._agents_snapshot_cache = _waiting("s-card")
    await d._chief_pass(1010.0)
    assert len(queued) == 1
    tab, text = queued[0]
    assert tab == "main"
    assert "card c1" in text and 'action "answer"' in text
    assert "marked it routine" in text
    assert chief.ASK_MARKER in text
    assert "plan, start, review and merge" in text
    lines = d._chief_state()["lines"]
    assert not any("NEEDS YOU" in line for line in lines)
    assert any(line.startswith("\u21e2") for line in lines)
    assert ("lead_coordination_routed", {"kind": "decision"}) in events
    await d._chief_pass(1020.0)
    assert len(queued) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("parked", ["", "Which colour?"])
async def test_an_unmarked_question_never_goes_to_the_lead(
        daemon, monkeypatch, parked):
    """A dialog or a plain stop (`""`), and a question parked with no mark."""
    d, _ = daemon
    _, pushed, queued = _lead(d, monkeypatch, [
        _card(column="in_progress", session_id="s-card")])
    await d._chief_pass(1000.0)
    d._chief_coordinate("lead-main", "c1")
    d._board_state = {"cards": [_card(
        column="in_progress", session_id="s-card", decision_question=parked,
        decision_session_id="s-card")]}
    d._agents_snapshot_cache = _waiting("s-card")
    await d._chief_pass(1010.0)
    assert queued == []
    said = d._chief_state()["lines"] + [p[1] for p in pushed]
    assert not any(line.startswith("\u21e2") for line in said)
    assert any("NEEDS YOU" in line for line in said)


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
    # A stop on the test limits alone: told once, then once more on the yes,
    # and the next review's own commits are no new stop.
    for at, told, words, card in (
            (1031.0, 3, "a test limit waits for your yes",
             {"limits_stop": "waiting"}),
            (1032.0, 4, "dark_army_review_merge", {"limits_stop": "approved"}),
            (1033.0, 4, "", {"limits_stop": "approved"}),
            (1034.0, 4, "", {"limits_stop": "changed",
                             "review_merge_running": True})):
        d._board_state = {"cards": [_card(column="done", review_verdict="stop",
                                          **card)]}
        await d._chief_pass(at)
        assert len(queued) == told and words in queued[-1][1], card
    # The yes came before the stop was written down: still told.
    d._chief_review_stopped("c1")
    d._board_state = {"cards": [_card(column="done", review_verdict="stop",
                                      limits_stop="approved")]}
    await d._chief_pass(1035.0)
    assert len(queued) == 5 and "dark_army_review_merge" in queued[4][1]
    # Merged: the coordination ends.
    d._board_state = {"cards": [_card(column="done", merge_state="merged")]}
    await d._chief_pass(1040.0)
    assert d._chief_state()["coordinating"] == {}
    assert not d._coordinates("main")


@pytest.mark.asyncio
async def test_a_limit_only_stop_is_sent_on_once(daemon, monkeypatch,
                                                tmp_path):
    d, _ = daemon
    events, _, queued = _lead(d, monkeypatch, [_card(column="done")])
    await d._chief_pass(1000.0)
    d._chief_coordinate("lead-main", "c1")

    async def stop(at, **kw):
        d._chief_review_stopped("c1")
        d._board_state = {"cards": [_card(
            column="done", review_verdict="stop", **kw)]}
        await d._chief_pass(at)
        return queued[-1][1]

    said = await stop(1010.0, limits_stop="refused")
    assert "Press Review & merge" in said and "take tests out" in said
    assert ("lead_coordination_routed", {"kind": "limits_stopped"}) in events
    # The Lead presses, which rebuilds the record; a restart keeps the count.
    d._chief_coordinate("lead-main", "c1")
    path = tmp_path / "lines.json"
    chief.save_lines(path, d._chief_lines_payload())
    saved = chief.load_lines(path)["coordinating"]
    assert saved["c1"]["limits_sent"] == 1
    d._chief_state()["coordinating"] = saved
    said = await stop(1020.0, limits_stop="refused")
    assert "Do not press" in said and "its own card" in said
    assert "the person's call" in await stop(1030.0)
    assert len(queued) == 3
    red = _card(column="done", merge_state="checks_failed",
                merge_line=merges.TEST_LIMIT_NOTE.format("tests", "", "log"))
    assert merges.limits_only(red)
    assert not merges.limits_only(dict(red, review_verdict="stop"))
    assert not merges.limits_only(dict(
        red, review_verdict="stop", limits_stop="approved"))
    said, urgent = chief.diff(chief.card_marks([_card(column="done")]),
                              chief.card_marks([dict(
                                  red, merge_stop_mark="merge_stop:"
                                  "checks_failed:1")]), {}, {})
    assert not urgent and "no raise" in said[0]
    # A card nobody followed: the press that takes it up is the one resend.
    d._chief_state()["coordinating"] = {}
    d._board_state = {"cards": [_card(
        column="done", review_verdict="stop", limits_stop="refused")]}
    d._chief_coordinate("lead-main", "c1")
    assert "Do not press" in await stop(1040.0, limits_stop="refused")
    d._chief_state()["coordinating"] = {}
    d._board_state = {"cards": [red]}
    held = d._limit_held("c1")
    d._board_state = {"cards": [_card(column="done")]}   # the press cleared it
    d._chief_coordinate("lead-main", "c1", held)
    assert d._chief_state()["coordinating"]["c1"]["limits_sent"] == 1


@pytest.mark.asyncio
async def test_a_parked_question_goes_to_the_lead_as_answer(daemon, monkeypatch):
    d, _ = daemon
    _, _, queued = _lead(d, monkeypatch, [_card(column="in_progress")])
    await d._chief_pass(1000.0)
    d._chief_coordinate("lead-main", "c1")
    d._board_state = {"cards": [_routine()]}
    await d._chief_pass(1010.0)
    assert len(queued) == 1
    assert 'action "answer"' in queued[0][1] and "Which colour?" in queued[0][1]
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
    # The Lead brief says it answers and coordinates.
    flat = " ".join((REPO / "docs" / "mission-control-brief.md").read_text().split())
    assert "**Most questions never go up: you answer them.**" in flat
    assert "## A card you coordinate, end to end" in flat
    assert 'marked routine' in flat
    assert "Only a **critical** question goes to the Chief Agent" in flat
    # The Chief Agent's brief hands a whole run over.
    flat = " ".join((REPO / "docs" / "chief-agent-brief.md").read_text().split())
    assert "hand a card's whole run in **one** delegation" in flat
    assert "a `\u21e2` line is never yours to act on" in flat
    # pick is on the tool, with the person's quote.
    """A Lead chooses only in a routine pop-up, or hands on the person's own
    answer (`test_lead_words.py`)."""
    properties = channel_server.HANDOFF_TOOL["inputSchema"]["properties"]
    assert "pick" in channel_server.HANDOFF_ACTIONS
    assert "pick" in hv.CARD_ACTIONS
    assert {"picks", "persons_word", "question"} <= set(properties)


@pytest.mark.asyncio
async def test_a_deploys_question_goes_once_to_the_lead_that_pressed(
        daemon, monkeypatch):
    d, _ = daemon
    _events, _pushed, queued = _lead(d, monkeypatch, [_card()])
    monkeypatch.setattr(d, "_delegate_tab_handle", lambda tab: "h-lead")
    run = {"id": "aaaa1111", "mode": "deploy", "state": "fixing",
           "root": "/p/bob", "project": "bob", "pressed_by": "person",
           "pressed_tab": "main", "pressed_terminal": "h-lead",
           "told_lead": "", "ledger": [{"id": "ci", "status": "started",
                                        "words": "waiting for an answer: "
                                                 "the timing test"}]}
    d._review_runs.append(run)
    await d._chief_pass(1000.0)                      # baseline
    await d._chief_pass(1010.0)                      # the person pressed
    run.update(pressed_by="lead", pressed_terminal="h-gone")
    await d._chief_pass(1020.0)
    assert queued == []
    run.update(pressed_terminal="h-lead")
    await d._chief_pass(1030.0)
    await d._chief_pass(1040.0)
    assert len(queued) == 1
    tab, text = queued[0]
    assert tab == "main" and text.startswith(chief.DEPLOY_ASK_HEAD)
    assert "The run's own words: \"waiting for an answer: the timing test\"" in text
    assert "the timing test" in text and "deploy_answer" in text
    assert "aaaa1111" in text and "/p/bob" in text
    assert "Repair and push" in text and "Leave it red" in text
    assert chief._clean_entry({"text": text})["kind"] == "milestone"
    assert agent_wakes.cause_of(text) == "milestone"
