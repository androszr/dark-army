"""Phone sheet policy executes under swiftc; source pins guard its UI wiring."""
from collections import Counter
from pathlib import Path
import subprocess

import pytest

from tests.test_detail_tabs import _block, _code
from tests import swift_build
from tests import card_screen

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
CONVERTED = ("NeedsYouView", "FleetView", "BoardView",
             "CardDetailView", "AgentDetailView",
             "WorkRecordView", "CatchUpView")


@pytest.fixture(scope="module")
def rules_binary(tmp_path_factory):
    folder = tmp_path_factory.mktemp("phone-sheets")
    main = folder / "main.swift"
    main.write_text('''
import Foundation
let kind = PhoneSheetKind(rawValue: CommandLine.arguments[1])!
let accessibility = CommandLine.arguments[2] == "true"
let column: String? = CommandLine.arguments[3] == "-" ? nil : CommandLine.arguments[3]
let half = !accessibility && PhoneSheetKind.answers(kind, column: column)
// A card opens at full height; one in progress can still be dragged to half.
let expected: SheetDetent = half && kind != .card ? .medium : .large
precondition(PhoneSheetKind.initialDetent(kind, column: column, accessibility: accessibility) == expected)
precondition(PhoneSheetKind.detents(kind, column: column, accessibility: accessibility) ==
             (half ? [.medium, .large] : [.large]))
precondition(PhoneSheetKind.answers(.card, column: "in_progress"))
precondition(!PhoneSheetKind.answers(.card, column: "backlog"))
precondition(!PhoneSheetKind.answers(.catchUp, column: "in_progress"))
precondition(PhoneSheetKind.answers(.agent, column: nil))
precondition(PhoneSheetKind.onKeyboard(.medium) == .large)
precondition(PhoneSheetKind.onKeyboard(.large) == .large)
precondition(PhoneSheetKind.presentsTerminalFullScreen(kind) == (kind == .agent))
precondition(PhoneSheetKind.allCases.count == 6)
''')
    return swift_build.build([PHONE / "PhoneSheet.swift"], name="rules",
                             harness=main.read_text(), missing="skip",
                             into=folder)


@pytest.mark.parametrize("kind", ["agent", "card", "catchUp", "decision", "workFile", "notification"])
@pytest.mark.parametrize("accessibility", ["false", "true"])
@pytest.mark.parametrize("column", ["-", "prep", "backlog", "in_progress", "done"])
def test_executed_detent_and_terminal_policy(rules_binary, kind, accessibility, column):
    subprocess.run([str(rules_binary), kind, accessibility, column], check=True)


def test_one_sheet_and_one_full_screen_terminal():
    sheets, covers, links = [], [], []
    for path in PHONE.glob("*.swift"):
        code = _code(path.read_text())
        sheets.extend([path.name] * code.count(".sheet("))
        covers.extend([path.name] * code.count(".fullScreenCover("))
        links.extend([path.name] * code.count("NavigationLink"))
    # Two in the app file: the shared sheet router's, and the usage sheet,
    # which every tab root presents. One in `PhoneTopBar.swift`: the presses
    # not sent yet, and the new idea's sheet. One in
    # `LookPress.swift`: the new look's one question before something final
    # (`lookAsk`, 22 Dec 2026), a half-height sheet that is not a route.
    # Three in `CommView.swift`: the choice of lead and "What he is doing",
    # and the ideas or the steps of the work over a standing agent's page. Half
    # sheets that are not routes; a card pressed in the last goes through the
    # router once it is gone.
    # Two more since 25 Dec 2026, both half sheets that are not routes: one
    # flag's facts under Advanced, and a rebuild's steps. One in
    # `FleetView.swift` (4b): New terminal, a half sheet that is not a route.
    # And one stage of the Dashboard's road, a half sheet too (26 Dec 2026).
    # And History's day (10c): a card pressed in it goes through the router
    # once it is gone.
    assert sorted(sheets) == ["BobPhoneApp.swift", "BobPhoneApp.swift",
                              "CommView.swift", "CommView.swift",
                              "CommView.swift", "DashboardView.swift",
                              "FlagsView.swift", "FleetView.swift",
                              "HistoryWeekView.swift", "LookPress.swift",
                              "PhoneTopBar.swift", "PhoneTopBar.swift",
                              "RebuildView.swift", "SettingsPages.swift"]
    # Two covers. The terminal: the agent sheet's, opened with the Terminal
    # button. And About's *New look* sample page (22 Dec 2026): its own
    # presentation, so its Light switch stays inside it. The Comm tab has
    # none since 1 Dec 2026: Lead Agents' terminal is the tab's main view.
    # And a chat's full-size picture (`picturePopup`).
    assert sorted(covers) == ["AgentDetailView.swift", "ConversationView.swift",
                              "MessageField.swift",
                              "SettingsPages.swift"]
    # The composer links to the key's page ("Add a key"); Settings pushes by
    # state, not by link.
    assert Counter(links) == Counter({"UsageView.swift": 2,
                                      "ComposerView.swift": 1})


@pytest.mark.parametrize("name", CONVERTED)
def test_every_converted_surface_uses_shared_router(name):
    code = _code((PHONE / f"{name}.swift").read_text())
    # The Board only calls `show`, so it reads the router as a plain value and
    # a press does not redraw it.
    plain = name == "BoardView"
    assert (r"@Environment(\.phoneSheets) private var sheets" if plain else
            "@EnvironmentObject private var sheets: PhoneSheetRouter") in code
    assert ("sheets?.show(" if plain else "sheets.show(") in code
    # The Board's card is a `DecryptButton` with a label closure.
    # Agents presses through `AgentRow`, whose `LookRow` is a DecryptButton.
    assert "DecryptButton(action:" in code or (
        name == "BoardView" and "DecryptButton {" in code) or (
        name == "FleetView" and "AgentRow(" in code)


def test_pure_rules_and_project_registration():
    pure = _code((PHONE / "PhoneSheet.swift").read_text())
    assert "import Foundation" in pure
    assert "SwiftUI" not in pure
    assert pure.count("static func ") == 5
    for name in ["PhoneSheet", "PhoneSheetHost"]:
        assert "DetailTab" not in (PHONE / f"{name}.swift").read_text()


def test_frame_reaims_and_grows_without_collapsing_on_keyboard_hide():
    frame = _code((PHONE / "PhoneSheetHost.swift").read_text())
    for needle in [".safeAreaInset(edge: .top", ".presentationDetents(",
                   ".presentationDragIndicator(.visible)", ".presentationBackground(Theme.bg)",
                   ".overlay(ScanlineOverlay())", ".environment(\\.decryptActive, true)",
                   ".onChange(of: router.topState?.id)", ".onChange(of: dynamicTypeSize)",
                   ".id(router.topState?.id)", "PhoneSheet.initialDetent(", "PhoneSheet.detents(",
                   "PhoneSheet.initialDetent(shown, lane,", "PhoneSheet.detents(shown, lane,",
                   "detent = PhoneSheet.onKeyboard(detent)", "Back to ", "Image(systemName: \"xmark\")",
                   ".accessibilityLabel(\"Close\")"]:
        assert needle in frame, needle
    assert "guard !router.terminalPresented else { return }" in frame
    assert "offeredDetents" in frame
    assert "PhoneSheet.detents(" in frame
    assert "@Published var terminalPresented" not in frame
    assert "var terminalPresented = false" in frame
    assert frame.count("UIResponder.keyboardWillShowNotification") == 1
    assert "keyboardWillHideNotification" not in frame
    assert ".navigationTitle(" not in frame
    assert ".lineLimit(" not in frame


def test_presenter_identity_is_independent_of_the_subject():
    app = _code((PHONE / "BobPhoneApp.swift").read_text())
    router = _code((PHONE / "PhoneSheetHost.swift").read_text())
    assert "@StateObject private var sheets = PhoneSheetRouter()" in app
    # The screen behind and the sheet's own content both get the router both
    # ways: without the plain value a press on a tab opens nothing.
    assert app.count(".phoneSheets(sheets)") == 2
    assert "get: { sheets.presentation }" in app
    assert "if $0 == nil { sheets.close() }" in app
    assert "sheets.route(route)" in app
    assert "notificationRoute" not in app
    assert "private let presentationIdentity = Presentation()" in router
    assert "top == nil ? nil : presentationIdentity" in router
    assert "@Published private(set) var stack: [PhoneSheet] = []" in router
    assert "static let MAX_DEPTH = 3" in router
    assert "stack = [.notification(receipt)]" in router


def test_question_and_actions_precede_full_detail():
    # The sheet: the head, what it asks or says, its card, then the two
    # buttons. Everything else is Details, a page behind it.
    sheet = _code((PHONE / "AgentSheetViews.swift").read_text())
    main = sheet[sheet.index("struct AgentSheetMain: View"):]
    body = _code(_block(main, "var body: some View"))
    assert body.index("head") < body.index("lead") < body.index("cardPanel") \
        < body.index("foot")
    lead = _code(_block(main, "@ViewBuilder private var lead: some View"))
    assert lead.index("ForEach(prompts)") < lead.index("AnswerBox(")
    # The origin lines and the quote are on Details: at half height the
    # sheet is a glance, and they are not.
    assert "originLead" not in sheet and "Text(quote)" not in sheet
    facts = (PHONE / "AgentFactsView.swift").read_text()
    doc = _code(_block(facts, "private func body(for agent: Agent)"))
    assert "questionList" not in doc
    assert "lastSummary" in doc and "lastText" in doc
    rest = _code(_block(facts, "private var rest: some View"))
    needles = ["PhoneAgentFacts.head(", "body(for: agent)", "runFacts", "placeFacts",
               "elsewhereTerminal", "originLead", "Text(quote)", "CollaborationView("]
    for needle in needles:
        assert needle in rest
    positions = [rest.index(n) for n in needles]
    assert positions == sorted(positions)
    assert '"command"' in _code(_block(facts, "private var placeFacts"))


def test_notification_retains_generation_guards_and_dismissal_policy():
    src = _code((PHONE / "CatchUpView.swift").read_text())
    for needle in ["router.consume(route)", "router.accepts(route)",
                   ".interactiveDismissDisabled(page == nil || page?.available == false)",
                   "onAvailability(available == true)"]:
        assert needle in src
    assert "NavigationStack" not in src
    assert ".toolbar" not in src


def test_terminal_return_does_not_reinitialize_the_sheet_height():
    frame = _code((PHONE / "PhoneSheetHost.swift").read_text())
    assert "@State private var didAimInitialDetent = false" in frame
    arrival = _block(frame, ".onAppear {")
    assert arrival.index("guard !didAimInitialDetent else { return }") < arrival.index("aimDetent()")
    assert "didAimInitialDetent = true" in arrival
    # New subjects and text sizes still apply their own initial-height policy.
    assert ".onChange(of: router.topState?.id) { _, _ in aimDetent() }" in frame
    assert ".onChange(of: dynamicTypeSize) { _, _ in aimDetent() }" in frame


def test_keyed_views_bind_to_their_retained_entry_instead_of_resaving_on_departure():
    host = _code((PHONE / "PhoneSheetHost.swift").read_text())
    card = _code(card_screen.source())
    agent = _code((PHONE / "AgentDetailView.swift").read_text())
    decision = _code((PHONE / "CatchUpView.swift").read_text())
    assert ".id(router.topState?.id)" in host
    assert ".environment(\\.phoneSheetEntry, router.topState)" in host
    assert "retained: router.topState?.cardDraft(for: card.id)" in host
    assert "retained: sheetEntry?.cardDraft(for: card.id)" in decision
    assert "StateObject(wrappedValue: retained ?? PhoneCardDraftState())" in card
    for field in ["draftTitle", "draftSummary", "draftPrompt", "draftPriority", "messageText"]:
        assert f"$retained.{field}" in card
        assert f"nonmutating set {{ retained.{field} = newValue }}" in card
    assert "if draftFor != id {" in card
    assert "if cardFull != nil && !force { return }" in card
    assert "guard let row = answer?.card, row.id == id, !draftTouched" in card
    assert "retainedReply: sheetEntry?.replyDraft(for: agent.sessionId)" in agent
    # The rung's words are read once into the chat's draft store.
    chat = _code((PHONE / "ConversationView.swift").read_text())
    assert "drafts.adopt(retainedReply, key: key)" in chat
    assert "dictation.stop()" in agent


def test_notification_restores_only_previously_authorized_pages_within_unlock_scope():
    source = _code((PHONE / "CatchUpView.swift").read_text())
    view = _block(source, "struct NotificationDestinationView")
    assert "sheetEntry?.resolvedNotification(" in view
    assert "unlocked: router.unlocked" in view
    assert "generation: router.generation, requestGeneration: router.requestGeneration" in view
    resolve = _block(view, "private func resolve()")
    assert resolve.count("router.accepts(route)") >= 3
    assert "authorized: router.accepts(route)" in resolve
    assert resolve.index("router.accepts(route)") < resolve.index("sheetEntry?.rememberNotification(")
    assert "page = held" in view


def test_mount_and_availability_follow_actual_entry_identity_not_subject_identity():
    source = _code((PHONE / "PhoneSheetHost.swift").read_text())
    state = _block(source, "final class PhoneSheetEntryState")
    assert "let id = UUID()" in state
    assert ".id(router.topState?.id)" in source
    assert ".id(router.top?.id)" not in source
    assert ".onChange(of: router.topState?.id)" in source
    assert "resolvedNotification != router.topState?.id" in source
    assert "guard router.topState?.id == entryIdentity else { return }" in source


def test_the_agent_screens_card_row_says_it_is_a_link():
    """21 Sep 2026: the bound card's title opened the card's sheet on a
    tap, but read as a heading, so nobody tapped it. The row is a `LookRow`
    with its chevron, the journey panel says "Open card", and the sheet
    stacks over the agent's (`sheets.show`, never `close`)."""
    sheet = (PHONE / "AgentSheetViews.swift").read_text()
    row = sheet.split("private func cardRow(", 1)[1].split("private func journeyPanel", 1)[0]
    assert "LookRow(" in row and "opens: { openCard(card) })" in row
    journey = sheet.split("private func journeyPanel(", 1)[1].split("private var helpers", 1)[0]
    assert "DecryptButton(action: { openCard(card) })" in journey
    assert '.accessibilityLabel("Open card, ' in journey
    detail = (PHONE / "AgentDetailView.swift").read_text()
    assert "openCard: { sheets.show(.card($0)) }" in detail
    assert "sheets.close()" not in detail


# `"in_progress"` in CardDetailView.swift before this plan: the lead order
# reads the sheet table's rule, so the literal must never grow here.
CARD_VIEW_IN_PROGRESS_LITERALS = 6


def test_every_card_leads_with_its_state_over_one_bar():
    """A card opens on who it is and what is happening, whatever its column,
    with the one bar pinned at the bottom under no condition. The sheet's
    half height stays for a card in progress."""
    src = _code((PHONE / "CardDetailView.swift").read_text())
    summary = _block(src, "private func summaryTab(_ now: CardStateReading) -> some View {")
    assert summary.index("CardStatePanel(now)") < summary.index("checkBlock")
    assert summary.index("checkBlock") < summary.index("rows(now)")
    page = _block(src, "private var cardPage: some View {")
    assert page.index("CardIdentityRow(") < page.index("tabs(now)")
    assert summary.index("CardStatePanel(now)") < summary.index("tabs(now)")
    assert "LookActionBar(state: barState)" in src
    raw = (PHONE / "CardDetailView.swift").read_text()
    assert raw.count('"in_progress"') == CARD_VIEW_IN_PROGRESS_LITERALS
    host = _code((PHONE / "PhoneSheetHost.swift").read_text())
    assert host.count("cardColumn") >= 2
    rules = (PHONE / "PhoneSheet.swift").read_text()
    assert rules.count("answeringColumn") >= 2
    assert rules.count('"in_progress"') == 1


def test_an_open_question_is_answered_on_main():
    """An interview question is answered where the sheet opens; the words of
    the person's own to an agent are typed in its chat."""
    sheet = (PHONE / "AgentSheetViews.swift").read_text()
    lead = _code(_block(sheet, "@ViewBuilder private var lead: some View"))
    assert "AnswerBox(agent: agent, stopped: stopped, client: client)" in lead
    assert "MessageField(" not in sheet