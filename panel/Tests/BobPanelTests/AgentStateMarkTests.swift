import XCTest
@testable import BobPanel

/// `AgentStateMark`, the one state mark (byte-equal on the phone): the
/// bucket table, the three distinct shapes and the finished/abandoned nil.
final class AgentStateMarkTests: XCTestCase {

    func testOnlyAWaitingFailureWearsTheFailedMark() {
        XCTAssertEqual(AgentStateMark(bucket: "waiting", waitingReason: "failure"), .failed)
        for reason in ["question", "turn", "", "nonsense"] {
            XCTAssertEqual(AgentStateMark(bucket: "waiting", waitingReason: reason), .waiting, reason)
        }
        XCTAssertEqual(AgentStateMark(bucket: "running", waitingReason: "failure"), .working)
        XCTAssertEqual(AgentStateMark(bucket: "sleeping", waitingReason: "failure"), .idle)
        XCTAssertNil(AgentStateMark(bucket: "finished", waitingReason: "failure"))
    }


    func testATerminalTabForwardsToTheMark() {
        let pairs: [(String, TerminalTabs.State)] = [
            ("waiting", .waiting), ("running", .working), ("sleeping", .idle)]
        for (bucket, state) in pairs {
            let mark = AgentStateMark(bucket: bucket)
            XCTAssertEqual(state, TerminalTabs.State(bucket: bucket))
            XCTAssertEqual(state.mark, mark)
            XCTAssertEqual(state.glyph, mark?.glyph)
            XCTAssertEqual(state.word, mark?.word)
        }
    }

    func testTheLiveCategoriesHaveAMarkAndTheRecordsHaveNone() {
        XCTAssertFalse(Category.live.contains { AgentStateMark(bucket: $0.rawValue) == nil })
        XCTAssertNil(AgentStateMark(bucket: Category.finished.rawValue))
        XCTAssertNil(AgentStateMark(bucket: Category.abandoned.rawValue))
    }
}
