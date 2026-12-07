# host/tests/test_detail_tabs.py
"""The agent detail's two tabs — source pins over the Swift.

`plans/2026-09-06-detail-tabs-terminal-and-summary.md`. The rules themselves
are tabled in `panel/Tests/BobPanelTests/DetailTabTests.swift`; what this
file pins is what the Swift tests cannot see: that both surfaces draw the tab
bar and read `DetailTab` rather than `ownTerminal` a second time, that the
phone's copy of the enum is written exactly as the panel's, that the tab bar
is its own file-scope struct on the phone, that Details is the default on
both, that the stream and the watch follow the tab, and that a row running in
an editor kept exactly today's layout.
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


def test_the_phone_copy_is_written_exactly_as_the_panels():
    panel = _squashed(_block(_read(TAB), ENUM))
    phone = _squashed(_block(_read(PHONE_DETAIL), ENUM))
    assert panel == phone


def test_the_rules_are_tabled_in_swift():
    src = _read(SWIFT_TESTS)
    for needle in ("DetailTab.pane(hosted: false, tab: .terminal)",
                   "DetailTab.terminalAttached(hosted: false, tab: .terminal)",
                   "DetailTab.allCases.count, 3",
                   "DetailTab.defaultTab, .details"):
        assert needle in src, needle


# --- the panel ---------------------------------------------------------------


def test_the_panel_draws_the_tab_bar_and_reads_the_rules():
    src = _read(DETAIL)
    pane = _code(_block(src, "struct AgentDetailPane"))
    assert "DetailTab.showsTabBar(hosted: agent.ownTerminal, carded: boardCard != nil)" in pane
    assert pane.count("DetailTab.terminalAttached(") == 1
    # The tab is read from the per-session memory, never held in `@State`
    # (`plans/2026-12-06-remember-detail-tab.md`): a copy restored in an
    # `onChange` would draw one frame of the new row on the old row's tab.
    assert "DetailTabBar(tab: tabBinding," in pane
    assert "tabs: DetailTab.tabs(hosted: agent.ownTerminal, carded: boardCard != nil)" in pane
    assert "memory.place(for: agent.sessionId)" in pane
    assert "@ObservedObject var memory: DetailMemory" in pane
    assert "@State private var tab" not in pane
    assert "@State private var chatFlipped" not in pane
    assert "chatFlipped" not in pane
    # The tab bar sits at the top, under the navigation row (the `card ⌗` /
    # `jump ↗` chips stay reachable from both tabs) and above the hero: the
    # hero belongs to Summary, so Terminal gets the pane's full height.
    nav = pane.index("AgentDetailHeader(")
    assert "part: terminalUp ? .navWithTitle : .nav" in pane
    assert nav < pane.index("DetailTabBar(")
    assert pane.index("DetailTab.terminalAttached(") < pane.index("DetailTabBar(")
    assert pane.index("DetailTabBar(") < pane.index("if terminalUp {")
    assert pane.index("if terminalUp {") < pane.index("part: .hero")
    assert "Summary" in _code(_block(src, "struct DetailTabBar: View"))
    bar = _code(_block(src, "struct DetailTabBar: View"))
    assert "@Binding var tab: DetailTab" in bar
    assert "ForEach(tabs" in bar
    assert "var tabs: [DetailTab] = DetailTab.allCases" in bar
    # Form as well as colour: the selected cell is filled.
    assert "background(tab == item ? Theme.well : Color.clear)" in bar
    assert ".clickable()" in bar
    assert "accessibilityAddTraits(tab == item ? [.isButton, .isSelected] : .isButton)" in bar
    assert ".lineLimit(" not in bar


def test_the_panel_counted_literals_did_not_move():
    src = _read(DETAIL)
    assert src.count("StdoutPane(") == 1
    assert src.count("TerminalPane(") == 1
    assert _code(src).count("GeometryReader") == 1
    assert "messageHidden: true" in src
    assert "messageHidden: false" in src
    # The one capped text is the card brief's summary and instructions; the
    # pane's own lines (title, stream, bands) stay uncapped.
    brief = _block(src, "struct CardBriefBand")
    assert src.replace(brief, "").count(".lineLimit(") == 0
    assert brief.count(".lineLimit(") == 1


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
                                      "stdout(messageHidden: false, barsAbove: needsYou)",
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
    assert monitor.count("TriageKeys.detailChord(") == 1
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
    assert "stdout(messageHidden: false, barsAbove: needsYou)" in details
    assert "if needsYou {" in details
    assert "stdout(messageHidden: true, chrome: false)" in details
    gate = _block(pane, "private var showsActions: Bool")
    first = gate[gate.index("{") + 1:].strip().splitlines()[0].strip()
    assert first == "if prompt != nil { return true }"


def test_each_tab_names_its_key_on_its_tooltip():
    bar = _code(_block(_read(DETAIL), "struct DetailTabBar: View"))
    assert ".help(Self.tooltip(item))" in bar
    assert 'accessibilityHint("Shortcut \\(Self.shortcut(item))")' in bar
    assert "TriageKeys.detailChords" in bar


# --- the phone ---------------------------------------------------------------
# The phone gained its own container (`AgentScreen`) around `DetailTab`;
# the enum itself did not move.


def test_the_phone_screen_bar_is_its_own_file_scope_struct():
    src = _read(PHONE_DETAIL)
    assert src.count("struct PhoneAgentScreenBar") == 1
    view = _block(src, "struct AgentDetailView")
    start = src.index(view)
    bar_at = src.index("struct PhoneAgentScreenBar")
    assert not (start <= bar_at < start + len(view)), \
        "the screen bar must not be a member of AgentDetailView"
    bar = _code(_block(src, "struct PhoneAgentScreenBar: View"))
    assert "@Binding var screen: AgentScreen" in bar
    assert "ForEach(AgentScreen.chips(hosted:" in bar
    assert "item == .terminal" in bar
    assert "decryptFeedback?.cancel()" in bar
    assert "decryptFeedback?.begin(kind: .screen)" in bar
    # `.combine`, never `.ignore`: `.ignore` drops the press.
    assert ".accessibilityElement(children: .combine)" in bar
    assert ".accessibilityElement(children: .ignore)" not in bar
    # A floor, never a cap — and none of the three banned seams.
    assert ".frame(minHeight: 44)" in bar
    assert ".lineLimit(" not in bar
    assert ".system(size:" not in bar
    assert ".dynamicTypeSize(" not in bar


def test_the_phone_draws_the_tab_bar_and_forks_on_the_rule():
    src = _read(PHONE_DETAIL)
    view = _code(_block(src, "struct AgentDetailView"))
    assert "@State private var hostedTab: DetailTab = DetailTab.defaultTab" in view
    assert view.count("DetailTab.terminalAttached(") == 2, "terminalCover and syncWatch"
    body = _code(_block(src, "var body: some View"))
    assert "PhoneAgentScreenBar(screen: $screen" in body
    # The bar leads the sheet. The lead (still beside the name and the
    # card) is Main's page; the other tabs keep only the title line.
    assert body.index("PhoneAgentScreenBar(") < body.index("AgentScreen.titleOnly(")
    assert body.index("AgentScreen.titleOnly(") < body.index("titleLine")
    assert body.index("PhoneAgentScreenBar(") < body.index("ConversationScreen(")
    assert "identity" in _code(_block(src, "private var mainScreen: some View"))
    assert "conversationLead" not in body
    assert "header:" not in body   # the conversation carries no lead of its own
    assert "ConversationScreen(" in body
    assert "detailsScreen" in body
    details = _code(_block(src, "private var detailsScreen: some View"))
    assert "rest" in details
    assert "actions" in details
    assert "identity" not in details
    rest = _code(_block(src, "private var rest: some View"))
    assert "body(for: agent)" in rest
    assert "PhoneTerminalPane(" not in body
    cover = _code(_block(src, ".fullScreenCover(isPresented: terminalCover)"))
    assert "terminalScreen" in cover
    screen = _code(_block(src, "private var terminalScreen: some View"))
    assert "PhoneTerminalPane(" in screen
    assert "dismissTerminal()" in screen
    assert "client.watchTerminal(nil)" in cover
    dismiss = _code(_block(src, "private func dismissTerminal()"))
    assert "resignFirstResponder" in dismiss
    assert "hostedTab = .details" in dismiss
    assert "screen = AgentScreen.afterRaw" in dismiss


def test_the_phone_watch_follows_the_tab():
    src = _read(PHONE_DETAIL)
    watch = _code(_block(src, "private func syncWatch()"))
    assert "DetailTab.terminalAttached(hosted: hostedTerminal, tab: hostedTab)" in watch
    assert "client.watchTerminal(agent.sessionId)" in watch
    assert "client.watchTerminal(nil)" in watch
    view = _code(_block(src, "struct AgentDetailView"))
    assert ".onChange(of: hostedTab)" in view
    # The two old unconditional call sites are gone: every arrival asks the
    # helper, and the helper asks the tab.
    assert view.count("client.watchTerminal(agent.sessionId)") == 1


def test_the_phone_reply_box_comes_back_on_details():
    gate = _code(_block(_read(PHONE_DETAIL), "private var terminalInputHere: Bool"))
    assert "agent.ownTerminal && agent.canTerminalInput" in gate
    assert "client.snapshot.board.terminalStreamSupported" in gate
    assert "hostedTab == .terminal" in gate


def test_the_phone_message_document_lost_its_hosted_branch():
    src = _read(PHONE_DETAIL)
    assert src.count("else if agent.ownTerminal") == 0
    # Only the cast quote is capped (one line, shrinking to fit).
    assert src.count(".lineLimit(") == 1
    body = _code(_block(src, "private func body(for agent: Agent)"))
    assert "agent.ownTerminal" not in body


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
    phone = _code(_read(PHONE_DETAIL))
    phone_view = phone[phone.index("private var elsewhereTerminal"):
                       phone.index("private var elsewhereTerminal") + 2500]
    assert "TerminalWhereabouts.of(originBy: agent.originBy," in phone_view
    assert "tabGone: agent.tabGone" in phone_view
    assert "whereabouts.label" in phone_view
    assert "runs in the editor" not in phone_view
