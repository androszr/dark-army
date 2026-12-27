"""`tools/panel_tests.py`: the panel suite in several processes, with nothing
lost on the way. Splitting a suite must never be a way to skip one."""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def _tool():
    spec = importlib.util.spec_from_file_location(
        "panel_tests", REPO / "tools" / "panel_tests.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tool = _tool()
TESTS = [f"BobPanelTests.T{n % 7}/test{n}" for n in range(100)]


def _passed(tests):
    return [(t, "passed", 0.01) for t in tests]


def test_every_test_is_given_to_exactly_one_process():
    parts = tool.split(TESTS, {TESTS[3]: 9.0, TESTS[4]: 8.0}, 8)
    assert len(parts) == 8
    assert sorted(t for p in parts for t in p) == sorted(TESTS)
    assert parts == tool.split(list(reversed(TESTS)), {TESTS[3]: 9.0, TESTS[4]: 8.0}, 8)


def test_the_slow_ones_are_spread_and_an_unknown_one_still_runs():
    slow = {t: 5.0 for t in TESTS[:8]}
    for part in tool.split(TESTS + ["BobPanelTests.New/testNew"], slow, 8):
        assert sum(1 for t in part if t in slow) == 1
    assert any("BobPanelTests.New/testNew" in p
               for p in tool.split(TESTS + ["BobPanelTests.New/testNew"], slow, 8))


def test_fewer_tests_than_processes_is_no_empty_process():
    assert tool.split(TESTS[:2], {}, 8) == [[TESTS[0]], [TESTS[1]]]


def test_a_clean_run_has_nothing_wrong():
    skipped = _passed(TESTS[1:]) + [(TESTS[0], "skipped", 0.0)]
    assert tool.verdict(TESTS, skipped, [0, 0]) == []


def test_a_failure_a_lost_test_a_double_and_a_crash_each_fail_the_run():
    assert tool.verdict(TESTS, _passed(TESTS[1:]) + [(TESTS[0], "failed", 1.0)],
                        [0]) == [f"failed: {TESTS[0]}"]
    assert tool.verdict(TESTS, _passed(TESTS[1:]), [0]) == [f"no result: {TESTS[0]}"]
    assert tool.verdict(TESTS, _passed(TESTS + TESTS[:1]), [0]) \
        == [f"ran 2 times: {TESTS[0]}"]
    assert tool.verdict(TESTS, _passed(TESTS), [0, 1, None]) \
        == ["process 2 ended with code 1", "process 3 ended with code None"]
    assert tool.verdict(TESTS, _passed(TESTS[1:]), [5, 6], [TESTS[:1], TESTS[1:]])[1:] \
        == ["process 1 ended with code 5 before its last test", "process 2 ended with code 6"]
    assert tool.verdict([], [], [])


def test_the_lines_it_reads_are_the_ones_swift_and_xctest_write():
    line = "Test Case '-[BobPanelTests.LookTests testA]' passed (0.123 seconds)."
    assert tool.RESULT.search(line).groups() \
        == ("BobPanelTests.LookTests", "testA", "passed", "0.123")
    assert tool.LISTED.match("BobPanelTests.LookTests/testA")
    assert not tool.LISTED.match("Build complete! (0,56 sek.)")


def test_only_keeps_whole_classes_and_names_the_ones_nobody_has():
    tests = ["BobPanelTests.A/testOne", "BobPanelTests.A/testTwo", "BobPanelTests.AB/testOne"]
    assert tool.only(tests, ["A"]) == (tests[:2], [])
    assert tool.only(tests, ["AB", "Gone"]) == (tests[2:], ["Gone"])


def test_the_times_file_only_balances():
    times = tool.load_times()
    assert times and all(v >= tool.SLOW for v in times.values())
    assert json.loads(tool.TIMES.read_text(encoding="utf-8"))
    assert tool.load_times(REPO / "no-such-file.json") == {}


def test_its_last_line_is_the_one_the_gate_counts_tests_from():
    source = (REPO / "tools" / "panel_tests.py").read_text(encoding="utf-8")
    gate = (REPO / ".claude/skills/buildidea/gate.sh").read_text(encoding="utf-8")
    assert r"Executed (\d+) tests?, with (?:(\d+) tests? skipped and )?(\d+) failures?" in gate
    assert re.search(r'f"Executed \{len\(results\)\} tests, with \{skipped\} tests skipped and"',
                     source)
