"""The skill linter's `references-exist` over a skill's other `.md` files.

Every `.md` file inside a skill's folder besides its `SKILL.md` is read for
`references-exist` alone. Rules are described in `docs/agents.md`, *The lint
every skill and brief passes*.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))
import skill_lint  # noqa: E402  (tools/ is not a package)

STEPS = "1. Run `python3 x.py`.\n2. Run `python3 y.py`.\n"
TABLE = "## When a step fails\n\n| What happened | What to do |\n|---|---|\n| x | fix x |\n"
GOOD_BODY = "# s\n\n" + STEPS + "\n" + TABLE
SKILL = ".claude/skills/a"


def write_skill(root, name="a", extra=None, body=GOOD_BODY):
    folder = root / ".claude" / "skills" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(
        "---\nname: %s\ndescription: Does a thing.\n---\n%s" % (name, body)
    )
    (root / "docs").mkdir(exist_ok=True)
    for rel, text in (extra or {}).items():
        target = folder / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    return folder


def refs(root):
    return [v for v in skill_lint.lint(root) if v.rule == "references-exist"]


def test_a_missing_path_in_a_reference_file_is_reported(tmp_path):
    write_skill(tmp_path, extra={"references/x.md": "See `docs/gone.md`.\n"})
    found = skill_lint.lint(tmp_path)
    assert [v.path for v in found if v.rule == "references-exist"] == [
        SKILL + "/references/x.md"]
    assert "docs/gone.md" in refs(tmp_path)[0].message
    assert not any(v.path.endswith("SKILL.md") for v in found)


def test_a_reference_file_resolves_like_skill_md_plus_its_own_folder(tmp_path):
    write_skill(tmp_path, extra={
        "templates/t.md": "# t\n",
        "references/more/y.md": "# y\n",
        "references/x.md": (
            "See `docs/real.md`, `templates/t.md`, `more/y.md` and "
            "[t](../templates/t.md).\n"),
    })
    (tmp_path / "docs" / "real.md").write_text("# r\n")
    assert refs(tmp_path) == []


def test_a_dead_own_folder_link_is_checked_not_skipped(tmp_path):
    write_skill(tmp_path, extra={
        "references/more/keep.md": "# k\n",
        "references/x.md": "See `more/z.md`.\n",
    })
    found = refs(tmp_path)
    assert len(found) == 1 and "more/z.md" in found[0].message


def test_nested_reference_files_and_a_nested_skill_md_are_walked(tmp_path):
    write_skill(tmp_path, extra={
        "upstream/deep/z.md": "See `docs/gone.md`.\n",
        "upstream/SKILL.md": (
            "---\nname: up\ndescription: see docs/gone2.md\n---\nSee `docs/gone3.md`.\n"),
    })
    msgs = {v.path: v.message for v in refs(tmp_path)}
    assert set(msgs) == {SKILL + "/upstream/deep/z.md", SKILL + "/upstream/SKILL.md"}
    assert "docs/gone3.md" in msgs[SKILL + "/upstream/SKILL.md"]
    assert "gone2" not in msgs[SKILL + "/upstream/SKILL.md"]


def test_only_references_exist_reaches_a_reference_file(tmp_path):
    long = "".join("line %d\n" % i for i in range(600)) + "- retry\nRun `python3 x.py`.\n"
    odd = "---\nname: wrong\ndescription: %s\n---\nbody\n" % ("d" * 600)
    write_skill(tmp_path, extra={"references/x.md": long, "references/y.md": odd})
    found = {v.rule for v in skill_lint.lint(tmp_path) if "/references/" in v.path}
    assert found == set()


def test_fenced_and_placeholder_paths_in_a_reference_file_are_skipped(tmp_path):
    write_skill(tmp_path, extra={"references/x.md": (
        "```\ndocs/gone.md\n```\n\nSee `docs/<x>/y.md` and `~/docs/y.md`.\n")})
    assert refs(tmp_path) == []


def test_not_references_is_keyed_by_the_file_holding_the_string(tmp_path, monkeypatch):
    write_skill(tmp_path, extra={"references/x.md": "See `docs/gone.md`.\n"})
    monkeypatch.setattr(
        skill_lint, "NOT_REFERENCES", [(SKILL + "/references/x.md", "docs/gone.md", "r")])
    assert refs(tmp_path) == []
    monkeypatch.setattr(
        skill_lint, "NOT_REFERENCES", [(SKILL + "/SKILL.md", "docs/gone.md", "r")])
    assert len(refs(tmp_path)) == 1


def test_a_git_ignored_path_in_a_reference_file_is_not_missing(tmp_path):
    write_skill(tmp_path, extra={"references/x.md": "See `docs/out/build.log`.\n"})
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".gitignore").write_text("docs/out/\n")
    assert refs(tmp_path) == []


def test_cli_names_the_reference_file(tmp_path):
    write_skill(tmp_path, "good", extra={"references/x.md": "See `docs/gone.md`.\n"})
    done = subprocess.run(
        [sys.executable, str(TOOLS / "skill_lint.py"), "--root", str(tmp_path)],
        capture_output=True, text=True)
    assert done.returncode == 1
    assert any(
        ".claude/skills/good/references/x.md: references-exist:" in line
        and "docs/gone.md" in line
        for line in done.stdout.splitlines()), done.stdout


def test_checkout_reference_files_are_walked_and_clean():
    subjects = skill_lint._subjects(ROOT)
    files = {
        p.relative_to(ROOT).as_posix()
        for s in subjects for p in skill_lint._reference_files(s)
    }
    assert len(files) >= 28
    assert not [v.line() for v in skill_lint.lint(ROOT) if v.path in files]
