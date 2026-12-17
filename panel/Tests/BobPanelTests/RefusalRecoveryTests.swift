import XCTest
@testable import BobPanel

/// `RefusalRecovery` and `CardSaveMerge`, the rule the phone repeats byte for
/// byte, and `ActionResult` reading the Mac's `refusal_code`.
final class RefusalRecoveryTests: XCTestCase {
    func testTheMoveTableForEveryCodeAndVerb() {
        let verbs = ["board_update", "board_dispatch", "board_delete", "reply"]
        for verb in verbs {
            for code in RefusalRecovery.codes {
                let move = RefusalRecovery.move(verb: verb, refusal: code, attempt: 0)
                switch code {
                case "already": XCTAssertEqual(move, .readAsDone, "\(verb) \(code)")
                case "busy": XCTAssertEqual(move, .offerRetry, "\(verb) \(code)")
                case "plan_gate": XCTAssertEqual(move, .confirm, "\(verb) \(code)")
                case "stale":
                    XCTAssertEqual(move, verb == "board_update" ? .autoRetryOnce : .offerRetry,
                                   "\(verb) \(code)")
                default: XCTAssertEqual(move, .showReason, "\(verb) \(code)")
                }
            }
        }
    }

    func testTheSecondAttemptNeverAutoRetries() {
        XCTAssertEqual(RefusalRecovery.move(verb: "board_update", refusal: "stale", attempt: 1),
                       .showReason)
        for verb in RefusalRecovery.armedVerbs {
            XCTAssertNotEqual(RefusalRecovery.move(verb: verb, refusal: "stale", attempt: 0),
                              .autoRetryOnce)
            XCTAssertNotEqual(RefusalRecovery.move(verb: verb, refusal: "busy", attempt: 0),
                              .autoRetryOnce)
        }
        XCTAssertTrue(RefusalRecovery.autoRetryVerbs.isDisjoint(with: RefusalRecovery.armedVerbs))
    }

    func testAbsentOrUnknownReadsOther() {
        XCTAssertEqual(RefusalRecovery.code(nil), "other")
        XCTAssertEqual(RefusalRecovery.code(""), "other")
        XCTAssertEqual(RefusalRecovery.code("made_up"), "other")
        XCTAssertEqual(RefusalRecovery.code("busy"), "busy")
        XCTAssertEqual(RefusalRecovery.code(in: Data(#"{"refusal_code":"gone"}"#.utf8)), "gone")
        XCTAssertEqual(RefusalRecovery.code(in: Data("nope".utf8)), "other")
    }

    func testMergeResendsOnlyTheMansFieldsWhenTheChangesDiffer() {
        let base = ["title": "a", "summary": "s"]
        let theirs = ["title": "a", "summary": "changed on the Mac", "revision": "4"]
        XCTAssertEqual(CardSaveMerge.resend(base: base, mine: ["title": "b", "summary": "s"],
                                            theirs: theirs), ["title": "b"])
    }

    func testMergeRefusesWhenTheSameFieldChangedOnBothSides() {
        let base = ["title": "a"]
        XCTAssertNil(CardSaveMerge.resend(base: base, mine: ["title": "b"],
                                          theirs: ["title": "c"]))
    }

    func testMergeRefusesAFieldAbsentFromTheirsAndAnUnchangedSave() {
        XCTAssertNil(CardSaveMerge.resend(base: ["root": "r"], mine: ["root": "q"], theirs: [:]))
        XCTAssertNil(CardSaveMerge.resend(base: ["title": "a"], mine: ["title": "a"],
                                          theirs: ["title": "z"]))
    }

    func testActionResultReadsTheCodeAndTreatsStaleWithCurrentAsTheCardGuard() {
        var result = ActionResult(ok: false, detail: "a new sentence",
                                  current: ["revision": 3])
        result.refusalCode = "stale"
        XCTAssertTrue(result.isCardChangedRefusal)
        var noCurrent = ActionResult(ok: false, detail: "a new sentence")
        noCurrent.refusalCode = "stale"
        XCTAssertFalse(noCurrent.isCardChangedRefusal)
        let parsed = DaemonClient.reportingResult(
            code: 409,
            data: Data(#"{"detail":"busy words","refusal_code":"busy"}"#.utf8))
        XCTAssertEqual(parsed.refusalCode, "busy")
    }
}
