# host/tests/test_board_epics_pin.py
"""Epics on the Mac and the phone — the shared rule, byte-pinned.

`docs/epics.md`. The rule is tabled in
`panel/Tests/BobPanelTests/BoardEpicsTests.swift`; what this file pins is what
the Swift tests cannot see: that the phone's copy of `BoardEpics` is written
exactly as the panel's, that both board views ask it rather than re-derive,
that every static has a Swift test naming it, and that the panel draws no
tooltip on the heading.
"""

from __future__ import annotations

from pathlib import Path

from tests.swift_source import (
    block as _block, code as _code, read as _read, squashed as _squashed)

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"
RULE = PANEL / "BoardEpics.swift"
HEADING = PANEL / "EpicHeading.swift"
BOARD_VIEW = PANEL / "BoardView.swift"
PHONE_BOARD = ROOT / "ios" / "BobPhone" / "BoardView.swift"
SWIFT_TESTS = ROOT / "panel" / "Tests" / "BobPanelTests" / "BoardEpicsTests.swift"

ENUM = "enum BoardEpics {"

STATICS = (
    "static let groupedRows",
    "static let foldCap",
    "static func groups(_ row: String) -> Bool",
    "static func rank(_ raw: String) -> Int",
    "static func sections(_ cards: [Member], known: Set<String>) -> [Section]",
    "static func drawnFolded(_ epic: String, folds: Set<String>, searching: Bool) -> Bool",
    "static func toggled(_ folds: Set<String>, _ epic: String) -> Set<String>",
    "static func pruned(_ folds: Set<String>, known: Set<String>) -> Set<String>",
    "static func encode(joined folds: Set<String>) -> String",
    "static func decode(joined text: String) -> Set<String>",
    "static func countLine(title: String, count: Int) -> String",
    "static func hasEpics(_ sections: [Section]) -> Bool",
    "static func looseKey(_ row: String) -> String",
    "static let stageRows",
    "static func stageCounts(_ epic: String, cards: [(epic: String, row: String)]) -> [Int]",
    "static func tallyLine(stages: [Int], here: Int) -> String",
    "static func startWord(planned: Int, armed: Bool) -> String",
    "static let looseTitle",
)


def test_the_rule_is_pure_and_names_every_static():
    src = _read(RULE)
    block = _code(_block(src, ENUM))
    for needle in STATICS:
        assert needle in block, needle
    assert "import SwiftUI" not in _code(src)
    assert "BoardColumn" not in _code(src)


def test_the_phone_copy_is_written_exactly_as_the_panels():
    panel = _squashed(_block(_read(RULE), ENUM))
    phone = _squashed(_block(_read(PHONE_BOARD), ENUM))
    assert panel == phone


def test_both_board_views_ask_the_rule_and_re_derive_nothing():
    mac = _code(_read(BOARD_VIEW)) + _code(_read(PANEL / "BoardVisible.swift"))
    for needle in ("BoardEpics.sections(", "BoardEpics.drawnFolded(",
                   "BoardEpics.groups("):
        assert needle in mac, needle
    # The phone draws an epic as one row and no fold.
    stage = _code(_read(PHONE_BOARD.parent / "BoardStage.swift"))
    assert "BoardEpics.sections(" in stage and "BoardEpics.groups(" in stage
    board = _code(_read(PHONE_BOARD))
    assert "BoardEpics.stageCounts(" in board
    assert "BoardStageRule.sections(" in board


def test_every_static_has_a_swift_test_naming_it():
    tests = _read(SWIFT_TESTS)
    for needle in STATICS:
        name = needle.split("static ")[1].split(" ")[1].split("(")[0]
        assert f"BoardEpics.{name}" in tests, name
    assert tests.count("func test") >= 9


def test_the_epic_folds_have_their_own_habit_key_and_the_phone_has_none():
    placement = _code(_read(PANEL / "Placement.swift"))
    assert '"board_epic_folds"' in placement
    assert "boardEpicFolds()" in placement and "saveBoardEpicFolds(" in placement
    phone = _code(_read(PHONE_BOARD))
    assert '@AppStorage("board.epicFolds")' not in phone
    # A fold no longer rebuilds the row stack: the stack is eager, and the
    # rebuild threw its measured heights away and moved the reader
    # (13 Dec 2026).
    view = _code(_read(BOARD_VIEW))
    assert "epicFolds: state.epicFolds.sorted()" not in view
    assert "pinnedViews:" not in view


def test_the_heading_draws_no_tooltip_and_the_phone_adds_no_second_rule():
    assert ".help(" not in _code(_read(HEADING))
    project = (ROOT / "ios" / "BobPhone.xcodeproj" / "project.pbxproj").read_text()
    # The rule stays in `BoardView.swift`; an epic's page is its own file.
    assert "BoardEpics.swift" not in project


def test_a_row_with_epics_ends_in_the_loose_cards():
    """Loose cards never sit between epics: the rule gathers them at the end,
    the Mac under their own foldable heading, the phone after the epic rows."""
    mac = _code(_read(BOARD_VIEW))
    assert "BoardEpics.hasEpics(sections)" in mac
    assert "BoardEpics.looseKey(" in mac
    stage = _code(_read(PHONE_BOARD.parent / "BoardStage.swift"))
    assert "case .loose(let members):" in stage
    block = _code(_block(_read(RULE), ENUM))
    assert "loose.append(card.id)" in block
    assert "out.append(.loose(loose))" in block
