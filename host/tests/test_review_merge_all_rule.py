"""Review & merge all — the pinned pair.

`ReviewMergeAll` is one rule the Mac's board and the phone's Done page read:
which cards one press reaches, the button's words and how far a press has
come. Its two copies — `panel/Sources/BobPanel/ReviewMergeAll.swift` and
`ios/BobPhone/ReviewMergeAll.swift` — are byte-equal from
`enum ReviewMergeAll {` down, and both surfaces draw through it.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PANEL_RULE = ROOT / "panel" / "Sources" / "BobPanel" / "ReviewMergeAll.swift"
PHONE_RULE = ROOT / "ios" / "BobPhone" / "ReviewMergeAll.swift"
PANEL_VIEW = ROOT / "panel" / "Sources" / "BobPanel" / "BoardView.swift"
PHONE_VIEW = ROOT / "ios" / "BobPhone" / "BoardView.swift"
ENUM = "enum ReviewMergeAll {"


def _from_enum(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    assert ENUM in text, path
    return text[text.index(ENUM):]


def test_the_two_copies_are_byte_equal():
    assert _from_enum(PANEL_RULE) == _from_enum(PHONE_RULE)


def test_both_surfaces_draw_through_the_rule():
    mac = PANEL_VIEW.read_text(encoding="utf-8")
    for needle in ("ReviewMergeAll.ids(", "ReviewMergeAll.progress(",
                   "ReviewMergeAll.progressLine(", "ReviewMergeAll.label("):
        assert needle in mac, needle
    # The phone takes the reach from the rule; what came of the press is
    # `MergeRunRule`'s card, which stays until it is closed.
    assert "ReviewMergeAll.ids(" in PHONE_VIEW.read_text(encoding="utf-8")
    # A card the Mac holds in line is offered Review & merge by neither
    # Merge all, the row, the swipe nor Quick decisions.
    assert "CardStateRule.offersReviewMerge(" in _from_enum(PHONE_RULE)
    phone = PHONE_VIEW.read_text(encoding="utf-8")
    shows = phone.split("func showsReviewMerge(", 1)[1].split("\n    }\n", 1)[0]
    assert "CardStateRule.offersReviewMerge(card)" in shows
    assert "CardStateRule.offersReviewMerge(card)" in (
        ROOT / "ios" / "BobPhone" / "QuickDecisions.swift").read_text(encoding="utf-8")


def test_the_phone_holds_the_press_with_undo_and_keeps_the_result():
    arm = (ROOT / "ios" / "BobPhone" / "Arm.swift").read_text()
    assert "reviewMergeAll" not in arm
    select = (ROOT / "ios" / "BobPhone" / "BoardSelectView.swift").read_text()
    merge = select.split("static func merge(", 1)[1].split("\n    }\n", 1)[0]
    assert merge.index("await hold(") < merge.index("PhoneActions.boardReviewMerge")
    assert 'all ? "board:mergeall:' in select
    # One queued press a card, never a loop of awaited sends.
    assert "client.enqueueHeld(action: PhoneActions.boardReviewMerge" in merge
    assert "await client.post(" not in merge
    assert "keepRun(accepted, client: client)" in merge
    assert "MergeRunRule.encode(run)" in select
    assert "@AppStorage(MergeRunRule.key)" in PHONE_VIEW.read_text(encoding="utf-8")


def test_the_mac_keeps_the_press_on_the_board_state_not_the_view():
    """The Done row's heading sits in a lazy stack that redraws only on the
    board state's changes (`BoardRowRedraw`): a press kept in the view's own
    `@State` never dimmed the button nor drew the "x of y" line (28 Nov 2026)."""
    view = PANEL_VIEW.read_text(encoding="utf-8")
    assert "@State private var reviewMergeAll" not in view
    state = (ROOT / "panel" / "Sources" / "BobPanel" / "BoardState.swift").read_text()
    for name in ("reviewMergeAllArmed", "reviewMergeAllSending",
                 "reviewMergeAllBatch", "reviewMergeAllSeenBusy",
                 "reviewMergeAllRefusedIds", "reviewMergeAllRefusals"):
        assert f"@Published var {name}" in state, name
        assert f"state.{name}" in view, name


def test_refusal_lines_fade_on_their_own():
    """The lines a press was turned away with are news, not a standing state:
    they stayed under the Done row until the next press (29 Nov 2026). The
    Mac clears them after the rule's hold; the phone's result card stays
    until its own close button (the Board redesign's signed-off drawing)."""
    assert "static let refusalsHoldSeconds: UInt64 = 12" in _from_enum(PANEL_RULE)
    code = PANEL_VIEW.read_text(encoding="utf-8")
    assert "ReviewMergeAll.refusalsHoldSeconds * 1_000_000_000" in code
    assert "if state.reviewMergeAllRefusals == refused {" in code
    assert "state.reviewMergeAllRefusals = []\n            }" in code
    phone = PHONE_VIEW.read_text(encoding="utf-8")
    assert 'mergeRun = ""' in phone
