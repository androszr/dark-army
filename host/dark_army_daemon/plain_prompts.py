"""The orders for a project that has no agent pack.

Refine, Start, a scout and the reviews normally name a skill of the project
(`/buildidea`, `/scout`, `/review`). A project without it reads the line as an
ordinary request: a planning run may start building, and no plan reaches the
card. These are the same runs written out in full. `dispatch.py` picks them
when a card carries `skill_missing`; `has_skill` is the daemon's look.
"""

from __future__ import annotations

import os

from . import scout_report

#: The runs that are not written out: they are refused before anything opens.
NEEDS_PACK = ("This needs the agent pack. Add it on the project's page under "
              "Settings ▸ Projects.")

#: Where each assistant reads a skill from, under the project and under home.
_SKILL_DIRS = {
    "claude": (".claude/skills",),
    "codex": (".agents/skills",),
    "grok": (".claude/skills", ".grok/skills", ".agents/skills"),
}


def _project_folders(root: str) -> list:
    """`root` and the folders above it up to its repository's top: an
    enrolled subfolder reads the repository's skills too."""
    if not root:
        return []
    home = os.path.expanduser("~")
    climbed, here = [], root
    while here != home:
        climbed.append(here)
        if os.path.exists(os.path.join(here, ".git")):
            return climbed
        parent = os.path.dirname(here)
        if parent == here:
            break
        here = parent
    return [root]


def has_skill(root: str, tool: str, name: str, config_dir: str = "",
              personal: bool = False) -> bool:
    """Whether `tool` started in `root` would find the skill `name`.
    **Blocking** (a few stats); executor only. `config_dir` is the Claude
    config folder of the account the session will run on (`""` is
    `~/.claude`). Codex's personal folders (`~/.agents/skills` and its own
    `skills`) count only with `personal`: its written orders name the
    project's path."""
    tool = str(tool or "claude")
    folders = _SKILL_DIRS.get(tool, _SKILL_DIRS["claude"])
    looks = [os.path.join(base, folder)
             for base in _project_folders(str(root or ""))
             for folder in folders]
    home = os.path.expanduser("~")
    if tool == "claude" and config_dir:
        looks.append(os.path.join(config_dir, "skills"))
    elif tool != "codex" or personal:
        looks += [os.path.join(home, folder) for folder in folders]
    if tool == "codex" and personal:
        looks.append(os.path.join(
            os.environ.get("CODEX_HOME") or os.path.join(home, ".codex"),
            "skills"))
    claude_homes = []
    if tool == "claude":
        claude_homes = [os.path.join(base, ".claude")
                        for base in _project_folders(str(root or ""))]
        claude_homes.append(config_dir or os.path.join(home, ".claude"))
    return any(os.path.isfile(os.path.join(look, name, "SKILL.md"))
               for look in looks) \
        or any(os.path.isfile(os.path.join(base, "commands", name + ".md"))
               for base in claude_homes)


#: Where the page on what a good test is lives in a project carrying it.
GOOD_TESTS_PAGE = os.path.join("skills", "buildidea", "references",
                               "good-tests.md")

#: The page's rule in Dark Army's own words, for a project without it: at most
#: 500 characters.
GOOD_TESTS_ORDERS = (
    "Tests: write one only where it would fail if what it names broke. Test "
    "what a person or a caller sees, never a private part. Check no source or "
    "document wording, unless that text is itself the promise. No fixed waits: "
    "wait for the thing itself, with an upper bound. See each new test fail "
    "for the right reason, its own check, before the change. No test is "
    "better than a weak one: say why you wrote none.")


def has_good_tests(root: str) -> bool:
    """Whether the project at `root` carries the page. **Blocking** (a few
    stats); executor only."""
    return any(os.path.isfile(os.path.join(base, folder, GOOD_TESTS_PAGE))
               for base in _project_folders(str(root or ""))
               for folder in (".claude", ".agents"))


_PLAN_SHAPE = (
    "Write the plan to plans/<today's date>-<short-name>.md in this project. "
    "Open it with what the change does and why, in plain words; then the "
    "steps and the files they touch; then acceptance criteria, each one "
    "something a check can answer.")

_PLAN_RULES = (
    "This is a planning run for a Dark Army board card. Build nothing and "
    "change no file but the plan. Read what you need of the project, and ask "
    "the person what you have to know before you write.")

_PLAN_END = (
    "When nothing is left to plan, call dark_army_nothing_to_plan with the "
    "reason instead. Then, if ~/.dark-army/dark-army-close-out exists, run "
    "`bash ~/.dark-army/dark-army-close-out --plan` as your last act, and end "
    "your turn. Do not ask whether to build it: the person starts that from "
    "the card.")


def plan_head(idea: str) -> list:
    """The lines a single Refine opens with."""
    return [
        "Write a plan for this idea: " + idea,
        "",
        _PLAN_RULES,
        _PLAN_SHAPE,
        "Then attach it to this card with the dark_army_attach_plan tool "
        "(give the file's path). If that tool is missing, say so and give the "
        "path.",
        _PLAN_END,
    ]


def batch_plan_head(count: int) -> list:
    """The lines a Refine of several cards opens with."""
    return [
        f"Write one plan for each of the {count} cards below, in this one "
        "session.",
        "",
        _PLAN_RULES + " Ask every card's questions together first.",
        _PLAN_SHAPE + " Put the line `- **Card:** <the card's id>` in each "
        "plan's opening lines.",
        "Attach each plan with the dark_army_attach_plan tool as soon as it "
        "is written; the Card line tells Dark Army which card it is.",
        _PLAN_END,
    ]


_BUILD_RULES = (
    "When it is built, run the project's own tests and check every acceptance "
    "criterion; repair what fails. Never push, merge, tag or release.")

#: The terminal closes itself after `--done`, so what the person still has to
#: try must be on the card first, and the tab must stay.
_HAND_CHECK = (
    "What the person has to try by hand goes into that sentence, as short "
    "numbered steps (the note holds 400 characters). ")

_DONE_TAB = (
    "if ~/.dark-army/dark-army-close-out exists, run "
    "`bash ~/.dark-army/dark-army-close-out --done` as your last act")

_COMMIT = (
    "commit your work with a message that says what changed and why (in a "
    "folder under .worktrees/, `git add -A`; anywhere else, stage only the "
    "files you changed)")


def build_orders(path: str) -> str:
    """Start on a planned card."""
    return (
        f"Plan: {path}\n\n"
        "Read that plan first, then build it. It carries its own acceptance "
        "criteria: implement it, do not re-plan it.\n"
        + _BUILD_RULES + "\n"
        + GOOD_TESTS_ORDERS + "\n"
        "Then call dark_army_close_card with one sentence saying what was done "
        f"and how it was checked, and {_COMMIT}. If a criterion is not met, "
        "leave the card open, commit nothing and say why. " + _HAND_CHECK
        + "After a successful close with nothing left to try by hand, "
        + _DONE_TAB + "; with a hand check left, leave this tab open and do "
        "not run it.")


def batch_build_head(count: int) -> list:
    """The lines Start on several planned cards opens with."""
    return [
        f"Build the {count} cards below, one after another, in this one "
        "session. Each names its plan: read it and implement it, do not "
        "re-plan it.",
        "",
        "Work on one card at a time. " + _BUILD_RULES,
        "After each card call dark_army_close_card with one sentence saying "
        f"what was done and how it was checked, {_COMMIT}, then call "
        "dark_army_next_card and go on to the card it names. A card you "
        "cannot finish stays open: say why and stop.",
        _HAND_CHECK + "When every card is closed and none left a hand check, "
        + _DONE_TAB + "; otherwise leave this tab open and do not run it.",
    ]


def scout_orders(idea: str) -> list:
    """Start on a scout card."""
    keys = "\n".join(
        f"- **{key}:** <{key.lower()}>" for key in scout_report.REQUIRED_KEYS
        if key not in ("Confidence", "Recommendation"))
    return [
        "Investigate this and write a report: " + idea,
        "",
        "Change no product file and build nothing.",
        "Write the report to scout/<today's date>-<short-name>/report.md in "
        "this project. It opens with a `# <title>` line, then these lines:",
        keys,
        "- **Confidence:** " + " | ".join(scout_report.CONFIDENCES),
        "- **Recommendation:** " + " | ".join(scout_report.RECOMMENDATIONS),
        "Then these headings, in this order: "
        + ", ".join("## " + h for h in scout_report.HEADINGS) + ".",
        "Attach the report with the dark_army_attach_report tool, then call "
        "dark_army_close_card with the report's path in the note. If a tool "
        "is missing, say so and give the path.",
    ]


def review_routine(branch: str, trunk: str) -> str:
    """What stands in for `/review <branch>`."""
    return (
        f"review the whole change of {branch} against {trunk} (`git diff "
        f"{trunk}...HEAD`): read it for bugs, lost data, security problems and "
        "whether it does what the card asked. Call each finding BLOCK (must "
        "not land), FIX or NOTE.")


REVIEW_TESTS = (
    "Tests: use the commands the project's own files name (CLAUDE.md, "
    "AGENTS.md or the README). While you fix, run only the tests that cover "
    "the fix; when everything is committed, run the project's tests once on "
    "that last commit. A project with no tests is no reason to STOP: say so "
    "in your account and judge by the review.")
