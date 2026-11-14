import Combine
import XCTest
@testable import BobPhone

/// A check-in the Mac answers "unchanged" publishes nothing to the phone's
/// screens: the client's own publisher stays silent, and only the small
/// `LinkClock` (read by the stale banner, the "as of" line and a held review
/// run) moves. The success criterion of the quiet-poll card.
@MainActor
final class QuietPollTests: XCTestCase {
    private func record() -> PairingRecord {
        PairingRecord(token: "quiet-poll-fixture", host: "10.0.0.2",
                      hosts: ["10.0.0.2"], port: 19875, deviceId: "dev",
                      relayKey: "", relayURL: "", sendCtr: 0, recvCtr: 0,
                      homeKey: "", homeSendCtr: 0, homeRecvCtr: 0)
    }

    private func body(_ json: String) -> Data { Data(json.utf8) }

    func testAQuietPollPublishesNothingOnTheClient() {
        let client = PhoneClient()
        let first = client.applyStateForTests(
            body(#"{"generated_at": 100, "state_digest": "d1"}"#),
            record: record(), route: .lan)
        XCTAssertEqual(first, .applied)

        var clientPublishes = 0
        var clockPublishes = 0
        let a = client.objectWillChange.sink { _ in clientPublishes += 1 }
        let b = client.clock.objectWillChange.sink { _ in clockPublishes += 1 }
        let before = client.pictureAsOf

        let quiet = client.applyStateForTests(
            body(#"{"unchanged": true, "state_digest": "d1", "generated_at": 101}"#),
            record: record(), route: .lan)

        XCTAssertEqual(quiet, .unchanged)
        XCTAssertEqual(clientPublishes, 0, "a quiet check-in must not redraw the screens")
        XCTAssertGreaterThan(clockPublishes, 0, "the clocks still move")
        XCTAssertNotNil(client.pictureAsOf)
        XCTAssertNotEqual(client.pictureAsOf, before)
        XCTAssertEqual(client.status, .live)
        a.cancel()
        b.cancel()
    }

    /// The whole pass, not just `applyState`: the rung stamped and cleared,
    /// the usage bars the short line carries, the widget note and the loop's
    /// own attempt note - none may publish on the client when nothing moved.
    func testAWholeQuietCheckInPublishesNothingOnTheClient() {
        let client = PhoneClient()
        let usage = #""usage": {"limits": {"bars": [{"kind": "session", "title": "5h", "percent": 12}]}}"#
        _ = client.checkInForTests(
            Data(#"{"generated_at": 100, "state_digest": "d1", \#(usage)}"#.utf8),
            record: record(), route: .lan)
        // A second pass settles values the first one set (the attempt note).
        _ = client.checkInForTests(
            Data(#"{"unchanged": true, "state_digest": "d1", "generated_at": 101, \#(usage)}"#.utf8),
            record: record(), route: .lan)

        var clientPublishes = 0
        let a = client.objectWillChange.sink { _ in clientPublishes += 1 }
        let outcome = client.checkInForTests(
            Data(#"{"unchanged": true, "state_digest": "d1", "generated_at": 102, \#(usage)}"#.utf8),
            record: record(), route: .lan)

        XCTAssertEqual(outcome, .unchanged)
        XCTAssertEqual(clientPublishes, 0, "a whole quiet check-in must not redraw the screens")
        XCTAssertFalse(client.usage.isEmpty)
        a.cancel()
    }

    /// `onLive` fires on every keep-branch check-in and the app wires the
    /// outbox's `remember(board:)` into it; every tab observes the outbox, so
    /// an unchanged board must publish nothing there either.
    func testAQuietCheckInPublishesNothingOnTheOutboxEither() {
        let client = PhoneClient()
        let outbox = OutboxStore()
        client.onLive = { outbox.remember(board: client.snapshot.board) }
        let full = Data(#"{"generated_at": 100, "state_digest": "d1", "board": {"available": true, "cards": [{"id": "a", "title": "a", "column_name": "backlog"}]}}"#.utf8)
        let quiet = { (stamp: Int) in
            Data(#"{"unchanged": true, "state_digest": "d1", "generated_at": \#(stamp)}"#.utf8)
        }
        _ = client.applyStateForTests(full, record: record(), route: .lan)
        _ = client.applyStateForTests(quiet(101), record: record(), route: .lan)

        var outboxPublishes = 0
        var clientPublishes = 0
        let a = outbox.objectWillChange.sink { _ in outboxPublishes += 1 }
        let b = client.objectWillChange.sink { _ in clientPublishes += 1 }
        _ = client.applyStateForTests(quiet(102), record: record(), route: .lan)
        XCTAssertEqual(outboxPublishes, 0)
        XCTAssertEqual(clientPublishes, 0)
        a.cancel()
        b.cancel()
    }

    func testAMismatchedDigestDropsTheHeldDigest() {
        let client = PhoneClient()
        _ = client.applyStateForTests(
            body(#"{"generated_at": 100, "state_digest": "d1"}"#),
            record: record(), route: .lan)
        let heardBefore = client.lastHeard

        let outcome = client.applyStateForTests(
            body(#"{"unchanged": true, "state_digest": "other", "generated_at": 101}"#),
            record: record(), route: .lan)

        XCTAssertEqual(outcome, .unchanged)
        // Nothing was applied: the clocks stand where the full answer left them.
        XCTAssertEqual(client.lastHeard, heardBefore)
        XCTAssertEqual(client.snapshot.generatedAt, 100)
    }
}
