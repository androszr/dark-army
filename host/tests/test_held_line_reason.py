"""A hand-off held for more than five minutes is reported to the Chief Agent
with the reason (`docs/chief-agent.md`, *Held lines say why*)."""

from __future__ import annotations

import asyncio
import time
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import background_watch, chief, paths
from tests.test_chief_agent import _pool
from tests.test_mission_control import checkout, daemon  # noqa: F401

T0 = 1_000_000.0


@pytest.fixture
def world(daemon, monkeypatch, tmp_path):
    d, _store = daemon
    monkeypatch.setattr(paths, "CHIEF_LINES_PATH", tmp_path / "chief-lines.json")
    _pool(d, monkeypatch, {"c": "lead-c"}, {"lead-c": "running"})
    events: list = []
    monkeypatch.setattr(d, "track_event",
                        lambda e, p=None, **kw: events.append((e, p)))
    d.events = events
    return d


def _entry(at=T0, text="look at it"):
    return {"kind": "handoff", "card": "", "now": False, "withdrawn": 0,
            "text": chief.delegation_text("mission", text), "at": at,
            "conv": "lead-c", "target": "mission", "label": "Charlie",
            "tied": True}


def _held(d, *entries, why="turn", since=T0):
    state = d._chief_state()
    state.setdefault("queued", {})["c"] = list(entries)
    state.setdefault("holds", {})["c"] = {"why": why, "since": since}
    return state


@pytest.mark.parametrize("flags,why", [
    (dict(clearing=True, gone=True, prompt=True), "clearing"),
    (dict(gone=True, prompt=True), "gone"),
    (dict(prompt=True, question=True), "prompt"),
    (dict(question=True, draft=True), "question"),
    (dict(draft=True, limit=True), "draft"),
    (dict(question=True, limit=True), "question"),
    (dict(limit=True, answer=True), "limit"),
    (dict(answer=True, loop=True), "answer"),
    (dict(loop=True), "loop"),
    (dict(), "turn"),
])
def test_the_first_reason_that_fits_is_named(flags, why):
    assert chief.held_why(**flags) == why


def test_every_reason_has_words():
    for why in ("clearing", "gone", "prompt", "question", "draft", "limit",
                "answer", "loop", "turn"):
        long, short = chief.HELD_WHY_WORDS[why]
        assert long and short
        line = chief.held_line("mission", "Charlie", why, 23, 23, 2, "do x")
        assert line.startswith("⧗ Held 23 min: Lead Agents (Charlie)")
        assert "Oldest: “do x”." in line
        assert ("replaces reaches it now" in line) == (why in ("turn", "loop"))
    loop = chief.held_line("mission", "Charlie", "loop", 23, 23, 2, "x")
    assert ("has not read 2 messages, because its turn has not ended for "
            "23 min (waiting in a shell loop).") in loop


def test_nothing_at_299_seconds_one_line_at_301_and_one_more_later(world):
    d = world
    state = _held(d, _entry(), _entry(T0 + 5))
    assert d._held_lines_pass(state, T0 + 299) == []
    line, = d._held_lines_pass(state, T0 + 301)
    assert "Charlie" in line and "2 messages" in line
    assert d._held_lines_pass(state, T0 + 302) == []
    assert d._held_lines_pass(state, T0 + 301 + 1799) == []
    again, = d._held_lines_pass(state, T0 + 301 + 1801)
    assert again.startswith("⧗")
    assert d._held_lines_pass(state, T0 + 301 + 9000) == []
    assert d.events[0] == ("chief_held_line_noted",
                           {"why": "turn", "minutes": 5, "count": 2})


def test_a_delivery_starts_a_new_spell(world):
    d = world
    state = _held(d, _entry(), _entry(T0 + 100))
    assert d._held_lines_pass(state, T0 + 301)
    state["queued"]["c"].pop(0)                       # the oldest is read
    assert d._held_lines_pass(state, T0 + 302) == []
    assert d._held_lines_pass(state, T0 + 401)        # the next one is due
    state["queued"]["c"].clear()
    assert d._held_lines_pass(state, T0 + 500) == []
    assert not state["held_told"]


def test_the_clock_counts_the_next_line_due(world):
    d = world
    state = _held(d, _entry())
    state["sid"] = "bob"
    assert d._chief_wait_seconds(T0 + 100) == pytest.approx(200, abs=1)
    d._held_lines_pass(state, T0 + 301)
    assert d._chief_wait_seconds(T0 + 401) == pytest.approx(1700, abs=1)


@pytest.mark.asyncio
async def test_since_is_kept_while_the_reason_holds(world, monkeypatch):
    d = world
    d._chief_note_hold("c", "turn")
    first = d._chief_state()["holds"]["c"]["since"]
    d._chief_note_hold("c", "turn")
    assert d._chief_state()["holds"]["c"]["since"] == first
    d._chief_state()["holds"]["c"]["since"] = first - 50
    d._chief_note_hold("c", "question")
    assert d._chief_state()["holds"]["c"]["since"] > first - 50


@pytest.mark.asyncio
async def test_the_reason_is_read_off_the_tab(world, monkeypatch):
    d = world
    state = d._chief_state()
    assert await d._delegate_hold_why("c", "lead-c") == "turn"
    monkeypatch.setattr(background_watch, "open_command", lambda p: (
        "t1", time.time() - 90, "while true; do sleep 30; done"))
    d._session_states["lead-c"] = {"transcript_path": "/x"}
    state.pop("loop_seen", None)
    assert await d._delegate_hold_why("c", "lead-c") == "loop"
    d._questions = {"lead-c": {"id": "q"}}
    assert await d._delegate_hold_why("c", "lead-c") == "question"
    monkeypatch.setattr(d, "_prompts_by_session", lambda: {"lead-c": {}})
    assert await d._delegate_hold_why("c", "lead-c") == "prompt"


@pytest.mark.asyncio
async def test_the_delivery_loop_records_why_and_forgets_it_once_read(
        world, monkeypatch):
    d = world
    cats = {"lead-c": "running"}
    monkeypatch.setattr(d, "_reconciled_categories", lambda: dict(cats))
    monkeypatch.setattr(d, "reply_to_session",
                        AsyncMock(return_value=(True, "")))
    real = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda s: real(0))
    ok, _ = d._delegate_queue("bob", "mission", "c",
                              chief.delegation_text("mission", "x"), "Charlie")
    assert ok
    state = d._chief_state()
    for _ in range(200):
        if state.get("holds", {}).get("c"):
            break
        await asyncio.sleep(0)
    assert state["holds"]["c"]["why"] == "turn"
    cats["lead-c"] = "sleeping"
    for _ in range(400):
        if not state.get("queued", {}).get("c"):
            break
        await asyncio.sleep(0)
    assert "c" not in state.get("holds", {})


def test_the_states_line_and_the_item_say_why_after_five_minutes(world):
    d = world
    now = time.time()
    _held(d, _entry(now - 23 * 60), _entry(now), why="turn", since=now - 23 * 60)
    words = d._delegate_state_words(
        {"tab": "c", "session_id": "lead-c", "label": "Charlie"})
    assert "2 waiting (oldest 23 min, turn not ended)" in words
    detail = d._chief_line_details([("c", "lead-c")])["c"]
    assert detail["items"][0]["why"] == "Held 23 min: turn not ended"


def test_a_young_line_says_no_reason(world):
    d = world
    now = time.time()
    _held(d, _entry(now - 30), why="turn", since=now - 30)
    words = d._delegate_state_words(
        {"tab": "c", "session_id": "lead-c", "label": "Charlie"})
    assert words.endswith("1 waiting")
    assert d._chief_line_details([("c", "lead-c")])["c"]["items"][0]["why"] == ""


@pytest.mark.asyncio
async def test_the_line_reaches_him_in_an_urgent_briefing(world, monkeypatch):
    d = world
    monkeypatch.setattr(d, "_chief_session_id", lambda: "bob")
    monkeypatch.setattr(d, "_chief_resume_lines", lambda bob: None)
    monkeypatch.setattr(d, "_mission_session_ids", lambda: {"lead-c"})
    state = d._chief_state()
    state.update(sid="bob", cards={}, wait={}, sent_at=0.0)
    _held(d, _entry(T0))
    sent = []

    async def deliver(bob, text):
        sent.append(text)
        return True

    monkeypatch.setattr(d, "_chief_deliver", deliver)
    await d._chief_pass(T0 + 400)
    assert sent and "⧗ Held" in sent[0]


def test_the_line_survives_a_full_briefing():
    line = chief.held_line("mission", "Charlie", "loop", 23, 23, 2, "do x")
    others = [f"ordinary change number {i} " + "x" * 90 for i in range(40)]
    assert "⧗ Held 23 min" in chief.render(others + [line])


@pytest.mark.asyncio
async def test_a_loop_and_an_unended_turn_share_one_clock(world):
    d = world
    d._chief_note_hold("c", "turn")
    holds = d._chief_state()["holds"]
    holds["c"]["since"] -= 1200
    since = holds["c"]["since"]
    for why in ("loop", "turn"):
        d._chief_note_hold("c", why)
        assert holds["c"] == {"why": why, "since": since}
    d._chief_note_hold("c", "prompt")
    assert holds["c"]["since"] > since
