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
    ("host/tests/conftest.py", True),
    ("test_a.py", True),
    ("pkg/a_test.py", True),
    ("conftest.py", True),
    ("host/dark_army_daemon/merges.py", False),
    ("host/dark_army_daemon/testing_notes.py", False),
    ("panel/Tests/BobPanelTests/CardChangeGroupsTests.swift", True),
    ("ios/BobPhoneTests/ModelsTests.swift", True),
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
    ("README.md", False),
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


def test_a_missing_pytest_is_refused_but_an_import_error_is_a_red(repo, scratch):
    _add_test(repo)
    missing = _red(repo, scratch, [sys.executable, "-c",
                                   "import sys; sys.stderr.write('No module named pytest'); sys.exit(1)"])
    assert missing.returncode == 5
    assert not (scratch / tf.RECORD_NAME).exists()
    genuine = _red(repo, scratch, [sys.executable, "-c", "import product_not_written_yet"])
    assert genuine.returncode == 0, genuine.stdout
    assert (scratch / tf.RECORD_NAME).exists()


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
