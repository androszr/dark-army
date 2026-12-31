"""What a red gate's ledger row names, for both `gate.sh` copies.

The fixtures under `fixtures/gate_logs/` are real red output, trimmed and
cleaned. Each case runs a helper in a throwaway repository on a command that
prints a log and exits red, then reads the ledger row. A row that names a
build setting or a passing line makes two unrelated failures look the same,
and `gate.sh` stops the run on the second one (exit 4).
"""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
from pathlib import Path

import pytest

from tests.gate_setup import commit_all, copy_repo, quick_toolchain  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]
LOCAL_GATE = ROOT / ".claude/skills/buildidea/gate.sh"
KIT_GATE = ROOT / "host/dark_army_menubar/agent_pack/template/.claude/skills/buildidea/gate.sh"
LOGS = Path(__file__).parent / "fixtures" / "gate_logs"

PHONE = [
    "-[BobPhoneTests.DecryptFeedbackTests testNativeNavigationCompletedArrivalAndBack]",
    "-[BobPhoneTests.CollaborationTests testProductionMapControlsRevalidateAndBackWithoutActionRequests]",
]
SWIFT = [
    "-[BobPanelTests.CaptureJarTests testJarHoldsThree]",
    "-[BobPanelTests.CaptureJarTests testLabelIsGlued]",
]
CRASHED = "-[BobPanelTests.CaptureJarTests testJarHoldsThree]"
NODE = ["lid stays shut", "inner", "outer", "inner # hash"]

# (helper, gate name, fixture, the ids it names, one failing name to rename)
FORMATS = {
    "local-swift": (LOCAL_GATE, "swift", "swift-red.log", SWIFT, "testLabelIsGlued"),
    "local-phone": (LOCAL_GATE, "phone", "phone-red.log", PHONE, "testNativeNavigation"),
    "kit-swift": (KIT_GATE, "swift", "swift-red.log", SWIFT, "testLabelIsGlued"),
    "kit-phone": (KIT_GATE, "phone", "phone-red.log", PHONE, "testNativeNavigation"),
    "kit-node-spec": (KIT_GATE, "node", "node-spec-red.log", NODE, "lid stays shut"),
    "kit-node-tap": (KIT_GATE, "node", "node-tap-red.log", NODE, "lid stays shut"),
}

#: The stop rule reads names, not formats: the phone's lines are XCTest's, as
#: the panel's are, and their extraction keeps its own row below.
STOP_FORMATS = ["local-swift", "kit-swift", "kit-node-spec", "kit-node-tap"]


@pytest.fixture(scope="module")
def _template_repo(tmp_path_factory):
    repo = tmp_path_factory.mktemp("gate-names-template")
    (repo / "a.txt").write_text("a\n")
    return commit_all(repo)


@pytest.fixture
def gate(tmp_path, _template_repo, quick_toolchain):  # noqa: F811
    repo = copy_repo(_template_repo, tmp_path / "repo")
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    count = [0]

    def run(helper: Path, name: str, log: str, code: int = 1, env: dict | None = None):
        """One `gate.sh run` whose command prints `log` and exits `code`."""
        count[0] += 1
        printed = tmp_path / f"out{count[0]}.log"
        printed.write_text(log, encoding="utf-8")
        full = {k: v for k, v in os.environ.items() if k not in (
            "DARK_ARMY_SUITE_LOCK_HELD", "DARK_ARMY_SIMULATOR_LOCK_HELD", "SHIP_FAIL_REGEX")}
        full.update(SCRATCH=str(scratch), DARK_ARMY_SUITE_LOCK=str(scratch / "suite.lock"),
                    DARK_ARMY_CRASH_DIR=str(scratch / "crashes"), DARK_ARMY_CRASH_WAIT="0",
                    **(env or {}))
        return subprocess.run(
            ["bash", str(helper), "run", name, "1", "--", "sh", "-c",
             f"cat {shlex.quote(str(printed))}; exit {code}"],
            cwd=repo, env=full, capture_output=True, text=True)

    def rows() -> list[dict]:
        text = (scratch / "ship-attempts.json").read_text(encoding="utf-8")
        return [json.loads(line) for line in text.splitlines() if line.strip()]

    run.rows = rows
    run.scratch = scratch
    return run


def _fixture(name: str) -> str:
    return (LOGS / name).read_text(encoding="utf-8")


def _other_times(log: str) -> str:
    log = re.sub(r"\d+\.\d+ seconds", "91.5 seconds", log)
    log = re.sub(r"duration_ms:? [\d.]+", "duration_ms: 91.25", log)
    return re.sub(r"\d+(\.\d+)?ms\)", "91.25ms)", log)


@pytest.mark.parametrize("fmt", STOP_FORMATS)
def test_different_failures_do_not_stop(gate, fmt):
    helper, name, fixture, _, renamed = FORMATS[fmt]
    log = _fixture(fixture)
    assert renamed in log
    assert gate(helper, name, log).returncode == 1
    second = gate(helper, name, log.replace(renamed, "another " + renamed))
    assert second.returncode == 1, second.stdout
    first_ids, second_ids = (row["failing_ids"] for row in gate.rows())
    assert first_ids and second_ids and first_ids != second_ids


@pytest.mark.parametrize("fmt", STOP_FORMATS)
def test_the_same_failure_stops_though_durations_differ(gate, fmt):
    helper, name, fixture, _, _renamed = FORMATS[fmt]
    log = _fixture(fixture)
    later = _other_times(log)
    assert later != log
    assert gate(helper, name, log).returncode == 1
    second = gate(helper, name, later)
    assert second.returncode == 4 and "SAME FAILURE TWICE" in second.stdout, second.stdout


@pytest.mark.parametrize("fmt", FORMATS)
def test_each_log_names_exactly_its_failed_tests(gate, fmt):
    helper, name, fixture, expected, _renamed = FORMATS[fmt]
    gate(helper, name, _fixture(fixture))
    (row,) = gate.rows()
    assert row["failing_ids"] == expected
    assert row["all_failing_ids"] == expected


@pytest.mark.parametrize("helper", [LOCAL_GATE, KIT_GATE], ids=["local", "kit"])
def test_a_crash_names_the_test_that_was_running(gate, helper):
    log = _fixture("swift-crash.log")
    assert "unexpected signal code" in log
    gate(helper, "swift", log)
    assert gate.rows()[0]["failing_ids"] == [CRASHED]


KILLED = """Command line invocation:
    export GCC_TREAT_WARNINGS_AS_ERRORS\\=NO
    export TREAT_MISSING_SCRIPT_PHASE_OUTPUTS_AS_ERRORS\\=NO
LLVM Profile Error: Failed to write file "default.profraw": Operation not permitted
Test Suite 'All tests' started at 2026-12-01 20:35:56.476.
Test Case '-[AppTests.JarTests testHolds]' started.
"""


@pytest.mark.parametrize("helper", [LOCAL_GATE, KIT_GATE], ids=["local", "kit"])
def test_a_killed_run_names_nothing(gate, helper):
    for _ in range(2):
        done = gate(helper, "phone", KILLED, code=143)
        assert done.returncode == 143, done.stdout
    assert [row["failing_ids"] for row in gate.rows()] == [[], []]


@pytest.mark.parametrize("helper", [LOCAL_GATE, KIT_GATE], ids=["local", "kit"])
def test_compile_errors_are_recorded_without_colour_codes(gate, helper):
    log = _fixture("swift-compile-red.log")
    assert "\x1b[" in log
    gate(helper, "swift", log)
    ids = gate.rows()[0]["failing_ids"]
    assert ids and not any("\x1b" in i for i in ids)
    assert any("cannot convert value of type" in i for i in ids), ids
    assert all(": error: " in i for i in ids), ids
    assert "all_failing_ids" not in gate.rows()[0], "a compile error is no test"


@pytest.mark.parametrize("helper", [LOCAL_GATE, KIT_GATE], ids=["local", "kit"])
def test_two_different_compile_errors_do_not_stop(gate, helper):
    log = _fixture("swift-compile-red.log")
    assert gate(helper, "swift", log).returncode == 1
    out = gate(helper, "swift", log.replace("cannot convert value", "cannot assign value"))
    assert out.returncode == 1, out.stdout


CAREFUL = {
    "eslint-rows-not-the-total": (
        "/work/app/a.js\n"
        "  3:5  error  'x' is defined but never used  no-unused-vars\n"
        "\n"
        "✖ 1 problem (1 error, 0 warnings)\n",
        ["3:5  error  'x' is defined but never used  no-unused-vars"]),
    "typescript": (
        "> tsc --noEmit\n"
        "src/a.ts(3,5): error TS2322: Type 'string' is not assignable to type 'number'.\n",
        ["src/a.ts(3,5): error TS2322: Type 'string' is not assignable to type 'number'."]),
    "python-traceback": (
        "Traceback (most recent call last):\n"
        '  File "tool.py", line 3, in <module>\n'
        "    main()\n"
        "ValueError: the jar is empty\n",
        ["ValueError: the jar is empty"]),
    "fail-beside-ok": (
        "ok   no errors\n"
        "FAIL  the label is glued\n",
        ["the label is glued"]),
    # Passing lines, and what yarn, make and npm say when they know only that
    # something failed: were any one of these taken, it would be named here.
    "lines-that-name-nothing": (
        "✔ the errors are counted (0.1ms)\n"
        "ok   no errors\n"
        "PASS error handling\n"
        "0 errors\n"
        "warning: skipping cache due to an error: none\n"
        "    export WARNINGS_AS_ERRORS\\=NO\n"
        "$ jest\n"
        "error Command failed with exit code 1.\n"
        "make: *** [test] Error 1\n"
        "make[1]: *** [Makefile:3: unit] Error 2\n"
        "npm error Lifecycle script `test` failed with error:\n"
        "npm error code 1\n"
        "npm ERR! Test failed.  See above for more details.\n",
        []),
}


@pytest.mark.parametrize("case", CAREFUL)
@pytest.mark.parametrize("helper", [LOCAL_GATE, KIT_GATE], ids=["local", "kit"])
def test_a_careful_error_line(gate, helper, case):
    log, expected = CAREFUL[case]
    gate(helper, "lint", log)
    assert gate.rows()[0]["failing_ids"] == expected


SWIFT_TESTING = """✘ Test holds() recorded an issue at T.swift:9:47: Expectation failed
✘ Test holds() failed after 0.001 seconds with 1 issue.
✘ Test many(x:) with 2 test cases failed after 0.001 seconds with 2 issues.
✘ Test "a shown name" failed after 0.001 seconds with 1 issue.
✘ Suite JarSuite failed after 0.002 seconds with 4 issues.
✘ Test run with 3 tests in 1 suite failed after 0.002 seconds with 4 issues.
Test case 'JarSuite/pours()' failed on 'iPhone' (0.001 seconds)
"""


@pytest.mark.parametrize("helper", [LOCAL_GATE, KIT_GATE], ids=["local", "kit"])
def test_swift_testing_lines_name_one_test_each(gate, helper):
    gate(helper, "swift", SWIFT_TESTING)
    assert gate.rows()[0]["failing_ids"] == [
        "holds()", "many(x:)", '"a shown name"', "JarSuite/pours()"]


def test_a_green_kit_run_names_nothing(gate):
    log = _fixture("node-spec-red.log") + "src/a.js:1: error: left over\n"
    assert gate(KIT_GATE, "node", log, code=0).returncode == 0
    (row,) = gate.rows()
    assert row["failing_ids"] == [] and "all_failing_ids" not in row


@pytest.mark.parametrize("helper", [LOCAL_GATE, KIT_GATE], ids=["local", "kit"])
def test_an_excluded_phone_test_stays_out_and_no_error_line_replaces_it(gate, helper):
    (gate.scratch / "pre-existing.txt").write_text("".join(i + "\n" for i in PHONE))
    gate(helper, "phone", _fixture("phone-red.log"))
    (row,) = gate.rows()
    assert row["failing_ids"] == [] and row["all_failing_ids"] == PHONE


@pytest.mark.parametrize("helper", [LOCAL_GATE, KIT_GATE], ids=["local", "kit"])
def test_the_projects_own_pattern_still_works(gate, helper):
    gate(helper, "smoke", "BROKEN jar-lid\nerror: something\n",
         env={"SHIP_FAIL_REGEX": r"^BROKEN (\S+)"})
    assert gate.rows()[0]["failing_ids"] == ["jar-lid"]


#: Each mark with a word of its own, so that a red row says which one broke.
MARKS = {"times": "\u00d7", "cross": "\u2715", "heavy": "\u2718"}


@pytest.mark.parametrize("helper", [LOCAL_GATE, KIT_GATE], ids=["local", "kit"])
def test_an_unbracketed_duration_is_no_part_of_the_name(gate, helper):
    def red(took: str):
        return gate(helper, "web", "".join(
            f"   {mark} {word} adds numbers {took}\n" for word, mark in MARKS.items()))

    assert red("5ms").returncode == 1
    second = red("125ms")
    assert second.returncode == 4, second.stdout
    assert [row["failing_ids"] for row in gate.rows()] == [
        [f"{word} adds numbers" for word in MARKS]] * 2


@pytest.mark.parametrize("helper", [LOCAL_GATE, KIT_GATE], ids=["local", "kit"])
def test_a_pattern_without_a_group_names_the_whole_line(gate, helper):
    gate(helper, "smoke", "BROKEN jar-lid\n\u2716 lid stays shut (1.5ms)\n",
         env={"SHIP_FAIL_REGEX": r"^BROKEN \S+"})
    assert gate.rows()[0]["failing_ids"] == ["BROKEN jar-lid", "lid stays shut"]


@pytest.mark.parametrize("helper", [LOCAL_GATE, KIT_GATE], ids=["local", "kit"])
def test_a_time_that_is_part_of_the_name_stays(gate, helper):
    def red(rest: str):
        return gate(helper, "web", "".join(
            f"  {mark} {word} {rest}\n" for word, mark in MARKS.items()))

    assert red("retries after 1s (3 ms)").returncode == 1
    second = red("retries after 5s (4 ms)")
    assert second.returncode == 1, second.stdout
    assert red("waits 5s").returncode == 1
    first, again, bare = (row["failing_ids"] for row in gate.rows())
    for word, mark in MARKS.items():
        # Exact names for each mark: a time cut from one makes its first two
        # equal, whatever the other marks' names do.
        assert f"{word} retries after 1s" in first, mark
        assert f"{word} retries after 5s" in again, mark
        assert f"{word} waits 5s" in bare, mark
    assert len(first) == len(again) == len(bare) == len(MARKS)


@pytest.mark.parametrize("helper", [LOCAL_GATE, KIT_GATE], ids=["local", "kit"])
def test_a_constant_match_does_not_make_two_tests_equal(gate, helper):
    env = {"SHIP_FAIL_REGEX": r"^--- FAIL"}
    assert gate(helper, "go", "--- FAIL: TestA (0.00s)\n", env=env).returncode == 1
    second = gate(helper, "go", "--- FAIL: TestB (0.00s)\n", env=env)
    assert second.returncode == 1, second.stdout
    third = gate(helper, "go", "--- FAIL: TestB (1.25s)\n", env=env)
    assert third.returncode == 4, third.stdout
    assert [row["failing_ids"] for row in gate.rows()] == [
        ["--- FAIL: TestA"], ["--- FAIL: TestB"], ["--- FAIL: TestB"]]


@pytest.mark.parametrize("helper", [LOCAL_GATE, KIT_GATE], ids=["local", "kit"])
def test_a_huge_line_is_cut_short(gate, helper):
    gate(helper, "swift", "/a.swift:1:2: error: " + "x" * 5000 + "\n")
    (ident,) = gate.rows()[0]["failing_ids"]
    assert len(ident) == 500 and ident.startswith("/a.swift:1:2: error: x")


def test_a_pytest_parameter_with_spaces_is_named_whole(gate):
    log = ("FAILED tests/t.py::t[a b] - assert [1] == [2]\n"
           "FAILED tests/t.py::plain - KeyError: x[0]\n"
           "ERROR tests/t.py::u[c d]\n"
           "ERROR tests/broken.py - ImportError: no [x]\n")
    assert gate(KIT_GATE, "test", log).returncode == 1
    second = gate(KIT_GATE, "test", log.replace("[a b]", "[a c]"))
    assert second.returncode == 1, second.stdout
    rest = ["tests/t.py::plain", "tests/t.py::u[c d]", "tests/broken.py"]
    assert [row["failing_ids"] for row in gate.rows()] == [
        ["tests/t.py::t[a b]", *rest], ["tests/t.py::t[a c]", *rest]]
