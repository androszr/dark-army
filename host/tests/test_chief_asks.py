"""The Chief Agent's waiting questions (`plans/2026-12-20-chief-asks-queue.md`):
the parse, the queue, its settle rules and the wire."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import chief
from dark_army_daemon.api_server import ApiServer
from tests.test_chief_agent import _pool  # noqa: F401
from tests.test_mission_control import (  # noqa: F401 — fixtures
    _close_all, _enrol, _real_spawn, checkout, daemon)

ASK = ("Done. Question for the Chief Agent: Push this?\n"
       "1. Push now \u2014 ships it\n2) Hold - wait for CI\n3. Stand by")


ASK2 = ASK.replace("Push this?", "Push that?")


def test_parse_ask_reads_a_question_and_its_options():
    got = chief.parse_ask(ASK)
    assert got["question"] == "Push this?"
    assert got["options"] == [
        {"label": "Push now", "detail": "ships it"},
        {"label": "Hold", "detail": "wait for CI"},
        {"label": "Stand by", "detail": ""}]


def test_parse_ask_without_options_and_garbage_never_raise():
    got = chief.parse_ask("Question for the Chief Agent: Which folder?")
    assert got == {"question": "Which folder?", "options": []}
    for junk in (None, "", 7, "no marker here", object()):
        assert chief.parse_ask(junk) == {"question": "", "options": []}
    many = "Question for the Chief Agent: q\n" + "\n".join(
        f"{i}. opt{i}" for i in range(1, 9))
    assert len(chief.parse_ask(many)["options"]) == 4


def _two_asking(d, monkeypatch):
    _pool(d, monkeypatch, {"main": "l1", "t2": "l2"},
          {"l1": "sleeping", "l2": "sleeping"})
    monkeypatch.setattr(d, "_mission_session_ids", lambda: set())
    monkeypatch.setattr(d, "_chief_session_id", lambda: "bob")
    monkeypatch.setattr(d, "push_channel_event", AsyncMock(return_value=True))
    d._board_state = {"cards": []}


def _rows(**words):
    return {"sleeping": [{"session_id": sid, "last_text": text,
                          "name": "x"} for sid, text in words.items()]}


@pytest.mark.asyncio
async def test_two_asks_in_one_pass_queue_two_and_the_baseline_none(
        daemon, monkeypatch):
    d, _store = daemon
    _two_asking(d, monkeypatch)
    d._agents_snapshot_cache = _rows(l1=ASK, l2=ASK)
    await d._chief_pass(1000.0)                    # the baseline
    assert d._chief_state()["open_asks"] == []
    # The same question again is not carried: the baseline had it.
    d._agents_snapshot_cache = _rows(l1=ASK + " ", l2=ASK + "  ")
    await d._chief_pass(1005.0)
    assert d._chief_state()["open_asks"] == []
    d._agents_snapshot_cache = _rows(l1=ASK2, l2=ASK2 + "  ")
    await d._chief_pass(1010.0)
    asks = d._chief_state()["open_asks"]
    assert {a["session_id"] for a in asks} == {"l1", "l2"}
    assert asks[0]["question"] == "Push that?" and len(asks[0]["options"]) == 3
    # A second question from the same session is kept beside the first.
    d._agents_snapshot_cache = _rows(
        l1="Question for the Chief Agent: Again?\n1. Yes", l2=ASK + "  ")
    await d._chief_pass(1020.0)
    asks = d._chief_state()["open_asks"]
    assert len(asks) == 3
    assert sorted(a["question"] for a in asks if a["session_id"] == "l1") == [
        "Again?", "Push that?"]


async def _queued(d, monkeypatch):
    _two_asking(d, monkeypatch)
    d._agents_snapshot_cache = _rows(l1="quiet", l2="quiet")
    await d._chief_pass(1000.0)
    _queued.n = getattr(_queued, "n", 0) + 1
    fresh = ASK.replace("Push this?", f"Push this {_queued.n}?")
    d._agents_snapshot_cache = _rows(l1=fresh, l2=fresh + " ")
    await d._chief_pass(1010.0)
    assert len(d._chief_state()["open_asks"]) == 2


@pytest.mark.asyncio
async def test_a_delegation_to_the_asker_keeps_its_entry(daemon, monkeypatch):
    d, _store = daemon
    await _queued(d, monkeypatch)
    monkeypatch.setattr(d, "reply_to_session", AsyncMock(return_value=(True, "")))
    ok, detail = await d.chief_delegate("bob", "mission", "push it", tab="main")
    assert ok, detail
    assert [a["session_id"] for a in d._chief_state()["open_asks"]] == [
        "l1", "l2"]


@pytest.mark.asyncio
async def test_only_dismiss_settles_not_running_vanishing_or_age(
        daemon, monkeypatch):
    d, _store = daemon
    await _queued(d, monkeypatch)
    # l1 is typed to directly and runs again; l2's row is gone.
    d._agents_snapshot_cache = {"running": [{"session_id": "l1"}]}
    await d._chief_pass(1020.0)
    await d._chief_pass(1030.0)
    await d._chief_pass(1030.0 + chief.DELEGATION_TTL_SECONDS + 1)
    assert [a["session_id"] for a in d._chief_state()["open_asks"]] == [
        "l1", "l2"]
    wire = d.chief_asks_snapshot()
    ok, _ = d.chief_ask_dismiss(wire[0]["id"])
    assert ok and len(d._chief_state()["open_asks"]) == 1
    assert d.chief_ask_dismiss("nope")[0] is False


@pytest.mark.asyncio
async def test_his_decisions_stay_while_he_is_absent(daemon, monkeypatch):
    d, _store = daemon
    await _queued(d, monkeypatch)
    ok, _ = d.chief_queue_file("bob", "Decide?", [{"label": "a"}])
    assert ok and len(d._chief_state()["open_asks"]) == 3
    monkeypatch.setattr(d, "_chief_session_id", lambda: "")
    await d._chief_pass(1100.0)
    assert [a["source"] for a in d._chief_state()["open_asks"]] == [
        "delegate", "delegate", "chief"]


@pytest.mark.asyncio
async def test_the_wire_carries_no_session_id(daemon, monkeypatch):
    d, _store = daemon
    await _queued(d, monkeypatch)
    wire = d.mission_snapshot()["chief_asks"]
    assert len(wire) == 2
    assert set(wire[0]) == {
        "id", "who", "question", "about", "options", "at", "lane", "source",
        "group", "group_label", "group_bulk", "expires_at", "card_id",
        "snoozed_until", "questions", "link", "ready"}
    assert wire[0]["about"] == "Done."
    assert "l1" not in json.dumps(wire) and "session" not in json.dumps(wire)


@pytest.mark.asyncio
async def test_the_dismiss_action_is_loopback_only():
    assert "chief_ask_dismiss" in ApiServer.MISSION_ACTIONS
    assert "chief_ask_dismiss" not in ApiServer.LAN_ACTIONS
    assert "chief_ask_dismiss" not in ApiServer.REMOTE_ACTIONS


def test_a_milestone_line_always_fits_the_terminal():
    for kind in chief.COORDINATION_KINDS:
        text = chief.coordination_text(kind, "T" * 200, "abcd1234",
                                       ask="q" * 1000, brief="b" * 1000)
        assert len(text) <= chief.DELIVERY_CHARS, kind
        assert "End with a one-line report" in text, kind
        short = chief.coordination_text(kind, "T", "abcd1234", ask="q",
                                        brief="b" * 40)
        assert short.endswith("\u201c" + "b" * 40 + "\u201d"), kind


@pytest.mark.asyncio
async def test_a_line_noted_while_a_briefing_is_typed_stays_for_the_next(
        daemon, monkeypatch):
    d, _store = daemon
    _two_asking(d, monkeypatch)
    d._agents_snapshot_cache = _rows(l1="", l2="")
    await d._chief_pass(1000.0)                    # the baseline
    sent = []

    async def deliver(_bob, text):
        sent.append(text)
        if len(sent) == 1:
            d._chief_note("late line")
        return True
    monkeypatch.setattr(d, "_chief_deliver", deliver)
    d._chief_note("early line")
    await d._chief_pass(5000.0)
    assert "early line" in sent[0] and "late line" not in sent[0]
    assert d._chief_state()["lines"] == ["late line"]
    await d._chief_pass(9000.0)
    assert "late line" in sent[1] and "early line" not in sent[1]


def test_match_question_tries_the_stored_words_then_the_words_shown():
    stored = {"question": "So 3751d995 can't get in?"}
    plain = {"question": "Push this?"}

    def shown(words):
        return words.replace("3751d995", '"Queue card"')

    for quote in ("So 3751d995", 'So "Queue card" can\'t',
                  "So \u201cQueue card\u201d"):
        assert chief.match_question([stored, plain], quote, shown) is stored
    assert chief.match_question([stored, plain], "So \"Queue card\"") is None
    assert chief.match_question([stored, dict(stored)], "So 3751", shown) is None
    assert chief.match_question([stored, dict(stored)], 'So "Queue', shown) is None


@pytest.mark.parametrize("own", [True, False])
def test_the_planning_question_line_fits_the_terminal(own):
    text = chief.coordination_text(
        "question", "T" * 200, "a" * 32, ask="q" * 1000, brief="b" * 1000,
        own=own, routed=True, planning=True)
    assert len(text) <= chief.DELIVERY_CHARS
    assert ("Its card is still being planned: there is no plan yet, so read "
            "its notes.") in text
