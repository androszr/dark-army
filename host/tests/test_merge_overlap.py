"""`merge_overlap`: whether two pieces of work change the same part of the
code, read from a real temporary repository."""
from __future__ import annotations

import json
import sys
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

    def ask(root, query):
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
        {"use.py": "x = 2\n"},
        answer=[("mod.py", "greeting_words", "use.py")])
    assert verdict == (True, merge_overlap.USES)
    assert "'greeting_words'" in asked[0] and "'use.py'" in asked[0]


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
    assert verdict == (True, merge_overlap.NO_MAP)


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
    assert merge_overlap.map_query(a, b) is None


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
