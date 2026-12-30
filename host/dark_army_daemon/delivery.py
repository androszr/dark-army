"""The Delivery Agent: who it is, what it may use and what is typed to it.

A standing agent beside the Chief Agent (`chief.py`). It watches how work
flows through Dark Army (`factory_flow.py`), explains the worst step and
repairs small causes in its own lane (`factory_fix.py`). It reports to the
Chief Agent; the person may write to it too and is answered in its own
conversation (`docs/delivery-lead.md`). Pure: no session, no clock, no I/O but the brief.
"""

from __future__ import annotations

import re
from pathlib import Path

from . import channel_server, mission

NAME = "Delivery Agent"
TAB_NAME = NAME
DISPLAY_NAME = NAME
AGENT_NAME = "dark-army-delivery-lead"
AGENT_DESCRIPTION = (
    "Watches how work flows through Dark Army, finds the step that holds it "
    "up and repairs small causes. Reports to the Chief Agent.")
BRIEF_RELPATH = "docs/delivery-lead-brief.md"

#: The hand-off target (`chief.DELEGATES`) and the tab's flag on the record.
TARGET = "delivery"
#: How Dark Army's lines name it in a sentence.
WHO = "the Delivery Agent"

READY_NAME = "Delivery Agent - Ready"
TITLE_PREFIX = "[Delivery]: "

FIX_TOOL = "mcp__%s__%s" % (channel_server.CURRENT_NAME,
                            channel_server.tool_name("factory_fix"))

#: The folder of its own copies of the code, below the checkout.
FIX_FOLDER_PREFIX = "factory-"

#: It never asks the person anything, starts no card and presses no button of
#: the person's. A deny outranks every allow.
_DENIED_VERBS = tuple(v for v in channel_server.VERBS
                      if v not in ("factory_fix", "add_card",
                                   "report_papercut", "knowledge_read"))
DISALLOWED_TOOLS = ("AskUserQuestion",) + tuple(
    f"mcp__{name}__{channel_server.tool_name(verb, name)}"
    for name in channel_server.NAMES for verb in _DENIED_VERBS)

OPENING_INTRO = "Introduce yourself as the Delivery Agent in one line"
#: What an older Dark Army called it: a tab saved then, and the opening of a
#: conversation begun then.
LEGACY_NAMES = ("Delivery Lead",)
LEGACY_INTROS = ("Introduce yourself as the Delivery Lead in one line",)
OPENING_PROMPT = (
    OPENING_INTRO + ", then read the factory figures and say in at most five "
    "short lines which step holds work up most and what you would look at "
    "first. Change nothing. You report to the Chief Agent; when the person "
    "writes to you here, answer them here.")
#: Its opening when Dark Army opens it beside a newly started Chief Agent
#: (`daemon_standing_open.py`): a greeting and no work.
QUIET_PROMPT = OPENING_INTRO + ", and nothing else. Read nothing and start nothing."
#: The opening of the chat that replaces it after a clear on old rules.
REOPEN_PROMPT = (
    OPENING_INTRO + ", then say in one sentence that you run on the current "
    "rules, and nothing else.")

ONLY_REFUSAL = "only the Delivery Agent may do that"


def allowed_tools(root, _projects=()) -> tuple:
    """Reading Dark Army's own checkout, logs, test-line record and loopback
    API, its own repair tool, and writing only in its own copies of the code
    (`.worktrees/factory-*`). No commit: Dark Army makes
    every one. `pytest` runs code it wrote, so this grant is no sandbox: only
    this Mac's own permissions bound what it can do. `git log` and `git diff` stay out: both take `--output`,
    which writes any file."""
    root = str(root or "").rstrip("/")
    own = f"//{root.lstrip('/')}/.worktrees/{FIX_FOLDER_PREFIX}*/**"
    record = str(Path(mission.EVENT_LOG).parent / "suite-runs.jsonl")
    lean = tuple(r for r in mission.allowed_tools(root, ())
                 if r not in (mission.PROPOSE_RULE,
                              mission.PROPOSE_SETTING_RULE,
                              mission.OPEN_SETTING_RULE))
    return (*lean, f"Read(//{record.lstrip('/')})",
            f"Edit({own})", f"Write({own})",
            f"Bash({root}/host/.venv/bin/pytest *)",
            f"Bash({root}/host/.venv/bin/ruff check *)",
            FIX_TOOL)


def read_brief(root) -> tuple[str, str]:
    """`mission.read_brief`'s contract, for this agent's own brief."""
    return mission.read_brief(root, relpath=BRIEF_RELPATH, who=NAME)


def row_name(request: str, generated: str = "") -> str:
    """`READY_NAME` until it was given something, then what it is on."""
    request = " ".join(str(request or "").split())
    if not request:
        return READY_NAME
    source = " ".join(str(generated or "").split()) or request
    words = source.split()[:mission.TITLE_WORDS]
    return TITLE_PREFIX + " ".join(words).rstrip(" .,:;…")


def is_ours(text) -> bool:
    """Whether a turn is one of Dark Army's own openings."""
    return str(text or "").startswith((OPENING_INTRO, *LEGACY_INTROS))


# --- what Dark Army types to it ----------------------------------------------

WAKE_HEAD = "FACTORY from Dark Army"


def bottleneck_text(line: str) -> str:
    """The wake for a step that stays stuck."""
    return (f"{WAKE_HEAD}: {line}{FIND_OUT}End with a short report for "
            "the Chief Agent: what is stuck, the numbers, the cause and one "
            "proposed fix with what it should save. If the fix is small and "
            "your lane is open, start it with dark_army_factory_fix.")


def measured_text(line: str) -> str:
    """The wake for a fix whose result is in."""
    return (f"{WAKE_HEAD}: {line} If it did not help, take it back with "
            "dark_army_factory_fix, or say why it stays. End with one line "
            "for the Chief Agent.")


#: What marks the watch's own two lines (`is_watch_line`).
FIND_OUT = " Find out why. "
DAILY = f"{WAKE_HEAD}: daily report. "


def is_watch_line(text) -> bool:
    """A line the watch wrote by itself, asking for work or a report: no tab
    that opened itself is given one (`daemon_factory._delivery_untouched`)."""
    text = str(text or "")
    return text.startswith(DAILY) or FIND_OUT in text


def daily_text(line: str, projects=(), limit: int = 2000) -> str:
    """The daily round's line. Project lines go in whole while the text stays
    within `limit` (what is typed is cut there); the rest are counted."""
    text = (f"{DAILY}{line} Write at most six short lines "
            "for the Chief Agent: what flowed, what was stuck, what you "
            "changed and whether that helped.")
    projects, more = list(projects), 0
    if projects:
        counted = re.fullmatch(r"and (\d+) more", projects[-1])
        if counted:
            projects, more = projects[:-1], int(counted.group(1))
        text += " Then pass these project lines on as they stand, one each:"
    else:
        return text
    for kept in range(len(projects), -1, -1):
        parts = [f"({n}) {p}" for n, p in enumerate(projects[:kept], 1)]
        left = len(projects) - kept + more
        if left:
            parts.append(f"and {left} more")
        said = " ".join([text, *parts])
        if len(said) <= limit:
            break
    return said
