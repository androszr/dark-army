"""The planner tries each acceptance check once and records both readings.

A plan that promises a check nobody ran sends a good build back for a repair
round. Both planner briefs ask for one run of every command and for what it
prints today and what it must print afterwards; the three blank plan forms show
that shape; and both checklists accept it.
"""
from __future__ import annotations

import importlib.util
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PACK = ROOT / "host/dark_army_menubar/agent_pack/template"
BRIEFS = {
    "dark-army": ROOT / ".claude/agents/bc-planner.md",
    "pack": PACK / ".claude/agents/{{P}}-planner.md",
}
TEMPLATES = {
    "claude": ROOT / ".claude/skills/buildidea/templates/plan.md",
    "codex": ROOT / ".agents/skills/buildidea/templates/plan.md",
    "pack": PACK / ".claude/skills/buildidea/templates/plan.md",
}
CHECKLISTS = {
    "dark-army": ROOT / ".claude/skills/buildidea",
    "pack": PACK / ".claude/skills/buildidea",
}
PREFLIGHT = PACK / ".claude/skills/buildidea/preflight.sh"

RULE_OPENING = "**Run every command once before you return the plan**"
FORM = "`` `<command>` — now: <what it prints today>; after: <what it must print> ``"
RANKS = (
    "1. A test of what the code does: a command in backticks and its result",
    "2. A file-exists assertion",
    "3. A `grep` count: the last resort, only when no test can show it",
    "4. `MANUAL:` prefix — only what no machine can see, shaped by the rules below",
)


def _folded(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def _section(text: str, heading: str) -> str:
    return text.split(f"\n{heading}\n", 1)[1].split("\n## ", 1)[0]


def _criteria(brief: str) -> str:
    text = BRIEFS[brief].read_text(encoding="utf-8")
    return _section(text, "## Acceptance criteria")


def _rule(brief: str) -> str:
    section = _criteria(brief)
    assert RULE_OPENING in section
    start = section.index(RULE_OPENING)
    return section[start:section.index('"Looks right"', start)]


@pytest.mark.parametrize("brief", sorted(BRIEFS))
def test_the_brief_asks_for_one_run_and_both_readings(brief):
    rule = _folded(_rule(brief))
    assert RULE_OPENING in rule
    assert FORM in rule
    assert "`now: not there yet`" in rule
    assert "`now: not run (<why>)`" in rule


@pytest.mark.parametrize("brief", sorted(BRIEFS))
def test_a_text_count_ranks_after_every_other_machine_check(brief):
    ranked = [line for line in _criteria(brief).splitlines()
              if re.match(r"^\d\. ", line)]
    assert tuple(ranked) == RANKS


def test_both_briefs_state_the_rule_in_the_same_words():
    assert _rule("dark-army") == _rule("pack")


def test_the_brief_names_the_inventory_checks_real_pass_line():
    brief = _folded(BRIEFS["dark-army"].read_text(encoding="utf-8"))
    assert "--check` empty" not in brief
    assert ("It always prints a report; it passes on exit 0 and a last line "
            "`inventory --check: ok`.") in brief


def _form(name: str) -> tuple[str, list[str]]:
    section = _section(TEMPLATES[name].read_text(encoding="utf-8"),
                       "## Acceptance criteria")
    start = section.index("**The planner ran each command once before filing.**")
    paragraph = section[start:section.index("\n\n", start)]
    examples = [line for line in section.splitlines()
                if line.startswith("- [ ]") and "MANUAL:" not in line]
    return paragraph, examples


def test_the_three_templates_carry_the_same_rule_and_example_lines():
    forms = {name: _form(name) for name in TEMPLATES}
    paragraphs = {paragraph for paragraph, _ in forms.values()}
    assert len(paragraphs) == 1
    assert "the verifier judges `after` alone" in _folded(paragraphs.pop())
    placeholders = {tuple(examples[1:]) for _, examples in forms.values()}
    assert placeholders == {(
        "- [ ] <`command`> — now: <what it prints today>; after: <what it must print>",
        "- [ ] <`grep -c ...`, only when no test can show it> — now: <count>; "
        "after: <count>",
    )}
    for _, examples in forms.values():
        assert len(examples) == 3
        assert examples[0].endswith("— now: not run (whole suite); after: exits 0")


def _findings(tmp_path: Path, checklist: str, criterion: str) -> str:
    plan = tmp_path / "plan.md"
    plan.write_text(f"# Plan\n\n## Acceptance criteria\n\n{criterion}\n\n"
                    "## Out of scope\n", encoding="utf-8")
    # The script reads only the lists beside itself, so it is copied there.
    folder = tmp_path / "checklist"
    folder.mkdir(exist_ok=True)
    for name in CHECKLISTS[checklist].glob("PREFLIGHT-*.md"):
        shutil.copy(name, folder)
    script = shutil.copy(PREFLIGHT, folder)
    done = subprocess.run(
        ["bash", script, str(plan)],
        cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert "PREFLIGHT:" in done.stdout, done.stdout + done.stderr
    assert not done.stdout.rstrip().endswith("(0 checks)"), done.stdout
    return done.stdout


@pytest.mark.slow
@pytest.mark.parametrize("reading", [
    "exits 0, 12 passed", "not there yet", "not run (whole suite)"])
@pytest.mark.parametrize("checklist", sorted(CHECKLISTS))
def test_the_two_readings_draw_no_finding_on_the_criteria(
        tmp_path, checklist, reading):
    command = "`cd host && .venv/bin/pytest -q tests/test_one.py`"
    plain = _findings(tmp_path, checklist, f"- [ ] {command} exits 0")
    tried = _findings(tmp_path, checklist,
                      f"- [ ] {command} — now: {reading}; after: exits 0")
    assert tried == plain


def test_the_eval_tools_plan_reader_accepts_the_two_readings():
    spec = importlib.util.spec_from_file_location(
        "ship_brief_eval_for_readings", ROOT / "tools/ship_brief_eval.py")
    tool = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = tool
    try:
        spec.loader.exec_module(tool)
        plan = ("## Acceptance criteria\n\n"
                "- [ ] `true` — now: exits 0; after: exits 0\n"
                "- [ ] `pytest -q tests/test_one.py` — now: not there yet; "
                "after: exits 0\n"
                "- [ ] `pytest -q` — now: not run (whole suite); after: exits 0\n")
        problems = tool.plan_problems(plan, [])
    finally:
        sys.modules.pop(spec.name, None)
    assert [p for p in problems if "criteri" in p] == []
