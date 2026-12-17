import XCTest
@testable import BobPhone

/// The phone's copy of `RefusalRecovery` and `CardSaveMerge`, byte for byte
/// the panel's (`host/tests/test_refusal_recovery.py`), plus the two tolerant
/// decodes a newer key rides on.
final class RefusalRecoveryTests: XCTestCase {
    func testTheMoveTableForEveryCodeAndVerb() {
        for verb in ["board_update", "board_dispatch", "board_delete", "reply"] {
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

    func testNothingArmedIsEverResentByItself() {
        XCTAssertEqual(RefusalRecovery.move(verb: "board_update", refusal: "stale", attempt: 1),
                       .showReason)
        for verb in RefusalRecovery.armedVerbs {
            for code in RefusalRecovery.codes {
                XCTAssertNotEqual(RefusalRecovery.move(verb: verb, refusal: code, attempt: 0),
                                  .autoRetryOnce)
            }
        }
    }

    func testTheMerge() {
        let base = ["title": "a", "summary": "s"]
        XCTAssertEqual(CardSaveMerge.resend(
            base: base, mine: ["title": "b", "summary": "s"],
            theirs: ["title": "a", "summary": "elsewhere"]), ["title": "b"])
        XCTAssertNil(CardSaveMerge.resend(base: base, mine: ["title": "b"],
                                          theirs: ["title": "c", "summary": "s"]))
        XCTAssertNil(CardSaveMerge.resend(base: base, mine: ["title": "b"], theirs: [:]))
        XCTAssertNil(CardSaveMerge.resend(base: base, mine: base, theirs: base))
    }

    func testAnAbsentCodeReadsOther() {
        XCTAssertEqual(RefusalRecovery.code(nil), "other")
        XCTAssertEqual(RefusalRecovery.code(in: Data(#"{"refusal_code":"stale"}"#.utf8)), "stale")
    }

    func testASampleWrittenBeforeTheKeyStillDecodes() throws {
        let old = Data(#"{"at":1,"route":"home","kind":"action","status":409}"#.utf8)
        let sample = try JSONDecoder().decode(LinkTimingSample.self, from: old)
        XCTAssertEqual(sample.refusal, "")
        XCTAssertEqual(sample.status, 409)
    }
}
