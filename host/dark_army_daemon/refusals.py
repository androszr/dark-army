"""The kind of a refusal, named once (`docs/transport-contract.md`, *A refusal
names its kind*).

The daemon answers 409 for every well-formed request it declines, in its own
words. Both clients need to know what to do next (merge and resend, offer
Retry, read as done, or just show the reason) without parsing sentences, so
`api_server` stamps one short code on every refusal body and both clients read
the code. This module is the one place sentences are sorted into kinds.

Pure and stdlib-only: it imports nothing from `daemon` or `api_server`, so
no import cycle is possible. Needles are literal lowercase substrings matched
against the lowercased sentence (a sentence with a card title inside still
matches); `tests/test_refusals.py` pins every needle to the constant it
stands for, so a reworded refusal fails a test instead of silently becoming
`other`. First match wins, so the order of `_TABLE` is part of the contract.
"""

from __future__ import annotations

#: The closed set, in the order `RefusalRecovery.codes` (Swift) repeats.
CODES = ("stale", "already", "gone", "busy", "plan_gate", "waiting_on_you",
         "setup", "not_allowed", "invalid", "other")

_TABLE: tuple[tuple[str, str], ...] = (
    # The card, question, check or close changed underneath the press.
    ("changed on the mac while you were editing", "stale"),
    ("that question has changed or is already answered", "stale"),
    ("that check has changed or is already cleared", "stale"),
    ("that close has changed or is already reviewed", "stale"),
    ("done changed while you were confirming", "stale"),
    ("not in backlog", "stale"),
    ("only a card in prep, backlog or in progress", "stale"),
    ("only a card in prep can be", "stale"),
    # The plan gate.
    ("this card has no plan yet", "plan_gate"),
    ("plan has changed since it was approved", "plan_gate"),
    # Busy right now: trying again later can work.
    ("that card was just started", "busy"),
    ("sessions are already starting", "busy"),
    ("another card in this project is already starting", "busy"),
    ("still preparing this card's own branch", "busy"),
    ("the terminal is not taking input right now", "busy"),
    ("already freeing space", "busy"),
    ("being refined", "busy"),
    ("close it, then start the card again", "busy"),
    # Already done: the thing asked for is so.
    ("that item has changed or is already gone", "already"),
    ("that item is not waiting on you", "already"),
    ("already being worked on", "already"),
    ("that check already has an outcome", "already"),
    ("lead agents tab is already closed", "already"),
    ("low priority was already switched on", "already"),
    # Gone.
    ("no such card", "gone"),
    ("no such epic", "gone"),
    # A waiting message that can no longer be cancelled or sent again.
    ("being typed now, so it cannot be cancelled", "gone"),
    ("that message is no longer waiting", "gone"),
    # Waiting on the person.
    ("waiting on your decision", "waiting_on_you"),
    ("waiting on a permission prompt", "waiting_on_you"),
    ("asking you a question", "waiting_on_you"),
    ("unsent words in that terminal's input box", "waiting_on_you"),
    # Needs setup.
    ("does not say which assistant", "setup"),
    (" is not installed on this mac", "setup"),
    ("does not know that place to open a terminal", "setup"),
    ("is not enrolled with dark army", "setup"),
    ("lead agents is not running", "setup"),
    ("did not start this session's terminal", "setup"),
    # Not allowed.
    ("still has a live run", "not_allowed"),
    ("away access has lapsed", "not_allowed"),
    ("the bot may not decide", "not_allowed"),
    ("codex process identity changed", "not_allowed"),
    ("does not own this session's terminal", "not_allowed"),
    # Bad input.
    ("type something first", "invalid"),
    ("too long for one line", "invalid"),
    ("priority must be a whole number", "invalid"),
    ("kind must be build, scout or goal", "invalid"),
)


def code_for(text) -> str:
    """The code for a refusal sentence; `other` for anything unmatched."""
    low = str(text or "").lower()
    if not low:
        return "other"
    for needle, code in _TABLE:
        if needle in low:
            return code
    return "other"
