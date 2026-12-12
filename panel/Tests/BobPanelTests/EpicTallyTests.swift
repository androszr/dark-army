import XCTest
@testable import BobPanel

/// `EpicTally` counts every epic in one pass; it must give exactly what the
/// per-epic `BoardEpics.stageCounts` gave, and a row's members in board order.
final class EpicTallyTests: XCTestCase {
    private func card(_ id: String, epic: String, column: String) -> BoardCard {
        var c = BoardCard()
        c.id = id
        c.epicId = epic
        c.column = column
        return c
    }

    func testStagesMatchPerEpicCount() {
        let board = [
            card("a", epic: "e1", column: "prep"),
            card("b", epic: "e1", column: "backlog"),
            card("c", epic: "e1", column: "done"),
            card("d", epic: "e2", column: "in_progress"),
            card("e", epic: "e1", column: "backlog"),
            card("f", epic: "", column: "prep"),
            card("g", epic: "e2", column: "elsewhere"),
        ]
        let tally = EpicTally(row: board.filter { $0.column == "backlog" }, board: board)
        let pairs = board.map { (epic: $0.epicId, row: $0.column) }
        for epic in ["e1", "e2"] {
            XCTAssertEqual(tally.stages[epic], BoardEpics.stageCounts(epic, cards: pairs))
        }
        XCTAssertNil(tally.stages[""])
        XCTAssertEqual(tally.members["e1"]?.map(\.id), ["b", "e"])
        XCTAssertNil(tally.members["e2"])
    }
}
