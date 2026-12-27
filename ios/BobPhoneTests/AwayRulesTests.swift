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

    @MainActor
    func testAFailedTryGivesItsOwnReason() {
        let client = PhoneClient()
        client.status = .unreachable
        client.lastError = "The relay's storage is unavailable."
        let silence = MacSilent.kind(client)
        XCTAssertEqual(silence, .failed(reason: "The relay's storage is unavailable."))
        XCTAssertEqual(silence.sentence, "The away connection has a fault of its own right now.")
        XCTAssertEqual(AskRules.headline(count: 0, offline: true, slow: silence == .slow),
                       "Your Mac is not answering")
    }

    @MainActor
    func testASlowAnswerIsNotCalledAsleep() {
        let client = PhoneClient()
        client.status = .live
        client.lastError = "The relay's storage is unavailable."
        let silence = MacSilent.kind(client)
        XCTAssertEqual(silence, .slow)
        XCTAssertFalse(silence.sentence.lowercased().contains("asleep"))
        XCTAssertEqual(AskRules.headline(count: 0, offline: true, slow: silence == .slow),
                       "Your Mac is slow to answer")
    }

    func testReservedNumbersAreNeverHandedOutTwice() {
        XCTAssertEqual(CounterReserve.ceiling(for: 1, stored: 0), 65)
        XCTAssertNil(CounterReserve.ceiling(for: 2, stored: 65))
    }
}
