import XCTest
@testable import BobPhone

/// One walk through Quick decisions: the order, the place, what was pressed
/// and the closing words (`DecisionWalk.swift`).
final class DecisionWalkTests: XCTestCase {
    private func walk(_ ids: [String] = ["a", "b", "c"]) -> DecisionWalk {
        var walk = DecisionWalk()
        walk.sync(ids)
        return walk
    }

    func testItStartsOnTheFirstCardAndNewOnesJoinAtTheEnd() {
        var w = walk()
        XCTAssertEqual(w.current, "a")
        XCTAssertEqual(w.counter, "1 of 3")
        w.sync(["d", "a", "b", "c"])
        XCTAssertEqual(w.ids, ["a", "b", "c", "d"])
        XCTAssertEqual(w.current, "a")
        XCTAssertEqual(w.next(after: "c"), "d")
        XCTAssertNil(w.previous(before: "a"))
        XCTAssertEqual(w.previous(before: "c"), "b")
    }

    func testSkipOnTheLastCardEndsTheWalk() {
        var w = walk(["a"])
        w.decide("a", .skipped)
        w.show(w.next(after: "a"))
        XCTAssertTrue(w.finished)
        XCTAssertEqual(w.counter, "")
        XCTAssertEqual(w.tally, "You skipped 1.")
    }

    func testAnEmptyWalkIsNotFinished() {
        XCTAssertFalse(DecisionWalk().finished)
        XCTAssertEqual(DecisionWalk().counter, "")
    }

    func testUndoAndARefusalTakeTheCardOutOfTheTally() {
        var w = walk()
        w.decide("a", .merged)
        w.takeBack("a")
        XCTAssertEqual(w.outcomes, [:])
        w.decide("a", .merged)
        w.decide("b", .started)
        w.show("c")
        w.takeBack("a")
        XCTAssertEqual(w.current, "c", "the page never turns by itself")
        XCTAssertEqual(w.tally, "You started 1.")
        XCTAssertEqual(w.left, 2)
    }

    func testACardTheMacMovedIsNotCountedAndTheWalkKeepsItsPlace() {
        var w = walk()
        w.show("b")
        w.sync(["a", "c"])
        XCTAssertEqual(w.current, "c")
        XCTAssertEqual(w.ids, ["a", "c"])
        XCTAssertEqual(w.counter, "2 of 2")
    }

    func testAPressedCardTheBoardDroppedStaysInTheWalk() {
        var w = walk()
        w.decide("a", .merged)
        w.sync(["b", "c"])
        XCTAssertEqual(w.ids, ["a", "b", "c"])
        w.takeBack("a")
        w.sync(["b", "c"])
        XCTAssertEqual(w.ids, ["a", "b", "c"], "it can still be brought back")
    }

    func testACardOnTheEndPageDoesNotTurnThePageBack() {
        var w = walk(["a"])
        w.decide("a", .started)
        w.show(nil)
        w.sync(["a", "b"])
        XCTAssertTrue(w.finished)
    }

    func testTheTallyForNoneOneAndSeveral() {
        var w = walk(["a", "b", "c", "d", "e", "f", "g"])
        XCTAssertEqual(w.tally, "You pressed nothing here.")
        w.decide("a", .merged)
        XCTAssertEqual(w.tally, "You sent 1 to merge.")
        for id in ["b", "c", "d", "e"] { w.decide(id, .merged) }
        w.decide("f", .started)
        w.decide("g", .skipped)
        XCTAssertEqual(w.tally, "You sent 5 to merge, started 1 and skipped 1.")
        w.decide("g", .fixed)
        XCTAssertEqual(w.tally, "You sent 5 to merge, sent 1 to be fixed and started 1.")
        XCTAssertEqual(w.count(.merged), 5)
        XCTAssertEqual(w.left, 0)
    }

    func testARefusalIsTheMacsWordsAndNotAnUnconfirmedPress() {
        XCTAssertTrue(DecisionWalk.refused(state: "refused", words: "no", unconfirmed: "u"))
        XCTAssertTrue(DecisionWalk.refused(state: "stuck", words: "no", unconfirmed: "u"))
        XCTAssertFalse(DecisionWalk.refused(state: "stuck", words: "u", unconfirmed: "u"))
        for state in ["queued", "sending", "sent", "accepted", "done"] {
            XCTAssertFalse(DecisionWalk.refused(state: state, words: "", unconfirmed: "u"), state)
        }
    }
}
