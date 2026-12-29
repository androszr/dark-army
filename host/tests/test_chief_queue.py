"""The person's question queue (`plans/2026-12-21-chief-question-queue.md`,
`docs/chief-agent.md`, *The question queue*): the Chief Agent files his "what
next" there instead of opening a pop-up, a Lead's question and a card waiting
on a decision sit beside it, and an answer goes straight to whoever asked."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import (board_queue, channel_server, chief, paths,
                              steering, lead_route as lr)
from dark_army_daemon.api_server import ApiServer
from tests.test_chief_agent import _pool, chief_checkout  # noqa: F401
from tests.test_mission_control import (  # noqa: F401 — fixtures
    _close_all, _enrol, _real_spawn, checkout, daemon)
from tests.test_mission_local import _ready
from tests.test_steering_daemon import (endings, held_lane,  # noqa: F401
                                        phones)

REPO = Path(__file__).resolve().parents[2]
ASK = ("Done. Question for the Chief Agent: Which folder?\n"
       "1. Docs \u2014 the docs folder\n2. Tests\n3. Stand by")
RISKY_ASK = ("Done. Question for the Chief Agent: Push this?\n"
             "1. Push now\n2. Hold")


def _events(d, monkeypatch):
    seen: list = []
    monkeypatch.setattr(d, "track_event",
                        lambda name, props=None: seen.append((name, props)))
    return seen


def _as_bob(d, monkeypatch, tabs=None, cats=None):
    """The Chief Agent is `bob`; Lead tabs `tabs` ({tab: sid}) all asleep."""
    tabs = tabs if tabs is not None else {"main": "l1", "t2": "l2"}
    _pool(d, monkeypatch, tabs, cats or {s: "sleeping" for s in tabs.values()})
    monkeypatch.setattr(d, "_mission_session_ids", lambda: set())
    monkeypatch.setattr(d, "_chief_session_id", lambda: "bob")
    monkeypatch.setattr(d, "push_channel_event", AsyncMock(return_value=True))
    d._board_state = {"cards": []}


def _rows(**words):
    return {"sleeping": [{"session_id": sid, "last_text": text, "name": "x"}
                         for sid, text in words.items()]}


async def _asked(d, monkeypatch, l1=ASK, l2=ASK + " "):
    """Two Leads that closed their turn on a question, after a baseline."""
    _as_bob(d, monkeypatch)
    d._agents_snapshot_cache = _rows(l1="quiet", l2="quiet")
    await d._chief_pass(1000.0)
    d._agents_snapshot_cache = _rows(l1=l1, l2=l2)
    await d._chief_pass(1010.0)


def _by(d, **match):
    return [a for a in d._chief_state()["open_asks"]
            if all(a.get(k) == v for k, v in match.items())]


# --- his words and the tool he is denied ------------------------------------


def test_his_words_name_the_queue_and_never_the_pop_up():
    assert chief.DISALLOWED_TOOLS == ("AskUserQuestion",)
    for words in (chief.ASK_RULE, chief.render(["\u2713 Done: x"]),
                  chief.OPENING_PROMPT):
        assert "dark_army_queue_ask" in words, words
        assert "AskUserQuestion" in words
    assert "AskUserQuestion" in chief.STATUS_LINE
    assert "never" in chief.ASK_RULE.lower()
    assert '"' not in chief.STATUS_LINE and len(chief.STATUS_LINE) < 2000
    assert "already in the person's queue" in chief.ABOUT_RULE
    assert "pass_on" in chief.HELD_RULE and len(chief.HELD_RULE) <= 330
    # The whole block is read, not only the words the queue keeps.
    held = lambda body: chief.holds_question(f"{chief.ASK_MARKER} {body}")
    assert not held("Which one?\nThis deletes the old database for good.")
    assert not held("Which one?\na) Keep it\nb) Delete it")
    assert not held("Run it?\n1. Yes\n   This will publish the app.\n2. No")
    assert not held("Keep the notes?\n1. Keep: " + "word " * 100 + "then delete")
    assert not held("Subscribe to the $20 plan?")
    brief = (REPO / "docs" / "chief-agent-brief.md").read_text()
    assert "dark_army_queue_ask" in brief
    assert "with one `AskUserQuestion`" not in brief


@pytest.mark.slow       # a real pty child, as `test_chief_agent.py`'s tab test
@pytest.mark.asyncio
async def test_his_spawn_denies_the_pop_up_and_a_lead_tabs_does_not(
        daemon, chief_checkout, monkeypatch):
    d, _store = daemon
    opened: list = []
    _enrol(monkeypatch, chief_checkout)
    _real_spawn(monkeypatch, d, opened)
    try:
        await d.open_mission()
        lead_argv = opened[-1]["argv"]
        assert "--disallowed-tools" not in lead_argv
        _ready(d)
        ok, tab = await d.open_mission_tab(chief=True)
        assert ok, tab
        argv = opened[-1]["argv"]
        assert argv[argv.index("--disallowed-tools") + 1] == "AskUserQuestion"
        assert argv.index("--disallowed-tools") < argv.index("--agent")
        assert argv[-1] == chief.OPENING_PROMPT
    finally:
        await _close_all(d)


# --- filing ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_chief_files_a_decision_and_it_is_in_the_snapshot(
        daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    seen = _events(d, monkeypatch)
    ok, ident = d.chief_queue_file(
        "bob", "Which first?",
        [{"label": "Merge it", "detail": "reviewed"}, {"label": "Start Y"}],
        lane="blocking", about="A status.")
    assert ok, ident
    wire = d.mission_snapshot()["chief_asks"]
    assert [w["id"] for w in wire] == [ident]
    assert wire[0]["lane"] == "blocking" and wire[0]["source"] == "chief"
    assert [o["label"] for o in wire[0]["options"]] == ["Merge it", "Start Y"]
    assert wire[0]["expires_at"] == 0
    assert ("queue_item_filed",
            {"source": "chief", "lane": "blocking", "parts": 1,
             "ready": "none"}) in seen


@pytest.mark.asyncio
async def test_a_filing_keeps_four_options_at_most(daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    ok, _ = d.chief_queue_file(
        "bob", "q?", [{"label": f"o{i}"} for i in range(6)])
    assert ok
    labels = [o["label"] for o in d.chief_asks_snapshot()[0]["options"]]
    assert labels == ["o0", "o1", "o2", "o3"]


@pytest.mark.asyncio
async def test_only_the_chief_may_file(daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    ok, detail = d.chief_queue_file("l1", "What next?", [])
    assert not ok and "Chief Agent" in detail
    ok, detail = d.chief_queue_file("bob", "   ", [])
    assert not ok
    assert d.chief_asks_snapshot() == []


@pytest.mark.asyncio
async def test_two_filings_coexist(daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    d.chief_queue_file("bob", "First?", [{"label": "a"}])
    ok, ident = d.chief_queue_file("bob", "Second?", [{"label": "b"}])
    assert ok
    assert [w["question"] for w in d.chief_asks_snapshot()] == [
        "First?", "Second?"]


@pytest.mark.asyncio
async def test_the_channel_request_resolves_the_caller_from_the_port(
        daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    sessions = {7: "bob", 8: "l1"}

    async def resolve(port):
        return sessions.get(port, "")

    monkeypatch.setattr(d, "_board_request_session_fresh", resolve)
    reply = await d._handle_chief_queue_request(
        {"type": "chief_queue_request", "port": 7, "question": "Next?",
         "options": [{"label": "Go"}], "lane": "risky"})
    assert reply["ok"] and len(d.chief_asks_snapshot()) == 1
    reply = await d._handle_chief_queue_request(
        {"type": "chief_queue_request", "port": 8, "question": "Hi?"})
    assert not reply["ok"]
    reply = await d._handle_chief_queue_request(
        {"type": "chief_queue_request", "port": 0, "question": "Hi?"})
    assert not reply["ok"] and "which session" in reply["detail"]


def test_the_channel_tool_is_listed_and_posts_the_request():
    names = [t["name"] for t in channel_server.tools_for_host(
        channel_server.HOST_CLAUDE)]
    assert "dark_army_queue_ask" in names
    assert names.index("dark_army_queue_ask") == names.index(
        "dark_army_delegate") + 1
    assert "dark_army_queue_ask" not in [
        t["name"] for t in channel_server.tools_for_host(
            channel_server.HOST_CODEX)]
    sent: list = []
    server = channel_server.ChannelServer.__new__(channel_server.ChannelServer)
    server.port, server.secret = 1234, "s"
    server.call_daemon = lambda msg: sent.append(msg) or {"ok": True}
    server._tool_result = lambda text, is_error=False: {"text": text,
                                                         "err": is_error}
    got = server._call_queue_ask(
        {"question": " What  next? ", "lane": "weird",
         "options": [{"label": "a", "detail": "b"}, "junk"]})
    assert not got["err"]
    msg = sent[0]
    assert msg["type"] == "chief_queue_request" and msg["lane"] == "blocking"
    assert msg["question"] == "What next?"
    assert msg["options"] == [{"label": "a", "detail": "b"}]
    assert server._call_queue_ask({"question": ""})["err"]


# --- lanes, order, groups -----------------------------------------------------


def test_lane_for_reads_the_source_and_the_words():
    assert chief.lane_for("card", "anything") == "blocking"
    assert chief.lane_for("delegate", "Push this to main?") == "risky"
    assert chief.lane_for("delegate", "Delete the old folder?") == "risky"
    assert chief.lane_for("delegate", "Which folder?") == "blocking"
    assert chief.lane_for("delegate", "Use the payload field?") == "blocking"
    assert chief.lane_for("chief", "q", "blocking") == "blocking"
    assert chief.lane_for("chief", "q", "weird") == "blocking"
    assert chief.lane_for("chief", "q") == "blocking"


def test_queue_order_and_the_bulk_flag():
    def item(i, lane, group, at, options=1):
        return {"id": i, "lane": lane, "group": group, "at": at,
                "options": [{"label": "x"}] * options}
    items = [item("n1", "next", "chief", 5), item("b2", "blocking", "B", 30),
             item("r1", "risky", "R", 10), item("b1", "blocking", "A", 20),
             item("b3", "blocking", "A", 40), item("b4", "blocking", "B", 50),
             item("r2", "risky", "R", 11), item("c1", "blocking", "C", 1, 0),
             item("c2", "blocking", "C", 2)]
    order = [i["id"] for i in chief.queue_order(items)]
    # blocking first, its groups by their oldest item (C at 1, A at 20, B at 30)
    assert order == ["c1", "c2", "b1", "b3", "b2", "b4", "r1", "r2", "n1"]
    bulk = chief.group_bulk_ids(items)
    assert bulk == {"b1", "b3", "b2", "b4"}      # risky never; C has a bare one
    cards = [{**item(i, "blocking", "D", 1), "source": "card"}
             for i in ("d1", "d2")]
    assert chief.group_bulk_ids(cards) == set()
    assert chief.group_bulk_ids([item("x", "next", "chief", 1)]) == set()


# --- the card sweep ----------------------------------------------------------


def _card(cid, **kw):
    return {"id": cid, "title": f"Card {cid}", "column_name": "in_progress",
            "decision_question": "Ship it?", "decision_answer": "", **kw}


@pytest.mark.asyncio
async def test_a_card_waiting_on_a_decision_is_queued(daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    seen = _events(d, monkeypatch)
    d._board_state = {"cards": [_card("aaaa1111")]}
    d._agents_snapshot_cache = {}
    await d._chief_pass(1000.0)                    # the first look after a start
    wire = d.chief_asks_snapshot()
    assert [(w["source"], w["lane"], w["who"], w["card_id"], w["options"])
            for w in wire] == [("card", "blocking", "Card aaaa1111",
                                "aaaa1111", [])]
    assert wire[0]["question"] == "Ship it?"
    assert wire[0]["group"] == "card:aaaa1111"
    assert not [e for e in seen if e[0] == "queue_item_filed"]
    d._board_state["cards"].append(_card("bbbb2222"))
    await d._chief_pass(1030.0)
    assert [e for e in seen if e[0] == "queue_item_filed"] == [
        ("queue_item_filed",
         {"source": "card", "lane": "blocking", "parts": 1,
          "ready": "none"})]
    assert len(d.chief_asks_snapshot()) == 2
    listed = "Ship it? (1) Yes (recommended) (2) No \u2014 wait"
    d._board_state["cards"] = [
        _card("cccc3333", decision_question=listed),
        _card("dddd4444", decision_question=listed.replace("wait", "deletes")),
        _card("eeee5555", decision_question=listed)]
    d._chief_state()["risky_marks"].append("card:eeee5555")
    await d._chief_pass(1060.0)
    by = {w["card_id"]: w for w in d.chief_asks_snapshot()}
    assert by["cccc3333"]["question"] == "Ship it?"
    assert by["cccc3333"]["options"] == [{"label": "Yes", "detail": ""},
                                         {"label": "No", "detail": "wait"}]
    assert by["dddd4444"]["options"] == []
    assert by["dddd4444"]["question"].startswith("Ship it? (1)")
    assert by["eeee5555"]["options"] == []
    assert by["eeee5555"]["question"].startswith("Ship it? (1)")


@pytest.mark.asyncio
async def test_a_coordinated_or_answered_or_done_card_is_not_queued(
        daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    d._agents_snapshot_cache = {}
    d._chief_state()["coordinating"] = {"c1": {"tab": "main", "at": 1000.0}}
    d._board_state = {"cards": [
        _card("c1", decision_question="Which colour?", session_id="s1",
              decision_session_id="s1",
              decision_mark=board_queue.routine_stamp("Which colour?")),
        _card("c2", decision_answer="yes"),
        _card("c3", column_name="done"), _card("c4", decision_question=""),
        _card("c5")]}
    await d._chief_pass(1000.0)
    assert [w["card_id"] for w in d.chief_asks_snapshot()] == ["c5"]
    d._board_state["cards"][-1]["decision_answer"] = "ok"   # answered
    await d._chief_pass(1030.0)
    assert d.chief_asks_snapshot() == []


@pytest.mark.asyncio
async def test_card_items_are_queued_while_he_is_absent(daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    monkeypatch.setattr(d, "_chief_session_id", lambda: "")
    d._agents_snapshot_cache = {}
    d._board_state = {"cards": [_card("c1")]}
    await d._chief_pass(1000.0)
    assert len(d.chief_asks_snapshot()) == 1


# --- expiry, the day's reminder ----------------------------------------------


@pytest.mark.asyncio
async def test_a_legacy_next_is_retired_on_the_first_pass_and_nothing_is_done(
        daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    seen = _events(d, monkeypatch)
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    d._agents_snapshot_cache = {}
    d.chief_queue_file("bob", "Decide?", [{"label": "a"}])
    d._chief_state()["open_asks"].append(
        {"id": "old", "session_id": "bob", "question": "Next?", "at": 1.0,
         "lane": "next", "source": "chief", "options": [], "expires_at": 9e12})
    await d._chief_pass(2000.0)
    assert [w["question"] for w in d.chief_asks_snapshot()] == ["Decide?"]
    assert ("queue_item_expired", {"reason": "retired"}) in seen
    reply.assert_not_awaited()


@pytest.mark.asyncio
async def test_his_decisions_stay_while_he_is_absent(daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch)
    d.chief_queue_file("bob", "Decide?", [{"label": "a"}])
    assert len(d.chief_asks_snapshot()) == 3
    monkeypatch.setattr(d, "_chief_session_id", lambda: "")
    await d._chief_pass(1100.0)
    assert len(d.chief_asks_snapshot()) == 3


@pytest.mark.asyncio
async def test_a_blocking_item_never_answers_itself_and_is_reminded_once(
        daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch)
    late = 1010.0 + chief.QUEUE_REMIND_SECONDS + 100
    d._agents_snapshot_cache = _rows(l1=ASK, l2=ASK + " ")
    d.push_channel_event.reset_mock()
    await d._chief_pass(late)
    await d._chief_pass(late + chief.NEWS_SECONDS)
    assert len(d.chief_asks_snapshot()) == 2           # age settles nothing
    pushed = " ".join(c.args[1] for c in d.push_channel_event.await_args_list)
    assert pushed.count("\u23f3 Still waiting on the person") == 1
    assert "2 items" in pushed
    d.push_channel_event.reset_mock()
    await d._chief_pass(late + chief.NEWS_SECONDS + 60)
    pushed = " ".join(c.args[1] for c in d.push_channel_event.await_args_list)
    assert "Still waiting" not in pushed


@pytest.mark.asyncio
async def test_a_lead_that_runs_again_keeps_its_question(daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch)
    d._agents_snapshot_cache = {"running": [{"session_id": "l1"}],
                                "sleeping": [{"session_id": "l2",
                                              "last_text": ASK + " "}]}
    await d._chief_pass(1020.0)
    assert [a["session_id"] for a in d._chief_state()["open_asks"]] == [
        "l1", "l2"]


@pytest.mark.asyncio
async def test_a_delegate_question_is_blocking_or_risky(daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch, l1=RISKY_ASK, l2=ASK)
    lanes = {a["session_id"]: a["lane"] for a in d._chief_state()["open_asks"]}
    assert lanes == {"l1": "risky", "l2": "blocking"}


# --- the file ----------------------------------------------------------------


def test_the_queue_file_round_trips_and_leaves_cards_out(tmp_path):
    path = tmp_path / "q.json"
    items = [
        {"id": "a1", "session_id": "s1", "target": "mission", "who": "Lead",
         "question": "Q?", "about": "ab", "options": [{"label": "x",
                                                        "detail": "y"}],
         "at": 5.0, "lane": "risky", "source": "delegate", "group": "Lead",
         "group_label": "Lead", "expires_at": 0.0, "card_id": "",
         "reminded": True},
        {"id": "c1", "source": "card", "question": "Card?", "at": 1.0,
         "lane": "blocking"}]
    chief.save_queue(path, items)
    got = chief.load_queue(path)
    assert [g["id"] for g in got] == ["a1"]
    assert got[0]["reminded"] is True and got[0]["lane"] == "risky"
    assert json.loads(chief.dump_queue(items))["version"] == 1
    assert oct(path.stat().st_mode & 0o777) == "0o600"


def test_a_damaged_or_odd_file_reads_empty_and_defaults_fill_in(tmp_path):
    path = tmp_path / "q.json"
    assert chief.load_queue(path) == []
    path.write_text("{not json")
    assert chief.load_queue(path) == []
    path.write_text(json.dumps(["a list"]))
    assert chief.load_queue(path) == []
    path.write_text(json.dumps({"version": 9, "items": "no"}))
    assert chief.load_queue(path) == []
    path.write_text(json.dumps({"items": [
        {"id": "z", "question": "Only these?", "future_key": 1},
        {"id": "", "question": "no id"}, "junk",
        {"id": "y", "question": "Bad lane", "lane": "weird",
         "source": "weird", "expires_at": "x"}]}))
    got = chief.load_queue(path)
    assert [g["id"] for g in got] == ["z", "y"]
    assert got[0]["lane"] == "blocking" and got[0]["source"] == "delegate"
    assert got[0]["expires_at"] == 0.0 and got[0]["reminded"] is False
    assert "future_key" not in got[0]
    assert got[1]["lane"] == "blocking" and got[1]["expires_at"] == 0.0


@pytest.mark.asyncio
async def test_the_queue_survives_a_restart_until_the_first_snapshot(
        daemon, monkeypatch, tmp_path):
    d, _store = daemon
    await _asked(d, monkeypatch)
    d.chief_queue_file("bob", "Next?", [{"label": "a"}])
    await d._chief_saves_done()
    assert paths.CHIEF_QUEUE_PATH.exists()
    written = json.loads(paths.CHIEF_QUEUE_PATH.read_text())
    assert len(written["items"]) == 3
    assert "l1" in json.dumps(written)       # a file in the state folder only
    # A fresh daemon on the same file, with no agents snapshot yet.
    from dark_army_daemon.daemon import BobDaemon
    d2 = BobDaemon(sessions_path=tmp_path / "sessions2.json")
    _as_bob(d2, monkeypatch)
    d2._agents_snapshot_cache = None
    assert len(d2._chief_state()["open_asks"]) == 3
    await d2._chief_pass(2000.0)
    assert len(d2._chief_state()["open_asks"]) == 3
    # The published roster has neither Lead's row: the questions stay,
    # marked gone on the second look.
    d2._agents_snapshot_cache = {}
    await d2._chief_pass(2030.0)
    await d2._chief_pass(2060.0)
    asks = d2._chief_state()["open_asks"]
    assert [a["source"] for a in asks] == ["delegate", "delegate", "chief"]
    assert [a.get("gone", False) for a in asks] == [True, True, False]


# --- the wire ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_wire_carries_no_session_id(daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch)
    d.chief_queue_file("bob", "Next?", [{"label": "a"}])
    d._board_state = {"cards": [_card("c9")]}
    await d._chief_pass(1040.0)
    wire = d.mission_snapshot()["chief_asks"]
    assert len(wire) == 4
    assert set(wire[0]) == {
        "id", "who", "question", "about", "options", "at", "lane", "source",
        "group", "group_label", "group_bulk", "expires_at", "card_id",
        "snoozed_until", "questions", "link", "ready"}
    blob = json.dumps(wire)
    assert "session" not in blob and '"l1"' not in blob and "bob" not in blob


# --- answering ---------------------------------------------------------------


def _id_of(d, **match):
    return _by(d, **match)[0]["id"]


@pytest.mark.asyncio
async def test_direct_route_reaches_the_lead_and_not_the_chief(
        daemon, monkeypatch):
    d, _store = daemon
    seen = _events(d, monkeypatch)
    await _asked(d, monkeypatch)
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    ask = _by(d, session_id="l1")[0]
    d._chief_state()["lines"] = []
    ok, detail = await d.chief_queue_answer(ask_id=ask["id"], option=1)
    assert ok, detail
    assert reply.await_count == 1
    sid, text = reply.await_args.args
    assert sid == "l1"
    assert "The person answered your question" in text
    assert "Which folder?" in text and "Docs" in text
    assert chief.ASK_MARKER in text            # the delegate's own rules
    assert d._chief_state()["delegations"]["l1"]        # its reply returns
    notes = [ln for ln in d._chief_state()["lines"] if ln.startswith("\u21a9")]
    assert len(notes) == 1 and "already delivered" in notes[0]
    assert not _by(d, session_id="l1")
    assert ("queue_item_answered", {
        "surface": "mac", "lane": "blocking", "source": "delegate",
        "recommended": True, "other": False, "bulk": False,
        "age_minutes": 0, "parts": 1, "was_snoozed": False}) in [(n, {**p, "age_minutes": 0}) for n, p in seen
                               if n == "queue_item_answered"]


@pytest.mark.asyncio
async def test_direct_route_to_a_closed_tab_goes_through_the_chief(
        daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch)
    ask = _by(d, session_id="l1")[0]
    monkeypatch.setattr(d, "_delegate_pool", lambda target: [])
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    ok, detail = await d.chief_queue_answer(ask_id=ask["id"], option=1)
    assert ok, detail
    assert reply.await_args.args[0] == "bob"
    assert not _by(d, session_id="l1")


@pytest.mark.asyncio
async def test_the_chief_route_types_the_relay_to_him(daemon, monkeypatch):
    d, _store = daemon
    monkeypatch.setattr(chief, "DELEGATE_ANSWER_ROUTE", "chief")
    await _asked(d, monkeypatch)
    ask = _by(d, session_id="l1")[0]
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    ok, detail = await d.chief_queue_answer(ask_id=ask["id"], option=2)
    assert ok, detail
    sid, text = reply.await_args.args
    assert sid == "bob" and text.startswith("Answer to ")
    assert "Which folder?" in text and "Tests" in text


@pytest.mark.asyncio
async def test_a_card_answer_goes_through_the_cards_own_answer_box(
        daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    d._agents_snapshot_cache = {}
    d._board_state = {"cards": [_card("c1")]}
    await d._chief_pass(1000.0)
    answer = AsyncMock(return_value=(True, "answered"))
    monkeypatch.setattr(d, "answer_card_decision", answer)
    ask = d.chief_asks_snapshot()[0]
    d._chief_state()["lines"] = []
    ok, detail = await d.chief_queue_answer(ask_id=ask["id"], text="Yes ship")
    assert ok, detail
    answer.assert_awaited_once_with("c1", "Yes ship", "Ship it?")
    assert any(ln.startswith("\u21a9") for ln in d._chief_state()["lines"])
    # Refused by the card: the item is back.
    answer.return_value = (False, "that question changed")
    ok, detail = await d.chief_queue_answer(ask_id=ask["id"], text="Again")
    assert ok is False
    d._board_state = {"cards": [_card("c1")]}


@pytest.mark.asyncio
async def test_his_answer_is_typed_to_him_and_a_legacy_stand_by_types_nothing(
        daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    d.chief_queue_file("bob", "What next?", [{"label": "Merge it"}])
    ok, detail = await d.chief_queue_answer(
        ask_id=d.chief_asks_snapshot()[0]["id"], option=1)
    assert ok, detail
    sid, text = reply.await_args.args
    assert sid == "bob" and "What next?" in text and "Merge it" in text
    assert d.chief_asks_snapshot() == []
    d.chief_queue_file("bob", "What next?", [{"label": "Merge it"}])
    # A legacy item still carries Stand by as its last option.
    d._chief_state()["open_asks"][0]["options"].append(
        {"label": chief.STAND_BY, "detail": ""})
    reply.reset_mock()
    ok, detail = await d.chief_queue_answer(
        ask_id=d.chief_asks_snapshot()[0]["id"], option=2)   # Stand by
    assert ok
    reply.assert_not_awaited()
    assert d.chief_asks_snapshot() == []


@pytest.mark.asyncio
async def test_a_route_that_raises_or_refuses_leaves_the_item_in_the_file(
        daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    d.chief_queue_file("bob", "What next?", [{"label": "Merge it"}])
    ident = d.chief_asks_snapshot()[0]["id"]
    monkeypatch.setattr(d, "reply_to_session",
                        AsyncMock(side_effect=RuntimeError("boom")))
    ok, detail = await d.chief_queue_answer(ask_id=ident, option=1)
    assert not ok
    await d._chief_saves_done()
    on_disk = json.loads(paths.CHIEF_QUEUE_PATH.read_text())["items"]
    assert [i["id"] for i in on_disk] == [ident]
    monkeypatch.setattr(d, "reply_to_session",
                        AsyncMock(return_value=(False, "no terminal")))
    ok, detail = await d.chief_queue_answer(ask_id=ident, option=1)
    assert not ok and detail == "no terminal"
    assert [w["id"] for w in d.chief_asks_snapshot()] == [ident]


@pytest.mark.asyncio
async def test_an_answer_is_saved_before_it_is_routed(daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    d.chief_queue_file("bob", "What next?", [{"label": "Merge it"}])
    await d._chief_saves_done()
    ident = d.chief_asks_snapshot()[0]["id"]
    on_disk_during: list = []

    async def route(bob, text):
        await d._chief_saves_done()
        on_disk_during.append(
            json.loads(paths.CHIEF_QUEUE_PATH.read_text())["items"])
        return True, ""

    monkeypatch.setattr(d, "reply_to_session", route)
    ok, _ = await d.chief_queue_answer(ask_id=ident, option=1)
    assert ok and on_disk_during == [[]]


@pytest.mark.asyncio
async def test_answers_are_validated(daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    d.chief_queue_file("bob", "What next?", [{"label": "Merge it"}])
    ident = d.chief_asks_snapshot()[0]["id"]
    for kw in ({"option": 1, "text": "both"}, {}, {"option": 9},
               {"option": 0, "text": "line\nbreak"},
               {"text": "x" * 1001}, {"text": "bell\x07"}):
        ok, _ = await d.chief_queue_answer(ask_id=ident, **kw)
        assert not ok, kw
    ok, _ = await d.chief_queue_answer(ask_id="nope", option=1)
    assert not ok
    ok, _ = await d.chief_queue_answer(option=1)
    assert not ok
    reply.assert_not_awaited()
    assert len(d.chief_asks_snapshot()) == 1


@pytest.mark.asyncio
async def test_analytics_carry_only_their_listed_properties(
        daemon, monkeypatch):
    d, _store = daemon
    seen = _events(d, monkeypatch)
    _as_bob(d, monkeypatch)
    monkeypatch.setattr(d, "reply_to_session",
                        AsyncMock(return_value=(True, "")))
    d.chief_queue_file("bob", "A secret question?", [{"label": "Secret pick"}])
    d.chief_queue_file("bob", "A second?", [{"label": "Other pick"}])
    await d.chief_queue_answer(ask_id=d.chief_asks_snapshot()[0]["id"],
                               text="my secret words", surface="phone")
    d._chief_state()["open_asks"].append(
        {"id": "old", "session_id": "bob", "question": "Next?", "at": 1.0,
         "lane": "next", "source": "chief", "options": []})
    d._chief_asks_sweep(d._chief_state(), 2.0, "bob")
    names = {n: set(p) for n, p in seen}
    assert names["queue_item_filed"] == {"source", "lane", "parts", "ready"}
    assert names["queue_item_expired"] == {"reason"}
    assert names["queue_item_answered"] == {
        "surface", "lane", "source", "recommended", "other", "bulk",
        "age_minutes", "parts", "was_snoozed"}
    blob = json.dumps(seen, default=str)
    assert "secret" not in blob.lower() and "pick" not in blob.lower()
    answered = [p for n, p in seen if n == "queue_item_answered"][0]
    assert answered["surface"] == "phone" and answered["other"] is True
    assert answered["recommended"] is False


# --- the doors ---------------------------------------------------------------


def test_the_answer_is_on_the_mac_and_both_phone_doors_and_the_bots_never_list():
    assert "chief_queue_answer" in ApiServer.MISSION_ACTIONS
    assert "chief_queue_answer" in ApiServer.LAN_ACTIONS
    assert "chief_queue_answer" in ApiServer.REMOTE_ACTIONS
    assert "chief_queue_answer" in ApiServer.BOT_NEVER_ACTIONS
    assert set(ApiServer.REMOTE_ACTIONS) <= set(ApiServer.LAN_ACTIONS)
    for door in (ApiServer.LAN_ACTIONS, ApiServer.REMOTE_ACTIONS):
        assert "chief_ask_dismiss" not in door


@pytest.mark.asyncio
async def test_each_door_passes_its_own_surface_and_shape(monkeypatch):
    calls: list = []

    class FakeDaemon:
        async def chief_queue_answer(self, **kw):
            calls.append(kw)
            return True, "answered"

    api = ApiServer.__new__(ApiServer)
    api._daemon = FakeDaemon()
    status, _ctype, body = await api._lan_run(
        "chief_queue_answer", {"id": "ab12", "option": "2"})
    assert status == 200 and json.loads(body)["ok"] is True
    assert calls[-1] == {"ask_id": "ab12", "option": 2, "text": "",
                         "group": "", "surface": "phone"}
    status, _c, _b = await api._chief_queue_answer_run(
        {"group": "G"}, "mac")
    assert status == 200 and calls[-1]["surface"] == "mac"
    assert calls[-1]["group"] == "G"
    n = len(calls)
    for bad in ({"id": 5}, {"id": "x" * 65}, {"option": "5"},
                {"option": "abc"}, {"text": "x" * 1001}, {"group": "g" * 65},
                {"option": True}):
        status, _c, _b = await api._lan_run("chief_queue_answer", bad)
        assert status == 400, bad
    assert len(calls) == n


@pytest.mark.asyncio
async def test_a_refusal_is_a_409_in_the_daemons_words():
    class FakeDaemon:
        async def chief_queue_answer(self, **kw):
            return False, "that question is no longer waiting"

    api = ApiServer.__new__(ApiServer)
    api._daemon = FakeDaemon()
    status, _c, body = await api._lan_run("chief_queue_answer", {"id": "a"})
    assert status == 409
    assert "no longer waiting" in json.loads(body)["detail"]


# --- repair round 1 ----------------------------------------------------------


@pytest.mark.asyncio
async def test_a_restart_keeps_a_persisted_decision_while_he_is_absent(
        daemon, monkeypatch):
    d, _store = daemon
    seen = _events(d, monkeypatch)
    _as_bob(d, monkeypatch)
    d.chief_queue_file("bob", "Decide?", [{"label": "a"}])
    monkeypatch.setattr(d, "_chief_session_id", lambda: "")
    d._agents_snapshot_cache = None                # nothing published yet
    d._chief_asks_sweep(d._chief_state(), 1000.0, "")
    d._agents_snapshot_cache = {}                  # published, he is still absent
    d._chief_asks_sweep(d._chief_state(), 1001.0, "")
    assert len(d.chief_asks_snapshot()) == 1
    assert not [e for e in seen if e[0] == "queue_item_expired"]


@pytest.mark.asyncio
async def test_a_sweep_during_an_in_flight_card_answer_does_not_re_add_it(
        daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    seen = _events(d, monkeypatch)
    d._agents_snapshot_cache = {}
    d._board_state = {"cards": [_card("c1")]}
    await d._chief_pass(1000.0)
    ident = d.chief_asks_snapshot()[0]["id"]
    during: list = []

    async def answer(*_a):
        d._queue_cards_sweep(d._chief_state(), 1010.0)   # board not yet updated
        during.append(len(d.chief_asks_snapshot()))
        return True, "answered"

    monkeypatch.setattr(d, "answer_card_decision", answer)
    ok, _ = await d.chief_queue_answer(ask_id=ident, text="Yes")
    assert ok and during == [0]
    assert d.chief_asks_snapshot() == []
    assert not [e for e in seen if e[0] == "queue_item_filed"]


@pytest.mark.asyncio
async def test_a_refused_card_answer_leaves_exactly_one_item_with_its_id(
        daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    d._agents_snapshot_cache = {}
    d._board_state = {"cards": [_card("c1")]}
    await d._chief_pass(1000.0)
    ident = d.chief_asks_snapshot()[0]["id"]

    async def refuse(*_a):
        d._queue_cards_sweep(d._chief_state(), 1010.0)
        return False, "that question changed"

    monkeypatch.setattr(d, "answer_card_decision", refuse)
    ok, _ = await d.chief_queue_answer(ask_id=ident, text="Yes")
    assert ok is False
    assert [a["id"] for a in d._chief_state()["open_asks"]] == [ident]


@pytest.mark.asyncio
async def test_a_dismissed_card_question_stays_dismissed(daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    card = {"id": "c1", "title": "T", "column_name": "in_progress",
            "decision_question": "Ship?"}
    d._board_state = {"cards": [card]}
    state = d._chief_state()
    d._queue_cards_sweep(state, 1.0)
    d.chief_ask_dismiss(_by(d, source="card")[0]["id"])
    for now in (2.0, 3.0, 4.0):
        d._queue_cards_sweep(state, now)
        assert _by(d, source="card") == []
    # A new question on the same card is a new item.
    card["decision_question"] = "Ship on Monday?"
    d._queue_cards_sweep(state, 5.0)
    assert len(_by(d, source="card")) == 1


# --- quick answers, one after another ----------------------------------------


def _ask_item(ident, sid, question="Which?"):
    return {"id": ident, "session_id": sid, "target": "mission", "who": "Lead",
            "question": question, "about": "",
            "options": [{"label": "Yes", "detail": ""}], "at": 1.0,
            "lane": "blocking", "source": "delegate", "group": "G",
            "group_label": "G", "expires_at": 0.0, "card_id": "",
            "reminded": False}


def _leads(d, monkeypatch, *items):
    _as_bob(d, monkeypatch)
    state = d._chief_state()
    state["open_asks"] = list(items)
    return state


def _cancel_lines(d):
    for task in list(d._chief_state().get("queue_tasks", {}).values()):
        task.cancel()


@pytest.mark.asyncio
async def test_two_answers_to_one_lead_arrive_one_after_the_other(
        daemon, monkeypatch):
    d, _store = daemon
    state = _leads(d, monkeypatch, _ask_item("1", "l1", "First?"),
                   _ask_item("2", "l1", "Second?"))
    typed: list = []
    release = asyncio.Event()

    async def reply(sid, text):
        typed.append(text)
        await release.wait()
        return True, ""

    monkeypatch.setattr(d, "reply_to_session", reply)
    # Before the line's task starts: its two-second look costs nothing here.
    real_sleep = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda s: real_sleep(0))
    first = asyncio.ensure_future(d.chief_queue_answer(ask_id="1", option=1))
    second = asyncio.ensure_future(d.chief_queue_answer(ask_id="2", option=1))
    for _ in range(5):
        await asyncio.sleep(0)
    assert len(typed) == 1 and second.done()
    assert state["taking"] == {"main"}
    release.set()
    assert (await first)[0] and (await second)[0]
    assert state["taking"] == set()
    assert list(state["delegations"]) == ["l1"]
    assert "First?" in state["delegations"]["l1"]["text"]
    try:
        # The Lead finishes: its answer is taken, and the line goes out.
        state["delegations"].pop("l1")
        for _ in range(50):
            await real_sleep(0)
        assert len(typed) == 2 and "Second?" in typed[1]
        assert "First?" in typed[0]
        assert list(state["delegations"]) == ["l1"]
    finally:
        _cancel_lines(d)


@pytest.mark.asyncio
async def test_two_answers_to_different_leads_do_not_wait_for_each_other(
        daemon, monkeypatch):
    d, _store = daemon
    state = _leads(d, monkeypatch, _ask_item("1", "l1"), _ask_item("2", "l2"))
    typed: list = []
    release = asyncio.Event()

    async def reply(sid, text):
        typed.append(sid)
        await release.wait()
        return True, ""

    monkeypatch.setattr(d, "reply_to_session", reply)
    both = [asyncio.ensure_future(d.chief_queue_answer(ask_id=i, option=1))
            for i in ("1", "2")]
    for _ in range(5):
        await asyncio.sleep(0)
    assert sorted(typed) == ["l1", "l2"]
    release.set()
    assert all(ok for ok, _ in await asyncio.gather(*both))
    assert state["taking"] == set()


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", [(False, "no terminal"), RuntimeError("boom")])
async def test_a_refused_route_puts_only_its_item_back_and_frees_the_tab(
        daemon, monkeypatch, outcome):
    d, _store = daemon
    state = _leads(d, monkeypatch, _ask_item("1", "l1"), _ask_item("2", "l2"))

    async def reply(sid, text):
        if sid != "l1":
            return True, ""
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(d, "reply_to_session", reply)
    ok, _ = await d.chief_queue_answer(ask_id="1", option=1)
    assert not ok
    ok, _ = await d.chief_queue_answer(ask_id="2", option=1)
    assert ok
    assert [a["id"] for a in state["open_asks"]] == ["1"]
    assert state["taking"] == set()


@pytest.mark.asyncio
async def test_one_question_answered_twice_at_once_is_delivered_once(
        daemon, monkeypatch):
    d, _store = daemon
    _leads(d, monkeypatch, _ask_item("1", "l1"))
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    results = await asyncio.gather(
        d.chief_queue_answer(ask_id="1", option=1),
        d.chief_queue_answer(ask_id="1", option=1))
    assert sorted(ok for ok, _ in results) == [False, True]
    assert reply.await_count == 1


def _typing(d, monkeypatch, refuse=()):
    """Only the last step before typing is made up; the lanes are real."""
    typed: list = []

    async def body(sid, text):
        if sid in refuse:
            return False, "no terminal"
        typed.append((sid, text))
        return True, ""

    monkeypatch.setattr(d, "_reply_to_session_now", body)
    return typed


async def _press(d, device, token, **kw):
    """One sealed press from an iPhone, as the sealed door opens it."""
    with steering.calling(steering.Caller(
            "phone", steering.dedupe_digest(device, token), device=device)):
        return await d.chief_queue_answer(surface="phone", **kw)


def _sids(typed):
    return sorted(sid for sid, _ in typed)


def _three_leads(d, monkeypatch):
    _as_bob(d, monkeypatch, {"main": "l1", "t2": "l2", "t3": "l3"})
    state = d._chief_state()
    state["open_asks"] = [_ask_item(i, f"l{i}", f"Q{i}?") for i in "123"]
    return state


@pytest.mark.asyncio
async def test_one_phone_press_types_every_answer_of_its_group(
        daemon, monkeypatch, phones):
    d, _store = daemon
    phone = phones[1]
    both = lambda: [_ask_item("1", "l1"), _ask_item("2", "l2")]
    state = _leads(d, monkeypatch, *both())
    typed = _typing(d, monkeypatch)
    got = await _press(d, phone, "group-1", group="G")
    assert got == (True, "answered 2") and _sids(typed) == ["l1", "l2"]
    # The same press again, even with the questions back: nothing more typed.
    state["open_asks"] = both()
    state["delegations"].clear()
    assert await _press(d, phone, "group-1", group="G") == got
    assert len(typed) == 2
    # Three of the Chief Agent's own; a risky one is never in a group.
    typed.clear()
    state["open_asks"] = [
        dict(_ask_item(i, "bob", f"Chief {i}?"), source="chief", target="")
        for i in "345"] + [dict(_ask_item("9", "l1", "Push?"), lane="risky")]
    got = await _press(d, phone, "group-2", group="G")
    assert got == (True, "answered 3") and _sids(typed) == ["bob"] * 3
    assert [a["id"] for a in state["open_asks"]] == ["9"]
    ok, _ = await _press(d, phone, "group-3", group="G", ask_id="9")
    assert not ok and len(typed) == 3
    # Two several-part questions answered in the same words are both typed.
    part = {"header": "Which", "options": [{"label": "Yes", "detail": ""},
                                           {"label": "No", "detail": ""}]}
    state["open_asks"] = [
        dict(_ask_item(i, "bob", q), source="chief", target="",
             questions=[dict(part, question=q), dict(part, question=q)])
        for i, q in (("6", "Ship A?"), ("7", "Ship B?"))]
    typed.clear()
    assert await _press(d, phone, "group-4", group="G") == (True, "answered 2")
    assert len(typed) == 2 and typed[0] == typed[1]


@pytest.mark.asyncio
async def test_a_group_cut_short_by_a_restart_types_the_rest_once(
        daemon, monkeypatch, phones, tmp_path):
    d, store = daemon
    phone = phones[1]
    monkeypatch.setattr(steering, "STEER_REPLAY_SETTLE_SECONDS", 0)
    _three_leads(d, monkeypatch)
    typed = _typing(d, monkeypatch)
    _gate, held = await held_lane(d, "l2")
    press = asyncio.ensure_future(_press(d, phone, "cut", group="G"))
    for _ in range(3000):       # one typed, one written down, one not begun
        if any(r["session_id"] == "l2" for r in store.steer_queued()):
            break
        await asyncio.sleep(0.01)
    assert _sids(typed) == ["l1"]
    await d._steering_lanes().stop(0)       # the held one never finishes
    await asyncio.gather(press, held)
    await d._chief_saves_done()

    from dark_army_daemon.daemon import BobDaemon
    d2 = BobDaemon(sessions_path=tmp_path / "sessions2.json")
    d2._board = store
    _as_bob(d2, monkeypatch, {"main": "l1", "t2": "l2", "t3": "l3"})
    later = _typing(d2, monkeypatch)
    await d2.recover_actions()
    await d2.recover_steering()
    assert await _press(d2, phone, "cut", group="G") == (True, "answered 2")
    await d2._steering_lanes().drained()
    assert _sids(typed + later) == ["l1", "l2", "l3"]

    # A group of two, cut after the first: the lone one left is still typed.
    state = d2._chief_state()
    state["open_asks"] = [_ask_item("4", "l1", "Q4?"),
                          _ask_item("5", "l2", "Q5?")]
    state["delegations"].clear()
    real = d2._queue_answer_item

    async def dies(item, *args, **kw):
        if item["id"] == "5":
            raise asyncio.CancelledError
        return await real(item, *args, **kw)

    monkeypatch.setattr(d2, "_queue_answer_item", dies)
    with pytest.raises(asyncio.CancelledError):
        await _press(d2, phone, "two", group="G")
    await d2._chief_saves_done()
    d3 = BobDaemon(sessions_path=tmp_path / "sessions3.json")
    d3._board = store
    _as_bob(d3, monkeypatch, {"main": "l1", "t2": "l2", "t3": "l3"})
    last = _typing(d3, monkeypatch)
    state = d3._chief_state()
    state["open_asks"].append(_ask_item("6", "l3", "Joined since?"))
    nothing = (False, "nothing in that group can be answered together")
    assert await _press(d3, phone, "two", group="G") == (True, "answered 1")
    assert _sids(last) == ["l2"]
    assert [a["id"] for a in state["open_asks"]] == ["6"]
    # The Mac, and a new press, still need two.
    assert await d3.chief_queue_answer(group="G") == nothing
    assert await _press(d3, phone, "new", group="G") == nothing


@pytest.mark.asyncio
async def test_a_busy_leads_line_types_every_phone_answer_and_what_follows(
        daemon, monkeypatch, phones):
    d, _store = daemon
    gone, kept = phones
    state = _leads(d, monkeypatch, _ask_item("1", "l1", "First?"),
                   _ask_item("2", "l1", "Second?"),
                   _ask_item("3", "l1", "Third?"))
    typed: list = []
    held: list = []

    async def body(sid, text):
        held.append(set(state.get("taking", set())))
        typed.append(text)
        return True, ""

    monkeypatch.setattr(d, "_reply_to_session_now", body)
    ready = []
    monkeypatch.setattr(d, "_delegate_ready",
                        lambda sid, addressed=False: bool(ready))
    # Before the line's task starts: its two-second look costs nothing here.
    real_sleep = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda s: real_sleep(0))
    try:
        pressed = [
            await _press(d, gone, "a", ask_id="1", option=1),
            await _press(d, kept, "b", ask_id="2", text="  my own  "),
            await _press(d, kept, "c", ask_id="3", option=1)]
        assert all(ok and chief.HANDS_OVER in said for ok, said in pressed)
        d._delegate_queue("bob", "mission", "main", "the later hand-off",
                          "tab main")
        assert not typed
        assert chief._clean_entry(state["queued"]["main"][0])["device"] == gone
        ok, detail = d.unpair_device(gone)
        assert ok, detail
        ready.append(True)
        for _ in range(3000):
            if len(typed) == 3 and not state["queued"].get("main"):
                break
            state["delegations"].clear()          # the Lead finishes
            await real_sleep(0.001)
    finally:
        _cancel_lines(d)
    assert [("Second?" in typed[0] and "my own" in typed[0]),
            "Third?" in typed[1], "the later hand-off" in typed[2]] == [True] * 3
    assert not any("First?" in t for t in typed)
    assert held == [{"main"}] * 3
    told = "".join(state["lines"])
    assert steering.STEER_REMOVED_REFUSAL in told
    assert "ask the person again" in told and "hand it over again" not in told


@pytest.mark.asyncio
async def test_a_partly_refused_group_says_the_count_then_the_reason(
        daemon, monkeypatch, phones):
    """The phone reads this shape (`ReceiptLedger.queuePartialReason`)."""
    d, _store = daemon
    phone = phones[1]
    real_wait = d._steer_wait

    def short_when_held(entry):
        # Only the held lane runs out of time: a slow Mac fails no other.
        monkeypatch.setattr(steering, "STEER_REPLY_WAIT_SECONDS",
                            0.01 if entry.session_id == "l3" else 20)
        return real_wait(entry)

    monkeypatch.setattr(d, "_steer_wait", short_when_held)
    # A group needs two members, so two are refused and two asked again.
    _as_bob(d, monkeypatch, {"main": "l1", "t2": "l2", "t3": "l3", "t4": "l4"})
    state = d._chief_state()
    state["open_asks"] = [_ask_item(i, f"l{i}", f"Q{i}?") for i in "1234"]
    seen = _events(d, monkeypatch)
    refuse = {"l2", "l4"}
    typed = _typing(d, monkeypatch, refuse)
    gate, held = await held_lane(d, "l3")
    got = await _press(d, phone, "partly-1", group="G")
    assert got == (
        True, "answered 1; no terminal; 1 still waiting, not typed yet")
    assert [a["id"] for a in state["open_asks"]] == ["2", "4"]
    assert [p for n, p in seen if n == "queue_group_answered"] == [
        {"surface": "phone", "members": 4, "typed": 1, "waiting": 1,
         "refused": 2}]
    # The same press again is the recorded refusal; a new one types it.
    refuse.clear()
    assert await _press(d, phone, "partly-1", group="G") == (
        False, "no terminal")
    assert _sids(typed) == ["l1"]
    assert await _press(d, phone, "partly-2", group="G") == (
        True, "answered 2")
    assert _sids(typed) == ["l1", "l2", "l4"]
    # One that waits, with nothing refused: no "; ", which an iPhone reads as
    # a failed press.
    state["open_asks"] = [_ask_item("4", "l3", "Q4?"),
                          _ask_item("5", "l1", "Q5?")]
    state["delegations"].clear()
    assert await _press(d, phone, "partly-3", group="G") == (
        True, "answered 1, 1 still waiting, not typed yet")
    gate.set()
    await held
    await endings(d)


# --- card codes become card names (`plans/2026-12-22-queue-names-cards.md`) --

NAMED_ID = "3751d995" + "a" * 24
NAMED = ("A card agent's question goes to its Lead first, then the Chief "
         "Agent, then you")
SUMMARY = ("When an agent working on a card stops with a question, its Lead "
           "gets it first. Until then it reads with Bravo.")
ABOUT = (f"{NAMED}: When an agent working on a card stops with a question, "
         "its Lead gets it first.")
SEEN = ("The start queue is full at eight, so 3751d995 can't get in. "
        "What should we do?")
TAKE = ("Take one waiting card out: tell us which one, and 3751d995 goes in "
        "now.")
LEAVE = ("Leave 3751d995 in Backlog until step 1 of the redesign is "
         "finished.")
SCREENSHOT = (f"Two of the three are done.\n\n{chief.ASK_MARKER} {SEEN}\n"
              "1. Wait for a free place (recommended)\n"
              f"2. {TAKE}\n3. {LEAVE}\n")
SHOWN = SEEN.replace("3751d995", f'"{NAMED}"')


def _named_card(**kw):
    return {"id": NAMED_ID, "title": NAMED, "summary": SUMMARY,
            "column_name": "backlog", "project": "p", **kw}


async def _screenshot(d, monkeypatch, cards=None):
    await _asked(d, monkeypatch, l1=SCREENSHOT, l2="quiet")
    d._board_state = {"cards": [_named_card()] if cards is None else cards}
    return _by(d, session_id="l1")[0]


def _stored_card(store, ident, title, summary=""):
    made, detail = store.create({"title": title, "root": "/tmp/p",
                                 "project": "p", "summary": summary})
    assert made, detail
    store._conn.execute("UPDATE cards SET id = ? WHERE id = ?",
                        (ident, made["id"]))
    store._conn.commit()


async def _names_read(d):
    await asyncio.gather(*list(d.__dict__.get("_queue_name_tasks") or ()))


@pytest.mark.asyncio
async def test_the_screenshots_question_reads_with_the_cards_name(
        daemon, monkeypatch):
    d, _store = daemon
    item = await _screenshot(d, monkeypatch)
    wire = d.chief_asks_snapshot()[0]
    assert wire["question"] == SHOWN
    # The name and its explanation are split first, then the code is named.
    name, why = TAKE.split(": ", 1)
    assert [(o["label"], o["detail"]) for o in wire["options"]] == [
        ("Wait for a free place (recommended)", ""),
        (name, why.replace("3751d995", f'"{NAMED}"')),
        (LEAVE.replace("3751d995", f'"{NAMED}"'), "")]
    assert wire["about"] == ABOUT
    # The stored item keeps what the agent wrote.
    assert item["question"] == SEEN and "3751d995" in item["options"][1]["detail"]
    assert item["about"] == "Two of the three are done."
    awake = d.chief_queue_awake()[0]
    assert awake["question"] == SHOWN and item["question"] == SEEN
    saved = paths.CHIEF_QUEUE_PATH.read_text() if \
        paths.CHIEF_QUEUE_PATH.exists() else json.dumps([item])
    assert SHOWN not in saved


@pytest.mark.asyncio
async def test_the_small_line_without_a_card_keeps_its_words(
        daemon, monkeypatch):
    d, _store = daemon
    await _screenshot(d, monkeypatch, cards=[])
    wire = d.chief_asks_snapshot()[0]
    assert wire["question"] == SEEN
    assert wire["about"] == "Two of the three are done."


@pytest.mark.asyncio
async def test_the_items_own_card_names_the_small_line(daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    d._board_state = {"cards": [_named_card(summary="")]}
    ok, detail = d.chief_queue_file("bob", "Which first?", [], card_id=NAMED_ID)
    assert ok, detail
    assert d.chief_asks_snapshot()[0]["about"] == NAMED


@pytest.mark.asyncio
async def test_several_parts_and_a_finished_card_read_from_the_store(
        daemon, monkeypatch):
    d, store = daemon
    _as_bob(d, monkeypatch)
    _stored_card(store, NAMED_ID, NAMED, SUMMARY)
    publish = AsyncMock()
    monkeypatch.setattr(d, "_publish_board", publish)
    reads: list = []
    real = store.cards_by_codes
    monkeypatch.setattr(store, "cards_by_codes",
                        lambda codes: reads.append(list(codes)) or real(codes))
    parts = [{"header": "3751d995", "question": "Ship 3751d995?",
              "options": [{"label": "Ship 3751d995", "detail": "3751d995 goes"},
                          {"label": "Hold"}]},
             {"header": "Next", "question": "And then?",
              "options": [{"label": "Stop"}, {"label": "Go"}]}]
    ok, ident = d.chief_queue_file("bob", "", questions=parts)
    assert ok, ident
    await _names_read(d)
    publish.assert_awaited_once()
    wire = d.chief_asks_snapshot()[0]
    part = wire["questions"][0]
    assert part["question"] == f'Ship "{NAMED}"?'
    assert part["header"] == f'"{NAMED}"'
    assert part["options"][0] == {"label": f'Ship "{NAMED}"',
                                  "detail": f'"{NAMED}" goes'}
    assert wire["question"] == f'Ship "{NAMED}"?' and wire["about"] == ABOUT
    stored = d._chief_state()["open_asks"][0]
    assert stored["questions"][0]["question"] == "Ship 3751d995?"
    await d._chief_pass(1000.0)
    assert len(reads) == 1

    typed: list = []

    async def reply(sid, text):
        typed.append(text)
        return True, ""

    monkeypatch.setattr(d, "reply_to_session", reply)
    ok, detail = await d.chief_queue_answer(
        ask_id=ident, parts=[(1, ""), (2, "")])
    assert ok, detail
    assert "Ship 3751d995" in typed[0] and NAMED not in typed[0]


@pytest.mark.parametrize("answer", [{"option": 2}, {"text": "wait"}])
@pytest.mark.asyncio
async def test_an_answer_goes_back_in_the_original_words(
        daemon, monkeypatch, answer):
    d, _store = daemon
    item = await _screenshot(d, monkeypatch)
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    ok, detail = await d.chief_queue_answer(ask_id=item["id"], **answer)
    assert ok, detail
    sid, text = reply.await_args.args
    assert sid == "l1" and SEEN in text and NAMED not in text


@pytest.mark.asyncio
async def test_a_lead_withdraws_it_in_its_own_words(daemon, monkeypatch):
    d, _store = daemon
    await _screenshot(d, monkeypatch)
    d._agents_snapshot_cache = _rows(
        l1='Question withdrawn ("The start queue is full"): a place freed.',
        l2="quiet")
    await d._chief_pass(1020.0)
    assert not _by(d, session_id="l1")


@pytest.mark.asyncio
async def test_the_chief_may_quote_the_words_on_screen(daemon, monkeypatch):
    d, _store = daemon
    await _screenshot(d, monkeypatch)
    monkeypatch.setattr(d, "reply_to_session",
                        AsyncMock(return_value=(True, "")))
    ok, detail = await d.chief_delegate(
        "bob", "mission", "wait", tab="main", answers_question=SHOWN[:60])
    assert ok, detail
    assert not _by(d, session_id="l1")


@pytest.mark.parametrize("where", ["store", "board"])
@pytest.mark.asyncio
async def test_a_code_found_to_be_shared_loses_the_name_it_showed(
        daemon, monkeypatch, where):
    d, store = daemon
    await _screenshot(d, monkeypatch)
    assert d.chief_asks_snapshot()[0]["question"] == SHOWN
    twin = "3751d995" + "f" * 24
    if where == "store":
        _stored_card(store, NAMED_ID, NAMED, SUMMARY)
        _stored_card(store, twin, "Another card")
        monkeypatch.setattr(d, "_publish_board", AsyncMock())
        d.__dict__.pop("_card_names_read", None)
        await d._queue_names_read()
    else:
        d._board_state = {"cards": [_named_card(),
                                    _named_card(id=twin, title="Another")]}
    wire = d.chief_asks_snapshot()[0]
    assert wire["question"] == SEEN
    assert wire["about"] == "Two of the three are done."
    assert d._chat_card_context().names("3751d995") is None


@pytest.mark.asyncio
async def test_a_failed_publish_of_a_name_never_stops_the_pass(
        daemon, monkeypatch):
    d, store = daemon
    await _screenshot(d, monkeypatch, cards=[])
    _stored_card(store, NAMED_ID, NAMED, SUMMARY)
    d.__dict__.pop("_card_names_read", None)
    monkeypatch.setattr(d, "_publish_board",
                        AsyncMock(side_effect=RuntimeError("locked")))
    swept = AsyncMock()
    monkeypatch.setattr(d, "_permission_sweep", swept)
    await d._chief_pass(1020.0)
    swept.assert_awaited_once()
    assert d.chief_asks_snapshot()[0]["question"] == SHOWN


@pytest.mark.asyncio
async def test_a_question_is_gone_from_the_queue_while_it_is_being_routed(
        daemon, monkeypatch):
    """The phone reads an absent question as answered, and one that comes back
    on a later picture as asked again."""
    d, _store = daemon
    _as_bob(d, monkeypatch)
    d.chief_queue_file("bob", "What next?", [{"label": "Merge it"}])
    seen = []

    async def route(*_args):
        seen.append(d.chief_asks_snapshot())
        return False, "no terminal"

    monkeypatch.setattr(d, "reply_to_session", route)
    ok, _ = await d.chief_queue_answer(
        ask_id=d.chief_asks_snapshot()[0]["id"], option=1)
    assert ok is False
    assert seen == [[]]
    assert len(d.chief_asks_snapshot()) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["chief", "lead", "withdrawn", "restart"])
async def test_queued_ending_puts_the_question_back(daemon, monkeypatch,
                                                    case):
    d, store = daemon
    monkeypatch.setattr(steering, "STEER_REPLY_WAIT_SECONDS", 0.01)
    item = _ask_item("1", "l1" if case in ("lead", "withdrawn") else "bob")
    if case in ("chief", "restart"):
        item.update(source="chief", target="")
    state = _leads(d, monkeypatch, item)
    monkeypatch.setattr(d, "_delegate_free", lambda entry, **kw: True)
    lost = []
    d._observers.append(SimpleNamespace(
        on_answer_lost=lambda sid, why: lost.append((sid, why))))

    async def refused(sid, text):
        return False, "The terminal said no."

    monkeypatch.setattr(d, "_reply_to_session_now", refused)
    d._session_states[item["session_id"]] = {"state": "idle", "last_event": 0,
                                             "asked_since": False}
    route = lr.Route(card_id="c1", session_id=item["session_id"],
                     stage=lr.STAGE_PERSON, ask_id="1")
    if case in ("chief", "lead"):
        d._lead_routes["c1"] = route
        monkeypatch.setattr(d, "_lead_route_person_only", lambda r: "")
    d._agents_snapshot_cache = _rows(l1="quiet")
    if case == "restart":
        state["open_asks"] = []
        store.steer_enqueue({
            "session_id": "bob", "kind": "reply", "source": "mac",
            "action_id": "", "created_at": time.time() - 500,
            "payload": {"text": "x", "late": {
                "to": "queue", "item": item, "position": 0, "until": None,
                "surface": "mac", "pick": {"option": 1, "parts": 1}}}})
        await d.recover_steering()
    else:
        gate, held = await held_lane(d, item["session_id"])
        ok, detail = await d.chief_queue_answer(ask_id="1", option=1)
        assert (ok, detail) == (True, steering.STEER_QUEUED_NOTE)
        assert state["open_asks"] == [] and "1" in state["answering"]
        if case == "withdrawn":
            d._agents_snapshot_cache = _rows(
                l1='Question withdrawn ("Which?"): settled.')
            d._queue_withdrawals(state)
        elif case in ("chief", "lead"):
            assert route.stage != lr.STAGE_PERSON
        gate.set()
        await held
    await endings(d)
    assert "1" not in state["answering"]
    if case == "withdrawn":
        assert state["open_asks"] == [] and lost == []
        return
    assert [a["id"] for a in state["open_asks"]] == ["1"]
    assert lost == [(item["session_id"],
                     lost[0][1] if case == "restart" else
                     "The terminal said no.")]
    assert "l1" not in state["delegations"]
    if case in ("chief", "lead"):
        # One owner: the person, on the restored item.
        assert (route.stage, route.ask_id) == (lr.STAGE_PERSON, "1")
        assert not [e for e in d._chief_state()["lines"] if "c1" in e]
    if case == "lead":
        assert any("did not arrive" in n for n in state["held_notes"])
