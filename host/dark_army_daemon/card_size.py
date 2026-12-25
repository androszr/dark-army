"""How big one card's plan may be (`docs/card-size.md`).

The rule and nothing else: the limits, the reader of a plan's text, the words a
card and a reply say, and the check of a split into stages. Pure, standard
library only, and the **only** place in the repository that holds a limit.

Run on one plan file it prints the two numbers and a verdict::

    python3 host/dark_army_daemon/card_size.py <plan>

exit 0 `ok`, 1 `too big`, 2 `cannot tell`.
"""
from __future__ import annotations

import math
import re
import sys
from dataclasses import dataclass
from typing import Optional

#: The most numbered things to build one card may hold.
MAX_STEPS = 8
#: The most characters the builder's instructions (`## Steps`) may hold.
MAX_STEP_CHARS = 14_000
#: The most stages one split may write.
MAX_STAGES = 6
#: A written reason to stay whole counts from this many characters.
MIN_REASON_CHARS = 20
#: How much of a reason the card draws.
MAX_REASON_SHOWN = 160
#: The longest split orders a reply carries.
MAX_ORDERS_CHARS = 1500

PLAIN_HEADING = "how i'll build it"
STEPS_HEADING = "steps"
ACCEPTANCE_HEADING = "acceptance criteria"

_STEP_LINE = re.compile(r"^\d+[.)] ")
_FENCE = re.compile(r"^\s{0,3}(```|~~~)")
_REASON_LINE = re.compile(r"^(?:-\s*)?\*\*One card because:\*\*\s*(.*)$")
_STAGE_LINE = re.compile(r"^(?:-\s*)?\*\*Stage:\*\*\s*(\d+)\s+of\s+(\d+)\b")
_SPLIT_LINE = re.compile(r"^(?:-\s*)?\*\*Split from:\*\*\s*(.*)$")
_NO_REASON = frozenset({"none", "n/a", "na", "-", "tbd", "todo"})


@dataclass(frozen=True)
class Size:
    """What one plan's text says. `steps` is `None` when the plain list is
    missing or cannot be read, and such a plan is never too big."""

    steps: Optional[int]
    chars: int
    reason: str = ""
    stage: int = 0
    stages: int = 0
    split_from: str = ""
    has_steps: bool = False
    has_acceptance: bool = False


def measure(text: str) -> Size:
    """Read a plan's text. Header lines count only before the first H2;
    headings and list lines inside a code fence do not count, and fenced
    lines are no part of either number."""
    header: list = []
    sections: dict = {}
    current: Optional[str] = None
    seen_h2 = False
    fence = ""
    for line in str(text or "").splitlines():
        mark = _FENCE.match(line)
        if mark:
            if not fence:
                fence = mark.group(1)
            elif mark.group(1) == fence:
                fence = ""
            continue
        if fence:
            continue
        if line.startswith("## "):
            seen_h2 = True
            name = line[3:].strip().lower().replace("’", "'")
            # The first section of a name is the one that counts.
            current = name if name not in sections else None
            if current is not None:
                sections[current] = []
            continue
        if not seen_h2:
            header.append(line.strip())
        elif current is not None:
            sections[current].append(line)

    listed = sum(1 for line in sections.get(PLAIN_HEADING, ())
                 if _STEP_LINE.match(line))
    body = "\n".join(sections.get(STEPS_HEADING, ())).strip()

    reason = ""
    stage = stages = 0
    split_from = ""
    for line in header:
        match = _REASON_LINE.match(line)
        if match and not reason:
            reason = _reason(match.group(1))
        match = _STAGE_LINE.match(line)
        if match and not stage:
            stage, stages = int(match.group(1)), int(match.group(2))
        match = _SPLIT_LINE.match(line)
        if match and not split_from:
            value = match.group(1).strip().strip("`").strip()
            if value.lower() not in _NO_REASON and not value.startswith("<"):
                split_from = value
    return Size(steps=listed or None, chars=len(body), reason=reason,
                stage=stage, stages=stages, split_from=split_from,
                has_steps=STEPS_HEADING in sections,
                has_acceptance=ACCEPTANCE_HEADING in sections)


def _reason(value: str) -> str:
    text = " ".join(str(value or "").split())
    if (len(text) < MIN_REASON_CHARS or text.lower().rstrip(".") in _NO_REASON
            or (text.startswith("<") and text.endswith(">"))):
        return ""
    return text


def over(size: Optional[Size]) -> bool:
    """Whether the plan is over a limit. A list nobody can read is not."""
    if size is None or size.steps is None:
        return False
    return size.steps > MAX_STEPS or size.chars > MAX_STEP_CHARS


def too_big(size: Optional[Size]) -> bool:
    """Over a limit with no written reason to stay whole."""
    return over(size) and not size.reason


def trigger(size: Size) -> str:
    """Which limit: `steps`, `text` or `both`."""
    by_steps = (size.steps or 0) > MAX_STEPS
    by_text = size.chars > MAX_STEP_CHARS
    if by_steps and by_text:
        return "both"
    return "steps" if by_steps else "text"


def fewest(size: Size) -> int:
    """The fewest stages that could each be under both limits."""
    return max(2, math.ceil((size.steps or 0) / MAX_STEPS),
               math.ceil(size.chars / MAX_STEP_CHARS))


def _numbers(size: Size) -> str:
    if (size.steps or 0) > MAX_STEPS:
        return (f"{size.steps} things to build, and the limit is "
                f"{MAX_STEPS}")
    return (f"its instructions are {size.chars:,} characters, and the limit "
            f"is {MAX_STEP_CHARS:,}")


def card_line(size: Optional[Size]) -> str:
    """The card's own words, or `""`. Holds no clock. None of these may open
    with a refusal prefix the clients match."""
    if size is None:
        return ""
    if over(size):
        if not size.reason:
            return f"Too big for one card: {_numbers(size)}."
        reason = size.reason
        if len(reason) > MAX_REASON_SHOWN:
            reason = reason[:MAX_REASON_SHOWN - 1].rstrip() + "…"
        return f"Kept as one card: {reason.rstrip('.')}."
    if size.stage and size.stages:
        return f"Stage {size.stage} of {size.stages}."
    return ""


def _allowed_counts(size: Size) -> tuple:
    low = fewest(size)
    return low, max(low, min(low + 1, MAX_STAGES))


def split_orders(size: Size, plan_path: str, *,
                 tool: str = "dark_army_split_card") -> str:
    """What the agent that filed a too-big plan is told, under
    `MAX_ORDERS_CHARS`. `tool=""` leaves out the split call, for a route
    that is filed again instead."""
    if fewest(size) > MAX_STAGES:
        return _unsplittable_orders(size, tool)
    low, high = _allowed_counts(size)
    count = str(low) if low == high else f"{low} to {high}"
    lines = [
        f"This plan is too big for one card: {_numbers(size)}. Split it now.",
        f"- Write {count} plan files beside it, each from the project's own "
        "plan form.",
        "- Each stage is complete, working and mergeable alone, with at most "
        f"{MAX_STEPS} things to build and {MAX_STEP_CHARS:,} characters "
        "under `## Steps`.",
        "- Each has the header lines `- **Stage:** N of M` and "
        f"`- **Split from:** {str(plan_path)[:300]}`, and its own success "
        "criterion.",
        "- The first keeps the whole plan's `Depends on:`; every other names "
        "the stage before it by its exact title there.",
        "- `Supersedes:` goes on the last one. Drop nothing from the whole "
        "plan.",
    ]
    if tool:
        lines.append(
            f"- Then call {tool} once with all of them, in order (title, "
            "summary, plan).")
    lines.append(
        "If the change truly cannot work in parts, add `- **One card "
        "because:** <reason>` to the plan's header instead, and do nothing "
        "more.")
    return "\n".join(lines)


def _unsplittable_orders(size: Size, tool: str) -> str:
    """For a plan `MAX_STAGES` stages cannot hold: orders that can be met."""
    most = MAX_STAGES * MAX_STEPS
    longest = MAX_STAGES * MAX_STEP_CHARS
    if not tool:
        how = "write it as several smaller steps of the route"
    else:
        how = (f"cut its scope: edit the plan down to at most {most} things "
               f"to build and {longest:,} characters under `## Steps` (file "
               "what you cut as follow-up cards), then split what is left "
               f"and call {tool}")
    return (f"This plan is too big even for {MAX_STAGES} stages: "
            f"{_numbers(size)}. Either {how}, or add `- **One card because:** "
            "<reason>` to the plan's header.")


def check_stages(whole: Size, stages: list) -> str:
    """`""`, or why these stages do not split `whole`. `stages` is one `Size`
    per stage, in order (`None` for one that cannot be read)."""
    if fewest(whole) > MAX_STAGES:
        return (f"the whole plan is too big even for {MAX_STAGES} stages: cut "
                "it down first, or give it a written reason")
    low, high = _allowed_counts(whole)
    if not low <= len(stages) <= high:
        wanted = str(low) if low == high else f"{low} to {high}"
        return (f"this plan splits into {wanted} stages, and you sent "
                f"{len(stages)}")
    total = 0
    count = len(stages)
    for place, size in enumerate(stages, 1):
        if size is None or size.steps is None:
            return (f"stage {place} has no numbered list under "
                    "`## How I'll build it` that can be read")
        if over(size):
            return f"stage {place} is still too big: {_numbers(size)}"
        if (size.stage, size.stages) != (place, count):
            return (f"stage {place} needs the header line "
                    f"`- **Stage:** {place} of {count}`")
        if not size.has_steps or not size.has_acceptance:
            return (f"stage {place} needs `## Steps` and "
                    "`## Acceptance criteria`")
        total += size.steps
    if total < (whole.steps or 0):
        return (f"the stages hold {total} things to build and the whole plan "
                f"holds {whole.steps}: nothing may be dropped")
    return ""


def main(argv: list) -> int:
    if len(argv) != 1:
        print("usage: card_size.py <plan>", file=sys.stderr)
        return 2
    try:
        with open(argv[0], "r", encoding="utf-8") as handle:
            size = measure(handle.read())
    except (OSError, UnicodeError) as exc:
        print(f"cannot tell: {exc}")
        return 2
    steps = "?" if size.steps is None else str(size.steps)
    verdict, code = (("cannot tell", 2) if size.steps is None
                     else ("too big", 1) if too_big(size) else ("ok", 0))
    print(f"{steps} things to build, {size.chars:,} characters of steps: "
          f"{verdict}")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
