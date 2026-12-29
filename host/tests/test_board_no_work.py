# host/tests/test_board_no_work.py
"""A refinement that finds nothing to plan: `dark_army_nothing_to_plan`,
`BoardStore.flag_no_work`, the Needs you rung, and Delete closing the planning
terminal.

The tool resolves its card exactly as `attach_plan_by_session`'s refinement
rung does and writes one field, `no_work_note`; the card stays in Prep and is
published `needs_you`. Delete of such a card closes its refine session's
terminal first and is the one exemption from the live-run refusal.
"""

import sqlite3

import pytest

from dark_army_daemon import board as board_mod
from dark_army_daemon import board_queue
from dark_army_daemon import channel_server as cs
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon


@pytest.fixture
def daemon(tmp_path):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    try:
        yield d, store
    finally:
        store.close()


def _make(store, **kw):
    fields = {"title": "do the thing", "project": "bob", "root": "/tmp",
              "prompt": "go", "tool": "claude", "summary": "s"}
    fields.update(kw)
    card, detail = store.create(fields)
    assert card is not None, detail
    return card


def _refine(store, card, sid="planner-1", state="live"):
    store.update(card["id"], {"refine_session_id": sid, "refine_state": state})


# --- the store ------------------------------------------------------------------


def test_the_column_exists_and_defaults_empty(daemon):
    _, store = daemon
    card = _make(store)
    assert store.get(card["id"])["no_work_note"] == ""


def test_an_old_database_gains_the_column_with_its_default(tmp_path):
    path = tmp_path / "old.db"
    store = BoardStore(path)
    store.connect()
    card = _make(store)
    store.close()
    conn = sqlite3.connect(path)
    conn.execute("ALTER TABLE cards DROP COLUMN no_work_note")
    conn.commit()
    conn.close()
    reopened = BoardStore(path)
    reopened.connect()
    try:
        assert reopened.get(card["id"])["no_work_note"] == ""
    finally:
        reopened.close()


def test_the_create_and_alter_spellings_agree():
    create = "no_work_note TEXT NOT NULL DEFAULT ''"
    assert create in board_mod._SCHEMA
    assert ("no_work_note", "TEXT NOT NULL DEFAULT ''") in \
        BoardStore._ADDED_COLUMNS["cards"]


def test_the_column_is_single_writer_and_revised():
    assert board_mod.SINGLE_WRITER["no_work_note"] == "flag_no_work"
    assert "no_work_note" in board_mod.REVISED_COLUMNS
    assert "no_work_note" not in BoardStore._WRITABLE


def test_flag_no_work_writes_the_note_and_moves_nothing(daemon):
    _, store = daemon
    card = _make(store)
    _refine(store, card)
    before = store.get(card["id"])
    got, detail = store.flag_no_work(card["id"], "planner-1", "  fixed by abc  ")
    assert got is not None, detail
    assert got["no_work_note"] == "fixed by abc"
    assert got["column_name"] == "prep"
    assert got["plan_path"] == ""
    assert got["refine_session_id"] == "planner-1"
    assert got["refine_state"] == "live"
    assert got["revision"] == before["revision"] + 1


def test_flag_no_work_refuses_a_stranger_an_empty_note_and_a_card_out_of_prep(daemon):
    _, store = daemon
    card = _make(store)
    _refine(store, card)
    assert store.flag_no_work(card["id"], "other", "x")[0] is None
    assert store.flag_no_work(card["id"], "", "x")[0] is None
    assert store.flag_no_work(card["id"], "planner-1", "   ")[0] is None
    store.update(card["id"], {"column_name": "backlog"})
    got, _ = store.flag_no_work(card["id"], "planner-1", "x")
    assert got is None
    assert store.get(card["id"])["no_work_note"] == ""


def test_the_note_clears_on_refine_again_and_on_leaving_prep(daemon):
    _, store = daemon
    card = _make(store)
    _refine(store, card)
    store.flag_no_work(card["id"], "planner-1", "fixed")
    store.update(card["id"], {"refine_state": "dispatching"})
    assert store.get(card["id"])["no_work_note"] == ""
    store.flag_no_work(card["id"], "planner-1", "fixed")
    store.update(card["id"], {"column_name": "backlog"})
    assert store.get(card["id"])["no_work_note"] == ""


def test_a_surface_cannot_write_the_note_through_update(daemon):
    _, store = daemon
    card = _make(store)
    got, detail = store.update(card["id"], {"no_work_note": "forged"})
    assert got is None
    assert store.get(card["id"])["no_work_note"] == ""


# --- needs_you ------------------------------------------------------------------


def test_needs_you_for_a_prep_card_with_a_note_only():
    prep = {"column_name": "prep", "no_work_note": "fixed"}
    assert board_queue.needs_you(prep) is True
    assert board_queue.needs_you({"column_name": "prep", "no_work_note": ""}) is False
    assert board_queue.needs_you(
        {"column_name": "backlog", "no_work_note": "fixed"}) is False


def test_the_in_progress_rule_is_unchanged():
    ended = {"column_name": "in_progress", "session_id": "s", "link_state": "ended"}
    assert board_queue.needs_you(ended) is True
    assert board_queue.needs_you(dict(ended, link_state="live"), set()) is True
    assert board_queue.needs_you(dict(ended, session_id="")) is False


@pytest.mark.asyncio
async def test_the_published_card_says_needs_you(daemon):
    d, store = daemon
    card = _make(store)
    _refine(store, card)
    store.flag_no_work(card["id"], "planner-1", "fixed")
    mine = [c for c in d._build_board_state()["cards"]
            if c["id"] == card["id"]]
    assert mine and mine[0]["needs_you"] is True
    assert mine[0]["no_work_note"] == "fixed"
    assert mine[0]["no_work_due"] is True


# --- the daemon verb --------------------------------------------------------------


@pytest.mark.asyncio
async def test_nothing_to_plan_resolves_the_refined_card(daemon):
    d, store = daemon
    card = _make(store)
    _refine(store, card)
    got, detail = await d.nothing_to_plan_by_session("planner-1", "already fixed")
    assert got is not None, detail
    assert store.get(card["id"])["no_work_note"] == "already fixed"
    assert store.get(card["id"])["column_name"] == "prep"


@pytest.mark.asyncio
async def test_nothing_to_plan_does_not_need_a_live_refine_state(daemon):
    """The registry may evict a planner waiting on a long test and the
    reconcile writes `ended`; the binding is the identity."""
    d, store = daemon
    card = _make(store)
    _refine(store, card, state="ended")
    got, detail = await d.nothing_to_plan_by_session("planner-1", "already fixed")
    assert got is not None, detail


@pytest.mark.asyncio
async def test_nothing_to_plan_fails_closed(daemon):
    d, store = daemon
    one = _make(store, title="one")
    two = _make(store, title="two")
    assert (await d.nothing_to_plan_by_session("", "x"))[0] is None
    assert (await d.nothing_to_plan_by_session("stranger", "x"))[0] is None
    _refine(store, one)
    _refine(store, two)
    got, detail = await d.nothing_to_plan_by_session("planner-1", "x")
    assert got is None and "more than one" in detail
    # A hand-run session that merely authored a card has no authored rung here.
    store.update(two["id"], {"refine_session_id": "", "refine_state": ""})
    store.update(one["id"], {"refine_session_id": "", "refine_state": ""})
    authored = _make(store, author="hand-run")
    got, _ = await d.nothing_to_plan_by_session("hand-run", "x")
    assert got is None
    assert store.get(authored["id"])["no_work_note"] == ""


@pytest.mark.asyncio
async def test_nothing_to_plan_refuses_a_card_no_longer_in_prep(daemon):
    d, store = daemon
    card = _make(store)
    _refine(store, card)
    store.update(card["id"], {"column_name": "backlog",
                              "refine_session_id": "planner-1"})
    got, detail = await d.nothing_to_plan_by_session("planner-1", "x")
    assert got is None and "Prep" in detail


@pytest.mark.asyncio
async def test_an_unattributable_port_flags_nothing(daemon):
    d, store = daemon
    card = _make(store)
    _refine(store, card)
    reply = await d._handle_board_no_work_request(
        {"type": "board_no_work_request", "port": 51000, "reason": "x"})
    assert reply["ok"] is False and "which session" in reply["detail"]
    assert store.get(card["id"])["no_work_note"] == ""


# --- the channel tool ---------------------------------------------------------------


def _server():
    import io
    return cs.ChannelServer(stdin=io.StringIO(), stdout=io.StringIO())


def test_the_tool_has_one_reason_property_and_no_card_or_session_id():
    schema = cs.NOTHING_TOOL["inputSchema"]
    assert cs.NOTHING_TOOL["name"] == "dark_army_nothing_to_plan"
    assert list(schema["properties"]) == ["reason"]
    assert schema["properties"]["reason"]["maxLength"] == 1000
    assert schema["required"] == ["reason"]


def test_the_tool_rides_beside_attach_plan_for_claude_and_codex():
    for host in (cs.HOST_CLAUDE, cs.HOST_CODEX):
        names = [t["name"] for t in cs.tools_for_host(host)]
        assert names.index("dark_army_nothing_to_plan") \
            == names.index("dark_army_attach_plan") + 1


def test_the_call_carries_the_port_and_the_reason(monkeypatch):
    server = _server()
    server.port = 51000
    sent = {}
    monkeypatch.setattr(server, "call_daemon",
                        lambda msg: sent.update(msg) or {"ok": True, "title": "t"})
    result = server.call_tool({"name": "dark_army_nothing_to_plan",
                               "arguments": {"reason": "already  fixed"}})
    assert result["isError"] is False
    assert sent["type"] == "board_no_work_request"
    assert sent["port"] == 51000 and sent["reason"] == "already fixed"
    assert "card_id" not in sent and "session_id" not in sent


def test_an_empty_reason_is_an_error_and_a_silent_daemon_too(monkeypatch):
    server = _server()
    assert server.call_tool({"name": "dark_army_nothing_to_plan",
                             "arguments": {}})["isError"] is True
    monkeypatch.setattr(server, "call_daemon", lambda msg: None)
    result = server.call_tool({"name": "dark_army_nothing_to_plan",
                               "arguments": {"reason": "x"}})
    assert result["isError"] is True


# --- Delete ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_delete_closes_the_planning_terminal_then_deletes(daemon, monkeypatch):
    d, store = daemon
    card = _make(store)
    _refine(store, card)
    store.flag_no_work(card["id"], "planner-1", "fixed")
    closed = []

    async def fake_close(sid, **kw):
        closed.append((sid, kw))
        return True, ""

    monkeypatch.setattr(d, "_close_session_terminal", fake_close)
    ok, detail = await d.delete_card(card["id"])
    assert ok, detail
    assert closed == [("planner-1", {"check_stopped": False})]
    assert store.get(card["id"]) is None


@pytest.mark.asyncio
async def test_a_refused_close_still_lets_the_person_delete(daemon, monkeypatch):
    d, store = daemon
    card = _make(store)
    _refine(store, card)
    store.flag_no_work(card["id"], "planner-1", "fixed")

    async def refuse(sid, **kw):
        return False, "no pid"

    monkeypatch.setattr(d, "_close_session_terminal", refuse)
    ok, _ = await d.delete_card(card["id"])
    assert ok and store.get(card["id"]) is None


@pytest.mark.asyncio
async def test_every_other_live_card_keeps_the_refusal_and_closes_nothing(daemon, monkeypatch):
    d, store = daemon
    card = _make(store)
    _refine(store, card)  # a live planning run, but no note
    closed = []

    async def fake_close(sid, **kw):
        closed.append(sid)
        return True, ""

    monkeypatch.setattr(d, "_close_session_terminal", fake_close)
    ok, detail = await d.delete_card(card["id"])
    assert (ok, detail) == (False, board_mod.LIVE_RUN_DELETE_REFUSAL)
    assert closed == []
    assert store.get(card["id"]) is not None


@pytest.mark.asyncio
async def test_a_build_run_on_a_flagged_card_still_refuses(daemon, monkeypatch):
    d, store = daemon
    card = _make(store)
    _refine(store, card)
    store.flag_no_work(card["id"], "planner-1", "fixed")
    store.update(card["id"], {"link_state": "live", "session_id": "builder"})

    async def fake_close(sid, **kw):
        raise AssertionError("must not close a build run's terminal")

    monkeypatch.setattr(d, "_close_session_terminal", fake_close)
    ok, detail = await d.delete_card(card["id"])
    assert (ok, detail) == (False, board_mod.LIVE_RUN_DELETE_REFUSAL)


def test_the_store_exemption_is_opt_in(daemon):
    _, store = daemon
    card = _make(store)
    _refine(store, card)
    store.flag_no_work(card["id"], "planner-1", "fixed")
    assert store.delete(card["id"]) == (False, board_mod.LIVE_RUN_DELETE_REFUSAL)
    assert store.delete(card["id"], no_work_ok=True)[0] is True
