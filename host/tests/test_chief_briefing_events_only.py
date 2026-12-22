"""The Chief Agent is briefed only on a real event
(`plans/2026-12-21-chief-briefing-events-only.md`): a Lead's question reaches
him once, a reply once, a Lead's own background check-in never, and the
briefer looks when something happens, not on a clock."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from dark_army_daemon import chief
from tests.test_chief_agent import _pool  # noqa: F401
from tests.test_chief_asks import ASK, _rows, _two_asking
from tests.test_mission_control import (  # noqa: F401 — fixtures
    _close_all, _enrol, _real_spawn, checkout, daemon)

ASK_B = "Question for the Chief Agent: Rebuild now?\n1. Yes\n2. No"


def _dropped(track, kind=None):
    calls = [c for c in track.call_args_list
             if c.args and c.args[0] == "chief_repeat_dropped"]
    if kind is not None:
        calls = [c for c in calls if c.args[1] == {"kind": kind}]
    return calls


def _pushed(d):
    return [c.args[1] for c in d.push_channel_event.await_args_list]


def _marks(d, mark, skip=0):
    """How many lines of the briefings sent start with `mark`."""
    return sum(1 for text in _pushed(d)[skip:] for ln in text.splitlines()
               if ln.lstrip("- ").startswith(mark))


def _spy(d, monkeypatch):
    track = MagicMock()
    monkeypatch.setattr(d, "track_event", track)
    return track


@pytest.mark.asyncio
async def test_the_same_question_after_new_report_text_is_carried_once(
        daemon, monkeypatch):
    d, _store = daemon
    _two_asking(d, monkeypatch)
    track = _spy(d, monkeypatch)
    d._agents_snapshot_cache = _rows(l1="quiet", l2="quiet")
    await d._chief_pass(1000.0)                           # the baseline
    for n in range(3):
        d._agents_snapshot_cache = _rows(l1=f"Tick {n}: all calm. " + ASK,
                                         l2="quiet")
        await d._chief_pass(1010.0 + n * 240)
    assert _marks(d, "\u2753") == 1
    assert d.push_channel_event.await_count == 1
    assert len(_dropped(track, "question")) == 2


@pytest.mark.asyncio
async def test_an_answered_question_is_never_carried_again(daemon, monkeypatch):
    d, _store = daemon
    _two_asking(d, monkeypatch)
    monkeypatch.setattr(d, "reply_to_session", AsyncMock(return_value=(True, "")))
    d._agents_snapshot_cache = _rows(l1="quiet", l2="quiet")
    await d._chief_pass(1000.0)
    d._agents_snapshot_cache = _rows(l1=ASK, l2="quiet")
    await d._chief_pass(1010.0)
    assert _marks(d, "\u2753") == 1
    ok, detail = await d.chief_delegate("bob", "mission", "keep waiting",
                                        tab="main")
    assert ok, detail
    d._agents_snapshot_cache = _rows(l1="Waiting, as asked. " + ASK, l2="quiet")
    await d._chief_pass(1020.0)
    await d._chief_pass(1300.0)
    assert _marks(d, "\u2753", skip=1) == 0
    assert d._chief_state()["open_asks"] == [] or all(
        a["session_id"] != "l1" for a in d._chief_state()["open_asks"])


@pytest.mark.asyncio
async def test_a_reworded_question_still_goes_through(daemon, monkeypatch):
    d, _store = daemon
    _two_asking(d, monkeypatch)
    d._agents_snapshot_cache = _rows(l1="quiet", l2="quiet")
    await d._chief_pass(1000.0)
    d._agents_snapshot_cache = _rows(l1=ASK, l2="quiet")
    await d._chief_pass(1010.0)
    d._agents_snapshot_cache = _rows(l1="Later. " + ASK_B, l2="quiet")
    await d._chief_pass(1300.0)
    sent = "\n".join(_pushed(d))
    assert "Push this?" in sent and "Rebuild now?" in sent


def test_told_questions_survive_a_restart(tmp_path):
    path = tmp_path / "chief-lines.json"
    chief.save_lines(path, {"queued": {}, "delivered": {"l1": "abc"},
                            "told": {"l1": ["abc", "def"], "l2": ["x"]}})
    got = chief.load_lines(path)
    assert got["told"] == {"l1": ["abc", "def"], "l2": ["x"]}
    assert got["delivered"] == {"l1": "abc"}
    path.write_text('{"v": 1, "delivered": {"l1": "abc"}}')
    assert chief.load_lines(path)["told"] == {}
    path.write_text('{"v": 1, "told": ["nope", 3]}')
    assert chief.load_lines(path)["told"] == {}
    path.write_text('{"v": 1, "told": {"l1": "notalist", "l2": [1, "ok"]}}')
    assert chief.load_lines(path)["told"] == {"l2": ["ok"]}
    many = {"l1": [f"d{i}" for i in range(20)]}
    chief.save_lines(path, {"told": many})
    assert chief.load_lines(path)["told"]["l1"] == many["l1"][-chief.MAX_TOLD_PER_TAB:]


def _delegation(d, sid, before="", **extra):
    entry = {"target": "mission", "at": 1000.0, "seen_working": False,
             "before": before, "label": "tab main"}
    entry.update(extra)
    d._chief_state()["delegations"][sid] = entry
    return entry


@pytest.mark.asyncio
async def test_an_identical_answer_is_never_sent_twice(daemon, monkeypatch):
    d, _store = daemon
    _two_asking(d, monkeypatch)
    track = _spy(d, monkeypatch)
    d._agents_snapshot_cache = _rows(l1="quiet", l2="quiet")
    await d._chief_pass(1000.0)
    _delegation(d, "l1", before="quiet")
    d._agents_snapshot_cache = _rows(l1="Built it, tests green.", l2="quiet")
    await d._chief_pass(1010.0)
    _delegation(d, "l1", before="Something else entirely.")
    await d._chief_pass(1300.0)
    assert _marks(d, "\u21a9") == 1
    assert len(_dropped(track, "answer")) == 1
    assert "l1" not in d._chief_state()["delegations"]


def test_seen_working_without_new_words_reports_nothing(daemon, monkeypatch):
    d, _store = daemon
    _two_asking(d, monkeypatch)
    track = _spy(d, monkeypatch)
    state = d._chief_state()
    state["asked"]["l1"] = "Old report."
    _delegation(d, "l1", before="Old report.")
    d._agents_snapshot_cache = {"running": [
        {"session_id": "l1", "last_text": "Old report."}]}
    assert d._chief_answers(state, 1001.0) == []
    assert state["delegations"]["l1"]["seen_working"] is True
    d._agents_snapshot_cache = _rows(l1="Old report.")
    assert d._chief_answers(state, 1002.0) == []
    assert "l1" in state["delegations"]
    assert d._chief_answers(state, 1002.0 + chief.ANSWER_SETTLE_SECONDS + 1) == []
    assert "l1" not in state["delegations"]
    assert len(_dropped(track, "answer")) == 1


@pytest.mark.asyncio
async def test_a_later_tick_turn_does_not_answer_the_chief(daemon, monkeypatch):
    d, _store = daemon
    _two_asking(d, monkeypatch)
    track = _spy(d, monkeypatch)
    monkeypatch.setattr(d, "reply_to_session", AsyncMock(return_value=(True, "")))
    d._prompt_submits["l1"] = 3
    ok, detail = await d.chief_delegate("bob", "mission", "check it", tab="main")
    assert ok, detail
    state = d._chief_state()
    assert state["delegations"]["l1"]["submits"] == 3
    d._prompt_submits["l1"] = 5            # its reply turn, then its own tick
    d._agents_snapshot_cache = _rows(
        l1="Nothing changed since the last tick.", l2="quiet")
    assert d._chief_answers(state, time_now(state)) == []
    assert "l1" not in state["delegations"]
    assert len(_dropped(track, "tick")) == 1


def time_now(state):
    return float(state["delegations"]["l1"]["at"]) + 5


@pytest.mark.asyncio
async def test_the_reply_turn_still_answers(daemon, monkeypatch):
    d, _store = daemon
    _two_asking(d, monkeypatch)
    monkeypatch.setattr(d, "reply_to_session", AsyncMock(return_value=(True, "")))
    d._prompt_submits["l1"] = 3
    ok, _ = await d.chief_delegate("bob", "mission", "check it", tab="main")
    assert ok
    state = d._chief_state()
    d._prompt_submits["l1"] = 4
    d._agents_snapshot_cache = _rows(l1="Checked: two files changed.", l2="quiet")
    lines = d._chief_answers(state, time_now(state))
    assert len(lines) == 1 and lines[0].startswith("\u21a9")


@pytest.mark.asyncio
async def test_a_quiet_machine_sends_nothing(daemon, monkeypatch):
    d, _store = daemon
    monkeypatch.setattr(chief, "TICK_SECONDS", 0.05)
    monkeypatch.setattr(chief, "WAKE_SETTLE_SECONDS", 0)
    passes: list = []
    real = d._chief_pass

    async def counted(now):
        passes.append(now)
        await real(now)

    monkeypatch.setattr(d, "_chief_pass", counted)
    task = asyncio.create_task(d._chief_briefer())
    try:
        await asyncio.sleep(0.4)
        assert len(passes) == 1
        d._chief_wake.set()
        await asyncio.sleep(0.2)
        assert len(passes) == 2
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_a_gathered_line_is_retried_on_a_clock(daemon, monkeypatch):
    d, _store = daemon
    monkeypatch.setattr(chief, "TICK_SECONDS", 0.05)
    monkeypatch.setattr(chief, "WAKE_SETTLE_SECONDS", 0)
    passes: list = []

    async def refused(now):
        passes.append(now)
        state = d._chief_state()
        state["lines"] = ["\u21a9 Lead Agents answered: x"]
        state["sent_at"] = 0.0

    monkeypatch.setattr(d, "_chief_pass", refused)
    task = asyncio.create_task(d._chief_briefer())
    try:
        await asyncio.sleep(0.4)
        assert len(passes) >= 3
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_a_board_publish_wakes_the_briefer(daemon, monkeypatch):
    d, _store = daemon
    nudge = MagicMock()
    monkeypatch.setattr(d, "_chief_nudge", nudge)
    monkeypatch.setattr(d, "_refresh_board_state", lambda: None)
    if d._board is None:
        d._board = object()
    await d._publish_board()
    assert nudge.call_count == 1


@pytest.mark.asyncio
async def test_the_pass_does_not_wake_itself(daemon, monkeypatch):
    d, _store = daemon
    _two_asking(d, monkeypatch)
    d._chief_wake = asyncio.Event()
    d._agents_snapshot_cache = _rows(l1="quiet", l2="quiet")
    await d._chief_pass(1000.0)
    d._agents_snapshot_cache = _rows(l1=ASK, l2="quiet")
    await d._chief_pass(1010.0)             # opens an ask, so _notify_board
    assert d._chief_state()["open_asks"]
    assert not d._chief_wake.is_set()
