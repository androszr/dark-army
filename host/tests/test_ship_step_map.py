"""The build pipeline's step map (`.claude/skills/buildidea/step-map.json`) and
its helper (`step_map.py`): the drift test between the prose and the map, the
legal-walk checker over a recorded path, and the advisory `next`."""

from __future__ import annotations

import ast
import importlib.util
import json
import re
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SKILL = REPO / ".claude/skills/buildidea"
SCRIPT = SKILL / "step_map.py"
MAP = SKILL / "step-map.json"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "ship_step_map"

_spec = importlib.util.spec_from_file_location("ship_step_map", SCRIPT)
step_map = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(step_map)

LEGAL = sorted(p.name for p in FIXTURES.glob("legal-*.json"))
ILLEGAL = {
    "illegal-third-verify-repair.json": "surface",
    "illegal-gathered-third-verify-repair.json": "surface",
    "illegal-fourth-audit-repair.json": "unstated",
    "illegal-skipped-verify.json": "skipped",
    "illegal-audit-before-verify.json": "cannot",
    "illegal-round-gap.json": "round",
    "illegal-unknown-step.json": "unknown step",
    "illegal-repair-after-pass.json": "block",
    "illegal-repair-after-full-run.json": "block",
}
SIX = {"preflight", "verify", "audit", "integration", "security", "repair"}


def _run(*argv):
    lines = []
    code = step_map.main(list(argv), out=lines.append)
    return code, lines


def _tree(tmp_path):
    root = tmp_path / "repo"
    shutil.copytree(SKILL, root / ".claude/skills/buildidea",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(REPO / ".agents/skills/buildidea",
                    root / ".agents/skills/buildidea")
    return root


def _drift(root):
    return _run("drift", "--root", str(root))


def _entries(name):
    return json.loads((FIXTURES / name).read_text())["steps"]


def _path(tmp_path, entries, name="path.json"):
    p = tmp_path / name
    p.write_text(json.dumps({"steps": entries}))
    return str(p)


def test_the_map_validates():
    assert _run("validate") == (0, ["ok"])


def test_validate_reports_each_broken_shape(tmp_path):
    broken = {
        "v": 1,
        "kinds": ["script", "judgment", "review", "person"],
        "verdicts": ["pass", "warn", "block", "skipped"],
        "native_verdicts": {},
        "modes": {"m": {"start": "a", "steps": [
            {"id": "a", "kind": "script",
             "outcomes": {"go": {"next": "zzz", "cite": "x"},
                          "x": {"next": "b", "cite": "x"}}},
            {"id": "b", "kind": "wizard",
             "outcomes": {"c": {"next": "c", "cite": "x"},
                          "d": {"next": "d", "cite": "x"}}},
            {"id": "preflight", "kind": "review", "recorded": True,
             "outcomes": {"fine": {"next": "end", "cite": "x"}}},
            {"id": "mystery", "kind": "review", "recorded": True,
             "outcomes": {"pass": {"next": "end", "cite": "x"}}},
            {"id": "lonely", "kind": "script",
             "outcomes": {"x": {"next": "end", "cite": "x"}}},
        ]}},
    }
    p = tmp_path / "broken.json"
    p.write_text(json.dumps(broken))
    code, lines = _run("validate", "--map", str(p))
    assert code == 1
    text = "\n".join(lines)
    for needle in ("zzz", "wizard", "fine", "mystery", "unreachable"):
        assert needle in text, text


def test_recorded_ids_are_the_siblings():
    m = json.loads(MAP.read_text())
    recorded = {s["id"] for mode in m["modes"].values()
                for s in mode["steps"] if s.get("recorded")}
    assert recorded == SIX
    assert m["verdicts"] == ["pass", "warn", "block", "skipped"]
    assert sorted(m["modes"]) == ["implement", "implement-batch", "plan", "plan-batch"]


def test_every_step_has_a_kind_and_every_kind_is_used():
    m = json.loads(MAP.read_text())
    kinds = {s["kind"] for mode in m["modes"].values() for s in mode["steps"]}
    assert kinds == set(m["kinds"]) == {"script", "judgment", "review", "person"}


def test_prose_and_map_agree():
    """Success criterion: every branch in plan.md / implement.md is in the map
    and the reverse."""
    assert _drift(REPO) == (0, ["ok"])


def test_a_new_arrow_branch_in_the_prose_fails_drift(tmp_path):
    root = _tree(tmp_path)
    ref = root / ".claude/skills/buildidea/references/implement.md"
    before = ref.read_text()
    ref.write_text(before + "\n- `MAYBE` → do something new.\n")
    code, lines = _drift(root)
    assert code == 1
    assert len(lines) == 1 and lines[0].startswith("DRIFT: ")
    assert "implement.md" in lines[0] and "MAYBE" in lines[0]
    assert f":{before.count(chr(10)) + 2}:" in lines[0]


def test_a_map_branch_missing_from_the_prose_fails_drift(tmp_path):
    root = _tree(tmp_path)
    ref = root / ".claude/skills/buildidea/references/implement.md"
    text = ref.read_text()
    changed = re.sub(r"\*\*Max 2\s+verify cycles\*\*", "Max 2 verify cycles", text)
    assert changed != text
    ref.write_text(changed)
    code, lines = _drift(root)
    assert code == 1
    assert len(lines) == 1 and "Max 2 verify cycles" in lines[0]
    assert lines[0].startswith("DRIFT: ")


def test_a_new_phase_heading_fails_drift(tmp_path):
    root = _tree(tmp_path)
    ref = root / ".claude/skills/buildidea/references/implement.md"
    ref.write_text(ref.read_text() + "\n### Phase 6.95: something\n")
    code, lines = _drift(root)
    assert code == 1
    assert len(lines) == 1 and "implement.md" in lines[0] and "Phase 6.95" in lines[0]


def test_flow_lines_drift_between_the_map_and_both_adapters(tmp_path):
    m = json.loads(MAP.read_text())
    assert m["modes"]["plan"]["flow"] == [
        "interview", "plan", "deterministic preflight", "file the card", "close out"]
    assert m["modes"]["implement"]["flow"] == [
        "implement", "blind verify", "bug scan", "conditional integration review",
        "conditional security review", "last check", "handoff"]
    root = _tree(tmp_path)
    adapter = root / ".agents/skills/buildidea/SKILL.md"
    adapter.write_text(adapter.read_text() + (
        "\nFlow, implement mode: **implement → blind verify → bug scan → "
        "conditional domain review → handoff**.\n"))
    code, lines = _drift(root)
    assert code == 1
    assert any(".agents/skills/buildidea/SKILL.md" in ln for ln in lines)
    skill = root / ".claude/skills/buildidea/SKILL.md"
    skill.write_text(skill.read_text().replace("→ file the card →", "→ file it →"))
    code, lines = _drift(root)
    assert any(".claude/skills/buildidea/SKILL.md" in ln for ln in lines)


def test_fenced_headings_are_ignored_by_drift():
    text = (SKILL / "references/implement.md").read_text()
    assert re.search(r"^## Work done", text, re.M)  # inside a fence today
    assert _drift(REPO) == (0, ["ok"])


@pytest.mark.parametrize("name", LEGAL)
def test_every_legal_fixture_is_legal(name):
    """Success criterion: a recorded path is a legal walk of the map."""
    code, lines = _run("check", "--path", str(FIXTURES / name))
    assert code == 0, lines
    assert "LEGAL" in lines


def test_there_are_legal_fixtures_for_every_shape():
    assert len(LEGAL) >= 9
    assert set(ILLEGAL) == {p.name for p in FIXTURES.glob("illegal-*.json")}


@pytest.mark.parametrize("name,reason", sorted(ILLEGAL.items()))
def test_every_illegal_fixture_is_refused_with_its_reason(name, reason):
    code, lines = _run("check", "--path", str(FIXTURES / name))
    assert code == 1, lines
    illegal = [ln for ln in lines if ln.startswith("ILLEGAL: entry")]
    assert len(illegal) == 1 and reason in illegal[0], lines


def test_inferred_person_steps_are_reported():
    _, lines = _run("check", "--path", str(FIXTURES / "legal-preflight-three-blocks.json"))
    assert "inferred: preflight_override" in lines
    _, lines = _run("check", "--path", str(FIXTURES / "legal-six-repairs.json"))
    assert any(ln.startswith("inferred: budget_question") for ln in lines)


def test_jsonl_and_bare_list_inputs_read_the_same(tmp_path):
    entries = _entries("legal-two-verify-repairs.json")
    wrapped = _path(tmp_path, entries, "a.json")
    bare = tmp_path / "b.json"
    bare.write_text(json.dumps(entries))
    jsonl = tmp_path / "c.jsonl"
    jsonl.write_text("\n".join(json.dumps(e) for e in entries) + "\n")
    results = [_run("check", "--path", str(p)) for p in (wrapped, bare, jsonl)]
    assert results[0] == results[1] == results[2]
    assert results[0][0] == 0


def test_unreadable_path_exits_2(tmp_path):
    assert _run("check", "--path", str(tmp_path / "nope.json"))[0] == 2
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert _run("check", "--path", str(bad))[0] == 2
    assert _run("next", "--mode", "implement", "--path", str(bad))[0] == 2


def test_next_from_empty_path_is_the_modes_start():
    code, lines = _run("next", "--mode", "implement")
    assert code == 0 and lines[0].startswith("NEXT: phase0 (script)")
    code, lines = _run("next", "--mode", "plan")
    assert code == 0 and lines[0].startswith("NEXT: phase0 (script)")


def test_next_after_verify_pass_is_the_lane(tmp_path):
    p = _path(tmp_path, [{"step": "verify", "verdict": "pass"}])
    code, lines = _run("next", "--mode", "implement", "--path", p)
    assert code == 0 and any(ln.startswith("NEXT: lane (script)") for ln in lines)


def test_next_after_a_panel_member_lists_the_rest(tmp_path):
    p = _path(tmp_path, [{"step": "verify", "verdict": "pass"},
                         {"step": "audit", "verdict": "pass"}])
    code, lines = _run("next", "--mode", "implement", "--path", p)
    text = "\n".join(lines)
    assert code == 0 and "NEXT: integration" in text and "NEXT: security" in text
    assert "NEXT: audit" not in text


def test_next_after_the_fast_lane_names_the_full_run():
    code, lines = _run("next", "--mode", "implement", "--path",
                       str(FIXTURES / "legal-fast-lane.json"))
    assert code == 0 and any(ln.startswith("NEXT: full_run") for ln in lines), lines


def test_the_full_run_is_reached_from_the_fast_lane_and_from_the_panel():
    m = json.loads(MAP.read_text())
    steps = step_map.expand(m, "implement")["steps"]
    assert steps["lane"]["outcomes"]["fast"]["next"] == "full_run"
    assert steps["panel"]["outcomes"]["done"]["next"] == "full_run"
    assert steps["full_run"]["outcomes"]["green"]["next"] == "handoff"
    assert steps["full_run"]["outcomes"]["red"]["next"] == "verify"
    assert not steps["full_run"].get("recorded")


def test_next_after_a_verify_block_names_the_repair(tmp_path):
    p = _path(tmp_path, [{"step": "verify", "verdict": "block"}])
    code, lines = _run("next", "--mode", "implement", "--path", p)
    assert code == 0 and any(ln.startswith("NEXT: repair") for ln in lines)


def test_next_after_the_third_audit_round_is_unstated(tmp_path):
    entries = []
    for n in (1, 2, 3):
        entries += [{"step": "verify", "verdict": "pass"},
                    {"step": "audit", "verdict": "block"},
                    {"step": "repair", "round": n}]
    entries += [{"step": "verify", "verdict": "pass"},
                {"step": "audit", "verdict": "block"}]
    code, lines = _run("next", "--mode", "implement", "--path", _path(tmp_path, entries))
    assert code == 0
    assert any(ln.startswith("NEXT: unstated") and "ask the person" in ln for ln in lines)


def test_next_at_the_end_of_the_route_is_done(tmp_path):
    code, lines = _run("next", "--mode", "plan", "--path",
                       str(FIXTURES / "legal-plan-clean.json"))
    assert code == 0 and any(ln.startswith("NEXT: attach") for ln in lines)


def test_step_map_parses_as_python_39_and_imports_stdlib_only():
    tree = ast.parse(SCRIPT.read_text(), feature_version=(3, 9))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    assert names <= set(sys.stdlib_module_names), names
    assert not any(n.startswith("dark_army") for n in names)
