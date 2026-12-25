import XCTest
@testable import BobPhone

/// `AgentStateMark`, the one state mark (byte-equal on the phone): the
/// bucket table, the three distinct shapes and the finished/abandoned nil.
final class AgentStateMarkTests: XCTestCase {
    func testTheThreeLiveBucketsMapAndEveryOtherBucketHasNoMark() {
        XCTAssertEqual(AgentStateMark(bucket: "waiting"), .waiting)
        XCTAssertEqual(AgentStateMark(bucket: "running"), .working)
        XCTAssertEqual(AgentStateMark(bucket: "sleeping"), .idle)
        for other in ["finished", "abandoned", "", "nonsense"] {
            XCTAssertNil(AgentStateMark(bucket: other), other)
        }
    }

    func testGlyphsAndWordsAreTheOneTable() {
        XCTAssertEqual(AgentStateMark.allCases.map(\.glyph), ["!", "▸", "◦", "✗"])
        XCTAssertEqual(AgentStateMark.allCases.map(\.word), ["needs you", "working", "idle", "failed"])
        XCTAssertEqual(Set(AgentStateMark.allCases.map(\.glyph)).count, 4)
        XCTAssertEqual(AgentStateMark.waiting.labelled("NEEDS YOU"), "! NEEDS YOU")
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
}
