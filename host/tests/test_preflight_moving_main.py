"""Preflight check 17: a criterion that compares with `main` is warned.

`main` moves while a card is being built, so "nothing else changed" written
against it fails for other cards' work. The merge base is what the card
changed. The checklist is run the way a planner runs it, through the pack's
`preflight.sh`.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CHECKLIST = ROOT / ".claude/skills/buildidea/PREFLIGHT-CHECKLIST.md"
CODEX_CHECKLIST = ROOT / ".agents/skills/buildidea/PREFLIGHT-CHECKLIST.md"
PREFLIGHT = (ROOT / "host/dark_army_menubar/agent_pack/template"
             / ".claude/skills/buildidea/preflight.sh")
WARNING = "compare with main"


def _warnings(tmp_path: Path, criteria: str, elsewhere: str = "") -> str:
    plan = tmp_path / "plan.md"
    plan.write_text(f"# Plan\n\n## Steps\n\n{elsewhere}\n\n## Acceptance criteria\n\n"
                    f"{criteria}\n\n## Out of scope\n", encoding="utf-8")
    done = subprocess.run(["bash", str(PREFLIGHT), str(plan), str(CHECKLIST.parent)],
                          cwd=tmp_path, capture_output=True, text=True, timeout=60)
    return "\n".join(l for l in done.stdout.splitlines() if WARNING in l)


@pytest.mark.parametrize("command", [
    "git diff --name-only main -- panel",
    "git diff --name-only main...HEAD -- panel",
    "git diff --name-only origin/main -- panel",
    "git log --oneline main..HEAD",
    "git rev-list --count origin/main..HEAD",
])
def test_a_criterion_against_a_moving_main_warns(tmp_path, command):
    out = _warnings(tmp_path, f"- [ ] `{command}` prints nothing")
    assert out.startswith("WARN:"), out


@pytest.mark.parametrize("command", [
    "git diff --name-only $(git merge-base main HEAD) -- panel",
    "git diff --name-only HEAD -- host/dark_army_daemon/main.py",
    "git status --porcelain",
])
def test_the_merge_base_form_and_a_path_holding_main_do_not_warn(tmp_path, command):
    assert _warnings(tmp_path, f"- [ ] `{command}` prints nothing") == ""


def test_main_outside_the_criteria_does_not_warn(tmp_path):
    assert _warnings(tmp_path, "- [ ] the tests pass",
                     elsewhere="Run `git diff main -- panel` while looking.") == ""


def test_both_checklist_copies_are_the_same_bytes():
    assert CHECKLIST.read_bytes() == CODEX_CHECKLIST.read_bytes()


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
                          cwd=cwd, check=True, capture_output=True, text=True).stdout


def test_main_moving_during_a_build_leaves_the_merge_base_command_quiet(tmp_path):
    """Another card lands on main while this one is being built."""
    _git(tmp_path, "init", "-q", "-b", "main", ".")
    for name in ("mine.txt", "theirs.txt"):
        (tmp_path / name).write_text("1\n", encoding="utf-8")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "init")
    _git(tmp_path, "switch", "-qc", "card")
    (tmp_path / "mine.txt").write_text("2\n", encoding="utf-8")
    _git(tmp_path, "switch", "-q", "main")
    (tmp_path / "other.txt").write_text("x\n", encoding="utf-8")
    _git(tmp_path, "add", "other.txt")
    _git(tmp_path, "commit", "-qm", "another card")
    _git(tmp_path, "switch", "-q", "card")

    def changed(path: str) -> str:
        base = _git(tmp_path, "merge-base", "main", "HEAD").strip()
        return _git(tmp_path, "diff", "--name-only", base, "--", path)

    assert changed("other.txt") == ""
    assert changed("mine.txt") == "mine.txt\n"
    # The old way names the other card's file as this card's change.
    assert "other.txt" in _git(tmp_path, "diff", "--name-only", "main", "--", "other.txt")
    # And stays quiet after main is brought in.
    _git(tmp_path, "merge", "-q", "--no-edit", "main")
    assert changed("other.txt") == ""
