import XCTest
@testable import BobPhone

/// The Board's two-sided swipe: the card screen's gates and the arithmetic
/// of a row that slides both ways. The same tables
/// `host/tests/test_phone_card_swipe.py` runs under `swiftc`.
final class CardSwipeTests: XCTestCase {
    private func card(_ fields: [String: Any]) -> BoardCard {
        var json: [String: Any] = ["id": "c1", "column_name": "backlog", "root": "/r/a",
                                   "plan_path": "plans/x.md", "tool": "claude"]
        for (key, value) in fields { json[key] = value }
        let data = try! JSONSerialization.data(withJSONObject: json)
        return try! JSONDecoder().decode(BoardCard.self, from: data)
    }

    func testCanStartMirrorsTheCardScreensSevenTerms() {
        XCTAssertTrue(PhoneCardSwipe.canStart(card: card([:]), dispatchEnabled: true))
        XCTAssertFalse(PhoneCardSwipe.canStart(card: card([:]), dispatchEnabled: false))
        for broken: [String: Any] in [
            ["column_name": "in_progress"],
            ["tool": ""],
            ["queue_state": "queued"],
            ["session_id": "s1"],
            ["link_state": "dispatching"],
            ["link_state": "live"],
            ["refine_state": "dispatching"],
            ["refine_state": "live"],
            ["batch": ["rank": 2, "size": 3, "state": "waiting"]],
        ] {
            XCTAssertFalse(PhoneCardSwipe.canStart(card: card(broken), dispatchEnabled: true),
                           "\(broken)")
        }
    }

    func testPrimaryFollowsTheColumnAndTheGates() {
        XCTAssertEqual(PhoneCardSwipe.primary(column: "prep", canRefine: true, canStart: true),
                       .refine)
        XCTAssertEqual(PhoneCardSwipe.primary(column: "prep", canRefine: false, canStart: true),
                       .start)
        XCTAssertNil(PhoneCardSwipe.primary(column: "prep", canRefine: false, canStart: false))
        XCTAssertEqual(PhoneCardSwipe.primary(column: "backlog", canRefine: true, canStart: true),
                       .start)
        XCTAssertNil(PhoneCardSwipe.primary(column: "backlog", canRefine: true, canStart: false))
        for column in ["in_progress", "done", ""] {
            XCTAssertNil(PhoneCardSwipe.primary(column: column, canRefine: true, canStart: true))
        }
    }

    // MARK: Review & merge on a Done card

    func testReviewMergeIsTheDoneCardsVerbWhereTheMacOffersIt() {
        XCTAssertEqual(PhoneCardSwipe.primary(column: "done", canRefine: false,
                                              canStart: false, reviewMerge: true),
                       .reviewMerge)
        XCTAssertNil(PhoneCardSwipe.primary(column: "done", canRefine: false,
                                            canStart: false, reviewMerge: false))
        // Only Done reads the flag.
        XCTAssertNil(PhoneCardSwipe.primary(column: "in_progress", canRefine: false,
                                            canStart: false, reviewMerge: true))
        XCTAssertEqual(PhoneCardSwipe.primary(column: "backlog", canRefine: false,
                                              canStart: true, reviewMerge: true), .start)
    }

    func testReviewMergeIsOfferedAlsoWhileAManualCheckIsOpen() {
        let open = card(["column_name": "done", "worktree_branch": "card/x",
                         "review_merge_offered": true,
                         "manual_steps": "1. Open it.", "manual_check_due": true])
        XCTAssertTrue(open.reviewMergeOffered)
        XCTAssertFalse(open.manualSteps.isEmpty)
        XCTAssertTrue(CardMerge.reviewMergeOffered(
            column: open.column, branch: open.worktreeBranch,
            running: open.reviewMergeRunning,
            daemonOffers: open.reviewMergeOffered))
    }

    func testReviewMergeHidesWhereTheMacDoesNotOfferOrItIsAtWork() {
        func offered(column: String = "done", branch: String = "card/x",
                     running: Bool = false, offers: Bool = true) -> Bool {
            CardMerge.reviewMergeOffered(column: column, branch: branch,
                                         running: running, daemonOffers: offers)
        }
        XCTAssertTrue(offered())
        XCTAssertFalse(offered(offers: false))      // an older Mac, or a Failed check
        XCTAssertFalse(offered(column: "in_progress"))
        XCTAssertFalse(offered(branch: ""))
        XCTAssertFalse(offered(running: true))
    }

    func testReviewMergeKeysDecodeTolerantly() {
        let bare = card([:])
        XCTAssertFalse(bare.reviewMergeOffered)
        XCTAssertFalse(bare.reviewMergeRunning)
        let live = card(["review_merge_offered": true, "review_merge_running": true])
        XCTAssertTrue(live.reviewMergeOffered)
        XCTAssertTrue(live.reviewMergeRunning)
    }

    // MARK: Clear on a merged Done card

    func testClearIsTheMergedCardsVerbWhenNothingElseIsLeft() {
        XCTAssertTrue(PhoneCardSwipe.finishOffered(column: "done", mergeState: "merged"))
        XCTAssertFalse(PhoneCardSwipe.finishOffered(column: "done", mergeState: "conflict"))
        XCTAssertFalse(PhoneCardSwipe.finishOffered(column: "done", mergeState: ""))
        XCTAssertFalse(PhoneCardSwipe.finishOffered(column: "in_progress", mergeState: "merged"))
        XCTAssertEqual(PhoneCardSwipe.primary(column: "done", canRefine: false,
                                              canStart: false, finish: true), .finish)
        // Fix and Review & merge still lead; only Done reads the flag.
        XCTAssertEqual(PhoneCardSwipe.primary(column: "done", canRefine: false, canStart: false,
                                              reviewMerge: true, finish: true), .reviewMerge)
        XCTAssertEqual(PhoneCardSwipe.primary(column: "done", canRefine: false, canStart: false,
                                              fix: true, finish: true), .fix)
        XCTAssertNil(PhoneCardSwipe.primary(column: "in_progress", canRefine: false,
                                            canStart: false, finish: true))
    }

    func testReviewMergeWireNameAndReceiptWords() {
        XCTAssertEqual(PhoneActions.boardReviewMerge, "board_review_merge")
        let receipt = try! JSONDecoder().decode(
            Receipt.self, from: Data(#"{"id":"t1","action":"board_review_merge"}"#.utf8))
        XCTAssertEqual(receipt.wording, "Review and merge a card")
        XCTAssertEqual(PhoneCardSwipe.reviewMergeLabel, "Review & merge")
        XCTAssertEqual(PhoneCardSwipe.reviewMergeShort, "Review & merge")
        XCTAssertEqual(PhoneCardSwipe.reviewMergeSpoken, "Review and merge")
    }

    func testFixLeadsADoneCardWhoseMergeStandsStopped() {
        XCTAssertEqual(PhoneCardSwipe.primary(column: "done", canRefine: false, canStart: false,
                                              reviewMerge: true, fix: true), .fix)
        XCTAssertEqual(PhoneCardSwipe.primary(column: "done", canRefine: false, canStart: false,
                                              reviewMerge: true, fix: false), .reviewMerge)
        XCTAssertEqual(PhoneCardSwipe.fixShort, "Fix")
        XCTAssertEqual(PhoneCardSwipe.fixSpoken, "Fix the merge")
    }

    func testTheWordsThatStay() {
        XCTAssertEqual(PhoneCardSwipe.startLabel, "Start")
        XCTAssertEqual(PhoneCardSwipe.armedLabel("Start"), "Start?")
    }

    func testMarkAsDoneClosesTheTerminalOnlyWhereTheRunIsOverAndBound() {
        let bound = card(["column_name": "in_progress", "link_state": "live",
                          "session_id": "s1"])
        let closing = PhoneCardSwipe.doneWrite(card: bound, closes: true)
        XCTAssertEqual(closing.action, PhoneActions.closeTerminal)
        XCTAssertEqual(closing.fields, ["session_id": "s1", "by_person": "1"])
        let moved = PhoneCardSwipe.doneWrite(card: bound, closes: false)
        XCTAssertEqual(moved.action, PhoneActions.boardUpdate)
        XCTAssertEqual(moved.fields, ["card_id": "c1", "column_name": "done"])
    }

    // MARK: The slide, two ways

    private func offset(_ travel: CGFloat, _ open: PhoneCardSwipe.Side?,
                        next: CGFloat = 92, rest: CGFloat = 184) -> CGFloat {
        PhoneCardSwipe.offset(forTranslation: travel, open: open, next: next, rest: rest)
    }

    func testTheCardNeverTravelsPastASidesButtons() {
        XCTAssertEqual(offset(300, nil), 92)
        XCTAssertEqual(offset(-300, nil), -184)
        XCTAssertEqual(offset(-40, nil), -40)
        XCTAssertEqual(offset(0, .next), 92)
        XCTAssertEqual(offset(0, .rest), -184)
        // A side with nothing in it does not move.
        XCTAssertEqual(offset(300, nil, next: 0), 0)
        XCTAssertEqual(offset(-300, nil, rest: 0), 0)
    }

    func testBothDirectionsThresholdsAndFlicks() {
        XCTAssertEqual(PhoneCardSwipe.minimumDrag, 20)
        XCTAssertEqual(PhoneCardSwipe.revealTravel, 56)
        XCTAssertEqual(PhoneCardSwipe.buttonWidth, 92)
        XCTAssertEqual(PhoneCardSwipe.openAfter(translation: 56, open: nil), .next)
        XCTAssertNil(PhoneCardSwipe.openAfter(translation: 55, open: nil))
        XCTAssertEqual(PhoneCardSwipe.openAfter(translation: -56, open: nil), .rest)
        XCTAssertNil(PhoneCardSwipe.openAfter(translation: -55, open: nil))
        XCTAssertEqual(PhoneCardSwipe.flickSpeed, 300)
        XCTAssertEqual(PhoneCardSwipe.openAfter(translation: -20, velocity: -400, open: nil), .rest)
        XCTAssertNil(PhoneCardSwipe.openAfter(translation: -20, velocity: -100, open: nil))
        XCTAssertEqual(PhoneCardSwipe.openAfter(translation: 20, velocity: 400, open: nil), .next)
    }

    func testAnOpenSideOnlyShutsAndOneDragNeverCrossesTheMiddle() {
        XCTAssertEqual(PhoneCardSwipe.openAfter(translation: 0, open: .next), .next)
        XCTAssertNil(PhoneCardSwipe.openAfter(translation: -300, open: .next))
        XCTAssertNil(PhoneCardSwipe.openAfter(translation: 300, open: .rest))
        XCTAssertNil(PhoneCardSwipe.openAfter(translation: -20, velocity: -400, open: .next))
        XCTAssertEqual(PhoneCardSwipe.openAfter(translation: -300, open: .rest), .rest)
    }

    func testAMostlyVerticalDragIsTheScrolls() {
        XCTAssertTrue(PhoneCardSwipe.dominantHorizontal(dx: 30, dy: 10))
        XCTAssertFalse(PhoneCardSwipe.dominantHorizontal(dx: 10, dy: 30))
    }
}
