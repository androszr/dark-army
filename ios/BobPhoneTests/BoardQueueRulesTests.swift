import XCTest
@testable import BobPhone

/// What a drag in Queue lands on, the order held after it, and the "agents at
/// once" counter.
final class BoardQueueRulesTests: XCTestCase {
    private let ids = ["p4", "p3", "p2", "p1"]

    func testTheDropsTarget() {
        let all = Set(ids)
        func target(_ from: Int, _ to: Int, _ movable: Set<String>) -> String? {
            BoardQueueRules.target(from: from, to: to, ids: ids, movable: movable)
        }
        XCTAssertEqual(target(0, 3, all), "p2")
        XCTAssertEqual(target(3, 1, all), "p3")
        XCTAssertEqual(target(0, 4, all), "p1")
        XCTAssertEqual(target(2, 0, all), "p4")
        XCTAssertNil(target(1, 1, all))
        XCTAssertNil(target(1, 2, all))
        XCTAssertEqual(target(0, 4, ["p4", "p3"]), "p3")
        XCTAssertNil(target(3, 0, ["p4"]))
        XCTAssertNil(BoardQueueRules.target(from: 0, to: 1, ids: ["x"], movable: ["x"]))
    }

    func testTheHeldOrderIsLetGo() {
        let then = Date(timeIntervalSince1970: 100)
        let held = BoardQueueRules.Held(order: ["p3", "p4"], since: then)
        XCTAssertEqual(BoardQueueRules.drawn(["new", "p4", "p3"], held: held),
                       ["new", "p3", "p4"])
        XCTAssertFalse(BoardQueueRules.released(held, reported: ["p4", "p3"],
                                                refused: false, now: then))
        XCTAssertTrue(BoardQueueRules.released(held, reported: ["p3", "p4"],
                                               refused: false, now: then))
        XCTAssertTrue(BoardQueueRules.released(held, reported: ["p4", "p3"],
                                               refused: true, now: then))
        XCTAssertTrue(BoardQueueRules.released(held, reported: ["p4", "p3"],
                                               refused: false,
                                               now: then.addingTimeInterval(15)))
    }

    func testTheCounter() {
        let choices = [1, 2, 3, 4]
        XCTAssertNil(BoardQueueRules.step(1, by: -1, choices: choices))
        XCTAssertNil(BoardQueueRules.step(4, by: 1, choices: choices))
        XCTAssertEqual(BoardQueueRules.step(2, by: 1, choices: choices), 3)
        XCTAssertEqual(BoardQueueRules.shown(nil, settling: "0", limit: 2, shared: 4), 4)
        let burst = BoardQueueRules.Burst(value: 3, at: Date(timeIntervalSince1970: 10))
        XCTAssertFalse(BoardQueueRules.due(burst, now: Date(timeIntervalSince1970: 10.5)))
        XCTAssertTrue(BoardQueueRules.due(burst, now: Date(timeIntervalSince1970: 11)))
    }
}
