"""The planner reads the project's taste canvas when a plan changes a screen.

The pack planner brief, plan form, preflight check 9 and implementer rule, and
the bash check's parity with ``taste_canvas``'s word list and path pattern.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from dark_army_daemon import taste_canvas
from dark_army_menubar import pack_render

HOST = Path(__file__).resolve().parents[1]
PACK = HOST / "dark_army_menubar" / "agent_pack" / "template" / ".claude"
PREFLIGHT = PACK / "skills" / "buildidea" / "preflight.sh"
CHECKLIST = PACK / "skills" / "buildidea" / "PREFLIGHT-CHECKLIST.md"
CANVAS = HOST / "tests" / "fixtures" / "taste" / "acme" / "index.html"
SECTION = "## A screen change and the taste canvas"
WARN1 = "WARN: this plan changes a screen and the project has a taste canvas"
WARN2 = "WARN: the ## Look section names no taste/<slug>/index.html canvas"


def _planner() -> str:
    return (PACK / "agents" / "{{P}}-planner.md").read_text()


def _implementer() -> str:
    return (PACK / "agents" / "{{P}}-implementer.md").read_text()


def _template() -> str:
    return (PACK / "skills" / "buildidea" / "templates" / "plan.md").read_text()


def _run(tmp_path: Path, plan_text: str, canvas=True) -> tuple[str, int]:
    checklist = tmp_path / "checklist"
    checklist.mkdir(exist_ok=True)
    shutil.copy(CHECKLIST, checklist / "PREFLIGHT-CHECKLIST.md")
    script = shutil.copy(PREFLIGHT, checklist)
    project = tmp_path / "project"
    project.mkdir(exist_ok=True)
    if canvas == "symlink":
        real = tmp_path / "real"
        real.mkdir(exist_ok=True)
        shutil.copy(CANVAS, real / "index.html")
        (project / "taste").mkdir(exist_ok=True)
        (project / "taste" / "acme").symlink_to(real)
    elif canvas:
        (project / "taste" / "acme").mkdir(parents=True, exist_ok=True)
        shutil.copy(CANVAS, project / "taste" / "acme" / "index.html")
    plan = tmp_path / "plan.md"
    plan.write_text(plan_text)
    result = subprocess.run(
        ["bash", script, str(plan)],
        cwd=project, capture_output=True, text=True, timeout=60)
    return result.stdout, result.returncode


def _plan(surfaces="screen", look="", files="") -> str:
    return (f"# T\n\n- **Surfaces:** {surfaces}\n\n## Context\n\nx\n\n{look}"
            f"## Files to change\n\n| File | Change |\n|---|---|\n{files}\n")


def test_planner_section_once_and_before_analytics():
    text = _planner()
    assert text.count(SECTION + "\n") == 1
    assert text.index(SECTION) < text.index("\n## Analytics")
    section = text.split(SECTION)[1].split("\n## ")[0]
    for word in ("## Look", "taste/", "data-name", "Rules", "Avoid",
                 "New pieces", "WARN"):
        assert word in section
    assert "## Look" in text.split("## Inputs")[0]


def test_planner_adds_no_placeholder():
    import re
    assert set(re.findall(r"\{\{[A-Z_]+\}\}", _planner())) <= {
        "{{P}}", "{{PROJECT}}", "{{PLANNER_RULES}}"}


def test_template_look_section_placement():
    text = _template()
    assert text.count("\n## Look\n") == 1
    assert text.index("## Context") < text.index("\n## Look\n") < text.index("## Files to change")
    block = text.split("\n## Look\n")[1].split("\n## ")[0]
    for label in ("**Canvas:**", "**Reuses:**", "**Rules & Avoid:**", "**New pieces:**"):
        assert label in block


def test_implementer_bullet_in_hard_rules():
    text = _implementer()
    rules = text.split("## Hard rules")[1].split("\n## ")[0]
    assert "## Look" in rules


@pytest.mark.parametrize("profile", ["web", "ios", "both"])
def test_render_reach(profile):
    out = pack_render.render(profile, "xx", "demo")
    assert SECTION in out[".claude/agents/xx-planner.md"].decode()
    for key in (".claude/skills/buildidea/templates/plan.md",
                ".agents/skills/buildidea/templates/plan.md"):
        assert "\n## Look\n" in out[key].decode()
    for key in (".claude/skills/buildidea/PREFLIGHT-CHECKLIST.md",
                ".agents/skills/buildidea/PREFLIGHT-CHECKLIST.md"):
        assert "## 9. " in out[key].decode()


def test_checklist_check_nine_never_blocks():
    tail = CHECKLIST.read_text().split("## 9.")[1]
    assert "BLOCK:" not in tail


def test_preflight_warns_for_screen_plan_without_look(tmp_path):
    out, _ = _run(tmp_path, _plan())
    assert WARN1 in out
    assert out.count("WARN: this plan changes a screen") == 1


def test_preflight_quiet_when_look_names_canvas(tmp_path):
    look = "## Look\n\n- **Canvas:** taste/acme/index.html\n\n"
    out, _ = _run(tmp_path, _plan(look=look))
    assert WARN1 not in out and WARN2 not in out


def test_preflight_warns_when_look_names_no_path(tmp_path):
    out, _ = _run(tmp_path, _plan(look="## Look\n\n- **Canvas:** none\n\n"))
    assert WARN2 in out and WARN1 not in out


def test_preflight_quiet_without_canvas(tmp_path):
    out, _ = _run(tmp_path, _plan(), canvas=False)
    assert WARN1 not in out and WARN2 not in out


def test_preflight_quiet_for_symlinked_canvas(tmp_path):
    out, _ = _run(tmp_path, _plan(), canvas="symlink")
    assert WARN1 not in out and WARN2 not in out


def test_preflight_quiet_for_api_plan(tmp_path):
    out, _ = _run(tmp_path, _plan("API", files="| `src/db.py` | x |"))
    assert WARN1 not in out and WARN2 not in out


def test_preflight_warns_for_view_file_in_new_files(tmp_path):
    plan = ("# T\n\n- **Surfaces:** API\n\n## New files\n\n| File | Purpose |\n|---|---|\n"
            "| `src/components/Nav.tsx` | nav |\n")
    out, _ = _run(tmp_path, plan)
    assert WARN1 in out


@pytest.mark.parametrize("plan", [_plan(), _plan("API")])
def test_preflight_look_never_blocks_or_changes_exit(tmp_path, plan):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    with_canvas, rc1 = _run(tmp_path / "a", plan)
    _, rc2 = _run(tmp_path / "b", plan, canvas=False)
    assert rc1 == rc2
    assert not [ln for ln in with_canvas.splitlines()
                if ln.startswith("BLOCK:") and "Look" in ln]


@pytest.mark.parametrize("word", sorted(taste_canvas.UI_SURFACES) + [
    w.title() for w in sorted(taste_canvas.UI_SURFACES)])
def test_surface_words_match_the_daemon(tmp_path, word):
    plan = _plan(word)
    assert taste_canvas.touches_ui(plan)
    out, _ = _run(tmp_path, plan)
    assert WARN1 in out


@pytest.mark.parametrize("path", [
    "src/App.tsx", "a/b.css", "ios/Views/Home.swift", "src/components/x.ts",
    "app/page.ts", "server/db.py", "README.md", "scripts/build.sh"])
def test_paths_match_the_daemon(tmp_path, path):
    plan = _plan("API", files=f"| `{path}` | x |")
    out, _ = _run(tmp_path, plan)
    assert (WARN1 in out) == taste_canvas.touches_ui(plan)


def test_preflight_ignores_a_folder_the_daemon_would_refuse(tmp_path):
    checklist = tmp_path / "checklist"
    checklist.mkdir()
    shutil.copy(CHECKLIST, checklist / "PREFLIGHT-CHECKLIST.md")
    script = shutil.copy(PREFLIGHT, checklist)
    project = tmp_path / "project"
    (project / "taste" / "Foo_Bar").mkdir(parents=True)
    shutil.copy(CANVAS, project / "taste" / "Foo_Bar" / "index.html")
    plan = tmp_path / "plan.md"
    plan.write_text(_plan())
    out = subprocess.run(["bash", script, str(plan)],
                         cwd=project, capture_output=True, text=True, timeout=60).stdout
    assert WARN1 not in out and WARN2 not in out


def test_preflight_reads_an_upper_case_surfaces_label(tmp_path):
    plan = _plan().replace("**Surfaces:**", "**SURFACES:**")
    out, _ = _run(tmp_path, plan)
    assert WARN1 in out
