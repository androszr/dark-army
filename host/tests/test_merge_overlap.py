"""`merge_overlap`: whether two pieces of work change the same part of the
code, read from a real temporary repository."""
from __future__ import annotations

import json
import re
import string
import sys
import time
from pathlib import Path

import pytest

from dark_army_daemon import enrollment, merge_overlap
from dark_army_daemon.daemon import BobDaemon
from tests.test_merge_card import (  # noqa: F401  (fixtures and helpers)
    _git, _rev, _template_repo, daemon, repo)

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools"))

PY = ("def greeting_words():\n    return 'a'\n\n\n"
      "def other_thing():\n    one = 1\n    two = 2\n    return one + two\n")


def _write(root, rel, text):
    path = Path(root) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _branch(repo, name, files):
    _git(repo, "checkout", "-q", "-b", name, "main")
    for rel, text in files.items():
        _write(repo, rel, text)
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", name)
    tip = _rev(repo, "HEAD")
    _git(repo, "checkout", "-q", "main")
    return tip


@pytest.fixture
def code(repo):
    _write(repo, "mod.py", PY)
    _write(repo, "use.py", "x = 1\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "code")
    return repo


def _related(d, repo, monkeypatch, a, b, answer=()):
    asked: list = []

    def ask(root, query, timeout=None):
        asked.append(query)
        return list(answer) if answer is not None else None

    monkeypatch.setattr(d, "_lane_map_sync", ask)
    one = _branch(repo, "one", a)
    two = _branch(repo, "two", b)
    d._lane_cache = {}
    return d._lane_related_sync(repo, _rev(repo), one, two), asked


def test_the_same_file_is_related(daemon, code, monkeypatch):
    verdict, asked = _related(daemon[0], code, monkeypatch,
                              {"mod.py": PY + "# a\n"},
                              {"mod.py": "# b\n" + PY})
    assert verdict == (True, merge_overlap.SAME_FILE) and asked == []


@pytest.mark.parametrize("shared", [
    "analytics/events.md", "docs/a.md", "plans/p.md", "CLAUDE.md",
    "host/tests/guard_tier.py"])
def test_files_that_do_not_count_do_not_relate(
        daemon, code, monkeypatch, shared):
    verdict, asked = _related(
        daemon[0], code, monkeypatch,
        {shared: "one\n", "new1.txt": "1\n"},
        {shared: "two\n", "new2.txt": "2\n"})
    assert verdict == (False, "") and asked == []


def test_a_changed_method_used_in_the_others_file(daemon, code, monkeypatch):
    changed = PY.replace("return 'a'", "return 'b'")
    verdict, asked = _related(
        daemon[0], code, monkeypatch, {"mod.py": changed},
        {"{{P}}-use.py": "x = 2\n"},
        answer=[("mod.py", "greeting_words", "{{P}}-use.py")])
    assert verdict == (True, merge_overlap.USES)
    assert "'greeting_words'" in asked[0] and "'{{P}}-use.py'" in asked[0]


def test_the_hunk_heading_names_the_function_changed_inside(
        daemon, code, monkeypatch):
    changed = PY.replace("two = 2", "two = 22")
    _verdict, asked = _related(daemon[0], code, monkeypatch,
                               {"mod.py": changed}, {"use.py": "x = 2\n"})
    assert "'other_thing'" in asked[0] and "greeting_words" not in asked[0]


def test_a_new_function_called_in_the_others_added_line(
        daemon, code, monkeypatch):
    verdict, _ = _related(
        daemon[0], code, monkeypatch,
        {"mod.py": PY + "\n\ndef brand_new_helper():\n    return 1\n"},
        {"use.py": "x = brand_new_helper()\n"})
    assert verdict == (True, merge_overlap.NAMES)


def test_a_short_name_is_ignored(daemon, code, monkeypatch):
    verdict, _ = _related(
        daemon[0], code, monkeypatch,
        {"mod.py": PY + "\n\ndef go():\n    return 1\n"},
        {"use.py": "go()\n"})
    assert verdict == (False, "")


@pytest.mark.parametrize("why", ["no map", "odd path"])
def test_doubt_means_related(daemon, code, monkeypatch, why):
    second = {"use.py": "x = 2\n"} if why == "no map" \
        else {"it's.py": "x = 2\n"}
    verdict, _ = _related(
        daemon[0], code, monkeypatch,
        {"mod.py": PY.replace("'a'", "'b'")}, second,
        answer=None if why == "no map" else [])
    assert verdict == (True, merge_overlap.MAP_FAILED if why == "no map"
                       else merge_overlap.UNREAD)


def test_an_unreadable_side_is_related():
    assert merge_overlap.related(None, merge_overlap.Work(), []) \
        == (True, merge_overlap.NO_MAP)


@pytest.mark.parametrize("setup", ["no script", "no node", "timeout",
                                   "broken", "error"])
def test_the_map_answers_nothing_when_it_cannot(
        tmp_path, monkeypatch, setup):
    import subprocess

    from dark_army_daemon import daemon_merge_lanes as lanes
    d = BobDaemon(sessions_path=tmp_path / "s.json")
    if setup != "no script":
        _write(tmp_path, ".gitnexus/run.cjs", "")
    monkeypatch.setattr(lanes.shutil, "which",
                        lambda *a, **k: None if setup == "no node" else "/n")

    def run(argv, **kw):
        assert argv[0] == "/n" and argv[2] == "cypher" and "shell" not in kw
        if setup == "timeout":
            raise subprocess.TimeoutExpired(argv, 20)
        out = b"not json" if setup == "broken" else b'{"error": "nope"}'
        return subprocess.CompletedProcess(argv, 0, out)

    monkeypatch.setattr(lanes.subprocess, "run", run)
    assert d._lane_map_sync(str(tmp_path), "MATCH") is None


def test_the_maps_table_parses():
    table = {"markdown": "| a | b | c |\n| --- | --- | --- |\n| m.py | f | u.py |",
             "row_count": 1}
    assert merge_overlap.parse_answer(json.dumps(table).encode()) \
        == [("m.py", "f", "u.py")]
    assert merge_overlap.parse_answer(b"[]") == []
    assert merge_overlap.parse_answer(
        json.dumps(dict(table, row_count=2))) is None


def test_the_registry_list_is_the_pickers():
    import touched_tests
    assert merge_overlap.REGISTRY_FILES == set(touched_tests.REGISTRIES)


def test_swift_declarations_are_named():
    diff = ("diff --git a/a.swift b/a.swift\n--- a/a.swift\n+++ b/a.swift\n"
            "@@ -1 +1 @@     private static func laneWords(_ x: Int) {\n"
            "-        old\n+struct FreshThing {\n")
    work = merge_overlap.work(["a.swift"], diff)
    assert work.names == {("a.swift", "laneWords"), ("a.swift", "FreshThing")}


def test_self_root_is_needed_for_side_by_side(tmp_path, monkeypatch):
    d = BobDaemon(sessions_path=tmp_path / "s.json")
    monkeypatch.setattr(enrollment, "self_root", lambda: "")
    assert d._side_by_side_sync(str(tmp_path)) is False


def test_a_name_with_a_trailing_newline_is_never_asked():
    a = merge_overlap.Work(files=frozenset({"a.py"}),
                           names=frozenset({("a.py", "run\n")}))
    b = merge_overlap.Work(files=frozenset({"b.py"}), names=frozenset())
    assert merge_overlap.map_queries(a, b) == ([], merge_overlap.UNREAD)
    named = frozenset({("a.py", "run")})
    assert {c for c in map(chr, range(256)) if merge_overlap.map_queries(
        merge_overlap.Work(frozenset({f"a{c}b.py"}), named), b)[0]
    } == set(string.ascii_letters + string.digits + "_./+ -{}")


BIG = "".join(f"word_{n:06d} = {n}\n" for n in range(20000))


def test_a_diff_over_the_git_reader_cap_is_still_compared(
        daemon, code, monkeypatch):
    assert len(BIG) > 256_000
    verdict, _ = _related(daemon[0], code, monkeypatch,
                          {"big.py": BIG}, {"use.py": "x = 2\n"})
    assert verdict == (False, "")


def test_a_diff_over_the_new_limit_is_too_big(daemon, code, monkeypatch):
    monkeypatch.setattr(merge_overlap, "MAX_DIFF_BYTES", 1000)
    verdict, _ = _related(daemon[0], code, monkeypatch,
                          {"big.py": BIG}, {"use.py": "x = 2\n"})
    assert verdict == (True, merge_overlap.TOO_BIG)


def _many(count, path="a.py"):
    return merge_overlap.Work(
        files=frozenset({path}),
        names=frozenset((path, f"name_{n:05d}") for n in range(count)))


@pytest.mark.parametrize("third", ["found", "failed"])
def test_many_names_are_asked_about_in_parts(daemon, monkeypatch, third):
    d = daemon[0]
    asked: list = []

    def ask(root, query, timeout=None):
        asked.append(query)
        if len(asked) < 3:
            return []
        return [("a.py", "name_00899", "b.py")] if third == "found" else None

    monkeypatch.setattr(d, "_lane_map_sync", ask)
    b = merge_overlap.Work(files=frozenset({"b.py"}))
    verdict = d._lane_pair_sync("/r", _many(900), b)
    assert len(asked) == 3
    assert verdict == (True, merge_overlap.USES if third == "found"
                       else merge_overlap.MAP_FAILED)


def test_too_many_parts_are_not_asked(daemon, monkeypatch):
    d = daemon[0]
    monkeypatch.setattr(d, "_lane_map_sync",
                        lambda *a, **k: pytest.fail("asked"))
    names = merge_overlap.MAX_NAMES * merge_overlap.MAX_QUERIES + 1
    b = merge_overlap.Work(files=frozenset({"b.py"}))
    assert d._lane_pair_sync("/r", _many(names), b) \
        == (True, merge_overlap.TOO_MANY)


def test_a_failed_answer_is_asked_again_after_a_minute(
        daemon, code, monkeypatch):
    d = daemon[0]
    asked: list = []
    now = [1000.0]
    monkeypatch.setattr(d, "_lane_clock", lambda: now[0])
    monkeypatch.setattr(d, "_lane_map_sync",
                        lambda *a, **k: asked.append(1))
    one = _branch(code, "one", {"mod.py": PY.replace("'a'", "'b'")})
    two = _branch(code, "two", {"use.py": "x = 2\n"})
    main = _rev(code)
    for step, expected in ((0, 1), (59, 1), (1, 2)):
        now[0] += step
        assert d._lane_related_sync(code, main, one, two) \
            == (True, merge_overlap.MAP_FAILED)
        assert len(asked) == expected


def test_the_word_lookup_agrees_with_a_search_of_the_text():
    text = ("x = brand_new_helper()\nbrand_new_helper_two = 1\n"
            "a.long_attribute_name + go() + __init_subclass__\n"
            "prefixed_greeting_words = 1\n")
    for name in ("brand_new_helper", "long_attribute_name", "greeting_words",
                 "__init_subclass__", "go", "absent_name_here"):
        old = len(name) >= merge_overlap.NAME_MIN_CHARS \
            and not name.startswith("__") and re.search(
                r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])" % name, text)
        assert merge_overlap._said([("p", name)], text) is bool(old), name


def _bad_and_good(d, code, monkeypatch, slow, bad=1):
    """`bad` pairs whose query always fails, and one pair that answers.
    Returns (ask every pair once, the calls made, the clock)."""
    asked: list = []
    now = [1000.0]

    def ask(root, query, timeout=None):
        asked.append(query)
        if "bad" not in query:
            return []
        now[0] += timeout if slow else 0.1
        return None

    monkeypatch.setattr(d, "_lane_clock", lambda: now[0])
    monkeypatch.setattr(d, "_lane_map_sync", ask)
    one = _branch(code, "one", {"mod.py": PY.replace("'a'", "'b'")})
    others = [_branch(code, f"o{n}", {f"bad{n}.py": "x = 2\n"})
              for n in range(bad)]
    others.append(_branch(code, "fine", {"fine.py": "x = 2\n"}))
    main = _rev(code)

    def pass_():
        return [d._lane_related_sync(code, main, one, o) for o in others]

    return pass_, asked, now


FAILED = (True, merge_overlap.MAP_FAILED)


def test_a_fast_failure_holds_only_its_own_pair(daemon, code, monkeypatch):
    pass_, asked, now = _bad_and_good(daemon[0], code, monkeypatch, False)
    assert pass_() == [FAILED, (False, "")]
    assert len(asked) == 2
    now[0] += 59
    assert pass_() == [FAILED, (False, "")] and len(asked) == 2
    now[0] += 1
    assert pass_() == [FAILED, (False, "")] and len(asked) == 3


@pytest.mark.parametrize("gap", [60, 150])
def test_a_pair_that_always_times_out_does_not_starve_another(
        daemon, code, monkeypatch, gap):
    pass_, _asked, now = _bad_and_good(daemon[0], code, monkeypatch, True)
    assert pass_() == [FAILED, FAILED]
    for _ in range(3):
        now[0] += gap
        got = pass_()
        if got[1] == (False, ""):
            break
    assert got == [FAILED, (False, "")]


def test_a_hanging_map_costs_one_call_a_pass(daemon, code, monkeypatch):
    pass_, asked, now = _bad_and_good(daemon[0], code, monkeypatch, True,
                                      bad=3)
    for n in range(1, 4):
        assert pass_()[:3] == [FAILED] * 3
        assert len(asked) == n
        assert pass_()[:3] == [FAILED] * 3 and len(asked) == n
        now[0] += 60


def test_a_pair_with_no_tip_could_not_be_read(daemon):
    assert daemon[0]._lane_related_sync("/r", "a" * 40, "", "b" * 40) \
        == (True, merge_overlap.UNREAD)


@pytest.mark.parametrize("over, why", [(0, ""), (1, merge_overlap.TOO_MANY)])
def test_a_pair_is_asked_about_up_to_the_file_limit(over, why):
    count = merge_overlap.MAX_FILES - 1 + over
    a = merge_overlap.Work(files=frozenset(f"f{n}.py" for n in range(count)),
                           names=frozenset({("f0.py", "run")}))
    b = merge_overlap.Work(files=frozenset({"b.py"}))
    queries, got = merge_overlap.map_queries(a, b)
    assert (len(queries), got) == (0 if over else 1, why)


@pytest.mark.parametrize("name, line, reason", [
    ("finished", "# the finished card, once a question", ""),
    ("finished", "x = finished(card)", merge_overlap.NAMES),
    ("readsLateRows", "// what readsLateRows does", merge_overlap.NAMES),
])
def test_a_plain_word_counts_only_as_a_call(
        daemon, code, monkeypatch, name, line, reason):
    verdict, _ = _related(
        daemon[0], code, monkeypatch,
        {"mod.py": PY + f"\n\ndef {name}(x):\n    return 1\n"},
        {"use.py": line + "\n"})
    assert verdict == (bool(reason), reason)


def test_a_card_with_more_than_256_kb_of_changes_is_still_compared(
        daemon, code, monkeypatch):
    big = "\n".join("x%d = %r" % (n, "y" * 80) for n in range(5000)) + "\n"
    verdict, _ = _related(daemon[0], code, monkeypatch,
                          {"big.py": big}, {"other.py": "z = 1\n"})
    assert verdict == (False, "")


def test_one_long_word_is_read_at_once():
    started = time.process_time()
    assert not merge_overlap._said({("p", "finished")}, "a" * 200_000)
    assert time.process_time() - started < 2.0
