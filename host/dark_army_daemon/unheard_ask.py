"""The rule for a permission question Dark Army never heard of.

A command open for minutes with no program behind it *may* be waiting for the
person. Claude Code's own record has to say `permission prompt` as well; this
module judges the other half. Pure: open calls, the harness's direct children
and clocks in, a verdict and a sentence out. The daemon reads the files and
the process table (`docs/session-state-contract.md`, *A question Dark Army
never heard of*).

A thread is judged as a whole: the commands of one message run in turn, so one
program makes the thread's other open commands ones that only wait their turn.
"""
from __future__ import annotations

import os
import re
import time
from typing import NamedTuple, Optional

PROMPT = "permission prompt"
#: How long the command and the record have stood before the line shows.
SHOW_AFTER_SECONDS = 180
#: The least time between the first look and the one that shows it.
TWO_LOOKS_SECONDS = 10
#: How long a shown line outlives looks that could not read what they need.
UNREAD_KEEP_SECONDS = 30
#: A program tied to no command counts as work from this age.
UNTIED_AFTER_SECONDS = 10
COMMAND_CHARS = 48
#: Calls that never run a program of their own and never ask by themselves.
NOT_A_STEP = frozenset({"Agent", "Task", "AskUserQuestion"})

#: A child older than the thread's oldest open call by more than this is not
#: that call's: a server, an older background command.
_BEFORE_SECONDS = 2.0
_TIE_CHARS = 400
_NOISE = re.compile(r"[\s'\"\\]+")


class Step(NamedTuple):
    at: float
    name: str
    command: str


def steps(open_calls) -> "list[Step]":
    """One transcript's open calls (`background_watch._open_calls`) as steps.
    Calls in the background, without a time or in `NOT_A_STEP` are left out."""
    out: "list[Step]" = []
    for at, block in (open_calls or {}).values():
        name = str(block.get("name") or "")
        args = block.get("input")
        args = args if isinstance(args, dict) else {}
        if at is None or name in NOT_A_STEP or args.get("run_in_background"):
            continue
        command = args.get("command") if name == "Bash" else ""
        out.append(Step(at, name,
                        command if isinstance(command, str) else ""))
    return out


def _squash(text: str) -> str:
    return _NOISE.sub("", text)


def _child_text(argv) -> str:
    """The child's words to match a command in: what follows `eval` in the
    harness's shell line, so its own preamble ties nothing."""
    text = " ".join(argv or ())
    at = text.find("eval ")
    return _squash(text[at + 5:] if at >= 0 else text)


def _bystander(argv) -> bool:
    """`caffeinate`, the hook script and the channel server."""
    if not argv:
        return False
    if os.path.basename(argv[0]) == "caffeinate":
        return True
    words = list(argv[:2])
    if len(argv) > 2 and argv[1] == "-c":
        words = [argv[0], *[w.strip("'\"") for w in argv[2].split()[:1]]]
    return any(os.path.basename(w).startswith("dark-army-") for w in words)


def blocked(threads, children, now: float) -> list:
    """The threads with no program. `threads` are lists of `Step`-shaped
    `(at, name, command)`; `children` are `(started, argv)` of the harness's
    direct children, `argv` None where it could not be read."""
    words = [[w for w in (_squash(command)[:_TIE_CHARS]
                          for _at, _name, command in thread) if w]
             for thread in threads]
    texts = [(started, argv, _child_text(argv))
             for started, argv in children]
    out = []
    for index, thread in enumerate(threads):
        if not thread:
            continue
        first = min(step[0] for step in thread)
        others = [w for i, mine in enumerate(words) if i != index
                  for w in mine]
        for started, argv, text in texts:
            if started < first - _BEFORE_SECONDS:
                continue
            if any(word in text for word in words[index]):
                break
            if _bystander(argv) or any(word in text for word in others):
                continue
            if now - started >= UNTIED_AFTER_SECONDS:
                break
        else:
            out.append(thread)
    return out


def sentence(threads, since: float) -> str:
    """The line for the blocked threads. A clock time, not minutes, so the
    row does not change each minute."""
    open_steps = [step for thread in threads for step in thread]
    command: Optional[str] = None
    if len(open_steps) == 1:
        command = " ".join(open_steps[0][2].split())
    if command:
        if len(command) > COMMAND_CHARS:
            command = command[:COMMAND_CHARS - 1] + "…"
        what = f'"{command}"'
    elif len(open_steps) > 1:
        what = f"One of its {len(open_steps)} open steps"
    else:
        what = "A step"
    clock = time.strftime("%H:%M", time.localtime(since))
    return f"{what} may be waiting for you in its terminal, since {clock}."
