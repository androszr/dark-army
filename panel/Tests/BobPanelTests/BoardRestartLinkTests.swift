import XCTest
@testable import BobPanel

/// A card whose run ended can be started again: `runLinkFree` is what
/// `BoardCardView.canStart` and the card sheet read.
final class BoardRestartLinkTests: XCTestCase {

    private func card(_ json: String) throws -> BoardCard {
        try JSONDecoder().decode(BoardCard.self, from: Data(json.utf8))
    }

    func testACardWithNoSessionIsFree() throws {
        XCTAssertTrue(try card(#"{"id":"a"}"#).runLinkFree)
    }

    func testACardWhoseRunEndedIsFree() throws {
        let ended = try card(#"{"id":"a","session_id":"s","link_state":"ended"}"#)
        XCTAssertTrue(ended.runLinkFree)
    }

    func testALiveOrStartingRunHoldsTheCard() throws {
        for state in ["live", "dispatching"] {
            let held = try card(#"{"id":"a","session_id":"s","link_state":"\#(state)"}"#)
            XCTAssertFalse(held.runLinkFree, state)
        }
    }
}
