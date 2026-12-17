"""The skill linter over the agent pack, as `pack_render.render` fills it in.

`tools/skill_lint.py` stays stdlib-only, so the render (which needs
`dark_army_menubar`) lives here. Rules are described in `docs/agents.md`,
*The lint every skill and brief passes*, paragraph *The pack's rendered
skills*. The pack's own exception list is `PACK_EXCEPTIONS`; it only shrinks.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

import pytest

from dark_army_menubar import pack_render

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))
import skill_lint  # noqa: E402  (tools/ is not a package)

# The longest prefix `PREFIX_RE` admits and a 32-character project name, so
# the listing budget holds for any project folder name of up to 32 characters.
SAMPLE_PREFIX = "samplepk"
SAMPLE_PROJECT = "the-sample-project-of-32-letters"

# `render` has no profile-less mode; these three cover the whole template and
# both shipped profile folders.
PROFILES = ("web", "ios", "both")

_SHARED = "Follow-up card: Skill lint: failure tables for the pack's shared skills"
_PROFILE = "Follow-up card: Skill lint: failure tables for the web and iOS profile skills"

PACK_EXCEPTIONS = {
    (".claude/skills/analytics/SKILL.md", "recovery-table"): (
        "byte-equal to the checkout's copy, whose .agents twin the sandbox cannot write. "
        + _SHARED),
    (".claude/skills/autopilot/SKILL.md", "recovery-table"): (
        "pinned beside the checkout copy by test_goal_autopilot_skills.py. " + _SHARED),
    (".claude/skills/goal/SKILL.md", "recovery-table"): (
        "pinned beside the checkout copy by test_goal_autopilot_skills.py. " + _SHARED),
    (".claude/skills/review/SKILL.md", "recovery-table"): (
        "pinned with the canonical copy by test_review_skill.py. " + _SHARED),
    (".claude/skills/buildidea/SKILL.md", "recovery-table"): (
        "a failure table needs the generic ship workflow's failure history, which is "
        "not small. " + _SHARED),
    (".claude/skills/taste/SKILL.md", "recovery-table"): (
        "three days old with no failure record; test_taste_skill.py pins sentences. "
        + _SHARED),
    (".claude/skills/deploy-web/SKILL.md", "recovery-table"): (
        "a deploy runbook's failure table needs its failure history. " + _PROFILE),
    (".claude/skills/security-pass/SKILL.md", "recovery-table"): (
        "a failure table needs this skill's failure history. " + _PROFILE),
    (".claude/skills/app-audit/SKILL.md", "recovery-table"): (
        "a failure table needs this skill's failure history. " + _PROFILE),
    (".claude/skills/release-ios/SKILL.md", "recovery-table"): (
        "a release runbook's failure table needs its failure history. " + _PROFILE),
}
PACK_EXCEPTIONS_CEILING = 10

_WEB = "web-next-vercel"
_IOS = "ios-swift-testflight"
_PROFILE_DIRS = {"web": [_WEB], "ios": [_IOS], "both": [_WEB, _IOS]}


def _line(profile, v, vendor=None):
    master = skill_lint.pack_master_path(
        vendor or pack_render.vendor_dir(), v.path, SAMPLE_PREFIX, _PROFILE_DIRS[profile])
    return "pack[%s] %s (master: %s): %s: %s" % (profile, v.path, master, v.rule, v.message)


@pytest.fixture(scope="module")
def linted():
    out = {}
    for profile in PROFILES:
        mapping = pack_render.render(profile, SAMPLE_PREFIX, SAMPLE_PROJECT, models=None)
        out[profile] = skill_lint.lint_rendered(mapping)
    return out


def _unexcused(violations):
    # Never `Violation.allowed`: that is the checkout's list, not the pack's.
    return [v for v in violations if (v.path, v.rule) not in PACK_EXCEPTIONS]


@pytest.mark.parametrize("profile", PROFILES)
def test_rendered_pack_passes_the_lint(linted, profile):
    bad = [_line(profile, v) for v in _unexcused(linted[profile])]
    assert not bad, "\n".join(bad)


def test_no_stale_pack_exception(linted):
    produced = {(v.path, v.rule) for vs in linted.values() for v in vs}
    for key in PACK_EXCEPTIONS:
        assert key in produced, "delete this entry, it passes now: %r" % (key,)


def test_pack_exceptions_are_ceilinged_and_reasoned():
    assert len(PACK_EXCEPTIONS) <= PACK_EXCEPTIONS_CEILING
    for key, reason in PACK_EXCEPTIONS.items():
        assert "Follow-up card:" in reason, key


def test_the_checkouts_excuses_do_not_reach_the_pack():
    body = b"---\nname: releasing\ndescription: d\n---\nRun `python3 x.py`.\n"
    found = skill_lint.lint_rendered({".claude/skills/releasing/SKILL.md": body})
    rules = {v.rule for v in found}
    assert {"numbered-steps", "recovery-table"} <= rules
    assert len(_unexcused(found)) == len(found)


def test_references_resolve_in_the_rendered_tree_not_the_checkout():
    skill = (
        "---\nname: s\ndescription: d\n---\n"
        "See `docs/context.md`, `docs/agents.md`, `tools/skill_lint.py` and `src/app.ts`.\n"
        "1. Run `python3 x.py`.\n2. Run `python3 y.py`.\n\n"
        "## When a step fails\n\n| What happened | What to do |\n|---|---|\n| x | fix x |\n"
    )
    found = skill_lint.lint_rendered({
        "docs/context.md": b"# c\n",
        ".claude/skills/s/SKILL.md": skill.encode(),
    })
    missing = [v.message for v in found if v.rule == "references-exist"]
    assert len(missing) == 1 and "docs/agents.md" in missing[0], missing


@pytest.mark.parametrize("key", ["../x.md", "/abs.md", ""])
def test_lint_rendered_refuses_a_key_outside_its_folder(key):
    with pytest.raises(ValueError):
        skill_lint.lint_rendered({key: b"x"})


def test_lint_rendered_asks_git_nothing(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("git was asked")

    monkeypatch.setattr(skill_lint, "_git_ignored", boom)
    monkeypatch.setattr(skill_lint.subprocess, "run", boom)
    skill = b"---\nname: s\ndescription: d\n---\nSee `docs/gone.md`.\n"
    found = skill_lint.lint_rendered({
        "docs/context.md": b"# c\n",
        ".claude/skills/s/SKILL.md": skill,
    })
    assert any(v.rule == "references-exist" for v in found)


def test_lint_rendered_leaves_no_folder_behind(monkeypatch, tmp_path):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    skill_lint.lint_rendered({".claude/skills/s/SKILL.md": b"---\nname: s\ndescription: d\n---\n"})
    assert list(scratch.iterdir()) == []


def test_pack_master_path_names_the_file_to_edit():
    vendor = pack_render.vendor_dir()
    f = skill_lint.pack_master_path
    assert f(vendor, ".claude/agents/samplepk-planner.md", "samplepk", [_WEB]) == (
        "template/.claude/agents/{{P}}-planner.md")
    assert f(vendor, ".claude/skills/release-ios/SKILL.md", "samplepk", [_IOS]) == (
        "profiles/ios-swift-testflight/skills/release-ios/SKILL.md")
    assert f(vendor, ".claude/agents/samplepk-security-reviewer.md", "samplepk", [_WEB]) == (
        "profiles/web-next-vercel/agents/{{P}}-security-reviewer.md")
    assert f(vendor, ".claude/skills/nope/SKILL.md", "samplepk", [_WEB]) is None


def test_rendered_descriptions_reach_codex_whole():
    mapping = pack_render.render("both", SAMPLE_PREFIX, SAMPLE_PROJECT, models=None)
    build = mapping[".agents/skills/buildidea/agents/openai.yaml"].decode()
    ios = mapping[".agents/skills/release-ios/agents/openai.yaml"].decode()
    assert 'short_description: "Turn a request' in build
    assert 'short_description: "Runbook for shipping' in ios


def test_a_broken_template_skill_turns_the_lint_red(tmp_path):
    vendor = tmp_path / "pack"
    shutil.copytree(pack_render.vendor_dir(), vendor, ignore=shutil.ignore_patterns("__pycache__"))
    folder = vendor / "template" / ".claude" / "skills" / "badskill"
    folder.mkdir(parents=True)
    desc = "{{PROJECT}} " + "x" * 588
    (folder / "SKILL.md").write_text(
        "---\nname: badskill\ndescription: %s\n---\n\n# badskill\n\nRun `python3 x.py`.\n" % desc)
    mapping = pack_render.render("web", SAMPLE_PREFIX, SAMPLE_PROJECT, source=vendor, models=None)
    lines = [_line("web", v, vendor) for v in _unexcused(skill_lint.lint_rendered(mapping))]
    for rule in ("listing-budget", "numbered-steps", "recovery-table"):
        hits = [ln for ln in lines if ": %s:" % rule in ln]
        assert len(hits) == 1, (rule, lines)
        assert "pack[web]" in hits[0] and "badskill" in hits[0]
        assert "master: template/.claude/skills/badskill/SKILL.md" in hits[0]


@pytest.mark.parametrize("case", ["template", "profile"])
def test_a_broken_reference_in_a_pack_reference_file_turns_the_lint_red(tmp_path, case):
    vendor = tmp_path / "pack"
    shutil.copytree(pack_render.vendor_dir(), vendor, ignore=shutil.ignore_patterns("__pycache__"))
    guide_text = "# guide\n\nSee `docs/no-such-page.md`.\n"
    if case == "template":
        profile, skill = "web", "refskill"
        folder = vendor / "template" / ".claude" / "skills" / skill
        master = "template/.claude/skills/refskill/references/guide.md"
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text(
            "---\nname: refskill\ndescription: Does a thing.\n---\n\n# refskill\n\n"
            "See `references/guide.md`.\n\n"
            "1. Run `python3 x.py`.\n2. Run `python3 y.py`.\n\n"
            "## When a step fails\n\n| What happened | What to do |\n|---|---|\n"
            "| x | fix x |\n")
    else:
        profile, skill = "ios", "release-ios"
        folder = vendor / "profiles" / _IOS / "skills" / skill
        master = "profiles/ios-swift-testflight/skills/release-ios/references/guide.md"
    (folder / "references").mkdir(exist_ok=True)
    (folder / "references" / "guide.md").write_text(guide_text)
    mapping = pack_render.render(profile, SAMPLE_PREFIX, SAMPLE_PROJECT, source=vendor, models=None)
    lines = [_line(profile, v, vendor) for v in _unexcused(skill_lint.lint_rendered(mapping))]
    hits = [ln for ln in lines if ": references-exist:" in ln]
    assert len(hits) == 1, lines
    assert "pack[%s]" % profile in hits[0]
    assert ".claude/skills/%s/references/guide.md" % skill in hits[0]
    assert "docs/no-such-page.md" in hits[0]
    assert "master: %s" % master in hits[0]


def test_no_pack_exception_excuses_a_reference():
    assert not any(rule == "references-exist" for _path, rule in PACK_EXCEPTIONS)
