import XCTest
@testable import BobPhone

/// What a merge of several cards has come to.
final class MergeRunRuleTests: XCTestCase {
    func testTheStoredIdsSurviveAndADamagedValueReadsAsNoRun() {
        XCTAssertEqual(MergeRunRule.decode(MergeRunRule.encode(["a1", "b2"])), ["a1", "b2"])
        XCTAssertEqual(MergeRunRule.decode("{\"x\":1}, ,\n"), [])
        XCTAssertEqual(MergeRunRule.decode(""), [])
    }

    func testEachCardsOutcomeAndTheHeadline() {
        XCTAssertEqual(MergeRunRule.outcome(MergeRunRule.Card(merged: true)), .merged)
        XCTAssertEqual(MergeRunRule.outcome(MergeRunRule.Card(present: false)), .merged)
        XCTAssertEqual(MergeRunRule.outcome(MergeRunRule.Card(needsYou: true)), .needsYou)
        XCTAssertEqual(MergeRunRule.outcome(MergeRunRule.Card(note: "no")), .needsYou)
        XCTAssertEqual(MergeRunRule.outcome(MergeRunRule.Card()), .working)
        XCTAssertEqual(MergeRunRule.headline([.merged, .merged]), "2 merged")
        XCTAssertEqual(MergeRunRule.headline([.merged, .merged, .merged, .needsYou]),
                       "3 merged, 1 needs you")
        XCTAssertEqual(MergeRunRule.headline([.merged, .working]), "1 merged, 1 still going")
    }

    func testACardNotHeldYetIsStillAtWorkAndRefusalsAreKept() {
        XCTAssertEqual(MergeRunRule.outcome(MergeRunRule.Card(present: false,
                                                              archiveReady: false)),
                       .working)
        XCTAssertEqual(MergeRunRule.decodeNotes(MergeRunRule.encodeNotes(["a1": "No."])),
                       ["a1": "No."])
        XCTAssertEqual(MergeRunRule.decodeNotes("nonsense"), [:])
    }

    func testACardTriedAgainKeepsNoOldRefusal() {
        XCTAssertEqual(MergeRunRule.without(["a1": "No.", "b2": "Busy."], ["a1"]),
                       ["b2": "Busy."])
        XCTAssertTrue(MergeRunRule.underWay(.fixing))
        XCTAssertFalse(MergeRunRule.underWay(.mergeStopped))
    }
}
