"""`tools/machine_load_probe.py`: read-only, stdlib-only, and honest.

Fixtures are the shapes of 29 November 2026. The parsers and the grouping are
pure functions of strings and dicts; the one test that reads the machine only
checks the shape of what comes back.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "tools" / "machine_load_probe.py"

LOADAVG = "{ 18.40 17.21 15.88 }"
SWAP = "total = 5120.00M  used = 4444.16M  free = 675.84M  (encrypted)"
VM_STAT = """Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                                   135673.
Pages active:                                 158975.
Pages inactive:                               248210.
Pages wired down:                             159536.
Pages occupied by compressor:                 300834.
Pageouts:                                    4545615.
"Translation faults":                    22122029022.
"""
PS = """  PID  %CPU    RSS     ELAPSED COMM
 1042 128.0  93440 62-04:37:00 mds_stores
  777  99.2   1024 19-20:08:25 rabbit-agent
  801  70.3  43008       16:44 StorageManagementService
  802  38.0  22016       16:43 ApplicationsStorageExtension
  310   3.4 268288 62-04:37:00 Code Helper (Renderer)
  311   0.1 135168 62-04:37:05 Code
  400   2.0 440000       39:50 Google Chrome Helper (Renderer)
  500   6.1 430080       09:06 claude
  501   0.3 228000 34-04:27:22 claude
  600   9.8 245760       27:21 Dark Army
  700   0.2   1000       10:00 launchd
  junk line
"""


@pytest.fixture(scope="module")
def probe():
    spec = importlib.util.spec_from_file_location("machine_load_probe_under_test", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_parsers_read_the_29_november_shapes(probe):
    assert probe.parse_loadavg(LOADAVG) == [18.4, 17.21, 15.88]
    assert probe.parse_loadavg("") == [] and probe.parse_loadavg("nonsense") == []
    swap = probe.parse_swapusage(SWAP)
    assert swap == {"total_mb": 5120.0, "used_mb": 4444.16, "free_mb": 675.84}
    assert probe.parse_swapusage("total = 2.00G used = 1.00G free = 1.00G")[
        "total_mb"] == 2048.0
    vm = probe.parse_vm_stat(VM_STAT)
    assert vm["page_size"] == 16384 and vm["free"] == 135673
    assert vm["compressed"] == 300834 and vm["pageouts"] == 4545615
    rows = probe.parse_ps(PS)
    assert len(rows) == 11
    renderer = next(r for r in rows if r["pid"] == 310)
    assert renderer["comm"] == "Code Helper (Renderer)"
    assert renderer["cpu"] == 3.4 and renderer["rss_kb"] == 268288


def test_every_process_lands_in_its_family_and_the_rest_in_other(probe):
    fams = probe.group_families(probe.parse_ps(PS))
    assert fams["Spotlight"]["cpu"] == 128.0
    assert fams["Other agent"]["procs"] == 1
    assert fams["Storage scan"] == {"cpu": 108.3, "rss_mb": 63.5, "procs": 2}
    assert fams["VS Code"]["procs"] == 2
    assert fams["Chrome"]["procs"] == 1
    assert fams["Assistants"]["procs"] == 2
    assert fams["Dark Army"]["cpu"] == 9.8
    assert fams["other"]["procs"] == 1
    assert probe.family_of("Visual Studio Code") == "other"
    assert probe.family_of("mdworker_shared") == "Spotlight"
    assert probe.family_of("claude-helper") == "other"


def test_compare_reports_signed_deltas_and_zero_for_identical_readings(probe):
    def reading(load, swap, cpu):
        rows = probe.parse_ps(PS)
        rows[0]["cpu"] = cpu
        return {"load": [load], "swap": {"used_mb": swap},
                "vm": {"pageouts": 10}, "top_cpu": probe._top(rows, "cpu"),
                "families": probe.group_families(rows)}
    before, after = reading(18.4, 4444.0, 128.0), reading(6.0, 3000.0, 4.0)
    text = "\n".join(probe.compare(before, after))
    assert "load: 18.4 -> 6.0 (-12.4)" in text
    assert "(-1444 MB)" in text
    assert "family Spotlight: cpu 128 -> 4 (-124)" in text
    same = probe.compare(before, before)
    assert same[0].endswith("(0)")
    assert all("(0)" in line or "(0 MB)" in line for line in same)
    assert any(line.startswith("family ") for line in same)


def test_watch_averages_its_samples(probe, monkeypatch):
    readings = iter([
        {"load": [10.0, 1.0, 1.0], "families": {"Chrome": {"cpu": 4.0, "rss_mb": 100.0, "procs": 2}}},
        {"load": [20.0, 2.0, 2.0], "families": {"Chrome": {"cpu": 8.0, "rss_mb": 300.0, "procs": 4}}},
    ])
    monkeypatch.setattr(probe, "read_once", lambda: next(readings))
    slept = []
    merged = probe.watch(20, sleeper=slept.append)
    assert slept == [probe.SAMPLE_SECONDS]
    assert merged["samples"] == 2 and merged["load"][0] == 15.0
    assert merged["families"]["Chrome"] == {"cpu": 6.0, "rss_mb": 200.0, "procs": 3}


def test_snapshot_and_compare_run_end_to_end_through_the_cli(probe, tmp_path, capsys):
    out = tmp_path / "before.json"
    assert probe.main(["snapshot", "--json", str(out)]) == 0
    printed = capsys.readouterr().out
    lines = printed.splitlines()
    assert any(l.startswith("load:") for l in lines)
    assert any(l.startswith("swap:") for l in lines)
    assert any(l.startswith("family ") for l in lines)
    saved = json.loads(out.read_text())
    assert {"load", "swap", "vm", "top_cpu", "top_rss", "families"} <= set(saved)
    assert probe.main(["compare", str(out), str(out)]) == 0
    compared = capsys.readouterr().out
    assert "load:" in compared and "(0)" in compared
    assert probe.main(["compare", str(out), str(tmp_path / "missing.json")]) == 2


def test_the_readers_pin_the_decimal_point(probe, monkeypatch):
    monkeypatch.setenv("LC_ALL", "pl_PL.UTF-8")
    monkeypatch.setenv("LANG", "pl_PL.UTF-8")
    seen = []

    def fake(argv, **kwargs):
        seen.append(kwargs.get("env"))
        return subprocess.CompletedProcess(argv, 0, stdout=LOADAVG, stderr="")

    monkeypatch.setattr(probe.subprocess, "run", fake)
    probe.read_once()
    assert seen
    for env in seen:
        assert env is not None
        assert env["LC_NUMERIC"] == "C"
        assert "LC_ALL" not in env
        assert env["LANG"] == "pl_PL.UTF-8"


def test_a_comma_decimal_mac_still_reads_every_family(probe, tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("LC_ALL", "pl_PL.UTF-8")
    monkeypatch.setenv("LANG", "pl_PL.UTF-8")
    out = tmp_path / "comma.json"
    assert probe.main(["snapshot", "--json", str(out)]) == 0
    assert any(l.startswith("family ") for l in capsys.readouterr().out.splitlines())
    saved = json.loads(out.read_text())
    assert len(saved["load"]) == 3 and all(n < 1000 for n in saved["load"])
    assert "total_mb" in saved["swap"]


def test_the_source_never_walks_signals_or_queries_spotlight():
    src = TOOL.read_text()
    for forbidden in ("find ", "du ", "mdfind", "os.walk", "rglob", "kill"):
        assert forbidden not in src, forbidden

def test_help_names_what_it_reads(probe, capsys):
    with pytest.raises(SystemExit) as stop:
        probe.main(["--help"])
    assert stop.value.code == 0
    assert "sysctl, vm_stat and ps" in " ".join(capsys.readouterr().out.split())
