import XCTest
@testable import BobPanel

/// The labels in the board's search field, and what taking one away does.
@MainActor
final class BoardSearchTokensTests: XCTestCase {
    private func card(_ id: String, _ change: (inout BoardCard) -> Void = { _ in }) -> BoardCard {
        var card = BoardCard()
        card.id = String(repeating: id, count: 32)
        card.title = "Card \(id)"
        change(&card)
        return card
    }

    private func state() -> BoardState {
        // `filterProject` saves the choice, and the next board reads it.
        addTeardownBlock { PanelPlacement.saveBoardProjects([]) }
        let state = BoardState()
        state.projectFilter = []
        state.query = ""
        return state
    }

    func testEveryChoiceIsALabelAndTakingItAwayWritesBack() {
        let state = state()
        let goal = card("a") { $0.kind = "goal" }
        state.toggleFacet(.needsYou, "needs_you")
        state.toggleFacet(.kind, "scout")
        state.filterProject("alpha")
        state.setGoal(goal.id)
        state.query = CardToken.query(for: card("b"))
        let tokens = state.searchTokens(cards: [goal, card("b")])
        XCTAssertEqual(tokens.map(\.kind), [.facet(.needsYou, "needs_you"), .project("alpha"),
                                            .goal, .facet(.kind, "scout"), .card])
        XCTAssertEqual(tokens[2].words, "Card a")
        XCTAssertEqual(tokens[4].words, "Card b")
        XCTAssertEqual(BoardSearchTokens.text(state.query), "", "a named card is a label, not text")
        for token in tokens { state.remove(token) }
        XCTAssertFalse(state.searching)
        XCTAssertTrue(state.projectFilter.isEmpty)
        XCTAssertTrue(state.searchTokens(cards: []).isEmpty)
    }

    func testAGoalKeepsItsOwnCardsAndANamedCardPassesIt() {
        let state = state()
        let goal = card("a") { $0.kind = "goal" }
        let child = card("b") { $0.goalId = goal.id }
        let other = card("c")
        state.setGoal(goal.id)
        XCTAssertEqual([goal, child, other].map(state.shows), [true, true, false])
        state.query = CardToken.query(for: other)
        XCTAssertTrue(state.shows(other))
        state.clearSearch()
        XCTAssertTrue([goal, child, other].allSatisfy(state.shows))
    }

    func testClearSearchKeepsTheProjectAndTheLineCounts() {
        let state = state()
        state.filterProject("alpha")
        state.query = "rail"
        XCTAssertTrue(state.searching)
        state.clearSearch()
        XCTAssertFalse(state.searching)
        XCTAssertEqual(state.projectFilter, ["alpha"])
        XCTAssertNil(BoardSearchTokens.matchLine(3, narrowed: false))
        XCTAssertEqual(BoardSearchTokens.matchLine(1, narrowed: true), "1 card matches")
        XCTAssertEqual(BoardSearchTokens.matchLine(0, narrowed: true), "0 cards match")
    }
}
