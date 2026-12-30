import XCTest
@testable import BobPanel

/// `BoardSort` — how the cards stand inside a column. The phone carries the
/// same rule byte for byte (`test_mac_board_columns.py`).
final class BoardSortTests: XCTestCase {
    private func card(_ id: String, title: String = "", epic: String = "",
                      epicTitle: String = "", project: String = "",
                      score: Int = 0, addedAt: Double = 0) -> BoardSort.Card {
        BoardSort.Card(id: id, title: title, epic: epic, epicTitle: epicTitle,
                       project: project, score: score, addedAt: addedAt)
    }

    /// As the board gives them: score, then place, date and id.
    private var cards: [BoardSort.Card] {
        [card("a", title: "delta", epic: "e2", epicTitle: "Zoo", project: "beta",
              score: 90, addedAt: 10),
         card("b", title: "Alpha", epic: "e1", epicTitle: "Ark", project: "gamma",
              score: 50, addedAt: 30),
         card("c", title: "charlie", epic: "e2", epicTitle: "Zoo", project: "Alpha",
              score: 20, addedAt: 20),
         card("d", title: "Bravo", epic: "e3", epicTitle: "ark", project: "beta",
              score: 10, addedAt: 40)]
    }

    private func order(_ cards: [BoardSort.Card], _ sort: BoardSort,
                       turned: Bool = false) -> String {
        BoardSort.order(cards, by: sort, turned: turned).joined()
    }

    func testEachOrderAndItsDirection() {
        XCTAssertEqual(order(cards, .score), "abcd")
        XCTAssertEqual(order(cards, .score, turned: true), "dcba")
        // Two epics of one name stay apart, and inside an epic the given
        // order holds whichever way round the epics stand.
        XCTAssertEqual(order(cards, .epic), "bdac")
        XCTAssertEqual(order(cards, .epic, turned: true), "acdb")
        XCTAssertEqual(order(cards, .name), "bdca")
        XCTAssertEqual(order(cards, .name, turned: true), "acdb")
        XCTAssertEqual(order(cards, .added), "dbca")
        XCTAssertEqual(order(cards, .added, turned: true), "acbd")
        XCTAssertEqual(order(cards, .project), "cadb")
        XCTAssertEqual(order(cards, .project, turned: true), "badc")
        XCTAssertEqual(BoardSort.named("name"), .name)
        XCTAssertEqual(BoardSort.named("cost"), .score)
        XCTAssertEqual(BoardSort.words(.score, turned: false), "")
        XCTAssertEqual(BoardSort.words(.added, turned: false), "sorted by date added")
        XCTAssertEqual(BoardSort.words(.name, turned: true), "sorted by name, turned round")
        XCTAssertTrue(BoardSort.ranksByHand(.score, turned: false))
        XCTAssertFalse(BoardSort.ranksByHand(.score, turned: true))
        XCTAssertFalse(BoardSort.ranksByHand(.name, turned: false))
    }

    func testMissingValuesStandLastBothWaysAndTiesKeepTheGivenOrder() {
        let cards = [card("x"),
                     card("p", title: "same", epic: "e", epicTitle: "E",
                          project: "one", score: 5, addedAt: 5),
                     card("y"),
                     card("q", title: "Same", epic: "e", epicTitle: "E",
                          project: "One", score: 5, addedAt: 5)]
        XCTAssertEqual(order(cards, .score, turned: true), "pqxy")
        for sort in BoardSort.allCases where sort != .score {
            XCTAssertEqual(order(cards, sort), "pqxy", "\(sort)")
            XCTAssertEqual(order(cards, sort, turned: true), "pqxy", "\(sort)")
        }
    }

    func testTheMemoSortsOnceForEqualCards() {
        let memo = BoardSort.Memo()
        XCTAssertEqual(memo.order(cards, by: .name, turned: false).joined(), "bdca")
        XCTAssertEqual(memo.order(cards, by: .name, turned: false).joined(), "bdca")
        XCTAssertEqual(memo.sorts, 1)
        var renamed = cards
        renamed[0].title = "aaa"
        XCTAssertEqual(memo.order(renamed, by: .name, turned: false).joined(), "abdc")
        XCTAssertEqual(memo.sorts, 2)
        _ = memo.order(renamed, by: .name, turned: true)
        XCTAssertEqual(memo.sorts, 3)
        XCTAssertEqual(memo.order(renamed, by: .score, turned: false).joined(), "abcd")
        XCTAssertEqual(memo.sorts, 3, "today's board runs no sort")
    }
}
