import XCTest
@testable import BobPanel

/// The importance number as the panel sees it: a tolerant decode, the fold of
/// `""` onto `"0"`, and the term's place in `cardOrder` — below the Done
/// review clause and above `position`.
///
/// `ReviewPinTests.swift`'s shape, and for its reason: `cardOrder` is static
/// and pure, so the whole rule is testable with four cards and no view.
final class CardPriorityOrderTests: XCTestCase {

    private func card(_ json: String) throws -> BoardCard {
        try JSONDecoder().decode(BoardCard.self, from: Data(json.utf8))
    }

    private func make(_ id: String, priority: String = "",
                      position: Double = 0, createdAt: Double = 0,
                      closedBy: String = "",
                      reviewedAt: Double? = nil) -> BoardCard {
        var c = BoardCard()
        c.id = id
        c.priority = priority
        c.position = position
        c.createdAt = createdAt
        c.closedBy = closedBy
        c.reviewedAt = reviewedAt
        return c
    }

    // MARK: - Decoding

    /// A daemon from before the column ships sends no key at all, and Swift's
    /// synthesized `Decodable` throws on a missing key even where the property
    /// has a default. Absent must read as unscored.
    func testAnAbsentPriorityDecodesAsUnscored() throws {
        let old = try card(#"{"id":"a","title":"t"}"#)
        XCTAssertEqual(old.priority, "")
        XCTAssertEqual(old.priorityValue, 0)
        let scored = try card(#"{"id":"b","title":"t","priority":"75"}"#)
        XCTAssertEqual(scored.priority, "75")
        XCTAssertEqual(scored.priorityValue, 75)
        // Nonsense that somehow reached the wire is not a score.
        XCTAssertEqual(make("c", priority: "high").priorityValue, 0)
        // Unscored and zero fold together in the sort, as SQLite's `CAST`
        // does, and differ on the card face.
        let unscored = make("d"), zero = make("e", priority: "0")
        XCTAssertEqual(unscored.priorityValue, zero.priorityValue)
        XCTAssertTrue(unscored.priority.isEmpty)
        XCTAssertFalse(zero.priority.isEmpty)
    }

    // MARK: - The order

    /// Highest first, in every column, and above `position` — so a drag
    /// cannot lift a card over one that is more important.
    func testHigherPrioritiesLeadEveryColumn() {
        let ninety = make("z", priority: "90", position: 99)
        let fifty = make("a", priority: "50", position: 1)
        for column: BoardColumn in [.prep, .backlog, .inProgress, .done] {
            XCTAssertTrue(BoardVisible.cardOrder(ninety, fifty, column: column))
            XCTAssertFalse(BoardVisible.cardOrder(fifty, ninety, column: column))
        }
    }

    /// Cards that share a number fall to `position` — which is what makes a
    /// drag meaningful between them, and only between them.
    func testASharedNumberFallsToPositionThenCreatedAtThenId() {
        let first = make("b", priority: "50", position: 1)
        let second = make("a", priority: "50", position: 2)
        XCTAssertTrue(BoardVisible.cardOrder(first, second, column: .backlog))
        XCTAssertFalse(BoardVisible.cardOrder(second, first, column: .backlog))

        let early = make("b", priority: "50", createdAt: 1)
        let late = make("a", priority: "50", createdAt: 2)
        XCTAssertTrue(BoardVisible.cardOrder(early, late, column: .backlog))

        let tieA = make("a", priority: "50"), tieB = make("b", priority: "50")
        XCTAssertTrue(BoardVisible.cardOrder(tieA, tieB, column: .backlog))
    }

    /// An unscored card sits with the zeroes at the bottom of its column, and
    /// the two are ordered between themselves by the drag.
    func testUnscoredCardsSitWithTheZeroesAndAreDragOrderedBetweenThemselves() {
        let scored = make("a", priority: "1", position: 99)
        let unscored = make("b", position: 1)
        let zero = make("c", priority: "0", position: 2)
        XCTAssertTrue(BoardVisible.cardOrder(scored, unscored, column: .backlog))
        XCTAssertTrue(BoardVisible.cardOrder(unscored, zero, column: .backlog))
        XCTAssertFalse(BoardVisible.cardOrder(zero, unscored, column: .backlog))
    }

    /// **The Done review clause stays first.** A high-priority Done card
    /// ahead of an unacknowledged agent close would reintroduce exactly the
    /// scroll-below-the-fold failure `ReviewPinTests` exists to prevent.
    func testTheDoneReviewClauseStillBeatsAHigherPriority() {
        let pending = make("z", priority: "0", closedBy: "s1")
        let important = make("a", priority: "100", closedBy: "s2",
                             reviewedAt: 5)
        XCTAssertTrue(BoardVisible.cardOrder(pending, important, column: .done))
        XCTAssertFalse(BoardVisible.cardOrder(important, pending, column: .done))
        // …and outside Done the clause buys nothing: the number decides.
        XCTAssertTrue(BoardVisible.cardOrder(important, pending,
                                          column: .backlog))
    }

}
