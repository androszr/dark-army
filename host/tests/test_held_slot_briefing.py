"""A card run that holds a run place while doing nothing reaches the Chief
Agent's briefing once per stretch, and Dark Army starts, types, moves, closes
and frees nothing because of it (`docs/chief-agent.md`, *Held run places*;
21 Dec 2026, card dd4530f4, Cipher, 26 minutes, 8 cards queued behind 2
places)."""

from __future__ import annotations

import time
from unittest.mock import MagicMock

import pytest

from dark_army_daemon import background_watch, board_queue, chief
from tests.test_mission_control import (  # noqa: F401 — fixtures
    checkout, daemon)

CARD_ID = "dd4530f400b34153aedbf9534e5360b4"


def _card(sid="card-s", **kw):
    card = {"id": CARD_ID, "title": "Right column: show the Chief's team",
            "column_name": "in_progress", "project": "dark-army",
            "session_id": sid, "link_state": "live", "work_active": True,
            "run_active": True, "parallel_limit": 2, "queue_state": "",
            "plan_path": "plans/x.md"}
    card.update(kw)
    return card


def _queued(n):
    return [{"id": f"q{i}", "title": f"Queued {i}", "column_name": "backlog",
             "project": "dark-army", "queue_state": "queued",
             "plan_path": "plans/y.md"} for i in range(n)]


# --- pure line ---------------------------------------------------------------


def _detail(**kw):
    base = {"title": "Right column: show the Chief's team",
            "project": "dark-army", "card_id": CARD_ID, "who": "Cipher",
            "reason": "idle", "queued": 8, "limit": 2, "lead": ""}
    base.update(kw)
    return base


def test_held_slot_line_is_empty_without_a_due_card():
    assert chief.held_slot_line([], {}) == ""


def test_held_slot_line_names_the_card_the_agent_and_the_queue():
    line = chief.held_slot_line([("k", "x", 26.4)], {"k": _detail()})
    assert line.startswith("\u23cf Run places held with no work")
    for word in ("Right column: show the Chief's team", "(dark-army)", CARD_ID,
                 "Cipher idle 26 min", "8 cards wait for dark-army's 2 places",
                 "never on your own", "Done", "Close", "Send back"):
        assert word in line
    assert "session" not in line.lower().replace("session's", "")


def test_held_slot_line_stalled_coordinated_and_no_queue():
    line = chief.held_slot_line(
        [("k", "x", 64.0)],
        {"k": _detail(reason="stalled", lead="Bravo", queued=0)})
    assert "Cipher silent 64 min mid-turn" in line
    assert "(Bravo looks after it)" in line
    assert "cards wait" not in line and "card waits" not in line
    assert "Done, Close its terminal or Send" in line
    asked = chief.held_slot_line(
        [("k", "x", 40.0)], {"k": _detail(reason="question", queued=0)})
    assert "Cipher's question has waited 40 min and needs an answer" in asked
    assert "Answer it, or bring it to the person" in asked
    assert "Send back" not in asked and "Done" not in asked


def test_held_slot_line_caps_at_three_cards_and_its_length():
    big = "t" * 200
    due = [(f"k{i}", "x", 30.0 + i) for i in range(5)]
    details = {f"k{i}": _detail(title=big, card_id="c" * 32) for i in range(5)}
    line = chief.held_slot_line(due, details)
    assert "and 2 more" in line
    assert len(line) <= 700


def test_the_stall_threshold_is_the_park_ceiling():
    assert chief.HELD_STALL_SECONDS == background_watch.PARK_MAX_SECONDS
    assert chief.HELD_STALL_MINUTES == 90
    assert chief.HELD_SLOT_SECONDS == 600


# --- through the Chief Agent's pass --------------------------------------------


def _wire(d, monkeypatch, cards, category="sleeping", row=None):
    monkeypatch.setattr(d, "_chief_session_id", lambda: "bob")
    monkeypatch.setattr(d, "_is_chief_session", lambda sid: sid == "bob")
    monkeypatch.setattr(d, "_mission_session_ids", lambda: {"lead-c"})
    monkeypatch.setattr(d, "_delegate_pool", lambda target: [])
    monkeypatch.setattr(d, "_log_event", lambda kind, **kw: None)
    cats = {"card-s": category}
    monkeypatch.setattr(d, "_reconciled_categories", lambda: cats)
    monkeypatch.setattr(d._identities, "peek", lambda sid: "Cipher")
    events: list = []
    monkeypatch.setattr(d, "track_event",
                        lambda e, p=None, **kw: events.append((e, p)))
    pushed: list = []

    async def push(sid, text, meta=None):
        pushed.append(text)
        return True

    monkeypatch.setattr(d, "push_channel_event", push)
    forbidden = {}
    for name in ("reply_to_session", "_delegate_queue", "dispatch_card",
                 "update_card", "reset_card", "close_session_terminal",
                 "_forget_session"):
        forbidden[name] = MagicMock()
        monkeypatch.setattr(d, name, forbidden[name], raising=False)
    d._session_states["card-s"] = {"state": "idle", "subagents": set(),
                                   "last_event_monotonic": time.monotonic()}
    if row:
        d._session_states["card-s"].update(row)
    d._board_state = {"cards": cards}
    d._agents_snapshot_cache = {"waiting": []}
    return cats, events, pushed, forbidden


def _age(d, secs, sid="card-s"):
    d._session_states[sid]["last_event_monotonic"] = time.monotonic() - secs


async def _at(d, t, quiet):
    _age(d, quiet)
    await d._chief_pass(t)


def _held_lines(pushed):
    return [ln for t in pushed for ln in t.splitlines()
            if ln.startswith("\u23cf")]


@pytest.mark.asyncio
async def test_names_held_card_after_ten_minutes(daemon, monkeypatch):
    d, _ = daemon
    _, events, pushed, _ = _wire(d, monkeypatch, [_card()] + _queued(8))
    await _at(d, 1000.0, 0)
    await _at(d, 1030.0, 0)
    await _at(d, 1330.0, 300)
    assert pushed == []
    await _at(d, 1700.0, 670)
    lines = _held_lines(pushed)
    assert len(lines) == 1
    assert CARD_ID in lines[0] and "Cipher idle" in lines[0]
    assert "8 cards wait" in lines[0]
    assert events == [("run_slot_held_noted", {
        "reason": "idle", "minutes": 10, "queued": 8, "coordinated": False})]

    # An open question is named as one, with its wait and none of its words.
    d._pending_questions["card-s"] = {"id": "q1", "text": "Postgres?"}
    d._session_states["card-s"]["ask_at"] = time.time() - 2400
    reason, waited = d._held_slot_reason(_card(), "bob")
    assert reason == "question" and 2399 <= waited <= 2460
    line = chief.held_slot_line(
        [("k", "x", waited / 60)], {"k": _detail(reason=reason)})
    assert "question has waited 40 min" in line and "Postgres" not in line


@pytest.mark.asyncio
async def test_once_per_stall(daemon, monkeypatch):
    d, _ = daemon
    _, events, pushed, _ = _wire(d, monkeypatch, [_card()])
    await _at(d, 1000.0, 0)
    await _at(d, 1030.0, 0)
    await _at(d, 1700.0, 670)
    await _at(d, 2400.0, 1370)
    await _at(d, 3100.0, 2070)
    assert len(_held_lines(pushed)) == 1
    assert len(events) == 1


@pytest.mark.asyncio
async def test_rearms_on_work(daemon, monkeypatch):
    d, _ = daemon
    cats, _, pushed, _ = _wire(d, monkeypatch, [_card()])
    await _at(d, 1000.0, 0)
    await _at(d, 1030.0, 0)
    await _at(d, 1700.0, 670)
    assert len(_held_lines(pushed)) == 1
    cats["card-s"] = "running"
    await _at(d, 1730.0, 0)
    cats["card-s"] = "sleeping"
    await _at(d, 1760.0, 0)
    await _at(d, 2100.0, 340)
    assert len(_held_lines(pushed)) == 1
    await _at(d, 2400.0, 640)
    assert len(_held_lines(pushed)) == 2


@pytest.mark.asyncio
async def test_rearms_on_a_new_run_of_the_same_card(daemon, monkeypatch):
    d, _ = daemon
    cats, _, pushed, _ = _wire(d, monkeypatch, [_card()])
    await _at(d, 1000.0, 0)
    await _at(d, 1030.0, 0)
    await _at(d, 1700.0, 670)
    assert len(_held_lines(pushed)) == 1
    d._session_states["card-s2"] = dict(d._session_states["card-s"])
    cats["card-s2"] = "sleeping"
    d._board_state = {"cards": [_card(sid="card-s2")]}
    _age(d, 0, "card-s2")
    await d._chief_pass(1730.0)
    assert len(_held_lines(pushed)) == 1
    _age(d, 650, "card-s2")
    await d._chief_pass(2400.0)
    assert len(_held_lines(pushed)) == 2


@pytest.mark.parametrize("what", [
    "waiting", "parked", "not_active", "backlog", "done", "bob", "lead",
    "no_row", "no_session", "answer_waits", "answer_kept"])
@pytest.mark.asyncio
async def test_what_is_not_named(daemon, monkeypatch, what):
    d, _ = daemon
    card = _card()
    category = "sleeping"
    row = None
    if what == "waiting":
        category = "waiting"
    elif what == "parked":
        row = {"turn_parked_at": time.monotonic()}
    elif what == "not_active":
        card["work_active"] = False
    elif what == "backlog":
        card["column_name"] = "backlog"
    elif what == "done":
        card["column_name"] = "done"
    elif what == "bob":
        card["session_id"] = "bob"
    elif what == "lead":
        card["session_id"] = "lead-c"
    elif what == "no_session":
        card["session_id"] = ""
    elif what == "answer_waits":
        card.update(decision_answer="a", decision_delivery="not_sent",
                    link_state="live", decision_session_id=card["session_id"],
                    answer_unsent=True)
    elif what == "answer_kept":
        card.update(decision_answer="a", decision_delivery="held",
                    link_state="live", decision_session_id=card["session_id"])
    _, events, pushed, _ = _wire(d, monkeypatch, [card], category, row)
    if what == "no_row":
        d._session_states.pop("card-s")
    await _at(d, 1000.0, 0) if what != "no_row" else await d._chief_pass(1000.0)
    for t, q in ((1030.0, 0), (1700.0, 4000), (2400.0, 5000)):
        if what == "no_row":
            await d._chief_pass(t)
        else:
            await _at(d, t, q)
    assert _held_lines(pushed) == [] and events == []


@pytest.mark.asyncio
async def test_stalled_is_named_only_past_the_park_ceiling(daemon, monkeypatch):
    d, _ = daemon
    cats, events, pushed, _ = _wire(
        d, monkeypatch, [_card()], category="running",
        row={"state": "working"})
    base = 1_800_000_000.0                  # a wall clock, as in production
    await _at(d, base, 0)
    await _at(d, base + 30, 89 * 60)
    await _at(d, base + 700, 89 * 60)
    assert pushed == []
    await _at(d, base + 1400, 91 * 60)
    lines = _held_lines(pushed)
    assert len(lines) == 1 and "silent" in lines[0] and "mid-turn" in lines[0]
    assert events[0][1]["reason"] == "stalled"
    await _at(d, base + 2100, 102 * 60)
    assert len(_held_lines(pushed)) == 1


@pytest.mark.asyncio
async def test_a_working_row_with_helpers_or_a_park_is_not_stalled(
        daemon, monkeypatch):
    d, _ = daemon
    _, _, pushed, _ = _wire(
        d, monkeypatch, [_card()], category="running",
        row={"state": "working", "subagents": {"kid"}})
    for t in (1000.0, 1030.0, 1700.0):
        await _at(d, t, 4000)
    d._session_states["card-s"].update(subagents=set(), async_park_at=1.0)
    await _at(d, 2400.0, 4000)
    assert pushed == []


@pytest.mark.asyncio
async def test_no_chief_gathers_nothing(daemon, monkeypatch):
    d, _ = daemon
    _, events, pushed, _ = _wire(d, monkeypatch, [_card()])
    monkeypatch.setattr(d, "_chief_session_id", lambda: "")
    await _at(d, 1000.0, 0)
    await _at(d, 1700.0, 700)
    assert pushed == [] and events == []
    assert d._chief_state()["held_slots"] == {}


@pytest.mark.asyncio
async def test_a_coordinating_lead_is_named_in_the_line(daemon, monkeypatch):
    d, _ = daemon
    _, events, pushed, _ = _wire(d, monkeypatch, [_card()])
    d._chief_state()["coordinating"] = {
        CARD_ID: {"tab": "t2", "label": "Bravo", "at": 1.0}}
    monkeypatch.setattr(d, "_delegate_pool", lambda target: [
        {"tab": "t2", "session_id": "lead-c", "label": "Bravo"}]
        if target == "mission" else [])
    await _at(d, 1000.0, 0)
    await _at(d, 1030.0, 0)
    await _at(d, 1700.0, 670)
    assert "Bravo looks after it" in _held_lines(pushed)[0]
    assert events[0][1]["coordinated"] is True


@pytest.mark.asyncio
async def test_held_types_nothing(daemon, monkeypatch):
    d, _ = daemon
    cards = [_card()] + _queued(2)
    _, _, pushed, forbidden = _wire(d, monkeypatch, cards)
    before = [dict(c) for c in cards]
    await _at(d, 1000.0, 0)
    await _at(d, 1030.0, 0)
    await _at(d, 1700.0, 670)
    assert _held_lines(pushed)
    for name, mock in forbidden.items():
        assert not mock.called, name
    assert d._board_state["cards"] == before


# --- the mechanism the line exists for ---------------------------------------


@pytest.mark.parametrize("hosted", [True, False])
def test_root_cause_pin(daemon, monkeypatch, hosted):
    d, _ = daemon
    d._session_staleness_timeout = 300.0
    d._session_states["card-s"] = {
        "state": "idle", "last_event": time.time(), "subagents": set(),
        "last_event_monotonic": time.monotonic() - 3600}
    monkeypatch.setattr(d, "_hosted_and_running", lambda sid: hosted)
    d._evict_stale_sessions()
    card = _card()
    active = d._claiming_session_ids()
    assert ("card-s" in d._session_states) is hosted
    assert ("card-s" in active) is hosted
    assert board_queue.holds(card, active) is hosted


@pytest.mark.asyncio
async def test_a_held_place_goes_out_whole_right_after_a_briefing(
        daemon, monkeypatch):
    d, _ = daemon
    _, _, pushed, _ = _wire(d, monkeypatch, [_card()] + _queued(8))
    await _at(d, 1000.0, 0)
    await _at(d, 1030.0, 0)
    d._chief_note("\u26a0 something else")
    await _at(d, 1620.0, 300)          # the spell began at 1030
    assert len(pushed) == 1 and not _held_lines(pushed)
    await _at(d, 1630.0, 610)          # ten seconds after that briefing
    assert len(pushed) == 2
    lines = _held_lines(pushed[1:])
    assert len(lines) == 1 and not lines[0].endswith("\u2026")
    assert CARD_ID in lines[0] and "8 cards wait" in lines[0]
    assert d._chief_state()["lines"] == []
