"""The test budget (`tools/suite_budget.py`, `docs/test-budget.md`): a change
takes out at least as many tests, and as much test time, as it adds, and a
protected test is never payment. The last two tests are the budget's own,
over this checkout; they are in the guard set."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools"))

import suite_budget as sb  # noqa: E402  (needs the path above)

from dark_army_daemon.daemon_test_limits import STOP_CAUSE, stop_wishes  # noqa: E402
from tests import budget_watch, guard_tier  # noqa: E402

A = "host/tests/test_a.py"
SAFE = "host/tests/test_safe.py"
SWIFT = "panel/Tests/T/DeskTokenTests.swift"
KNOWN = "tests/test_a.py::test_slow"


def _tests(*names, rows=""):
    head = "import pytest\n" + rows
    return head + "".join("def %s():\n    pass\n" % n for n in names)


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t",
                    "-c", "user.email=t@example.com", *args],
                   check=True, capture_output=True)


def _write(root, files):
    for rel, text in files.items():
        path = root / rel
        if text is None:
            path.unlink()
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def _commit(root, files):
    _write(root, files)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "c")


def _budget(ceiling):
    return json.dumps({"suites": {s: {"promise": 3, "ceiling": ceiling,
                                      "seconds": 100.0} for s in sb.SUITES}})


#: Three tests and one protected one, with a known time for the slow one.
BASE = {
    A: _tests("test_one", "test_two", "test_slow"),
    SAFE: _tests("test_locked_door"),
    "host/tests/guard_tier.py":
        'SAFETY: frozenset = frozenset({"test_safe.py"})\n',
    "host/tests/budget/budget.json": _budget(10),
    "host/tests/budget/times.json": json.dumps(
        {"host": {"flat": 0.01, "functions": {KNOWN: [1.0, 1]}}}),
}


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """`BASE` as a card branch: a stand-in git answers from memory, so a
    change is whatever the test writes over it."""
    _write(tmp_path, BASE)

    def git(root, *args):
        if args[0] == "symbolic-ref":
            return "card\n"
        if args[0] == "show":
            return BASE.get(args[1].split(":", 1)[1])
        if args[0] == "ls-tree":
            return args[-1] if args[-1] in BASE else ""
        if args[0] == "diff":
            here = {p.relative_to(root).as_posix(): p.read_text()
                    for p in Path(root).rglob("*") if p.is_file()}
            return "".join(p + "\0" for p in set(BASE) | set(here)
                           if BASE.get(p) != here.get(p))
        return "" if args[0] == "ls-files" else "base\n"

    monkeypatch.setattr(sb, "_git", git)
    monkeypatch.setattr(sb, "time_again", lambda root, keys: {})  # starts pytest
    return tmp_path


def _red(root, **kw):
    return sb.judge(root, **kw)[0]


def test_over_the_limit_with_additions_is_red_and_says_what_is_owed(repo):
    _write(repo, {"host/tests/budget/budget.json": _budget(1),
                  "host/tests/test_b.py": _tests("test_new")})
    red, lines = sb.judge(repo)
    text = "\n".join(lines)
    assert red
    assert "still owes 1 tests and 0.01 s" in text
    assert "suite_budget.py suggest --cases 1 --seconds 0.01" in text
    assert "above the promise" not in text  # ceiling 1 is under the promise


def test_over_the_limit_without_additions_is_green(repo, monkeypatch):
    _write(repo, {"host/tests/budget/budget.json": _budget(1)})
    assert not _red(repo)
    git = sb._git
    monkeypatch.setattr(sb, "_git", lambda root, *args: None
                        if args[0] == "diff" else git(root, *args))
    unread = (True, ["test budget: the change could not be read"])
    assert sb.judge(repo) == unread
    # The merge check names its first parent: not found is red, never skipped.
    monkeypatch.setattr(sb, "_git", lambda root, *args: None)
    assert sb.judge(repo, base="HEAD^1") == unread


def test_a_limit_is_never_raised_or_taken_away_by_a_change(repo):
    _write(repo, {"host/tests/budget/budget.json": _budget(11)})
    assert "raised by 1" in "\n".join(sb.judge(repo)[1]) and _red(repo)
    for odd in ("NaN", "true"):
        _write(repo, {"host/tests/budget/budget.json":
                      _budget(10).replace("10,", odd + ",")})
        assert _red(repo), odd
    _write(repo, {"host/tests/budget/budget.json": None})
    assert _red(repo)


def test_an_addition_with_room_under_the_ceiling_is_red(repo):
    _write(repo, {"host/tests/test_b.py": _tests("test_new")})
    red, lines = sb.judge(repo)
    assert red and "above the promise by 7" in "\n".join(lines)


def test_additions_with_equal_cost_removals_are_green(repo):
    _write(repo, {A: _tests("test_two", "test_slow"),
                  "host/tests/test_b.py": _tests("test_new")})
    assert not _red(repo)
    _write(repo, {A: _tests("test_one", "test_two"),
                  "host/tests/test_b.py": _tests("test_slow")})
    assert not _red(repo)  # the same test, moved, keeps its price


def test_a_renamed_test_owes_nothing(repo, monkeypatch):
    """A slow host test in a whole run, and a Swift test in a slow class
    renamed with its body edited."""
    swift = "class SlowTests: XCTestCase {\n  func %s() { %s }\n" \
        "  func testOther() { b() }\n}\n"
    body = "def %s():\n    assert len('a') == 1\n"
    monkeypatch.setitem(BASE, "panel/Tests/T/S.swift", swift % ("testOld", "a()"))
    monkeypatch.setitem(BASE, "host/tests/test_c.py", body % "test_old")
    monkeypatch.setitem(BASE, "host/tests/budget/times.json", json.dumps({
        "host": {"flat": 0.01,
                 "functions": {"tests/test_c.py::test_old": [1.0, 1]}},
        "panel": {"flat": 0.004, "classes": {"SlowTests": [4.0, 2]}}}))
    _write(repo, dict(BASE, **{
        "panel/Tests/T/S.swift": swift % ("testNew", "a(1)"),
        "host/tests/test_c.py": body % "test_new"}))
    ids = ["tests/test_c.py::test_new"]
    assert not _red(repo, ids=ids, measured={ids[0]: 9.0})


def test_a_protected_test_is_no_equal_cost_payment(repo, monkeypatch):
    listed = repo.parent / (repo.name + "-flaky.json")
    listed.write_text(json.dumps({"tests": [
        {"suite": "host", "id": "tests/test_a.py::test_one", "state": "proven"}]}))
    monkeypatch.setenv(sb.FLAKY_ENV, str(listed))
    _write(repo, {A: _tests("test_two", "test_slow"),
                  "host/tests/test_b.py": _tests("test_new")})
    said = "\n".join(sb.judge(repo)[1])
    assert "1 tests added, 0 taken out" in said  # a flaky test pays nothing
    assert "1 listed flaky tests go, so the ceiling goes to 9 or lower" in said
    monkeypatch.setenv(sb.FLAKY_ENV, str(repo / "none"))
    _write(repo, {A: BASE[A], "host/tests/test_b.py": None})
    _write(repo, {SAFE: None, "host/tests/test_b.py": _tests("test_new")})
    red, lines = sb.judge(repo)
    assert red
    assert "tests/test_safe.py::test_locked_door" in "\n".join(lines)
    # Nor one that only says so in its name, listed nowhere.
    monkeypatch.setitem(BASE, "host/tests/test_d.py",
                        _tests("test_a_wrong_secret_is_refused"))
    _write(repo, {SAFE: BASE[SAFE]})  # test_d is in the base alone
    assert _red(repo)
    # Unrelated new tests in its own file pay their way, guarded or not.
    for name in ("test_new_words", "test_the_door_stays_locked"):
        _write(repo, {"host/tests/test_b.py": _tests(),
                      "host/tests/test_d.py": _tests(name)})
        assert "1 tests added, 0 taken out" in "\n".join(sb.judge(repo)[1])
    # Renamed and edited at once: nothing owed, nothing paid, extra time owed.
    renamed = "tests/test_d.py::test_a_wrong_secret_is_still_refused"
    _write(repo, {"host/tests/test_d.py": _tests(renamed.split("::")[1])})
    assert not _red(repo)
    ids = [KNOWN, renamed]
    assert _red(repo, ids=ids, measured={KNOWN: 1.0, renamed: 0.5})


def test_load_ten_times_slower_gives_the_same_answer(repo, monkeypatch):
    """A new test is measured beside a known one in the same run."""
    _write(repo, {A: _tests("test_two", "test_slow"),
                  "host/tests/test_b.py": _tests("test_new")})
    ids = ["tests/test_a.py::test_two", KNOWN, "tests/test_b.py::test_new"]
    for load in (1, 10):
        for took, red in ((0.02, False), (0.3, False), (0.5, True)):
            measured = {KNOWN: 1.0 * load, ids[2]: took * load}
            assert _red(repo, ids=ids, measured=measured) is red
    assert not _red(repo, ids=ids, measured=measured, timed=False)
    # Over by less than a tenth of what the changed files took: said, let in.
    git, note = sb._git, ['{"host": [0, 0]}']
    monkeypatch.setattr(sb, "_git", lambda root, *args:
                        note[0] if args[0] == "log" else git(root, *args))

    def priced(known, new):
        monkeypatch.setitem(BASE, "host/tests/budget/times.json", json.dumps({
            "host": {"flat": 0.01, "functions": {
                KNOWN: [known, 1], "tests/test_b.py::test_new": [new, 1]}}}))
        red, lines = sb.judge(repo)
        return red, "\n".join(lines)

    body = "def test_new():\n    assert 1\n"
    _write(repo, {"host/tests/test_b.py": body})
    red, text = priced(20.0, 1.0)
    assert not red and "test budget: host: 0.99 s over, inside the 10% " \
        "(2.00 s); 1.0 of 10 s used" in text
    red, text = priced(100.0, 6.0)  # more than any one card may be
    assert red and "only 5.00 s over is allowed here (10% of 100.0 s; " \
        "10.0 of 10 s left)" in text
    note[0] = '{"host": [0, 10]}'
    red, text = priced(20.0, 1.0)
    assert red and "0.0 of 10 s left" in text
    note[0] = ""  # no figure, no tenth
    assert priced(20.0, 1.0)[0]
    note[0] = '{"host": [0, 0]}'
    priced(20.0, 0.0)  # a whole run that finds nothing over says so
    assert "host: 0.00 s over, inside the 10% (2.00 s); 0.0 of 10 s used, " \
        "measured in this run" in "\n".join(
            sb.judge(repo, ids=ids, measured={}, keep=True)[1])
    _write(repo, {"host/tests/test_b.py": body + "def test_more():\n    pass\n"})
    red, text = priced(20.0, 1.0)  # as strict about the number as before
    assert red and "still owes 1 tests and 0.00 s" in text
    _write(repo, {A: BASE[A], "host/tests/test_b.py": body})  # only a new file
    assert "only 0.00 s over is allowed here (10% of 0.0 s" \
        in priced(20.0, 1.0)[1]
    # Time taken out pays back, never below nothing.
    note[0], written = '{"host": [0, 0.5]}', []
    monkeypatch.setattr(sb, "_git", lambda root, *args:
                        written.append(args) or ("" if args[0] == "symbolic-ref"
                        else note[0] if args[0] == "log" else args[-1]))
    assert sb.keep_total(repo, "main", {"host": -21}, False)
    assert json.loads(written[-1][-2]) == {"host": [-21, 0]}


def test_a_table_counts_its_rows_and_a_computed_one_by_the_runs_ids(
        repo, monkeypatch):
    literal = ("ROWS = [1, 2]\n"
               "@pytest.mark.parametrize('n', ROWS + [3])\n"
               "@pytest.mark.parametrize('m', [1, 2])\n"
               "def test_table(n, m):\n    pass\n")
    assert sb.host_functions(literal) == {"test_table": 6}
    _write(repo, {
        A: _tests("test_two", "test_slow"),
        "host/tests/test_b.py": _tests("test_new", rows=(
            "@pytest.mark.parametrize('n', range(len('abc')))\n"))})
    cases = {"tests/test_b.py::test_new": 1}
    monkeypatch.setattr(sb, "base_tree", lambda root, base, dest: True)
    monkeypatch.setattr(sb, "_python", lambda root: "python")
    monkeypatch.setattr(sb, "collect_counts", lambda tree, python, files:
                        dict(cases) if tree == repo else {})
    assert not _red(repo)  # one for one
    assert _red(repo, ids=["tests/test_b.py::test_new[%d]" % n
                           for n in range(3)])
    # Tests that only a run finds, and a name pytest takes as well.
    for hidden in ("test_x = make()\n", "if 1:\n    def test_x(): pass\n",
                   "class TestB(A): pass\n", "from tests.cases import *\n", "def pytest_generate_tests(m): pass\n",
                   "@pytest.fixture(params=[1, 2])\ndef f(): pass\n"):
        assert sb.only_a_run_can_count(hidden)
    assert not sb.only_a_run_can_count(_tests("test_x"))
    sneaky = "host/tests/sneaky_test.py"
    monkeypatch.setattr(sb, "collect_counts", lambda tree, python, files:
                        {"tests/sneaky_test.py::test_x": 1} if tree == repo else {})
    _write(repo, {A: BASE[A], "host/tests/test_b.py": None,
                  sneaky: "test_x = make()\n"})
    assert "still owes 1 tests" in "\n".join(sb.judge(repo)[1])
    monkeypatch.setattr(sb, "collect_counts", lambda *a: None)
    assert _red(repo)
    _write(repo, {sneaky: None, "host/tests/test_b.py": "\n"})
    # A computed table in a file this change touched, counted on both sides.
    table = _tests("test_each", rows="@pytest.mark.parametrize('n', VERBS)\n")
    monkeypatch.setitem(BASE, "host/tests/test_e.py", table)
    _write(repo, {A: BASE[A], "host/tests/test_b.py": None,
                  "host/tests/test_e.py": table + "# more\n"})
    both = [{"tests/test_e.py::test_each": n} for n in (3, 4)]
    monkeypatch.setattr(sb, "collect_counts", lambda tree, python, files:
                        both[tree == repo])
    assert _red(repo)
    both[0] = both[1]  # somebody else's rows, there before this change
    assert not _red(repo)


def test_a_protected_test_gone_moved_and_listed(repo, monkeypatch):
    gone = "tests/test_safe.py::test_locked_door"
    _write(repo, {SAFE: _tests("test_other")})
    assert sb.protected_gone(repo, "base") == [gone]
    monkeypatch.setitem(sb.PROTECTED_RETIRED, gone, "the door is gone")
    assert sb.protected_gone(repo, "base") == []
    monkeypatch.delitem(sb.PROTECTED_RETIRED, gone)
    _write(repo, {  # moved into another file the list holds
        "host/tests/test_safe2.py": _tests("test_locked_door"),
        "host/tests/guard_tier.py":
            'SAFETY: frozenset = frozenset({"test_safe2.py"})\n'})
    assert sb.protected_gone(repo, "base") == []
    # One new test excuses one gone test, never two.
    body = "def %s():\n    assert %s\n"
    monkeypatch.setitem(BASE, SAFE, body % ("test_one_door", 1)
                        + body % ("test_two_door", 2))
    _write(repo, {SAFE: _tests("test_other"),
                  "host/tests/test_safe2.py": body % ("test_one_door", 2)})
    assert sb.protected_gone(repo, "base") == [
        "tests/test_safe.py::test_one_door"]


def test_suggest_never_offers_a_protected_test(repo, monkeypatch):
    rows = [{"id": "tests/%s::%s" % (f, n), "seconds": 0.5, "why": "w"}
            for f, n in (("test_safe.py", "test_locked_door"),
                         ("test_a.py", "test_one[ghp_abc]"),
                         ("test_a.py", "test_wrong_token"),
                         ("test_a.py", "test_one"), ("test_a.py", "test_gone"),
                         ("test_a.py", "test_a_traversing_path"),
                         ("test_a.py", "test_plan_header"))]
    _write(repo, {A: _tests("test_one", "test_wrong_token",
                            "test_a_traversing_path", "test_plan_header"),
                  "host/tests/budget/retire_next.json":
                  json.dumps({"rows": rows})})
    picked = sb.suggest(repo, cases=5, seconds=5)
    assert sorted(r["id"] for r in picked) == [
        "tests/test_a.py::test_one", "tests/test_a.py::test_plan_header"]
    first = set()  # two branches are not sent to the same row
    for branch in "abcdef":
        monkeypatch.setattr(sb, "_git", lambda root, *args: branch)
        first.add(sb.suggest(repo, cases=1, seconds=0)[0]["id"])
    assert len(first) == 2


def test_a_ratchet_never_raises_a_limit(repo, monkeypatch):
    queue = repo.parent / (repo.name + "-queue")
    queue.mkdir()
    monkeypatch.setenv("DARK_ARMY_SUITE_LOCK", str(queue / "l"))

    def checked(seconds):
        (queue / "suite-runs.jsonl").write_text("not json\n" + json.dumps(
            {"suite": "host", "front": True, "code": 0, "held_s": seconds}))
        sb.ratchet(repo)
        return sb.load_budget(repo)["host"]["merge_minutes"]

    assert [checked(n) for n in (600, 240, 600)] == [5.5, 4.0, 4.0]
    with monkeypatch.context() as held:  # and a rise is the person's to allow
        held.setattr(sb, "base_budget", lambda *a: {"host": {"merge_minutes": 4.0}})
        assert sb.limits_raised(repo, "HEAD", {"host": {"merge_minutes": 9.0}}) \
            == {"host": {"merge_minutes": 5.0}}
    sb.ratchet(repo)
    lowered = sb.load_budget(repo)["host"]
    assert (lowered["ceiling"], lowered["promise"]) == (4, 3)
    _write(repo, {"host/tests/test_b.py": _tests("test_new")})
    sb.ratchet(repo)
    assert sb.load_budget(repo)["host"]["ceiling"] == 4


def test_what_hides_a_new_test_from_the_count_does_not_help(repo, monkeypatch):
    """Rows folded into a loop, in Python and in Swift, and a test file in no
    suite's folder."""
    table = ("ROWS = [1, 2, 3]\n@pytest.mark.parametrize('n', ROWS)\n"
             "def test_table(n):\n    assert n\n")
    looped = ("ROWS = [1, 2, 3]\ndef test_table():\n    for n in ROWS:\n"
              "        assert n\n")
    swift = ("class T: XCTestCase {\n  func testA() {\n    %s\n  }\n}\n")
    monkeypatch.setitem(BASE, "host/tests/test_f.py", table)
    monkeypatch.setitem(BASE, "panel/Tests/T/T.swift", swift % "XCTAssert(f(1))")
    relay = "relay/tests/box.test.mjs"
    monkeypatch.setitem(BASE, relay, "test('a', () => {})\n")
    fold = {"host/tests/test_f.py": looped}
    _write(repo, dict(BASE, **fold))
    assert not _red(repo)  # two rows out, two hidden: worth nothing
    _write(repo, {"host/tests/test_b.py": _tests("test_new")})
    assert _red(repo)
    _write(repo, {"host/tests/test_b.py": None, "panel/Tests/T/T.swift":
                  swift % 'for x in ["a, b", "c",] { XCTAssert(f(x)) }'})
    assert "panel is over: still owes 1 tests" in "\n".join(sb.judge(repo)[1])
    _write(repo, {"panel/Tests/T/T.swift": BASE["panel/Tests/T/T.swift"],
                  relay: BASE[relay] + "test('b', () => {})\n"})
    assert "other is over: still owes 1 tests" in "\n".join(sb.judge(repo)[1])


def test_what_cannot_be_counted_is_red_or_collected(repo, monkeypatch):
    new = "host/tests/test_b.py"
    _write(repo, {new: "def test_x(:\n"})
    assert "cannot read " + new in "\n".join(sb.judge(repo)[1]) and _red(repo)
    # Two whole collections where the change decides what is collected.
    monkeypatch.setattr(sb, "base_tree", lambda root, base, dest: True)
    monkeypatch.setattr(sb, "collect_counts", lambda tree, python, files:
                        {"tests/test_a.py::check_x": 5 if tree == repo else 3})
    for rel, text in (("host/pytest.ini", "python_functions = check_*\n"),
                      ("host/tests/conftest.py",
                       "def pytest_generate_tests(metafunc): pass\n")):
        _write(repo, {new: "\n", rel: text})
        assert "still owes 2 tests" in "\n".join(sb.judge(repo)[1])
        _write(repo, {rel: "# a word\n"})
        assert not _red(repo)
    swift = "panel/Tests/T/T.swift"
    _write(repo, {swift: "@Test(\"a\") func adds() {}\n"})
    assert "still owes 1 tests" in "\n".join(sb.judge(repo)[1])
    base = "class A: XCTestCase {\n  func testA() {}\n  func testB() {}\n}\n"
    monkeypatch.setitem(BASE, swift, base)
    _write(repo, {swift: base + "final class B: A {}\n"})
    assert "still owes 2 tests" in "\n".join(sb.judge(repo)[1])


def test_a_test_made_slower_in_place_is_added_time(repo, tmp_path_factory, monkeypatch):
    """Edited, or its file's helper edited: charged. Only slower: said."""
    monkeypatch.setitem(BASE, A, BASE[A] + "def helper():\n    pass\n")
    again = {"tests/test_a.py::test_one": 2.0}  # as slow when it runs alone
    was = {}  # before the change, in a tree of its own: no price is held for it
    real, together = tmp_path_factory.mktemp("real"), [True]
    _git(real, "init", "-q")
    _commit(real, {"kept": "x"})
    monkeypatch.setenv("GIT_DIR", str(real / ".git"))  # as in a hook of git's

    def timed(root, keys, python=None, env=None):
        if root == repo:
            return again
        head = subprocess.run(["git", "-C", root, "log", "--format=%s"], env=env,
                              capture_output=True, text=True).stdout
        assert head == "base\n" and "GIT_DIR" not in env
        whole, together[0] = together[0], True
        return dict.fromkeys(keys, 0.1) | was if whole else {}
    monkeypatch.setattr(sb, "base_tree", lambda root, base, dest: not _write(
        Path(dest), {"a": "x"}))
    monkeypatch.setattr(sb, "time_again", timed)
    ids = ["tests/test_a.py::test_one", KNOWN]
    for text, red in ((BASE[A] + "# a word\n", False),
                      (BASE[A].replace("one():\n    pass", "one():\n    go()"),
                       True),
                      (BASE[A].replace("helper():\n    pass", "helper():\n    go()"),
                       True)):
        _write(repo, {A: text})
        for took in (0.4, 2.0):
            measured = {ids[0]: took, KNOWN: 1.0}
            assert _red(repo, ids=ids, measured=measured) is (red and took > 1)
    was[ids[0]] = 1.9  # it took that long before the change
    together[0] = False  # one of them red there: each by itself
    red, lines = sb.judge(repo, ids=ids, measured=measured)
    assert not red and "not timed" not in "\n".join(lines)
    monkeypatch.delenv("GIT_DIR")
    assert subprocess.run(["git", "-C", str(real), "log", "--format=%s"],
                          capture_output=True, text=True).stdout == "c\n"
    was.clear()
    with monkeypatch.context() as lost:  # how it was cannot be timed
        lost.setattr(sb, "base_tree", lambda *_: False)
        red, lines = sb.judge(repo, ids=ids, measured=measured)
        assert not red and "not timed as it was before" in "\n".join(lines)
    again[ids[0]] = 0.1  # it was the Mac that was busy
    assert not _red(repo, ids=ids, measured=measured)
    again.clear()  # not timed again: said, and no red for a test it did not add
    red, lines = sb.judge(repo, ids=ids, measured=measured)
    assert not red and "not timed again" in "\n".join(lines)
    slow = "class S: XCTestCase {\n  func testA() { %s }\n}\n"
    monkeypatch.setitem(BASE, "panel/Tests/T/S.swift", slow % "a()")
    _write(repo, {A: BASE[A], "panel/Tests/T/S.swift": slow % "b()"})
    monkeypatch.setitem(BASE, "host/tests/budget/times.json", json.dumps(
        {"panel": {"flat": 0.004, "classes": {"S": [0.1, 1], "K": [1.0, 1]}}}))
    _write(repo, {"host/tests/budget/times.json":
                  '{"panel": {"classes": {"S": [9, 1]}}}'})  # not its to set
    for took, red in (("0.300", False), ("2.000", True)):
        lines = ["panel class: K 1.000 1", "panel class: S %s 1" % took]
        assert sb.swift_time(repo, "panel", lines, "base")[0] is red
    other = "panel/Tests/T/B.swift"
    monkeypatch.setitem(BASE, other, "class B: XCTestCase {\n  func testB() {}\n}\n")
    monkeypatch.setitem(BASE, "host/tests/budget/times.json", json.dumps({"panel": {
        "flat": 0.004, "classes": {"S": [0.1, 1], "K": [1, 1], "B": [30, 1]}}}))
    _write(repo, {other: BASE[other] + "// a word\n"})
    git = sb._git
    monkeypatch.setattr(sb, "_git", lambda root, *args: '{"panel": [0, 0]}'
                        if args[0] == "log" else git(root, *args))
    run = ["panel class: K 1.000 1", "panel class: B 30.000 1"]
    red, said = sb.swift_time(repo, "panel", run + ["panel class: S 2.000 1"], "base")
    assert not red and "inside the 10% (3.01 s)" in "\n".join(said)
    red, said = sb.swift_time(repo, "panel", run + ["panel class: S 9.000 1"], "base")
    assert red and "only 3.01 s over is allowed here" in "\n".join(said)
    said = sb.swift_time(repo, "panel", run + ["panel class: S 0.100 1"], "base")
    assert "0.00 s over, inside the 10%" in "\n".join(said[1])
    monkeypatch.delitem(BASE, "host/tests/budget/budget.json")  # the first one
    assert sb.swift_time(repo, "panel", lines, "base") == (False, [])


def test_only_the_persons_yes_to_exactly_this_lets_it_grow(repo, monkeypatch):
    new = "host/tests/test_b.py"
    _write(repo, {new: _tests("test_new", "test_more")})
    held = (repo / "host/tests/budget/budget.json").read_bytes()
    assert sb.ask_raise(repo, "host", "it guards the merge")[0] == 1
    assert (repo / "host/tests/budget/budget.json").read_bytes() == held
    code, lines = sb.ask_raise(repo, "host", "it guards the merge",
                               asked="raise the test limit")
    assert code == 0 and lines[0].startswith("host +2 tests +0.02 s on card as ")
    # A review's stop reads what this prints, both lines, one run or two.
    answer = "\n".join(("VERDICT: STOP", STOP_CAUSE, *lines,
                        lines[0].replace("host", "panel", 1), lines[1]))
    assert [w["suite"] for w in stop_wishes(answer, "card")] == ["host", "panel"]
    assert sb.load_budget(repo)["host"]["ceiling"] == 12
    owed = sb._over(repo, "host", 0, 1.0)  # with what a tenth would allow
    owed.insert(1, sb._only("host", 0.39, 3.9, 0.8))
    assert stop_wishes("\n".join(("VERDICT: STOP", STOP_CAUSE, *owed)), "card")
    yes = {"suite": "host", "cases": 2, "seconds": 0.02,
           "tests": lines[0].split(" as ")[1].split(" ")[0]}

    def red(*rows):
        monkeypatch.setenv(sb.RAISES_ENV, json.dumps(rows))
        return _red(repo)

    assert not red(yes)
    for other in ({"suite": "panel"}, {"cases": 1}, {"seconds": 0.01},
                  {"tests": "0" * 64}, {"cases": "2"}):
        assert red(dict(yes, **other))
    assert red()  # nobody said yes
    _write(repo, {new: _tests("test_new", "test_other")})
    assert red(yes)  # as many, and not the ones that were asked for
    _write(repo, {new: _tests("test_new", "test_more"),
                  "host/tests/budget/budget.json": _budget(13)})
    assert red(yes)  # a limit above what was asked for
    _write(repo, {new: None})
    assert red(yes)  # and no limit without the tests
    # Both sides of a merge moved it: main's numbers and this branch's raise,
    # and the lower of two medians, never a sum of what each took off.
    sides = {"merge-base": "x", "x": 10, "HEAD": 12, "MERGE_HEAD": 9}
    minutes = {"x": 6.0, "HEAD": 5.0, "MERGE_HEAD": 4.0}

    def side(root, at, rel):
        held = json.loads(_budget(sides[at]))
        held["suites"]["host"]["merge_minutes"] = minutes[at]
        return json.dumps(held)

    monkeypatch.setattr(sb, "_git", lambda root, *args: sides.get(args[0]))
    monkeypatch.setattr(sb, "_at", side)
    assert sb.settle(repo)[0] == 0
    assert sb.load_budget(repo)["host"] == {
        "ceiling": 11, "promise": 3, "seconds": 100, "merge_minutes": 4.0}


def test_the_opening_numbers_are_set_only_before_main_has_any(
        repo, monkeypatch):
    ids = [KNOWN, "tests/test_a.py::test_one", "tests/test_a.py::test_two",
           "tests/test_safe.py::test_locked_door"]
    monkeypatch.setattr(sb, "collected", lambda root: ids)
    assert sb.opening(repo)[0] == 1
    git = sb._git
    monkeypatch.setattr(sb, "_git", lambda root, *args: ""
                        if args[0] == "ls-tree" else git(root, *args))
    assert sb.opening(repo)[0] == 0
    held = sb.load_budget(repo)["host"]
    assert (held["ceiling"], held["promise"]) == (4, 3)


@pytest.fixture(scope="module")
def history(tmp_path_factory):
    """A real repository: `BASE` on main, a card branch cut from it."""
    root = tmp_path_factory.mktemp("history")
    _git(root, "init", "-q", "-b", "main")
    _commit(root, BASE)
    _git(root, "checkout", "-q", "-b", "card")
    return root


@pytest.fixture
def real(history, tmp_path):
    return Path(shutil.copytree(history, tmp_path / "r"))


def test_where_a_change_is_measured_from(real):
    def head(name):
        return subprocess.run(["git", "-C", str(real), "rev-parse", name],
                              capture_output=True, text=True).stdout.strip()

    cut = head("main")
    _commit(real, {"notes.txt": "x\n"})
    assert sb.find_base(real) == (cut, "branch")
    _git(real, "checkout", "-q", "--detach")  # a landing commit
    assert sb.find_base(real) == (cut, "commit")
    _git(real, "checkout", "-q", "main")
    assert sb.find_base(real) == ("HEAD", "main")


def test_a_merge_commit_after_the_same_removal_is_red(real):
    """Two cards took the same test out: only the first may count it."""
    fewer = _tests("test_two", "test_slow")
    _commit(real, {A: fewer, "host/tests/test_c.py": _tests("test_c")})
    _git(real, "checkout", "-q", "main")
    _commit(real, {A: fewer, "host/tests/test_b.py": _tests("test_b")})
    _git(real, "merge", "-q", "--no-ff", "-m", "m", "card")
    _git(real, "checkout", "-q", "--detach")
    assert _red(real)

    def note(at):
        return json.loads(sb._git(real, "notes", "--ref=test-time", "show", at))

    def mark(at, figures):
        _git(real, "notes", "--ref=test-time", "add", "-f", "-m",
             json.dumps({"host": figures}), at)

    def landing():
        return sb.judge(real, base="HEAD^1", suites=("host",), keep=True,
                        protected=False)

    mark("HEAD^1", [0, 0.5])
    mark("HEAD", [9, 10])  # as if this merge never landed: its note is newer
    _git(real, "checkout", "-q", "-B", "card", "HEAD^1")
    _commit(real, {A: _tests("test_slow")})
    assert sb.keep_total(real, "main", {"host": 1.0}, True)  # on a branch
    assert sb._git(real, "notes", "--ref=test-time", "show", "HEAD") is None
    mark("card", [0.05, 9])  # what an earlier check of the branch measured
    _git(real, "checkout", "-q", "--detach", "HEAD^")
    _git(real, "merge", "-q", "--no-ff", "-m", "m", "card")
    red, lines = landing()
    assert not red and "0.05 s over, inside the 10%" in "\n".join(lines)
    assert note("HEAD")["host"] == note("HEAD^2")["host"] == [0.05, 0.55]


def test_an_old_branch_that_adds_is_red_at_its_merge(real):
    """Cut before the budget: main gets it, the branch never saw it."""
    _git(real, "checkout", "-q", "main")
    _git(real, "rm", "-q", "-r", "host/tests/budget")
    _git(real, "commit", "-q", "-m", "before")
    _git(real, "checkout", "-q", "-B", "card")
    _commit(real, {"host/tests/test_b.py": _tests("test_new")})
    _git(real, "checkout", "-q", "main")
    _commit(real, {"host/tests/budget/budget.json": _budget(10)})
    _git(real, "merge", "-q", "--no-ff", "-m", "m", "card")
    _git(real, "checkout", "-q", "--detach")
    assert _red(real)
    assert "merge main into it first" in "\n".join(sb.judge(real)[1])
    # The change that brings the limits owes nothing for what came before them,
    # and is held to its own numbers.
    _git(real, "checkout", "-q", "-B", "first", "card")
    _git(real, "branch", "-f", "main", "card~1")
    for ceiling, over in ((100, False), (1, True)):
        _commit(real, {"host/tests/budget/budget.json": _budget(ceiling)})
        assert _red(real) is over


def test_only_a_whole_run_is_judged():
    def config(source="TESTPATHS", **options):
        base = dict(keyword="", markexpr="", deselect=None, ignore=None,
                    ignore_glob=None, collectonly=False, lf=False, maxfail=0)
        base.update(options)
        return types.SimpleNamespace(
            option=types.SimpleNamespace(**base),
            args_source=types.SimpleNamespace(name=source))

    assert budget_watch.whole_run(config(), {})
    for narrowed in (config("ARGS"), config(keyword="x"), config(maxfail=1)):
        assert not budget_watch.whole_run(narrowed, {})
    for name in ("DARK_ARMY_LINE_RECORD", "DARK_ARMY_BUDGET_ELSEWHERE"):
        assert not budget_watch.whole_run(config(), {name: "/x"})


def test_no_protected_test_is_gone():
    base = sb.find_base(REPO)[0]
    if base is None:
        pytest.skip("no comparison commit in this checkout")
    assert sb.protected_gone(REPO, base) == []
    assert sb.protected_set(REPO) == guard_tier.protected_entries()


def test_the_swift_suites_are_inside_their_budget():
    red, lines = sb.judge(REPO, suites=("panel", "phone"), protected=False)
    assert not red, "\n".join(lines)
