"""The line recorder (`tests/line_record.py`): what each test ran, read and
started, and nothing at all unless it is asked for.

Each recording is a pytest of its own over a tiny project in a temporary
folder that holds a copy of the plugin.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests import conftest, line_record

pytestmark = pytest.mark.skipif(not hasattr(sys, "monitoring"),
                                reason="sys.monitoring is Python 3.12 or later")

CALC = '''\
def pick(n):
    if n > 0:
        return "up"
    return "down"


def total(values):
    found = 0
    for value in values:
        found += value
    return found


def built():
    return 41
'''
CALC_FILE = "host/dark_army_daemon/calc.py"

TESTS = '''\
import os
import subprocess
import sys
from pathlib import Path

import pytest

from dark_army_daemon import calc

NOTE = Path(__file__).resolve().parents[2] / "note.txt"


@pytest.fixture(scope="module")
def wide():
    subprocess.run([sys.executable, "-c", "pass"], check=True)
    return calc.built()


def test_first_user(wide):
    assert wide == 41


def test_second_user(wide):
    assert wide == 41


def test_both_ways():
    assert [calc.pick(1), calc.pick(-1)] == ["up", "down"]


def test_one_way_again():
    assert calc.pick(1) == "up"
    assert calc.total([1, 2]) == 3


@pytest.mark.parametrize("n", [5, 6, 7])
def test_rows(n):
    assert calc.pick(n) == "up"


def test_starts():
    # A pytest this run starts must not record into the same folder.
    assert "DARK_ARMY_LINE_RECORD" not in os.environ
    subprocess.run([sys.executable, "-c", "pass"], check=True)


def test_reads_and_writes(tmp_path):
    assert NOTE.read_text() == "hello"
    (tmp_path / "out.txt").write_text("x")


def test_fails():
    assert calc.pick(0) == "up"


def test_quiet():
    found = [sys.monitoring.get_tool(i) for i in range(6)]
    assert "dark-army-line-record" not in found
'''


def _project(root: Path) -> Path:
    for rel, text in (("host/pytest.ini", "[pytest]\n"),
                      ("host/tests/__init__.py", ""),
                      ("host/dark_army_daemon/__init__.py", ""),
                      (CALC_FILE, CALC),
                      ("host/tests/test_calc.py", TESTS),
                      ("note.txt", "hello")):
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    shutil.copy(line_record.__file__, root / "host/tests/line_record.py")
    return root


def _run(root: Path, record: "Path | None", *args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    for name in (line_record.ENV, "PYTEST_ADDOPTS", "PYTEST_XDIST_WORKER"):
        env.pop(name, None)
    if record is not None:
        env[line_record.ENV] = str(record)
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "-p", "tests.line_record", *args],
        cwd=root / "host", env=env, capture_output=True, text=True, timeout=120)


@pytest.fixture(scope="module")
def rows(tmp_path_factory) -> dict:
    root = _project(tmp_path_factory.mktemp("recorded"))
    out = root / "record"
    done = _run(root, out, "-k", "not test_quiet")
    assert done.returncode == 1, done.stdout + done.stderr  # test_fails
    assert [p.name for p in out.iterdir()] == ["lines-main.jsonl"]
    found = [json.loads(line)
             for line in (out / "lines-main.jsonl").read_text().splitlines()]
    return {row["id"].split("::")[1]: row for row in found}


def test_each_test_has_one_line_with_the_product_lines_it_ran(rows):
    assert len(rows) == 10
    assert rows["test_both_ways"]["lines"] == {CALC_FILE: [2, 3, 4]}
    # Seen before by another test, and seen again.
    assert rows["test_one_way_again"]["lines"] == {CALC_FILE: [2, 3, 8, 9, 10, 11]}
    assert rows["test_both_ways"]["seconds"] > 0
    assert rows["test_both_ways"]["outcome"] == "passed"
    assert rows["test_fails"]["outcome"] == "failed"


def test_both_sides_of_a_branch_and_a_loop_are_jumps(rows):
    both = rows["test_both_ways"]["jumps"][CALC_FILE]
    assert [2, 3] in both and [2, 4] in both
    one = rows["test_one_way_again"]["jumps"][CALC_FILE]
    assert [2, 3] in one and [2, 4] not in one
    # Into the body (its first instruction stores the loop's name, on the
    # `for` line), back round, and out.
    assert [9, 9] in one and [10, 9] in one and [9, 11] in one


def test_a_table_row_says_its_position(rows):
    assert [rows[f"test_rows[{n}]"]["rows"] for n in (5, 6, 7)] == [
        {"n": 0}, {"n": 1}, {"n": 2}]
    assert rows["test_both_ways"]["rows"] == {}


def test_a_started_program_marks_the_test(rows):
    assert rows["test_starts"]["program"] is True
    assert rows["test_both_ways"]["program"] is False


def test_a_wide_fixture_counts_for_every_test_that_uses_it(rows):
    for name in ("test_first_user", "test_second_user"):
        assert rows[name]["program"] is True, name
        assert rows[name]["lines"] == {CALC_FILE: [15]}, name


def test_files_read_are_listed_and_files_written_are_not(rows):
    assert rows["test_reads_and_writes"]["files"] == ["note.txt"]
    assert rows["test_both_ways"]["files"] == []


def test_each_xdist_worker_writes_its_own_file(tmp_path):
    pytest.importorskip("xdist")
    root = _project(tmp_path)
    out = root / "record"
    done = _run(root, out, "-n", "2", "-k", "test_rows or test_starts")
    assert done.returncode == 0, done.stdout + done.stderr
    files = sorted(p.name for p in out.iterdir())
    assert files and set(files) <= {"lines-gw0.jsonl", "lines-gw1.jsonl"}
    assert sum(len((out / n).read_text().splitlines()) for n in files) == 4


def test_without_the_variable_nothing_is_registered_or_written(tmp_path):
    root = _project(tmp_path)
    before = sorted(p for p in root.rglob("*") if p.name.endswith(".jsonl"))
    done = _run(root, None, "-k", "test_quiet")
    assert done.returncode == 0, done.stdout + done.stderr
    assert sorted(p for p in root.rglob("*") if p.name.endswith(".jsonl")) == before == []


class _Plugins:
    def __init__(self):
        self.names = []

    def is_registered(self, plugin):
        return False

    def register(self, plugin, name):
        self.names.append(name)


@pytest.mark.parametrize("folder,registered", [(None, False), ("", False), ("x", True)],
                         ids=["unset", "empty", "set"])
def test_conftest_registers_the_recorder_only_when_asked(monkeypatch, folder, registered):
    if folder is None:
        monkeypatch.delenv(line_record.ENV, raising=False)
    else:
        monkeypatch.setenv(line_record.ENV, folder)
    config = type("Config", (), {"pluginmanager": _Plugins()})()
    conftest.pytest_configure(config)
    assert ("dark-army-line-record" in config.pluginmanager.names) is registered
