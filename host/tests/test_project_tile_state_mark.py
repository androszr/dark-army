# host/tests/test_project_tile_state_mark.py
"""The Mac sidebar's project row and the phone's project chip wear the shared state mark.

Source pins in the neighbouring `test_phone_*` idiom: no seam draws a SwiftUI
view in-process, so the Swift source, sliced by block, is the seam. What is
pinned is what the next reader would undo: `!` beside the waiting number and
`▸` for work come from `StateMarkView` (the only place a state colour is
chosen); the red disc, the red pill and the green dot are gone; the the spoken labels and the numbers stay.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAIL = ROOT / "panel" / "Sources" / "BobPanel" / "WindowSidebar.swift"
FLEET = ROOT / "ios" / "BobPhone" / "FleetView.swift"
PHONE_CONTRACT = ROOT / "docs" / "phone-contract.md"


def _read(path: Path) -> str:
    assert path.is_file(), f"missing file: {path}"
    return path.read_text()


def _code(text: str) -> str:
    return re.sub(r"//[^\n]*", "", text)


def _block(text: str, signature: str) -> str:
    """From `signature` to its matching closing brace."""
    start = text.index(signature)
    brace = text.index("{", start)
    depth = 0
    for i, ch in enumerate(text[brace:], brace):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    raise AssertionError(f"unclosed block: {signature}")


def _tile() -> str:
    return _code(_block(_read(RAIL), "private func projectRow("))


def _chip() -> str:
    return _code(_block(_read(FLEET), "private func chip("))


def test_sidebar_row_draws_the_coral_count_when_somebody_waits():
    tile = _tile()
    assert "if tile.needsYou > 0 { coral(tile.needsYou) }" in tile


def test_sidebar_row_draws_the_working_mark():
    tile = _tile()
    assert "StateMarkView(mark: .working" in tile
    assert "Circle()" not in tile


def test_sidebar_agent_rows_show_a_hand_and_never_a_number_for_a_wait():
    row = _code(_block(_read(RAIL), "private func agentRow("))
    assert "StateMarkView(mark: .working" in row
    assert "coral(" not in row


def test_sidebar_row_keeps_the_spoken_label_and_the_rules():
    assert "ProjectRailRules.spoken(tile)" in _tile()
    text = _read(RAIL.parent / "ProjectRail.swift")
    for needle in ("struct Tile", "var working = 0", "var needsYou = 0"):
        assert needle in text


def test_chip_draws_the_working_mark_and_the_waiting_mark_before_the_number():
    chip = _chip()
    assert "StateMarkView(mark: .working)" in chip
    assert "StateMarkView(mark: .waiting)" in chip
    assert chip.index("StateMarkView(mark: .waiting)") < chip.index('Text("\\(waiting)")')


def test_chip_removal_of_the_red_pill_and_the_dot():
    code = _code(_read(FLEET))
    assert "Capsule().fill(Color.red)" not in code
    assert "Capsule().fill(Theme.needsYou)" not in code
    assert "Circle().fill(Theme.phosphor)" not in code
    assert "Color.white" not in code
    assert "Theme.onNeedsYou" not in code


def test_chip_keeps_the_total_and_the_spoken_label():
    chip = _chip()
    assert 'Text("\\(count)")' in chip
    assert "ProjectChipFacts.spoken(title: title, count: count, noun: noun," in chip
    waiting = chip[chip.index("StateMarkView(mark: .waiting)"):]
    assert ".accessibilityHidden(true)" in waiting[:waiting.index('Text("\\(waiting)")') + 400]


def test_docs_name_the_mark_on_tiles_and_chips():
    text = _read(PHONE_CONTRACT)
    assert "**phosphor dot**" not in text
    strip = text[text.index("**The phone's strip carries the Mac rail's tile marks**"):]
    assert "StateMarkView" in strip[:900]
