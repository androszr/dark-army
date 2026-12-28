"""`tools/fault_check.py`: planted mistakes, which tests noticed, and judging a
removal. The runs use a tiny project of their own in real sealed boxes; no
test starts a real suite.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))

import fault_check  # noqa: E402

fault_box = fault_check.fault_box
HERE = Path(__file__).resolve().parent

sealed = pytest.mark.skipif(
    fault_box.INSIDE_ENV in os.environ or not os.path.exists(fault_box.SANDBOX)
    or not hasattr(sys, "monitoring"),
    reason="no seal to run in here: already in a box, or no sandbox-exec")


# --- the kinds of fault -----------------------------------------------------------

def _planted(source: str, kind: str) -> list[str]:
    raw = source.encode()
    return [fault_check.apply_change(raw, f["span"], f["new"]).decode()
            for f in fault_check.faults_in(raw) if f["kind"] == kind]


def _results(changed: list[str], expression: str) -> set:
    out = set()
    for source in changed:
        space: dict = {}
        exec(source, space)  # a small sample written by this test
        out.add(eval(expression, space))
    return out


@pytest.mark.parametrize("kind, source, expression, before, after", [
    ("compare", "def f(a):\n    return a < 2\n", "f(1)", True, False),
    ("andor", "def f(a, b):\n    return a and b\n", "f(1, 0)", 0, 1),
    ("not", "def f(a):\n    return not a\n", "f(1)", False, True),
    ("cond", "def f(a):\n    if a:\n        return 1\n    return 2\n", "f(1)", 1, 2),
    ("bool", "def f():\n    return True\n", "f()", True, False),
    ("number", "def f():\n    return 4\n", "f()", 4, 5),
    ("drop", "def f(x=()):\n    y = []\n    y.append(1)\n    return len(y)\n",
     "f()", 1, 0),
    ("return", "def f(a):\n    return a\n", "f(3)", 3, None),
])
def test_each_kind_of_code_fault_changes_behaviour(kind, source, expression,
                                                    before, after):
    assert _results([source], expression) == {before}
    assert after in _results(_planted(source, kind), expression)


@pytest.mark.parametrize("kind, pattern, text, before", [
    ("alternative", r"^(?:cat|dog)$", "dog", True),
    ("quantifier", r"^a+$", "", False),
    ("class", r"^\d$", "7", True),
    ("anchor", r"^ab", "xab", False),
])
def test_each_kind_of_pattern_fault_compiles_and_changes_a_match(
        kind, pattern, text, before):
    source = "import re\nPATTERN = re.compile(r'%s')\n" % pattern
    changed = _planted(source, kind)
    answers = _results(changed, "bool(PATTERN.search(%r))" % text)
    assert bool(re.search(pattern, text)) is before
    assert changed and (not before) in answers


@pytest.mark.parametrize("source, expression", [
    ("NAMES = frozenset({'a', 'b'})\n", "len(NAMES)"),
    ("NAMES = ['a', 'b']\n", "len(NAMES)"),
    ("NAMES = {'a': 1, 'b': 2}\n", "len(NAMES)"),
])
def test_one_entry_is_dropped_from_a_table(source, expression):
    assert _results(_planted(source, "entry"), expression) == {1}


def test_a_constant_set_at_import_names_itself_and_runs_no_function():
    found = fault_check.faults_in(b"LIMIT = 5\n\ndef f(a=1):\n    return a\n")
    constant = [f for f in found if f["name"] == "LIMIT"]
    assert constant and all(f["function"] is None for f in constant)
    # A default runs at import and belongs to nobody, so nothing is planted.
    assert {f["line"] for f in found} == {1, 4}


def test_a_constant_is_run_against_the_tests_that_name_it():
    sources = {"host/dark_army_daemon/thing.py":
               b"LIMIT = 5\n\ndef over(n):\n    return n > LIMIT\n"}
    tests = {"tests/test_thing.py":
             b"def test_over():\n    pass\n\ndef test_limit():\n    assert LIMIT\n\n"
             b"def test_other():\n    pass\n"}
    ids = ["tests/test_thing.py::test_limit", "tests/test_thing.py::test_over",
           "tests/test_thing.py::test_other"]
    covered = {("host/dark_army_daemon/thing.py", 4): [1]}
    sampler = fault_check.Sampler(sources, tests, (ids, [1.0, 1.0, 1.0], covered))
    fault = next(f for f in sampler.faults[("host/dark_army_daemon/thing.py", 1)])
    assert sampler.running("host/dark_army_daemon/thing.py", fault) == {0, 1}


def test_a_costly_fault_runs_against_the_cheapest_minute():
    assert fault_check.cheapest([0, 1, 2], [50.0, 5.0, 20.0]) == ([1, 2], 25.0)
    assert fault_check.cheapest([0], [90.0]) == ([0], 90.0)


def test_a_fault_in_code_that_changed_since_the_baseline_is_set_aside():
    path = "host/dark_army_daemon/thing.py"
    old = b"def a(n):\n    return n > 1\n\ndef b(n):\n    return n > 2\n"
    covered = {(path, 2): [0], (path, 5): [0]}
    sampler = fault_check.Sampler({path: old}, {}, (["tests/t.py::test_a"], [1.0], covered))
    with pytest.raises(fault_check.Stop, match="too old"):
        sampler.sample(1, 0, ["compare"],
                       now={path: old.replace(b"> 1", b">= 1").replace(b"> 2", b"> 3")})


# --- judging a removal --------------------------------------------------------------

TESTS = """import pytest


def test_kept():
    assert True


def test_gone():
    assert True


def test_changed():
    assert True


@pytest.mark.parametrize("n", [1, 2])
def test_rows(n):
    assert n
"""


def _id(name: str) -> str:
    return "tests/test_t.py::" + name


def _stand_in(tmp_path: Path, removed: list[str], now: str | None = None):
    repo, data = tmp_path / "repo", tmp_path / "data"
    budget = repo / "host" / "tests" / "budget"
    (budget / "removed").mkdir(parents=True)
    (repo / "host" / "tests" / "guard_tier.py").write_text(
        'PROTECTED_CODE: frozenset[str] = frozenset({"host/dark_army_daemon/api.py"})\n')
    (repo / "host" / "tests" / "test_t.py").write_text(now or TESTS)
    (budget / "baseline.json").write_text(json.dumps({"host": {"commit": "a" * 40}}))
    (budget / "removed" / "06.json").write_text(json.dumps({"removed": removed}))
    samples = data / ("a" * 12) / "samples"
    samples.mkdir(parents=True)
    names = ["test_kept", "test_gone", "test_changed", "test_rows[1]", "test_rows[2]"]
    texts = {_id(n): fault_check.function_text(TESTS.encode(), _id(n)) for n in names}
    witnesses = {"removed": ["test_gone"], "kept": ["test_gone", "test_kept"],
                 "changed": ["test_gone", "test_changed"], "row": ["test_rows[1]"],
                 "elsewhere": ["test_changed"], "nobody": []}
    for sample in ("guide", "blind"):
        faults = [{"key": k, "file": "host/dark_army_daemon/api.py" if k == "removed"
                   else "host/dark_army_daemon/x.py", "kind": "compare"}
                  for k in witnesses]
        (samples / f"06-{sample}.json").write_text(json.dumps(
            {"faults": faults, "texts": texts, "seeds": [1], "plans": []}))
        (samples / f"06-{sample}.results.jsonl").write_text("".join(
            json.dumps({"key": k, "catchers": [_id(c) for c in v], "note": ""}) + "\n"
            for k, v in witnesses.items()))
        (samples / f"06-{sample}.control.jsonl").write_text("".join(
            json.dumps({"id": _id(n), "ok": True}) + "\n" for n in names))
    return repo, data


def test_judge_counts_what_a_removal_loses(tmp_path):
    now = (TESTS.replace("def test_gone():\n    assert True\n", "")
           .replace("def test_changed():\n    assert True",
                    "def test_changed():\n    assert 1"))
    repo, data = _stand_in(tmp_path, [_id("test_gone"), _id("test_rows[1]")], now)
    result = fault_check.judge("06", [], repo=repo, data=data, out=lambda _: None)
    entry = result["lists"]["06"]
    # kept: another catcher stays unchanged. changed: its text moved, so lost.
    assert entry["blind"]["lost"] == ["removed", "changed", "row"]
    assert entry["blind"]["lost_protected"] == ["removed"]
    assert entry["passes"] is False and result["landed"] is None


def test_judge_says_when_another_change_took_the_only_catcher(tmp_path):
    now = TESTS.replace("def test_changed():\n    assert True\n", "")
    repo, data = _stand_in(tmp_path, [], now)
    result = fault_check.judge("06", [], repo=repo, data=data, out=lambda _: None)
    assert result["lists"]["06"]["blind"]["gone_elsewhere"] == ["elsewhere"]
    assert result["lists"]["06"]["blind"]["lost"] == []


def test_a_blind_sample_is_judged_once(tmp_path):
    repo, data = _stand_in(tmp_path, [_id("test_gone")])
    fault_check.judge("06", [], repo=repo, data=data, out=lambda _: None)
    fault_check.judge("06", [], repo=repo, data=data, out=lambda _: None)
    other = tmp_path / "other.json"
    other.write_text(json.dumps([_id("test_kept")]))
    with pytest.raises(fault_check.Stop, match="already judged"):
        fault_check.judge("06", [other], repo=repo, data=data, out=lambda _: None)


def test_a_report_is_red_on_a_small_sample(tmp_path):
    repo, data = _stand_in(tmp_path, [])
    fault_check.judge("06", [], repo=repo, data=data, out=lambda _: None)
    said: list[str] = []
    assert fault_check.report_check("06", repo=repo, out=said.append) == 1
    assert any("caught BLIND faults" in line for line in said)


def test_an_unfinished_result_line_is_dropped_and_done_again(tmp_path):
    path = tmp_path / "r.jsonl"
    path.write_text('{"key": "a"}\n{"key": "b')
    fault_check.add_line(path, {"key": "c"})
    assert [r["key"] for r in fault_check.read_lines(path)] == ["a", "c"]


# --- runs in real boxes ----------------------------------------------------------------

THING = '''import re

PATTERN = re.compile(r"^a+b$")


def adult(age):
    if age >= 18:
        return True
    return False


def matches(text):
    return bool(PATTERN.match(text))
'''

CONFTEST = '''import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def pytest_configure(config):
    if os.environ.get("DARK_ARMY_LINE_RECORD"):
        from tests import line_record
        config.pluginmanager.register(line_record)
'''

GUARD = '''PROTECTED_CODE = frozenset({"host/dark_army_daemon/thing.py"})


def protected_entries():
    return {"tests/test_safe.py", "panel/Tests/Swift.swift"}
'''

TEST_THING = '''from dark_army_daemon.thing import adult, matches


def test_adult():
    assert adult(18) and not adult(17)


def test_matches():
    assert matches("aab") and not matches("xab")


def test_red_without_any_fault():
    assert not adult(30)
'''

TEST_SAFE = '''def test_safe():
    assert True
'''


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    tests = root / "host" / "tests"
    package = root / "host" / "dark_army_daemon"
    tests.mkdir(parents=True)
    package.mkdir()
    (package / "__init__.py").write_text("")
    (package / "thing.py").write_text(THING)
    (tests / "__init__.py").write_text("")
    (tests / "conftest.py").write_text(CONFTEST)
    (tests / "guard_tier.py").write_text(GUARD)
    (tests / "test_thing.py").write_text(TEST_THING)
    (tests / "test_safe.py").write_text(TEST_SAFE)
    (root / "host" / "pytest.ini").write_text("[pytest]\ntestpaths = tests\n")
    shutil.copy(HERE / "line_record.py", tests / "line_record.py")
    return root


def _job(project, tmp_path, *stages):
    return fault_check.make_job([{"stage": s} for s in stages], source=project,
                                data=tmp_path / "data", suite_workers=2)


@sealed
def test_a_trial_names_the_tests_and_leaves_the_project_alone(
        project, tmp_path, capfd):
    before = {p: p.read_bytes() for p in project.rglob("*") if p.is_file()}
    data = tmp_path / "data"
    assert fault_check.trial(4, 7, source=project, data=data, queued=False) == 0
    said = capfd.readouterr().out
    assert "planted: 4" in said
    assert "tests/test_thing.py::test_adult" in said
    # Red with nothing planted: it is never said to have noticed anything.
    assert "test_red_without_any_fault" not in said.split("fault check: run")[-1].split(
        "caught ", 1)[-1]
    assert {p: p.read_bytes() for p in project.rglob("*") if p.is_file()} == before


@sealed
def test_a_protected_file_red_without_a_fault_stops_everything(
        project, tmp_path, capfd):
    (project / "host" / "tests" / "test_safe.py").write_text(
        "def test_safe():\n    assert False\n")
    job = _job(project, tmp_path, "protected")
    assert fault_check.drive(job, queued=False) == 1
    assert "protected tests fail inside the seal" in capfd.readouterr().err


@sealed
def test_a_stopped_run_carries_on_where_it_was(project, tmp_path):
    job = _job(project, tmp_path, "clean")
    folder = Path(job["data"]) / job["key"]
    assert fault_check.drive(job, queued=False) == 0
    rows = fault_check.read_lines(folder / "clean.jsonl")
    assert {n for r in rows for n in r["unclean"]} == {
        "tests/test_thing.py::test_red_without_any_fault"}
    # As a run cut off after its first chunk: that line is kept, not redone.
    (folder / "clean.done").unlink()
    kept = json.dumps(dict(rows[0], ran=99)) + "\n"
    (folder / "clean.jsonl").write_text(kept)
    assert fault_check.drive(job, queued=False) == 0
    after = fault_check.read_lines(folder / "clean.jsonl")
    assert after[0]["ran"] == 99
    assert sorted(r["chunk"] for r in after) == sorted(r["chunk"] for r in rows)


def test_a_fault_that_hangs_test_after_test_is_given_up_on(tmp_path, monkeypatch):
    ids = [f"tests/t.py::test_{n}" for n in range(10)]
    runs = []

    def hanging(box, args, **_kwargs):
        runs.append(list(args))
        return fault_check.Outcome([["start", args[0]]],
                                   fault_box.RunResult(1, False, b""))

    class Files:
        written: list = []

        def read(self, _name):
            return b"A = 1\n"

        def write(self, _name, data):
            self.written.append(data)

    monkeypatch.setattr(fault_check, "pytest_in", hanging)
    turn = fault_check.Portion({"source": str(tmp_path), "data": str(tmp_path), "key": "k"})
    fault = {"file": "a.py", "span": [1, 4, 1, 5], "new": "2", "ids": ids,
             "cost": 1.0, "longest": 0.1}
    catchers, note = turn.try_fault(Files(), fault)
    # Only the tests that ran and hung caught it; the rest are never counted.
    assert catchers == ids[:fault_check.MOST_HANGS] and len(runs) == fault_check.MOST_HANGS
    assert note == "a test hung" and Files.written[-1] == b"A = 1\n"


def _git(cwd, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(
        ["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@t",
         "-c", "commit.gpgsign=false", "-c", "core.hooksPath=" + os.devnull, *args],
        env=env, check=True, capture_output=True, text=True).stdout.strip()


def _committed(project):
    _git(project, "init", "-q", "-b", "main", "--template=")
    _git(project, "add", "-A")
    _git(project, "commit", "-q", "-m", "first")
    return _git(project, "rev-parse", "HEAD")


@sealed
def test_a_baseline_is_measured_and_rebuilt_on_the_same_commit(project, tmp_path):
    first = _committed(project)
    data = tmp_path / "data"
    assert fault_check.baseline(False, None, repo=project, data=data,
                                queued=False) == 0
    held = json.loads(fault_check.baseline_file(project).read_text())["host"]
    assert held["commit"] == first and held["tests"] == 4
    folder = data / first[:12]
    times = json.loads((folder / "times.json").read_text())
    assert "tests/test_thing.py::test_adult" in times
    (project / "host" / "tests" / "test_safe.py").write_text(
        TEST_SAFE + "\n\ndef test_more():\n    assert True\n")
    _git(project, "add", "-A")
    _git(project, "commit", "-q", "-m", "second")
    shutil.rmtree(folder)
    assert fault_check.baseline(True, None, repo=project, data=data,
                                queued=False) == 0
    again = json.loads(fault_check.baseline_file(project).read_text())["host"]
    assert again == held
    assert (folder / "record.rows.jsonl").stat().st_size


@sealed
def test_confirm_tries_the_caught_faults_on_the_suite_as_it_is(
        project, tmp_path, capfd):
    commit = _committed(project)
    data = tmp_path / "data"
    assert fault_check.baseline(False, None, repo=project, data=data,
                                queued=False) == 0
    for sample, seed in (("guide", 1), ("blind", 2)):
        name = "06-" + sample
        job = fault_check.make_job(
            [{"stage": "plan", "name": name, "id": name, "count": 2, "seed": seed,
              "kinds": list(fault_check.CODE_KINDS + fault_check.DATA_KINDS)},
             {"stage": "run", "name": name}, {"stage": "control", "name": name}],
            commit=commit, source=project, data=data)
        assert fault_check.drive(job, queued=False) == 0
    budget = project / "host" / "tests" / "budget"
    (budget / "removed").mkdir()
    (budget / "removed" / "06.json").write_text(
        '["tests/test_safe.py::test_safe"]')
    result = fault_check.judge("06", [], repo=project, data=data,
                               out=lambda _: None)
    assert result["samples"]["blind"]["caught"] == 2
    capfd.readouterr()
    assert fault_check.confirm("06", repo=project, data=data, queued=False) == 0
    assert "confirmed: 4, set aside: 0, not caught: 0" in capfd.readouterr().out
    # A test that is red with nothing planted rescues nothing. A name that is
    # gone is not asked for (pytest would run nothing at all): set aside.
    thing = project / "host" / "tests" / "test_thing.py"
    thing.write_text(
        TEST_THING.replace("def test_adult", "def test_renamed")
        .replace("    assert adult(18) and not adult(17)", "    assert False")
        .replace('    assert matches("aab") and not matches("xab")', "    assert False")
        .replace("    assert not adult(30)", "    assert False"))
    assert fault_check.confirm("06", repo=project, data=data, queued=False) == 1
    said = capfd.readouterr().out
    assert "confirmed: 0, set aside: 3, not caught: 1" in said
    # Each of those is named, so a lost witness is never only a number.
    assert said.count("its tests are gone: ") == 3
    # The tests stay, but no longer assert anything: nothing notices now.
    (project / "host" / "tests" / "test_thing.py").write_text(
        TEST_THING.replace("    assert adult(18) and not adult(17)", "    pass")
        .replace('    assert matches("aab") and not matches("xab")', "    pass")
        .replace("    assert not adult(30)", "    pass"))
    assert fault_check.confirm("06", repo=project, data=data, queued=False) == 1
    assert "not caught any more" in capfd.readouterr().out


def test_a_seal_that_does_not_hold_stops_the_portion(tmp_path, monkeypatch):
    def broken(**_kwargs):
        raise fault_box.SealError("the seal does not hold")

    monkeypatch.setattr(fault_box, "require_proof", broken)
    job = tmp_path / "job.json"
    job.write_text(json.dumps({"source": str(tmp_path), "data": str(tmp_path / "d"),
                               "key": "k", "commit": None, "stages": []}))
    assert fault_check.portion(str(job)) == fault_check.SEAL
    assert not (tmp_path / "d").exists()


@pytest.mark.parametrize("args", [["run", "--no-seal"], 
                                  ])
def test_no_option_goes_on_without_the_seal(args):
    with pytest.raises(SystemExit):
        fault_check.parser().parse_args(args)
    with pytest.raises(SystemExit):
        fault_check.parser().parse_args(["clean", "--no-proof"])


def test_a_catching_test_that_never_ran_unfaulted_stops_judging(tmp_path):
    repo, data = _stand_in(tmp_path, [])
    (data / ("a" * 12) / "samples" / "06-blind.control.jsonl").write_text("")
    with pytest.raises(fault_check.Stop, match="nothing planted"):
        fault_check.judge("06", [], repo=repo, data=data, out=lambda _: None)


TABLES = """import pytest

CASES = [1, 2, 3]
BUILT = list(range(3))


@pytest.mark.parametrize("n", CASES)
def test_named(n):
    assert n


@pytest.mark.parametrize("n", BUILT)
def test_built(n):
    assert n


@pytest.mark.parametrize("word, n", [("a", 1), ("b", 2), ("c", 3)])
def test_pairs(word, n):
    assert n


@pytest.mark.parametrize("n", [object, str])
def test_objects(n):
    assert n
"""


@pytest.mark.parametrize("name, old, new, survives", [
    # A named table is read, and its removed row takes its own catcher.
    ("test_named[2]", "[1, 2, 3]", "[1, 3]", False),
    ("test_named[3]", "[1, 2, 3]", "[1, 3]", True),
    ("test_named[1]", "[1, 2, 3]", "[1, 2, 3, 4]", False),
    # A table built by code proves nothing.
    ("test_built[1]", "range(3)", "range(3)", False),
    ("test_pairs[b-2]", '("a", 1), ', "", True),
    ("test_pairs[b-2]", ', ("b", 2)', "", False),
    # Ids that cannot be told: every row has to be there.
    ("test_objects[object]", "[object, str]", "[object, str]", True),
    ("test_objects[object]", "[object, str]", "[object]", False),
])
def test_a_catcher_needs_its_own_row(name, old, new, survives):
    now = TABLES.replace(old, new, 1)
    test = _id(name)
    assert fault_check.same_text(
        fault_check.function_text(TABLES.encode(), test),
        fault_check.function_text(now.encode(), test), test) is survives


def test_a_judged_blind_sample_is_set_aside_for_a_new_one(tmp_path):
    repo, data = _stand_in(tmp_path, [])
    fault_check.judge("06", [], repo=repo, data=data, out=lambda _: None)
    samples = data / ("a" * 12) / "samples"
    fault_check.archive_blind(samples, "06")
    assert not (samples / "06-blind.json").exists()
    assert not (samples / "06-blind.stamp").exists()
    # Still beside the others, so its points are never drawn again.
    assert (samples / "06-blind.judged1.json").exists()
    fault_check.archive_blind(samples, "06")  # nothing judged: nothing moves
    assert not list(samples.glob("06-blind.judged2*"))


class _Files:
    """A box that is only its two file verbs."""

    def read(self, _name):
        return b"A = 1\n"

    def write(self, _name, _data):
        pass


def _turn(tmp_path, **job):
    return fault_check.Portion(dict(
        {"source": str(tmp_path), "data": str(tmp_path), "key": "k"}, **job))


def _outcome(rows, returncode=1, timed_out=False):
    return fault_check.Outcome(rows, fault_box.RunResult(returncode, timed_out, b""))


@pytest.mark.parametrize("ran_for, caught", [(1.0, False), (40.0, True)])
def test_a_test_still_running_when_the_time_is_up_is_credited_only_if_late(
        tmp_path, monkeypatch, ran_for, caught):
    def cut(box, args, *, timeout, **_kwargs):
        # It started `ran_for` seconds before the fault's time ran out.
        return _outcome([["start", args[0], time.time() + timeout - ran_for]],
                        timed_out=True)

    monkeypatch.setattr(fault_check, "pytest_in", cut)
    fault = {"file": "a.py", "span": [1, 4, 1, 5], "new": "2",
             "ids": ["tests/t.py::test_a"], "cost": 1.0, "longest": 0.1}
    catchers, note = _turn(tmp_path).try_fault(_Files(), fault)
    assert bool(catchers) is caught
    assert note == ("a test hung" if caught else "ran out of time")


def test_the_run_with_nothing_planted_marks_only_the_hung_test(
        tmp_path, monkeypatch):
    ids = [f"tests/t.py::test_{n}" for n in range(3)]
    asked = []

    def dies_at_the_first(box, args, *, extra, **_kwargs):
        asked.append((list(args), list(extra)))
        if ids[0] in args:
            return _outcome([["start", ids[0], 0.0]])
        return _outcome([row for n in args for row in (["start", n], ["end", n])], 0)

    monkeypatch.setattr(fault_check, "pytest_in", dies_at_the_first)
    found = _turn(tmp_path).witness(_Files(), ids, 0.1, 1.0)
    assert found == {ids[0]: False, ids[1]: True, ids[2]: True}
    assert [a for a, _ in asked] == [ids, ids[1:]]
    assert all(e == ["--timeout", "30"] for _, e in asked)
    monkeypatch.setattr(fault_check, "pytest_in",
                        lambda *a, **k: _outcome([], returncode=4))
    with pytest.raises(fault_check.Stop, match="did not run"):
        _turn(tmp_path).witness(_Files(), ids, 0.1, 1.0)


def test_a_run_that_took_its_record_away_ran_nothing(tmp_path):
    class Gone(_Files):
        root = tmp = tmp_path
        python = sys.executable

        def read(self, _name):
            raise FileNotFoundError("fc-events.jsonl")

        def run(self, *_args, **_kwargs):
            return fault_box.RunResult(4, False, b"")

    outcome = fault_check.pytest_in(Gone(), ["tests/t.py"], timeout=1)
    assert not outcome.ended and not outcome.broken and not outcome.items


def test_a_tree_edited_under_a_run_stops_it(project, tmp_path, monkeypatch):
    class Made:
        def end(self):
            pass

    monkeypatch.setattr(fault_box, "make", lambda *a, **k: Made())
    key = fault_check.tree_key(project)
    turn = fault_check.Portion({"source": str(project), "data": str(tmp_path),
                                "key": key, "commit": None})
    turn.box()
    (project / "host" / "tests" / "test_safe.py").write_text("")
    with pytest.raises(fault_check.Stop, match="tree changed"):
        turn.box()


def test_a_second_command_on_one_tree_is_refused(tmp_path):
    folder = tmp_path / "key"
    folder.mkdir()
    held = os.open(str(folder / "lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(held, fcntl.LOCK_EX)
        with pytest.raises(fault_check.Stop, match="another fault_check"):
            fault_check.claim(folder)
    finally:
        os.close(held)
    fault_check.claim(folder)
    fault_check.claim(folder)  # this process already holds it


def test_a_signal_waits_for_the_workers_before_boxes_go(tmp_path):
    turn = _turn(tmp_path)
    happened = []

    class Slow:
        def end(self):
            pass

        def close(self):
            happened.append("removed")

    def fresh():
        box = Slow()
        turn.boxes.append(box)
        return box

    def work(box, _item):
        signal.pthread_kill(threading.main_thread().ident, signal.SIGUSR1)
        turn.stopping.wait(5)
        time.sleep(0.3)  # still ending its run
        happened.append("ended")
        return box

    def told(*_):
        turn.stop()
        raise SystemExit(1)

    turn.fresh = fresh
    before = signal.signal(signal.SIGUSR1, told)
    try:
        with pytest.raises(SystemExit):
            turn.pool([{"cost": 1.0, "longest": 0.1}], work)
        turn.close()
    finally:
        signal.signal(signal.SIGUSR1, before)
    assert happened == ["ended", "removed"]


@pytest.mark.parametrize("ignored", [False, True])
def test_a_closed_tab_ends_the_portion_unless_hangups_are_ignored(
        tmp_path, monkeypatch, ignored):
    def run(_turn):
        signal.raise_signal(signal.SIGHUP)
        return 0

    monkeypatch.setattr(fault_check.Portion, "run", run)
    job = tmp_path / "job.json"
    job.write_text(json.dumps({"source": str(tmp_path), "data": str(tmp_path),
                               "key": "k"}))
    before = {s: signal.getsignal(s)
              for s in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT)}
    try:
        signal.signal(signal.SIGHUP, signal.SIG_IGN if ignored else signal.SIG_DFL)
        if ignored:
            assert fault_check.portion(str(job)) == 0
        else:
            with pytest.raises(SystemExit) as out:
                fault_check.portion(str(job))
            assert out.value.code == 128 + signal.SIGHUP
    finally:
        for signum, handler in before.items():
            signal.signal(signum, handler)


@sealed
def test_a_failed_run_is_not_repeated_to_the_next_one(project, tmp_path, capfd):
    safe = project / "host" / "tests" / "test_safe.py"
    safe.write_text("def test_safe():\n    assert False\n")
    job = _job(project, tmp_path, "protected")
    assert fault_check.drive(job, queued=False) == 1
    folder = Path(job["data"]) / job["key"]
    assert (folder / "protected.failed.json").exists()
    (folder / "protected.jsonl").write_text("".join(
        json.dumps({"chunk": n, "unclean": [], "ran": 1, "skipped": 0}) + "\n"
        for n in range(fault_check.CHUNKS)))
    (folder / "protected.failed.json").write_text("[]")
    capfd.readouterr()
    assert fault_check.drive(job, queued=False) == 1
    assert "protected tests fail" in capfd.readouterr().err  # run again, not replayed
    assert fault_check.read_lines(folder / "protected.jsonl")[0]["ran"] == 1


@sealed
@pytest.mark.parametrize("condition, code", [
    ('"DARK_ARMY_FAULT_BOX" in os.environ', 1), ("True", 0)])
def test_a_protected_test_that_skips_only_in_the_box_is_excused(
        project, tmp_path, capfd, condition, code):
    (project / "host" / "tests" / "test_safe.py").write_text(
        "import os\nimport pytest\n\n\n"
        "@pytest.mark.skipif(%s, reason='no')\n"
        "def test_safe():\n    assert True\n" % condition)
    data = tmp_path / "data"
    assert fault_check.measure(None, ["protected"], source=project, data=data,
                               queued=False)[0] == code
    said = capfd.readouterr().out
    assert "protected, skipped" in said and "excused: %d" % code in said


def test_judge_still_takes_union_as_the_later_cards_write_it():
    args = fault_check.parser().parse_args(["judge", "--card", "07", "--union"])
    assert args.union and args.card == "07" and args.list == []
