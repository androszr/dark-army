"""The last hour of the Mac's vitals — `machine_vitals.VitalsHistory` and the
loopback-only `GET /api/vitals-history` the dashboard's charts poll.

The ring is tabled directly; the daemon's append is driven on a bare object
the way `test_machine_vitals` drives `_vitals_refresh`; the endpoint is
fetched off a real loopback server, and a rebound Host is refused.
"""

from __future__ import annotations

import asyncio
import json
import types
import urllib.request

import pytest
import pytest_asyncio

from dark_army_daemon import api_server as api_mod
from dark_army_daemon import daemon as daemon_mod
from dark_army_daemon import machine_vitals as mv
from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.daemon import BobDaemon
from tests.free_ports import free_port

PORT = free_port()


def _sample(ts, cpu=40):
    return {"ts": ts, "cpu_pct": cpu, "ram_pct": 50, "ping_ms": 10,
            "online": True, "percent": None, "source": ""}


# --- the ring ---------------------------------------------------------------------


def test_the_ring_keeps_one_hour_by_age():
    ring = mv.VitalsHistory()
    for ts in range(0, 7200 + 1, 15):
        ring.append(_sample(ts))
    rows = ring.samples()
    assert rows[-1]["ts"] == 7200
    assert rows[0]["ts"] == 7200 - 3600
    assert all(a["ts"] < b["ts"] for a, b in zip(rows, rows[1:]))


def test_the_ring_is_capped_by_count():
    ring = mv.VitalsHistory(seconds=10_000, max_samples=5)
    for ts in range(10):
        ring.append(_sample(ts))
    assert [r["ts"] for r in ring.samples()] == [5, 6, 7, 8, 9]


def test_the_default_cap_holds_an_hour_of_readings():
    assert mv.HISTORY_MAX_SAMPLES * mv.VITALS_INTERVAL >= mv.HISTORY_SECONDS


def test_a_sleep_gap_drops_the_stale_hour():
    ring = mv.VitalsHistory()
    ring.append(_sample(0))
    ring.append(_sample(15))
    ring.append(_sample(5000))
    assert [r["ts"] for r in ring.samples()] == [5000]


def test_a_clock_stepped_back_starts_again():
    ring = mv.VitalsHistory()
    ring.append(_sample(100))
    ring.append(_sample(50))
    assert [r["ts"] for r in ring.samples()] == [50]


def test_samples_are_copies():
    ring = mv.VitalsHistory()
    ring.append(_sample(1))
    ring.samples()[0]["cpu_pct"] = 99
    assert ring.samples()[0]["cpu_pct"] == 40


def test_snapshot_shape():
    ring = mv.VitalsHistory()
    ring.append(_sample(1))
    snap = ring.snapshot()
    assert snap["interval_s"] == 15
    assert snap["samples"] == [_sample(1)]


def test_history_sample_takes_the_battery_when_there_is_one():
    reading = mv.compose(40, 50, 12)
    power = {"available": True, "present": True, "percent": 81,
             "source": "ac", "charge": "charging"}
    row = mv.history_sample(reading, power, 1234.9)
    assert row == {"ts": 1234, "cpu_pct": 40, "gpu_pct": None, "ram_pct": 50, "ping_ms": 10,
                   "online": True, "percent": 81, "source": "ac",
                   "chip_c": None, "fan_rpm": []}
    desktop = {"available": True, "present": False, "source": "ac"}
    assert mv.history_sample(reading, desktop, 1)["percent"] is None
    assert mv.history_sample(reading, desktop, 1)["source"] == ""
    assert mv.history_sample(reading, None, 1)["percent"] is None


def test_offline_is_kept_as_a_null_round_trip():
    row = mv.history_sample(mv.compose(40, 50, None), {}, 1)
    assert row["ping_ms"] is None
    assert row["online"] is False


def test_history_sample_takes_the_sensors():
    reading = mv.compose(40, 50, 12)
    row = mv.history_sample(reading, None, 1,
                            sensors={"chip_c": 98, "fan_rpm": [4950, None]})
    assert row["chip_c"] == 98
    assert row["fan_rpm"] == [4950, None]


def test_the_vitals_section_never_carries_the_sensors():
    section = mv.compose(40, 50, 12)
    assert "chip_c" not in section and "fan_rpm" not in section
    assert "chip_c" not in mv.reading_of(
        mv.history_sample(section, None, 1, sensors={"chip_c": 9, "fan_rpm": [0]}))


def test_restore_keeps_good_sensor_figures_and_drops_bad_ones():
    ring = mv.VitalsHistory()
    ring.restore([
        {"ts": 100, "chip_c": 71, "fan_rpm": [0, None, 4950]},
        {"ts": 115, "chip_c": "71", "fan_rpm": [1.5]},
        {"ts": 130, "chip_c": True, "fan_rpm": [1] * 9},
        {"ts": 145, "fan_rpm": "4950"},
    ], now=200)
    rows = ring.samples()
    assert [r["chip_c"] for r in rows] == [71, None, None, None]
    assert [r["fan_rpm"] for r in rows] == [[0, None, 4950], [], [], []]


# --- the daemon -------------------------------------------------------------------


def _bare():
    obj = types.SimpleNamespace()
    obj._vitals_refresh = types.MethodType(
        daemon_mod.BobDaemon._vitals_refresh, obj)
    obj.vitals_history_snapshot = types.MethodType(
        daemon_mod.BobDaemon.vitals_history_snapshot, obj)
    return obj


def test_an_empty_hour_before_the_first_read():
    assert _bare().vitals_history_snapshot() == {"interval_s": 15,
                                                 "samples": []}


def test_each_read_appends_one_sample_and_a_memo_hit_appends_none(monkeypatch):
    monkeypatch.setattr(mv, "read", lambda **k: mv.compose(40, 50, 20))
    d = _bare()
    d._power = {"available": True, "present": True, "percent": 90,
                "source": "battery"}
    d._vitals_refresh()
    d._vitals_refresh()          # inside the interval: the memo, no read
    rows = d.vitals_history_snapshot()["samples"]
    assert len(rows) == 1
    assert rows[0]["percent"] == 90
    assert rows[0]["source"] == "battery"
    d._vitals_at -= mv.VITALS_INTERVAL + 1
    d._vitals_wall -= mv.VITALS_INTERVAL + 1
    d._vitals_refresh()
    assert len(d.vitals_history_snapshot()["samples"]) == 2


def test_a_raising_read_appends_nothing(monkeypatch):
    def boom(**k):
        raise RuntimeError("no")

    monkeypatch.setattr(mv, "read", boom)
    d = _bare()
    d._vitals_refresh()
    assert d.vitals_history_snapshot()["samples"] == []


class _Reader:
    def __init__(self, result=None):
        self.result = result or {"chip_c": 71, "fan_rpm": [4950, 5350]}

    def read(self):
        return dict(self.result)


def _again(d):
    d._vitals_at -= mv.VITALS_INTERVAL + 1
    d._vitals_wall -= mv.VITALS_INTERVAL + 1
    d._vitals_refresh()


def _tracked(d):
    sent = []
    d.analytics = lambda: types.SimpleNamespace(
        track=lambda name, props=None: sent.append((name, props)))
    return sent


def test_each_sample_carries_the_sensors(monkeypatch):
    monkeypatch.setattr(mv, "read", lambda **k: mv.compose(40, 50, 20))
    d = _bare()
    d._sensor_reader = _Reader()
    d._vitals_refresh()
    row = d.vitals_history_snapshot()["samples"][0]
    assert row["chip_c"] == 71
    assert row["fan_rpm"] == [4950, 5350]
    assert "chip_c" not in d._vitals and "fan_rpm" not in d._vitals


def test_a_raising_sensor_reader_keeps_the_other_readings(monkeypatch):
    monkeypatch.setattr(mv, "read", lambda **k: mv.compose(40, 50, 20))

    class Boom:
        def read(self):
            raise RuntimeError("no")

    d = _bare()
    d._sensor_reader = Boom()
    d._vitals_refresh()
    row = d.vitals_history_snapshot()["samples"][0]
    assert row["cpu_pct"] == 40
    assert row["chip_c"] is None and row["fan_rpm"] == []


def test_the_sensor_event_is_sent_once_after_the_second_reading(monkeypatch):
    monkeypatch.setattr(mv, "read", lambda **k: mv.compose(40, 50, 20))
    d = _bare()
    d._sensor_reader = _Reader()
    sent = _tracked(d)
    d._vitals_refresh()
    assert sent == []
    for _ in range(3):
        _again(d)
    assert sent == [("machine_sensors_read", {"chip": True, "fans": 2})]


def test_the_sensor_event_says_when_nothing_was_read(monkeypatch):
    monkeypatch.setattr(mv, "read", lambda **k: mv.compose(40, 50, 20))
    d = _bare()
    d._sensor_reader = _Reader({"chip_c": None, "fan_rpm": []})
    sent = _tracked(d)
    d._vitals_refresh()
    _again(d)
    assert sent == [("machine_sensors_read", {"chip": False, "fans": 0})]


# --- the endpoint -----------------------------------------------------------------


def test_the_route_is_on_no_phone_door():
    for actions in (ApiServer.LAN_ACTIONS, ApiServer.REMOTE_ACTIONS):
        assert "vitals_history" not in actions
        assert "/api/vitals-history" not in actions
    assert "vitals_history" not in api_mod._OMITTABLE_SECTIONS


@pytest.fixture(autouse=True)
def _no_fleet_snapshot(monkeypatch):
    monkeypatch.setattr(BobDaemon, "_schedule_agents_push", lambda self: None)


@pytest_asyncio.fixture
async def server(tmp_path, monkeypatch):
    monkeypatch.setattr(api_mod, "API_TOKEN_PATH", tmp_path / "api-token")
    monkeypatch.setattr(api_mod, "ensure_state_dir", lambda: tmp_path)
    daemon = BobDaemon()
    srv = ApiServer(daemon, port=PORT)
    await srv.start()
    try:
        yield srv, daemon
    finally:
        await srv.stop()


def _get(path):
    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}{path}",
                                timeout=30) as resp:
        return resp.status, json.loads(resp.read())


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
async def test_the_endpoint_serves_the_hour(server):
    _, daemon = server
    ring = mv.VitalsHistory()
    ring.append(_sample(100, cpu=35))
    daemon._vitals_history = ring
    status, body = await asyncio.to_thread(_get, "/api/vitals-history")
    assert status == 200
    assert body == {"interval_s": 15, "samples": [_sample(100, cpu=35)]}


@pytest.mark.asyncio
async def test_the_endpoint_answers_an_empty_hour_needing_no_token(server):
    status, body = await asyncio.to_thread(_get, "/api/vitals-history")
    assert status == 200
    assert body["samples"] == []


@pytest.mark.asyncio
async def test_a_rebound_host_cannot_read_the_hour(server):
    head = await _raw(b"GET /api/vitals-history HTTP/1.1\r\n"
                      b"Host: evil.com\r\n\r\n")
    assert b"403" in head
    head = await _raw(b"GET /api/vitals-history HTTP/1.1\r\n"
                      b"Host: localhost\r\n\r\n")
    assert b"200" in head
