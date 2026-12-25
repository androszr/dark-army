import XCTest
@testable import BobPanel

/// The daemon's `waiting_reason`: decoded tolerantly, and only drawn.
final class WaitingReasonTests: XCTestCase {
    private func agent(_ json: String) throws -> Agent {
        try JSONDecoder().decode(Agent.self, from: Data(json.utf8))
    }

    func testTheReasonDecodesAndDefaultsToNothing() throws {
        XCTAssertEqual(try agent(#"{"session_id":"s","waiting_reason":"failure"}"#).waitingReason,
                       "failure")
        XCTAssertEqual(try agent(#"{"session_id":"s"}"#).waitingReason, "")
        XCTAssertEqual(try agent(#"{"waiting_reason": 3}"#).waitingReason, "")
    }

    func testADecodedFailedRowDrawsTheFailedMark() throws {
        let row = try agent(#"{"session_id":"s","waiting_reason":"failure"}"#)
        XCTAssertEqual(TerminalTabs.mark(bucket: "waiting", waitingReason: row.waitingReason),
                       .failed)
    }
}
