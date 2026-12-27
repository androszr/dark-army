# host/tests/test_detail_tabs.py
"""The agent detail's two tabs — source pins over the Swift.

`plans/2026-09-06-detail-tabs-terminal-and-summary.md`. The rules themselves
are tabled in `panel/Tests/BobPanelTests/DetailTabTests.swift`; what this
file pins is what the Swift tests cannot see: that the phone holds no copy (its
recorded exception, `AgentScreen`), that nothing about the tab is
persisted, that a waiting ask is drawn on every tab, and that both panes read
`TerminalWhereabouts` rather than the literal. The pane's counted literals
are `ui_counts.EXACT_COUNTS` (`test_ui_counts.py`); the tab bar's layout
pins retired on 6 Dec 2026 (`plans/2026-12-06-retire-swift-text-pins.md`).
"""

from __future__ import annotations

from pathlib import Path

from tests.swift_source import (
    block as _block, code as _code, read as _read, squashed as _squashed)

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"
DETAIL = PANEL / "AgentDetailPane.swift"
LAYOUT = PANEL / "RailLayout.swift"
TAB = PANEL / "DetailTab.swift"
MEMORY = PANEL / "DetailMemory.swift"
PHONE_DETAIL = ROOT / "ios" / "BobPhone" / "AgentDetailView.swift"
PHONE_FACTS = ROOT / "ios" / "BobPhone" / "AgentFactsView.swift"
SWIFT_TESTS = ROOT / "panel" / "Tests" / "BobPanelTests" / "DetailTabTests.swift"

ENUM = "enum DetailTab: String, CaseIterable {"


# --- the rules live in one place, spelled the same on both sides -------------


def test_the_rules_are_pure_and_live_in_their_own_file():
    """Their own file, not `RailLayout.swift`: that file's own pin tables
    every `static func` it declares against `RailLayoutTests`, and these are
    tabled in `DetailTabTests` instead."""
    src = _read(TAB)
    block = _code(_block(src, ENUM))
    for needle in ("case details = \"Details\"",
                   "case card = \"Card\"",
                   "case terminal = \"Terminal\"",
                   "static let defaultTab: DetailTab = .details",
                   "static func tabs(hosted: Bool, carded: Bool) -> [DetailTab]",
                   "static func showsTabBar(hosted: Bool, carded: Bool = false) -> Bool",
                   "static func pane(hosted: Bool, tab: DetailTab, carded: Bool = true) -> DetailTab",
                   "static func terminalAttached(hosted: Bool, tab: DetailTab) -> Bool"):
        assert needle in block, needle
    # Rules, not views: this file has never imported SwiftUI and must not
    # start now, and nothing here spins.
    assert "import SwiftUI" not in _code(src)
    assert "ProgressView" not in src
    assert "DetailTab" not in _read(LAYOUT)


def test_the_phone_draws_one_sheet_the_recorded_exception():
    """The phone holds no copy of the Mac's tabs (4b): one sheet with two
    buttons, `AgentScreen`, and the contract says why."""
    for path in sorted((ROOT / "ios" / "BobPhone").glob("*.swift")):
        assert "DetailTab" not in _code(_read(path)), path.name
    screen = _code(_read(ROOT / "ios" / "BobPhone" / "AgentScreen.swift"))
    assert "static let buttons: [AgentScreen] = [.conversation, .details]" in screen
    assert "## One sheet, two buttons" in _read(ROOT / "docs" / "phone-contract.md")


def test_the_rules_are_tabled_in_swift():
    src = _read(SWIFT_TESTS)
    for needle in ("DetailTab.pane(hosted: false, tab: .terminal)",
                   "DetailTab.terminalAttached(hosted: false, tab: .terminal)",
                   "DetailTab.allCases.count, 3",
                   "DetailTab.defaultTab, .details"):
        assert needle in src, needle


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


def test_a_row_in_an_editor_kept_its_band_on_the_panel():
    """A row whose terminal is elsewhere keeps the band that raises its own
    window on Summary; a hosted row draws no terminal band there since the
    Summary rework (6 Dec 2026) — the Terminal tab sits right above it."""
    pane = _code(_block(_read(DETAIL), "struct AgentDetailPane"))
    assert "ElsewhereTerminalBand(agent: agent, category: category," in pane
    guard = pane.index("if !agent.ownTerminal {")
    assert pane.index("DetailTab.terminalAttached(") < guard
    assert guard < pane.index("ElsewhereTerminalBand(")
    assert "HostedTerminalBand(" not in pane


def test_summary_leads_with_needs_you_then_progress_and_the_card_tab_holds_the_rest():
    """The Summary rework: the amber Needs you band first (the asks drawn
    by the stdout pane with its message hidden), then the progress band
    with the board's estimate, then the last message with its bars handed
    up, the vitals row and the card's footnote. The Card tab holds the brief,
    every figure and the collaboration map."""
    pane = _code(_block(_read(DETAIL), "struct AgentDetailPane"))
    body = _block(pane, "var body: some View")
    card_tab = body.index("== .card,")
    summary = body.index("} else {", card_tab)
    card_branch = body[card_tab:summary]
    for needle in ("CardBriefBand(", "AgentFactsGrid(", "CollaborationView(", "runRails"):
        assert needle in card_branch, needle
    rest = body[summary:]
    order = [rest.index(n) for n in ("part: .hero", "NeedsYouBand(", "AgentProgressBand(",
                                      "stdout(messageHidden: false, chrome: false, barsAbove: needsYou)",
                                      "only: AgentFacts.vitals", "CardFootnote(")]
    assert order == sorted(order)
    assert "CollaborationView(" not in rest
    assert "CardBriefBand(" not in rest
    gate = _block(pane, "private var needsYou: Bool")
    assert "guard showsActions else { return false }" in gate


def test_escape_is_unchanged_and_the_tabs_ride_one_chord_rung():
    """⌥⌘1 / ⌥⌘2 switch the tabs; Escape's rungs did not move, and the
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
    """Whatever tab a session reopens on, its question or permission request
    is on screen: Details draws the full pane outside any `showsActions`
    test, both Terminal drawings carry the answer strip under it, and
    `showsActions` says yes first for an open permission prompt."""
    pane = _code(_block(_read(DETAIL), "struct AgentDetailPane"))
    body = _block(pane, "var body: some View")
    chat = body.index("if terminalUp && showsChat {")
    raw = body.index("} else if terminalUp {")
    detached = body.index("} else {", raw)
    # The chat hands the strip over as its answers, under `showsActions`:
    # the plain inputs (`CommAnswers`) the chat builds the same bars from.
    chat_branch = body[chat:raw]
    assert "answers: showsActions" in chat_branch
    assert "CommAnswers(" in chat_branch
    assert chat_branch.index("answers: showsActions") < chat_branch.index("CommAnswers(")
    # The raw terminal draws the strip above the screen, under `showsActions`.
    raw_branch = body[raw:detached]
    assert "if showsActions {" in raw_branch
    assert raw_branch.index("if showsActions {") < raw_branch.index("stdout(messageHidden: true")
    # Summary draws the asks in the Needs you band when there are any,
    # and otherwise leaves them in the whole pane beneath.
    details = body[detached:]
    assert "stdout(messageHidden: false, chrome: false, barsAbove: needsYou)" in details
    assert "if needsYou {" in details
    assert "stdout(messageHidden: true, chrome: false)" in details
    gate = _block(pane, "private var showsActions: Bool")
    first = gate[gate.index("{") + 1:].strip().splitlines()[0].strip()
    assert first == "if prompt != nil { return true }"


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
    assert 'Panel.send(action: "panel_terminal"' in pane
    assert ".onDisappear" in pane
    for path in (DETAIL, TAB, PHONE_DETAIL):
        assert "panel_terminal" not in _read(path), path
        assert "terminal_phone_resize" not in _read(path), path


def test_the_contracts_state_the_tab_rule():
    claude = _read(ROOT / "CLAUDE.md")
    assert "TerminalPane fills what is left under the header" not in claude
    assert "DetailTab" in claude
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
    band = _code(_block(_read(DETAIL), "struct ElsewhereTerminalBand: View"))
    assert "TerminalWhereabouts.of(originBy: agent.originBy, hosted: agent.ownTerminal, tabGone: agent.tabGone," in band
    assert "terminalApp: agent.terminalApp)" in band
    assert "whereabouts.label" in band and "whereabouts.hint" in band
    assert "runs in the editor" not in band
    assert "find it in the editor yourself" not in band
    # The jump button is the editor's verb: absent on a gone terminal.
    assert "if agent.canJump && (whereabouts == .editor || whereabouts == .window) {" in band
    phone = _code(_read(PHONE_FACTS))
    phone_view = phone[phone.index("private var elsewhereTerminal"):
                       phone.index("private var elsewhereTerminal") + 2500]
    assert "TerminalWhereabouts.of(originBy: agent.originBy," in phone_view
    assert "tabGone: agent.tabGone" in phone_view
    assert "whereabouts.label" in phone_view
    assert "runs in the editor" not in phone_view
