# host/tests/test_project_tile_state_mark.py
"""The Mac rail's project tile and the phone's project chip wear the shared state mark.

Source pins in the neighbouring `test_phone_*` idiom: no seam draws a SwiftUI
view in-process, so the Swift source, sliced by block, is the seam. What is
pinned is what the next reader would undo: `!` beside the waiting number and
`▸` for work come from `StateMarkView` (the only place a state colour is
chosen); the red disc, the red pill and the green dot are gone; the tile's
`Theme.bar` notch, both spoken labels and the numbers stay.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAIL = ROOT / "panel" / "Sources" / "BobPanel" / "ProjectRail.swift"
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
    return _code(_block(_read(RAIL), "private func projectTile("))


def _chip() -> str:
    return _code(_block(_read(FLEET), "private func chip("))


def _helper(signature: str) -> str:
    return _code(_block(_read(RAIL), signature))


def test_rail_tile_draws_the_waiting_mark_beside_the_number():
    tile = _tile()
    assert 'waitingBadge(Text("\\(tile.needsYou)"))' in tile
    badge = _helper("private func waitingBadge(")
    assert "StateMarkView(mark: .waiting" in badge
    assert badge.index("StateMarkView(mark: .waiting") < badge.index("            count\n")
    assert _code(_read(RAIL)).count("StateMarkView(mark: .waiting") == 1


def test_rail_tile_draws_the_working_mark():
    tile = _tile()
    assert tile.index(".bottomTrailing") < tile.index("busyMark")
    assert "StateMarkView(mark: .working" in _helper("private var busyMark")
    assert _code(_read(RAIL)).count("StateMarkView(mark: .working") == 1


def test_rail_mission_tile_wears_the_same_marks():
    mission = _code(_block(_read(RAIL), "private var missionTile"))
    assert 'waitingBadge(Text("\\(state.needsYou)"))' in mission
    assert "busyMark" in mission
    assert "Circle()" not in mission


def test_rail_tile_removal_of_the_red_disc_and_the_dot():
    code = _code(_read(RAIL))
    assert "Theme.alarm" not in code
    assert "Color.white" not in code
    assert "Theme.needsYou" not in code
    assert "Theme.onNeedsYou" not in code
    # The dot was written `Circle()` then `.fill(Theme.phosphor)` on its own line.
    assert ".fill(Theme.phosphor)" not in code


def test_rail_tile_keeps_the_notch_the_label_and_the_rules():
    text = _read(RAIL)
    assert "Theme.bar" in _helper("private func waitingBadge(")
    assert "Theme.bar" in _helper("private var busyMark")
    assert ".accessibilityLabel(ProjectRailRules.spoken(tile))" in _tile()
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
