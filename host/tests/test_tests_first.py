# host/tests/test_tests_first.py
"""The tests-first rule and record (`dark_army_daemon.tests_first`), and its
two byte copies.

`test_manual_check_file.py`'s shape: the module is pure standard library,
parses under Python 3.9 (the helper runs under a project's own `python3`),
carries no double-brace placeholder (the pack renderer would substitute it)
and is byte-identical in the three places it lives. The CLI is driven the way
a run drives it: as a script, from inside a temp git repo, with a temp
`SCRATCH`.
"""

from __future__ import annotations

import ast
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from dark_army_daemon import tests_first as tf

ROOT = Path(__file__).resolve().parents[2]
MODULE = ROOT / "host" / "dark_army_daemon" / "tests_first.py"
COPIES = (
    ROOT / ".claude" / "skills" / "buildidea" / "tests_first.py",
    ROOT / "host" / "dark_army_menubar" / "agent_pack" / "template" / ".claude"
    / "skills" / "buildidea" / "tests_first.py",
)
FAIL = [sys.executable, "-c", "import sys; sys.exit(1)"]
PASS = [sys.executable, "-c", "import sys; sys.exit(0)"]


def test_the_three_copies_are_byte_equal():
    source = MODULE.read_bytes()
    for copy in COPIES:
        assert copy.read_bytes() == source, copy


def test_it_parses_under_python_39():
    ast.parse(MODULE.read_text(encoding="utf-8"), feature_version=(3, 9))


def test_it_carries_no_double_brace():
    assert "{" + "{" not in MODULE.read_text(encoding="utf-8")


@pytest.mark.parametrize("path,expected", [
    ("host/tests/test_merges.py", True),
    ("host/tests/fixtures/x.json", True),
    ("test_a.py", True),
    ("pkg/a_test.py", True),
    ("conftest.py", True),
    ("host/dark_army_daemon/testing_notes.py", False),
    ("panel/Tests/BobPanelTests/CardChangeGroupsTests.swift", True),
    ("panel/Sources/BobPanel/BoardCardSheet.swift", False),
    ("Sources/App/FooTests.swift", True),
    ("Sources/App/FooTest.swift", True),
    ("web/src/app.test.ts", True),
    ("web/src/app.spec.tsx", True),
    ("web/src/app.test.mjs", True),
    ("web/src/app.ts", False),
    ("web/__tests__/app.js", True),
    ("pkg/store_test.go", True),
    ("pkg/store.go", False),
    ("spec/models/user.rb", True),
    ("specs/a.txt", True),
    ("docs/agents.md", False),
    ("src/rules/loot_tests.blood", True),
    ("src/web/eyes_test.blood", True),
    ("src/rules/loot.blood", False),
    ("", False),
])
def test_is_test_path_table(path, expected):
    assert tf.is_test_path(path) is expected


# --- the CLI, in a temp git repo ---------------------------------------------

def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True,
                   capture_output=True)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "t@example.invalid")
    _git(root, "config", "user.name", "t")
    (root / "app.py").write_text("x = 1\n")
    (root / "other.py").write_text("y = 1\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")
    return root


@pytest.fixture
def scratch(tmp_path):
    folder = tmp_path / "scratch"
    folder.mkdir()
    (folder / "pre-ship-status.txt").write_text("")
    return folder


def _run(repo, scratch, *args, plan=None):
    argv = [sys.executable, str(MODULE), *args]
    return subprocess.run(argv, cwd=str(repo), capture_output=True, text=True)


def _red(repo, scratch, argv=FAIL):
    return _run(repo, scratch, "red", "--scratch", str(scratch), "--", *argv)


def _add_test(repo, name="tests/test_a.py"):
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("def test_a():\n    assert False\n")


def _plan(tmp_path, files):
    plan = tmp_path / "plan.md"
    rows = "\n".join("| `%s` | change |" % f for f in files)
    plan.write_text("# P\n\n## Files to change\n\n| File | Change |\n|---|---|\n"
                    + rows + "\n\n## Steps\n\n1. do it\n")
    return plan


def _record(scratch):
    return json.loads((scratch / tf.RECORD_NAME).read_text())


def test_red_with_only_a_test_changed_writes_the_record(repo, scratch):
    _add_test(repo)
    done = _red(repo, scratch)
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith("TESTS-FIRST: recorded")
    rec = _record(scratch)
    assert rec["kind"] == "red" and rec["v"] == 1
    assert rec["tests"] == ["tests/test_a.py"]
    assert rec["others"] == []
    assert rec["exit"] == 1
    assert (scratch / tf.LOG_NAME).exists()


def test_red_with_a_passing_argv_exits_4_and_writes_nothing(repo, scratch):
    _add_test(repo)
    done = _red(repo, scratch, PASS)
    assert done.returncode == 4
    assert not (scratch / tf.RECORD_NAME).exists()


def test_red_with_no_test_changed_exits_3(repo, scratch):
    (repo / "app.py").write_text("x = 2\n")
    done = _red(repo, scratch)
    assert done.returncode == 3
    assert not (scratch / tf.RECORD_NAME).exists()


def test_a_nonexistent_command_is_refused_and_writes_no_record(repo, scratch):
    _add_test(repo)
    done = _red(repo, scratch, ["/no/such/runner-xyz", "tests"])
    assert done.returncode == 5
    assert not (scratch / tf.RECORD_NAME).exists()


def test_a_timeout_is_refused_and_writes_no_record(repo, scratch, monkeypatch):
    _add_test(repo)
    monkeypatch.setenv("TESTS_FIRST_TIMEOUT", "0.5")
    done = _red(repo, scratch, [sys.executable, "-c", "import time; time.sleep(20)"])
    assert done.returncode == 5
    assert not (scratch / tf.RECORD_NAME).exists()


def test_a_missing_pytest_is_refused_and_an_import_error_never_ran(repo, scratch):
    _add_test(repo)
    missing = _red(repo, scratch, [sys.executable, "-c",
                                   "import sys; sys.stderr.write('No module named pytest'); sys.exit(1)"])
    assert missing.returncode == 5
    assert not (scratch / tf.RECORD_NAME).exists()
    broke = _red(repo, scratch, [sys.executable, "-c", "import product_not_written_yet"])
    assert broke.returncode == 0, broke.stdout
    assert broke.stdout.startswith("TESTS-FIRST: never ran"), broke.stdout
    assert _record(scratch)["never_ran"] == ["test_a"]
    assert _record(scratch)["failed"] == []
    (repo / "tests" / "test_a.py").write_text("def test_a():\n    assert 1\n")
    checked = _run(repo, scratch, "check", "--scratch", str(scratch))
    assert "CHANGED SINCE: tests/test_a.py" in checked.stdout, checked.stdout
    assert "red-before" not in checked.stdout
    # A record from before these keys still reads as it did.
    old = {k: v for k, v in _record(scratch).items()
           if k not in ("failed", "already_green", "never_ran", "broke",
                        "test_files")}
    (scratch / tf.RECORD_NAME).write_text(json.dumps(old))
    again = _run(repo, scratch, "check", "--scratch", str(scratch))
    assert again.stdout.startswith("TESTS-FIRST: red-before"), again.stdout
    assert "CHANGED SINCE" not in again.stdout


PYTEST_OUT = """\
PASSED tests/test_a.py::test_ok
FAILED tests/test_a.py::test_bad - assert 1 == 2
FAILED tests/test_a.py::test_new - AttributeError: module 'app' has no attribute 'f'
1 passed, 2 failed in 0.10s
"""
PYTEST_BROKE = """\
ERROR tests/test_a.py
!!!!!!!!!!!!!!!!!!!! Interrupted: 1 error during collection !!!!!!!!!!!!!!!!!!!!
1 error in 0.10s
"""
XCTEST_OUT = """\
Test Case '-[ATests.ATests testBad]' started.
/x/t.swift:6: error: -[ATests.ATests testBad] : XCTAssertEqual failed: ("2") is not equal to ("3")
Test Case '-[ATests.ATests testBad]' failed (0.035 seconds).
Test Case '-[ATests.ATests testGood]' passed (0.000 seconds).
\t Executed 2 tests, with 1 failure (0 unexpected) in 0.035 (0.036) seconds
"""
SWIFT_TESTING_OUT = """\
\u2714 Test addsUp() passed after 0.001 seconds.
\u2718 Test "named one" recorded an issue at t.swift:9:37: Expectation failed: two() == 3
\u2718 Test "named one" failed after 0.001 seconds with 1 issue.
\u2718 Test run with 2 tests in 0 suites failed after 0.001 seconds with 1 issue.
"""
SWIFT_BROKE = """\
/x/t.swift:11:30: error: cannot find 'gone' in scope
error: Build failed
"""
NODE_OUT = """\
\u2714 adds (0.269ms)
\u2716 fails (0.283ms)
\u2716 crashes (0.031ms)
\u2139 tests 3
\u2139 pass 1
\u2139 fail 2

\u2716 failing tests:

test at a.test.mjs:4:1
\u2716 fails (0.283ms)
  AssertionError [ERR_ASSERTION]: 1 == 2

test at a.test.mjs:5:1
\u2716 crashes (0.031ms)
  TypeError [Error]: x.nothing is not a function
"""
NODE_BROKE = """\
Error [ERR_MODULE_NOT_FOUND]: Cannot find module '/x/missing.mjs'
\u2716 b.test.mjs (39.7ms)
\u2139 tests 1
\u2139 pass 0
\u2139 fail 1
"""
VITEST_OUT = """\
 \u2713 a.test.ts > adds 1ms
 \u00d7 a.test.ts > fails 2ms
   \u2192 expected 1 to be 2 // Object.is equality
 \u00d7 a.test.ts > crashes 0ms
   \u2192 x.nothing is not a function
 Test Files  1 failed (1)
      Tests  2 failed | 1 passed (3)
"""
TAP_OUT = """\
TAP version 13
ok 1 - adds
  ---
  duration_ms: 1
  ...
not ok 2 - crashes
  ---
  failureType: 'testCodeFailure'
  error: 'x.nothing is not a function'
  ...
not ok 3 - fails
  ---
  error: |-
    Expected values to be strictly equal:
  ...
"""
BLOOD_OUT = """\
query-v2 test scope=workspace
a.two is three (depth 0, Direct) native
  fail cases=1: blood failure: assert failed in a:a.two is three (src/a/a_tests.blood:10)
2 != 3

  rerun: blood test 'a.two is three' --engine native
listed=0 picked=2 executed=2 passed=1 failed=1 skipped=0 refused=0
"""
BLOOD_BROKE = """\
refused request: [load] rejected unbound_name: three (src/a/b_tests.blood)
listed=0 picked=0 executed=0 passed=0 failed=0 skipped=0 refused=1
"""


@pytest.mark.parametrize("output,failed,passed,never,broke", [
    (PYTEST_OUT, ["tests/test_a.py::test_bad"], ["tests/test_a.py::test_ok"],
     ["tests/test_a.py::test_new"], False),
    (PYTEST_BROKE, [], [], [], True),
    (XCTEST_OUT, ["ATests.testBad"], ["ATests.testGood"], [], False),
    (SWIFT_TESTING_OUT, ["named one"], ["addsUp"], [], False),
    (SWIFT_BROKE, [], [], [], True),
    (NODE_OUT, ["fails"], ["adds"], ["crashes"], False),
    (NODE_BROKE, [], [], [], True),
    (VITEST_OUT, ["a.test.ts::fails"], ["a.test.ts::adds"],
     ["a.test.ts::crashes"], False),
    (TAP_OUT, ["fails"], ["adds"], ["crashes"], False),
    (BLOOD_OUT, ["a.two is three"], None, [], False),
    (BLOOD_BROKE, [], None, [], True),
], ids=["pytest", "pytest-broke", "xctest", "swift-testing", "swift-broke",
        "node", "node-broke", "vitest", "node-tap", "blood", "blood-broke"])
def test_read_run_reads_each_runner(output, failed, passed, never, broke):
    read = tf.read_run(output)
    assert read["readable"] is True
    assert (read["failed"], read["never_ran"], read["broke"]) == (failed, never, broke)
    if passed is None:
        assert read["passed"] is None
    else:
        assert read["passed"] == passed


def test_read_run_says_when_it_cannot_read():
    assert tf.read_run("something else entirely\n")["readable"] is False


@pytest.mark.parametrize("argv", [
    ["sh", "-c", "exit 127"], ["sh", "-c", "exit 126"],
    ["bash", "-c", "borrowed: x (from y"],
    ["sh", "-c", "exit 4", "pytest"], ["sh", "-c", "exit 5", "pytest"],
], ids=["not-found", "not-runnable", "syntax", "pytest-usage", "pytest-no-tests"])
def test_a_run_that_ran_no_test_is_refused_as_red(repo, scratch, argv):
    _add_test(repo)
    done = _red(repo, scratch, argv)
    assert done.returncode == 5, done.stdout
    assert "so no test ran" in done.stdout
    assert not (scratch / tf.RECORD_NAME).exists()


def test_a_second_red_exits_2_and_keeps_the_first(repo, scratch):
    _add_test(repo)
    assert _red(repo, scratch).returncode == 0
    first = (scratch / tf.RECORD_NAME).read_text()
    assert _red(repo, scratch).returncode == 2
    assert (scratch / tf.RECORD_NAME).read_text() == first


def test_a_product_file_dirty_at_red_time_lands_in_others(repo, scratch):
    _add_test(repo)
    (repo / "app.py").write_text("x = 2\n")
    assert _red(repo, scratch).returncode == 0
    assert _record(scratch)["others"] == ["app.py"]


def test_a_baseline_dirty_product_file_is_excluded(repo, scratch):
    _add_test(repo)
    (repo / "app.py").write_text("x = 2\n")
    (scratch / "pre-ship-status.txt").write_text(" M app.py\n")
    assert _red(repo, scratch).returncode == 0
    assert _record(scratch)["others"] == []


def test_check_says_red_before_for_a_recorded_red_run(repo, scratch, tmp_path):
    _add_test(repo)
    assert _red(repo, scratch).returncode == 0
    plan = _plan(tmp_path, ["app.py"])
    done = _run(repo, scratch, "check", "--scratch", str(scratch),
                "--plan", str(plan))
    assert done.returncode == 0
    lines = done.stdout.splitlines()
    assert lines[0].startswith("TESTS-FIRST: red-before")
    assert "TESTS: tests/test_a.py" in lines
    assert any(line.startswith("RERUN: cd ") for line in lines)


def test_check_says_not_first_when_a_planned_file_was_dirty(repo, scratch,
                                                            tmp_path):
    _add_test(repo)
    (repo / "app.py").write_text("x = 2\n")
    assert _red(repo, scratch).returncode == 0
    plan = _plan(tmp_path, ["app.py"])
    done = _run(repo, scratch, "check", "--scratch", str(scratch),
                "--plan", str(plan))
    assert done.returncode == 0
    assert done.stdout.splitlines()[0].startswith("TESTS-FIRST: not-first")
    assert "app.py" in done.stdout.splitlines()[0]


def test_check_lists_unplanned_dirt_as_also_dirty(repo, scratch, tmp_path):
    _add_test(repo)
    (repo / "other.py").write_text("y = 2\n")
    assert _red(repo, scratch).returncode == 0
    plan = _plan(tmp_path, ["app.py"])
    done = _run(repo, scratch, "check", "--scratch", str(scratch),
                "--plan", str(plan))
    assert done.stdout.splitlines()[0].startswith("TESTS-FIRST: red-before")
    assert "ALSO DIRTY (not in the plan): other.py" in done.stdout


def test_none_writes_a_record_and_check_reports_it(repo, scratch):
    done = _run(repo, scratch, "none", "--scratch", str(scratch),
                "--reason", "a brief change has nothing a test can check")
    assert done.returncode == 0, done.stderr
    assert _record(scratch)["kind"] == "none"
    checked = _run(repo, scratch, "check", "--scratch", str(scratch))
    assert checked.returncode == 0
    assert checked.stdout.splitlines()[0].startswith("TESTS-FIRST: none — a brief")


def test_none_refuses_a_short_reason_and_an_existing_record(repo, scratch):
    short = _run(repo, scratch, "none", "--scratch", str(scratch),
                 "--reason", "no")
    assert short.returncode != 0
    assert not (scratch / tf.RECORD_NAME).exists()
    assert _run(repo, scratch, "none", "--scratch", str(scratch),
                "--reason", "nothing a test could check").returncode == 0
    again = _run(repo, scratch, "none", "--scratch", str(scratch),
                 "--reason", "nothing a test could check")
    assert again.returncode == 2


def test_check_with_no_record_exits_1(repo, scratch):
    done = _run(repo, scratch, "check", "--scratch", str(scratch))
    assert done.returncode == 1
    assert done.stdout.splitlines()[0] == "TESTS-FIRST: not-recorded"


def test_check_after_a_recorded_test_is_deleted_is_invalid(repo, scratch):
    _add_test(repo)
    assert _red(repo, scratch).returncode == 0
    (repo / "tests" / "test_a.py").unlink()
    done = _run(repo, scratch, "check", "--scratch", str(scratch))
    assert done.returncode == 2
    first = done.stdout.splitlines()[0]
    assert first.startswith("TESTS-FIRST: invalid")
    assert "a test written first was removed: tests/test_a.py" in first


def test_check_with_unreadable_json_is_invalid(repo, scratch):
    (scratch / tf.RECORD_NAME).write_text("{not json")
    done = _run(repo, scratch, "check", "--scratch", str(scratch))
    assert done.returncode == 2
    assert done.stdout.startswith("TESTS-FIRST: invalid")


# --- a restarted card: product files an earlier run left ---------------------------

def _inherit(repo, scratch, *names):
    (scratch / "pre-ship-inherited.txt").write_text("".join(
        "%s  %s\n" % (hashlib.sha256((repo / n).read_bytes()).hexdigest(), n)
        for n in names))


def test_inherited_product_files_are_named_and_never_red_before(repo, scratch, tmp_path):
    _add_test(repo, "tests/test_old.py")
    (repo / "app.py").write_text("x = 2\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "the first run")
    _inherit(repo, scratch, "app.py", "tests/test_old.py")
    assert _run(repo, scratch, "none", "--scratch", str(scratch),
                "--reason", "the work was already there").returncode == 0
    assert _record(scratch)["kind"] == "inherited"
    checked = _run(repo, scratch, "check", "--scratch", str(scratch))
    assert checked.stdout.startswith("TESTS-FIRST: inherited")
    assert "1 product file(s)" in checked.stdout and "failed first" not in checked.stdout

    (scratch / tf.RECORD_NAME).unlink()
    assert _red(repo, scratch).returncode == 3
    _add_test(repo, "tests/test_new.py")
    assert _red(repo, scratch).returncode == 0
    record = _record(scratch)
    assert record["tests"] == ["tests/test_new.py"] and record["others"] == []
    assert record["inherited"] == ["app.py", "tests/test_old.py"]
    lines = _run(repo, scratch, "check", "--scratch", str(scratch), "--plan",
                 str(_plan(tmp_path, ["app.py"]))).stdout.splitlines()
    assert lines[0].startswith("TESTS-FIRST: inherited")
    assert lines[0].endswith("; 1 new test file(s) failed first")
    assert "TESTS: tests/test_new.py" in lines
    assert any(line.startswith("RERUN: cd ") for line in lines)


def test_an_inherited_file_changed_again_is_not_first(repo, scratch, tmp_path):
    (repo / "app.py").write_text("x = 2\n")
    _inherit(repo, scratch, "app.py")
    (repo / "app.py").write_text("x = 3\n")
    _add_test(repo)
    assert _red(repo, scratch).returncode == 0
    checked = _run(repo, scratch, "check", "--scratch", str(scratch), "--plan",
                   str(_plan(tmp_path, ["app.py"])))
    assert checked.stdout.startswith("TESTS-FIRST: not-first"), checked.stdout

    # Only inherited tests and no product file: recorded as today.
    (repo / "app.py").write_text("x = 1\n")
    (scratch / tf.RECORD_NAME).unlink()
    _inherit(repo, scratch, "tests/test_a.py")
    assert _red(repo, scratch).returncode == 0
    record = _record(scratch)
    assert record["tests"] == ["tests/test_a.py"] and "inherited" not in record
