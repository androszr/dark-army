"""The git verbs nobody can take back are refused, and Dark Army's own are not.

The rows live in two files: this checkout's `.claude/settings.json` and the
pack template every enrolled project is kept in step with.

The matcher below **models** the CLI's (the rule shapes measured in
`dark_army_daemon/mission.py` and in `test_agent_pack_contract.py`: `:*` is a
prefix, `*` spans spaces, a compound command is split and every part judged).
It is not the CLI. `tools/deny_rows_livefire.py` is the measurement, and its
answer belongs to the installed CLI version.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from dark_army_daemon import dispatch
from dark_army_menubar import pack_render

REPO = Path(__file__).resolve().parents[2]
OWN_SETTINGS = REPO / ".claude" / "settings.json"
TEMPLATE_SETTINGS = (REPO / "host" / "dark_army_menubar" / "agent_pack"
                     / "template" / ".claude" / "settings.json")

DESTRUCTIVE_GIT_ROWS = (
    "Bash(git reset --hard*)",
    "Bash(git reset * --hard*)",
    "Bash(git clean *)",
    "Bash(git checkout -- *)",
    "Bash(git checkout * -- *)",
    "Bash(git checkout .)",
    "Bash(git checkout -f*)",
    "Bash(git checkout --force*)",
    "Bash(git restore *)",
    "Bash(git stash drop*)",
    "Bash(git stash clear*)",
    "Bash(git push --force*)",
    "Bash(git push -f*)",
    "Bash(git push * --force*)",
    "Bash(git push * -f*)",
    "Bash(git push * +*)",
    "Bash(git -C * reset --hard*)",
    "Bash(git -C * reset * --hard*)",
    "Bash(git -C * clean *)",
    "Bash(git -C * checkout -- *)",
    "Bash(git -C * checkout * -- *)",
    "Bash(git -C * checkout .)",
    "Bash(git -C * checkout -f*)",
    "Bash(git -C * checkout --force*)",
    "Bash(git -C * restore *)",
    "Bash(git -C * stash drop*)",
    "Bash(git -C * stash clear*)",
    "Bash(git -C * push --force*)",
    "Bash(git -C * push -f*)",
    "Bash(git -C * push * --force*)",
    "Bash(git -C * push * -f*)",
    "Bash(git -C * push * +*)",
)

MUST_DENY = (
    "git reset --hard",
    "git reset --hard HEAD~1",
    "git reset HEAD~1 --hard",
    "cd /x && git reset --hard",
    "git status && git reset --hard",
    "git -C /x reset --hard origin/main",
    "git -C /x reset -q --hard",
    "git clean -fd",
    "git clean -xdf",
    "git -C /x clean -f",
    "git checkout -- .",
    "git checkout -- host/a.py",
    "git checkout HEAD -- a.py",
    "git checkout main -- a.py",
    "git checkout .",
    "git checkout -f main",
    "git checkout --force main",
    "git restore a.py",
    "git restore --source=HEAD --worktree a.py",
    "git -C /x restore a.py",
    "git stash drop",
    "git stash drop stash@{1}",
    "git stash clear",
    "git -C /x stash drop",
    "git push --force",
    "git push -f origin main",
    "git push origin main --force",
    "git push origin main -f",
    "git push --force-with-lease",
    "git push origin +main",
    "git -C /x push --force",
)

MUST_ALLOW_BOTH = (
    "git merge main",
    "git merge --abort",
    'git merge --no-ff -m "Merge card/abc: x"',
    "git add -A",
    "git add host/a.py docs/b.md",
    "git -C /r add a.py b.py",
    'git -C /r commit -m "Board: tidy the strip"',
    'git commit -m "Fix the strip width"',
    "git status",
    "git status --porcelain",
    "git diff",
    "git diff --cached",
    "git diff main...card/abc",
    "git show abc123",
    "git log --oneline -5",
    "git rev-parse --show-toplevel",
    "git ls-files --others --exclude-standard",
    "git apply /s/p.patch",
    "git worktree add --detach /s/base HEAD",
    "git update-index --no-skip-worktree -- a.py",
    "git stash list",
    "git stash -u",
    "git stash pop",
    "git push origin v1.2.3",
    "git fetch --tags",
    "git pull --ff-only",
    'git tag -a v1.2.3 -m "Dark Army v1.2.3"',
    "git push origin feature-fix",
    "git push origin v1.2.3 --follow-tags",
    "bash .claude/skills/buildidea/gate.sh baseline --remove",
    "bash .claude/skills/buildidea/close-out.sh --done",
)

#: This checkout only: the template's two blanket rows refuse these on purpose.
MUST_ALLOW_OWN = (
    "git checkout main && git pull --ff-only",
    "cd /Users/Shared/dark-army-release && git fetch --tags && git checkout v1.2.3",
    "git checkout -b card/abc",
    "git reset HEAD -- a.py",
)

#: Destructive, and no row catches them. `docs/agent-pack.md` lists the same
#: gaps; this keeps that list from claiming more than the rows do.
KNOWN_GAPS = (
    'bash -c "git reset --hard"',
    "sh -c 'git stash drop'",
    'eval "git reset --hard"',
    "env git reset --hard",
    "command git reset --hard",
    "/usr/bin/git reset --hard",
    "git -c core.pager=cat reset --hard",
    "git --git-dir=.git --work-tree=. reset --hard",
    "git --no-pager reset --hard",
    "git checkout host/a.py",
    "git switch --discard-changes main",
    "git switch -f main",
    "git reset --merge",
    "git branch -D card/abc",
    "git worktree remove --force .worktrees/card-x",
    'git config alias.wipe "reset --hard" && git wipe',
    "python3 -c \"import os; os.system('git reset --hard')\"",
    "xargs git reset --hard < /dev/null",
    "git checkout main -f",
    "git checkout main --force",
    "git checkout -q -f main",
    "git checkout HEAD .",
    "git checkout ./",
    "git -C /x checkout main -f",
    "git push -uf origin main",
    "git push --mirror",
    "git push origin --delete main",
    "git push origin :main",
)

#: Spans the briefs' prose names in order to forbid them.
BRIEF_FORBIDS = {"git reset --hard", "git checkout", "git add -A", "git add ."}


def _split(command: str) -> list[str]:
    return [part.strip() for part in re.split(r"&&|\|\||;|\||\n", command)
            if part.strip()]


def _matches(rule: str, part: str) -> bool:
    """One `Bash(…)` rule against one part of a compound command."""
    if not (rule.startswith("Bash(") and rule.endswith(")")):
        return False
    body = rule[len("Bash("):-1]
    if body.endswith(":*"):
        words = body[:-2]
        return part == words or part.startswith(words + " ")
    if body.endswith(" *") and part == body[:-2]:
        return True
    pattern = ".*".join(re.escape(piece) for piece in body.split("*"))
    return re.fullmatch(pattern, part, re.DOTALL) is not None


def _denied(rows, command: str) -> bool:
    return any(_matches(row, part)
               for part in _split(command) for row in rows)


def _own_deny() -> list[str]:
    return json.loads(OWN_SETTINGS.read_text(encoding="utf-8"))["permissions"]["deny"]


def _template_deny() -> list[str]:
    text = TEMPLATE_SETTINGS.read_text(encoding="utf-8")
    return json.loads(text.replace("{{ALLOW_ROWS}}", ""))["permissions"]["deny"]


BOTH = {"this checkout": _own_deny, "the pack": _template_deny}


def test_the_model_reads_a_prefix_a_glob_and_the_bare_verb():
    assert _matches("Bash(git reset:*)", "git reset")
    assert _matches("Bash(git reset:*)", "git reset HEAD a")
    assert not _matches("Bash(git reset:*)", "git resets")
    assert _matches("Bash(git clean *)", "git clean")
    assert _matches("Bash(git clean *)", "git clean -fd")
    assert not _matches("Bash(git clean *)", "git cleanup")
    assert _matches("Bash(git -C * clean *)", "git -C /a b/c clean -f")
    assert _matches("Bash(git checkout .)", "git checkout .")
    assert not _matches("Bash(git checkout .)", "git checkout ./a")
    assert not _matches("Read(**/.dark-army/key)", "git clean")


def test_the_model_judges_every_part_of_a_compound_command():
    rows = ("Bash(git stash drop*)",)
    for command in ("cd /x && git stash drop", "git status; git stash drop",
                    "git status || git stash drop", "git log | git stash drop",
                    "git status\ngit stash drop"):
        assert _denied(rows, command), command
    assert not _denied(rows, 'git commit -m "git stash drop"')


@pytest.mark.parametrize("name", list(BOTH))
def test_the_commands_nobody_can_take_back_are_refused(name):
    rows = BOTH[name]()
    assert [c for c in MUST_DENY if not _denied(rows, c)] == []


@pytest.mark.parametrize("name", list(BOTH))
def test_dark_armys_own_commands_are_never_refused(name):
    rows = BOTH[name]()
    assert [c for c in MUST_ALLOW_BOTH if _denied(rows, c)] == []


def test_releasing_still_works_in_this_checkout():
    rows = _own_deny()
    assert [c for c in MUST_ALLOW_OWN if _denied(rows, c)] == []


def test_the_known_gaps_are_really_gaps():
    rows = _own_deny()
    assert [c for c in KNOWN_GAPS if _denied(rows, c)] == []


@pytest.mark.parametrize("name", list(BOTH))
def test_rows_are_identical_in_both_files(name):
    present = [r for r in BOTH[name]() if r in DESTRUCTIVE_GIT_ROWS]
    assert present == list(DESTRUCTIVE_GIT_ROWS)


def _rendered_prompts() -> list[str]:
    card = {"title": "A card", "goal_id": "g", "manual_steps": "1. look"}
    where = {"branch": "card/abc", "worktree": "/w", "trunk": "main"}
    prompts = [
        dispatch.review_merge_prompt(card, **where),
        dispatch.review_merge_prompt(card, retry_note="main moved", **where),
        dispatch.review_merge_prompt(card, red_note="the check failed",
                                     landing_runs_all=True, **where),
        dispatch.review_prompt(card, **where),
        dispatch.goal_check_orders(card),
    ]
    for state in ("conflict", "checks_failed", "unsaved", "folder_dirty"):
        extra = {}
        if state in ("unsaved", "folder_dirty"):
            extra = {"main_checkout": "/r", "unsaved_files": ("a.py",)}
        prompts.append(dispatch.merge_fix_prompt(
            card, state=state, detail="note", **where, **extra))
    prompts.append(dispatch.merge_fix_prompt(
        card, state="folder_dirty", detail="", **where))
    return prompts


def test_prompt_git_commands_are_allowed():
    spans = {span for text in _rendered_prompts()
             for span in re.findall(r"`(git [^`]*)`", text)}
    assert "git merge main" in spans and "git -C /r commit" in spans
    for name, load in BOTH.items():
        rows = load()
        refused = [s for s in spans - BRIEF_FORBIDS if _denied(rows, s)]
        assert refused == [], name
        # The row that makes the prose's own "never" true.
        assert _denied(rows, "git reset --hard"), name


@pytest.mark.parametrize("profile", ["web", "ios", "both"])
def test_every_rendered_profile_carries_the_rows(profile):
    rendered = pack_render.render(profile, "xx", "sample-app")
    rows = pack_render.settings_deny_rows(rendered[pack_render.SETTINGS_KEY])
    assert set(DESTRUCTIVE_GIT_ROWS) <= set(rows)
    assert "Bash(git reset:*)" in rows
    assert "Bash(git checkout:*)" in rows
