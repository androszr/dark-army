"""The goal and autopilot skills: the sentences each must carry, the marker
shared with `goals.pilot_prompt`, the port variable, and checkout-to-pack
parity modulo a named list of substitutions. `test_shunt_skill.py`'s shape."""

from __future__ import annotations

import re
from pathlib import Path

from dark_army_daemon import goals
from dark_army_menubar import pack_render

ROOT = Path(__file__).resolve().parents[2]
PACK = ROOT / "host/dark_army_menubar/agent_pack/template/.claude/skills"
GOAL = {"checkout": ROOT / ".claude/skills/goal/SKILL.md", "pack": PACK / "goal/SKILL.md"}
AUTO = {
    "checkout": ROOT / ".claude/skills/autopilot/SKILL.md",
    "pack": PACK / "autopilot/SKILL.md",
}

# Why each pair differs on purpose; a deliberate new difference adds a pair.
GOAL_SUBSTITUTIONS = [
    # The pack's projects have no Done column wording of their own.
    ("wait in Done", "wait on the Worktrees screen"),
]
AUTO_SUBSTITUTIONS = [
    # The pack names its planner by the project's prefix.
    ("bc-planner", "{{P}}-planner"),
    # The pack's project root document is docs/context.md, not CLAUDE.md.
    ("the absolute `CLAUDE.md` of the project", "the absolute `docs/context.md` of the project"),
]


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _flat(path: Path) -> str:
    return re.sub(r"\s+", " ", _text(path))


def test_goal_copies_handle_a_goal_card_with_no_charter():
    for path in GOAL.values():
        text = _text(path)
        flat = _flat(path).lower()
        assert "## 0. Started from an existing goal card" in text
        assert "has no charter yet" in text
        assert "dark_army_attach_plan" in text
        assert "never file a second goal card" in flat
        assert "only for a goal no card exists for yet" in flat


def test_the_no_charter_marker_matches_the_daemons_prompt():
    prompt = goals.pilot_prompt({"summary": "x", "title": "x"})
    assert "has no charter yet" in prompt
    assert "dark_army_attach_plan" in prompt


def test_autopilot_copies_carry_the_planner_packet_and_preflight():
    for path in AUTO.values():
        text = _text(path)
        for needle in (
            "plan_path", "template_path", "context_path", "mode", "objective",
            ".claude/skills/buildidea/templates/plan.md", "preflight.sh",
            "PREFLIGHT-CHECKLIST.md", "progress.md", "- **Goal:**", "iterate",
        ):
            assert needle in text, f"{path}: {needle}"


def test_autopilot_names_its_planner_and_context_document():
    checkout, pack = _text(AUTO["checkout"]), _text(AUTO["pack"])
    assert ".claude/agents/bc-planner.md" in checkout
    assert "the absolute `CLAUDE.md`" in checkout
    assert "{{P}}-planner" in pack
    assert "the absolute `docs/context.md`" in pack


def test_no_copy_hard_codes_the_port_and_each_reads_the_variable():
    for path in (*GOAL.values(), *AUTO.values()):
        text = _text(path)
        assert "127.0.0.1:19874" not in text, path
        assert "${BOB_COMPANION_API_PORT:-19874}" in text, path


def test_the_never_rules_survive():
    for path in AUTO.values():
        flat = _flat(path)
        assert "never start, merge, push, tag or release" in flat
        assert "Never answer a permission prompt" in flat
        assert "Never file a plan the preflight BLOCKs" in flat
    for path in GOAL.values():
        assert "autopilot never merges" in _flat(path)


def _apply(text: str, pairs) -> str:
    for checkout_form, pack_form in pairs:
        text = text.replace(checkout_form, pack_form)
    return text


def test_checkout_and_pack_copies_are_equal_modulo_substitutions():
    assert _apply(_text(GOAL["checkout"]), GOAL_SUBSTITUTIONS) == _text(GOAL["pack"])
    assert _apply(_text(AUTO["checkout"]), AUTO_SUBSTITUTIONS) == _text(AUTO["pack"])


def test_the_rendered_pack_carries_the_port_aware_autopilot():
    mapping = pack_render.render("web", "xx", "sample-app")
    data = mapping[".agents/skills/autopilot/SKILL.md"].decode("utf-8")
    assert "${BOB_COMPANION_API_PORT:-19874}" in data
    assert "{{P}}" not in data
    assert "xx-planner" in data
