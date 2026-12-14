"""The skill linter (`tools/skill_lint.py`) over this checkout and over fixtures.

The checkout must pass every rule except those on `ALLOWLIST`; the allowlist
may only shrink. Rules are described in `docs/agents.md`, *The lint every
skill and brief passes*.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))
import skill_lint  # noqa: E402  (tools/ is not a package)

STEPS = "1. Run `python3 x.py`.\n2. Run `python3 y.py`.\n"
TABLE = "## When a step fails\n\n| What happened | What to do |\n|---|---|\n| x | fix x |\n"
GOOD_BODY = "# s\n\n" + STEPS + "\n" + TABLE


def write_skill(root, name, body=GOOD_BODY, desc="Does a thing.", fm_name=None, extra=None):
    folder = root / ".claude" / "skills" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(
        "---\nname: %s\ndescription: %s\n---\n%s" % (fm_name or name, desc, body)
    )
    for rel, text in (extra or {}).items():
        target = folder / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    return folder


def rules(root, name=None):
    return {
        v.rule
        for v in skill_lint.lint(root)
        if name is None or "/%s/" % name in v.path or v.path.endswith("/%s.md" % name)
    }


def test_checkout_is_clean():
    bad = [v.line() for v in skill_lint.lint(ROOT) if not v.allowed]
    assert not bad, "\n".join(bad)


def test_no_stale_allowlist_entry():
    produced = {(v.path, v.rule) for v in skill_lint.lint(ROOT)}
    stale = [key for key in skill_lint.ALLOWLIST if key not in produced]
    assert not stale, "delete this entry, it passes now: %s" % stale


def test_allowlist_is_ceilinged_and_reasoned():
    assert len(skill_lint.ALLOWLIST) <= skill_lint.ALLOWLIST_CEILING
    for key, reason in skill_lint.ALLOWLIST.items():
        assert reason.strip(), key
        assert "ollow-up" in reason or "follow-up" in reason, key


def test_style_exempt_skills_still_get_structural_rules(tmp_path):
    write_skill(tmp_path, "gitnexus-x", body="# x\n\nRun `python3 a.py`.\n")
    assert rules(tmp_path) == set()
    write_skill(tmp_path, "gitnexus-x", body="# x\n\nRun `python3 a.py`.\n", desc="d" * 600)
    assert rules(tmp_path) == {"listing-budget"}


def test_frontmatter_missing_or_unclosed(tmp_path):
    folder = tmp_path / ".claude/skills/a"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("# no frontmatter\n")
    assert "frontmatter" in rules(tmp_path)
    (folder / "SKILL.md").write_text("---\nname: a\ndescription: x\n# never closed\n")
    assert "frontmatter" in rules(tmp_path)
    write_skill(tmp_path, "a")
    assert "frontmatter" not in rules(tmp_path)


def test_name_must_match_folder(tmp_path):
    write_skill(tmp_path, "a", fm_name="b")
    assert "name" in rules(tmp_path)
    write_skill(tmp_path, "a", fm_name="a")
    assert "name" not in rules(tmp_path)


def test_description_max_and_listing_budget(tmp_path):
    write_skill(tmp_path, "a", desc="d" * 1025)
    assert {"description-max", "listing-budget"} <= rules(tmp_path)
    write_skill(tmp_path, "a", desc="d" * (512 - 1))  # 1 + 511 = 512
    assert rules(tmp_path) == set()
    write_skill(tmp_path, "a", desc="d" * 512)  # 513
    assert rules(tmp_path) == {"listing-budget"}


def test_body_length(tmp_path):
    write_skill(tmp_path, "a", body=GOOD_BODY + "x\n" * 500)
    assert "body-length" in rules(tmp_path)
    write_skill(tmp_path, "a", body=GOOD_BODY + "x\n" * 10)
    assert "body-length" not in rules(tmp_path)


def test_mcp_json_in_skill_and_pack_profile(tmp_path):
    write_skill(tmp_path, "a", extra={"sub/.mcp.json": "{}"})
    found = [v for v in skill_lint.lint(tmp_path) if v.rule == "no-mcp-json"]
    assert [v.path for v in found] == [".claude/skills/a/sub/.mcp.json"]
    profile = tmp_path / "host/dark_army_menubar/agent_pack/profiles/p/skills/z"
    profile.mkdir(parents=True)
    (profile / ".mcp.json").write_text("{}")
    paths = {v.path for v in skill_lint.lint(tmp_path) if v.rule == "no-mcp-json"}
    assert len(paths) == 2
    assert any("profiles/p/skills/z/.mcp.json" in p for p in paths)


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def test_references_exist(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/real.md").write_text("x")
    _git(tmp_path, "init", "-q")
    (tmp_path / ".gitignore").write_text("out/\n")
    body = GOOD_BODY + "See `docs/missing.md`.\n"
    write_skill(tmp_path, "a", body=body)
    found = [v for v in skill_lint.lint(tmp_path) if v.rule == "references-exist"]
    assert len(found) == 1 and "docs/missing.md" in found[0].message
    ok = (
        GOOD_BODY
        + "See `docs/real.md:3-4`, `docs/<x>/y.md`, `~/docs/y.md` and `docs/out/build.log`"
        + " and [a link](docs/real.md#anchor).\n"
    )
    write_skill(tmp_path, "a", body=ok)
    assert "references-exist" not in rules(tmp_path)
    (tmp_path / "docs/out").mkdir()
    (tmp_path / ".gitignore").write_text("docs/out/\n")
    write_skill(tmp_path, "a", body=GOOD_BODY + "Build log: `docs/out/build.log`.\n")
    assert "references-exist" not in rules(tmp_path)


def test_numbered_steps(tmp_path):
    write_skill(tmp_path, "a", body="# a\n\nRun `python3 x.py`.\n\n" + TABLE)
    assert "numbered-steps" in rules(tmp_path)
    # `# 1.` lines inside a fenced block are shell comments, not steps.
    fenced = "# a\n\n```bash\n# 1. one\n# 2. two\npython3 x.py\n```\n\n" + TABLE
    write_skill(tmp_path, "a", body=fenced)
    assert "numbered-steps" in rules(tmp_path)
    write_skill(tmp_path, "a", body=GOOD_BODY)
    assert "numbered-steps" not in rules(tmp_path)
    # Steps may live in a reference the body names.
    body = "# a\n\nRun `python3 x.py`; steps in `references/x.md`.\n\n" + TABLE
    write_skill(tmp_path, "a", body=body, extra={"references/x.md": STEPS})
    assert "numbered-steps" not in rules(tmp_path)


def test_recovery_table(tmp_path):
    prose = "# a\n\n" + STEPS + "\n## When a step fails\n\nFix it and go on.\n"
    write_skill(tmp_path, "a", body=prose)
    assert "recovery-table" in rules(tmp_path)
    write_skill(tmp_path, "a", body=GOOD_BODY)
    assert "recovery-table" not in rules(tmp_path)


def test_bare_retry(tmp_path):
    bad = GOOD_BODY.replace("| x | fix x |", "| x | Try again. |")
    write_skill(tmp_path, "a", body=bad)
    assert "bare-retry" in rules(tmp_path)
    ok = GOOD_BODY.replace("| x | fix x |", "| x | Fix the named line and run the checker again |")
    write_skill(tmp_path, "a", body=ok)
    assert "bare-retry" not in rules(tmp_path)
    agents = tmp_path / ".claude/agents"
    agents.mkdir(parents=True)
    (agents / "b.md").write_text("---\nname: b\ndescription: d\n---\n- retry\n")
    assert any(v.rule == "bare-retry" and v.path.endswith("b.md") for v in skill_lint.lint(tmp_path))


def test_block_scalar_and_quoted_descriptions(tmp_path):
    folder = tmp_path / ".claude/skills/a"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        "---\nname: a\ndescription: >-\n  one two\n  three: four\n---\n" + GOOD_BODY
    )
    fields, _body, err = skill_lint.parse_frontmatter((folder / "SKILL.md").read_text())
    assert err is None and fields["description"] == "one two three: four"
    (folder / "SKILL.md").write_text(
        '---\nname: a\ndescription: "say \\"hi\\" now"\nmodel: sonnet\n---\n' + GOOD_BODY
    )
    fields, _body, err = skill_lint.parse_frontmatter((folder / "SKILL.md").read_text())
    assert err is None and fields["description"] == 'say "hi" now'
    assert len(fields["description"]) == 12


def test_cli_names_skill_and_rule(tmp_path):
    write_skill(
        tmp_path,
        "badskill",
        body="# bad\n\nRun `python3 x.py` and read `docs/gone.md`.\n",
        desc="d" * 600,
        extra={".mcp.json": "{}"},
    )
    (tmp_path / "docs").mkdir()
    done = subprocess.run(
        [sys.executable, str(TOOLS / "skill_lint.py"), "--root", str(tmp_path)],
        capture_output=True,
        text=True,
    )
    assert done.returncode == 1, done.stdout
    for rule in ("listing-budget", "numbered-steps", "recovery-table", "references-exist", "no-mcp-json"):
        assert any(rule in ln and "badskill" in ln for ln in done.stdout.splitlines()), rule


def test_cli_ok_line_on_the_checkout():
    done = subprocess.run(
        [sys.executable, str(TOOLS / "skill_lint.py")], capture_output=True, text=True
    )
    assert done.returncode == 0, done.stdout
    assert done.stdout.strip().splitlines()[-1].startswith("skill-lint: ok (")


def test_checker_is_stdlib_only_and_offline():
    tree = ast.parse((TOOLS / "skill_lint.py").read_text())
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module.split(".")[0])
    mods.discard("__future__")
    assert mods <= set(sys.stdlib_module_names), mods
    assert not mods & {"socket", "http", "urllib", "ssl", "ftplib", "smtplib"}


@pytest.mark.parametrize("text", ["Try again", "**Retry.**", "re-run it"])
def test_bare_retry_normalisation(text):
    assert skill_lint._bare_retry_items(["- " + text])
