# host/tests/test_scouting_findings.py
"""The Scouting skill's `findings.json`: the strict checker, the tolerant
parser, the bounded loader and the byte copy the skill runs."""
import copy
import filecmp
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from dark_army_daemon import scouting_findings as sf

ROOT = Path(__file__).resolve().parents[2]
GOOD = ROOT / "host/tests/fixtures/scouting/good/findings.json"
BAD = ROOT / "host/tests/fixtures/scouting/bad/findings.json"
COPY = ROOT / ".claude/skills/scouting/scouting_check.py"
ORIGINAL = ROOT / "host/dark_army_daemon/scouting_findings.py"


def _good():
    return json.loads(GOOD.read_text())


def test_the_good_fixture_checks_ok():
    assert sf.check(_good()) == []


@pytest.mark.parametrize("mutate, expect", [
    (lambda o: o.pop("source"), "missing source"),
    (lambda o: o.update(schema=2), "schema must be 1"),
    (lambda o: o["source"].update(url="ftp://x.example/a"), "source: url"),
    (lambda o: o["source"].update(url="https://"), "source: url"),
    (lambda o: o["source"].update(fetched="today"), "fetched"),
    (lambda o: o["ideas"][0].pop("summary"), "idea replay-log: missing summary"),
    (lambda o: o["ideas"][1].update(id="replay-log"), "duplicate id"),
    (lambda o: o["ideas"][0].update(rank=5), "ranks are not 1..3"),
    (lambda o: o["ideas"][0].update(priority="urgent"), "priority must be"),
    (lambda o: o["ideas"][0].update(effort="XL"), "effort must be"),
    (lambda o: o["ideas"][0].update(title="x" * 121), "title must be"),
    (lambda o: o["ideas"][0].update(summary="x" * 601), "summary must be"),
    (lambda o: o["ideas"][0].update(insights=[]), "insights must be"),
    (lambda o: o["ideas"][0].update(touches=["t"] * 11), "touches must be"),
    (lambda o: o["ideas"][0].update(who_benefits="x" * 1001), "who_benefits"),
    (lambda o: o["ideas"][0].update(id="Bad Id"), "id must match"),
    (lambda o: o.update(ideas=[]), "ideas must number"),
    (lambda o: o.pop("inspiration"), "inspiration must be"),
    (lambda o: o.update(inspiration="too short"), "inspiration must be"),
    (lambda o: o["ideas"][1].pop("kind"), "idea cost-badge: kind must be"),
    (lambda o: o["ideas"][1].update(kind="big"), "kind must be one of"),
    (lambda o: o["ideas"][0].update(kind="feature"), "no direction idea"),
    (lambda o: o.update(ideas=[copy.deepcopy(o["ideas"][0])
                               for _ in range(21)]), "ideas must number"),
    # The shortlist: six for a page, ten for a repository.
    (lambda o: o.update(ideas=[dict(copy.deepcopy(o["ideas"][2]),
                                    id="x%d" % n, rank=n)
                               for n in range(1, 8)]),
     "ideas must number 1 to 6 for a page, not 7"),
    (lambda o: (o["source"].update(url="https://github.com/a/b"),
                o.update(ideas=[dict(copy.deepcopy(o["ideas"][2]),
                                     id="x%d" % n, rank=n)
                                for n in range(1, 12)])),
     "ideas must number 1 to 10 for a repository, not 11"),
    # High has to discriminate.
    (lambda o: [i.update(priority="high") for i in o["ideas"]],
     "at most 2 high ideas, not 3"),
    # Every idea names what Dark Army does today at a checked path:line.
    (lambda o: o["ideas"][0].pop("today"), "idea replay-log: today must be"),
    (lambda o: o["ideas"][1].update(today="Nothing like it exists."),
     "idea cost-badge: today must be"),
])
def test_each_bound_is_refused_in_words(mutate, expect):
    obj = _good()
    mutate(obj)
    problems = sf.check(obj)
    assert any(expect in p for p in problems), problems


def test_not_an_object_is_refused():
    assert sf.check([1]) == ["the file must hold one JSON object"]


def test_parse_reads_the_good_file_in_rank_order():
    source, ideas, dropped = sf.parse(_good())
    assert source["fetched"] == "2026-12-16" and dropped == 0
    assert [i["rank"] for i in ideas] == [1, 2, 3]
    assert ideas[2]["who_benefits"] == ""


def test_parse_carries_inspiration_and_kind_and_tolerates_their_absence():
    source, ideas, _ = sf.parse(_good())
    assert source["inspiration"].startswith("The article's bet")
    assert [i["kind"] for i in ideas] == ["direction", "feature", "polish"]
    old = _good()
    old.pop("inspiration")
    old["ideas"][0].pop("kind")
    old["ideas"][1]["kind"] = "a-kind-from-a-newer-build"
    source, ideas, dropped = sf.parse(old)
    assert source["inspiration"] == "" and dropped == 0
    assert [i["kind"] for i in ideas] == ["", "", "polish"]


def test_parse_drops_one_bad_idea_and_keeps_the_rest():
    obj = _good()
    obj["ideas"][1]["priority"] = "nope"
    source, ideas, dropped = sf.parse(obj)
    assert dropped == 1 and [i["id"] for i in ideas] == [
        "replay-log", "quiet-hours"]


def test_parse_ignores_unknown_keys_and_reads_a_newer_schema():
    obj = _good()
    obj["schema"] = 2
    obj["extra"] = {"x": 1}
    obj["ideas"][0]["flavour"] = "new"
    source, ideas, _ = sf.parse(obj)
    assert source and "flavour" not in ideas[0] and len(ideas) == 3


def test_parse_of_nothing_valid_is_nothing():
    obj = _good()
    for idea in obj["ideas"]:
        idea["effort"] = "?"
    assert sf.parse(obj) == (None, [], 3)
    assert sf.parse("text") == (None, [], 0)
    obj = _good()
    obj["source"]["url"] = "nope"
    assert sf.parse(obj)[0] is None


def test_load_refuses_a_symlink_an_oversize_file_and_bad_json(tmp_path):
    real = tmp_path / "real.json"
    real.write_text(GOOD.read_text())
    assert sf.load(str(real)) is not None
    link = tmp_path / "link.json"
    os.symlink(real, link)
    assert sf.load(str(link)) is None
    big = tmp_path / "big.json"
    big.write_text(" " * (sf.MAX_BYTES + 1))
    assert sf.load(str(big)) is None
    bad = tmp_path / "bad.json"
    bad.write_text("{nope")
    assert sf.load(str(bad)) is None
    assert sf.load(str(tmp_path / "missing.json")) is None
    assert sf.load(str(tmp_path)) is None


def test_the_skills_copy_is_byte_identical():
    assert filecmp.cmp(ORIGINAL, COPY, shallow=False)


def _run_copy(path, *args, capsys):
    import runpy
    old = sys.argv
    sys.argv = [str(path), *args]
    try:
        with pytest.raises(SystemExit) as stop:
            runpy.run_path(str(path), run_name="__main__")
    finally:
        sys.argv = old
    return stop.value.code, capsys.readouterr().out


def test_running_the_copy_prints_ok_and_the_bad_fixture_exits_one(capsys):
    code, out = _run_copy(COPY, str(GOOD), capsys=capsys)
    assert code == 0 and out.strip() == "ok"
    code, out = _run_copy(COPY, str(BAD), capsys=capsys)
    assert code == 1 and "priority must be" in out
    code, _ = _run_copy(COPY, capsys=capsys)
    assert code == 2


def test_the_module_stays_stdlib_only_and_python_39_safe():
    import ast
    tree = ast.parse(ORIGINAL.read_text())
    imported = set()
    for node in ast.walk(tree):
        assert not isinstance(node, getattr(ast, "Match", ())), "no match"
        if isinstance(node, ast.Import):
            imported.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add((node.module or "").split(".")[0])
    assert imported <= set(sys.stdlib_module_names), imported


# The folder around a findings file (21 Dec 2026: a YouTube run opened 5 of
# 48 chosen frames and left its top idea's premise "not checked").

def _youtube(tmp_path, notes=None, report=None):
    obj = _good()
    obj["source"]["url"] = "https://www.youtube.com/watch?v=pz74r-4dGfQ"
    path = tmp_path / "findings.json"
    path.write_text(json.dumps(obj))
    if notes is not None:
        (tmp_path / "research").mkdir()
        (tmp_path / "research" / "watch.md").write_text(notes)
    if report is not None:
        (tmp_path / "report.md").write_text(report)
    return str(path), obj


_NOTES = "Frames opened: %d of 48\n\n" + "".join(
    "## [%02d:00] Chapter %d\nSaid: x\nShown: y\nDark Army: z\n\n" % (i * 5, i) for i in range(4))


def test_a_youtube_run_without_watch_notes_is_refused(tmp_path):
    path, obj = _youtube(tmp_path)
    assert any("watch.md is missing" in p for p in sf.folder_problems(path, obj))


def test_a_shallow_watch_is_refused_and_a_full_one_passes(tmp_path):
    path, obj = _youtube(tmp_path, notes=_NOTES % 5)
    assert any("5 of 48" in p for p in sf.folder_problems(path, obj))
    (tmp_path / "research" / "watch.md").write_text(_NOTES % 40)
    assert sf.folder_problems(path, obj) == []


def test_watch_notes_need_chapter_sections(tmp_path):
    path, obj = _youtube(tmp_path, notes="Frames opened: 48 of 48\n## [00:00] Only one\n")
    assert any("sections" in p for p in sf.folder_problems(path, obj))


def test_an_unchecked_premise_under_open_questions_is_refused(tmp_path):
    report = ("# R\n\n## Open questions\n\n- Whether X ships was not checked.\n"
              "- Cost was not measured here.\n\n## Other\n- not checked elsewhere is fine\n")
    path, obj = _youtube(tmp_path, notes=_NOTES % 48, report=report)
    problems = sf.folder_problems(path, obj)
    assert len(problems) == 1 and "Whether X ships" in problems[0]


def test_an_article_needs_no_watch_notes(tmp_path):
    obj = _good()
    path = tmp_path / "findings.json"
    path.write_text(json.dumps(obj))
    assert sf.folder_problems(str(path), obj) == []
