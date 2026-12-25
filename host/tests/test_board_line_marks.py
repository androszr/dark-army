"""The Mac's one-line card draws its marks in one order, and the phone's card
state has a kind for each of them.

Source pins over `BoardCardView.lineMarks` (Mac). The phone's Board draws the
card screen's own state words (`CardStateRule`) instead of a line of marks.
Contract: `docs/phone-contract.md`, *The Board shows one stage at a time*;
`docs/context-panel.md`, *The board draws one line per card*.
"""

from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
MAC = ROOT / "panel" / "Sources" / "BobPanel" / "BoardCardView.swift"
PHONE_RULE = ROOT / "ios" / "BobPhone" / "CardStateRule.swift"
MAC_DOC = ROOT / "docs" / "context-panel.md"

#: Each Mac mark and the phone's kind that says it; a mark the phone's Board
#: deliberately does not draw names its reason instead.
PHONE_KINDS: dict = {
    "DECISION": ".needsAnswer",
    "MANUAL CHECK": ".check",
    "REVIEW": ".ready",
    "NEEDS YOU": ".needsAnswer",
    "ENDED": ".stopped",
    "REFUSED": ".notStarted",
    "ATTENTION": "the card screen's Details, off the session's own warning",
    "STARTING": ".starting",
    "REFINING": ".planning",
    "WORKING": ".building",
    "AUTOPILOT": "the Autopilot page lists goals; a card says what its run does",
    "QUEUED": ".inLine",
    "WAITS": ".waitsForCard",
}


def _body(path: pathlib.Path, signature: str) -> str:
    src = path.read_text()
    start = src.index(signature)
    end = src.index("\n    }\n", start)
    return src[start:end]


def _mac() -> list[str]:
    return re.findall(r'out\.append\("([A-Z ]+)"\)', _body(MAC, "static func lineMarks("))


def test_needs_you_and_attention_sit_in_place_on_the_mac():
    seq = _mac()
    assert seq.index("REVIEW") < seq.index("NEEDS YOU") < seq.index("REFUSED")
    assert seq.index("REFUSED") < seq.index("ATTENTION")
    assert seq.index("ATTENTION") < seq.index("STARTING")


def test_docs_list_every_word():
    mac_doc = MAC_DOC.read_text()
    for word in _mac():
        assert word in mac_doc, word


def test_every_mac_mark_has_a_phone_state_or_a_stated_reason():
    kinds = PHONE_RULE.read_text()
    assert set(_mac()) == set(PHONE_KINDS), set(_mac()) ^ set(PHONE_KINDS)
    for mark, kind in PHONE_KINDS.items():
        if kind.startswith("."):
            # Named, whether said outright or through a conditional.
            assert re.search(r"%s\b" % re.escape(kind), kinds), mark
        else:
            assert len(kind) > 20, mark


def test_the_change_risk_word_holds_its_place_after_review_on_the_mac():
    """The label is appended by a variable, which `_mac` cannot see, so its
    place is pinned by the call that builds it."""
    call = "if let risk { out.append(risk) }"
    body = _body(MAC, "static func lineMarks(")
    assert (body.index('out.append("REVIEW")') < body.index(call)
            < body.index('out.append("NEEDS YOU")'))
    assert "ChangeRiskLabel.word(" in MAC.read_text()
