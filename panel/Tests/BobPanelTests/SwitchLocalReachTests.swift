import XCTest
@testable import BobPanel

/// The Switch to local model offer is the daemon's: a flag and a sentence,
/// both defaulting to nothing so an older daemon draws no button.
final class SwitchLocalReachTests: XCTestCase {

    private func decodeAgent(_ json: String) throws -> Agent {
        try JSONDecoder().decode(Agent.self, from: Data(json.utf8))
    }

    func testCanSwitchLocalTrueWithItsSentence() throws {
        let agent = try decodeAgent(
            #"{"session_id":"s1","can_switch_local":true,"switch_local_offer":"Or carry on now with the local model qwen3:8b."}"#)
        XCTAssertTrue(agent.canSwitchLocal)
        XCTAssertTrue(agent.switchLocalOffer.contains("qwen3:8b"))
    }

    func testCanSwitchLocalFalse() throws {
        let agent = try decodeAgent(#"{"session_id":"s1","can_switch_local":false}"#)
        XCTAssertFalse(agent.canSwitchLocal)
    }

    func testAbsentKeysAreFalseAndEmpty() throws {
        let agent = try decodeAgent(#"{"session_id":"s1"}"#)
        XCTAssertFalse(agent.canSwitchLocal)
        XCTAssertEqual(agent.switchLocalOffer, "")
    }

    func testTheFlagIsIndependentOfCanLowPriority() throws {
        let agent = try decodeAgent(
            #"{"session_id":"s1","can_low_priority":false,"can_switch_local":true}"#)
        XCTAssertFalse(agent.canLowPriority)
        XCTAssertTrue(agent.canSwitchLocal)
    }

    func testTheBarsButtonIsTheVerbsLabel() {
        XCTAssertEqual(SwitchLocalBar.button, Verbs.switchLocal.label)
        XCTAssertEqual(SwitchLocalBar.button, "Switch to local model")
        XCTAssertEqual(SwitchLocalBar.armedButton, "Really switch to the local model?")
    }
}
