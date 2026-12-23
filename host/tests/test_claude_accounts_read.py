"""Other apps on this Mac ask which Claude account to use: the pure order
(`launch_accounts.caller_accounts`), the daemon's composition
(`claude_accounts_read`) and the loopback-only `GET /api/claude-accounts`
(`docs/launch-accounts.md`, *Other apps on this Mac ask which account*)."""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import time
import urllib.error
import urllib.request

import pytest
import pytest_asyncio

from dark_army_daemon import api_server as api_mod
from dark_army_daemon import launch_accounts as la
from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.daemon import BobDaemon
from tests.free_ports import free_port

PORT = free_port()
NOW = 1_000_000.0
MAIN_DIR = "/Users/test/.claude"
FAR = NOW + 3600


def _acc(acc_id, ready=True, folder=None):
    return {"id": acc_id, "label": f"Label {acc_id}", "ready": ready,
            "config_dir": folder or f"/accts/{acc_id}", "managed": True,
            "status": "current"}


def _r(five=None, seven=None, five_reset=FAR, seven_reset=FAR):
    return {"five_hour_pct": five, "five_hour_resets_at": five_reset,
            "seven_day_pct": seven, "seven_day_resets_at": seven_reset,
            "seen_at": 1.0}


def _call(accounts, readings, *, choice="auto", five=90.0, seven=97.0,
          enabled=True):
    return la.caller_accounts(
        accounts, readings, enabled=enabled, choice=choice, ceiling=five,
        seven_day_ceiling=seven, main_dir=MAIN_DIR, now=NOW)


def _ids(rows):
    return [r["id"] for r in rows]


def _rooms(rows):
    return {r["id"]: r["room"] for r in rows}


# --- the pure order ---------------------------------------------------------------


def test_switch_off_lists_nothing():
    assert _call([_acc("a")], {}, enabled=False) == []


def test_main_only_is_main_alone():
    rows = _call([], {"main": _r(10, 10)})
    assert rows == [{"id": "main", "config_dir": MAIN_DIR, "room": True}]


def test_automatic_with_room_keeps_main_then_registered_order():
    rows = _call([_acc("a"), _acc("b")], {"main": _r(10, 10)})
    assert _ids(rows) == ["main", "a", "b"]
    assert all(r["room"] for r in rows)


def test_main_at_the_five_hour_threshold_lists_the_ready_account_first():
    rows = _call([_acc("a")], {"main": _r(90, 10), "a": _r(5, 5)})
    assert _ids(rows) == ["a", "main"]
    assert _rooms(rows) == {"a": True, "main": False}


def test_main_at_the_seven_day_threshold_alone_does_the_same():
    rows = _call([_acc("a")], {"main": _r(10, 97), "a": _r(5, 5)})
    assert _ids(rows) == ["a", "main"]
    assert _rooms(rows)["main"] is False


def test_the_persons_own_thresholds_are_honoured():
    readings = {"main": _r(85, 10), "a": _r(5, 5)}
    assert _ids(_call([_acc("a")], readings, five=90.0)) == ["main", "a"]
    assert _ids(_call([_acc("a")], readings, five=80.0)) == ["a", "main"]


def test_a_passed_reset_reads_room():
    readings = {"main": _r(99, 99, five_reset=NOW - 1, seven_reset=NOW - 1)}
    rows = _call([_acc("a")], readings)
    assert _ids(rows)[0] == "main"
    assert _rooms(rows)["main"] is True


def test_an_account_with_no_reading_has_room_in_walk_order():
    rows = _call([_acc("a"), _acc("b")], {})
    assert _ids(rows) == ["main", "a", "b"]
    assert all(r["room"] for r in rows)


def test_a_not_ready_account_is_absent():
    rows = _call([_acc("a", ready=False), _acc("b")], {"main": _r(95, 5)})
    assert _ids(rows) == ["b", "main"]


def test_full_accounts_sort_behind_the_ones_with_room_stably():
    readings = {"main": _r(95, 5), "a": _r(95, 5), "b": _r(5, 5),
                "c": _r(5, 5)}
    rows = _call([_acc("a"), _acc("b"), _acc("c")], readings)
    assert _ids(rows) == ["b", "c", "main", "a"]
    assert _rooms(rows) == {"b": True, "c": True, "main": False, "a": False}


def test_pinned_with_room_is_first():
    rows = _call([_acc("a"), _acc("b")], {"a": _r(5, 5)}, choice="b")
    assert _ids(rows)[0] == "b"
    assert sorted(_ids(rows)) == ["a", "b", "main"]


def test_pinned_near_its_limit_is_still_first_with_no_room():
    rows = _call([_acc("a")], {"a": _r(95, 5), "main": _r(5, 5)}, choice="a")
    assert rows[0] == {"id": "a", "config_dir": "/accts/a", "room": False}
    assert _ids(rows) == ["a", "main"]


def test_pinned_not_ready_puts_main_first():
    rows = _call([_acc("a", ready=False), _acc("b")], {}, choice="a")
    assert _ids(rows) == ["main", "b"]


def test_choice_main_with_main_full_keeps_main_first_then_the_others():
    rows = _call([_acc("a")], {"main": _r(95, 5), "a": _r(5, 5)},
                 choice="main")
    assert _ids(rows) == ["main", "a"]
    assert _rooms(rows) == {"main": False, "a": True}


def test_every_account_full_lists_main_first_all_without_room():
    readings = {"main": _r(95, 5), "a": _r(95, 5), "b": _r(5, 99)}
    rows = _call([_acc("a"), _acc("b")], readings)
    assert _ids(rows) == ["main", "a", "b"]
    assert not any(r["room"] for r in rows)


def test_each_entry_has_exactly_three_keys():
    for row in _call([_acc("a")], {"main": _r(95, 5)}):
        assert set(row) == {"id", "config_dir", "room"}
        assert isinstance(row["room"], bool)


def test_main_dir_is_the_one_passed_and_others_are_their_own():
    rows = {r["id"]: r for r in _call([_acc("a", folder="/x/y")], {})}
    assert rows["main"]["config_dir"] == MAIN_DIR
    assert rows["a"]["config_dir"] == "/x/y"


def test_the_schema_constant_is_one():
    assert la.CALLER_SCHEMA == 1


# --- the daemon -------------------------------------------------------------------


def _daemon(ledger=None, choice="auto", accounts=("ab12",)):
    daemon = BobDaemon(headless=True)
    daemon.launch_accounts_enabled = True
    daemon.launch_accounts = [
        {"id": a, "label": f"Work {a}", "config_dir": f"/accts/{a}",
         "managed": True, "status": "current"} for a in accounts]
    daemon._account_ledger = ledger if ledger is not None else {
        a: {"seen_at": 1.0} for a in accounts}
    daemon.launch_account_choice = choice
    return daemon


def _led(five, seven):
    """A ledger row: the remembered reading plus `seen_at`."""
    reading = {"five_hour_pct": five, "five_hour_resets_at": time.time() + 86400,
               "received_at": 1.0}
    if seven is not None:
        reading.update(seven_day_pct=seven, seven_day_resets_at=time.time() + 86400)
    return {"seen_at": 1.0, "reading": reading}


class _Tracker:
    def __init__(self):
        self.calls = []

    def track(self, event, props=None, **kw):
        self.calls.append((event, dict(props or {})))


def _tracked(daemon):
    tracker = _Tracker()
    daemon.analytics = lambda: tracker
    return tracker


def test_the_daemon_with_the_switch_off_answers_empty():
    daemon = BobDaemon(headless=True)
    _tracked(daemon)
    assert daemon.claude_accounts_read() == {
        "schema": 1, "enabled": False, "accounts": []}


def test_the_daemon_on_names_main_by_its_real_folder(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    daemon = _daemon()
    _tracked(daemon)
    body = daemon.claude_accounts_read()
    assert body["schema"] == 1 and body["enabled"] is True
    rows = {r["id"]: r for r in body["accounts"]}
    assert rows["main"]["config_dir"] == os.path.realpath(
        str(home / ".claude"))
    assert rows["ab12"]["config_dir"] == "/accts/ab12"


def test_a_raising_readings_getter_answers_the_off_shape():
    daemon = _daemon()
    tracker = _tracked(daemon)

    def boom(now=None):
        raise RuntimeError("no")

    daemon.launch_account_readings = boom
    assert daemon.claude_accounts_read() == {
        "schema": 1, "enabled": False, "accounts": []}
    assert tracker.calls[-1][1]["first"] == "off"


_SCENARIOS = {
    "automatic_room": ({"ab12": {"seen_at": 1.0}}, "auto"),
    "main_full": ({"main": _led(95, None), "ab12": _led(5, None)}, "auto"),
    "pinned": ({"ab12": {"seen_at": 1.0}}, "ab12"),
    "pinned_not_ready": ({}, "ab12"),
    "main_chosen": ({"ab12": {"seen_at": 1.0}}, "main"),
    "all_full": ({"main": _led(99, None), "ab12": _led(99, None)}, "auto"),
}


@pytest.mark.parametrize("name", sorted(_SCENARIOS))
def test_the_first_entry_is_the_account_a_launch_would_use(name):
    ledger, choice = _SCENARIOS[name]
    daemon = _daemon(ledger=dict(ledger), choice=choice)
    _tracked(daemon)
    body = daemon.claude_accounts_read()
    launch, _reason = daemon._launch_account_for("claude")
    assert body["accounts"][0]["id"] == launch["id"]


# --- the route --------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _no_fleet_snapshot(monkeypatch):
    monkeypatch.setattr(BobDaemon, "_schedule_agents_push", lambda self: None)


@pytest_asyncio.fixture
async def server(tmp_path, monkeypatch):
    monkeypatch.setattr(api_mod, "API_TOKEN_PATH", tmp_path / "api-token")
    monkeypatch.setattr(api_mod, "ensure_state_dir", lambda: tmp_path)
    daemon = _daemon(ledger={
        "main": _led(92, 3), "ab12": _led(4, None)})
    _tracked(daemon)
    srv = ApiServer(daemon, port=PORT)
    await srv.start()
    try:
        yield srv, daemon
    finally:
        await srv.stop()


def _fetch(path, method="GET", headers=None):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}",
                                 method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, resp.read(), dict(resp.headers)
    except urllib.error.HTTPError as err:
        return err.code, err.read(), dict(err.headers)


async def _raw(request: bytes) -> bytes:
    reader, writer = await asyncio.open_connection("127.0.0.1", PORT)
    try:
        writer.write(request)
        await writer.drain()
        return await asyncio.wait_for(reader.readuntil(b"\r\n"), timeout=30)
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass


@pytest.mark.asyncio
async def test_route_main_at_the_five_hour_threshold_returns_the_other_folder_first(server):
    status, body, _ = await asyncio.to_thread(_fetch, "/api/claude-accounts")
    assert status == 200
    data = json.loads(body)
    assert data["enabled"] is True
    assert data["accounts"][0]["config_dir"] == "/accts/ab12"
    assert data["accounts"][0]["room"] is True
    assert data["accounts"][-1]["id"] == "main"
    assert data["accounts"][-1]["room"] is False


@pytest.mark.asyncio
async def test_route_needs_no_token_and_answers_the_daemons_dict(server):
    _, daemon = server
    daemon.claude_accounts_read = lambda now=None: {
        "schema": 1, "enabled": False, "accounts": []}
    status, body, _ = await asyncio.to_thread(_fetch, "/api/claude-accounts")
    assert status == 200
    assert json.loads(body) == {"schema": 1, "enabled": False, "accounts": []}


@pytest.mark.asyncio
async def test_route_ignores_a_query_string(server):
    status, body, _ = await asyncio.to_thread(
        _fetch, "/api/claude-accounts?x=1")
    assert status == 200 and json.loads(body)["schema"] == 1


@pytest.mark.asyncio
async def test_route_refuses_a_rebound_host(server):
    head = await _raw(b"GET /api/claude-accounts HTTP/1.1\r\n"
                      b"Host: evil.com\r\n\r\n")
    assert b"403" in head
    head = await _raw(b"GET /api/claude-accounts HTTP/1.1\r\n"
                      b"Host: localhost\r\n\r\n")
    assert b"200" in head


@pytest.mark.asyncio
async def test_route_sends_no_cors_header_even_with_an_origin(server):
    status, _, headers = await asyncio.to_thread(
        _fetch, "/api/claude-accounts",
        headers={"Origin": "http://evil.example"})
    assert status == 200
    assert not any(k.lower() == "access-control-allow-origin"
                   for k in headers)


@pytest.mark.asyncio
async def test_route_a_post_is_not_found(server):
    status, _, _ = await asyncio.to_thread(
        _fetch, "/api/claude-accounts", "POST")
    assert status == 404


@pytest.mark.asyncio
async def test_route_a_daemon_without_the_method_is_not_found(server):
    srv, daemon = server
    daemon.claude_accounts_read = None
    resp = srv._route(api_mod._Request(
        "GET", "/api/claude-accounts", "", {}, b""))
    assert resp[0] == 404


# --- the door absence -------------------------------------------------------------


def test_the_read_is_on_no_door_list():
    for coll in (ApiServer.LAN_ACTIONS, ApiServer.REMOTE_ACTIONS,
                 api_mod.SESSION_READS, api_mod.SESSION_ACTIONS,
                 api_mod._OMITTABLE_SECTIONS, api_mod._LOOPBACK_ONLY_SECTIONS):
        for name in ("claude_accounts", "/api/claude-accounts"):
            assert name not in coll


def test_neither_phone_door_names_the_read():
    for fn in (ApiServer._lan_home, ApiServer._remote_run):
        text = inspect.getsource(fn)
        assert "claude-accounts" not in text
        assert "claude_accounts" not in text


@pytest.mark.asyncio
async def test_state_carries_no_claude_accounts_key(server):
    srv, _ = server
    assert not any("claude_accounts" in k for k in srv.state())


# --- no secrets -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_answer_carries_no_label_reading_or_token(server):
    srv, _ = server
    status, body, _ = await asyncio.to_thread(_fetch, "/api/claude-accounts")
    text = body.decode()
    assert status == 200
    for banned in ("label", "Work ab12", "pct", "reset", "seen_at", "status",
                   "managed", "remote_control", "@", "token"):
        assert banned not in text, banned
    if srv.session_token:
        assert srv.session_token not in text


# --- analytics --------------------------------------------------------------------


def test_each_answer_tracks_one_event_with_closed_properties():
    daemon = _daemon(ledger={
        "main": _led(95, None), "ab12": _led(5, None)})
    tracker = _tracked(daemon)
    daemon.claude_accounts_read()
    assert len(tracker.calls) == 1
    event, props = tracker.calls[0]
    assert event == "claude_accounts_read"
    assert props == {"first": "other", "listed": 2, "room": 1}


def test_the_switch_off_answer_tracks_off():
    daemon = BobDaemon(headless=True)
    tracker = _tracked(daemon)
    daemon.claude_accounts_read()
    assert tracker.calls == [("claude_accounts_read",
                              {"first": "off", "listed": 0, "room": 0})]


def test_main_first_tracks_main():
    daemon = _daemon()
    tracker = _tracked(daemon)
    daemon.claude_accounts_read()
    event, props = tracker.calls[0]
    assert props["first"] == "main"
    assert all(isinstance(props[k], int) for k in ("listed", "room"))
    assert not any("/" in str(v) for v in props.values())


def test_a_polling_caller_is_counted_once_a_minute(monkeypatch):
    from dark_army_daemon import daemon_board as db
    clock = [1000.0]
    monkeypatch.setattr(db.time, "monotonic", lambda: clock[0])
    daemon = _daemon()
    tracker = _tracked(daemon)
    for _ in range(50):
        daemon.claude_accounts_read()
    assert len(tracker.calls) == 1
    clock[0] += db.CLAUDE_ACCOUNTS_TRACK_SECONDS
    daemon.claude_accounts_read()
    assert len(tracker.calls) == 2


def test_a_change_of_first_is_counted_at_once(monkeypatch):
    from dark_army_daemon import daemon_board as db
    monkeypatch.setattr(db.time, "monotonic", lambda: 1000.0)
    daemon = _daemon()
    tracker = _tracked(daemon)
    daemon.claude_accounts_read()
    daemon.launch_accounts_enabled = False
    daemon.claude_accounts_read()
    assert [c[1]["first"] for c in tracker.calls] == ["main", "off"]
