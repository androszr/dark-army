"""The list of agents beside the Chief Agent: cross-language pins.

`panel/Sources/BobPanel/AgentOrder.swift`, `AgentsColumn.swift` and the
presses in `PanelView.swift`.
"""

from __future__ import annotations

import re
from pathlib import Path

from dark_army_daemon import session_stats

PANEL = Path(__file__).resolve().parents[2] / "panel" / "Sources" / "BobPanel"
NEW_FILES = ("AgentOrder.swift", "AgentsColumn.swift", "LeadTabs.swift")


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
    hit = re.search(r"quietSeconds(?::\s*Double)?\s*=\s*(\d+)", _read("AgentOrder.swift"))
    assert hit
    assert int(hit.group(1)) == session_stats.FINISHED_IDLE_GRACE_SECONDS


def test_no_second_bucket_rule_is_written():
    rules = _read("AgentOrder.swift")
    for name in ("AgentOrder.swift", "OrderHold.swift", "LeadTabs.swift"):
        assert "import SwiftUI" not in _read(name) and "import AppKit" not in _read(name)
    assert "FleetMap.mapRows(" in rules
    for name in ("categorize", "attentionHold", "needsHuman"):
        assert name not in rules, name


def test_a_tile_press_leaves_the_dashboard_shows_the_row_and_routes():
    body = _block(_read("PanelView.swift"), "private func openAgentRow(")
    # `show` moves the window through `WindowNav`, so nothing is left first.
    assert body.index("show(row)") < body.index("routeTerminals(to:")


def test_the_arrow_goes_through_the_process_tables_own_jump():
    view = _read("PanelView.swift")
    body = _block(view, "private func jumpFromList(")
    assert "actions.jump(row.agent, client: client)" in body
    assert "followProject(of: row.agent)" in body
    assert "reveal_session" not in body and ".panelShowSession" not in body
    tile = _read("AgentsColumn.swift")
    assert "reveal_session" not in tile and ".panelShowSession" not in tile


def test_the_arrow_on_a_leads_tile_reaches_that_leads_terminal():
    view = _read("PanelView.swift")
    assert "jumpFromList(" in _block(view, "private func chiefColumn()")
    receive = _block(view, "private func receiveNavigation(")
    lead = receive.index("FleetMapPress.tab(of: sid")
    assert lead < receive.index("focusableRow(sid)")
    branch = _block(receive[lead:], "FleetMapPress.tab(of: sid")
    assert "ChiefPlacement.flippedForTerminal(" in branch
    assert "openMissionTab(tab)" in branch
    jump = _block(view, "private func jumpFromList(")
    assert "actions.jump(" in jump


def test_one_short_list_is_the_icons_the_menu_and_the_spoken_actions():
    view = _read("AgentsColumn.swift")
    menu = _block(view, "private var menu: some View")
    assert "AgentVerb.offered(tile)" in menu
    assert ".contextMenu { menu }" in view and ".accessibilityActions { menu }" in view
    assert "AgentVerb.offered(tile)" in _block(view, "private var iconVerbs")


def test_restart_is_held_with_undo_and_reads_the_card_again():
    body = _block(_read("AgentsColumn.swift"), "func restart(")
    held = body.index("presses.press(")
    assert held < body.index("client.snapshot") < body.index("AgentOrder.isGone(")
    assert body.index("AgentOrder.isGone(") < body.index("board.startCard(")
    assert "counts: .start" in body
    assert 'static func restartId(_ card: String) -> String { "card:\\(card):start" }' in _read(
        "AgentsColumn.swift")


def test_the_new_files_hold_no_persona_name_and_no_bare_animation():
    for name in NEW_FILES:
        text = _read(name)
        assert not re.search(r"\bBob\b", text), name
        assert ".animation(" not in text and "withAnimation(" not in text, name


def test_the_tiles_words_go_through_one_helper():
    view = _read("AgentsColumn.swift")
    assert view.count("struct AgentWords: View") == 1
    words = _block(view, "struct AgentWords: View")
    assert "ColumnText(" in words and "Text(text)" not in words


def test_the_tiles_have_no_scroll_of_their_own():
    assert "ScrollView(" not in _read("AgentsColumn.swift")


def test_the_tiles_button_sits_behind_the_words_and_the_chips_outside_it():
    # Text inside a SwiftUI button cannot be selected.
    view = _read("AgentsColumn.swift")
    assert ".background { ground }" in view
    ground = _block(view, "private var ground: some View")
    assert "Button { press(.open) }" in ground
    for outside in ("tileFace", "rowFace", "icons", "restart"):
        assert outside not in ground, outside


def test_a_heading_that_cannot_fold_is_not_a_button_and_is_not_dimmed():
    header = _block(_read("RailWidgets.swift"), "struct SectionHeader")
    assert ".disabled(" not in header
    fixed = _block(header, "} else {")
    assert "Button(" not in fixed and ".accessibilityAddTraits(.isHeader)" in fixed


def test_a_row_whose_idle_number_is_its_age_is_decoded_and_never_rests():
    models = _read("Models.swift")
    assert 'case idleIsAge = "idle_is_age"' in models
    assert "c.value(.idleIsAge, false)" in models
    assert "agent.idleIsAge" in _block(_read("AgentOrder.swift"), "static func isResting(")


def test_the_opened_folds_outlive_the_list():
    view = _read("AgentsColumn.swift")
    assert "var open: Set<AgentGroup>" in _block(view, "final class AgentsColumnState")
    assert "@State private var open" not in view


def test_the_tile_speaks_its_age_and_context_without_a_clock():
    view = _read("AgentsColumn.swift")
    assert ".accessibilityValue(AgentOrder.spokenValue(tile))" in view
    spoken = _block(_read("AgentOrder.swift"), "static func spokenValue(")
    assert "Date()" not in spoken and "ctx" in spoken and "ageSince" in spoken
