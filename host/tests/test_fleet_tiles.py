"""The fleet's tiles beside the Chief Agent: cross-language pins.

`panel/Sources/BobPanel/FleetTiles.swift`, `FleetTileView.swift` and the
presses in `PanelView.swift`
(`plans/2026-12-22-fleet-tiles-in-chief-column.md`).
"""

from __future__ import annotations

import re
from pathlib import Path

from dark_army_daemon import session_stats

PANEL = Path(__file__).resolve().parents[2] / "panel" / "Sources" / "BobPanel"
NEW_FILES = ("FleetTiles.swift", "FleetTileView.swift")


def _read(name: str) -> str:
    return (PANEL / name).read_text(encoding="utf-8")


def _block(text: str, start: str) -> str:
    i = text.index(start)
    i_open = text.index("{", i)
    depth = 0
    for j in range(i_open, len(text)):
        if text[j] == "{":
            depth += 1
        elif text[j] == "}":
            depth -= 1
            if depth == 0:
                return text[i : j + 1]
    raise AssertionError(f"unbalanced block at {start!r}")


def test_the_quiet_threshold_is_the_daemons():
    hit = re.search(r"quietSeconds(?::\s*Double)?\s*=\s*(\d+)", _read("FleetTiles.swift"))
    assert hit
    assert int(hit.group(1)) == session_stats.FINISHED_IDLE_GRACE_SECONDS


def test_no_second_bucket_rule_is_written():
    rules = _read("FleetTiles.swift")
    assert "import SwiftUI" not in rules
    assert "FleetMap.mapRows(" in rules
    for name in ("categorize", "attentionHold", "needsHuman"):
        assert name not in rules, name


def test_a_tile_press_leaves_the_dashboard_shows_the_row_and_routes():
    body = _block(_read("PanelView.swift"), "private func openFleetRow(")
    leave = body.index("leaveDashboardForRail()")
    show = body.index("show(row)")
    route = body.index("routeTerminals(to:")
    assert leave < show < route


def test_the_arrow_goes_through_the_process_tables_own_jump():
    view = _read("PanelView.swift")
    body = _block(view, "private func jumpFromFleet(")
    assert "actions.jump(row.agent, client: client)" in body
    assert "leaveDashboardForRail()" in body
    assert "followProject(of: row.agent)" in body
    assert "reveal_session" not in body and ".panelShowSession" not in body
    tile = _read("FleetTileView.swift") + _read("ChiefTeam.swift")
    assert "reveal_session" not in tile and ".panelShowSession" not in tile


def test_the_arrow_on_a_leads_tile_reaches_that_leads_terminal():
    view = _read("PanelView.swift")
    assert "jumpFromFleet(" in _block(view, "private func chiefColumn()")
    receive = _block(view, "private func receiveNavigation(")
    lead = receive.index("isMissionSession(sid)")
    assert lead < receive.index("focusableRow(sid)")
    branch = _block(receive[lead:], "isMissionSession(sid)")
    assert "ChiefPlacement.flippedForTerminal(" in branch
    assert "openMissionTab(" in branch
    jump = _block(view, "private func jumpFromFleet(")
    assert "actions.jump(" in jump


def test_the_arrow_is_the_row_chip_beside_the_tile_button():
    table = _read("ProcessTable.swift")
    assert 'static let jumpLabel = "Jump to terminal"' in table
    assert table.count("struct RowChip: View") == 1
    view = _read("FleetTileView.swift")
    assert 'RowChip(glyph: "↗", label: ProcessRow.jumpLabel' in view
    label = _block(view, "private var face: some View")
    assert "RowChip(" not in label
    chips = _block(view, "private var chips: some View")
    assert "hover" not in chips.lower()


def test_restart_is_armed_before_it_fires():
    body = _block(_read("ChiefTeam.swift"), "private func pressRestart(")
    armed = body.index("if armed == card.id")
    assert armed < body.index("onRestartCard(card)") < body.index("armed = card.id")


def test_the_new_files_hold_no_persona_name_and_no_bare_animation():
    for name in NEW_FILES:
        text = _read(name)
        assert not re.search(r"\bBob\b", text), name
        assert ".animation(" not in text and "withAnimation(" not in text, name


def test_the_tiles_words_go_through_one_helper():
    view = _read("FleetTileView.swift")
    assert view.count("struct FleetWords: View") == 1
    words = _block(view, "struct FleetWords: View")
    assert "ColumnText(" in words and "Text(text)" not in words


def test_the_tiles_have_no_scroll_of_their_own():
    assert "ScrollView" not in _read("ChiefTeam.swift")


def test_the_tiles_button_sits_behind_the_words_and_the_chips_outside_it():
    # Text inside a SwiftUI button cannot be selected.
    view = _read("FleetTileView.swift")
    body = _block(view, "var body: some View {\n        face")
    assert ".background {" in body
    button = _block(body, ".background {")
    assert "Button {" in button and "press(onPress)" in button
    assert "RowChip(" not in button and "chips" not in button
    assert "restart" not in button
    assert "Button(action: onPress) { face }" not in view


def test_a_heading_that_cannot_fold_is_not_a_button_and_is_not_dimmed():
    header = _block(_read("RailWidgets.swift"), "struct SectionHeader")
    assert ".disabled(" not in header
    fixed = _block(header, "} else {")
    assert "Button(" not in fixed and ".accessibilityAddTraits(.isHeader)" in fixed


def test_a_row_whose_idle_number_is_its_age_is_decoded_and_never_rests():
    models = _read("Models.swift")
    assert 'case idleIsAge = "idle_is_age"' in models
    assert "c.value(.idleIsAge, false)" in models
    assert "agent.idleIsAge" in _block(_read("FleetTiles.swift"), "static func isResting(")


def test_the_opened_folds_outlive_the_panel():
    team = _read("ChiefTeam.swift")
    assert "openBands" in _block(team, "final class ChiefTeamChoice")
    assert "@State private var open" not in team


def test_the_tile_speaks_its_age_and_context_without_a_clock():
    view = _read("FleetTileView.swift")
    assert ".accessibilityValue(FleetTiles.spokenValue(tile))" in view
    spoken = _block(_read("FleetTiles.swift"), "static func spokenValue(")
    assert "Date()" not in spoken and "ctx" in spoken and "ageSince" in spoken
