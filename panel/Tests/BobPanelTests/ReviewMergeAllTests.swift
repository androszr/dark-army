import XCTest
@testable import BobPanel

/// The Done column's one press for every card offered Review & merge.
final class ReviewMergeAllTests: XCTestCase {

    private func card(_ id: String, column: String = "done",
                      branch: String = "card/x", offered: Bool = true,
                      running: Bool = false) throws -> BoardCard {
        let json = """
        {"id": "\(id)", "column_name": "\(column)", "title": "t-\(id)",
         "worktree_branch": "\(branch)", "review_merge_offered": \(offered),
         "review_merge_running": \(running)}
        """
        return try JSONDecoder().decode(BoardCard.self, from: Data(json.utf8))
    }

    func testReachesOnlyTheCardsEachTileWouldOffer() throws {
        let cards = [
            try card("a"),
            try card("merged", offered: false),        // daemon withholds it
            try card("running", running: true),        // already reviewing
            try card("nobranch", branch: ""),
            try card("backlog", column: "backlog"),
            try card("b"),
        ]
        XCTAssertEqual(ReviewMergeAll.ids(cards), ["a", "b"])
    }

    func testNothingOfferedMeansNoPresses() throws {
        XCTAssertEqual(ReviewMergeAll.ids([try card("x", offered: false)]), [])
        XCTAssertEqual(ReviewMergeAll.ids([]), [])
    }

    func testLabelCountsThenAsks() {
        XCTAssertEqual(ReviewMergeAll.label(count: 9, armed: false),
                       "REVIEW & MERGE ALL (9)")
        XCTAssertEqual(ReviewMergeAll.label(count: 9, armed: true),
                       "Review and merge all 9 into main?")
    }

    private func batchCard(_ id: String, offered: Bool = true, running: Bool = false,
                           merge: String = "", column: String = "done") throws -> BoardCard {
        let json = """
        {"id": "\(id)", "column_name": "\(column)", "title": "t-\(id)",
         "worktree_branch": "card/x", "review_merge_offered": \(offered),
         "review_merge_running": \(running), "merge_state": "\(merge)"}
        """
        return try JSONDecoder().decode(BoardCard.self, from: Data(json.utf8))
    }

    func testJustPressedCountsNothingDone() throws {
        // Accepted but not yet reported at work: still offered and idle.
        let cards = [try batchCard("a"), try batchCard("b")]
        let p = ReviewMergeAll.progress(batch: ["a", "b"], cards: cards,
                                        seenBusy: [], refused: [])
        XCTAssertEqual(p.done, 0)
        XCTAssertEqual(p.total, 2)
    }

    func testCountsFinishedRefusedAndGoneCards() throws {
        let cards = [
            try batchCard("running", offered: false, running: true),
            try batchCard("merging", offered: false, merge: "merging"),
            try batchCard("merged", offered: false, merge: "merged"),
            try batchCard("stopped"),               // seen at work, now idle
            try batchCard("refused"),
            try batchCard("moved", column: "in_progress"),
        ]
        let p = ReviewMergeAll.progress(
            batch: ["running", "merging", "merged", "stopped", "refused",
                    "moved", "deleted"],
            cards: cards, seenBusy: ["running", "merging", "stopped"],
            refused: ["refused"])
        XCTAssertEqual(p.done, 5)
        XCTAssertEqual(p.total, 7)
    }

    func testProgressLine() {
        XCTAssertEqual(ReviewMergeAll.progressLine(done: 2, total: 5),
                       "Reviewing and merging — 2 of 5 done")
    }
}
