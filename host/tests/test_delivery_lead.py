"""The Delivery Agent's tab (`delivery.py`, `daemon_factory.py`): one of it,
its own grant, read-only for the person, and its line to the Chief Agent."""

from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import (api_server, channel_server, chief,
                              daemon_factory, delivery, factory_flow as flow,
                              scout_agent, setting_asks)
from tests.test_chief_agent import _pool
from tests.test_mission_control import (  # noqa: F401 — fixtures
    _close_all, _enrol, _real_spawn, checkout, daemon)
from tests.test_mission_local import _ready

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def delivery_checkout(checkout):  # noqa: F811
    for name in ("delivery-lead-brief.md", "chief-agent-brief.md"):
        (checkout / "docs" / name).write_text(
            (REPO / "docs" / name).read_text())
    return checkout


@pytest.mark.asyncio
async def test_it_opens_once_with_its_own_brief_and_grant(
        daemon, delivery_checkout, monkeypatch):  # noqa: F811
    d, _store = daemon
    opened: list = []
    _enrol(monkeypatch, delivery_checkout)
    _real_spawn(monkeypatch, d, opened)
    try:
        await d.open_mission()
        _ready(d)
        ok, tab = await d.open_mission_tab(delivery=True)
        assert ok, tab
        argv = opened[-1]["argv"]
        assert argv[-1] == delivery.OPENING_PROMPT
        assert argv[argv.index("--agent") + 1] == delivery.AGENT_NAME
        assert argv[argv.index("--name") + 1] == "Delivery Agent"
        snap = d.mission_snapshot()
        entry = next(t for t in snap["tabs"] if t["id"] == tab)
        assert entry["delivery"] is True
        assert entry["chief"] is entry["support"] is False
        _ready(d)
        n = len(opened)
        assert await d.open_mission_tab(delivery=True) == (True, tab)
        assert len(opened) == n
        sid = entry["session_id"]
        assert d._is_delivery_session(sid)
        assert not d._is_chief_session(sid)
        assert not d._is_mission_session(sid), "none of the person's verbs"
        assert not d._may_start_directly(sid)
        assert not d._may_review_merge(sid)
        assert [p["tab"] for p in d._delegate_pool("delivery")] == [tab]
        assert tab not in [p["tab"] for t in ("mission", "support")
                           for p in d._delegate_pool(t)]
        assert d._rules_kind(d._rules_entry(tab)) == "delivery"
        assert d._question_owner(sid, "What now?") == "chief"
        handle = next(e["handle"] for e in d._mission_extras()
                      if e.get("delivery"))
        # The person's keys and words reach it, from either door.
        typed = []
        monkeypatch.setattr(d, "_steer_raw", lambda lane, run, *a: (
            typed.append(lane), (True, ""))[1])
        monkeypatch.setattr(d, "_steer", AsyncMock(return_value=(True, "")))
        assert d.terminal_stream_input(handle, b"do this\r") == (True, "")
        assert await d.terminal_input(sid, "", data=b"do this\r") == (True, "")
        assert typed == ["pty:" + handle] * 2
        assert await d.terminal_input(sid, "do this") == (True, "")
        assert await d.terminal_input(sid, "do this", from_phone=True) == (
            True, "")
        # Whose words they are is the door's record, and unknown is no.
        assert not d._person_wrote_last(sid)
        d._fast_prompted(sid, "person")
        assert not d._person_wrote_last(sid), "Dark Army's own opening line"
        d._fast_prompted(sid, "person")
        assert d._person_wrote_last(sid)
        d._fast_wrote(sid)
        assert not d._person_wrote_last(sid)
        # A turn the person started leaves nothing for the Chief Agent.
        d._fast_prompted(sid, "person")
        assert d._chief_answers(d._chief_state(), 1.0) == []
    finally:
        await _close_all(d)


def test_it_can_ask_nobody_and_writes_only_in_its_own_copies():
    denied = delivery.DISALLOWED_TOOLS
    assert "AskUserQuestion" in denied
    for verb in ("queue_ask", "delegate", "start_card", "review_merge",
                 "handoff_action", "fast_track", "done_card"):
        for name in channel_server.NAMES:
            assert f"mcp__{name}__{channel_server.tool_name(verb, name)}" \
                in denied
    assert delivery.FIX_TOOL not in denied
    grant = delivery.allowed_tools("/r")
    writes = [r for r in grant if r.startswith(("Edit", "Write"))]
    assert writes == ["Edit(//r/.worktrees/factory-*/**)",
                      "Write(//r/.worktrees/factory-*/**)"]
    assert not any("git" in r for r in grant)


def test_the_brief_tells_it_who_it_talks_to():
    text = " ".join((REPO / delivery.BRIEF_RELPATH).read_text().split())
    for words in ("The person may write to you here too", "is their word",
                  "Question for the Chief Agent:",
                  "Never commit, merge, push", "dark_army_factory_fix"):
        assert words in text
    chief_brief = (REPO / "docs/chief-agent-brief.md").read_text()
    assert 'target: "delivery"' in chief_brief


@pytest.mark.asyncio
async def test_a_persons_message_is_counted_without_its_words(daemon,  # noqa: F811
                                                              monkeypatch):
    d, _ = daemon
    monkeypatch.setattr(d, "_standing_session_ids",
                        lambda kind: {"dl"} if kind == "delivery" else {"sc"})
    seen = []
    monkeypatch.setattr(d, "track_event", lambda *a: seen.append(a))
    for sid, source, door in (("dl", "mac", True), ("sc", "phone", True),
                              ("dl", "mac", False), ("other", "mac", True)):
        d._steer_persons_words(SimpleNamespace(
            session_id=sid, source=source, from_door=door, kind="reply"),
            arrived=True)
    assert seen == [
        ("standing_agent_messaged", {"agent": "delivery", "surface": "mac"}),
        ("standing_agent_messaged", {"agent": "scout", "surface": "phone"})]


def test_opening_it_is_the_persons_and_the_switch_is_theirs_alone():
    cls = api_server.ApiServer
    assert "delivery_open" in cls.MISSION_ACTIONS
    assert "delivery_open" in cls.LAN_ACTIONS
    assert "delivery_open" in cls.REMOTE_ACTIONS
    assert "delivery_open" in cls.BOT_NEVER_ACTIONS
    for switch in ("set_factory_fixes", "set_deploy_repairs"):
        assert switch in setting_asks.HANDS_ONLY
        for door in (cls.LAN_ACTIONS, cls.REMOTE_ACTIONS):
            assert switch not in door


@pytest.mark.asyncio
async def test_a_hand_off_reaches_its_one_tab_uncleared(
        daemon, monkeypatch):  # noqa: F811
    d, _ = daemon
    _pool(d, monkeypatch, {"d1": "dl"}, {"dl": "sleeping"})
    pool = [{"tab": "d1", "session_id": "dl", "label": delivery.NAME}]
    monkeypatch.setattr(d, "_delegate_pool",
                        lambda t: pool if t == "delivery" else [])
    reply = AsyncMock(return_value=(True, ""))
    wrap = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    monkeypatch.setattr(d, "wrap_up_session", wrap)
    ok, detail = await d.chief_delegate("bob", "delivery", "why is it slow?",
                                        new_job=True)
    assert ok, detail
    assert reply.await_args.args[0] == "dl"
    assert "why is it slow?" in reply.await_args.args[1]
    assert not wrap.await_count


@pytest.mark.asyncio
async def test_a_hand_off_opens_it_when_it_is_not_running(
        daemon, monkeypatch):  # noqa: F811
    d, _ = daemon
    _pool(d, monkeypatch, {}, {})
    opened = AsyncMock(return_value=(True, "d1"))
    later: list = []
    monkeypatch.setattr(d, "open_mission_tab", opened)
    monkeypatch.setattr(d, "_delegate_later",
                        lambda *a, **k: later.append(a))
    ok, detail = await d.chief_delegate("bob", "delivery", "look at tests")
    assert ok, detail
    opened.assert_awaited_once_with(delivery=True)
    assert later and "d1" in later[0]


def test_the_words_of_a_hand_off_name_it():
    assert chief.who_of("delivery", "x") == "the Delivery Agent"
    assert "Lead Agents" not in chief.delegation_text("delivery", "hi")


def test_a_conversation_begun_under_an_old_name_wears_the_new_one(
        daemon, tmp_path):  # noqa: F811
    """An older Dark Army saved the tab's name and typed the opening."""
    d, _ = daemon
    for who, old, name in ((delivery, "Delivery Lead", d._delivery_row_name),
                           (scout_agent, "Scout", None)):
        flag = {who.TARGET: True}
        assert d._mission_tab_name({"name": old, **flag}) == who.TAB_NAME
        assert d._mission_tab_name({"name": "Mine", **flag}) == "Mine"
        assert d._mission_tab_name({"name": old}) == old
        for n, intro in enumerate((who.OPENING_INTRO, *who.LEGACY_INTROS)):
            path = tmp_path / f"{who.TARGET}-{n}.jsonl"
            path.write_text(json.dumps({"type": "user", "message": {
                "role": "user", "content": intro + ", then wait."}}) + "\n")
            row = (name("sid", str(path)) if name
                   else d._scout_row_name(str(path)))
            assert row == who.READY_NAME
    assert delivery.is_ours(delivery.LEGACY_INTROS[0] + ", then")


@pytest.mark.asyncio
async def test_a_line_waits_until_the_tab_is_free_and_goes_once(
        daemon, monkeypatch):  # noqa: F811
    d, _ = daemon
    entry = {"tab": "d1", "session_id": "dl", "label": delivery.NAME}
    free = [False]
    monkeypatch.setattr(d, "_delegate_pool", lambda t: [entry])
    monkeypatch.setattr(d, "_delegate_free", lambda e, addressed: free[0])
    monkeypatch.setattr(d, "_chief_session_id", lambda: "bob")
    send = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "_delegate_send", send)
    d._delivery_say("FACTORY one")
    d._delivery_say("FACTORY one")
    await d._flush_factory()
    send.assert_not_awaited()
    free[0] = True
    await d._flush_factory()
    await d._flush_factory()
    send.assert_awaited_once()
    assert send.await_args.args[:4] == ("bob", "dl", "delivery", "FACTORY one")


@pytest.mark.asyncio
async def test_a_stuck_step_goes_to_the_chief_when_it_is_not_open(
        daemon, monkeypatch):  # noqa: F811
    d, _ = daemon
    notes: list = []
    monkeypatch.setattr(d, "_delegate_pool", lambda t: [])
    monkeypatch.setattr(d, "_chief_session_id", lambda: "bob")
    monkeypatch.setattr(d, "_chief_note", notes.append)
    monkeypatch.setattr(d, "_chief_nudge", lambda: None)
    d._factory_tell("tests", {"available": True, "count": 3, "load": 130.0,
                              "typical": 1440.0}, 50.0)
    assert len(notes) == 1 and "130 hours of waiting" in notes[0]
    assert "not open" in notes[0]
    # A slowdown reaches him with no tab open, once, and waits while he is
    # closed.
    now = time.mktime((2026, 12, 20, 18, 0, 0, 0, 0, -1))
    ends = [now - 3 * 86400 - 3600 * n for n in range(12)] \
        + [now - 60 - 3600 * n for n in range(5)]
    facts = {
        "finished": [{"card_id": f"c{n}", "root": "/r/trains",
                      "finished_at": e} for n, e in enumerate(ends)],
        "attempts": {f"c{n}": [{"started_at": e - (60 if n < 12 else 180) * 60}]
                     for n, e in enumerate(ends)},
        "spans": {}}

    async def board(method, *a, **k):
        return facts if method == "lifecycle_insight_facts" else []

    open_ = [""]
    monkeypatch.setattr(d, "_board_call", board)
    monkeypatch.setattr(d, "_factory_save", AsyncMock())
    monkeypatch.setattr(d, "_chief_session_id", lambda: open_[0])
    events: list = []
    monkeypatch.setattr(d, "track_event", lambda *a: events.append(a))
    held = d._chief_state()["held_notes"]
    del held[:]
    await d._pace_look(now)
    assert held == [] and [e[0] for e in events] == ["project_slowdown_noted"]
    open_[0] = "bob"
    await d._pace_look(now + 60)
    await d._pace_look(now + 120)
    # Held, not gathered: a new session's first look does not clear it.
    held = d._chief_state()["held_notes"]
    assert len(held) == 1 and "trains: 3.0 h" in held[0]
    assert "Nothing was started." in held[0]
    # The round is cut where it is typed: whole lines, the rest counted.
    said = delivery.daily_text("x", [f"p{n}: " + "y" * 400 for n in range(8)]
                               + ["and 3 more"], d.MAX_REPLY_CHARS)
    assert len(said) <= d.MAX_REPLY_CHARS and said.endswith("y and 7 more") and "(4) p3" in said
    # A day that cannot be read sends none of yesterday's lines.
    facts["finished"] = [None]
    await d._pace_look(now + 86400)
    pace = d._factory_state()["pace"]
    assert pace["lines"] == [] and pace["day"] == "2026-12-21"


@pytest.mark.asyncio
async def test_one_look_publishes_the_worst_step_and_only_on_a_change(
        daemon, monkeypatch, tmp_path):  # noqa: F811
    d, _ = daemon
    now = time.time()
    runs = tmp_path / "suite-runs.jsonl"
    runs.write_text("\n".join(json.dumps(
        {"at": now - 60 * i, "wait_s": 3600, "code": 0}) for i in range(40)))
    monkeypatch.setattr(daemon_factory, "RUNS_PATH", runs)
    monkeypatch.setattr(daemon_factory, "LINE_FOLDER", tmp_path / "none")
    monkeypatch.setattr(daemon_factory.paths, "FACTORY_FIXES_PATH",
                        tmp_path / "fixes.json")
    monkeypatch.setattr(d, "_standing_facts",
                        AsyncMock(return_value={"known": True, "changes": []}))
    pushes: list = []
    monkeypatch.setattr(d, "_notify_board", lambda: pushes.append(1))
    assert d.factory_snapshot()["available"] is False
    await d._factory_look(now)
    snap = d.factory_snapshot()
    assert [s["id"] for s in snap["stations"] if s["worst"]] == ["tests"]
    assert snap["landing"] is False and pushes == [1]
    await d._factory_look(now + 1)
    assert pushes == [1]
    assert d._factory_state()["first_on"] == 0.0, "the switch is off"


def test_a_ticket_counts_only_while_its_program_lives(tmp_path):
    import os
    now = time.time()
    stamp = f"{int((now - 120) * 1e9):020d}"
    for name in (f"1-{stamp}-{os.getpid()}", f"{stamp}-99999999",
                 f".{stamp}-{os.getpid()}", "junk"):
        (tmp_path / name).write_text("")
    waits = daemon_factory.waiting_now(tmp_path, now)
    assert len(waits) == 1 and waits[0] == pytest.approx(120, abs=1)
    assert daemon_factory.waiting_now(tmp_path / "none", now) == []


def test_its_row_says_what_it_is_on():
    assert delivery.row_name("") == delivery.READY_NAME
    assert delivery.row_name("why are tests slow").startswith("[Delivery]: ")
    assert set(flow.CANDIDATES) <= set(flow.LABELS)
