"""Conservative readers for assistant permission dialogs in hosted terminals.

Each choice is checked against the screen at press time. A changed layout
returns ``None`` so Dark Army leaves the decision to the terminal.
"""

from __future__ import annotations

import re
from typing import Optional

from .vtgrid import char_width


# Older Grok's label, then 1.0.116's (recorded live, 26 Dec 2026).
GROK_ALLOW_ONCE = ("Allow once", "Yes, proceed")
GROK_REJECT_ONCE = ("Reject once", "No, reject (type to add feedback)")
CODEX_YES_ONCE = "Yes, just this once"
CODEX_NO = "No, and tell Codex what to do differently"

# Grok 1.0.116 draws `┃  3 (●) Yes, proceed`: a rule on the left and a radio
# mark after the digit. Digits are not consecutive there (1, 3, 4, 5).
_GROK_ROW = re.compile(
    r"^\s*(?:┃\s*)?(?:[>❯›]\s*)?([1-9])(?:[.)]|\s)\s*(?:\([●○]\)\s*)?(.*?)\s*$")


def grok_choice(lines, verdict: str) -> Optional[str]:
    """The digit on exactly one once-only Grok row, or ``None``.

    ``lines`` is the screen as `vtgrid.Screen.text()` gives it — a list of
    rows — or one string of them."""
    if verdict not in ("allow", "deny"):
        return None
    if isinstance(lines, str):
        lines = lines.splitlines()
    rows: list[tuple[int, str, str]] = []
    for at, line in enumerate(lines):
        match = _GROK_ROW.match(line)
        if match:
            rows.append((at, match.group(1), match.group(2).strip().casefold()))
    # Both once-only rows of one layout, each exactly once. 1.0.116 draws them
    # on neighbouring lines, so words elsewhere on the screen that happen to
    # spell one ("2. Yes, proceed" in a reply) never complete a pair.
    pairs = []
    for allow, deny in zip(GROK_ALLOW_ONCE, GROK_REJECT_ONCE):
        yes = [r for r in rows if r[2] == allow.casefold()]
        no = [r for r in rows if r[2] == deny.casefold()]
        if not yes and not no:
            continue
        if len(yes) != 1 or len(no) != 1:
            return None
        if allow == "Yes, proceed" and no[0][0] != yes[0][0] + 1:
            return None
        pairs.append((yes[0][1], no[0][1]))
    if len(pairs) != 1:
        return None
    digit = pairs[0][0 if verdict == "allow" else 1]
    if len([1 for _, row_digit, _ in rows if row_digit == digit]) != 1:
        return None
    return digit


# --- the command in the Grok dialog ------------------------------------------
#
# Recorded from live 1.0.116 and 1.0.122 sessions by
# `tools/permission_dialog_record.py`; the screens are under
# `tests/fixtures/permission_dialogs/`. The command stands under the `›`
# description on `┃  │ ` rows; a row Grok wrapped itself starts `┃  ┆`, and a
# hidden rest is marked `… Ctrl+F to expand`.

#: What Grok draws where it left text out.
GROK_CUT_MARKS = ("\u2026", "Ctrl+F to expand")
#: Columns a 1.0.116 command row never uses: the rail and its padding on the
#: left, the margin on the right (109 characters at 120 columns).
GROK_ROW_CHROME = 11

_GROK_DESCRIPTION = re.compile(r"^\s*┃  ›  ")
_GROK_COMMAND = re.compile(r"^\s*┃  (?:│(?: (.*))?|(┆).*)$")
_GROK_HIDDEN = re.compile(r"^\s*┃  \u2026 Ctrl\+F to expand$")
#: All that may stand between the command and the allow row.
_GROK_AFTER_COMMAND = re.compile(
    r"^\s*┃(?:\s*|  e edit pattern|  [←→] (?:widen|narrow) scope"
    r"|  [1-9] \([●○]\) .*)$")


def grok_command(lines, cols: int) -> tuple[str, str]:
    """``(command, "")`` for the one command the 1.0.116 dialog shows whole,
    else ``("", why)``: ``no_dialog``, ``cut``, ``several`` or ``unclear``.

    Only the block of ``┃`` rows that ends at the allow row is read, so the
    same words anywhere else on the screen never count. A command over more
    than one row is refused: a row cannot say for certain where it broke."""
    if isinstance(lines, str):
        lines = lines.splitlines()
    if grok_choice(lines, "allow") is None:
        return "", "no_dialog"
    allow_rows = []
    for at, line in enumerate(lines):
        match = _GROK_ROW.match(line)
        if (match and match.group(2).strip().casefold()
                == GROK_ALLOW_ONCE[1].casefold()):
            allow_rows.append(at)
    if len(allow_rows) != 1:
        return "", "no_dialog"
    start = allow_rows[0]
    while start and lines[start - 1].lstrip().startswith("┃"):
        start -= 1
    block = lines[start:allow_rows[0]]
    described = [at for at, line in enumerate(block)
                 if _GROK_DESCRIPTION.match(line)]
    if len(described) != 1:
        return "", "no_dialog"
    run = []
    for line in block[described[0] + 1:]:
        match = _GROK_COMMAND.match(line)
        if not match:
            break
        run.append(match)
    if not run:
        return "", "no_dialog"
    after = block[described[0] + 1 + len(run):]
    if (any(mark in match.string for match in run for mark in GROK_CUT_MARKS)
            or any(_GROK_HIDDEN.match(line) for line in after)):
        return "", "cut"
    if len(run) > 1 or run[0].group(2):
        return "", "several"
    if not all(_GROK_AFTER_COMMAND.match(line) for line in after):
        return "", "no_dialog"
    command = run[0].group(1) or ""
    if (not command or not command.isprintable() or command.endswith("\\")
            or sum(map(char_width, command)) >= cols - GROK_ROW_CHROME):
        return "", "unclear"
    return command, ""


def codex_choice(lines: str, verdict: str) -> Optional[str]:
    """Reserved for the SERIAL branch, which needs its own recorded fixture."""
    return None


# --- Claude Code's pick-one question: the free-text row ----------------------
#
# The installed client (2.1.352) labels the free-text row of a one-question
# pick-one dialog `Type something else`. Its key handler is a compiled binary
# that was not read, so Dark Army never models the keys: it steps Down and
# reads the screen after each step (`daemon._type_answer_burst`). A changed
# layout reads `None` and nothing is typed. The fixtures under
# `tests/fixtures/ask_own_words/` pin the reader.
CLAUDE_OWN_WORDS_LABELS = ("Type something",)

_CLAUDE_ROW = re.compile(r"^\s*(?:([>❯›])\s*)?(?:\d{1,2}[.)]\s*)?(\S.*?)\s*$")


def _screen_lines(lines) -> list:
    if isinstance(lines, str):
        lines = lines.splitlines()
    return [line for line in lines if not str(line).lstrip().startswith("# claude")]


def claude_own_words_row(lines) -> Optional[bool]:
    """Whether the free-text row is focused: ``True`` focused, ``False``
    shown but not focused, ``None`` when there is not exactly one such row
    (no dialog, a changed layout, or words already typed into the row, which
    then shows the person's text instead of its label)."""
    found: list[bool] = []
    for line in _screen_lines(lines):
        match = _CLAUDE_ROW.match(str(line))
        if not match:
            continue
        label = match.group(2)
        if any(label.casefold().startswith(w.casefold())
               for w in CLAUDE_OWN_WORDS_LABELS):
            found.append(bool(match.group(1)))
    if len(found) != 1:
        return None
    return found[0]


def _squash(text: str) -> str:
    return " ".join(str(text).split())


def claude_own_words_typed(lines, text: str) -> bool:
    """True when exactly one focused row shows the start of ``text``."""
    probe = _squash(text)[:24]
    if not probe:
        return False
    hits = 0
    for line in _screen_lines(lines):
        match = _CLAUDE_ROW.match(str(line))
        if match and match.group(1) and probe in _squash(match.group(2)):
            hits += 1
    return hits == 1
