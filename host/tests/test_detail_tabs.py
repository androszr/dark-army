# host/tests/test_detail_tabs.py
"""An agent's page and its four tabs — source pins over the Swift.

The rules are tabled in `panel/Tests/BobPanelTests/DetailTabTests.swift`;
what this file pins is what the Swift tests cannot see: that nothing about
the tab is persisted, that a waiting ask is drawn on every tab, and that both
clients read one `TerminalWhereabouts`. The phone draws no tabs (`AgentScreen`).
"""

from __future__ import annotations

from pathlib import Path

from tests.swift_source import (
    block as _block, code as _code, read as _read, squashed as _squashed)

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"
DETAIL = PANEL / "AgentDetailPane.swift"
TAB = PANEL / "DetailTab.swift"
MEMORY = PANEL / "DetailMemory.swift"
PHONE_DETAIL = ROOT / "ios" / "BobPhone" / "AgentDetailView.swift"
PHONE_FACTS = ROOT / "ios" / "BobPhone" / "AgentFactsView.swift"


def test_the_phone_draws_one_sheet_the_recorded_exception():
    """The phone holds no copy of the Mac's tabs (4b): one sheet with two
    buttons, `AgentScreen`, and the contract says why."""
    for path in sorted((ROOT / "ios" / "BobPhone").glob("*.swift")):
        assert "DetailTab" not in _code(_read(path)), path.name
    screen = _code(_read(ROOT / "ios" / "BobPhone" / "AgentScreen.swift"))
    assert "static let buttons: [AgentScreen] = [.conversation, .details]" in screen
    assert "## One sheet, two buttons" in _read(ROOT / "docs" / "phone-contract.md")


# --- the panel ---------------------------------------------------------------


def test_each_row_reopens_where_it_was_left_and_nothing_is_persisted():
    """A moved selection no longer resets the tab: the place is derived from
    the session id. A session with nothing remembered still lands on
    `DetailTab.defaultTab` (`DetailPlace`'s default), and the memory is the
    panel process's alone — nothing in the pane or the memory reaches a
    preference, a file or the disk."""
    pane = _code(_block(_read(DETAIL), "struct AgentDetailPane"))
    change = _block(pane, ".onChange(of: agent.sessionId)")
    assert "DetailTab.defaultTab" not in change
    assert "applyTerminalRequest()" in change
    memory = _read(MEMORY)
    assert "var tab: DetailTab = DetailTab.defaultTab" in _code(memory)
    for source in (pane, memory):
        for needle in ("@AppStorage", "UserDefaults", "FileManager", "write(to"):
            assert needle not in source, needle


def test_summary_puts_the_question_first_and_the_card_tab_holds_the_rest():
    summary = _code(_read(PANEL / "AgentSummary.swift"))
    left = _block(summary, "private var left: some View")
    order = [left.index(n) for n in ("asked", "said", "steps")]
    assert order == sorted(order)
    body = _block(summary, "var body: some View")
    # One layout that turns, never two trees: a typed answer is kept.
    assert "AnyLayout(HStackLayout(" in body and "AnyLayout(VStackLayout(" in body
    assert body.index("{ left }") < body.index("{ right }") < body.index("AgentVerbBars(")
    card = _code(_read(PANEL / "AgentCardTab.swift"))
    for needle in ("CardBriefBand(", "AgentFactsGrid(", "CollaborationView(", "rails()"):
        assert needle in card, needle
        if needle != "rails()":
            assert needle not in summary, needle


def test_escape_is_unchanged_and_the_tabs_ride_one_chord_rung():
    """⌥⌘1 to ⌥⌘4 switch the tabs; Escape's rungs did not move, and the
    monitor reads the chord from one place."""
    main = _code(_read(PANEL / "main.swift"))
    monitor = _code(_read(PANEL / "KeyMonitor.swift"))
    assert "DetailTab" not in main
    assert "DetailTab" not in monitor
    triage = _code(_read(PANEL / "Triage.swift"))
    assert "DetailTab" not in triage
    assert "RailLayout.escapeRung(" in monitor
    # One chord rung: `ui_counts.EXACT_COUNTS` counts it once in the monitor.
    assert monitor.index("TriageKeys.detailChord(") < monitor.index("RailLayout.escapeRung(")


def test_a_waiting_ask_is_drawn_on_every_tab():
    """Whatever tab a session reopens on, its question is on screen: Summary
    leads with it, Chat hands it to the message field's dock, the Terminal
    lays it over its foot, and Card says it is there with the way to it."""
    pane = _code(_block(_read(DETAIL), "struct AgentDetailPane"))
    assert "ask: ask" in _block(pane, "private func summary(")
    assert "ask: ask" in _block(pane, "private func cardPage(")
    assert "answers: CommAnswers(" in _block(pane, "private var chat: some View")
    terminal = _block(pane, "private var terminalFrame: some View")
    assert "asks: true" in terminal[terminal.index("TerminalPane("):]
    assert "AskModel.ask(session: agent.sessionId, in: client.snapshot)" in pane


# --- the phone ---------------------------------------------------------------
# The phone gained its own container (`AgentScreen`) around `DetailTab`;
# the enum itself did not move.


def test_the_phone_terminal_takes_typing_only_on_its_screen():
    gate = _code(_block(_read(PHONE_DETAIL), "private var terminalInputHere: Bool"))
    assert "agent.ownTerminal && agent.canTerminalInput" in gate
    assert "client.snapshot.board.terminalStreamSupported" in gate
    assert "AgentScreen.terminalAttached(hosted: hostedTerminal, screen: screen)" in gate


# --- nothing reached the daemon ----------------------------------------------


def test_the_disconnect_is_the_view_and_no_new_verb():
    """Not drawing the pane *is* the disconnect and the width hand-back. If
    a step had needed a daemon verb it would be the wrong step."""
    pane = _read(PANEL / "TerminalPane.swift")
    assert "TellsTerminalBeat(" in pane
    gone = _read(PANEL / "TerminalBeat.swift")
    assert ".onDisappear { TerminalBeat.shared.gone(id) }" in gone
    assert ".onDisappear" in pane
    for path in (DETAIL, TAB, PHONE_DETAIL):
        assert "panel_terminal" not in _read(path), path
        assert "terminal_phone_resize" not in _read(path), path


def test_the_contracts_state_the_tab_rule():
    claude = _read(ROOT / "CLAUDE.md")
    assert "TerminalPane fills what is left under the header" not in claude
    contract = _read(ROOT / "docs" / "phone-contract.md")
    assert "## The terminal is a real emulator, and it is the one exception" in contract
    assert "Details" in contract


# --- where a terminal the Mac is not drawing actually is ---------------------

WHEREABOUTS = "enum TerminalWhereabouts: Equatable {"


def test_terminal_whereabouts_is_one_table_on_both_clients():
    """An ad-hoc row (`origin_by == "adhoc"`) with no hosted terminal is a
    terminal Dark Army opened and no longer holds — never "find it in the
    editor yourself". The rule is pure, beside `DetailTab`, and the phone's
    copy is byte-equal outside comments."""
    panel = _squashed(_block(_read(TAB), WHEREABOUTS))
    phone = _squashed(_block(_read(PHONE_DETAIL), WHEREABOUTS))
    assert panel == phone
    for needle in ("static func of(originBy: String, hosted: Bool, tabGone: Bool = false,",
                   "terminalApp: Bool = false) -> TerminalWhereabouts",
                   "case window",
                   'case .window: return "runs in a Terminal window"',
                   'originBy == "adhoc" ? .gone : .editor',
                   'case .gone: return "terminal gone"',
                   'case .lost: return "tab gone"',
                   'case .editor: return "runs in its own terminal"'):
        assert needle in panel, needle


def test_both_detail_panes_read_the_whereabouts_and_never_the_literal():
    """The literal editor wording lives in the table alone: a pane that
    wrote it by hand would draw it for a dead ad-hoc terminal again."""
    bar = _code(_read(PANEL / "AgentPaneBar.swift"))
    where = _block(bar, "static func whereabouts(")
    assert "originBy: agent.originBy, hosted: agent.ownTerminal," in where
    assert "tabGone: agent.tabGone, terminalApp: agent.terminalApp" in where
    facts = _code(_read(PANEL / "AgentSummary.swift"))
    assert "AgentPaneBar.whereabouts(agent)" in facts and "place.hint" in facts
    for source in (bar, facts, _code(_read(DETAIL))):
        assert "runs in the editor" not in source
    phone = _code(_read(PHONE_FACTS))
    phone_view = phone[phone.index("private var elsewhereTerminal"):
                       phone.index("private var elsewhereTerminal") + 2500]
    assert "TerminalWhereabouts.of(originBy: agent.originBy," in phone_view
    assert "tabGone: agent.tabGone" in phone_view
    assert "whereabouts.label" in phone_view
    assert "runs in the editor" not in phone_view
