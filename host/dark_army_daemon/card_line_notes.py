"""Notes a person leaves on the changed lines of a card's own diff
(`docs/card-worktrees.md`, *Notes on changed lines*).

Pure: bounds, the cleaning of what arrived on the wire, the one typed line, the
block that rides a Start's prompt, and every sentence a person reads. No I/O
and no import of the daemon or of any typing module: the live path goes through
`message_card` alone, and this module has no route to a terminal.
"""
from __future__ import annotations

import re

MAX_NOTES = 20
MAX_NOTE_CHARS = 500
MAX_PATH_CHARS = 300
MAX_LINE = 1_000_000
#: Notes waiting for a card's next run, all senders together.
MAX_WAITING = 40
#: A waiting note older than this is dropped at the next open.
WAITING_DAYS = 30
SIDES = ("new", "old")

_TIP = re.compile(r"^[0-9a-f]{7,40}$")

EMPTY_REFUSAL = "There are no notes to send."
TOO_MANY_REFUSAL = (f"Send at most {MAX_NOTES} notes at once; send the rest "
                    "in another press.")
BAD_NOTE_REFUSAL = ("A note was not in a shape Dark Army can use: each needs "
                    "a file, a line number and some words, with no control "
                    "characters.")
NO_BRANCH_REFUSAL = "This card has no branch of its own to leave notes on."
TOO_LONG_FOR_ONE_MESSAGE_REFUSAL = (
    "These notes are too long for one message to the agent; send fewer at "
    "once. Nothing was sent.")
WAITING_FULL_REFUSAL = (
    f"This card already has {MAX_WAITING} notes waiting for its next run; "
    "start the card first, then send more.")
QUEUED_NOTE = "Nobody is working this card; the notes will go with its next run."


def queued_thread_note(count: int) -> str:
    """The card thread's line when notes are held for the next run."""
    noun = "note is" if count == 1 else "notes are"
    return (f"{count} review {noun} waiting for this card's next run. "
            "They go with its instructions when the card is started again.")


def delivered_thread_note(count: int) -> str:
    """The card thread's line when a Start carried the held notes."""
    noun = "note" if count == 1 else "notes"
    return f"{count} waiting review {noun} went to this card's new run."


def _control(text: str) -> bool:
    return any(ord(c) < 32 or ord(c) == 127 for c in text)


def clean(notes, tip) -> tuple:
    """`(notes, "")` for notes fit to send, `([], refusal)` otherwise.

    Each kept note is `{path, side, line, text, tip}`; order is kept and the
    words are collapsed to one line. A note's own `tip` is used when it is a
    valid commit id, otherwise the request's `tip`.
    """
    if not isinstance(notes, list) or not notes:
        return [], EMPTY_REFUSAL
    if len(notes) > MAX_NOTES:
        return [], TOO_MANY_REFUSAL
    base = str(tip or "").strip().lower() if isinstance(tip, str) else ""
    if not _TIP.match(base):
        return [], BAD_NOTE_REFUSAL
    out = []
    for item in notes:
        if not isinstance(item, dict):
            return [], BAD_NOTE_REFUSAL
        path = item.get("path")
        if (not isinstance(path, str) or not path or len(path) > MAX_PATH_CHARS
                or _control(path) or path.startswith("/")
                or ".." in path.split("/")):
            return [], BAD_NOTE_REFUSAL
        side = item.get("side")
        if side not in SIDES:
            return [], BAD_NOTE_REFUSAL
        line = item.get("line")
        if (not isinstance(line, int) or isinstance(line, bool)
                or not 1 <= line <= MAX_LINE):
            return [], BAD_NOTE_REFUSAL
        text = item.get("text")
        if not isinstance(text, str):
            return [], BAD_NOTE_REFUSAL
        text = " ".join(text.split())
        if not text or len(text) > MAX_NOTE_CHARS or _control(text):
            return [], BAD_NOTE_REFUSAL
        own = item.get("tip")
        own = own.strip().lower() if isinstance(own, str) else ""
        out.append({"path": path, "side": side, "line": line, "text": text,
                    "tip": own if _TIP.match(own) else base})
    return out, ""


def location(note: dict) -> str:
    """`host/x.py:42` for a line of the new file, `host/x.py (removed line
    10)` for one the change took away."""
    if note.get("side") == "old":
        return f"{note['path']} (removed line {note['line']})"
    return f"{note['path']}:{note['line']}"


def _tips(notes: list) -> set:
    return {str(n.get("tip") or "") for n in notes}


def _entries(notes: list) -> tuple:
    """`(head_tip, entries)`: the one commit every note names, or `""` and
    each entry carrying its own `(at <sha8>)`."""
    tips = _tips(notes)
    shared = next(iter(tips)) if len(tips) == 1 else ""
    entries = []
    for n in notes:
        where = location(n)
        if not shared and n.get("tip"):
            where += f" (at {str(n['tip'])[:8]})"
        entries.append(f"{where} — {n['text']}")
    return shared, entries


def compose_line(notes: list) -> str:
    """The one line typed to a live agent."""
    shared, entries = _entries(notes)
    head = "Review notes on your changes"
    if shared:
        head += f" (commit {shared[:8]})"
    return f"{head}, please address each: " + "; ".join(entries)


def prompt_block(notes: list) -> str:
    """The block appended to a Start's prompt; `""` for no notes."""
    if not notes:
        return ""
    shared, entries = _entries(notes)
    head = "\n\nReview notes on this card's changes, left by the person; address each one"
    if shared:
        head += f" (commit {shared[:8]})"
    return head + ":\n" + "\n".join(f"- {e}" for e in entries)
