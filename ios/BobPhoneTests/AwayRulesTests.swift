import XCTest
@testable import BobPhone

/// The pure away rules; the whole table is also run under `swiftc` by
/// `host/tests/test_phone_away_connect.py`.
final class AwayRulesTests: XCTestCase {
    private let t0 = Date(timeIntervalSince1970: 1_000_000)

    func testTurnsGoCheckInPressReadNote() {
        XCTAssertEqual(QuestionTurn.of(kind: "state"), .checkIn)
        XCTAssertEqual(QuestionTurn.of(kind: "action"), .press)
        XCTAssertEqual(QuestionTurn.of(kind: "action", action: "register_push_token"), .note)
        XCTAssertEqual(QuestionTurn.of(kind: "log"), .read)
        XCTAssertEqual(QuestionTurn.of(kind: "analytics"), .note)
    }

    func testTheCheckInLimitShrinksOnlyForAMacHeardLately() {
        XCTAssertEqual(AwayRules.checkInLimit(lastAnswered: nil, now: t0, lastFailed: false), 40)
        XCTAssertEqual(AwayRules.checkInLimit(lastAnswered: t0, now: t0, lastFailed: false), 15)
        XCTAssertEqual(AwayRules.checkInLimit(lastAnswered: t0, now: t0, lastFailed: true), 40)
    }

    func testAnOpeningEndsOnce() {
        var opening = OpeningRecord()
        opening.begin(now: t0, cold: true)
        XCTAssertNotNil(opening.end(.connected, route: "home", now: t0 + 2, lineHeld: false))
        XCTAssertNil(opening.end(.left, route: "none", now: t0 + 3, lineHeld: false))
    }

    func testReservedNumbersAreNeverHandedOutTwice() {
        XCTAssertEqual(CounterReserve.ceiling(for: 1, stored: 0), 65)
        XCTAssertNil(CounterReserve.ceiling(for: 2, stored: 65))
    }
}
