import XCTest
@testable import BobPanel

/// The board's columns: which stand open at a width, what gives way first,
/// how a column is ordered and what a drop on it says.
final class BoardColumnsTests: XCTestCase {
    private typealias Rule = BoardColumnsRule

    private func shape(_ width: Double, narrow: Bool = false, folded: Set<String> = [],
                       last: String? = nil) -> Rule.Shape {
        Rule.shape(width: width, windowNarrow: narrow, folded: folded, lastOpened: last)
    }

    func testTheOrderAndTheTableOfWidths() {
        XCTAssertEqual(Rule.order, ["in_progress", "queue", "done", "backlog", "prep"])
        for width in [1200.0, 1440] {
            XCTAssertEqual(shape(width), .columns(open: Rule.order, strips: []))
        }
        for width in [1160.0, 1100] {
            XCTAssertEqual(shape(width), .columns(
                open: ["in_progress", "queue", "done", "backlog"], strips: ["prep"]))
        }
        XCTAssertEqual(shape(970), .columns(open: ["in_progress", "queue", "done"],
                                            strips: ["backlog", "prep"]))
        for width in [820.0, 760, 672] {
            XCTAssertEqual(shape(width), .columns(open: ["in_progress", "done"],
                                                  strips: ["queue", "backlog", "prep"]))
        }
        for width in [671.0, 618, 600] { XCTAssertEqual(shape(width), .stage) }
        XCTAssertEqual(shape(1400, narrow: true), .stage)
    }

    func testAFoldStaysAStripAndAPressedStripStaysOpen() {
        for id in Rule.order {
            XCTAssertEqual(shape(1600, folded: [id]),
                           .columns(open: Rule.order.filter { $0 != id }, strips: [id]))
        }
        XCTAssertEqual(shape(1600, folded: Set(Rule.order)),
                       .columns(open: [], strips: Rule.order))
        // A fold makes the room the width rule would have taken.
        XCTAssertEqual(shape(1100, folded: ["queue"]), .columns(
            open: ["in_progress", "done", "backlog", "prep"], strips: ["queue"]))
        XCTAssertEqual(shape(1160, last: "prep"), .columns(
            open: ["in_progress", "queue", "done", "prep"], strips: ["backlog"]))
        XCTAssertEqual(shape(970, last: "backlog"), .columns(
            open: ["in_progress", "done", "backlog"], strips: ["queue", "prep"]))
        XCTAssertEqual(shape(820, last: "prep"), .columns(
            open: ["in_progress", "done", "prep"], strips: ["queue", "backlog"]))
    }

    func testTheColumnsFillTheRoomAndNeverMore() {
        for width in stride(from: 672.0, through: 2400, by: 38) {
            for last in [nil, "prep", "backlog", "queue"] {
                guard case .columns(let open, let strips) = shape(width, last: last)
                else { return XCTFail("\(width) is wide enough for columns") }
                let widths = Rule.widths(columns: Rule.order, strips: Set(strips), room: width)
                XCTAssertEqual(widths.reduce(0, +) + 4 * Rule.gap, width, accuracy: 0.01)
                XCTAssertFalse(open.isEmpty)
                for (id, wide) in zip(Rule.order, widths) where strips.contains(id) {
                    XCTAssertEqual(wide, Rule.strip)
                }
            }
        }
    }

    func testADropSaysWhatItDoes() {
        XCTAssertEqual(Rule.order.map { Rule.dropWords($0, launching: true) },
                       ["Drop to start", "Add to the queue", "Mark as done",
                        "Move to Backlog", "Move to Prep"])
        XCTAssertEqual(Rule.dropWords("in_progress", launching: false), "Move to In progress")
    }

    func testWhatWaitsStandsFirstAndAHeldOrderStandsStill() {
        XCTAssertEqual(BoardStageRule.order(["a", "b", "c", "d"], waiting: ["d", "b"]),
                       ["b", "d", "a", "c"])
        XCTAssertEqual(BoardStageRule.steady(["b", "a", "e"], held: ["a", "b", "c"]),
                       ["a", "b", "e"])
        XCTAssertEqual(BoardStageRule.steady(["b", "a"], held: nil), ["b", "a"])
    }

    func testTheShipLineSaysWhatItOpens() {
        XCTAssertNil(BoardShipLine.words(deploy: DeployGroup(), live: 0))
        XCTAssertEqual(BoardShipLine.words(deploy: DeployGroup(), live: 3), "Live \u{00B7} 3")
    }

    // MARK: - The Queue's drops and its counter

    func testADropInTheQueueTradesWithTheNearestReadyCard() {
        let ids = ["d", "c", "b", "a"]
        let ready: Set<String> = ["d", "b", "a"]
        XCTAssertEqual(BoardQueueRules.target(from: 0, to: 4, ids: ids, movable: ready), "a")
        // Over the waiting one: the last ready card passed, or none.
        XCTAssertEqual(BoardQueueRules.target(from: 3, to: 1, ids: ids, movable: ready), "b")
        XCTAssertNil(BoardQueueRules.target(from: 0, to: 2, ids: ids, movable: ready))
        XCTAssertNil(BoardQueueRules.target(from: 2, to: 2, ids: ids, movable: ready))
        let now = Date()
        let held = BoardQueueRules.Held(order: ["c", "b", "d", "a"], since: now, moved: "d")
        XCTAssertFalse(BoardQueueRules.released(held, reported: ids, refused: false, now: now))
        XCTAssertTrue(BoardQueueRules.released(held, reported: ids, refused: true, now: now))
        XCTAssertTrue(BoardQueueRules.released(held, reported: held.order, refused: false, now: now))
        XCTAssertTrue(BoardQueueRules.released(held, reported: ids, refused: false,
                                               now: now.addingTimeInterval(15)))
    }

    func testTheCounterStepsAlongTheMacsOwnNumbers() {
        XCTAssertEqual(BoardQueueRules.step(2, by: 1, choices: [1, 2, 4]), 4)
        XCTAssertNil(BoardQueueRules.step(4, by: 1, choices: [1, 2, 4]))
        XCTAssertNil(BoardQueueRules.step(1, by: -1, choices: [1, 2, 4]))
        XCTAssertEqual(BoardQueueRules.shown(.init(value: 4, at: Date()), settling: "2",
                                             limit: 1, shared: 1), 4)
        XCTAssertEqual(BoardQueueRules.shown(nil, settling: "2", limit: 1, shared: 1), 2)
    }
}
