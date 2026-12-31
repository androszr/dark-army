"""`proof.py`: somebody other than the author breaks the feature on purpose and
looks whether the new test notices (`docs/agents.md`, *Test proof*).

One small project in a temporary folder, proven the way the verifier proves a
card: the code as before, then planted mistakes and harmless changes, always in
a sealed throwaway copy. The pack's copy is the same bytes.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PROOF = REPO / ".claude/skills/buildidea/proof.py"
_spec = importlib.util.spec_from_file_location("ship_proof", PROOF)
proof = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(proof)

pytestmark = [pytest.mark.slow, pytest.mark.skipif(
    "DARK_ARMY_FAULT_BOX" in os.environ
    or not os.path.exists("/usr/bin/sandbox-exec"),
    reason="sandbox-exec cannot nest")]

PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
          "test_app.py"]

BEFORE = "def total(xs):\n    return 0\n"
AFTER = "def total(xs):\n    # the sum of the items\n    return sum(xs)\n"
TESTS = '''import pathlib
import pytest
from app import total


@pytest.mark.parametrize("why", ["1 - 2::3"])
def test_total_adds(why):
    assert total([1, 2]) == 3


def test_mentions_sum():
    assert "sum" in pathlib.Path("app.py").read_text()


def test_names_the_argument():
    assert "sum(xs)" in pathlib.Path("app.py").read_text()


def test_nothing_is_nothing():
    assert total([]) == 0


class TestNothing:
    def test_total_adds(self):  # shares its name with the first one
        assert total([]) == 0
'''


OLD = '''import pytest


@pytest.mark.parametrize("n", [1, 2])
def test_an_old_table(n):
    assert n
'''


def _git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True,
                          capture_output=True).stdout


@pytest.fixture
def project(tmp_path):
    """A committed baseline, then the card's work, and its scratch folder."""
    root, scratch = tmp_path / "proj", tmp_path / "scratch"
    root.mkdir(), scratch.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "t@example.invalid")
    _git(root, "config", "user.name", "t")
    (root / "app.py").write_text(BEFORE)
    (root / ".gitignore").write_text(".dark-army/\n__pycache__/\n")
    (root / "test_old.py").write_text(OLD)
    helpers = root / ".claude" / "skills" / "buildidea"
    helpers.mkdir(parents=True)
    for name in ("proof.py", "tests_first.py"):  # the helper proves its own
        shutil.copy(PROOF.with_name(name), helpers / name)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")
    head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"],
                          capture_output=True, text=True).stdout.strip()
    (scratch / "pre-ship-head.txt").write_text(head + "\n")
    # A test the person had not committed yet when the run began.
    own = OLD + "\n\ndef test_the_persons_own():\n    assert True\n"
    (root / "test_old.py").write_text(own)
    (scratch / "pre-ship.patch").write_bytes(_git(root, "diff"))
    (root / "app.py").write_text(AFTER)
    (root / "test_app.py").write_text(TESTS)
    (root / "test_old.py").write_text(own.replace("[1, 2]", "[1]"))
    (root / ".dark-army").mkdir()
    (root / ".dark-army" / "key").write_text("secret\n")
    return root, scratch


def _cli(root, scratch, verb, *args, argv=None, env=None):
    own = root / ".claude" / "skills" / "buildidea" / "proof.py"
    words = [sys.executable, str(own), verb, "--scratch", str(scratch), *args]
    if argv:
        words += ["--", *argv]
    return subprocess.run(words, cwd=str(root), capture_output=True, text=True,
                          env=dict(os.environ, **(env or {})))


def _plant(root, scratch, old, new, aim, *more, **kwargs):
    return _cli(root, scratch, "plant", "--file", "app.py", "--old", old,
                "--new", new, "--aim", aim, *more, argv=PYTEST, **kwargs)


def _verdicts(scratch):
    data = json.loads((scratch / "proof.json").read_text())
    return data, {t["id"].split("::", 1)[1]: t for t in data["tests"]}


def _tree(root):
    return {str(p.relative_to(root)): p.read_bytes()
            for p in sorted(root.rglob("*"))
            if p.is_file() and ".git" not in p.parts}


def test_a_test_that_stays_green_when_the_feature_breaks_is_weak(project):
    root, scratch = project
    real = _tree(root)
    listed = _cli(root, scratch, "list").stdout
    assert "test_app.py::test_mentions_sum  new  reads_text" in listed
    # A row taken out to pay the test budget is nothing new to prove.
    assert "test_an_old_table" not in listed
    assert "test_the_persons_own" not in listed
    before = _cli(root, scratch, "before", argv=PYTEST)
    assert before.returncode == 0, before.stdout + before.stderr
    caught = _plant(root, scratch, "return sum(xs)", "return sum(xs) - 1",
                    "test_mentions_sum")
    assert "SURVIVED" in caught.stdout, caught.stdout + caught.stderr
    renamed = _plant(root, scratch,
                     "def total(xs):\n    # the sum of the items\n    return sum(xs)",
                     "def total(items):\n    # the sum of the items\n    return sum(items)",
                     "test_names_the_argument", "--harmless")
    assert "RED on a harmless change" in renamed.stdout, renamed.stdout
    done = _cli(root, scratch, "report")
    assert done.stdout.strip().splitlines()[-1] == (
        "Test proof: 5 new, 1 proven, 2 weak, 2 not proven; 0 of 1 mistakes caught")
    data, by = _verdicts(scratch)
    assert by["test_total_adds"]["verdict"] == "PROVEN before"
    assert by["test_mentions_sum"]["verdict"] == "WEAK survived"
    assert by["test_names_the_argument"]["verdict"] == "WEAK wording"
    assert by["test_nothing_is_nothing"]["verdict"] == "NOT PROVEN not_tried"
    # Its namesake failed before; this one was green.
    assert by["TestNothing::test_total_adds"]["verdict"] == "NOT PROVEN not_tried"
    assert (data["new"], data["before"], data["weak"]) == (5, 1, 2)
    assert _tree(root) == real, "the real folder was written"


def test_a_planted_mistake_is_caught_and_bad_plants_are_refused(project):
    root, scratch = project
    good = _plant(root, scratch, "return sum(xs)", "return sum(xs) + 1",
                  "test_total_adds")
    assert "CAUGHT" in good.stdout, good.stdout + good.stderr
    in_a_test = _cli(root, scratch, "plant", "--file", "test_app.py", "--old",
                     "== 3", "--new", "== 4", "--aim", "test_total_adds",
                     argv=PYTEST)
    twice = _plant(root, scratch, "sum", "max", "test_total_adds")
    unchanged = _cli(root, scratch, "plant", "--file", ".gitignore", "--old",
                     ".dark-army/", "--new", "x", "--aim", "test_total_adds",
                     argv=PYTEST)
    assert [r.returncode for r in (in_a_test, twice, unchanged)] == [2, 2, 2]
    assert all(r.stdout.startswith("REFUSED")
               for r in (in_a_test, twice, unchanged))
    nameless = _cli(
        root, scratch, "plant", "--cwd", ".", "--file", "app.py", "--old",
        "return sum(xs)", "--new", "return 1", "--aim", "test_nothing_is_nothing",
        argv=[sys.executable, "-c", "print('listed=0 picked=1 executed=1 "
              "passed=1 failed=0 skipped=0 refused=0')"])
    assert "NOT PROVEN unreadable" in nameless.stdout, nameless.stdout
    elsewhere = subprocess.run(
        [sys.executable, str(PROOF), "list", "--scratch", str(scratch)],
        cwd=str(root), capture_output=True, text=True)
    assert "only the checkout it sits in" in elsewhere.stdout
    adds = {"id": "web/a.test.ts::adds", "name": "adds"}
    assert proof._same("a.test.ts::math > adds", adds)
    assert not proof._same("b.test.ts::math > adds", adds)
    assert proof._same("a.test.ts::math > warns when n > 5",
                       {"id": "a.test.ts::warns when n > 5",
                        "name": "warns when n > 5"})
    # The run stopped at another test, so this one was never seen green.
    stopped = _cli(root, scratch, "plant", "--file", "app.py", "--old",
                   "return sum(xs)", "--new", "return 7", "--aim",
                   "test_mentions_sum", argv=PYTEST + ["-x"])
    assert "NOT PROVEN unreadable" in stopped.stdout, stopped.stdout
    late = _plant(root, scratch, "return sum(xs)", "return 7",
                  "test_nothing_is_nothing", env={"PROOF_RUN_SECONDS": "0.01"})
    assert "NOT PROVEN time" in late.stdout, late.stdout
    _cli(root, scratch, "report")
    _, by = _verdicts(scratch)
    assert by["test_total_adds"]["verdict"] == "PROVEN planted"
    assert by["test_nothing_is_nothing"]["verdict"] == "NOT PROVEN time"
    # Five a run: a mistake still counts once its tests have been edited.
    held = scratch / "proof" / "state.json"
    state = json.loads(held.read_text())
    state["plants"] += [{"harmless": False, "file": "app.py",
                         "results": {"gone": "caught"},
                         "digests": {"gone": "0"}}] * 5
    held.write_text(json.dumps(state))
    sixth = _plant(root, scratch, "return sum(xs)", "return 6",
                   "test_total_adds")
    assert "mistakes already planted" in sixth.stdout, sixth.stdout


def test_the_copy_holds_no_ignored_key_and_writes_nowhere_else(project, tmp_path):
    root, scratch = project
    outside = tmp_path / "outside"
    with proof.open_box(str(root), str(scratch)) as box:
        assert (box.tree / "app.py").read_text() == AFTER
        assert not (box.tree / ".dark-army").exists()
        done = box.run([sys.executable, "-c",
                        "open(%r, 'w').write('x')" % str(outside)], timeout=60)
        assert done.returncode != 0 and not outside.exists()
        key = str(root / ".dark-army" / "key")
        read = box.run([sys.executable, "-c", "open(%r).read()" % key],
                       timeout=60)
        assert read.returncode != 0 and b"secret" not in read.output
        acting = box.run(["/bin/launchctl", "version"], timeout=60)
        assert acting.returncode != 0
        where = box.tree
    assert not where.exists()
