import XCTest
@testable import BobPhone

/// An idea's size and kind in words, and the words of the bar.
final class BorrowRulesTests: XCTestCase {
    func testSizeAndKind() {
        XCTAssertEqual(BorrowRules.sizeAndKind(effort: "S", kind: "feature"), "Small, new feature")
        XCTAssertEqual(BorrowRules.sizeAndKind(effort: "L", kind: "direction"), "Large, new direction")
        XCTAssertEqual(BorrowRules.sizeAndKind(effort: "M", kind: "polish"), "Medium, polish")
        XCTAssertEqual(BorrowRules.sizeAndKind(effort: "XL", kind: "nonsense"), "")
        XCTAssertEqual(BorrowRules.sizeAndKind(effort: "S", kind: ""), "Small")
    }

    func testTheBarsWords() {
        XCTAssertEqual([0, 1, 2, 3, 8, 9].map(BorrowRules.plan),
                       ["Plan it", "Plan it", "Plan both", "Plan all 3", "Plan all 8", "Plan all 9"])
        XCTAssertEqual(BorrowRules.chosen(2), "2 chosen")
        XCTAssertEqual(BorrowRules.tooMany(max: 8), "Plan at most 8 at a time")
        XCTAssertEqual(BorrowRules.onBoard(1), "1 card is on the board")
        XCTAssertEqual(BorrowRules.onBoard(2), "2 cards are on the board")
        XCTAssertEqual(BorrowRules.deleteTitle(2), "Delete 2 ideas?")
        XCTAssertEqual(BorrowRules.articleLine(open: 4, planned: 2), "4 new, 2 planned")
    }

    func testTheReloadConfirmsAllSomeOrNone() {
        let keys = ["a", "b"]
        XCTAssertEqual(BorrowRules.confirmed(keys: keys, states: ["a": "planned", "b": "planned"]), 2)
        XCTAssertEqual(BorrowRules.confirmed(keys: keys, states: ["a": "planned", "b": "open"]), 1)
        XCTAssertEqual(BorrowRules.confirmed(keys: keys, states: [:]), 2,
                       "the Mac takes a planned idea off its list")
        XCTAssertEqual(BorrowRules.confirmed(keys: keys, states: ["a": "open", "b": "open"]), 0)
    }
}
