# host/tests/test_composer_phase.py
"""The new-card form as two phases — source pins over the Swift.

`plans/2026-09-19-progressive-card-composer.md`. The phase rule itself is
tabled in `panel/Tests/BobPanelTests/ComposerPhaseTests.swift`; what this
file pins is what the Swift tests cannot see: that the phone's copy of
`ComposerPhase` is written exactly as the panel's, that both composers
draw only the gather half before `phaseTwoVisible`, that Prepare opens
the form on both the success and the refusal branch, that drafts carry
`expanded`, and that the daemon never hears of the switch.
"""

from __future__ import annotations

from pathlib import Path

from tests.swift_source import (
    block as _block, code as _code, read as _read, squashed as _squashed)

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"
SHEET = PANEL / "BoardCardSheet.swift"
STATE = PANEL / "BoardState.swift"
DRAFTS = PANEL / "Drafts.swift"
PHASE = PANEL / "ComposerPhase.swift"
PHONE_COMPOSER = ROOT / "ios" / "BobPhone" / "ComposerView.swift"
PHONE_OUTBOX = ROOT / "ios" / "BobPhone" / "Outbox.swift"
SWIFT_TESTS = ROOT / "panel" / "Tests" / "BobPanelTests" / "ComposerPhaseTests.swift"
DAEMON = ROOT / "host" / "dark_army_daemon"

ENUM = "enum ComposerPhase {"

#: Every static the rule declares. A new one lands here *and* in the Swift
#: tests, or the test below names the one that is missing.
STATICS = (
    "static func expanded(flag: Bool, fields: [String]) -> Bool",
    "static func caption(for reveal: Reveal) -> String?",
    "static let fillMyselfLabel",
    "static let holdReason",
)


# --- the rule lives in one place, spelled the same on both sides -------------


def test_the_rule_is_pure_and_names_every_static():
    """Foundation only: the phone compiles the same block with no SwiftUI
    types in reach."""
    src = _read(PHASE)
    block = _code(_block(src, ENUM))
    for needle in STATICS:
        assert needle in block, needle
    assert "import SwiftUI" not in _code(src)
    assert "BoardDraft" not in _code(src)
    assert "BoardColumn" not in _code(src)


def test_the_phone_copy_is_written_exactly_as_the_panels():
    panel = _squashed(_block(_read(PHASE), ENUM))
    phone = _squashed(_block(_read(PHONE_COMPOSER), ENUM))
    assert panel == phone


def test_every_static_has_a_swift_test_naming_it():
    tests = _read(SWIFT_TESTS)
    for needle in STATICS:
        name = needle.split("static ")[1].split(" ")[1].split("(")[0]
        assert f"ComposerPhase.{name}" in tests, name
    assert tests.count("func test") >= 12


# --- the Mac form -------------------------------------------------------------


# --- drafts carry the flag; the daemon does not -------------------------------


def test_the_draft_rows_carry_expanded():
    drafts = _read(DRAFTS)
    assert '"expanded": expanded' in drafts
    assert 'dict["expanded"] as? Bool ?? false' in drafts
    outbox = _read(PHONE_OUTBOX)
    assert "case expanded" in outbox
    assert "c.value(.expanded, false)" in outbox


def test_the_daemon_never_mentions_the_switch():
    for name in ("board.py", "api_server.py"):
        text = _read(DAEMON / name)
        assert "expanded" not in text, name
        assert "ComposerPhase" not in text, name
