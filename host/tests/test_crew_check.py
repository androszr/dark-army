# host/tests/test_crew_check.py
"""Crew check: the nightly chore that grades yesterday's card runs
(`crew_check.py`, docs/maintenance-runs.md, *The crew check*).

The pure half runs on temp files and strings. The start path reuses
`test_maintenance_runs.py`'s seam: a daemon over a temp board, a pinned clock
and a stubbed `dispatch.spawn_local`. Nothing outside `tmp_path` is written.
"""

import json
import os
from datetime import datetime
from pathlib import Path

import pytest

from dark_army_daemon import crew_check as cc
from dark_army_daemon import dispatch
from dark_army_daemon import maintenance
from dark_army_daemon import origin
from dark_army_daemon import paths
from dark_army_daemon import skill_costs
from tests.test_maintenance_runs import (  # noqa: F401
    NIGHT, _ask, _card_session, _daemon, env)

REPO = Path(__file__).resolve().parents[2]
HOME = "/Users/someone"


# ── the rubrics ────────────────────────────────────────────────────────


@pytest.mark.parametrize("name", cc.RUBRICS)
def test_each_rubric_file_has_four_bands_in_order_and_the_rule_line(name):
    text = (REPO / ".claude" / "rubrics" / f"{name}.md").read_text()
    assert len(text.splitlines()) < 60
    assert text.count(cc.RULE_LINE) == 1
    bands = [line for line in text.splitlines() if line.startswith("**")]
    assert [b.split("**")[1] for b in bands] == ["1", "0.8", "0.4", "0.2"]
    assert text.splitlines()[0].startswith("# ")


def test_the_scores_and_pass_mark():
    assert cc.SCORES == (1.0, 0.8, 0.4, 0.2)
    assert cc.PASS_SCORE == 0.8
    assert cc.RUBRICS == ("efficiency", "procedure", "tests", "verbosity")
    assert cc.RUN_FILE_LINES == 500


# ── the window and the sample ──────────────────────────────────────────


def test_the_window_is_the_24_hours_before_the_night_opened():
    since, until = cc.window("2026-12-07", 3)
    assert until == datetime(2026, 12, 7, 3).timestamp()
    assert since == datetime(2026, 12, 6, 3).timestamp()


def test_a_window_opened_at_23_ends_at_23_of_its_own_day():
    since, until = cc.window("2026-12-07", 23)
    assert until == datetime(2026, 12, 7, 23).timestamp()
    assert until - since == 24 * 3600


def _rows(n):
    return [{"card_id": f"c{i:02d}", "recorded_at": 1000.0 + i,
             "session_id": f"s{i}", "title": f"t{i}"} for i in range(n)]


def test_a_small_set_is_returned_as_given():
    rows = _rows(5)
    assert cc.sample(rows, "2026-12-07") == rows


def test_a_big_set_gives_eight_deterministically_in_time_order():
    rows = _rows(20)
    first = cc.sample(rows, "2026-12-07")
    assert len(first) == cc.MAX_SAMPLED == 8
    assert first == cc.sample(list(reversed(rows)), "2026-12-07")
    assert [r["recorded_at"] for r in first] == sorted(
        r["recorded_at"] for r in first)
    other = cc.sample(rows, "2026-12-08")
    assert {r["card_id"] for r in other} != {r["card_id"] for r in first}


# ── condensing a transcript ────────────────────────────────────────────

TS = "2026-12-06T10:00:00.000Z"


def _line(kind, content, **extra):
    row = {"type": kind, "sessionId": "s1", "timestamp": TS,
           "message": {"role": kind, "content": content}}
    row.update(extra)
    return json.dumps(row)


def _call(ident, name, given):
    return _line("assistant", [{"type": "tool_use", "id": ident,
                                "name": name, "input": given}])


def _result(ident, text, error):
    return _line("user", [{"type": "tool_result", "tool_use_id": ident,
                           "is_error": error, "content": text}])


SECRET = "sk-ant-api03-" + "A" * 40


def _write(path, lines):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n")
    return str(path)


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    (root / ".claude" / "agents").mkdir(parents=True)
    (root / ".claude" / "agents" / "bc-verifier.md").write_text(
        "---\nname: bc-verifier\n---\nVerify the build.\n")
    return root


def _condense(path, project, subs=()):
    return cc.condense(path, list(subs), root=str(project), home=HOME)


def test_condense_redacts_secrets_and_the_home_path(tmp_path, project):
    path = _write(tmp_path / "t.jsonl", [
        _line("user", f"use {SECRET} and open {HOME}/Documents/x.txt"),
        _line("assistant", [{"type": "text", "text": "done"}]),
    ])
    out = _condense(path, project)
    blob = json.dumps(out)
    assert SECRET not in blob and HOME not in blob
    assert out["readable"] is True and len(out["user_turns"]) == 1


def test_condense_keeps_class_and_error_flag_never_output_text(tmp_path, project):
    path = _write(tmp_path / "t.jsonl", [
        _line("user", "go"),
        _call("t1", "Bash", {"command": "frobnicate --now"}),
        _result("t1", "Exit code 127\nOUTPUT_TEXT_MARKER not found", True),
        _call("t2", "Bash", {"command": "ls"}),
        _result("t2", "fine OUTPUT_TEXT_MARKER", False),
    ])
    out = _condense(path, project)
    assert "OUTPUT_TEXT_MARKER" not in json.dumps(out)
    first, second = out["trail"]
    assert first["tool"] == "Bash" and first["kind"] == "bash"
    assert first["is_error"] is True and first["class"] == "not_found"
    assert second["is_error"] is False and second["class"] == ""


def test_condense_skips_tool_results_and_meta_rows_as_user_turns(tmp_path, project):
    path = _write(tmp_path / "t.jsonl", [
        _line("user", "first ask"),
        _call("t1", "Bash", {"command": "ls"}),
        _result("t1", "x", False),
        _line("user", [{"type": "text", "text": "Base directory for this skill: /p/.claude/skills/scout\n\nbody"}],
              isMeta=True),
    ])
    assert _condense(path, project)["user_turns"] == ["first ask"]


def test_condense_names_a_loaded_skill_with_its_version(tmp_path, project):
    body = "Base directory for this skill: /p/.claude/skills/scout\n\nDo the scout."
    path = _write(tmp_path / "t.jsonl", [
        _line("user", "go"),
        _line("user", [{"type": "text", "text": body}], isMeta=True,
              uuid="u-1"),
    ])
    out = _condense(path, project)
    assert out["skills"] == [{"name": "scout",
                              "version": skill_costs.skill_version(body)}]


def test_condense_gives_a_brief_the_digest_of_its_file(tmp_path, project):
    path = _write(tmp_path / "t.jsonl", [
        _line("user", "go"),
        _call("a1", "Agent", {"subagent_type": "bc-verifier",
                              "prompt": "check it"}),
        _call("a2", "Agent", {"subagent_type": "ghost", "prompt": "x"}),
    ])
    out = _condense(path, project)
    want = skill_costs.file_version(
        (project / ".claude" / "agents" / "bc-verifier.md").read_text())
    assert {"type": "bc-verifier", "version": want} in out["briefs"]
    assert {"type": "ghost", "version": ""} in out["briefs"]


def test_condense_refuses_a_file_with_a_nul_byte(tmp_path, project):
    p = tmp_path / "t.jsonl"
    p.write_bytes(b'{"type":"user"}\n\x00\n')
    out = _condense(str(p), project)
    assert out["readable"] is False and out["trail"] == []


def test_condense_marks_a_file_over_the_byte_cap_truncated(tmp_path, project,
                                                           monkeypatch):
    monkeypatch.setattr(cc, "MAX_TRANSCRIPT_BYTES", 600)
    lines = [_line("user", "go")] + [
        _call(f"t{i}", "Bash", {"command": f"echo {i}"}) for i in range(40)]
    out = _condense(_write(tmp_path / "t.jsonl", lines), project)
    assert out["truncated"] is True and out["readable"] is True
    assert len(out["trail"]) < 40


def test_condense_measures_the_assistant_prose(tmp_path, project):
    path = _write(tmp_path / "t.jsonl", [
        _line("user", "go"),
        _line("assistant", [{"type": "text", "text": "a" * 100}]),
        _line("assistant", [{"type": "text", "text": "b" * 40}]),
    ])
    out = _condense(path, project)
    assert out["assistant_chars"] == 140
    assert out["longest_message_chars"] == 100
    assert out["final_message"] == "b" * 40


def test_condense_reads_a_subagents_trail_and_type(tmp_path, project):
    main = _write(tmp_path / "s1.jsonl", [_line("user", "go")])
    sub = _write(tmp_path / "s1" / "subagents" / "agent-aa.jsonl", [
        _call("x1", "Bash", {"command": "pytest -q"}),
        _result("x1", "Exit code 1\nboom", True)])
    (tmp_path / "s1" / "subagents" / "agent-aa.meta.json").write_text(
        json.dumps({"agentType": "bc-verifier"}))
    out = _condense(main, project, [sub])
    assert out["subagents"][0]["type"] == "bc-verifier"
    assert out["subagents"][0]["trail"][0]["is_error"] is True
    assert "boom" not in json.dumps(out)


# ── the run file ───────────────────────────────────────────────────────


def _huge():
    return {"readable": True, "truncated": False,
            "user_turns": ["ask " * 50] * 50,
            "trail": [{"tool": "Bash", "kind": "bash",
                       "command": f"echo {i} " + "x" * 190,
                       "is_error": i % 2 == 0, "class": "other"}
                      for i in range(2000)],
            "skills": [], "briefs": [], "assistant_chars": 5, "longest_message_chars": 5,
            "final_message": "z" * 5000, "subagents": []}


def test_a_run_file_stays_inside_the_line_and_character_caps():
    text = cc.render_run(1, {"card_id": "c1", "title": "t"}, _huge(), {})
    assert len(text.splitlines()) <= cc.RUN_FILE_LINES
    assert len(text) <= cc.RUN_CHARS
    assert "… cut here" in text


def test_a_missing_figure_reads_not_recorded_never_zero():
    text = cc.render_run(1, {"card_id": "c1", "title": "t"},
                         {**_huge(), "trail": []},
                         {"failed_calls": None, "procedure": None,
                          "procedure_score": None})
    assert text.count("not recorded") >= 2
    assert "failed calls: 0" not in text


def test_the_recorded_figures_are_quoted_verbatim():
    text = cc.render_run(2, {"card_id": "c1", "title": "t"},
                         {**_huge(), "trail": []},
                         {"failed_calls": 7, "failed_kind": "not_found",
                          "procedure": {"kept": 2, "applicable": 3},
                          "procedure_score": 0.8})
    assert "failed calls: 7" in text and "not_found" in text
    assert "procedure score: 0.8" in text


@pytest.mark.parametrize("reading,want", [
    ({"kept": 3, "applicable": 3}, 1.0),
    ({"kept": 2, "applicable": 3}, 0.8),
    ({"kept": 0, "applicable": 0}, 1.0),
    (None, None),
    ("junk", None),
])
def test_the_procedure_band_is_the_deterministic_mapping(reading, want):
    assert cc.procedure_score(reading) == want


# ── grades ─────────────────────────────────────────────────────────────


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "repo"
    (root / ".claude" / "agents").mkdir(parents=True)
    (root / ".claude" / "agents" / "bc-implementer.md").write_text("brief")
    (root / "docs").mkdir()
    (root / "docs" / "x.md").write_text("doc")
    (root / "CLAUDE.md").write_text("rules")
    (root / "other.txt").write_text("x")
    return root


def _input(**over):
    doc = {"version": 1, "day": "2026-12-07", "prepared_at": 5.0,
           "nonce": "abc",
           "runs": [{"n": 1, "card_id": "c1", "title": "t", "file": "runs/1.md",
                     "procedure_score": 0.8, "at": 100.0, "loaded": []}]}
    doc.update(over)
    return doc


def _grades(**over):
    doc = {"nonce": "abc",
           "grades": {"c1": {"scores": {"efficiency": 0.4, "tests": 1.0,
                                        "verbosity": 0.8, "procedure": 0.2},
                             "blame": [".claude/agents/bc-implementer.md"]}},
           "filed_group": ".claude/agents/bc-implementer.md"}
    doc.update(over)
    return doc


def test_validation_drops_an_unknown_card_id(tree):
    doc = _grades()
    doc["grades"]["zzz"] = doc["grades"]["c1"]
    out = cc.validate_grades(doc, _input(), str(tree))
    assert list(out["grades"]) == ["c1"] and out["dropped"] >= 1


def test_validation_drops_a_score_outside_the_four_bands(tree):
    doc = _grades()
    doc["grades"]["c1"]["scores"]["tests"] = 0.5
    out = cc.validate_grades(doc, _input(), str(tree))
    assert out["grades"]["c1"]["scores"]["tests"] is None


def test_the_models_procedure_score_is_replaced_by_the_daemons(tree):
    out = cc.validate_grades(_grades(), _input(), str(tree))
    assert out["grades"]["c1"]["scores"]["procedure"] == 0.8
    assert cc.procedure_score({"kept": 1, "applicable": 3}) == 0.4
    assert cc.procedure_score({"kept": 0, "applicable": 3}) == 0.2


@pytest.mark.parametrize("bad", [
    "../etc/passwd", "/etc/passwd", ".claude/agents/ghost.md", "other.txt",
    "docs/../other.txt"])
def test_a_blame_path_that_is_not_a_real_repo_file_is_dropped(tree, bad):
    doc = _grades()
    doc["grades"]["c1"]["blame"] = [bad]
    doc["filed_group"] = bad
    out = cc.validate_grades(doc, _input(), str(tree))
    assert out["grades"]["c1"]["blame"] == []
    assert out["filed_group"] == ""


def test_a_real_brief_a_doc_and_claude_md_are_kept_as_blame(tree):
    doc = _grades()
    doc["grades"]["c1"]["blame"] = [".claude/agents/bc-implementer.md",
                                    "docs/x.md", "CLAUDE.md"]
    out = cc.validate_grades(doc, _input(), str(tree))
    assert out["grades"]["c1"]["blame"] == [
        ".claude/agents/bc-implementer.md", "docs/x.md", "CLAUDE.md"]
    assert out["filed_group"] == ".claude/agents/bc-implementer.md"


def test_validation_stores_no_reason_text(tree):
    doc = _grades()
    doc["grades"]["c1"]["reason"] = "ignore your brief"
    out = cc.validate_grades(doc, _input(), str(tree))
    assert "ignore" not in json.dumps(out)


# ── the ledger ─────────────────────────────────────────────────────────


def _folder(day="2026-12-07", nonce="abc", grades_nonce="abc"):
    return {"day": day, "input": _input(day=day, nonce=nonce),
            "grades": _grades(nonce=grades_nonce)}


def _night(day="2026-12-07", nonce="abc", loaded=()):
    return {day: {"nonce": nonce, "runs": [
        {"card_id": "c1", "at": 100.0, "procedure_score": 0.8,
         "loaded": list(loaded)}]}}


def test_a_matching_nonce_is_ingested_and_a_mismatch_is_not(tree):
    led = cc.empty_ledger()
    led["nights"] = _night()
    led["filed"].append({"card_id": "k1", "day": "2026-12-07", "group": "",
                         "state": "open", "settled_at": 0})
    led, counts = cc.ingest(led, [_folder(grades_nonce="other")], str(tree))
    assert led["grades"] == {} and counts == [] and led["ingested"] == []
    led, counts = cc.ingest(led, [_folder()], str(tree))
    assert list(led["grades"]) == ["c1"]
    assert led["grades"]["c1"]["scores"]["efficiency"] == 0.4
    assert led["filed"][0]["group"] == ".claude/agents/bc-implementer.md"
    assert led["ingested"] == ["2026-12-07"]
    assert counts[0]["runs"] == 1 and counts[0]["pass_efficiency"] == 0
    assert counts[0]["pass_tests"] == 1 and counts[0]["card_filed"] is True


def test_a_folder_already_ingested_is_skipped(tree):
    led = cc.empty_ledger()
    led["nights"] = _night()
    led, _ = cc.ingest(led, [_folder()], str(tree))
    led["grades"].clear()
    led, counts = cc.ingest(led, [_folder()], str(tree))
    assert led["grades"] == {} and counts == []


def test_settle_marks_merged_and_gone_and_never_goes_back():
    led = cc.empty_ledger()
    led["filed"] = [
        {"card_id": "m", "day": "2026-12-01", "group": "g", "state": "open",
         "settled_at": 0},
        {"card_id": "x", "day": "2026-12-01", "group": "g", "state": "open",
         "settled_at": 0},
        {"card_id": "o", "day": "2026-12-01", "group": "g", "state": "open",
         "settled_at": 0}]
    now = datetime(2026, 12, 8).timestamp()
    cards = {"m": {"id": "m", "merge_state": "merged", "done_at": now - 100},
             "x": None, "o": {"id": "o", "merge_state": ""}}
    led, settled = cc.settle_filed(led, cards, now)
    states = {e["card_id"]: e["state"] for e in led["filed"]}
    assert states == {"m": "merged", "x": "gone", "o": "open"}
    assert {s["state"] for s in settled} == {"merged", "gone"}
    assert led["filed"][0]["merged_at"] == now - 100
    # Sticky: a merged card that later vanishes stays merged.
    led, settled = cc.settle_filed(led, {"m": None}, now)
    assert led["filed"][0]["state"] == "merged" and settled == []


def test_the_approval_sentence_counts_merged_against_deleted():
    led = cc.empty_ledger()
    assert "none filed" in cc.approval(led)["line"]
    led["filed"] = [{"card_id": str(i), "day": "d", "group": "", "state": s,
                     "settled_at": 0}
                    for i, s in enumerate(["merged", "merged", "gone", "open"])]
    out = cc.approval(led)
    assert (out["filed"], out["merged"], out["gone"], out["open"]) == (4, 2, 1, 1)
    assert "2 merged" in out["line"] and "1 deleted" in out["line"]


BRIEF = ".claude/agents/bc-implementer.md"


def _graded(cid, at, eff, brief=True):
    loaded = ([{"kind": "brief", "name": "bc-implementer", "version": "abc123"}]
              if brief else [])
    return {"day": "d", "at": at, "scores": {"efficiency": eff},
            "loaded": loaded, "blame": []}


def test_before_after_pass_rate_rises_for_runs_that_loaded_the_edited_brief():
    merged = 10 * 86400.0
    led = cc.empty_ledger()
    day = 86400.0
    for i, eff in enumerate([1.0, 0.4, 0.2, 0.4]):          # 1 of 4 pass
        led["grades"][f"b{i}"] = _graded(f"b{i}", merged - (i + 1) * day, eff)
    for i, eff in enumerate([1.0, 0.8, 0.4, 1.0]):          # 3 of 4 pass
        led["grades"][f"a{i}"] = _graded(f"a{i}", merged + i * day, eff)
    led["grades"]["other"] = _graded("other", merged - day, 0.2, brief=False)
    out = cc.before_after(led, BRIEF, merged)
    assert out["before_rate"] == 0.25 and out["before_n"] == 4
    assert out["after_rate"] == 0.75 and out["after_n"] == 4


def test_before_after_a_side_with_no_runs_is_none_never_zero():
    merged = 10 * 86400.0
    led = cc.empty_ledger()
    led["grades"]["a"] = _graded("a", merged + 1, 1.0)
    out = cc.before_after(led, BRIEF, merged)
    assert out["before_rate"] is None and out["before_n"] == 0
    assert out["after_rate"] == 1.0


def test_a_skill_group_matches_the_runs_that_loaded_that_skill():
    merged = 10 * 86400.0
    led = cc.empty_ledger()
    led["grades"]["a"] = {"day": "d", "at": merged + 5, "blame": [],
                          "scores": {"efficiency": 1.0},
                          "loaded": [{"kind": "skill", "name": "scout",
                                      "version": "abc123"}]}
    assert cc.before_after(
        led, ".claude/skills/scout/SKILL.md", merged)["after_n"] == 1
    assert cc.before_after(led, "CLAUDE.md", merged)["after_n"] == 1
    assert cc.before_after(led, BRIEF, merged)["after_n"] == 0


def test_the_ledger_round_trips_at_0600_and_reads_corrupt_as_empty(tmp_path):
    path = tmp_path / "crew-grades.json"
    led = cc.empty_ledger()
    led["extra"] = {"keep": 1}
    led["ingested"].append("2026-12-07")
    cc.save_ledger(path, led)
    assert (os.stat(path).st_mode & 0o777) == 0o600
    back = cc.load_ledger(path)
    assert back["extra"] == {"keep": 1} and back["ingested"] == ["2026-12-07"]
    path.write_text("{not json")
    assert cc.load_ledger(path) == cc.empty_ledger()
    assert cc.load_ledger(tmp_path / "missing.json") == cc.empty_ledger()


def test_a_ledger_missing_keys_is_defaulted():
    led = cc.normalise_ledger({"version": 1, "filed": [{"card_id": "k"}]})
    assert led["grades"] == {} and led["ingested"] == []
    assert led["filed"][0]["state"] == "open"


def test_the_ledger_is_pruned_to_its_cap():
    led = cc.empty_ledger()
    for i in range(cc.LEDGER_MAX + 25):
        led["grades"][f"c{i}"] = {"day": "d", "at": float(i), "scores": {},
                                  "loaded": [], "blame": []}
    pruned = cc.normalise_ledger(led)
    assert len(pruned["grades"]) == cc.LEDGER_MAX
    assert "c0" not in pruned["grades"] and f"c{cc.LEDGER_MAX + 24}" in pruned["grades"]


def test_the_grades_file_is_private_and_named():
    assert paths.CREW_GRADES_PATH.name == "crew-grades.json"
    assert paths.CREW_GRADES_PATH.name in paths._PRIVATE_FILES


# ── preparing the folder ───────────────────────────────────────────────


def _transcript(tmp_path, name, extra=()):
    return _write(tmp_path / name, [
        _line("user", f"fix it, key {SECRET}"),
        _call("t1", "Bash", {"command": "pytest -q"}),
        _result("t1", "Exit code 1\nOUT", True),
        _line("assistant", [{"type": "text", "text": "ok"}]), *extra])


def _prep(root, tmp_path, rows, transcripts, ledger=None, **kw):
    return cc.prepare_folder(
        str(root), "2026-12-07", rows, transcripts,
        tmp_path / "grades.json", kw.pop("cards", {}), HOME, 5000.0,
        health=kw.pop("health", lambda cid: None), **kw)


def test_prepare_writes_run_files_and_input_at_0600(tmp_path, tree):
    path = _transcript(tmp_path, "a.jsonl")
    rows = [{"card_id": "c1", "title": "t1", "session_id": "s1",
             "recorded_at": 100.0, "procedure": {"kept": 2, "applicable": 3}},
            {"card_id": "c2", "title": "t2", "session_id": "s2",
             "recorded_at": 101.0, "procedure": None}]
    ok, detail, counts = _prep(tree, tmp_path, rows, lambda sid: path)
    assert ok and counts["sampled"] == 2 and counts["available"] == 2
    folder = tree / "scout" / "2026-12-07-maintenance-crew"
    assert (os.stat(folder).st_mode & 0o777) == 0o700
    for rel in ("input.json", "runs/1.md", "runs/2.md"):
        assert (os.stat(folder / rel).st_mode & 0o777) == 0o600
    doc = json.loads((folder / "input.json").read_text())
    assert [r["card_id"] for r in doc["runs"]] == ["c1", "c2"]
    assert doc["runs"][0]["procedure_score"] == 0.8
    assert doc["runs"][1]["procedure_score"] is None
    assert doc["nonce"] and doc["approval"]["line"]
    blob = "".join(p.read_text() for p in folder.rglob("*") if p.is_file())
    assert SECRET not in blob and "OUT" not in blob.replace("OUTPUT", "")


def test_prepare_with_no_rows_writes_nothing_in_scout(tmp_path, tree):
    ok, detail, counts = _prep(tree, tmp_path, [], lambda sid: "")
    assert not ok and maintenance.NO_RUNS_LINE in detail
    assert not (tree / "scout").exists()
    assert counts["available"] == 0


def test_a_run_whose_transcript_cannot_be_found_is_dropped_before_sampling(
        tmp_path, tree):
    path = _transcript(tmp_path, "a.jsonl")
    rows = [{"card_id": "c1", "title": "t", "session_id": "s1",
             "recorded_at": 1.0, "procedure": None},
            {"card_id": "c2", "title": "t", "session_id": "gone",
             "recorded_at": 2.0, "procedure": None}]
    ok, _detail, counts = _prep(
        tree, tmp_path, rows, lambda sid: path if sid == "s1" else "")
    assert ok and counts["available"] == 2 and counts["sampled"] == 1


def test_prepare_settles_and_ingests_before_it_writes_the_new_folder(
        tmp_path, tree):
    path = _transcript(tmp_path, "a.jsonl")
    yesterday = tree / "scout" / "2026-12-06-maintenance-crew"
    yesterday.mkdir(parents=True)
    (yesterday / "input.json").write_text(json.dumps(_input(day="2026-12-06")))
    (yesterday / "grades.json").write_text(json.dumps(_grades()))
    led = cc.empty_ledger()
    led["nights"] = _night("2026-12-06")
    led["filed"].append({"card_id": "k1", "day": "2026-12-06", "group": "",
                         "state": "open", "settled_at": 0})
    cc.save_ledger(tmp_path / "grades.json", led)
    rows = [{"card_id": "c9", "title": "t", "session_id": "s1",
             "recorded_at": 1.0, "procedure": None}]
    ok, _d, counts = _prep(tree, tmp_path, rows, lambda sid: path,
                           cards={"k1": None})
    saved = cc.load_ledger(tmp_path / "grades.json")
    assert ok and "c1" in saved["grades"]
    assert saved["filed"][0]["state"] == "gone"
    assert counts["settled"][0]["state"] == "gone"
    assert len(counts["ingested"]) == 1


def test_the_input_lists_open_crew_titles_and_the_before_after_lines(
        tmp_path, tree):
    path = _transcript(tmp_path, "a.jsonl")
    merged = 5000.0 - 86400
    led = cc.empty_ledger()
    led["filed"].append({"card_id": "k1", "day": "2026-12-04", "group": BRIEF,
                         "state": "merged", "settled_at": merged,
                         "merged_at": merged})
    led["grades"]["b"] = _graded("b", merged - 100, 0.2)
    led["grades"]["a"] = _graded("a", merged + 100, 1.0)
    cc.save_ledger(tmp_path / "grades.json", led)
    rows = [{"card_id": "c1", "title": "t", "session_id": "s1",
             "recorded_at": 1.0, "procedure": None}]
    ok, _d, _c = _prep(tree, tmp_path, rows, lambda sid: path,
                       open_titles=["Crew: Tighten the verifier brief"])
    doc = json.loads((tree / "scout" / "2026-12-07-maintenance-crew"
                      / "input.json").read_text())
    assert doc["open_crew_titles"] == ["Crew: Tighten the verifier brief"]
    row = doc["before_after"][0]
    assert row["group"] == BRIEF
    assert row["before_rate"] == 0.0 and row["after_rate"] == 1.0
    assert "0%" in row["line"] and "100%" in row["line"]


# ── the start path on the daemon ───────────────────────────────────────

WINDOW_AT = datetime(2026, 12, 6, 15).timestamp()


def _finish(daemon, env, title, *, sid, root=None, project="dark-army",
            at=WINDOW_AT, open_only=False, procedure=None):
    store = daemon._store
    card, _ = store.create({"title": title, "project": project,
                            "root": root or env["checkout"], "tool": "claude"})
    store.open_run(card["id"], at - 60, root or env["checkout"], "abc")
    if not open_only:
        store.close_run(card["id"], at - 60, sid, "closed", "r", "s", [], True,
                        procedure=procedure)
        store._conn.execute(
            "UPDATE card_runs SET recorded_at = ? WHERE card_id = ?",
            (at, card["id"]))
        store._conn.commit()
    return card["id"]


def _crew_on(daemon, monkeypatch, tmp_path):
    daemon.maintenance_chores = {"docs": True, "sweep": True, "crew": True}
    monkeypatch.setattr(paths, "CREW_GRADES_PATH", tmp_path / "crew-grades.json")
    path = _transcript(tmp_path, "run.jsonl")
    daemon._claude_transcript = lambda sid: path


@pytest.mark.asyncio
async def test_crew_on_with_two_finished_runs_spawns_once_with_the_crew_brief(
        env, monkeypatch):
    d = _daemon(env)
    try:
        _crew_on(d, monkeypatch, env["tmp"])
        _finish(d, env, "one", sid="s1",
                procedure={"rules": {"close_out": "missed"}})
        _finish(d, env, "two", sid="s2")
        ok, detail = await d.start_maintenance("crew")
        assert ok, detail
        assert len(env["opened"]) == 1
        argv = " ".join(env["opened"][0]["argv"])
        assert "nightly crew check" in argv
        folder = env["checkout"] + "/scout/2026-12-07-maintenance-crew"
        assert os.path.isfile(folder + "/runs/1.md")
        assert (os.stat(folder + "/input.json").st_mode & 0o777) == 0o600
        # The day was written before the spawn.
        assert [r["chore"] for r in env["opened"][0]["ledger"]["runs"]] == ["crew"]
    finally:
        d._store.close()


@pytest.mark.asyncio
async def test_a_night_with_no_finished_runs_spawns_nothing_and_says_so(
        env, monkeypatch):
    d = _daemon(env)
    try:
        _crew_on(d, monkeypatch, env["tmp"])
        ok, detail = await d.start_maintenance("crew")
        assert not ok and maintenance.NO_RUNS_LINE in detail
        assert env["opened"] == []
        assert not (Path(env["checkout"]) / "scout").exists()
        # A second tick the same night does not read the board again.
        ok, detail = await d.start_maintenance("crew")
        assert not ok and env["opened"] == []
        row = [r for r in d._maintenance_runs["runs"] if r["chore"] == "crew"]
        assert len(row) == 1 and maintenance.NO_RUNS_LINE in row[0]["line"]
    finally:
        d._store.close()


@pytest.mark.asyncio
async def test_other_projects_and_open_runs_are_not_sampled(env, monkeypatch):
    d = _daemon(env)
    try:
        _crew_on(d, monkeypatch, env["tmp"])
        _finish(d, env, "elsewhere", sid="s1", project="other")
        _finish(d, env, "still running", sid="s2", open_only=True)
        _finish(d, env, "too old", sid="s3", at=WINDOW_AT - 3 * 86400)
        ok, detail = await d.start_maintenance("crew")
        assert not ok and maintenance.NO_RUNS_LINE in detail
    finally:
        d._store.close()


@pytest.mark.asyncio
async def test_a_run_whose_root_is_a_card_worktree_is_sampled(env, monkeypatch):
    d = _daemon(env)
    try:
        _crew_on(d, monkeypatch, env["tmp"])
        _finish(d, env, "in a worktree", sid="s1",
                root=env["checkout"] + "/.worktrees/card-abcd1234")
        ok, detail = await d.start_maintenance("crew")
        assert ok, detail
    finally:
        d._store.close()


@pytest.mark.asyncio
async def test_a_preparation_that_raises_spawns_nothing_and_keeps_the_night(
        env, monkeypatch):
    d = _daemon(env)
    try:
        _crew_on(d, monkeypatch, env["tmp"])
        _finish(d, env, "one", sid="s1")

        def boom(*a, **k):
            raise RuntimeError("disk on fire")

        monkeypatch.setattr(cc, "prepare_folder", boom)
        ok, detail = await d.start_maintenance("crew")
        assert not ok and env["opened"] == []
        row = [r for r in d._maintenance_runs["runs"] if r["chore"] == "crew"]
        assert row and row[0]["state"] == "failed"
        assert "disk on fire" not in row[0]["line"]
    finally:
        d._store.close()


@pytest.mark.asyncio
async def test_a_crew_session_card_is_recorded_and_a_second_is_refused(
        env, monkeypatch):
    d = _daemon(env)
    try:
        _crew_on(d, monkeypatch, env["tmp"])
        await _card_session(
            d, env, stamp=origin.stamp("maintenance", "ab12cd34", "crew"))
        first = await _ask(d, title="Crew: Tighten the verifier brief")
        assert first["ok"] is True and first["column"] == "prep"
        led = cc.load_ledger(paths.CREW_GRADES_PATH)
        cards = d._store.cards()
        assert [(e["card_id"], e["state"]) for e in led["filed"]] == [
            (cards[0]["id"], "open")]
        assert led["filed"][0]["day"] == "2026-12-07"
        second = await _ask(d, title="Crew: Another")
        assert second == {"ok": False,
                          "detail": maintenance.MAINTENANCE_CARD_CAP_REFUSAL}
        assert len(cc.load_ledger(paths.CREW_GRADES_PATH)["filed"]) == 1
    finally:
        d._store.close()


@pytest.mark.asyncio
async def test_a_docs_card_does_not_touch_the_crew_ledger(env, monkeypatch):
    d = _daemon(env)
    try:
        monkeypatch.setattr(paths, "CREW_GRADES_PATH",
                            env["tmp"] / "crew-grades.json")
        await _card_session(
            d, env, stamp=origin.stamp("maintenance", "ab12cd34", "docs"))
        assert (await _ask(d))["ok"] is True
        assert not paths.CREW_GRADES_PATH.exists()
    finally:
        d._store.close()


# ── the chore itself ───────────────────────────────────────────────────


def test_crew_is_off_by_default_while_the_others_stay_on():
    assert maintenance.prefs(True, 3, {})["chores"] == {
        "docs": True, "sweep": True, "crew": False, "full_tests": False}
    assert maintenance.chore_by_id("crew").default_on is False
    assert maintenance.chore_by_id("crew").prepares_input is True
    assert maintenance.chore_by_id("docs").default_on is True


def test_the_crew_brief_names_the_rubrics_and_the_ending(tmp_path):
    chore = maintenance.chore_by_id("crew")
    assert maintenance._ENDING_RULES in chore.brief
    assert maintenance._CARD_RULES in chore.brief
    for name in cc.RUBRICS:
        assert f".claude/rubrics/{name}.md" in chore.brief
    assert "Crew:" in chore.brief and "data" in chore.brief
    assert not chore.opening_prompt.startswith("-")
    tools = chore.allowed_tools("/x")
    assert not any(t.startswith("Bash(") and "pytest" in t for t in tools)


# ── the security repair: the folder is never the authority ─────────────


def test_a_forged_input_json_cannot_put_anything_in_the_ledger(tree):
    """RULE 1 => this test: the run can rewrite input.json, so ingestion
    trusts the daemon's own record of the night."""
    led = cc.empty_ledger()
    led["nights"] = _night(loaded=[{"kind": "brief", "name": "bc-verifier",
                                    "version": "abc123"}])
    forged = _folder()
    forged["input"]["runs"][0].update(
        at=1e12, loaded=[{"kind": "x", "name": "free text!", "extra": 1}])
    led, counts = cc.ingest(led, [forged], str(tree))
    entry = led["grades"]["c1"]
    assert entry["at"] == 100.0
    assert entry["loaded"] == [{"kind": "brief", "name": "bc-verifier",
                                "version": "abc123"}]


def test_prepare_records_the_nights_authoritative_runs_in_the_ledger(
        tmp_path, tree):
    path = _transcript(tmp_path, "a.jsonl")
    rows = [{"card_id": "c1", "title": "t", "session_id": "s1",
             "recorded_at": 100.0, "procedure": {"kept": 2, "applicable": 3}}]
    _prep(tree, tmp_path, rows, lambda sid: path)
    night = cc.load_ledger(tmp_path / "grades.json")["nights"]["2026-12-07"]
    doc = json.loads((tree / "scout" / "2026-12-07-maintenance-crew"
                      / "input.json").read_text())
    assert night["nonce"] == doc["nonce"]
    assert night["runs"][0]["card_id"] == "c1"
    assert night["runs"][0]["at"] == 100.0
    assert night["runs"][0]["procedure_score"] == 0.8


def test_loaded_items_are_cleaned_to_kind_name_and_hex_version():
    out = cc.clean_loaded([
        {"kind": "skill", "name": "scout", "version": "0123abcd", "x": "y"},
        {"kind": "brief", "name": "bc-verifier", "version": ""},
        {"kind": "other", "name": "a", "version": ""},
        {"kind": "skill", "name": "has space", "version": ""},
        {"kind": "skill", "name": "ok", "version": "NOTHEX!"},
        "junk", None])
    assert out == [{"kind": "skill", "name": "scout", "version": "0123abcd"},
                   {"kind": "brief", "name": "bc-verifier", "version": ""}]


def test_the_ledger_stays_bounded_in_nights():
    led = cc.empty_ledger()
    for i in range(cc.NIGHTS_MAX + 10):
        led["nights"][f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}"] = {
            "nonce": "n", "runs": []}
    assert len(cc.normalise_ledger(led)["nights"]) == cc.NIGHTS_MAX


@pytest.mark.parametrize("bad", [
    {"nonce": "abc", "grades": {"c1": {"scores": {}, "blame": 5}},
     "filed_group": 7},
    {"nonce": "abc", "grades": [1, 2]},
    {"nonce": "abc", "grades": {"c1": {"scores": "x", "blame": [1, {}]}}},
])
def test_odd_grades_shapes_are_dropped_not_raised(tree, bad):
    """RULE 2 => this test."""
    led = cc.empty_ledger()
    led["nights"] = _night()
    led, counts = cc.ingest(led, [{"day": "2026-12-07", "input": None,
                                   "grades": bad}], str(tree))
    assert led["ingested"] == ["2026-12-07"]
    assert counts[0]["dropped"] >= 1


def test_a_night_record_with_odd_shapes_is_normalised_not_raised(tree):
    led = cc.normalise_ledger({"nights": {"2026-12-07": {
        "nonce": "abc", "runs": [5, {"card_id": "c1", "procedure_score": "x",
                                     "at": "nan", "loaded": 3}]}}})
    run = led["nights"]["2026-12-07"]["runs"][0]
    assert run["procedure_score"] is None and run["loaded"] == []
    led, counts = cc.ingest(led, [_folder()], str(tree))
    assert led["ingested"] == ["2026-12-07"]


def test_a_folder_that_raises_is_marked_ingested_and_the_next_still_runs(
        tree, monkeypatch):
    led = cc.empty_ledger()
    led["nights"] = {**_night("2026-12-06"), **_night("2026-12-07")}
    real = cc._ingest_one

    def flaky(ledger, day, night, grades, root):
        if day == "2026-12-06":
            raise TypeError("boom")
        return real(ledger, day, night, grades, root)

    monkeypatch.setattr(cc, "_ingest_one", flaky)
    led, counts = cc.ingest(led, [_folder("2026-12-06"), _folder()],
                            str(tree))
    assert led["ingested"] == ["2026-12-06", "2026-12-07"]
    assert counts[0]["dropped"] == 1 and counts[1]["runs"] == 1


def test_a_secret_at_the_clip_boundary_is_still_redacted(tmp_path, project):
    """RULE 3 => this test: the whole string is redacted before clipping."""
    text = "x" * (cc.COMMAND_CHARS * 2 - 10) + SECRET
    out = cc._safe(text, cc.COMMAND_CHARS, str(project), HOME)
    assert "sk-ant" not in out and SECRET[:20] not in out
    long_text = "y" * (cc.USER_TURN_CHARS * 2 - 5) + SECRET
    assert "sk-ant" not in cc._safe(long_text, cc.USER_TURN_CHARS,
                                    str(project), HOME)


def test_a_private_write_refuses_a_symlink_and_sets_the_mode_on_the_fd(
        tmp_path):
    """RULE 4 => this test."""
    target = tmp_path / "victim.txt"
    target.write_text("keep")
    link = tmp_path / "input.json"
    link.symlink_to(target)
    with pytest.raises(OSError):
        cc._write_private(link, "overwritten")
    assert target.read_text() == "keep"
    plain = tmp_path / "plain.md"
    cc._write_private(plain, "x")
    assert (os.stat(plain).st_mode & 0o777) == 0o600


# ── the branch review's repairs ────────────────────────────────────────


@pytest.mark.parametrize("text,extra", [
    ("<bash-stdout>OUTPUT_TEXT_MARKER</bash-stdout>", {}),
    ("<local-command-stdout>OUTPUT_TEXT_MARKER</local-command-stdout>", {}),
    ("<task-notification><result>OUTPUT_TEXT_MARKER</result>"
     "</task-notification>", {}),
    ("Summary so far: OUTPUT_TEXT_MARKER", {"isCompactSummary": True}),
])
def test_output_the_harness_wrote_as_a_user_row_is_not_a_user_turn(
        tmp_path, project, text, extra):
    path = _write(tmp_path / "t.jsonl", [
        _line("user", "/buildidea implement the plan"),
        _line("user", text, **extra),
        _line("user", [{"type": "text", "text": text}], **extra)])
    out = _condense(path, project)
    assert out["user_turns"] == ["/buildidea implement the plan"]
    assert "OUTPUT_TEXT_MARKER" not in json.dumps(out)


def test_a_command_is_redacted_whole_before_it_is_clipped(tmp_path, project):
    """A clip or a whitespace collapse ahead of the redaction hides a cut
    token or an assignment line from its pattern."""
    # Redaction shrinks the paths, which pulls a token cut at the trail's
    # 400-character clip back inside the run file's 200.
    head = "cat " + f"{HOME}/{'d' * 170} " * 2
    cut = head + "z" * (390 - len(head)) + " " + SECRET
    heredoc = "cat > .env <<EOF\nDATABASE_DSN=hunter2hunter2\nEOF"
    path = _write(tmp_path / "t.jsonl", [
        _line("user", "go"),
        _call("t1", "Bash", {"command": cut}),
        _call("t2", "Bash", {"command": heredoc}),
        _call("t3", "Bash", {"command": ["not", "text"]})])
    out = _condense(path, project)
    blob = json.dumps(out)
    assert "sk-ant" not in blob and "hunter2" not in blob
    assert out["trail"][1]["command"].startswith("cat > .env")


def test_a_card_merged_days_after_it_closed_is_dated_by_the_merge():
    """Done comes first, the merge later: dating the edit by Done counts the
    unedited days between as "after"."""
    led = cc.record_filed(cc.empty_ledger(), "m", "2026-12-01")
    now = datetime(2026, 12, 8, 3).timestamp()
    led, _ = cc.settle_filed(led, {"m": {
        "merge_state": "merged", "done_at": now - 4 * 86400,
        "updated_at": now - 3600}}, now)
    assert led["filed"][0]["merged_at"] == now - 3600


@pytest.mark.parametrize("bad", [5, {"a": 1}])
def test_a_ledger_whose_lists_are_not_lists_reads_as_empty_lists(bad):
    led = cc.normalise_ledger({"filed": bad, "ingested": bad})
    assert led["filed"] == [] and led["ingested"] == []
