import XCTest
@testable import BobPhone

/// The list of checks grouped on the phone, and what a verdict's receipt
/// says (`ManualCheckPages.swift`).
final class ManualCheckPagesTests: XCTestCase {
    private func entry(_ path: String, _ status: String, created: String = "",
                       preview: String = "", malformed: Bool = false) -> ManualCheckEntry {
        var e = ManualCheckEntry()
        e.path = path
        e.status = status
        e.created = created
        e.stepsPreview = preview
        e.malformed = malformed
        e.project = "inkwell"
        return e
    }

    func testThreeGroupsAndAFoldForTheRest() {
        let pages = ManualCheckPages.pages([
            entry("a", "open", created: "2026-12-01T10:00:00+00:00"),
            entry("b", "passed"), entry("c", "failed"), entry("d", "unchecked"),
            entry("e", "open", created: "2026-12-02T10:00:00+00:00"),
            entry("f", "open", malformed: true), entry("g", "")])
        XCTAssertEqual(pages.open.map(\.path), ["e", "a", "g"])
        XCTAssertEqual(pages.passed.map(\.path), ["b"])
        XCTAssertEqual(pages.failed.map(\.path), ["c"])
        XCTAssertEqual(Set(pages.never.map(\.path)), ["d", "f"])
        XCTAssertEqual(ManualCheckPages.counts(pages),
                       ["open": "3", "passed": "1", "failed": "1"])
        XCTAssertEqual(ManualCheckPages.neverTitle(12), "Never checked (12)")
        XCTAssertEqual(ManualCheckPages.groupName(entry("d", "unchecked")), "Never checked")
        XCTAssertEqual(ManualCheckPages.groupName(entry("c", "failed")), "Failed")
    }

    func testTheStepCountOnlyWhereThePreviewWasNotCut() {
        XCTAssertEqual(ManualCheckPages.stepCount("1. Look.\n2. Press."), 2)
        XCTAssertNil(ManualCheckPages.stepCount(String(repeating: "x", count: 400)))
        XCTAssertNil(ManualCheckPages.stepCount(""))
    }

    func testTheRowsSecondLine() {
        let made = "2026-12-01T10:00:00+00:00"
        let at = ManualCheckRules.moment(made)
        XCTAssertEqual(ManualCheckPages.age(made, now: at + 30), "1 min")
        XCTAssertEqual(ManualCheckPages.age(made, now: at + 3700), "1 h")
        XCTAssertEqual(ManualCheckPages.age(made, now: at + 90_000), "yesterday")
        XCTAssertEqual(ManualCheckPages.age(made, now: at + 3 * 86_400), "3 days")
        XCTAssertEqual(ManualCheckPages.age("", now: at), "")
        let e = entry("a", "open", created: made, preview: "1. Look.\n2. Press.")
        XCTAssertEqual(ManualCheckPages.detail(e, now: at + 3700),
                       "inkwell · 2 steps · 1 h")
        XCTAssertEqual(ManualCheckPages.detail(e, now: at + 3700, grouped: true),
                       "inkwell · 2 steps · 1 h · in Open")
    }

    func testAStaleSearchReplyIsDropped() {
        XCTAssertTrue(ManualCheckPages.accepts(asked: "face", current: "face"))
        XCTAssertFalse(ManualCheckPages.accepts(asked: "fac", current: "face"))
    }

    func testAnUnreadListHasNoCounts() {
        XCTAssertEqual(ManualCheckPages.counts(nil), [:])
    }

    func testAVerdictsStateFromEachKindOfReceipt() {
        func state(_ state: String?, words: String = "") -> ManualCheckPages.Verdict {
            ManualCheckPages.verdict(state: state, status: "passed", words: words,
                                     unconfirmed: "unconfirmed")
        }
        XCTAssertEqual(state(nil), .none)
        for waiting in ["queued", "sending", "sent", "accepted"] {
            XCTAssertEqual(state(waiting), .waiting, waiting)
        }
        XCTAssertEqual(state("done"), .recorded("passed"))
        XCTAssertEqual(state("refused", words: "gone"), .refused("gone"))
        XCTAssertEqual(state("stuck", words: "too old"), .refused("too old"))
        XCTAssertEqual(state("stuck", words: "unconfirmed"), .waiting)
    }

    func testANoteIsOfferedOnlyWithNothingHeldQueuedOrRecorded() {
        XCTAssertTrue(ManualCheckPages.offersNote(.none, held: false))
        XCTAssertTrue(ManualCheckPages.offersNote(.refused("No."), held: false))
        XCTAssertFalse(ManualCheckPages.offersNote(.none, held: true))
        XCTAssertFalse(ManualCheckPages.offersNote(.waiting, held: false))
        XCTAssertFalse(ManualCheckPages.offersNote(.recorded("passed"), held: false))
    }
}
