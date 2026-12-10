import XCTest
@testable import BobPanel

/// The veil over a drawing chat: it holds briefly and its ticker is a pure
/// function of the clock.
final class CommChatVeilTests: XCTestCase {
    func testTickerLineIsStableForAStep() {
        XCTAssertEqual(CommVeilTicker.line(42), CommVeilTicker.line(42))
        XCTAssertNotEqual(CommVeilTicker.line(42), CommVeilTicker.line(43))
    }

    func testTickerLineIsEightHexWords() {
        let words = CommVeilTicker.line(7).split(separator: " ")
        XCTAssertEqual(words.count, 8)
        for word in words {
            XCTAssertEqual(word.count, 4)
            XCTAssertTrue(word.allSatisfy(\.isHexDigit))
        }
    }

    func testVeilHoldsBrieflyAfterTheRead() {
        // Long enough to lay the bubbles out, short enough not to feel slow.
        XCTAssertGreaterThan(CommChatVeil.settle, 0.1)
        XCTAssertLessThanOrEqual(CommChatVeil.settle + CommChatVeil.fade, 1.0)
    }
}
