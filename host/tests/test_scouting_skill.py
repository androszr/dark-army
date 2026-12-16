# host/tests/test_scouting_skill.py
"""The /scouting skill: it lints clean, names its checker and reference, and
the scout skill routes a brief that names it."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import skill_lint  # noqa: E402  (tools/ is not a package)

SKILL = ROOT / ".claude/skills/scouting"
FIXTURES = ROOT / "host/tests/fixtures/scouting"


def test_the_skill_lints_clean_with_no_allowlist_entry():
    mine = [v for v in skill_lint.lint(ROOT) if "/skills/scouting/" in v.path]
    assert not mine, [v.line() for v in mine]
    assert not [k for k in skill_lint.ALLOWLIST if "scouting" in k[0]]


def test_the_adapter_names_its_checker_and_reference():
    text = (SKILL / "SKILL.md").read_text()
    assert "name: scouting" in text
    assert "scouting_check.py" in text
    assert "references/scouting.md" in text


def test_the_reference_treats_the_page_as_untrusted_and_has_the_table():
    text = (SKILL / "references/scouting.md").read_text()
    assert "untrusted" in text
    assert "## When a step fails" in text
    assert len(text.splitlines()) < 500


def test_the_scout_skill_routes_a_brief_that_names_it():
    text = (ROOT / ".claude/skills/scout/references/scout.md").read_text()
    assert text.count(".claude/skills/scouting/SKILL.md") >= 1
    assert "instead of S1 and S2" in text


def test_the_good_fixtures_pass_both_checkers():
    sys.path.insert(0, str(ROOT / ".claude/skills/scout"))
    import scout_check
    assert scout_check.check((FIXTURES / "good/report.md").read_text()) == []
