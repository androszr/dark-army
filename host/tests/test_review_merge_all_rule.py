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
PHONE_PROJECT = ROOT / "ios" / "BobPhone.xcodeproj" / "project.pbxproj"
ENUM = "enum ReviewMergeAll {"


def _from_enum(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    assert ENUM in text, path
    return text[text.index(ENUM):]


def test_the_two_copies_are_byte_equal():
    assert _from_enum(PANEL_RULE) == _from_enum(PHONE_RULE)


def test_both_surfaces_draw_through_the_rule():
    for view in (PANEL_VIEW, PHONE_VIEW):
        code = view.read_text(encoding="utf-8")
        for needle in ("ReviewMergeAll.ids(", "ReviewMergeAll.progress(",
                       "ReviewMergeAll.progressLine(", "ReviewMergeAll.label("):
            assert needle in code, (view.name, needle)


def test_the_phone_compiles_the_rule_and_arms_it_in_its_own_slot():
    assert "ReviewMergeAll.swift in Sources" in PHONE_PROJECT.read_text()
    arm = (ROOT / "ios" / "BobPhone" / "Arm.swift").read_text()
    for needle in ("case reviewMergeAll",
                   "case .reviewMergeAll: reviewMergeAll = id",
                   "case .reviewMergeAll: armed = reviewMergeAll"):
        assert needle in arm, needle
    assert arm.count("reviewMergeAll = nil") == 2   # arm and disarm clear it
    phone = PHONE_VIEW.read_text(encoding="utf-8")
    assert "arm.confirm(.reviewMergeAll, id: key)" in phone
    assert "PhoneActions.boardReviewMerge" in phone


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
    they stayed under the Done row until the next press (29 Nov 2026). Both
    surfaces clear them after the rule's hold, unless a newer press replaced
    them in the meantime."""
    assert "static let refusalsHoldSeconds: UInt64 = 12" in _from_enum(PANEL_RULE)
    for view, prefix in ((PANEL_VIEW, "state."), (PHONE_VIEW, "")):
        code = view.read_text(encoding="utf-8")
        assert "ReviewMergeAll.refusalsHoldSeconds * 1_000_000_000" in code, view.name
        assert f"if {prefix}reviewMergeAllRefusals == refused {{" in code, view.name
        assert f"{prefix}reviewMergeAllRefusals = []\n            }}" in code, view.name
