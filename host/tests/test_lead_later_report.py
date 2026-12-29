"""A Lead's second report on a hand-off, sent after its helpers finish, reaches
the Chief Agent like the first (`docs/chief-agent.md`, `_chief_follow_up`)."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import chief
from tests.test_chief_agent import _pool
from tests.test_mission_control import checkout, daemon  # noqa: F401 — fixtures

PARKED = "Planning in the background."
LATER = "Ready to attach: plans/x.md \u2192 abcd1234"
ASK = (LATER + "\n\nQuestion for the Chief Agent: Push this?\n"
       "1. Push now \u2014 ships it\n2) Hold - wait for CI")


def _words(d, words, bucket="sleeping", helpers=0):
    d._agents_snapshot_cache = {bucket: [
        {"session_id": "l1", "last_text": words, "name": "x",
         "subagents": helpers}]}


def _lead(d, monkeypatch, *, handed=True):
    """One Lead Agents tab, its hand-off answered by a parked first report."""
    _pool(d, monkeypatch, {"main": "l1"}, {"l1": "running"})
    monkeypatch.setattr(d, "_notify_board", lambda: None)
    events: list = []
    monkeypatch.setattr(d, "track_event",
                        lambda e, p=None, **kw: events.append((e, p)))
    d._session_states["l1"] = {"state": "working", "turn_parked_at": 3.0}
    d.__dict__.setdefault("_prompt_submits", {})["l1"] = 1
    state = d._chief_state()
    first = []
    if handed:
        state["delegations"]["l1"] = {
            "target": "mission", "at": 100.0, "seen_working": False,
            "before": "", "label": "Alpha", "submits": 0}
        _words(d, PARKED, "running")
        first = d._chief_answers(state, 110.0)
        assert first == ["\u21a9 " + chief.answer_line(
            "mission", PARKED, "Alpha")[2:]]
    return state, events, first


def _later(d, state, words, now=200.0, **kw):
    _words(d, words)
    return d._chief_asks(state, now=now, **kw)


def test_later_report_is_carried(daemon, monkeypatch):
    d, _ = daemon
    state, _events, _first = _lead(d, monkeypatch)
    lines = _later(d, state, LATER)
    assert len(lines) == 1
    assert lines[0].startswith("\u21a9") and "Ready to attach" in lines[0]
    # Only a command runs behind a parked turn: nothing waits.
    assert chief.wake_class(_first[0]) == "soon"
    assert chief.wake_class(lines[0]) == "soon"
    # A helper is still out: the note waits, the real answer does not, and
    # what comes after it does.
    state["follow_ups"].clear()
    state["delegations"]["l1"] = {
        "target": "mission", "at": 300.0, "seen_working": False,
        "before": "", "label": "Alpha", "submits": 0}
    d._session_states["l1"] = {"state": "working", "turn_parked_at": 301.0}
    _words(d, "My helper is working on it.", "running", helpers=1)
    note = d._chief_answers(state, 310.0)
    assert [chief.wake_class(x) for x in note] == ["news"]
    d._session_states["l1"] = {"state": "idle"}
    real = _later(d, state, "Here is the answer.", now=320.0)
    assert [chief.wake_class(x) for x in real] == ["soon"]
    after = _later(d, state, "Also tidied up.", now=330.0)
    assert [chief.wake_class(x) for x in after] == ["news"]


def test_later_report_once(daemon, monkeypatch):
    d, _ = daemon
    state, _events, _first = _lead(d, monkeypatch)
    # The same pass never repeats the first report.
    assert d._chief_answers(state, 111.0) == []
    assert d._chief_asks(state, now=111.0) == []
    assert len(_later(d, state, LATER)) == 1
    assert d._chief_asks(state, now=201.0) == []
    # The first report's words again, after another text: not sent twice.
    assert _later(d, state, PARKED, now=202.0) == []


def test_later_report_with_question(daemon, monkeypatch):
    d, _ = daemon
    state, events, _first = _lead(d, monkeypatch)
    lines = _later(d, state, ASK)
    assert [line[0] for line in lines] == ["\u21a9", "\u2753"]
    assert [a["session_id"] for a in state["open_asks"]] == ["l1"]
    assert ("chief_ask_carried", {"via": "follow_up"}) in events


def test_typed_prompt_ends_window(daemon, monkeypatch):
    d, _ = daemon
    state, events, _first = _lead(d, monkeypatch)
    d._prompt_submits["l1"] += 1
    assert _later(d, state, LATER) == []
    lines = _later(d, state, ASK, now=201.0)
    assert [line[0] for line in lines] == ["\u2753"]
    assert ("chief_ask_carried", {"via": "direct"}) in events


def test_no_handoff_no_report(daemon, monkeypatch):
    d, _ = daemon
    state, _events, _first = _lead(d, monkeypatch, handed=False)
    assert _later(d, state, LATER) == []


@pytest.mark.asyncio
async def test_new_delegation_ends_window(daemon, monkeypatch):
    d, _ = daemon
    state, _events, _first = _lead(d, monkeypatch)
    monkeypatch.setattr(d, "reply_to_session",
                        AsyncMock(return_value=(True, "")))
    ok, detail = await d._delegate_send(
        "bob", "l1", "mission", "look at X", "Alpha", kind="handoff")
    assert ok, detail
    assert "l1" not in state["follow_ups"]


def test_ttl_ends_window(daemon, monkeypatch):
    d, _ = daemon
    state, _events, _first = _lead(d, monkeypatch)
    late = 110.0 + chief.DELEGATION_TTL_SECONDS + 1
    assert _later(d, state, LATER, now=late) == []
    assert state["follow_ups"] == {}


def test_cap_ends_window(daemon, monkeypatch):
    d, _ = daemon
    state, _events, _first = _lead(d, monkeypatch)
    for n in range(chief.MAX_LATER_REPORTS):
        assert len(_later(d, state, f"Report {n}.", now=200.0 + n)) == 1
    assert _later(d, state, "One too many.", now=300.0) == []


def test_row_gone_ends_window(daemon, monkeypatch):
    d, _ = daemon
    state, _events, _first = _lead(d, monkeypatch)
    # Evicted, then resumed under the same id: the typed count starts over, so
    # the person's first prompt would match the old window's.
    window = dict(state["follow_ups"]["l1"])
    d._forget_session("l1")
    d._prompt_submits["l1"] = 1
    assert _later(d, state, LATER) == []
    state["follow_ups"]["l1"] = window
    d._agents_snapshot_cache = {"sleeping": []}
    assert d._chief_follow_up(state, "l1", 200.0) is None
    assert state["follow_ups"] == {}


def test_baseline_carries_no_report(daemon, monkeypatch):
    d, _ = daemon
    state, _events, _first = _lead(d, monkeypatch)
    assert _later(d, state, LATER, baseline=True) == []


def test_counts(daemon, monkeypatch):
    d, _ = daemon
    state, events, _first = _lead(d, monkeypatch)
    _later(d, state, LATER)
    assert ("chief_report_carried", {"turn": "first", "waits": False}) in events
    assert ("chief_report_carried", {"turn": "later", "waits": False}) in events


def test_open_prompt_is_not_a_report(daemon, monkeypatch):
    d, _ = daemon
    state, _events, _first = _lead(d, monkeypatch)
    stopped = {"l1": object()}
    monkeypatch.setattr(d, "_prompts_by_session", lambda: stopped)
    assert _later(d, state, LATER) == []
    stopped.clear()
    assert len(_later(d, state, LATER, now=201.0)) == 1
    # A failed command is not the end of the turn: no line, the hand-off
    # stays open, and the same words once it has ended are the whole answer.
    state["follow_ups"].clear()
    state["delegations"]["l1"] = {
        "target": "mission", "at": 300.0, "seen_working": False,
        "before": "", "label": "Alpha", "submits": 0}
    d._session_states["l1"] = {"state": "confused", "tool_snag": True}
    half = "I'm checking once more."
    _words(d, half)
    assert d._chief_answers(state, 310.0) == []
    assert d._chief_asks(state, now=310.0) == []
    assert "l1" in state["delegations"]
    d._session_states["l1"] = {"state": "idle"}
    assert len(d._chief_answers(state, 320.0)) == 1
    assert d._chief_answers(state, 321.0) == []
    assert d._chief_asks(state, now=321.0) == []
