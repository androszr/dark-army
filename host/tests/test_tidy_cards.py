# host/tests/test_tidy_cards.py
"""Lead Agents tidying the board at the person's word.

`dark_army_tidy_cards` removes cards and sets their priority score. Its
bounds are the daemon's: only Lead Agents may call it, only cards in
Prep or Backlog with nothing running, starting or planning on them, and a
removal is the person's own `delete_card` (which also refuses a card holding a
queue place; a score on a queued card is allowed and re-places it). It is never pre-approved,
so each call is a person's press on the permission prompt.
"""
import pytest

from dark_army_daemon import channel_server as cs
from dark_army_daemon import mission
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

MISSION = "mission-session"


def _board_daemon(tmp_path, monkeypatch, caller=MISSION):
    daemon = BobDaemon(headless=True)
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    daemon._board = store
    monkeypatch.setattr(daemon, "mission_snapshot",
                        lambda: {"session_id": MISSION})

    async def fresh(port):
        return caller

    monkeypatch.setattr(daemon, "_board_request_session_fresh", fresh)
    return daemon, store


def _card(store, title, column="prep", **extra):
    card, _ = store.create({"title": title, "project": "bob",
                            "column_name": column, "tool": "claude", **extra})
    return card


def _tidy(daemon, remove=(), priority=None):
    return daemon._handle_board_tidy_request(
        {"type": "board_tidy_request", "port": 51000,
         "remove": list(remove), "priority": dict(priority or {})})


@pytest.mark.asyncio
async def test_it_removes_and_rescores_prep_and_backlog_cards(
        tmp_path, monkeypatch):
    daemon, store = _board_daemon(tmp_path, monkeypatch)
    try:
        gone = _card(store, "stale idea")
        kept = _card(store, "worth doing", column="backlog")
        reply = await _tidy(daemon, remove=[gone["id"][:8]],
                            priority={kept["id"]: 91})
        assert reply["ok"] is True
        assert (reply["removed"], reply["rescored"], reply["refused"]) == (1, 1, 0)
        assert store.get(gone["id"]) is None
        assert str(store.get(kept["id"])["priority"]) == "91"
        assert "stale idea" in reply["detail"]
    finally:
        store.close()


@pytest.mark.asyncio
async def test_only_mission_control_may_tidy(tmp_path, monkeypatch):
    daemon, store = _board_daemon(tmp_path, monkeypatch, caller="some-worker")
    try:
        card = _card(store, "x")
        reply = await _tidy(daemon, remove=[card["id"]])
        assert reply["ok"] is False
        assert "Lead Agents" in reply["detail"]
        assert store.get(card["id"]) is not None
    finally:
        store.close()


@pytest.mark.asyncio
async def test_a_mission_control_tab_may_tidy(tmp_path, monkeypatch):
    # A second Comm conversation (`open_mission_tab`) is Lead Agents
    # too; only the main terminal used to pass, so a tab was refused.
    daemon, store = _board_daemon(tmp_path, monkeypatch, caller="tab-session")
    monkeypatch.setattr(daemon, "mission_snapshot", lambda: {
        "session_id": MISSION,
        "tabs": [{"id": "a1b2c3d4", "session_id": "tab-session", "alive": True}]})
    try:
        card = _card(store, "x")
        reply = await _tidy(daemon, remove=[card["id"]])
        assert reply["ok"] is True
        assert store.get(card["id"]) is None
        assert daemon._is_mission_session("tab-session") is True
        assert daemon._is_mission_session("some-worker") is False
        assert daemon._is_mission_session("") is False
    finally:
        store.close()


@pytest.mark.asyncio
async def test_an_unattributable_call_is_refused(tmp_path, monkeypatch):
    daemon, store = _board_daemon(tmp_path, monkeypatch, caller="")
    try:
        card = _card(store, "x")
        assert (await _tidy(daemon, remove=[card["id"]]))["ok"] is False
        assert store.get(card["id"]) is not None
    finally:
        store.close()


@pytest.mark.asyncio
async def test_cards_outside_prep_and_backlog_or_with_a_run_are_refused(
        tmp_path, monkeypatch):
    daemon, store = _board_daemon(tmp_path, monkeypatch)
    try:
        done = _card(store, "finished", column="done")
        running = _card(store, "running", column="in_progress")
        refining = _card(store, "planning")
        store.update(refining["id"], {"refine_state": "live"})
        reply = await _tidy(daemon, remove=[done["id"], running["id"],
                                            refining["id"]],
                            priority={done["id"]: 10})
        assert reply["ok"] is True
        assert (reply["removed"], reply["rescored"], reply["refused"]) == (0, 0, 4)
        for card in (done, running, refining):
            assert store.get(card["id"]) is not None
    finally:
        store.close()


@pytest.mark.asyncio
async def test_short_ambiguous_unknown_and_out_of_range_are_refused(
        tmp_path, monkeypatch):
    daemon, store = _board_daemon(tmp_path, monkeypatch)
    try:
        card = _card(store, "x")
        reply = await _tidy(daemon, remove=[card["id"][:5], "f" * 32],
                            priority={card["id"]: 101})
        assert (reply["removed"], reply["rescored"], reply["refused"]) == (0, 0, 3)
        assert store.get(card["id"]) is not None
        cards = [{"id": "abcdef0011"}, {"id": "abcdef0022"}]
        hit, why = daemon._tidy_resolve(cards, "abcdef00")
        assert hit is None and "more than one" in why
    finally:
        store.close()


@pytest.mark.asyncio
async def test_a_card_removed_is_not_rescored_in_the_same_call(
        tmp_path, monkeypatch):
    daemon, store = _board_daemon(tmp_path, monkeypatch)
    try:
        card = _card(store, "x")
        reply = await _tidy(daemon, remove=[card["id"]],
                            priority={card["id"]: 50})
        assert (reply["removed"], reply["rescored"], reply["refused"]) == (1, 0, 1)
    finally:
        store.close()


def test_the_channel_clamps_before_the_daemon():
    remove, priority = cs.ChannelServer._tidy_args({
        "remove": ["  abcdefgh  ", "abcdefgh", "", 7] + ["x" * 80],
        "priority": {"a1": 40, "a2": "55", "a3": 101, "a4": True, "a5": "x"}})
    assert remove == ["abcdefgh", "7", "x" * 64]
    assert priority == {"a1": 40, "a2": 55}
    assert cs.ChannelServer._tidy_args({"remove": "nope"}) == ([], {})


def test_the_tool_is_claude_only_and_never_pre_approved():
    claude = [t["name"] for t in cs.tools_for_host(cs.HOST_CLAUDE)]
    codex = [t["name"] for t in cs.tools_for_host(cs.HOST_CODEX)]
    assert "dark_army_tidy_cards" in claude
    assert "dark_army_tidy_cards" not in codex
    rules = " ".join(mission.allowed_tools("/tmp/checkout"))
    assert "tidy_cards" not in rules


def _queued(store, title, stamp, priority):
    card = _card(store, title, column="backlog", priority=str(priority))
    got, detail = store.update(card["id"], {"queue_state": "queued",
                                            "queued_at": stamp})
    assert got is not None, detail
    return got


@pytest.mark.asyncio
async def test_a_queued_backlog_card_is_rescored_and_moves_ahead_of_lower_scores(
        tmp_path, monkeypatch):
    daemon, store = _board_daemon(tmp_path, monkeypatch)
    try:
        _queued(store, "a", 10.0, 40)
        _queued(store, "b", 20.0, 30)
        last = _queued(store, "c", 30.0, 20)
        reply = await _tidy(daemon, priority={last["id"]: 90})
        assert reply["ok"] is True
        assert (reply["removed"], reply["rescored"], reply["refused"]) == (0, 1, 0)
        assert str(store.get(last["id"])["priority"]) == "90"
        assert store.queued_cards("bob")[0]["id"] == last["id"]
    finally:
        store.close()


@pytest.mark.asyncio
async def test_removing_a_queued_card_is_still_refused(tmp_path, monkeypatch):
    daemon, store = _board_daemon(tmp_path, monkeypatch)
    try:
        card = _queued(store, "waiting", 10.0, 20)
        reply = await _tidy(daemon, remove=[card["id"]])
        assert (reply["removed"], reply["rescored"], reply["refused"]) == (0, 0, 1)
        assert "queued to start" in reply["detail"]
        assert store.get(card["id"])["queue_state"] == "queued"
    finally:
        store.close()


@pytest.mark.asyncio
async def test_a_running_or_refining_card_is_refused_a_rescore(
        tmp_path, monkeypatch):
    daemon, store = _board_daemon(tmp_path, monkeypatch)
    try:
        running = _card(store, "running", column="backlog")
        store.update(running["id"], {"session_id": "s1"})
        refining = _card(store, "planning", column="backlog")
        store.update(refining["id"], {"refine_state": "live"})
        reply = await _tidy(daemon, priority={running["id"]: 50,
                                              refining["id"]: 50})
        assert (reply["rescored"], reply["refused"]) == (0, 2)
    finally:
        store.close()
