"""How the Chief Agent picks a Lead (21 Dec 2026, three root-caused bugs):

1. A Lead whose turn has ended but which watches something in the background
   (a merge watch: its bucket reads `running`) counts as free for an
   untargeted hand-off, and is typed to as it is — never `/clear`ed, which
   would cut the watch off.
2. A hand-off too long for the delegate's terminal (Dark Army's own lines
   included) is refused at once with the real limit, never accepted and then
   dropped at the terminal ("Too long — 2000 characters max"), and the
   channel never cuts it.
3. Self-balancing lines: every Lead busy and four open, an untargeted
   hand-off joins the shortest line, untied; a free Lead takes untied work
   from a busy Lead's line and the Chief Agent gets one ⇄ line naming both; a tied line
   (a relay, a follow-up) stays put. Each tab's line rides `mission.tabs`,
   and every hand-off result ends with each Lead's state.
"""

from __future__ import annotations

import asyncio
import time
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import channel_server, chief
from dark_army_daemon.daemon import BobDaemon
from tests.test_chief_agent import _pool
from tests.test_mission_control import checkout, daemon  # noqa: F401 — fixtures


def _fast(monkeypatch):
    real_sleep = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda s: real_sleep(0))


async def _until(cond, tries: int = 20000):
    for _ in range(tries):
        if cond():
            return
        await asyncio.sleep(0)
    raise AssertionError("condition never held")


def _stop_lines(d):
    for task in list(d._chief_state().get("queue_tasks", {}).values()):
        task.cancel()


# --- 1: a Lead watching in the background is free -----------------------------


@pytest.mark.asyncio
async def test_a_lead_only_watching_in_the_background_takes_untargeted_work(
        daemon, monkeypatch):
    d, _ = daemon
    # Every Lead's bucket reads running; Bravo's turn is over, parked on a
    # background merge watch.
    tabs = {"main": "l1", "b": "l2", "c": "l3", "e": "l4"}
    _pool(d, monkeypatch, tabs, {s: "running" for s in tabs.values()},
          names={"l2": "LA Bravo: Review and merge"})
    d._session_states["l2"] = {"state": "working", "turn_parked_at": 3.0}
    reply = AsyncMock(return_value=(True, ""))
    wrap = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    monkeypatch.setattr(d, "wrap_up_session", wrap)
    ok, detail = await d.chief_delegate("bob", "mission", "fix the bug")
    assert ok, detail
    assert reply.await_args.args[0] == "l2"
    assert not wrap.await_count, "a background watch is never cleared away"
    assert "keeps running" in detail and "busy" not in detail.split(".")[0]


@pytest.mark.asyncio
async def test_an_idle_lead_is_preferred_to_one_watching_in_the_background(
        daemon, monkeypatch):
    d, _ = daemon
    tabs = {"main": "l1", "b": "l2"}
    _pool(d, monkeypatch, tabs, {"l1": "running", "l2": "sleeping"})
    d._session_states["l1"] = {"state": "working", "turn_parked_at": 3.0}
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    ok, _ = await d.chief_delegate("bob", "mission", "do X")
    assert ok and reply.await_args.args[0] == "l2"


@pytest.mark.asyncio
async def test_a_lead_genuinely_working_is_still_busy(daemon, monkeypatch):
    d, _ = daemon
    _pool(d, monkeypatch, {"main": "l1"}, {"l1": "running"})
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    monkeypatch.setattr(d, "open_mission_tab",
                        AsyncMock(return_value=(False, "no")))
    ok, _ = await d.chief_delegate("bob", "mission", "do X")
    assert not ok and not reply.await_count


# --- 2: too long is refused at send time, with the real limit -----------------


def test_the_room_is_what_fits_beside_dark_armys_own_lines():
    assert chief.DELIVERY_CHARS == BobDaemon.MAX_REPLY_CHARS
    for target in chief.DELEGATES:
        room = chief.message_room(target)
        assert len(chief.delegation_text(target, "x" * room)) \
            == chief.DELIVERY_CHARS
        assert channel_server.DELEGATE_MESSAGE_CHARS <= room
    schema = channel_server.DELEGATE_TOOL["inputSchema"]["properties"]
    assert "cards" in channel_server.DELEGATE_TOOL["inputSchema"]["required"]
    assert schema["message"]["maxLength"] == channel_server.DELEGATE_MESSAGE_CHARS
    assert str(channel_server.DELEGATE_MESSAGE_CHARS) in \
        channel_server.DELEGATE_TOOL["description"]


@pytest.mark.asyncio
async def test_a_hand_off_too_long_for_the_terminal_is_refused_at_once(
        daemon, monkeypatch):
    d, _ = daemon
    _pool(d, monkeypatch, {"main": "l1"}, {"l1": "running"})
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    room = chief.message_room("mission")
    long = "word " * ((room // 5) + 40)
    # Named and busy: it used to be queued, then refused at the terminal
    # where nobody read it.
    ok, detail = await d.chief_delegate("bob", "mission", long, tab="main")
    assert not ok and str(room) in detail and str(len(long.strip())) in detail
    assert not d._chief_state().get("queued", {}).get("main")
    assert not reply.await_count
    # One that fits is taken whole.
    ok, _ = await d.chief_delegate("bob", "mission", "y" * room, tab="main")
    assert ok
    _stop_lines(d)


def test_the_channel_never_cuts_a_long_message(monkeypatch):
    server = channel_server.ChannelServer.__new__(channel_server.ChannelServer)
    server.port = 1
    server.secret = "s"
    sent = {}

    def call(msg):
        sent.update(msg)
        return {"ok": False, "detail": "too long"}
    monkeypatch.setattr(server, "call_daemon", call, raising=False)
    server._call_delegate({"target": "mission", "message": "z" * 2500,
                           "cards": []})
    assert len(sent["message"]) == 2500


# --- 3: self-balancing lines --------------------------------------------------


@pytest.mark.asyncio
async def test_every_lead_busy_joins_the_shortest_line_untied(
        daemon, monkeypatch):
    d, _ = daemon
    tabs = {"main": "l1", "b": "l2", "c": "l3", "e": "l4"}
    _pool(d, monkeypatch, tabs, {s: "running" for s in tabs.values()})
    monkeypatch.setattr(d, "reply_to_session", AsyncMock(return_value=(True, "")))
    state = d._chief_state()
    for tab in ("main", "b", "e"):
        state.setdefault("queued", {})[tab] = [
            {"text": "old", "at": 9e9, "conv": tabs[tab], "target": "mission",
             "label": f"tab {tab}", "tied": True}]
    ok, detail = await d.chief_delegate("bob", "mission", "new work")
    assert ok and "shortest line" in detail and "tab c" in detail
    entry = state["queued"]["c"][0]
    assert entry["tied"] is False and "new work" in entry["text"]
    assert "Leads now:" in detail and "1 waiting" in detail
    _stop_lines(d)


@pytest.mark.asyncio
async def test_a_free_lead_takes_untied_work_from_a_busy_line(
        daemon, monkeypatch):
    d, _ = daemon
    tabs = {"main": "l1", "b": "l2"}
    cats = {"l1": "running", "l2": "running"}
    _pool(d, monkeypatch, tabs, cats)
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    monkeypatch.setattr(chief, "MAX_LEAD_AGENTS", 2)
    events = []
    monkeypatch.setattr(d, "track_event",
                        lambda e, p=None, **kw: events.append((e, p)))
    _fast(monkeypatch)
    ok, _ = await d.chief_delegate("bob", "mission", "relay for main",
                                   tab="main")
    assert ok
    # Untied work waiting behind it in main's line (it joined it as the
    # shortest while Bravo was busy too).
    ok, _ = d._delegate_queue("bob", "mission", "main",
                              chief.delegation_text("mission", "untied work"),
                              "tab main", tied=False)
    assert ok
    # Bravo finishes; main stays busy.
    cats["l2"] = "sleeping"
    await _until(lambda: reply.await_count >= 1)
    assert reply.await_args.args[0] == "l2"
    assert "untied work" in reply.await_args.args[1]
    line = d._chief_state()["queued"].get("main") or []
    assert [e["tied"] for e in line] == [True], "the relay stays put"
    notes = [ln for ln in d._chief_state()["lines"] if ln.startswith("\u21c4")]
    assert len(notes) == 1 and "tab b" in notes[0] and "tab main" in notes[0]
    assert ("chief_line_balanced", {"count": 1}) in events
    _stop_lines(d)


@pytest.mark.asyncio
async def test_a_tied_line_is_never_taken_by_another_lead(daemon, monkeypatch):
    d, _ = daemon
    tabs = {"main": "l1", "b": "l2"}
    _pool(d, monkeypatch, tabs, {"l1": "running", "l2": "sleeping"})
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    _fast(monkeypatch)
    ok, _ = await d.chief_delegate("bob", "mission", "the person picked 2",
                                   tab="main")
    assert ok
    for _ in range(50):
        await asyncio.sleep(0)
    assert not reply.await_count
    assert len(d._chief_state()["queued"]["main"]) == 1
    _stop_lines(d)


def test_an_older_file_reads_every_waiting_line_as_tied():
    got = chief._clean_entry({"text": "x", "at": 1.0, "conv": "s"})
    assert got["tied"] is True
    assert chief._clean_entry({"text": "x", "tied": False})["tied"] is False


def test_each_tabs_line_rides_the_mission_snapshot(daemon, monkeypatch):
    d, _ = daemon
    state = d._chief_state()
    state.setdefault("queued", {})["t2"] = [
        {"text": chief.delegation_text("mission", "build the thing"),
         "at": 1.0, "conv": "l2", "target": "mission", "label": "Bravo",
         "tied": False}]
    got = d._chief_line_details([("main", "l1"), ("t2", "l2")])
    assert got["main"] is None
    q = got["t2"]
    assert set(q) == {"headline", "items", "more_line"}
    assert q["headline"] == "1 hand-off waiting"
    item = q["items"][0]
    assert set(item) == {"group", "label", "status", "excerpt", "why"}
    assert item["excerpt"] == "build the thing"
    assert "whichever Lead is free first" in item["status"]
    # And it is on the snapshot itself.
    monkeypatch.setattr(d, "_mission_tabs_snapshot", lambda: [
        {"id": "t2", "session_id": "l2", "alive": True}])
    snap = d.mission_snapshot()
    assert snap["tabs"][0]["message_queue"]["headline"] == "1 hand-off waiting"
    assert "main_message_queue" in snap


def test_the_leads_states_line():
    assert chief.lead_states_line([("Alpha", "working, 2 waiting"),
                                   ("Bravo", "free")]) == \
        "Leads now: Alpha working, 2 waiting \u00b7 Bravo free"
    assert chief.lead_states_line([]) == ""


def test_a_leads_agent_row_lists_its_waiting_hand_offs(daemon, monkeypatch):
    d, _ = daemon
    d._mission = {"session_id": "l1"}
    monkeypatch.setattr(d, "_mission_extras", lambda: [])
    d._chief_state().setdefault("queued", {})["main"] = [
        {"text": chief.delegation_text("mission", "merge the cards"),
         "at": 1.0, "conv": "l1", "target": "mission", "label": "Alpha",
         "tied": True}]
    assert set(d._chief_waiting_by_session()) == {"l1"}
    q = chief.line_detail(d._chief_waiting_by_session()["l1"], {
        "headline": "1 waiting to be typed",
        "items": [{"group": "waiting", "label": "A reply from the Mac",
                   "status": "waiting its turn", "excerpt": "hi", "why": ""}],
        "more_line": ""})
    assert q["headline"] == "1 hand-off waiting \u00b7 1 waiting to be typed"
    assert [i["excerpt"] for i in q["items"]] == ["merge the cards", "hi"]
    assert "this Lead to finish" in q["items"][0]["status"]


# --- a held line says why ------------------------------------------------------


@pytest.mark.asyncio
async def test_the_states_line_and_the_item_name_the_reason(daemon,
                                                            monkeypatch):
    d, _ = daemon
    _pool(d, monkeypatch, {"main": "l1"}, {"l1": "running"})
    state = d._chief_state()
    at = time.time() - 600
    state.setdefault("queued", {})["main"] = [
        {"text": "old", "at": at, "conv": "l1", "target": "mission",
         "label": "tab main", "tied": True}]
    state.setdefault("holds", {})["main"] = {"why": "loop", "since": at}
    assert "1 waiting (oldest 10 min, waiting in a loop)" in \
        d._delegate_states("mission")
    item = d._chief_line_details([("main", "l1")])["main"]["items"][0]
    assert item["why"] == "Held 10 min: waiting in a loop"
