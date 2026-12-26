import XCTest
@testable import BobPanel

/// `BoardTileFacts` is each tile's slice of `BoardState`: a press about one
/// card must change that card's facts and leave every other card's equal,
/// which is what lets `.equatable()` skip redrawing the rest of the board.
@MainActor
final class BoardTileFactsTests: XCTestCase {
    private func card(_ id: String, _ column: BoardColumn = .prep) -> BoardCard {
        var card = BoardCard()
        card.id = id
        card.column = column.rawValue
        card.project = "alpha"
        card.title = "Card \(id)"
        return card
    }

    private func openState() -> BoardState {
        let state = BoardState()
        state.projectFilter = []
        state.query = ""
        return state
    }

    func testAPressAboutOneCardLeavesTheOthersEqual() {
        let state = openState()
        let chrome = BoardChrome(Board())
        let a = card("a"), b = card("b")
        let before = BoardTileFacts(card: b, state: state, chrome: chrome)
        state.askCard(BoardCardAsk(cardId: "a", verb: .remove))
        state.starting.insert("a")
        state.refusals["a"] = "no"
        state.drag.dropTarget = .card("a")
        XCTAssertEqual(BoardTileFacts(card: b, state: state, chrome: chrome), before)
        let facts = BoardTileFacts(card: a, state: state, chrome: chrome)
        XCTAssertEqual(facts.ask?.verb, .remove)
        XCTAssertTrue(facts.starting)
        XCTAssertTrue(facts.dropTargeted)
        XCTAssertEqual(facts.refusal, "no")
        XCTAssertNil(BoardTileFacts(card: a, state: state, chrome: chrome,
                                    askAtEdge: true).ask)
    }

    /// The newest question replaces the one before it, and it is answered once.
    func testOneQuestionAtATime() {
        let state = openState()
        let chrome = BoardChrome(Board())
        let a = card("a", .done), b = card("b", .done)
        state.askCard(BoardCardAsk(cardId: "a", verb: .merge))
        let first = state.cardAsk
        state.askCard(BoardCardAsk(cardId: "b", verb: .remove))
        XCTAssertNil(BoardTileFacts(card: a, state: state, chrome: chrome).ask)
        XCTAssertEqual(BoardTileFacts(card: b, state: state, chrome: chrome).ask?.verb,
                       .remove)
        guard let second = state.cardAsk, let first else { return XCTFail("no question") }
        XCTAssertTrue(state.answer(second))
        XCTAssertFalse(state.answer(second))
        XCTAssertFalse(state.answer(first))
    }

    func testSelectModeReachesOnlyItsOwnRow() {
        let state = openState()
        let chrome = BoardChrome(Board())
        let prep = card("p"), backlog = card("b", .backlog)
        state.enterRowSelection(.prep)
        let p = BoardTileFacts(card: prep, state: state, chrome: chrome)
        XCTAssertEqual(p.selectingRow, .prep)
        XCTAssertFalse(p.ticked)
        XCTAssertNil(BoardTileFacts(card: backlog, state: state, chrome: chrome).selectingRow)
        state.rowSelection = ["p"]
        let ticked = BoardTileFacts(card: prep, state: state, chrome: chrome)
        XCTAssertTrue(ticked.ticked)
        XCTAssertTrue(ticked.tickAdmitted, "a ticked card may always be unticked")
        XCTAssertNotEqual(ticked, p)
    }
}
