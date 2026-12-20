"""A card run marks its plan implemented at the main checkout, once.

On 16 Dec 2026 the implement run for the skill-lint card, working in
`.worktrees/card-aea341bf`, skipped a "Status line, by the implement run" row
in its plan to avoid touching main from a worktree. Nothing told it the edit
was allowed: `plans/` is git-ignored crew output that is never committed. The
rule is written, not enforced, so this holds every copy of it in place: the
implement modes and batch rules say it, the templates and planner briefs stop
listing the plan as a file to change, and the stale "stage the plan" sentence
stays gone.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PACK = "host/dark_army_menubar/agent_pack/template/.claude"

IMPLEMENT_MODES = (
    ".claude/skills/buildidea/references/implement.md",
    f"{PACK}/skills/buildidea/references/implement.md",
)
BATCH_RULES = (
    (".claude/skills/buildidea/references/implement-batch.md", None),
    (f"{PACK}/skills/buildidea/references/implement.md", "## Batch"),
)
TEMPLATES = (
    ".claude/skills/buildidea/templates/plan.md",
    ".agents/skills/buildidea/templates/plan.md",
    f"{PACK}/skills/buildidea/templates/plan.md",
)
PLANNER_BRIEFS = (
    ".claude/agents/bc-planner.md",
    f"{PACK}/agents/{{{{P}}}}-planner.md",
)


def _read(rel: str) -> str:
    return re.sub(r"\s+", " ", (ROOT / rel).read_text(encoding="utf-8"))


def _section(text: str, heading: str) -> str:
    start = text.index(heading)
    end = text.find(" ## ", start + len(heading))
    return text[start:] if end < 0 else text[start:end]


@pytest.mark.parametrize("rel", IMPLEMENT_MODES)
def test_implement_sets_the_status_line_at_the_handoff(rel):
    text = _read(rel)
    phase = _section(text, "## Phase 7: handoff")
    rule = "**The plan's Status line is the handoff's, at the main checkout.**"
    assert phase.count(rule) == 1 and text.count(rule) == 1
    at = phase.index(rule)
    assert phase.index("**A card that closes to Done commits its work") < at
    assert at < phase.index("**The very last act is the close-out**")
    assert "`implemented`" in phase and "`plan_path`" in phase
    assert "plus the plan and the check file" not in text


@pytest.mark.parametrize("rel,heading", BATCH_RULES)
def test_batch_flips_each_plan_after_its_commit(rel, heading):
    text = _read(rel)
    if heading:
        text = _section(text, heading)
    flip = text.index("set its plan's Status line to")
    assert text.index("commit that card's work") < flip


@pytest.mark.parametrize("rel", TEMPLATES)
def test_templates_never_list_the_plan_as_a_row(rel):
    assert "The plan itself is never a row" in _section(_read(rel), "## Files to change")


@pytest.mark.parametrize("rel", PLANNER_BRIEFS)
def test_planner_briefs_say_the_plan_is_not_a_file_to_change(rel):
    assert "**The plan is not a file to change.**" in _read(rel)


def test_card_worktrees_records_the_one_exception():
    assert "the plan is the one file outside its card folder a run writes" in _read(
        "docs/card-worktrees.md"
    )
