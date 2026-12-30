"""The dashboard's meters survive a restart (`dashboard_memory.py`): the hour
of machine readings, the samples a CPU share is a delta against, and the burn
meter. "Restart" here is a second set of meters, or a second `BobDaemon`,
built from the file the first one wrote."""

from __future__ import annotations

import json
import time
import types
from collections import namedtuple

import pytest

from dark_army_daemon import dashboard_memory as dm
from dark_army_daemon import fleet_figures, fleet_load, paths
from dark_army_daemon import machine_vitals as mv
from dark_army_daemon.daemon import BobDaemon

Times = namedtuple("Times", "user nice system idle")


@pytest.fixture(autouse=True)
def _cpu(monkeypatch):
    """psutil's counters as the test sets them, and no sample left over."""
    clock = types.SimpleNamespace(now=Times(100.0, 0.0, 100.0, 800.0))
    monkeypatch.setattr(mv, "psutil", types.SimpleNamespace(
        cpu_times=lambda: clock.now,
        virtual_memory=lambda: types.SimpleNamespace(percent=61.0)))
    monkeypatch.setattr(mv, "_last_times", None)
    monkeypatch.setattr(mv, "read_ping", lambda run=None: 12.0)
    monkeypatch.setattr(mv, "read_gpu", lambda run=None: None)
    return clock


def _sample(ts, cpu=40):
    return {"ts": int(ts), "cpu_pct": cpu, "gpu_pct": 20, "ram_pct": 50, "ping_ms": 10,
            "online": True, "percent": 35, "source": "battery",
            "chip_c": 71, "fan_rpm": [4950, None]}


def _row(cost, tokens=None):
    return {"running": [{"session_id": "s1", "metrics": {"cost_usd": cost}}]}


def _daemon(tmp_path):
    return BobDaemon(sessions_path=tmp_path / "sessions.json")


def test_the_whole_dashboard_comes_back_in_a_second_daemon(tmp_path, _cpu):
    now = time.time()
    first = _daemon(tmp_path)
    ring = first._vitals_history = mv.VitalsHistory()
    for ago in (45, 30, 15):
        ring.append(_sample(now - ago))
    first._burn_meter.observe(_row(1.0), now - 1200)
    first._burn_meter.observe(_row(3.0), now - 30)
    mv.read_cpu()
    first._save_dashboard_memory()
    rate = first._burn_meter.rates(now)
    assert rate["cost_usd_hour"]

    mv._last_times = None            # the process is gone
    second = _daemon(tmp_path)
    assert second.vitals_history_snapshot()["samples"] == ring.samples()
    assert second.vitals_snapshot()["cpu_pct"] == 40
    assert second._burn_meter.rates(now) == rate
    # 10 s later, half of it busy: the first reading is a real figure.
    _cpu.now = Times(105.0, 0.0, 100.0, 805.0)
    second._vitals_refresh()
    rows = second.vitals_history_snapshot()["samples"]
    assert len(rows) == 4
    assert rows[-1]["cpu_pct"] == 50


def test_a_file_written_before_the_sensors_reads_as_none(tmp_path):
    now = time.time()
    first = _daemon(tmp_path)
    ring = first._vitals_history = mv.VitalsHistory()
    old = _sample(now - 15)
    del old["chip_c"], old["fan_rpm"]
    ring.append(old)
    first._save_dashboard_memory()
    row = _daemon(tmp_path).vitals_history_snapshot()["samples"][0]
    assert row["chip_c"] is None
    assert row["fan_rpm"] == []


def test_without_a_file_nothing_changes(tmp_path):
    d = _daemon(tmp_path)
    assert d.vitals_history_snapshot()["samples"] == []
    assert d.vitals_snapshot() == {"available": False}
    d._vitals_refresh()
    assert d.vitals_snapshot()["cpu_pct"] is None


@pytest.mark.parametrize("text", [
    "", "[]", "{", "{}", '{"saved_at": true}', '{"saved_at": "x"}'])
def test_a_damaged_file_is_no_memory(tmp_path, text):
    path = tmp_path / paths.DASHBOARD_MEMORY_NAME
    path.write_text(text)
    assert dm.load(path, 100.0) == {}
    assert _daemon(tmp_path).vitals_history_snapshot()["samples"] == []


def test_damaged_parts_do_not_stop_a_daemon(tmp_path):
    now = time.time()
    (tmp_path / paths.DASHBOARD_MEMORY_NAME).write_text(json.dumps({
        "saved_at": now, "samples": [1, {"ts": "x"}, _sample(now - 5)],
        "cpu_times": ["a"], "load": {"wall": None}, "burn": {"last": 3}}))
    d = _daemon(tmp_path)
    assert len(d.vitals_history_snapshot()["samples"]) == 1
    assert d._burn_meter.rates(now)["cost_usd_hour"] is None


def test_a_long_stop_keeps_the_hour_and_restarts_the_meters(tmp_path):
    now = time.time()
    (tmp_path / paths.DASHBOARD_MEMORY_NAME).write_text(json.dumps({
        "saved_at": now - dm.RESUME_SECONDS - 60,
        "samples": [_sample(now - 4000), _sample(now - 700)],
        "cpu_times": [1.0, 0.0, 1.0, 8.0]}))
    d = _daemon(tmp_path)
    assert len(d.vitals_history_snapshot()["samples"]) == 1   # under an hour
    assert d.vitals_snapshot() == {"available": False}
    assert mv._last_times is None


def test_a_file_from_the_future_is_ignored(tmp_path):
    path = tmp_path / "m.json"
    path.write_text(json.dumps({"saved_at": 200.0}))
    assert dm.load(path, 100.0) == {}


def test_a_rebooted_mac_does_not_resume_its_cpu_counters(_cpu):
    assert mv.resume_cpu_times([100.0, 0.0, 100.0, 9000.0]) is False
    assert mv._last_times is None
    assert mv.resume_cpu_times([90.0, 0.0, 100.0, 700.0]) is True


def test_each_sessions_cpu_share_carries_on(monkeypatch):
    """The first reading after a restart has a share, and a reused pid (a
    different creation time) is not the process that was sampled."""
    cpu = {7: 10.0, 8: 500.0}

    class Proc:
        info = {}

        def __init__(self, pid):
            self.pid = pid
            self.info = {"pid": pid, "ppid": 1}

        def oneshot(self):
            import contextlib
            return contextlib.nullcontext()

        def cpu_times(self):
            return types.SimpleNamespace(user=cpu[self.pid], system=0.0)

        def create_time(self):
            return {7: 1.5, 8: 999.0}[self.pid]

        def memory_info(self):
            return types.SimpleNamespace(rss=100 << 20)

    monkeypatch.setattr(fleet_load, "psutil", types.SimpleNamespace(
        Process=Proc,
        cpu_count=lambda: 1,
        virtual_memory=lambda: types.SimpleNamespace(total=1 << 34)))
    monkeypatch.setattr(fleet_load, "process_table", types.SimpleNamespace(
        rows=lambda: {p: types.SimpleNamespace(ppid=1) for p in (7, 8)}))
    clock = types.SimpleNamespace(now=1000.0)
    monkeypatch.setattr(fleet_load.time, "time", lambda: clock.now)
    before = fleet_load.FleetLoad()
    before.read({"a": 7, "b": 8})
    saved = json.loads(json.dumps(before.export()))
    saved["pids"] = [[p, 2.0 if p == 8 else c, t] for p, c, t in saved["pids"]]

    after = fleet_load.FleetLoad()
    after.resume(saved, 1005.0)
    assert after.reading["cpu_pct"] is None      # the ceiling waits
    clock.now, cpu[7] = 1010.0, 15.0
    after.read({"a": 7, "b": 8})
    shares = {r["session_id"]: r["cpu_pct"] for r in after.owners}
    assert shares == {"a": 50.0, "b": 0.0}


def test_the_burn_export_is_summed_by_the_minute():
    meter = fleet_figures.BurnMeter()
    for i in range(100):
        meter.observe(_row(float(i)), 6000.0 + i)
    data = meter.export()
    assert len(data["growth"]) == 2
    assert sum(g[1] for g in data["growth"]) == 99


def test_it_is_saved_once_a_minute_not_on_every_reading(tmp_path):
    d = _daemon(tmp_path)
    path = tmp_path / paths.DASHBOARD_MEMORY_NAME
    d._vitals_refresh()
    assert not path.exists()
    for back in ("_vitals_at", "_vitals_wall", "_dashboard_saved_at"):
        setattr(d, back, getattr(d, back) - dm.SAVE_INTERVAL - 1)
    d._vitals_refresh()
    assert path.exists()
    assert path.stat().st_mode & 0o777 == 0o600


def test_a_failed_write_is_quiet(tmp_path):
    assert dm.save(tmp_path / "gone" / "m.json", 1.0) is False


def test_the_file_is_private():
    assert paths.DASHBOARD_MEMORY_NAME in paths._PRIVATE_FILES


def test_shutdown_writes_it_before_anything_is_torn_down():
    import inspect
    src = inspect.getsource(BobDaemon._teardown)
    assert src.index("_save_dashboard_memory") < src.index("_BACKGROUND_TASKS")
