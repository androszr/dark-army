"""`tools/flaky_tests.py`: the fourth answer about a red test, and its record.

FLAKY is given only with proof that the change does not reach the test and
that it passes alone, so nearly every case here is a YOURS. The reach cases
run the real kernel fence on a throwaway repository; the order of the rule and
the record use stand-ins.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests import waits

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("flaky_tests_tool", REPO / "tools/flaky_tests.py")
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)

PYTEST = str(Path(sys.executable).with_name("pytest"))
DIGEST = "0123456789abcdef"

_HEAD = "import os\nimport subprocess\nfrom pathlib import Path\n\nimport pytest\n\n" \
        "ROOT = Path(__file__).resolve().parents[2]\n" \
        "TARGET = ROOT / ('pan' + 'el') / ('thing.sw' + 'ift')\n\n\n"

FILES = {
    "host/pytest.ini": "[pytest]\n",
    "host/dark_army_daemon/__init__.py": "",
    "host/dark_army_daemon/core.py": "VALUE = 1\n",
    "host/dark_army_daemon/mod.py": "VALUE = 2\n",
    "host/tests/__init__.py": "",
    "host/tests/conftest.py": "from dark_army_daemon import core  # noqa: F401\n",
    "host/tests/test_thing.py": "def test_plain():\n    assert True\n",
    "host/tests/test_reach.py": "from dark_army_daemon import mod\n\n\n"
                                "def test_mod():\n    assert mod.VALUE\n",
    "host/tests/test_other.py": "def test_other():\n    assert True\n",
    "host/tests/test_cases.py": _HEAD
    + "def test_composed():\n    assert TARGET.read_text()\n\n\n"
    + "def test_child():\n    subprocess.run(['/bin/cat', str(TARGET)], check=True)\n\n\n"
    + "def test_child_ignored():\n    subprocess.run(['/bin/cat', str(TARGET)])\n\n\n"
    + "def test_lists():\n    assert os.listdir(TARGET.parent)\n\n\n"
    + "def test_history():\n    subprocess.run(['git', '-C', str(ROOT), 'show',\n"
    + "                    'HEAD:pan' + 'el/thing.sw' + 'ift'], check=True)\n\n\n"
    + "def test_red():\n    assert False\n\n\n"
    + "def test_skipped():\n    pytest.skip('no')\n\n\n"
    + "def test_env():\n    assert 'FLAKY_DISTURBED' not in os.environ\n\n\n"
    + "@pytest.fixture\ndef clean_after():\n    yield\n"
    + "    assert 'FLAKY_DISTURBED' not in os.environ\n\n\n"
    + "def test_teardown(clean_after):\n    pass\n",
    "panel/thing.swift": "let one = 1\n",
    "panel/extra.swift": "let two = 2\n",
}


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
                          cwd=cwd, check=True, capture_output=True, text=True).stdout


@pytest.fixture(scope="module")
def _template(tmp_path_factory) -> Path:
    repo = tmp_path_factory.mktemp("flaky-template") / "repo"
    for name, body in FILES.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    _git(repo, "init", "-q", "-b", "main", ".")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "init")
    return repo


class Case:
    def __init__(self, repo: Path, scratch: Path, record: Path):
        self.repo, self.scratch, self.record = repo, scratch, record
        self.mark_head()

    def mark_head(self):
        (self.scratch / "pre-ship-head.txt").write_text(_git(self.repo, "rev-parse", "HEAD"))

    def edit(self, name: str, text: str = "// changed\n"):
        with (self.repo / name).open("a", encoding="utf-8") as fh:
            fh.write(text)

    def check(self, ident="tests/test_thing.py::test_plain", **kw) -> str:
        return tool.check(str(self.repo), str(self.scratch), PYTEST, DIGEST, ident, **kw)

    def rows(self) -> list:
        if not self.record.exists():
            return []
        return [json.loads(line) for line in self.record.read_text().splitlines()]


@pytest.fixture
def case(tmp_path, _template, monkeypatch) -> Case:
    repo = tmp_path / "card-abcd1234"
    shutil.copytree(_template, repo, symlinks=True)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    record = tmp_path / "state" / "flaky-tests.jsonl"
    monkeypatch.setenv("DARK_ARMY_FLAKY_RECORD", str(record))
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    # The control's line must arrive; how fast a busy Mac logs it is no promise.
    monkeypatch.setattr(tool, "LOG_WAIT_S", waits.PROCESS_WAIT_S)
    return Case(repo, scratch, record)


@pytest.fixture(scope="module")
def fence(tmp_path_factory):
    """The real fence applies and its log can be read on this Mac."""
    path = os.path.realpath(tmp_path_factory.mktemp("probe") / "secret")
    Path(path).write_text("x")
    tag = tool.new_tag()
    started = time.time()
    try:
        _pid, code, _out = tool.run_process(
            [tool.SANDBOX_EXEC, "-p", tool.profile([path], [], [], tag), "/bin/cat", path],
            str(Path(path).parent), 30)
        seen = []
        while not seen and time.time() < started + 30:
            seen = tool.read_log(tag, started)
            time.sleep(0.5)
    except Exception as exc:  # noqa: BLE001 — any refusal means: no fence here
        pytest.skip(f"the kernel fence cannot be used here: {exc}")
    if code == 0 or not seen:
        pytest.skip("sandbox-exec cannot apply a profile here, or the log cannot be read")


def _never(*_args, **_kw):
    raise AssertionError("nothing may run before the rule has passed this line")


def _passes(argv, cwd, timeout):
    """A stand-in runner: the fenced rerun is green, the control dies."""
    if "/bin/cat" in argv:
        return 4242, -9, ""
    return 1, 0, "%s PASSED [100%%]\n" % argv[-1]


def _control_seen(_tag, _start):
    return [(4242, "Sandbox: cat(4242) deny(1)")]


def _ticking():
    state = {"now": 1000.0}

    def clock():
        state["now"] += 5
        return state["now"]

    return clock


def _stubbed(case, **kw):
    kw.setdefault("runner", _passes)
    kw.setdefault("log_reader", _control_seen)
    kw.setdefault("sleep", lambda _s: None)
    kw.setdefault("clock", _ticking())
    return case.check(**kw)


def _yours(line: str, ident: str, word: str):
    assert line.startswith(f"YOURS {ident} (green at baseline) — "), line
    assert word in line, line


# --- the real fence ----------------------------------------------------------

def test_an_unreached_green_test_is_flaky(case, fence):
    case.edit("panel/thing.swift")
    line = case.check()
    assert line.startswith("FLAKY tests/test_thing.py::test_plain "), line
    assert "named 1 time" in line
    assert [r["test"] for r in case.rows()] == ["tests/test_thing.py::test_plain"]


def test_a_test_that_imports_the_changed_module_is_yours(case, fence):
    case.edit("host/dark_army_daemon/mod.py", "# changed\n")
    ident = "tests/test_reach.py::test_mod"
    _yours(case.check(ident), ident, "names")


def test_a_change_loaded_by_conftest_reaches_the_test(case, fence):
    case.edit("host/dark_army_daemon/core.py", "# changed\n")
    ident = "tests/test_thing.py::test_plain"
    _yours(case.check(ident), ident, "alone")


@pytest.mark.parametrize("name, word", [
    ("composed", "alone"), ("child", "alone"), ("child_ignored", "touched"),
    ("history", "alone")])
def test_a_test_that_reaches_a_changed_file_is_yours(case, fence, name, word):
    case.edit("panel/thing.swift")
    ident = f"tests/test_cases.py::test_{name}"
    _yours(case.check(ident), ident, word)
    assert case.rows() == []


def test_a_test_that_lists_the_folder_of_an_added_file_is_yours(case, fence):
    (case.repo / "panel/new.swift").write_text("let three = 3\n")
    ident = "tests/test_cases.py::test_lists"
    _yours(case.check(ident), ident, "alone")


def test_a_change_committed_earlier_on_the_branch_still_counts(case, fence):
    _git(case.repo, "checkout", "-q", "-b", "card/x")
    case.edit("panel/thing.swift")
    _git(case.repo, "commit", "-qam", "earlier run")
    case.mark_head()
    ident = "tests/test_cases.py::test_composed"
    _yours(case.check(ident), ident, "alone")


@pytest.mark.parametrize("name", ["red", "skipped"])
def test_a_test_that_does_not_pass_alone_is_yours(case, fence, name):
    case.edit("panel/thing.swift")
    ident = f"tests/test_cases.py::test_{name}"
    _yours(case.check(ident), ident, "alone")


def test_a_changed_test_file_beside_the_test_is_yours(case, fence):
    """Pytest asks about every file beside the one it collects, so the fence
    ends the rerun: the stricter answer."""
    case.edit("host/tests/test_other.py",
              "\nimport os\nos.environ['FLAKY_DISTURBED'] = '1'\n")
    ident = "tests/test_cases.py::test_env"
    _yours(case.check(ident), ident, "alone")


# --- the order of the rule, with stand-ins -----------------------------------

_ID = "tests/test_thing.py::test_plain"


def test_a_deleted_path_is_yours(case):
    (case.repo / "panel/extra.swift").unlink()
    _yours(_stubbed(case, runner=_never), _ID, "watched")


def test_a_symlinked_path_is_yours(case):
    (case.repo / "panel/link.swift").symlink_to("thing.swift")
    _yours(_stubbed(case, runner=_never), _ID, "watched")


def test_an_empty_change_is_yours(case):
    _yours(_stubbed(case, runner=_never), _ID, "empty")


def test_an_unreadable_baseline_is_yours(case):
    case.edit("panel/thing.swift")
    (case.scratch / "pre-ship-head.txt").unlink()
    _yours(_stubbed(case, runner=_never), _ID, "change")


def test_a_path_named_by_the_test_is_yours_without_a_run(case):
    case.edit("host/tests/test_thing.py", "\n")
    _yours(_stubbed(case, runner=_never), _ID, "names")


def test_a_path_with_a_quote_is_yours(case):
    (case.repo / 'panel/od"d.swift').write_text("x\n")
    _yours(_stubbed(case, runner=_never), _ID, "quote")


def test_no_sandbox_is_yours(case):
    case.edit("panel/thing.swift")

    def refused(argv, cwd, timeout):
        return 1, 71, "sandbox-exec: sandbox_apply: Operation not permitted\n"

    _yours(_stubbed(case, runner=refused), _ID, "alone")
    assert case.rows() == []


def test_a_control_missing_from_the_log_is_yours(case):
    case.edit("panel/thing.swift")
    _yours(_stubbed(case, log_reader=lambda _t, _s: []), _ID, "control")


def test_another_process_in_the_log_is_yours(case):
    case.edit("panel/thing.swift")

    def both(_tag, _start):
        return [(77, "Sandbox: cat(77) deny(1)"), (4242, "Sandbox: cat(4242) deny(1)")]

    _yours(_stubbed(case, log_reader=both), _ID, "touched")


@pytest.mark.parametrize("disturbed", [True, False])
def test_changed_test_files_run_in_one_process_with_it(case, disturbed):
    case.edit("host/tests/test_other.py", "\n")
    unfenced = []

    def runner(argv, cwd, timeout):
        if argv[0] == tool.SANDBOX_EXEC:
            return _passes(argv, cwd, timeout)
        unfenced.append(argv[-2:])
        return 1, 1, "%s %s\n" % (argv[-1], "FAILED" if disturbed else "PASSED")

    line = _stubbed(case, runner=runner)
    assert unfenced == [["tests/test_other.py", _ID]]
    if disturbed:
        _yours(line, _ID, "one process")
    else:
        assert line.startswith("FLAKY "), line


def test_a_disturbance_only_at_teardown_is_yours(case):
    """Pytest prints PASSED for the body and then ERROR for the teardown."""
    case.edit("host/tests/test_other.py",
              "\nimport os\nos.environ['FLAKY_DISTURBED'] = '1'\n")
    ident = "tests/test_cases.py::test_teardown"

    def runner(argv, cwd, timeout):
        if argv[0] == tool.SANDBOX_EXEC:
            return _passes(argv, cwd, timeout)
        return tool.run_process(argv, cwd, timeout)

    _yours(_stubbed(case, ident=ident, runner=runner), ident, "one process")
    assert case.rows() == []


def test_every_run_is_cut_to_the_time_left(case):
    case.edit("host/tests/test_other.py", "\n")
    given = []

    def runner(argv, cwd, timeout):
        given.append(timeout)
        if argv[0] == tool.SANDBOX_EXEC:
            return _passes(argv, cwd, timeout)
        return 1, 0, "%s PASSED\n" % argv[-1]

    assert _stubbed(case, runner=runner, within=100).startswith("FLAKY ")
    assert len(given) == 3 and all(0 < t <= 100 for t in given), given
    # The rerun and the one-process run share it: the later one gets less.
    assert given[2] < given[0]


def test_time_spent_is_yours(case):
    case.edit("panel/thing.swift")
    _yours(_stubbed(case, runner=_never, within=1), _ID, "time")


def test_the_control_is_read_after_the_rerun(case):
    case.edit("panel/thing.swift")
    order = []

    def runner(argv, cwd, timeout):
        order.append("control" if "/bin/cat" in argv else "rerun")
        return _passes(argv, cwd, timeout)

    assert _stubbed(case, runner=runner).startswith("FLAKY ")
    assert order == ["rerun", "control"]


def test_a_record_that_cannot_be_written_is_yours(case, monkeypatch, tmp_path):
    case.edit("panel/thing.swift")
    blocker = tmp_path / "blocker"
    blocker.write_text("a file, not a folder")
    monkeypatch.setenv("DARK_ARMY_FLAKY_RECORD", str(blocker / "flaky.jsonl"))
    _yours(_stubbed(case), _ID, "record")


def test_the_state_fence_refuses_the_real_record(case, monkeypatch, tmp_path):
    case.edit("panel/thing.swift")
    monkeypatch.delenv("DARK_ARMY_FLAKY_RECORD")
    monkeypatch.setenv("DARK_ARMY_STATE_FENCE", "1")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    _yours(_stubbed(case), _ID, "record")
    assert not (tmp_path / "home").exists()
    assert tool.record_path() is None


# --- the record --------------------------------------------------------------

def test_the_record_holds_every_field_and_is_private(case):
    case.edit("panel/thing.swift")
    (case.scratch / "gate-pytest-touched-d1-a0.log").write_text(
        f"argv: pytest\nFAILED {_ID} - AssertionError: {'x' * 400}\n")
    assert _stubbed(case).startswith("FLAKY ")
    (row,) = case.rows()
    assert set(row) == {"v", "at", "test", "card", "root", "head", "digest", "load",
                        "cores", "failure", "log"}
    assert (row["v"], row["test"], row["card"], row["digest"]) == (1, _ID, "abcd1234", DIGEST)
    assert row["head"] == _git(case.repo, "rev-parse", "HEAD").strip()
    assert row["failure"].startswith("AssertionError: x") and len(row["failure"]) == 300
    assert row["log"].endswith("gate-pytest-touched-d1-a0.log")
    assert row["cores"] >= 1 and row["load"] >= 0
    assert stat.S_IMODE(case.record.stat().st_mode) == 0o600
    assert stat.S_IMODE(case.record.parent.stat().st_mode) == 0o700


def test_one_row_for_each_red_gate_log(case):
    case.edit("panel/thing.swift")
    log = case.scratch / "gate-pytest-touched-d1-a0.log"
    log.write_text(f"FAILED {_ID} - boom\n")
    _stubbed(case)
    assert "named 1 time" in _stubbed(case)
    assert len(case.rows()) == 1
    later = case.scratch / "gate-pytest-touched-d1-a1.log"
    later.write_text(f"FAILED {_ID} - boom\n")
    os.utime(later, (time.time() + 5, time.time() + 5))
    assert "named 2 time" in _stubbed(case)
    assert len(case.rows()) == 2


def test_the_record_is_trimmed(case):
    case.record.parent.mkdir(parents=True)
    case.record.write_text("".join(json.dumps({"test": f"t{i}"}) + "\n" for i in range(5000)))
    case.edit("panel/thing.swift")
    assert _stubbed(case).startswith("FLAKY ")
    rows = case.rows()
    assert len(rows) == tool.KEEP_ROWS == 4000
    assert rows[-1]["test"] == _ID and rows[0]["test"] == "t1001"
    assert stat.S_IMODE(case.record.stat().st_mode) == 0o600
    assert not list(case.record.parent.glob("*.tmp"))


def _at(days_ago: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - days_ago * 86400))


def test_list_counts_most_often_first_and_marks_three_cards(case, capsys):
    case.record.parent.mkdir(parents=True)
    rows = [{"test": "a::one", "card": "c1", "at": _at(1), "load": 3.0, "failure": "old"},
            {"test": "b::two", "card": "c1", "at": _at(3), "load": 12.5, "failure": "first"},
            {"test": "b::two", "card": "c2", "at": _at(2), "load": 4.0, "failure": "mid"},
            {"test": "b::two", "card": "c3", "at": _at(1), "load": 2.0, "failure": "newest"},
            {"test": "c::ancient", "card": "c9", "at": _at(90)}]
    case.record.write_text("".join(json.dumps(r) + "\n" for r in rows))
    assert tool.main(["list", "--json"]) == 0
    listed = json.loads(capsys.readouterr().out)["tests"]
    assert [t["test"] for t in listed] == ["b::two", "a::one"]
    two = listed[0]
    assert (two["count"], two["cards"], two["load"], two["failure"]) == (3, 3, 12.5, "newest")
    assert two["first"] < two["last"]
    assert tool.main(["list"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("LOOK b::two") and lines[1].startswith("a::one")


def test_list_tolerates_old_and_broken_lines(case, capsys):
    case.record.parent.mkdir(parents=True)
    case.record.write_text('{"test": "a::one", "later_key": [1]}\nnot json\n[1]\n{}\n')
    assert tool.main(["list", "--days", "30"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("a::one")
    assert "3 line(s) skipped" in out[-1]


def test_list_without_a_record_says_so(case, capsys):
    assert tool.main(["list"]) == 0
    assert "no flaky test" in capsys.readouterr().out
