import SwiftUI
import XCTest
@testable import BobPanel

/// A card window's presses and keys: held with Undo, asked in the window or
/// sent, and no word lost on the way. The client is never started; every
/// write lands in a list instead.
@MainActor
final class CardTopRowTests: XCTestCase {
    private final class Wire {
        var sent: [CardSend] = []
        var answer = ActionResult(ok: true, detail: "")
    }

    private struct Desk {
        let view: CardWindowView
        let tile: BoardCardActions
        let state: BoardState
        let model: CardWindowModel
        let presses: LookPresses
        let wire: Wire
    }

    private func desk(_ column: String = "backlog", seconds: Double = 60,
                      agents: String = "",
                      _ change: (inout BoardCard) -> Void = { _ in }) -> Desk {
        var card = BoardCard()
        card.id = "c"
        card.column = column
        card.title = "Card c"
        card.project = "alpha"
        card.tool = "claude"
        card.planPath = "/p/plan.md"
        change(&card)
        let client = DaemonClient()
        var board = Board()
        board.available = true
        board.dispatchEnabled = true
        board.tools = ["claude"]
        board.cards = [card]
        if !agents.isEmpty { client.snapshot = AgentRows.snapshot(agents) }
        client.snapshot.board = board
        client.boardFeed.take(client.snapshot)
        let state = BoardState()
        state.openEditor(card, client: client)
        let model = state.cardModel(card.id) ?? CardWindowModel(card: card)
        let presses = LookPresses(seconds: seconds, count: { _ in })
        let wire = Wire()
        let transport: @MainActor (CardSend) async -> ActionResult = { write in
            wire.sent.append(write)
            return wire.answer
        }
        let view = CardWindowView(client: client, state: state, card: card, model: model,
                                  presses: presses, transport: transport)
        let tile = BoardCardActions(state: state, client: client, presses: presses,
                                    transport: transport)
        return Desk(view: view, tile: tile, state: state, model: model, presses: presses,
                    wire: wire)
    }

    private func settle() async {
        for _ in 0..<60 { await Task.yield() }
        try? await Task.sleep(nanoseconds: 30_000_000)
    }

    func testUndoSendsNothingAndWaitingSendsOnce() async {
        let undone = desk()
        XCTAssertEqual(undone.view.slot, .verb(.start))
        XCTAssertTrue(undone.view.press(.main))
        XCTAssertEqual(undone.view.slot, .held(.start), "the same verb, dim")
        undone.presses.undo()
        await settle()
        XCTAssertTrue(undone.wire.sent.isEmpty)

        let waited = desk()
        XCTAssertTrue(waited.view.press(.main))
        // The tile's press of the same verb replaces the window's.
        waited.tile.press(.start, waited.view.card, via: .tile)
        waited.presses.flush()
        await settle()
        XCTAssertEqual(waited.wire.sent, [.dispatch("c", skipPlanGate: false,
                                                    ownTerminal: false)])
    }

    /// One approval shows one Undo wherever it was pressed, and carries the
    /// wording read at the press.
    func testAnApprovalIsOnePress() async {
        let d = desk()
        d.presses.press(id: "card:c:approve", words: "Approving", counts: nil) {
            XCTFail("the first press is replaced, never sent")
        }
        d.view.actions.approve(d.view.card, digest: "abc")
        XCTAssertEqual(d.presses.current?.id, "card:c:approve")
        d.presses.flush()
        await settle()
        XCTAssertEqual(d.wire.sent, [.approve("c", planPath: "/p/plan.md", digest: "abc")])
    }

    func testAQuestionIsAskedInTheWindowAndAnsweredOnce() async throws {
        let d = desk { $0.planPath = "" }
        XCTAssertTrue(d.view.press(.main))
        XCTAssertNil(d.state.cardAsk, "the board does not draw it as well")
        let question = try XCTUnwrap(d.state.windowAsk)
        XCTAssertEqual(question.verb, .startUnplanned)
        XCTAssertFalse(d.view.press(.main), "the question has the keys")
        d.view.actions.confirm(question)
        d.view.actions.confirm(question)
        await settle()
        XCTAssertEqual(d.wire.sent, [.dispatch("c", skipPlanGate: true, ownTerminal: false)])

        // The window closed before the Mac refused: the board asks, since a
        // closed window draws nothing.
        let closed = desk()
        closed.wire.answer = ActionResult(ok: false, detail: "this card has no plan yet")
        XCTAssertTrue(closed.view.press(.main))
        closed.state.closeCard("c")
        closed.presses.flush()
        await settle()
        XCTAssertNil(closed.state.windowAsk)
        XCTAssertEqual(closed.state.cardAsk?.verb, .startUnplanned)
    }

    func testEscapeClosesOneThingAtATime() {
        let d = desk()
        XCTAssertTrue(d.view.press(.edit))
        XCTAssertEqual(d.model.page, .edit)
        XCTAssertTrue(d.view.press(.remove))
        XCTAssertNotNil(d.state.windowAsk)
        XCTAssertTrue(d.view.press(.escape))
        XCTAssertNil(d.state.windowAsk)
        XCTAssertEqual(d.model.page, .edit, "the question only")
        XCTAssertTrue(d.view.press(.escape))
        XCTAssertEqual(d.model.page, .tab(.summary))
        XCTAssertNil(d.presses.current, "nothing was typed, so nothing to undo")
        XCTAssertTrue(d.view.press(.escape))
        XCTAssertFalse(d.state.isOpen("c"))
    }

    func testCancelPutsTheWordsBackAndUndoBringsThemAgain() {
        let d = desk()
        d.model.page = .tab(.plan)
        XCTAssertTrue(d.view.press(.edit))
        d.model.editor.draft.title = "Typed over"
        XCTAssertEqual(d.model.editedFields(d.view.card), ["Title"])
        d.view.cancelEdit()
        XCTAssertEqual(d.model.editor.draft.title, "Card c")
        XCTAssertEqual(d.model.page, .tab(.plan), "back to the page before")
        d.presses.undo()
        XCTAssertEqual(d.model.editor.draft.title, "Typed over")
        XCTAssertEqual(d.model.page, .edit)
    }

    /// A refusal stands until its own verb is pressed again or it is put away.
    func testARefusalStaysUntilItsOwnNextPress() async {
        let d = desk()
        d.state.refuse("c", "No places are free.", press: .done)
        XCTAssertEqual(d.view.refusal, "No places are free.")
        d.view.actions.press(.start, d.view.card, via: .cardWindow)
        XCTAssertEqual(d.view.refusal, "No places are free.", "it was Done that was refused")
        d.view.actions.putAway("c")
        XCTAssertEqual(d.view.refusal, "")
    }

    /// Answer sends nothing: Summary shows, and the question wants the keys.
    func testAnswerShowsTheQuestion() async {
        let d = desk("in_progress") {
            $0.decisionDue = true
            $0.decisionQuestion = "Which way?"
        }
        d.model.page = .tab(.work)
        XCTAssertEqual(d.view.slot, .verb(.answer))
        XCTAssertTrue(d.view.press(.main))
        XCTAssertEqual(d.model.page, .tab(.summary))
        XCTAssertEqual(d.model.focusQuestion, 1)
        XCTAssertTrue(d.view.pageAsks, "the page holds the filled button")
        await settle()
        XCTAssertTrue(d.wire.sent.isEmpty)
    }

    /// The list leaves out what stands in the window already.
    func testTheListOffersEverythingElse() {
        let d = desk()
        var actions = d.view.actions
        actions.leavesOut = ["open"]
        actions.leadsWithMain = false
        let ids = actions.menu(d.view.card).map(\.id)
        XCTAssertFalse(ids.contains("open"))
        XCTAssertFalse(ids.contains("verb:start"))
        XCTAssertTrue(ids.contains("edit"))
        XCTAssertEqual(ids.last, "verb:remove")
    }

    // MARK: - Chat and Terminal

    /// The buttons the row offers, as `chat` and `terminal`.
    private func offered(_ d: Desk) -> [String] {
        d.view.doorIcons.filter(\.enabled).map(\.id)
    }

    func testChatAndTerminalStandForTheCardsAgent() {
        let near = desk("in_progress", agents: AgentRows.row("s", own: true)) {
            $0.sessionId = "s"; $0.linkState = "live"
        }
        XCTAssertEqual(offered(near), ["chat", "terminal"])
        XCTAssertEqual(near.view.doors.firstTitle, "Chat")
        let far = desk("in_progress", agents: AgentRows.row("s")) {
            $0.sessionId = "s"; $0.linkState = "live"
        }
        XCTAssertEqual(offered(far), ["chat"], "no terminal to reach, and its page opens")
        XCTAssertEqual(far.view.doors.firstTitle, "Open agent", "its page has no chat")
        XCTAssertFalse(far.view.press(.jump), "the key does nothing without a terminal")
        let editor = desk("in_progress", agents: AgentRows.row("s", jump: true)) {
            $0.sessionId = "s"; $0.linkState = "live"
        }
        XCTAssertEqual(offered(editor), ["chat", "terminal"], "an editor's terminal is reached")
        XCTAssertEqual(editor.view.doors.firstTitle, "Open agent", "and it still has no chat")
    }

    func testAnAgentThatIsGoneIsSaidInWords() {
        let ended = desk("in_progress", agents: AgentRows.row("other")) {
            $0.sessionId = "s"; $0.linkState = "ended"
        }
        XCTAssertEqual(ended.view.doors.standing, .ended)
        XCTAssertEqual(offered(ended), [])
        XCTAssertFalse(ended.view.doors.short.isEmpty)
        XCTAssertFalse(ended.view.doors.sentence.isEmpty)
        let lost = desk("in_progress", agents: AgentRows.row("other")) {
            $0.sessionId = "s"; $0.linkState = "live"
        }
        XCTAssertEqual(lost.view.doors.standing, .unlisted)

        let untouched = desk("backlog", agents: AgentRows.row("other"))
        XCTAssertEqual(untouched.view.doors, CardSessionDoors(), "never started: nothing at all")
        let starting = desk("in_progress", agents: AgentRows.row("other")) {
            $0.sessionId = "s"; $0.linkState = "dispatching"
        }
        XCTAssertEqual(starting.view.doors, CardSessionDoors(), "on its way is not ended")
        let unread = desk("in_progress") { $0.sessionId = "s"; $0.linkState = "ended" }
        XCTAssertEqual(unread.view.doors, CardSessionDoors(), "before the first picture")
    }

    func testBothOpenTheSameAgent() {
        let both = [AgentRows.row("own", own: true), AgentRows.row("helper", own: true)]
            .joined(separator: ",")
        let done = desk("done", agents: both) { $0.sessionId = "own"; $0.reviewSessionId = "helper" }
        XCTAssertEqual(done.view.doors.session, "helper", "the reviewer first, in Done")
        let working = desk("in_progress", agents: both) {
            $0.sessionId = "own"; $0.reviewSessionId = "helper"
        }
        XCTAssertEqual(working.view.doors.session, "own")
        let planning = desk("prep", agents: both) {
            $0.sessionId = "own"; $0.refineSessionId = "helper"; $0.refineState = "live"
        }
        XCTAssertEqual(planning.view.doors.session, "helper", "the planner while it plans")
        let reachable = desk("done", agents: [AgentRows.row("own", own: true),
                                              AgentRows.row("helper")].joined(separator: ",")) {
            $0.sessionId = "own"; $0.reviewSessionId = "helper"
        }
        XCTAssertEqual(reachable.view.doors.session, "own", "the one with a terminal, as Jump does")
    }

    func testEitherPressBringsTheAgentForwardAndLeavesTheCard() {
        let d = desk("in_progress", agents: AgentRows.row("s", own: true)) {
            $0.sessionId = "s"; $0.linkState = "live"
        }
        var heard: [(String?, [String: Bool])] = []
        let token = NotificationCenter.default.addObserver(
            forName: .panelShowSession, object: nil, queue: nil) { note in
                heard.append((note.object as? String, note.userInfo as? [String: Bool] ?? [:]))
            }
        defer { NotificationCenter.default.removeObserver(token) }
        d.view.openDoor(.chat, from: .topBar)
        XCTAssertTrue(d.view.press(.jump))
        XCTAssertEqual(heard.map(\.0), ["s", "s"])
        XCTAssertEqual(heard.map(\.1), [["chat": true, "front": true],
                                        ["terminal": true, "raw": true, "front": true]])
        XCTAssertTrue(d.state.isOpen("c"), "the card's window stays")
    }

    func testTheReturnThatOpenedAnAgentDoesNotTypeIntoIt() {
        // Another test's Return, let go.
        XCTAssertFalse(HeldReturn.swallows(code: 36, repeats: false))
        XCTAssertFalse(HeldReturn.swallows(code: 36, repeats: true))
        HeldReturn.opened()
        XCTAssertTrue(HeldReturn.swallows(code: 36, repeats: true))
        XCTAssertFalse(HeldReturn.swallows(code: 0, repeats: true))
        XCTAssertTrue(HeldReturn.swallows(code: 76, repeats: true))
        XCTAssertFalse(HeldReturn.swallows(code: 36, repeats: false), "let go and pressed again")
        XCTAssertFalse(HeldReturn.swallows(code: 36, repeats: true))
    }

    /// Chat is the chat and Terminal the terminal, whatever the setting.
    func testTheViewNamedIsTheViewShown() {
        XCTAssertEqual(CardSessionDoors.tab(CardSessionDoors.userInfo(.chat)), .chat)
        XCTAssertEqual(CardSessionDoors.tab(CardSessionDoors.userInfo(.terminal)), .terminal)
        XCTAssertNil(CardSessionDoors.tab(["terminal": true]), "another jump keeps the tab")
        XCTAssertNil(CardSessionDoors.tab(nil))
        for preference in [true, false] {
            // A standing agent opens in its own tab, by the same two words.
            XCTAssertTrue(CommChat.showsChat(preference: preference, phone: false,
                flipped: ChiefPlacement.flippedForChat(preference: preference)))
            XCTAssertFalse(CommChat.showsChat(preference: preference, phone: false,
                flipped: ChiefPlacement.flippedForTerminal(preference: preference)))
        }
    }

    /// The words outlive the title and the verb's words; icons come last.
    func testTheWordsGoLastInANarrowRow() {
        XCTAssertEqual(CardRowFit.allCases.map(\.writesDoors), [true, true, false])
        XCTAssertEqual(CardRowFit.allCases.map(\.shortWords), [false, true, true])
        let d = desk("done", agents: AgentRows.row("s", own: true)) {
            $0.title = String(repeating: "Long name ", count: 9)
            $0.sessionId = "s"
            $0.worktreeBranch = "card/b"
            $0.reviewMergeOffered = true
        }
        func least(_ fit: CardRowFit) -> CGFloat {
            NSHostingView(rootView: d.view.row(fit).fixedSize()).fittingSize.width
        }
        XCTAssertLessThanOrEqual(least(.full), 900, "in words in a window of 900")
        XCTAssertLessThanOrEqual(least(.icons), CardWindowMetrics.minWidth)
        XCTAssertLessThan(least(.icons), least(.short))
    }

    /// At the narrowest window and every text size the row's button and the
    /// tabs are inside it, whatever the card is called.
    func testTheRowFitsTheNarrowestWindow() {
        let d = desk { $0.title = String(repeating: "Long name ", count: 9) }
        let host = NSHostingView(rootView: d.view.topRow
            .frame(width: CardWindowMetrics.minWidth))
        host.layoutSubtreeIfNeeded()
        XCTAssertLessThanOrEqual(host.fittingSize.width, CardWindowMetrics.minWidth)
    }
}

/// Made-up agents in the shape the board's agents arrive in.
enum AgentRows {
    /// `own`: its terminal is one Dark Army hosts.
    static func row(_ id: String, name: String = "Vex", own: Bool = false,
                    jump: Bool = false) -> String {
        """
        {"session_id": "\(id)", "nickname": "\(name)", "alive": true, "own_terminal": \(own),
         "can_jump": \(jump)}
        """
    }

    @MainActor
    static func snapshot(_ running: String) -> Snapshot {
        let text = "{\"generated_at\": 5, \"agents\": {\"running\": [\(running)]}}"
        guard let snap = try? JSONDecoder().decode(Snapshot.self, from: Data(text.utf8))
        else { XCTFail("the made-up agents did not decode"); return Snapshot() }
        return snap
    }
}
