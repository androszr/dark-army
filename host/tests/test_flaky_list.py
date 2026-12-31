"""The flaky list (`tools/flaky_list.py`, `docs/test-budget.md`, *Tests that
fail on a busy Mac*): what makes a suspect, what proves it, and what the daemon
does with the record. No real test, build or record is touched."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from dark_army_daemon import board, daemon_maintenance, maintenance, paths

from tests.test_maintenance_runs import _daemon, env  # noqa: F401

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))

import flaky_list as fl  # noqa: E402  (needs the path above)
import suite_lock  # noqa: E402

NOW = fl.SEED_AT + 5 * 86400
BUSY = 3.0 * (os.cpu_count() or 1)
PLAIN = "tests/test_x.py::test_waits"
GUARDED = "tests/test_safe.py::test_door"
CALM = "tests/test_x.py::test_once"
AT: dict = {}  # the fixture's repository, at its first commit


def _env():
    """Without the caller's GIT_*, which would point at another repository."""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _commit(root, when, *args):
    env = dict(_env(), GIT_AUTHOR_NAME="a", GIT_AUTHOR_EMAIL="a@b",
               GIT_COMMITTER_NAME="a", GIT_COMMITTER_EMAIL="a@b",
               GIT_COMMITTER_DATE="@%d +0000" % when)
    for words in (("add", "-A"), args or ("commit", "-qm", "c", "--allow-empty")):
        subprocess.run(["git", "-C", str(root), *words], check=True, env=env,
                       capture_output=True)
    return fl._git(root, "rev-parse", "HEAD").strip()


def _merged(root, when):
    """A merge commit, as a card's is; its second parent is the card's tree."""
    for words in (("checkout", "-qB", "side"),
                  ("commit", "-qm", "s", "--allow-empty"),
                  ("checkout", "-q", "main"),
                  ("merge", "-q", "--no-ff", "-m", "m", "side")):
        AT["head"] = _commit(root, when, *words)


@pytest.fixture
def tree(tmp_path, monkeypatch):
    root, home = tmp_path / "repo", tmp_path / "state"
    files = {
        "host/tests/test_x.py":
            'def test_waits():\n    """It waits for the reply. More."""\n'
            "    assert 1\ndef test_once():\n    assert 2\n",
        "host/tests/test_safe.py": "def test_door():\n    assert 3\n",
        "host/tests/guard_tier.py":
            'SAFETY: frozenset = frozenset({"test_safe.py"})\n'}
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    home.mkdir()
    before = fl.SEED_AT - 86400
    for name in [k for k in os.environ if k.startswith("GIT_")]:
        monkeypatch.delenv(name)  # the code under test runs git too
    subprocess.run(["git", "init", "-q", "-b", "main", str(root)], check=True,
                   env=_env())
    _commit(root, before)
    _merged(root, before)
    record = tmp_path / "rows.jsonl"
    record.write_text("".join(json.dumps({"id": i, "lines": lines}) + "\n"
                              for i, lines in ((PLAIN + "[a]", {"m.py": [1, 2]}),
                                               (CALM, {"m.py": [2]}))))
    monkeypatch.setattr(fl.suite_budget, "newest_record", lambda: record)
    return root, home


def _add(home, name, *rows):
    with (home / name).open("a") as handle:
        for row in rows:
            handle.write((row if isinstance(row, str) else json.dumps(row)) + "\n")


def _red(test, load=BUSY, at=NOW - 60):
    return {"at": at, "test": test, "load": load, "commit": AT["head"]}


def test_red_under_load_and_green_alone_is_proven_until_edited(tree):
    root, home = tree
    path = home / fl.NAME
    path.write_text("{damaged")
    _add(home, "overload-reruns.jsonl", "not json", {"at": "x"}, _red(PLAIN),
         _red(GUARDED), _red(CALM, load=1.0))
    # One red alone proves nothing, and a busy Mac runs nothing.
    naps = []
    fl.prove(root, path, run=lambda *a: "green", calm=lambda: False,
             now=lambda: NOW, sleep=naps.append)
    assert sum(naps) == fl.PROVE_SECONDS  # it waits, and not for ever
    calms = iter([False, True, True, True, True])
    fl.prove(root, path, run=lambda *a: "none", calm=lambda: next(calms, True),
             now=lambda: NOW, sleep=naps.append)
    assert {r["state"] for r in fl.load(path)["tests"]} == {"suspect"}
    fault = home / "fault.json"
    fl.prove(root, fault, run=lambda *a: "red", calm=lambda: True,
             now=lambda: NOW)
    assert {r["state"] for r in fl.load(fault)["tests"]} == {"fault"}
    # The next night's green never turns a fault into a flaky test.
    fl.prove(root, fault, run=lambda *a: "green", calm=lambda: True,
             now=lambda: NOW + 100)
    assert {r["state"] for r in fl.load(fault)["tests"]} == {"fault"}
    ran = []
    counts = fl.prove(root, path, run=lambda _r, _s, key, name: ran.append(name)
                      or "green", calm=lambda: True, now=lambda: NOW)
    assert counts == {"suspects": 2, "proven": 2, "protected": 1}
    assert sorted(ran) == [GUARDED, PLAIN]  # one red on a calm Mac is nothing
    held = {r["id"]: r for r in fl.load(path)["tests"]}
    assert held[GUARDED]["protected"] and not held[PLAIN]["protected"]
    assert held[PLAIN]["goes"] == "It waits for the reply."
    assert held[PLAIN]["lines"] == 1
    assert held[GUARDED]["guard"] and not held[PLAIN]["guard"]
    assert path.stat().st_mode & 0o777 == 0o600
    said = "\n".join(fl.report(root, path, NOW))
    assert "2 test(s) on the list" in said and "protected: repair" in said
    _add(home, "merge-stops.jsonl",
         {"at": NOW + 60, "tests": [{"test": PLAIN + "[a]", "own": False}]})
    assert "stopped by a listed test in the last 14 days: 1" in "\n".join(
        fl.report(root, path, NOW + 120))
    # An edited test starts again, and only a later red suspects it.
    target = root / "host/tests/test_x.py"
    target.write_text(target.read_text().replace("assert 1", "assert 11"))
    data = fl.gather(root, fl.load(path), home, NOW + 200)
    assert {r["id"]: r["state"] for r in data["tests"]}[PLAIN] == "repaired"
    AT["head"] = _commit(root, NOW + 250)
    _add(home, "overload-reruns.jsonl", _red(PLAIN, at=NOW + 300))
    data = fl.gather(root, data, home, NOW + 400)
    assert {r["id"]: r["state"] for r in data["tests"]}[PLAIN] == "suspect"
    # Listed once, it stays counted against the merges it stopped.
    fl.save(path, data)
    assert "stopped by a listed test in the last 14 days: 1" in "\n".join(
        fl.report(root, path, NOW + 500))
    # A proven test that has been taken out is no longer on the list.
    (root / "host/tests/test_safe.py").unlink()
    data = fl.gather(root, data, home, NOW + 600)
    assert {r["id"]: r["state"] for r in data["tests"]}[GUARDED] == "taken out"
    data = fl.gather(root, fl.load(fault), home, NOW + 600)
    assert {r["id"]: r["state"] for r in data["tests"]}[GUARDED] == "taken out"
    watched = [s for _, k, s, _w in fl.SEED if "memory_over" in k
               or "while_xcodebuild_hangs" in k]
    assert watched == ["watched", "watched"]


def test_two_builds_that_did_not_touch_it_make_a_suspect(tree, monkeypatch):
    """Only a red on a busy Mac, in a change that did not touch the test, lets a
    suspect be proven; a test run's row says how busy."""
    root, home = tree
    changed = {"card-00000001": ["panel/A.swift"], "card-00000002": ["panel/B.swift"],
               "card-00000003": ["host/tests/test_x.py"]}
    monkeypatch.setattr(fl, "build_changes",
                        lambda _r, folder: changed[Path(folder).name])

    def build(name, load=None):
        folder = str(root / ".worktrees" / name)
        _add(home, "ship-runs.jsonl", {
            "at": NOW - 100, "project": str(root), "root": folder,
            "failed_tests": {"pytest-touched": [CALM, "x.swift:1: error: no"]}})
        if load:
            _add(home, "suite-runs.jsonl",
                 {"at": NOW - 200, "cwd": folder + "/host", "code": 1,
                  "load_most": load})

    def stop(own, branch="card/00000001-x", load=1.0, commit=None):
        _add(home, "merge-stops.jsonl",
             {"at": NOW - 90, "load": load, "branch": branch,
              "commit": commit or AT["head"],
              "tests": [{"test": CALM, "own": own}]})

    def held():
        return {r["id"]: r for r in fl.gather(
            root, fl.load(home / fl.NAME), home, NOW)["tests"]}

    def forget():
        for name in (fl.NAME, "ship-runs.jsonl", "merge-stops.jsonl",
                     "overload-reruns.jsonl", "full-runs.jsonl"):
            (home / name).unlink(missing_ok=True)

    def proved():
        fl.prove(root, home / fl.NAME, run=lambda *a: "green",
                 calm=lambda: True, now=lambda: NOW)
        return [r["state"] for r in fl.load(home / fl.NAME)["tests"]]

    monkeypatch.setattr(fl, "build_merge", lambda _r, _f: AT["head"])
    build("card-00000001")
    build("card-00000003", load=BUSY)  # it touched the test: says nothing
    stop(False)  # the same card again, at its merge
    stop(False)
    stop(True, "card/00000002-y", BUSY)  # its own test: nor this
    assert held() == {}
    build("card-00000002")
    assert held()[CALM]["load"] is None
    # Two builds make a suspect, and a green proof alone does not list it.
    assert proved() == ["suspect"]
    stop(False, load=BUSY)
    assert held()[CALM]["load"] == round(BUSY)

    # A source the test names changed, the test did not: the red still counts.
    forget()
    _add(home, "overload-reruns.jsonl", _red(CALM))
    stop(False, load=BUSY)
    _add(home, "full-runs.jsonl",
         {"at": NOW - 100, "commit": AT["head"], "red": [CALM]})
    _add(home, "suite-runs.jsonl",
         {"at": NOW - 150, "cwd": str(root / fl.full_run.FOLDER / "host"),
          "code": 1, "load_most": BUSY})
    test = root / "host/tests/test_x.py"
    source = root / "host/queue_rules.py"
    test.write_text("import queue_rules\n" + test.read_text())
    source.write_text("A = 1\n")
    AT["head"] = _commit(root, NOW - 500)
    forget()
    _add(home, "overload-reruns.jsonl", _red(CALM))
    source.write_text("A = 2\n")
    _commit(root, NOW - 400)
    fl.save(home / fl.NAME, fl.gather(root, fl.load(home / fl.NAME), home, NOW))
    assert held()[CALM]["load"] == round(BUSY)
    # The test itself edited since: dropped, and no stored suspect outlives it.
    test.write_text(test.read_text().replace("assert 2", "assert 22"))
    _commit(root, NOW - 300)
    assert held() == {}
    stop(False, load=BUSY)
    _add(home, "full-runs.jsonl",
         {"at": NOW - 100, "commit": AT["head"], "red": [CALM]})
    assert held() == {}
    # A build, which names no commit: the test as main had it at the run.
    forget()
    _merged(root, NOW - 250)
    build("card-00000001", load=BUSY)
    assert held()[CALM]["load"] == round(BUSY)
    test.write_text(test.read_text().replace("assert 22", "assert 2"))
    _commit(root, NOW)
    _merged(root, NOW)  # the card's own tree holds it: only the run's time tells
    assert held() == {}
    # A stopped merge of the change that edited a doc the test names is its own.
    test.write_text(test.read_text() + 'FED = ("rules.md", "pk", "base.json")\n')
    for rel, text in (("host/tests/fixtures/pk/base.json", '{"home": "told.md"}'),
                      ("docs/rules.md", "a"), ("docs/told.md", "a")):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    _commit(root, NOW - 500)
    def own_doc(doc):
        forget()
        (root / "docs" / doc).write_text("b " + doc)
        stop(False, load=BUSY, commit=_commit(root, NOW - 400))
        assert held() == {}

    own_doc("rules.md")  # named by the test
    own_doc("told.md")  # named by the fixture the test names
    # "Cannot say" drops it: no commit, or one that is no hash.
    forget()
    _add(home, "overload-reruns.jsonl", dict(_red(CALM), commit="main"),
         {"at": NOW - 60, "test": CALM, "load": BUSY})
    assert held() == {}
    # A panel suspect is built before it is run.
    ran = []
    monkeypatch.setattr(fl.landing_check, "run", lambda argv, cwd, env:
                        ran.append(argv) or (1, False, 0.0, 0.0))
    assert fl.alone(root, "panel", "A.testB", "BobPanelTests.A/testB") == "none"
    assert ran[0][-3:] == ["swift", "build", "--build-tests"] and len(ran) == 1
    assert fl.parse_id("-[BobPhoneTests.JumpTests testFar]") \
        == fl.parse_id("BobPhoneTests/JumpTests/testFar") \
        == ("phone", "JumpTests.testFar")
    loads = iter([9.0, 30.0, 4.0])
    # The queue's own copy: another thread that asks the load would use one up.
    monkeypatch.setattr(suite_lock, "os", SimpleNamespace(
        **{**vars(os), "getloadavg": lambda: (next(loads), 0, 0)}))
    watch = suite_lock.Watch(1, 0, 0, 0, started=0.0)
    watch.look(None, 1.0)
    watch.look(None, 2.0)
    row = suite_lock._row("", 1.0, 0.0, "own", 1, command=["pytest", "tests/a.py"],
                          load_most=watch.load_most)
    assert row["load_most"] == 30.0
    assert "load_most" not in suite_lock._row("", 1.0, 0.0, "own", 0,
                                              command=["true"], load_most=30.0)


@pytest.mark.asyncio
async def test_a_proof_is_counted_and_one_card_a_week_names_the_proven(
        env, monkeypatch):
    record = env["tmp"] / fl.NAME
    monkeypatch.setattr(paths, "FLAKY_TESTS_PATH", record)
    monkeypatch.setattr(paths, "FULL_RUNS_PATH", env["tmp"] / "full-runs.jsonl")

    def proven(*names, at):
        record.write_text(json.dumps({
            "proved_at": at, "last": {"suspects": 3, "proven": 1, "protected": 0},
            "tests": [{"id": n, "state": "proven", "proven_at": at,
                       "goes": "It waits.", "lines": 4} for n in names]
            + [{"id": "tests/f.py::t", "state": "fault", "fault_at": 5.0}]}))

    d = _daemon(env, enabled=False)
    sent = []
    d.analytics = lambda: type("A", (), {
        "track": staticmethod(lambda event, props: sent.append((event, props)))})
    try:
        proven("tests/a.py::test_one", at=10.0)
        await d._maintenance_tick()
        await d._maintenance_tick()
        proven("tests/a.py::test_one", "tests/a.py::test_two", at=20.0)
        await d._maintenance_tick()  # this week's card is filed: no second
        cards = d._store.cards()
        line = next(c["line"] for c in d.maintenance_snapshot()["chores"]
                    if c["id"] == "full_tests")
    finally:
        d._store.close()
    assert sorted(c["title"] for c in cards) == [
        "Bug: a suspected flaky test is a real fault",
        "Flaky tests to take out or repair"]
    weekly = next(c for c in cards if c["title"].startswith("Flaky"))
    assert weekly["column_name"] == "prep"
    assert "tests/a.py::test_one (take out" in weekly["prompt"]
    assert "4 lines only it runs" in weekly["prompt"]
    assert [e for e, _ in sent] == ["flaky_tests_listed"] * 2
    assert sent[0][1] == {"suspects": 3, "proven": 1, "protected": 0}
    assert ", 2 tests on the flaky list." in line
    # A card holds only the rows that fit its prompt, oldest first.
    long = [{"id": "tests/%d.py::" % n + "x" * 280, "proven_at": n,
             "why": "y" * 200, "goes": "z" * 200} for n in range(30, 0, -1)]
    held = daemon_maintenance.flaky_card_rows(long)
    assert 1 < len(held) < 30
    assert [r["proven_at"] for r in held] == list(range(1, len(held) + 1))
    assert len(daemon_maintenance.flaky_card_words(held)) < board.MAX_PROMPT_CHARS
    assert "looks like a safety check" in daemon_maintenance.flaky_card_words(
        [{"id": "tests/a.py::test_refused", "guard": True}])
    assert maintenance.load_flaky(env["tmp"] / "none")["listed"] is None
