"""Extra Lead Agents terminals — the Comm tab's + and its close.

`open_mission_tab` spawns one more of the same fixed session through the
checks `open_mission` makes (`_spawn_mission_terminal`), records it under
`extras` with a minted id, and `mission.tabs` publishes `{id, session_id,
alive}` — never a handle. `close_mission_tab` closes one by id with
`end_mission`'s identity re-check, and the main terminal is untouched by
either. Real `PtyHost` children, `test_mission_control.py`'s seams.
"""

import json

import pytest

from dark_army_daemon import daemon_board, mission
from tests.test_mission_control import (  # noqa: F401 — fixtures
    FORBIDDEN, _close_all, _enrol, _real_spawn, checkout, daemon)


def _ready(d):
    """Past the cooldown and the bind window, as a later press would be."""
    d._mission_attempt = 0.0
    d._adhoc_launches.clear()


@pytest.mark.asyncio
async def test_plus_opens_a_second_terminal_and_the_snapshot_lists_it(
        daemon, checkout, monkeypatch, tmp_path):
    d, _store = daemon
    opened: list = []
    _enrol(monkeypatch, checkout)
    _real_spawn(monkeypatch, d, opened)
    try:
        ok, main = await d.open_mission()
        assert ok, main
        _ready(d)
        ok, tab = await d.open_mission_tab()
        assert ok, tab
        assert len(opened) == 2
        assert opened[1]["name"] == mission.PTY_NAME
        assert d._mission["handle"] == main, "the main terminal is kept"
        snap = d.mission_snapshot()
        assert [t["id"] for t in snap["tabs"]] == [tab]
        assert all(set(t) == {"id", "session_id", "alive", "opened_at",
                              "name", "local_model", "support", "chief",
                              "delivery", "scout", "message_queue"}
                   for t in snap["tabs"])
        assert snap["tabs"][0]["name"] == "" and snap["main_name"] == ""
        assert not any(k in snap for k in FORBIDDEN)
        assert "handle" not in json.dumps(snap["tabs"])
        data = json.loads((tmp_path / "mission.json").read_text())
        assert data["extras"][0]["id"] == tab
        # A fresh main open keeps the extras.
        _ready(d)
        ok, _ = await d.open_mission()
        assert ok
        assert [e["id"] for e in d._mission["extras"]] == [tab]
    finally:
        await _close_all(d)


@pytest.mark.asyncio
async def test_close_takes_one_tab_and_leaves_main(daemon, checkout, monkeypatch):
    d, _store = daemon
    opened: list = []
    _enrol(monkeypatch, checkout)
    _real_spawn(monkeypatch, d, opened)
    try:
        ok, main = await d.open_mission()
        _ready(d)
        ok, tab = await d.open_mission_tab()
        assert ok, tab
        handle = d._mission["extras"][0]["handle"]
        ok, detail = await d.close_mission_tab(tab)
        assert ok, detail
        assert d._pty.get(handle) is None or d._pty.get(handle).exited
        assert d.mission_snapshot()["tabs"] == []
        assert d._pty.get(main) is not None and not d._pty.get(main).exited
        ok, detail = await d.close_mission_tab(tab)
        assert not ok and detail == daemon_board.MISSION_TAB_UNKNOWN_REFUSAL
    finally:
        await _close_all(d)


@pytest.mark.asyncio
async def test_the_extra_places_are_bounded(daemon, checkout, monkeypatch):
    d, _store = daemon
    opened: list = []
    _enrol(monkeypatch, checkout)
    _real_spawn(monkeypatch, d, opened)
    monkeypatch.setattr(daemon_board, "MAX_MISSION_TABS", 1)
    try:
        await d.open_mission()
        _ready(d)
        ok, _ = await d.open_mission_tab()
        assert ok
        _ready(d)
        ok, detail = await d.open_mission_tab()
        assert not ok and detail == daemon_board.MISSION_TABS_FULL_REFUSAL
    finally:
        await _close_all(d)


@pytest.mark.asyncio
async def test_a_lost_record_never_adopts_an_extra_tab_as_main(
        daemon, checkout, monkeypatch):
    d, _store = daemon
    opened: list = []
    _enrol(monkeypatch, checkout)
    _real_spawn(monkeypatch, d, opened)
    try:
        ok, main = await d.open_mission()
        _ready(d)
        ok, tab = await d.open_mission_tab()
        extra_handle = d._mission["extras"][0]["handle"]
        await d._pty.close(main)
        adopted = d._adopt_named_mission_terminal()
        assert adopted is None or adopted.handle != extra_handle
    finally:
        await _close_all(d)


@pytest.mark.asyncio
async def test_the_launcher_switch_refuses_a_tab(daemon):
    d, _store = daemon
    d.board_dispatch_enabled = False
    ok, detail = await d.open_mission_tab()
    assert not ok and "not allowed" in detail


@pytest.mark.asyncio
async def test_rename_names_a_tab_and_main_and_survives_a_fresh_main(
        daemon, checkout, monkeypatch, tmp_path):
    """Right-click Rename on the Mac: the name rides `mission.tabs[].name`
    and `mission.main_name` to both clients, is kept in the record, cleaned
    and capped, and `""` goes back to the numbered default."""
    d, _store = daemon
    opened: list = []
    _enrol(monkeypatch, checkout)
    _real_spawn(monkeypatch, d, opened)
    try:
        ok, _main = await d.open_mission()
        _ready(d)
        ok, tab = await d.open_mission_tab()
        assert ok, tab
        ok, kept = await d.rename_mission_tab(tab, "  review\nrun\x07  ")
        assert ok and kept == "review run"
        ok, kept = await d.rename_mission_tab("main", "chief " + "x" * 40)
        assert ok and len(kept) == mission.TAB_NAME_MAX
        snap = d.mission_snapshot()
        assert snap["tabs"][0]["name"] == "review run"
        assert snap["main_name"] == kept
        data = json.loads((tmp_path / "mission.json").read_text())
        assert data["extras"][0]["name"] == "review run"
        # A fresh main terminal keeps both names.
        _ready(d)
        ok, _ = await d.open_mission()
        assert ok
        snap = d.mission_snapshot()
        assert snap["main_name"] == kept
        assert snap["tabs"][0]["name"] == "review run"
        # Clearing goes back to the default; an unknown tab is refused.
        ok, _ = await d.rename_mission_tab(tab, "")
        assert ok and d.mission_snapshot()["tabs"][0]["name"] == ""
        ok, detail = await d.rename_mission_tab("nope", "x")
        assert not ok and detail == daemon_board.MISSION_TAB_UNKNOWN_REFUSAL
    finally:
        await _close_all(d)


def test_rename_is_on_the_panel_route_and_both_phone_tuples():
    """Chosen for the phone on 3 Dec 2026 (`test_phone_parity_verbs.py`)."""
    from dark_army_daemon.api_server import ApiServer
    assert "mission_tab_rename" in ApiServer.MISSION_ACTIONS
    assert "mission_tab_rename" in ApiServer.LAN_ACTIONS
    assert "mission_tab_rename" in ApiServer.REMOTE_ACTIONS
