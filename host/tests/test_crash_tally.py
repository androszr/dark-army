"""`tools/crash_tally.py`: one day's crash reports by cause and owner, plus the
day's simulator boots. Every report here is small and made up."""
from __future__ import annotations

import datetime
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[2] / "tools/crash_tally.py"


def _report(folder: Path, proc: str, bundle: str, day: str = "2026-12-22",
            udid: str = "", asi: str = "", indicator: str = "Abort trap: 6",
            number: int = 0) -> None:
    body = {"procName": proc, "codeSigningID": bundle,
            "procPath": "/Users/somebody/secret/" + proc,
            "coalitionName": (f"com.apple.CoreSimulator.SimDevice.{udid}"
                              if udid else "com.example.menubar"),
            "termination": {"indicator": indicator}}
    if asi:
        body["asi"] = {"libsystem_c.dylib": [asi]}
    head = {"app_name": proc, "timestamp": f"{day} 08:29:00.00 +0100"}
    (folder / f"{proc}-{day}-08290{number}.ips").write_text(
        json.dumps(head) + "\n" + json.dumps(body, indent=2))


_spec = importlib.util.spec_from_file_location("crash_tally_under_test", TOOL)
crash_tally = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(crash_tally)


@pytest.fixture
def _tally(tmp_path, capsys):
    """The tool run in this process over `tmp_path`'s reports and boot log."""
    def go(*args: str, day: str = "2026-12-22"):
        code = crash_tally.main(["--day", day, "--dir", str(tmp_path / "reports"),
                                 "--log", str(tmp_path / "CoreSimulator.log"), *args])
        said = capsys.readouterr()
        return subprocess.CompletedProcess(args, code, said.out, said.err)
    return go


@pytest.fixture
def day(tmp_path):
    reports = tmp_path / "reports"
    reports.mkdir()
    _report(reports, "SpringBoard", "com.apple.springboard", udid="A")
    _report(reports, "SpringBoard", "com.apple.springboard", udid="A", number=1)
    _report(reports, "Python", "com.apple.python3",
            asi="crashed on child side of fork pre-exec")
    _report(reports, "webprivacyd", "com.apple.webprivacyd", udid="A",
            indicator="XPC_EXIT_REASON_SIGTERM_TIMEOUT")
    _report(reports, "intelligencetasksd", "com.apple.intelligencetasksd", udid="A")
    _report(reports, "BobPhone", "com.robertandrosz.bobphone", udid="A")
    _report(reports, "Older", "com.example.older", day="2026-12-21")
    boot = "Dec 22 %s Mac CoreSimulatorService[1] <Notice>: Finished loading 5 IO bundle(s)\n"
    (tmp_path / "CoreSimulator.log").write_text(
        boot % "08:28:23" + boot % "13:52:14"
        + "Dec 22 14:00:00 Mac CoreSimulatorService[1] <Notice>: something else\n"
        + "Dec  2 14:00:00 Mac CoreSimulatorService[1] <Notice>: Finished loading 1\n")
    return tmp_path


def _rows(done) -> dict:
    data = json.loads(done.stdout)
    return {r["cause"]: (r["owner"], r["count"], r["processes"]) for r in data["rows"]}, data


def test_each_cause_has_its_own_row_and_owner(day, _tally):
    done = _tally("--json")
    assert done.returncode == 0, done.stderr
    rows, data = _rows(done)
    assert rows == {
        "home screen crashes": ("Apple", 2, {"SpringBoard": 2}),
        "Python forked children": ("ours", 1, {"Python": 1}),
        "simulator services stopped at shutdown": ("Apple", 1, {"webprivacyd": 1}),
        "other Apple services": ("Apple", 1, {"intelligencetasksd": 1}),
        "everything else": ("ours", 1, {"BobPhone": 1}),
    }
    assert data["simulator_boots"] == 2 and data["day"] == "2026-12-22"


def test_the_text_report_holds_names_and_counts_only(day, _tally):
    done = _tally()
    assert done.returncode == 0, done.stderr
    assert "home screen crashes (Apple): 2 — SpringBoard ×2" in done.stdout
    assert "simulator boots: 2" in done.stdout
    assert "secret" not in done.stdout and "/Users" not in done.stdout


def test_an_unreadable_report_is_counted_and_never_printed(day, _tally):
    bad = day / "reports" / "Broken-2026-12-22-090000.ips"
    bad.write_text("{half a /Users/somebody/secret")
    done = _tally("--json", day=datetime.date.fromtimestamp(
        bad.stat().st_mtime).isoformat())
    assert done.returncode == 0, done.stderr
    rows, _ = _rows(done)
    assert rows["everything else"][2].get("unreadable report") == 1


def test_an_empty_day_and_a_missing_log(_tally):
    done = _tally()
    assert done.returncode == 0, done.stderr
    assert "home screen crashes (Apple): 0" in done.stdout
    assert "simulator boots: unknown" in done.stdout
