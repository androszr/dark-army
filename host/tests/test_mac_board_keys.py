"""The Mac board's search, keys and picking: source rules no run can show."""

from __future__ import annotations

from pathlib import Path

from tests.swift_source import block, code, read

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"



def test_the_board_draws_no_second_search():
    view = code(read(PANEL / "BoardView.swift"))
    assert "TextField" not in view
    assert "BoardSearchField(" in code(read(PANEL / "WindowToolbar.swift"))


def test_the_monitor_asks_the_one_guard_before_any_key_of_the_board():
    monitor = code(read(PANEL / "KeyMonitor.swift"))
    decision = block(monitor, "func boardAction(")
    assert monitor.count("BoardKeys.action(") == 1
    assert "BoardKeys.action(" in decision
    assert "BoardKeys.takes(self.boardContext(event))" in decision
    # The keys come before the agents' letters and after the window's table.
    assert monitor.index("WindowCommands.command(") \
        < monitor.index("self.boardAction(event)") \
        < monitor.index("self.boardState.keyPresses.send(action)")


def test_a_closed_card_menu_answers_no_key():
    menus = code(read(PANEL / "WindowMenus.swift"))
    card = block(menus, "final class CardMenu")
    assert "func menuHasKeyEquivalent(" in card and "-> Bool { false }" in card
    assert "dropKeys(menu)" in block(card, "func menuDidClose(")


def test_a_filter_event_never_says_which_project_or_goal():
    state = code(read(PANEL / "BoardState.swift"))
    note = block(state, "private func noteFilter(")
    assert '"value": "other"' in note
