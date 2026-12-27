"""Every mark the Mac's one-line card once carried is now a state of the card.

The line draws `CardStateRule`'s words, the rule the phone reads, instead of
a row of marks; a mark with no kind of its own names where it went.
Contract: `docs/panel-window-contract.md`, *A card says one state*.
"""

from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"
MAC = PANEL / "BoardCardView.swift"
RULE = PANEL / "CardStateRule.swift"

#: Each old mark and the kind that says it, or the reason no state does.
KINDS: dict = {
    "DECISION": ".needsAnswer",
    "MANUAL CHECK": ".check",
    "REVIEW": "Mark as read is in the card's list; the card window holds the close note",
    "NEEDS YOU": ".needsAnswer",
    "ENDED": ".stopped",
    "REFUSED": ".notStarted",
    "ATTENTION": "the card window's status, off the session's own warning",
    "STARTING": ".starting",
    "REFINING": ".planning",
    "WORKING": ".building",
    "AUTOPILOT": "the Autopilot page lists goals; the card window reads the goal's line",
    "QUEUED": ".inLine",
    "WAITS": ".waitsForCard",
}


def test_the_line_draws_the_state_and_no_marks():
    view = MAC.read_text()
    assert "lineMarks" not in view
    assert "reading.short" in view


def test_every_old_mark_has_a_state_or_a_stated_reason():
    rule = RULE.read_text()
    for mark, kind in KINDS.items():
        if kind.startswith("."):
            assert re.search(r"%s\b" % re.escape(kind), rule), mark
        else:
            assert len(kind) > 20, mark
