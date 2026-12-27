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
