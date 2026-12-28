"""The Chief Agent's briefing always fits the typed line, and a delegate's
answer reaches him on the pass that sees it (21 Dec 2026: 111 `−` lines made
every briefing too long to type, and a Lead Agents report never arrived)."""

from __future__ import annotations

import asyncio

import pytest

from dark_army_daemon import chief
from dark_army_daemon.daemon import TERMINAL_MAX_INPUT_CHARS
from tests.test_chief_agent import _card
from tests.test_mission_control import (  # noqa: F401 — fixtures
    _close_all, _enrol, _real_spawn, checkout, daemon)

REPORT = ("I removed 111 of the 112 cards. "
          + "One was refused because it is queued to start. " * 12
          + "\n\nQuestion for the Chief Agent: What should happen to it?\n"
          "1. Leave it (recommended) \u2014 let it run.\n"
          "2. The person unqueues it \u2014 then I remove it.\n"
          "3. Re-score it \u2014 so it no longer counts.")


def test_the_briefing_never_exceeds_the_typed_line():
    assert chief.BRIEFING_CHARS <= TERMINAL_MAX_INPUT_CHARS
    removed = [f"\u2212 Removed: card number {i} with a longish title"
               for i in range(111)]
    lines = removed + [
        chief.answer_line("mission", REPORT, "main"),
        chief.ask_line("mission", REPORT, "main")]
    text = chief.render(lines)
    assert len(text) <= chief.BRIEFING_CHARS
    body = text.split("\n")[1:]
    # The question and the answer lead, whatever order they were gathered in.
    assert body[0].startswith("\u2753") and body[1].startswith("\u21a9")
    assert "What should happen to it?" in body[0]
    assert body[-1].startswith("\u2026 and ") and body[-1].endswith(" more")
    # The long answer goes whole with the short head.
    assert chief.SHORT_ABOUT in text


@pytest.mark.parametrize("rules", [True, False])
def test_both_heads_open_with_the_number_of_decisions(rules):
    line = chief.waiting_line([{"ready": "merge"}, {}])
    text = chief.render(["\u2713 Done: x"], rules=rules, waiting=line)
    head = text.split("\n")[0]
    assert f'Open your update with this line, word for word: "{line}"' in head
    assert len(text.split("\n")) == 2


def test_the_number_leaves_room_for_a_question_beside_the_full_rules():
    line = chief.waiting_line(
        [{"ready": r} for r in ("merge", "design", "plan", "")] * 30)
    lines = [chief.answer_line("mission", "word " * 2000, "main"),
             chief.ask_line("mission", REPORT, "main")]
    text = chief.render(lines, waiting=line)
    assert len(text) <= chief.BRIEFING_CHARS
    assert any(ln.startswith("\u2753") for ln in text.split("\n")[1:])


def test_a_short_briefing_is_unchanged_but_ordered_needs_you_first():
    text = chief.render(["\u2713 Done: x", "\u23f3 NEEDS YOU: fixer"])
    assert text.split("\n")[1:] == ["\u23f3 NEEDS YOU: fixer", "\u2713 Done: x"]
    assert "more" not in text.split("\n")[-1]


@pytest.mark.asyncio
async def test_a_delegates_answer_is_typed_on_the_pass_that_sees_it(
        daemon, monkeypatch):
    d, _store = daemon
    typed: list = []

    async def no_channel(sid, text, meta=None):
        return False

    async def hosted(sid, text):
        typed.append(text)
        return (len(text) <= TERMINAL_MAX_INPUT_CHARS,
                "That is too long for one line of terminal input.")

    monkeypatch.setattr(d, "push_channel_event", no_channel)
    monkeypatch.setattr(d, "_reply_to_hosted_terminal", hosted)
    monkeypatch.setattr(d, "_mission_session_ids", lambda: set())
    monkeypatch.setattr(d, "_chief_session_id", lambda: "bob")
    many = [_card(f"c{i}", "backlog") for i in range(111)]
    d._board_state = {"cards": many}
    d._agents_snapshot_cache = {"waiting": []}
    await d._chief_pass(1000.0)                       # baseline
    d._board_state = {"cards": []}                    # 111 removals
    state = d._chief_state()
    state["delegations"]["lead-1"] = {"target": "mission", "at": 1000.0,
                                      "seen_working": True, "before": ""}
    d._agents_snapshot_cache = {"waiting": [], "sleeping": [
        {"session_id": "lead-1", "last_text": REPORT, "name": "Lead"}]}
    monkeypatch.setattr(d, "_chief_row", lambda sid: (
        {"session_id": sid, "last_text": REPORT}, "sleeping"))
    # Seconds after the last briefing, not a minute: sent at once, and fits.
    state["sent_at"] = 1005.0
    await d._chief_pass(1010.0)
    assert len(typed) == 1 and len(typed[0]) <= chief.BRIEFING_CHARS
    assert "What should happen to it?" in typed[0]
    head = typed[0].split("\n")[0]
    assert chief.waiting_line(d.chief_queue_awake()) in head
    assert state["lines"] == []


@pytest.mark.asyncio
async def test_a_snapshot_wakes_the_briefer_on_every_event(
        daemon, monkeypatch):
    d, _store = daemon
    passes: list = []

    async def one_pass(now):
        passes.append(now)

    monkeypatch.setattr(d, "_chief_pass", one_pass)
    monkeypatch.setattr(chief, "WAKE_SETTLE_SECONDS", 0)
    task = asyncio.create_task(d._chief_briefer())
    try:
        for _ in range(20):
            await asyncio.sleep(0)
        assert len(passes) == 1
        await asyncio.sleep(0.05)
        assert len(passes) == 1                       # nothing happened: no look
        d._chief_nudge()                              # an event: one look
        await asyncio.sleep(0.05)
        assert len(passes) == 2
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
