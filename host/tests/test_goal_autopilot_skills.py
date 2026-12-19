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


def test_autopilot_copies_carry_the_pilot_lessons_rule():
    for path in AUTO.values():
        flat = _flat(path)
        for needle in ("dark_army_pilot_lessons_read",
                       "dark_army_pilot_lessons_write", "Lessons applied:",
                       "knowledge notes", "8,000 characters"):
            assert needle in flat, f"{path}: {needle}"
        assert flat.index("dark_army_pilot_lessons_write") < flat.index(
            "Call `dark_army_close_card`")


def test_the_never_rules_survive():
    for path in AUTO.values():
        flat = _flat(path)
        assert "never start, merge, push, tag or release" in flat
        assert "Never answer a permission prompt" in flat
        assert "Never file a plan the preflight BLOCKs" in flat
    for path in GOAL.values():
        assert "autopilot never pushes" in _flat(path)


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


# --- the pilot's board read (goal_board.py) -------------------------------

import importlib.util as _ilu


def _goal_board(where: str):
    path = (ROOT / ".claude/skills/autopilot/goal_board.py" if where == "checkout"
            else PACK / "autopilot/goal_board.py")
    spec = _ilu.spec_from_file_location(f"goal_board_{where}", path)
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_goal_board_copies_are_identical():
    assert ((ROOT / ".claude/skills/autopilot/goal_board.py").read_bytes()
            == (PACK / "autopilot/goal_board.py").read_bytes())


def test_autopilot_reads_the_live_board_not_the_done_archive():
    for path in AUTO.values():
        flat = _flat(path)
        assert "goal_board.py" in flat, path
        assert "bare `/api/board` is the Done archive" in flat, path


def test_goal_board_lists_the_goals_cards_and_the_projects_open_ones():
    gb = _goal_board("checkout")
    assert gb.goal_id_from_env("card-start|abc123|") == "abc123"
    assert gb.goal_id_from_env("something-else|abc123|") == ""
    cards = [
        {"id": "g", "title": "Goal: X", "project": "p", "column_name": "in_progress", "kind": "goal"},
        {"id": "c1", "title": "Step one", "project": "p", "column_name": "backlog", "goal_id": "g",
         "dispatch_error": "this card does not say which assistant should take it"},
        {"id": "c2", "title": "Step two", "project": "p", "column_name": "backlog", "goal_id": "g",
         "dependency_line": 'Waits on: "Step one" (not yet)'},
        {"id": "o1", "title": "Old station card", "project": "p", "column_name": "backlog"},
        {"id": "o2", "title": "Finished", "project": "p", "column_name": "done"},
        {"id": "x1", "title": "Elsewhere", "project": "q", "column_name": "backlog"},
    ]
    out = gb.render(cards, "g")
    mine, others = out.split("## Other open cards")
    assert "Step one" in mine and "Step two" in mine
    assert "does not say which assistant" in mine
    assert "Waits on" in mine
    assert "Old station card" in others
    assert "Finished" not in out and "Elsewhere" not in out
    assert "No card" in gb.render(cards, "missing")


def test_the_goal_can_name_a_look_and_the_pilot_makes_the_canvas_first():
    for path in GOAL.values():
        text = _text(path)
        assert text.count("Looks like") >= 2
        assert ".claude/skills/taste/SKILL.md" in text
    for path in AUTO.values():
        text = _text(path)
        assert "/taste" in text
        assert ".claude/skills/taste/SKILL.md" in text
        assert "depends_on" in text


def test_both_autopilot_copies_file_the_route_in_one_call():
    for path in AUTO.values():
        flat = _flat(path)
        assert "dark_army_file_route" in flat, path
        assert "Never file more than one route call in one wake" in flat, path
        assert "every step must name in `depends_on` each step whose work it " \
            "reads or builds on" in flat, path
        assert "no longer wakes you for each finished step" in flat, path


def test_goal_board_prints_the_step_place_of_a_route_step():
    gb = _goal_board("checkout")
    cards = [
        {"id": "g", "title": "Goal: X", "project": "p", "column_name": "in_progress", "kind": "goal"},
        {"id": "c2", "title": "Second", "project": "p", "column_name": "backlog",
         "goal_id": "g", "route_step": "2"},
        {"id": "c3", "title": "Dropped", "project": "p", "column_name": "done",
         "goal_id": "g", "route_step": "replaced"},
        {"id": "c4", "title": "Plain", "project": "p", "column_name": "backlog",
         "goal_id": "g"},
    ]
    out = gb.render(cards, "g")
    assert "- step 2 [backlog] Second" in out
    assert "- replaced [done] Dropped" in out
    assert "- [backlog] Plain" in out


# --- standing loops (`docs/standing-loops.md`) ------------------------------


def test_both_goal_copies_offer_a_loop_with_the_catalogue_number_only():
    for path in GOAL.values():
        flat = _flat(path)
        assert "## A loop instead of a goal" in _text(path), path
        assert "**Keeps:** silent_events at most" in flat, path
        assert "analytics/events.md" in flat, path
        assert "Keep going for a week" in flat, path
        assert "unrenewed, it pauses by itself" in flat, path
        assert "2 (Recommended)" in flat, path


def test_both_autopilot_copies_fly_a_loop_and_never_close_it():
    for path in AUTO.values():
        flat = _flat(path)
        assert "## Flying a loop" in _text(path), path
        assert "A charter with a `Keeps:` line is a **loop**" in flat, path
        assert "Never close a loop card" in flat, path
        assert "you cannot" in flat and "Keep going for a week" in flat, path
        assert "LOOP PAUSED" in flat, path


def test_goal_board_prints_the_goal_line_under_the_heading():
    gb = _goal_board("checkout")
    cards = [
        {"id": "g", "title": "Loop: X", "project": "p", "kind": "goal",
         "column_name": "in_progress",
         "goal_line": "LOOP · silent events 5, keep ≤ 3 · over · 1 of 2 open"},
    ]
    out = gb.render(cards, "g")
    head, rest = out.split("## This goal's cards")
    assert "LOOP · silent events 5, keep ≤ 3 · over · 1 of 2 open" in head
    # A goal with no line prints exactly what it printed before.
    plain = gb.render([dict(cards[0], goal_line="")], "g")
    assert plain.startswith("# Loop: X (in_progress) — p\n\n## This goal's cards")
