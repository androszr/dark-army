import XCTest
@testable import BobPanel

/// `CardMerge.notDoneReasons`: the root cause a Done card's Summary draws.
final class CardNotDoneTests: XCTestCase {
    private func why(column: String = "done", branch: String = "card/x",
                     state: String = "", manual: Bool = false, fix: Bool = false,
                     rm: Bool = false, place: Int = 0, review: Bool = false,
                     verdict: String = "", limits: String = "") -> [String] {
        CardMerge.notDoneReasons(column: column, branch: branch, mergeState: state,
                                 manualDue: manual, fixRunning: fix,
                                 reviewMergeRunning: rm, reviewMergePlace: place,
                                 reviewRunning: review, verdict: verdict,
                                 limitsStop: limits).map(\.headline)
    }

    func testEachCause() {
        XCTAssertEqual(why(), ["Not merged into main yet"])
        XCTAssertEqual(why(state: "conflict"), ["The merge stopped on a conflict"])
        XCTAssertEqual(why(state: "checks_failed"), ["The merge stopped: checks failed"])
        XCTAssertEqual(why(state: "conflict", fix: true), ["The merge is being fixed"])
        XCTAssertEqual(why(rm: true), ["Being reviewed"])
        // A waiting card carries the running flag too.
        XCTAssertEqual(why(rm: true, place: 2), ["Waiting in the Review & merge line"])
        XCTAssertEqual(why(verdict: "stop"), ["The review said STOP"])
        // A stop on the test limits says what the card's state line says.
        XCTAssertEqual(why(verdict: "stop", limits: "approved"),
                       [CardStateRule.limitsReading("approved")?.headline])
        XCTAssertEqual(why(verdict: "stop", limits: "changed"),
                       [CardStateRule.limitsReading("changed")?.headline])
        XCTAssertEqual(why(verdict: "stop", limits: "something new"), ["The review said STOP"])
        XCTAssertEqual(why(state: "conflict", verdict: "stop", limits: "approved"),
                       ["The merge stopped on a conflict"])
        XCTAssertEqual(why(manual: true), ["A manual check is still open", "Not merged into main yet"])
    }

    func testNothingWhereDone() {
        XCTAssertEqual(why(state: "merged"), [])
        XCTAssertEqual(why(branch: ""), [])
        XCTAssertEqual(why(column: "in_progress"), [])
        XCTAssertEqual(why(branch: "", manual: true), ["A manual check is still open"])
    }

    func testTheNotMergedReasonNamesTheBranchAndThePress() {
        let r = CardMerge.notDoneReasons(column: "done", branch: "card/abc", mergeState: "",
                                         manualDue: false, fixRunning: false,
                                         reviewMergeRunning: false, reviewMergePlace: 0,
                                         reviewRunning: false, verdict: "")[0]
        XCTAssertTrue(r.detail.contains("card/abc"))
        XCTAssertTrue(r.next.contains("Review & merge"))
    }

    /// A stored one-way SHIP: the daemon offers MERGE but not Review &
    /// merge, so the box names Merge — never a button the card lacks.
    func testAOneWayShipNamesMergeNotReviewAndMerge() {
        let r = CardMerge.notDoneReasons(column: "done", branch: "card/abc", mergeState: "",
                                         manualDue: false, fixRunning: false,
                                         reviewMergeRunning: false, reviewMergePlace: 0,
                                         reviewRunning: false, verdict: "ship",
                                         mergeIsYours: true)
        XCTAssertEqual(r.map(\.headline), ["Reviewed SHIP — the merge is yours"])
        XCTAssertTrue(r[0].next.contains("Press Merge"))
        XCTAssertFalse(r[0].next.contains("Review & merge"))
    }

    /// 16 Dec 2026: a finished scouting card said "Press Review & merge",
    /// a button no scout card has.
    func testAScoutOrGoalNeverWaitsForAMerge() {
        for kind in ["scout", "goal"] {
            let branch = CardMerge.workBranch("card/abc", kind: kind)
            XCTAssertEqual(why(branch: branch), [])
            XCTAssertNil(CardMerge.branchLine(branch: branch, mergeState: ""))
        }
        XCTAssertEqual(CardMerge.workBranch("card/abc", kind: ""), "card/abc")
    }
}
