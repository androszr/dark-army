"""What a person wants changed on a reopened card: the pure rules.

`docs/card-worktrees.md`, *Reopening with what to change*. Imports nothing of
the daemon, so `board.py`, `dispatch.py` and `daemon_board.py` share one rule.
The words are the person's: cleaned of control characters, refused rather than
cut when too long, and never in the diary, a log line or analytics.
"""
from __future__ import annotations

import unicodedata

#: The longest words accepted. `AnotherPass.maxChars` (Swift) matches. The bound
#: is the card's thread note, the only record of the words once a Start has
#: taken them: `len(thread_note(words))` must fit `board.MAX_MESSAGE_CHARS`
#: (4000) or the note silently loses the tail.
MAX_CHARS = 3900

TOO_LONG_REFUSAL = f"what should change is longer than {MAX_CHARS} characters"

#: Words sent to a card that stays in Done.
DONE_REFUSAL = "this card is in Done — reopen it to say what should change"

#: The head of `block`, so a test and a reader can find it.
BLOCK_HEAD = "What the person wants changed — this run's job:"


def clean(text) -> tuple:
    """``(words, refusal)``. CRLF becomes a newline, every other control
    character except newline becomes a space (a NUL in an argv would fail the
    launch), outer whitespace is stripped. Over the limit is refused in words,
    never cut. Empty is legal and clears."""
    words = str(text or "").replace("\r\n", "\n")
    words = "".join(
        " " if ch != "\n" and unicodedata.category(ch) in ("Cc", "Cs") else ch
        for ch in words).strip()
    if len(words) > MAX_CHARS:
        return "", TOO_LONG_REFUSAL
    return words, ""


def _orders(card: dict) -> str:
    kind = str(card.get("kind") or "")
    if kind == "scout":
        report = str(card.get("report_path") or "").strip()
        where = f" ({report})" if report else ""
        return (f"An earlier report exists{where}. Answer these words and "
                "attach a new report.")
    if kind == "goal":
        return ("First write these words into the goal's progress.md, so a "
                "later pilot reads them, then act on them.")
    if str(card.get("plan_path") or "").strip():
        return ("These words come before everything above. Where the plan is "
                "already built, do not build it again: read the plan and the "
                "code it left, then make this change. Where these words and "
                "the plan disagree, the words win, and your report says so.")
    return ("The instructions above may already be done. These words are the "
            "job.")


def block(card: dict) -> str:
    """The block appended to a run's opening prompt, or `""` when the card
    carries no words (its argv is then byte-identical to before)."""
    card = card or {}
    words = str(card.get("change_request") or "").strip()
    if not words:
        return ""
    return f"\n\n{BLOCK_HEAD}\n{words}\n\n{_orders(card)}"


def thread_note(words: str) -> str:
    """The card-thread note written once a Start has taken the words."""
    return f"This run was asked to change: {words}"
