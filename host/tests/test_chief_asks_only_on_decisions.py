"""The Chief Agent asks only when there is a real decision
(`plans/2026-12-22-chief-asks-only-on-real-decisions.md`): an update ends
without a question, the queue refuses a "next" filing, a leftover one is
retired and Status & next answers in the chat."""

from __future__ import annotations

import inspect
import json
from pathlib import Path

import pytest

from dark_army_daemon import ai_title, channel_server, chief, paths
from dark_army_daemon import daemon as daemon_mod
from tests.test_chief_agent import chief_checkout  # noqa: F401
from tests.test_chief_queue import _as_bob, _events
from tests.test_mission_control import (  # noqa: F401 — fixtures
    _close_all, _enrol, _real_spawn, checkout, daemon)

REPO = Path(__file__).resolve().parents[2]


def test_an_update_ends_without_a_question():
    for text in (chief.OPENING_PROMPT, chief.render(["\u2713 Done: x"])):
        assert chief.ASK_RULE in text
        for old in ("file what next", 'lane "next"', "lane next",
                    chief.STAND_BY):
            assert old not in text


def test_the_rule_names_the_real_decisions():
    rule = chief.ASK_RULE
    for words in ("only when the person must decide", "STOP", "conflict",
                  "failed check", "spending", "recommendation first",
                  "stand-by", "handed off", "AskUserQuestion"):
        assert words in rule
    assert len(rule) <= 480


def test_a_question_line_still_gets_the_about_rule():
    text = chief.render(["\u2753 Bravo asks: x"])
    assert chief.ASK_RULE in text and chief.ABOUT_RULE in text


def test_the_briefing_still_fits():
    assert len(chief.render([("x" * 120)] * 40)) <= chief.BRIEFING_CHARS


def test_chief_lane_is_never_next():
    assert chief.lane_for("chief", "q") == "blocking"
    assert chief.lane_for("chief", "q", "weird") == "blocking"
    assert chief.lane_for("chief", "q", "next") == "blocking"
    assert chief.lane_for("chief", "q", "risky") == "risky"
    assert chief.lane_for("chief", "Delete the branch?") == "risky"
    assert "next" in chief.QUEUE_LANES


@pytest.mark.asyncio
async def test_a_next_filing_is_refused(daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    seen = _events(d, monkeypatch)
    got = d.chief_queue_file("bob", "What next?", [{"label": "Merge it"}],
                             lane="next")
    assert got == (False, chief.NEXT_REFUSAL)
    assert d.chief_asks_snapshot() == []
    assert not [e for e in seen if e[0] == "queue_item_filed"]


@pytest.mark.asyncio
async def test_a_decision_is_filed_without_stand_by_or_expiry(
        daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    seen = _events(d, monkeypatch)
    ok, _ = d.chief_queue_file(
        "bob", "Which first?", [{"label": "Merge it"}, {"label": chief.STAND_BY}],
        lane="")
    assert ok
    item = d.chief_asks_snapshot()[0]
    assert item["lane"] == "blocking"
    assert [o["label"] for o in item["options"]] == ["Merge it"]
    assert item["expires_at"] == 0
    assert ("queue_item_filed",
            {"source": "chief", "lane": "blocking", "parts": 1,
             "ready": "none"}) in seen
    ok, _ = d.chief_queue_file("bob", "Push it?", [{"label": "Push"}])
    assert ok and len(d.chief_asks_snapshot()) == 2


@pytest.mark.asyncio
async def test_a_legacy_next_is_retired_and_still_loads(daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    seen = _events(d, monkeypatch)
    items = [
        {"id": "n1", "session_id": "bob", "question": "What next?",
         "options": [{"label": "A"}, {"label": chief.STAND_BY}], "at": 5.0,
         "lane": "next", "source": "chief", "expires_at": 9e12},
        {"id": "d1", "session_id": "l1", "question": "Which?", "at": 6.0,
         "lane": "blocking", "source": "delegate"}]
    chief.save_queue(paths.CHIEF_QUEUE_PATH, items)
    loaded = chief.load_queue(paths.CHIEF_QUEUE_PATH)
    assert [i["lane"] for i in loaded] == ["next", "blocking"]
    state = d._chief_state()
    state["open_asks"] = loaded
    d._agents_snapshot_cache = None      # the roster is unread: delegates stay
    d._chief_asks_sweep(state, 10.0, bob="sid")
    assert [a["id"] for a in state["open_asks"]] == ["d1"]
    assert ("queue_item_expired", {"reason": "retired"}) in seen


def test_the_tool_offers_no_next_lane():
    tool = channel_server.QUEUE_ASK_TOOL
    assert tool["inputSchema"]["properties"]["lane"]["enum"] == [
        "blocking", "risky"]
    assert "lane 'next'" not in tool["description"]
    assert "refused" in tool["description"]
    sent: list = []
    server = channel_server.ChannelServer.__new__(channel_server.ChannelServer)
    server.port, server.secret = 1, "s"
    server.call_daemon = lambda msg: sent.append(msg) or {"ok": True}
    server._tool_result = lambda text, is_error=False: {"text": text,
                                                         "err": is_error}
    server._call_queue_ask({"question": "Q?"})
    assert sent[0]["lane"] == "blocking"


def test_status_and_next_answers_in_the_reply():
    assert chief.STATUS_LINE == chief.STATUS_OPENING + chief.STATUS_PLAIN_ENDING
    assert "dark_army_queue_ask" not in chief.STATUS_LINE
    assert chief.STAND_BY in chief.STATUS_LINE
    assert not hasattr(chief, "STATUS_QUEUE_ENDING")


def test_the_brief_and_contract_drop_the_queued_next():
    brief = (REPO / "docs/chief-agent-brief.md").read_text(encoding="utf-8")
    assert "Every status ends in a queued Next" not in brief
    assert "lane next" not in brief
    assert "An update ends without a question" in brief
    doc = (REPO / "docs/chief-agent.md").read_text(encoding="utf-8")
    assert "## Every status ends in a queued Next" not in doc
    assert "## He asks only on a real decision" in doc


def test_an_old_chief_session_keeps_its_name(tmp_path):
    assert chief.OPENING_PROMPT.startswith(chief.OPENING_INTRO)
    old = (chief.OPENING_INTRO + ", then give the person a short briefing. "
           "Then file what next in the person's question queue with "
           "dark_army_queue_ask (lane \"next\").")

    def turn(words):
        return {"type": "user", "message": {"role": "user", "content": words}}

    path = tmp_path / "t.jsonl"
    path.write_text("\n".join(json.dumps(turn(w))
                              for w in (old, "Fix the meeting list")) + "\n")
    assert ai_title.first_user_prompt(
        str(path), skip_prefixes=(chief.OPENING_INTRO,)
    ) == "Fix the meeting list"


def test_the_row_name_reads_the_intro():
    assert "chief.OPENING_INTRO" in inspect.getsource(
        daemon_mod.BobDaemon._chief_row_name)
