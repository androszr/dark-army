"""The one line that asks for the "Work in hand" card (`work_in_hand.py`,
`docs/comm-composer.md`). Alone in its own module so `session_stats` can read
it without importing the board."""

import re

WORK_MARK = "<!-- dark-army:work -->"
#: The mark alone on its own line.
WORK_LINE_RE = re.compile(r"(?m)^[ \t]*" + re.escape(WORK_MARK) + r"[ \t]*$")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")


def split_work(text: str):
    """The words without the mark when it stands alone on a line outside a
    code fence, else None."""
    words = str(text or "")
    if WORK_MARK not in words:
        return None
    kept, found, fence = [], False, ""
    for line in words.split("\n"):
        opened = _FENCE_RE.match(line)
        if opened:
            mark = opened.group(1)
            fence = "" if fence == mark else (fence or mark)
        elif not fence and line.strip() == WORK_MARK:
            found = True
            continue
        kept.append(line)
    return "\n".join(kept).strip() if found else None
