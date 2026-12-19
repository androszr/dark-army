"""The shouting and effort-phrase warning (`tools/skill_lint.py`, `shouting()`).

A warning, never a failure: the scan sits beside `lint()` and prints before the
ok line. Rules are described in `docs/agents.md`, *The lint every skill and
brief passes*. Everything here runs in-process and spawns nothing.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))
import skill_lint  # noqa: E402  (tools/ is not a package)

_spec = importlib.util.spec_from_file_location("ship_efficiency", TOOLS / "ship_efficiency.py")
se = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(se)

TEMPLATE = "host/dark_army_menubar/agent_pack/template"


def scan(text, rel="x.md"):
    return skill_lint.scan_text(rel, text)


def hits(text):
    return [(f.lineno, f.rule) for f in scan(text)]


def put(root, rel, text="- NEVER do x.\n"):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_never_in_a_brief_is_reported_by_file_and_line(tmp_path, capsys):
    put(tmp_path, ".claude/agents/bc-x.md",
        "---\nname: bc-x\ndescription: d\n---\n\n- NEVER do x.\n")
    assert skill_lint.main(["--root", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert 'warning: .claude/agents/bc-x.md:6: shouting: all-caps "NEVER"; fix: ' in out
    assert out.strip().splitlines()[-1].startswith("skill-lint: ok (")


def test_must_and_important_flagged_lowercase_and_title_case_not():
    assert hits("MUST go\nIMPORTANT: x\n") == [(1, "shouting"), (2, "shouting")]
    assert hits("Never go\nyou must\nImportant\n") == []


def test_two_hits_on_one_line_give_two_findings():
    assert hits("NEVER and MUST\n") == [(1, "shouting"), (1, "shouting")]


@pytest.mark.parametrize("fence", ["```", "~~~"])
def test_fenced_blocks_are_skipped_and_numbering_continues(fence):
    text = "a\n%s\nNEVER\n%s\nNEVER\n" % (fence, fence)
    assert hits(text) == [(5, "shouting")]


def test_inline_code_span_skipped_but_rest_of_line_flagged():
    assert hits("`MUST` and MUST\n") == [(1, "shouting")]
    assert hits("see `NEVER`\n") == []


@pytest.mark.parametrize("word", ["NOTIFY_SCRIPT", "NEVER_RETRY", "X_MUST", "MUST-HAVE"])
def test_identifiers_are_not_flagged(word):
    assert hits("use %s here\n" % word) == []


def test_tool_block_skipped_and_text_after_it_flagged():
    text = "<!-- gitnexus:start -->\nNEVER\n<!-- gitnexus:end -->\nNEVER\n"
    assert hits(text) == [(4, "shouting")]


def test_kept_block_is_scanned():
    text = "<!-- gitnexus:start -->\n<!-- gitnexus:keep -->\nNEVER\n<!-- gitnexus:end -->\n"
    assert hits(text) == [(3, "shouting")]


def test_unclosed_block_skips_nothing():
    assert hits("<!-- gitnexus:start -->\nNEVER\nMUST\n") == [(2, "shouting"), (3, "shouting")]


@pytest.mark.parametrize("phrase", [
    "think hard", "Think harder", "think really hard", "ultrathink", "be thorough",
])
def test_effort_phrases_flagged(phrase):
    assert hits("please %s now\n" % phrase) == [(1, "effort-phrase")]


@pytest.mark.parametrize("phrase", [
    "hardware", "thinking hard-coded paths", "the thoroughness",
])
def test_lookalikes_not_flagged(phrase):
    assert hits("about %s\n" % phrase) == []


def test_scope(tmp_path):
    flagged = [
        "CLAUDE.md", "AGENTS.md", ".claude/skills/s/references/r.md",
        ".claude/agents/a.md", TEMPLATE + "/.claude/agents/{{P}}-a.md",
    ]
    unflagged = [
        "docs/d.md", "plans/p.md", ".claude/skills/gitnexus-x/SKILL.md",
        ".claude/skills/security-audit/upstream/U.md",
        TEMPLATE + "/.claude/skills/security-audit/upstream/U.md",
    ]
    for rel in flagged + unflagged:
        put(tmp_path, rel)
    got = {f.path for f in skill_lint.shouting(tmp_path)}
    assert got == set(flagged)


def test_exempt_reasons_and_no_forbidden_word():
    assert skill_lint.SHOUT_EXEMPT
    assert all(isinstance(r, str) and r.strip() for r in skill_lint.SHOUT_EXEMPT.values())
    sample = scan("NEVER\nthink hard\n")
    for f in sample:
        assert "allow" not in (f.hint + f.message + f.text()).lower()
    names = [n for n in dir(skill_lint) if "SHOUT" in n.upper() or "TOOL_BLOCK" in n]
    assert not [n for n in names if "allow" in n.lower()]


def test_ship_efficiency_returns_the_same_lines(tmp_path):
    put(tmp_path, "CLAUDE.md", "NEVER\n")
    want = [f.text() for f in skill_lint.shouting(tmp_path)]
    assert want
    assert se.instruction_warnings(tmp_path) == want


def test_inventory_check_prints_warnings_and_still_passes(monkeypatch, capsys):
    fake = "warning: x.md:1: shouting: all-caps \"NEVER\"; fix: y"
    monkeypatch.setattr(se, "instruction_warnings", lambda root: [fake])
    code = se.main(["inventory", "--root", str(ROOT), "--check"])
    assert code == 0
    assert fake in capsys.readouterr().out.splitlines()


def test_real_claude_md_block_is_not_reported():
    lines = (ROOT / "CLAUDE.md").read_text().splitlines()
    start = next(i for i, l in enumerate(lines, 1) if "<!-- gitnexus:start -->" in l)
    end = next(i for i, l in enumerate(lines, 1) if "<!-- gitnexus:end -->" in l)
    inside = [f for f in skill_lint.shouting(ROOT)
              if f.path == "CLAUDE.md" and start <= f.lineno <= end]
    assert not inside
