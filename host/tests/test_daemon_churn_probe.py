# host/tests/test_daemon_churn_probe.py
"""`tools/daemon_churn_probe.py --threads`: a process's CPU split by thread.

Pure functions on fixture text (`ps -M`'s shape on macOS 15, observed
30 Nov 2026: a header row, a first row ending in the command, thread rows
with STIME then UTIME as `m:ss.cc`) and a read of the tool's own source, so
no process is probed and nothing is signalled.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[2] / "tools" / "daemon_churn_probe.py"

PS_M = """USER            PID   TT   %CPU STAT PRI     STIME     UTIME COMMAND
robertandrosz  7180   ??    2.2 S    46T   0:05.49   1:14.15 /Applications/Dark Army.app/Contents/MacOS/Dark Army
               7180         0.0 S    46T   0:00.00   0:00.00
               7180         1.4 R    31T   0:05.52   0:16.59
               7180         0.0 S    31T   0:04.14   0:06.32
               7180         4.2 S    31T   1:11.67   2:18.01
               7180         0.0 S    31T   0:00.01   0:00.01
"""


@pytest.fixture(scope="module")
def probe():
    spec = importlib.util.spec_from_file_location("daemon_churn_probe_under_test", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_parse_ps_threads_labels_the_first_row_main(probe):
    rows = probe.parse_ps_threads(PS_M)
    assert [label for label, _ in rows] == ["main", "t1", "t2", "t3", "t4", "t5"]
    seconds = dict(rows)
    assert seconds["main"] == pytest.approx(5.49 + 74.15)   # the command is not a column
    assert seconds["t1"] == 0.0
    assert seconds["t2"] == pytest.approx(5.52 + 16.59)
    assert seconds["t4"] == pytest.approx(71.67 + 138.01)   # minutes past 60 stay minutes


def test_parse_ps_threads_tolerates_junk_and_empty(probe):
    assert probe.parse_ps_threads("") == []
    assert probe.parse_ps_threads("USER PID\nnot a thread row\n") == []


def test_thread_deltas_are_differences_largest_first(probe):
    before = [("main", 10.0), ("t1", 1.0), ("t2", 5.0)]
    after = [("main", 12.5), ("t1", 1.0), ("t2", 9.0)]
    assert probe.thread_deltas(before, after) == [("t2", 4.0), ("main", 2.5), ("t1", 0.0)]


def test_a_thread_born_in_the_window_starts_from_zero(probe):
    deltas = dict(probe.thread_deltas([("main", 1.0)], [("main", 1.0), ("t1", 0.7)]))
    assert deltas == {"main": 0.0, "t1": 0.7}
    # and a count that went backwards (a recycled slot) is never negative
    assert dict(probe.thread_deltas([("t1", 9.0)], [("t1", 2.0)])) == {"t1": 0.0}


def test_the_window_floor_and_the_flag_are_kept(probe, capsys):
    with pytest.raises(SystemExit):
        probe.main(["--seconds", str(probe.SAMPLE_SECONDS - 1)])
    with pytest.raises(SystemExit):
        probe.main(["--help"])
    assert "--threads" in capsys.readouterr().out


def test_the_probe_stays_read_only():
    source = TOOL.read_text()
    for forbidden in ("import psutil", "kill(", "SIGTERM"):
        assert forbidden not in source
