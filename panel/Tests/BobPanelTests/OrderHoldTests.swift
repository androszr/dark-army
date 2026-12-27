import XCTest
@testable import BobPanel

/// The order a list is drawn in while something holds it still.
final class OrderHoldTests: XCTestCase {
    private typealias Hold = OrderHold<String>

    private func group(_ key: String, _ ids: [String]) -> Hold.Group {
        Hold.Group(key: key, ids: ids)
    }

    private func held(_ reason: Hold.Reason, _ ids: [String]) -> Hold {
        var hold = Hold()
        hold.update([group("", ids)])
        hold.hold(reason, true)
        return hold
    }

    func testFreeTheDrawnOrderIsTheLiveOne() {
        var hold = Hold()
        hold.update([group("", ["a", "b"])])
        XCTAssertFalse(hold.isHeld)
        hold.update([group("", ["b", "a"])])
        XCTAssertEqual(hold.drawn, [group("", ["b", "a"])])
    }

    func testEachReasonAloneHolds() {
        for reason in Hold.Reason.allCases {
            var hold = held(reason, ["a", "b"])
            XCTAssertTrue(hold.isHeld, "\(reason)")
            hold.update([group("", ["b", "a"])])
            XCTAssertEqual(hold.drawn, [group("", ["a", "b"])], "\(reason)")
        }
    }

    func testOneOfTwoReasonsReleasedStillHolds() {
        var hold = held(.pointer, ["a", "b"])
        hold.hold(.question, true)
        hold.update([group("", ["b", "a"])])
        hold.hold(.pointer, false)
        XCTAssertTrue(hold.isHeld)
        XCTAssertEqual(hold.drawn, [group("", ["a", "b"])])
    }

    func testANewIdJoinsTheEndOfItsGroup() {
        var hold = held(.pointer, ["a", "b"])
        hold.update([group("", ["c", "b", "a"])])
        XCTAssertEqual(hold.drawn, [group("", ["a", "b", "c"])])
    }

    func testAGoneIdLeavesAtOnce() {
        var hold = held(.menu, ["a", "b", "c"])
        hold.update([group("", ["c", "a"])])
        XCTAssertEqual(hold.drawn, [group("", ["a", "c"])])
    }

    func testAnEmptiedGroupGoes() {
        var hold = Hold()
        hold.update([group("x", ["a"]), group("y", ["b"])])
        hold.hold(.scroll, true)
        hold.update([group("y", ["b"])])
        XCTAssertEqual(hold.drawn, [group("y", ["b"])])
    }

    func testAnIdThatChangesGroupStaysWhereItIsDrawn() {
        var hold = Hold()
        hold.update([group("x", ["a", "b"]), group("y", ["c"])])
        hold.hold(.pointer, true)
        hold.update([group("y", ["b", "c", "d"]), group("z", ["a"])])
        XCTAssertEqual(hold.drawn, [group("x", ["a", "b"]), group("y", ["c", "d"])])
        hold.hold(.pointer, false)
        XCTAssertEqual(hold.drawn, [group("y", ["b", "c", "d"]), group("z", ["a"])])
    }

    func testTheLastReasonSettlesOnTheNewestLiveOrder() {
        var hold = held(.pointer, ["a", "b"])
        hold.update([group("", ["b", "a"])])
        hold.update([group("", ["c", "b", "a"])])
        hold.hold(.pointer, false)
        XCTAssertFalse(hold.isHeld)
        XCTAssertEqual(hold.drawn, [group("", ["c", "b", "a"])])
    }
}
