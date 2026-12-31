"""The host Mac's vitals — CPU, memory and the internet round trip.

`machine_vitals` is exercised with stand-ins for `ping` and psutil; the
daemon's memo is driven on a bare object the way `power_snapshot` is; the
API section is checked on `_OMITTABLE_SECTIONS`; the phone's `MacVitals.line`
is run under `swiftc` (skipped where there is none), and the panel and phone
decoders are pinned by text.
"""

from __future__ import annotations

import collections
import json
import shutil
import subprocess
import threading
import types
from pathlib import Path

import pytest

from dark_army_daemon import api_server as api_mod
from dark_army_daemon import daemon as daemon_mod
from dark_army_daemon import machine_vitals as mv
from tests import swift_build

ROOT = Path(__file__).resolve().parents[2]
PHONE_FLEET = ROOT / "ios" / "BobPhone" / "FleetView.swift"
PHONE_MODELS = ROOT / "ios" / "BobPhone" / "Models.swift"
PANEL = ROOT / "panel" / "Sources" / "BobPanel"

PING_OK = """PING 1.1.1.1 (1.1.1.1): 56 data bytes

--- 1.1.1.1 ping statistics ---
1 packets transmitted, 1 packets received, 0.0% packet loss
round-trip min/avg/max/stddev = 12.345/12.345/12.345/0.000 ms
"""


# --- quantising -----------------------------------------------------------------


@pytest.mark.parametrize("raw,want", [
    (-3, 0), ("x", None),
])
def test_cpu_rounds_to_five(raw, want):
    assert mv.quantise_cpu(raw) == want
    assert mv.quantise_cpu(2.4) == 0
    assert mv.quantise_cpu(2.6) == 5
    assert mv.quantise_cpu(140) == 100


@pytest.mark.parametrize("raw,want", [(64.6, 65), (101, 100)])
def test_ram_is_a_whole_percent(raw, want):
    assert mv.quantise_ram(raw) == want
    assert mv.quantise_ram(64.4) == 64


@pytest.mark.parametrize("raw,want", [
    (None, None), (0.4, 1),
    (-1, None),
])
def test_ping_steps_five_then_ten(raw, want):
    assert mv.quantise_ping(raw) == want
    assert mv.quantise_ping(104) == 100  # tens from 100 ms
    assert mv.quantise_ping(13.0) == 15  # fives below


# --- cpu ------------------------------------------------------------------------


Times = collections.namedtuple("Times", "user nice system idle")


def test_busy_percent_is_the_non_idle_share():
    before = Times(100, 0, 50, 850)
    after = Times(130, 0, 60, 910)  # 40 busy of 100
    assert mv.busy_percent(before, after) == pytest.approx(40.0)
    assert mv.busy_percent(after, after) is None


def test_cpu_is_measured_across_threads(monkeypatch):
    # psutil's own cpu_percent(interval=None) keeps one sample per thread and
    # answered 0% from the snapshot executor; the module-wide sample does not.
    samples = iter([Times(0, 0, 0, 100), Times(60, 0, 20, 120)])
    monkeypatch.setattr(mv, "psutil", types.SimpleNamespace(
        cpu_times=lambda: next(samples)))
    monkeypatch.setattr(mv, "_last_times", None)
    out = []
    first = threading.Thread(target=lambda: out.append(mv.read_cpu()))
    first.start(); first.join()
    second = threading.Thread(target=lambda: out.append(mv.read_cpu()))
    second.start(); second.join()
    assert out[0] is None
    assert out[1] == pytest.approx(80.0)


def test_cpu_never_calls_cpu_percent():
    code = (ROOT / "host" / "dark_army_daemon" / "machine_vitals.py").read_text()
    assert "psutil.cpu_percent(" not in code


# --- ping -----------------------------------------------------------------------


def test_parse_ping_reads_the_average():
    assert mv.parse_ping(PING_OK) == pytest.approx(12.345)


@pytest.mark.parametrize("text", [None, "Request timeout for icmp_seq 0"])
def test_parse_ping_garbage_is_none(text):
    assert mv.parse_ping(text) is None


def test_read_ping_runs_one_fixed_argv():
    seen = {}

    def run(argv, **kw):
        seen["argv"] = argv
        seen["timeout"] = kw.get("timeout")
        return types.SimpleNamespace(returncode=0, stdout=PING_OK)

    assert mv.read_ping(run) == pytest.approx(12.345)
    assert seen["argv"] == list(mv.PING_ARGV)
    assert seen["argv"][0] == "/sbin/ping"
    assert seen["timeout"] == mv.PING_TIMEOUT_SECONDS


def test_read_ping_failures_are_none():
    def boom(*a, **k):
        raise subprocess.TimeoutExpired("ping", 2)

    assert mv.read_ping(boom) is None
    assert mv.read_ping(lambda *a, **k: types.SimpleNamespace(
        returncode=2, stdout="")) is None


IOREG_OK = (
    '+-o AGXAcceleratorG17X  <class AGXAcceleratorG17X>\n'
    '    "PerformanceStatistics" = {"Tiler Utilization %"=9,'
    '"Renderer Utilization %"=56,"Device Utilization %"=64}\n'
    '+-o Other  <class IOAccelerator>\n'
    '    "PerformanceStatistics" = {"Device Utilization %"=12}\n')


def test_parse_gpu_reads_the_busiest_accelerator():
    assert mv.parse_gpu(IOREG_OK) == 64.0
    assert mv.parse_gpu("no accelerator here") is None
    assert mv.parse_gpu(None) is None


def test_read_gpu_runs_one_fixed_argv_and_never_raises():
    seen = {}

    def run(argv, **kw):
        seen["argv"] = argv
        seen["timeout"] = kw.get("timeout")
        return types.SimpleNamespace(returncode=0, stdout=IOREG_OK)

    assert mv.read_gpu(run) == 64.0
    assert seen["argv"] == list(mv.IOREG_ARGV)
    assert seen["argv"][0] == "/usr/sbin/ioreg"
    assert seen["timeout"] == mv.IOREG_TIMEOUT_SECONDS

    def boom(*a, **k):
        raise subprocess.TimeoutExpired("ioreg", 2)

    assert mv.read_gpu(boom) is None
    assert mv.read_gpu(lambda *a, **k: types.SimpleNamespace(
        returncode=1, stdout=IOREG_OK)) is None


# --- the section ----------------------------------------------------------------


def test_compose_is_the_whole_section_and_no_clock():
    out = mv.compose(52.0, 64.6, 12.3)
    assert out == {"available": True, "cpu_pct": 50, "gpu_pct": None,
                   "ram_pct": 65, "ping_ms": 10, "online": True}
    assert mv.compose(52.0, 64.6, 12.3, gpu=63)["gpu_pct"] == 65


def test_the_first_reading_hides_cpu_and_offline_is_said():
    out = mv.compose(0.0, 50, None, first=True)
    assert out["cpu_pct"] is None
    assert out["ping_ms"] is None
    assert out["online"] is False


def test_read_survives_missing_psutil(monkeypatch):
    monkeypatch.setattr(mv, "psutil", None)
    out = mv.read(run=lambda *a, **k: types.SimpleNamespace(
        returncode=0, stdout=PING_OK))
    assert out["cpu_pct"] is None and out["ram_pct"] is None
    assert out["ping_ms"] == 10


# --- the daemon's memo ----------------------------------------------------------


def _bare():
    obj = types.SimpleNamespace()
    obj._vitals_refresh = types.MethodType(
        daemon_mod.BobDaemon._vitals_refresh, obj)
    obj.vitals_snapshot = types.MethodType(
        daemon_mod.BobDaemon.vitals_snapshot, obj)
    return obj


def test_snapshot_before_the_first_read_is_unavailable():
    assert _bare().vitals_snapshot() == {"available": False}


def test_refresh_reads_once_per_interval_and_marks_the_first(monkeypatch):
    calls = []

    def fake_read(*, first=False, run=None):
        calls.append(first)
        return mv.compose(40, 50, 20, first=first)

    monkeypatch.setattr(mv, "read", fake_read)
    d = _bare()
    d._vitals_refresh()
    d._vitals_refresh()
    assert calls == [True]
    assert d.vitals_snapshot()["ram_pct"] == 50
    # Age the memo past the interval: the next pass reads, not first.
    d._vitals_at -= mv.VITALS_INTERVAL + 1
    d._vitals_wall -= mv.VITALS_INTERVAL + 1
    d._vitals_refresh()
    assert calls == [True, False]


def test_a_raising_read_keeps_the_last_reading(monkeypatch):
    monkeypatch.setattr(mv, "read", lambda **k: mv.compose(40, 50, 20))
    d = _bare()
    d._vitals_refresh()

    def boom(**k):
        raise RuntimeError("no")

    monkeypatch.setattr(mv, "read", boom)
    d._vitals_at -= mv.VITALS_INTERVAL + 1
    d._vitals_refresh()
    assert d.vitals_snapshot()["ram_pct"] == 50


def test_the_snapshot_is_a_copy():
    d = _bare()
    d._vitals = mv.compose(40, 50, 20)
    d.vitals_snapshot()["ram_pct"] = 99
    assert d.vitals_snapshot()["ram_pct"] == 50


# --- the API --------------------------------------------------------------------


def test_vitals_is_an_omittable_section_beside_power():
    sections = api_mod._OMITTABLE_SECTIONS
    assert sections.index("vitals") == sections.index("power") + 1


def test_api_state_carries_vitals():
    text = (ROOT / "host" / "dark_army_daemon" / "api_server.py").read_text()
    assert '"vitals": self._daemon.vitals_snapshot()' in text


# --- the clients ----------------------------------------------------------------


def test_panel_decodes_and_carries_vitals_and_power():
    models = (PANEL / "Models.swift").read_text()
    client = (PANEL / "DaemonClient.swift").read_text()
    assert "case power\n        case vitals" in models
    assert "case .vitals: target.vitals = source.vitals" in client
    assert "case .power: target.power = source.power" in client
    dash = (PANEL / "DashboardModels.swift").read_text()
    assert 'case cpuPct = "cpu_pct"' in dash
    assert 'case gpuPct = "gpu_pct"' in dash
    assert 'case pingMs = "ping_ms"' in dash


def test_phone_decodes_and_carries_vitals():
    models = PHONE_MODELS.read_text()
    assert "vitals = c.value(.vitals, VitalsSection())" in models
    assert "case .vitals: vitals = held.vitals" in models
    assert 'case ramPct = "ram_pct"' in models
    assert 'case gpuPct = "gpu_pct"' in models
    # The line is on the Mac's own page, not the list of agents.
    assert 'id("vitals")' not in PHONE_FLEET.read_text()
    assert "MacVitals.line(" in (PHONE_FLEET.parent / "MacNowView.swift").read_text()


def _block(text: str, start: str) -> str:
    i = text.index(start)
    depth = 0
    for j in range(i, len(text)):
        if text[j] == "{":
            depth += 1
        elif text[j] == "}":
            depth -= 1
            if depth == 0:
                return text[i:j + 1]
    raise AssertionError("unbalanced")


HARNESS = r'''
import Foundation
struct Case: Decodable {
    let available: Bool
    let cpu: Int?
    let gpu: Int?
    let ram: Int?
    let ping: Int?
    let online: Bool
}
let cases = try! JSONDecoder().decode([Case].self,
    from: CommandLine.arguments[1].data(using: .utf8)!)
for c in cases {
    print(MacVitals.line(available: c.available, cpuPct: c.cpu, gpuPct: c.gpu, ramPct: c.ram,
                         pingMs: c.ping, online: c.online) ?? "<nil>")
}
'''


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("swiftc") is None, reason="needs swiftc")
def test_phone_line_words(tmp_path):
    rule = _block(PHONE_FLEET.read_text(), "enum MacVitals {")
    src = tmp_path / "main.swift"
    src.write_text(rule + "\n" + HARNESS)
    exe = tmp_path / "rule"
    swift_build.build([], name=exe.name, harness=src.read_text(),
                      flags=("-O",), timeout=300, missing="skip", into=exe.parent)
    cases = [
        {"available": False, "cpu": 10, "gpu": 5, "ram": 10, "ping": 5, "online": True},
        {"available": True, "cpu": 35, "gpu": None, "ram": 64, "ping": 15, "online": True},
        {"available": True, "cpu": None, "gpu": None, "ram": 64, "ping": None, "online": False},
        {"available": True, "cpu": 35, "gpu": 60, "ram": 64, "ping": 15, "online": True},
    ]
    out = subprocess.run([str(exe), json.dumps(cases)], check=True,
                         capture_output=True, text=True).stdout.splitlines()
    assert out == [
        "<nil>",
        "mac cpu 35% · ram 64% · net 15 ms",
        "mac ram 64% · net offline",
        "mac cpu 35% · gpu 60% · ram 64% · net 15 ms",
    ]
