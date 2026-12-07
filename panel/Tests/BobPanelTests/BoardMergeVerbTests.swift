import XCTest
@testable import BobPanel

/// Review and merge on a Done card: the one rule the tile, the card window
/// and the phone read (`CardMerge`), the tolerant decode of the four card
/// keys, and the Changes page's shape. `docs/card-worktrees.md`,
/// `plans/2026-10-03-review-and-merge-done-card.md`.
final class BoardMergeVerbTests: XCTestCase {

    private func card(_ json: String) throws -> BoardCard {
        try JSONDecoder().decode(BoardCard.self, from: Data(json.utf8))
    }

    private func report(_ json: String) throws -> CardChangesReport {
        try JSONDecoder().decode(CardChangesReport.self, from: Data(json.utf8))
    }

    // MARK: - CardMerge.offered

    /// MERGE is offered only on a Done card with a recorded branch, no
    /// hand-check due, and a merge state of nothing or a stop.
    func testOfferedTable() {
        for state in ["", "blocked", "unsaved", "folder_dirty", "conflict", "checks_failed"] {
            XCTAssertTrue(CardMerge.offered(column: "done", branch: "card/x",
                                            mergeState: state, manualDue: false, daemonOffers: true), state)
        }
        for state in ["merging", "merged", "bogus"] {
            XCTAssertFalse(CardMerge.offered(column: "done", branch: "card/x",
                                             mergeState: state, manualDue: false, daemonOffers: true), state)
        }
        XCTAssertFalse(CardMerge.offered(column: "done", branch: "card/x",
                                         mergeState: "", manualDue: true, daemonOffers: true))
        XCTAssertFalse(CardMerge.offered(column: "done", branch: "",
                                         mergeState: "", manualDue: false, daemonOffers: true))
        for column in ["prep", "backlog", "in_progress", "", "bogus"] {
            XCTAssertFalse(CardMerge.offered(column: column, branch: "card/x",
                                             mergeState: "", manualDue: false, daemonOffers: true), column)
        }
    }

    func testFixIsOfferedOnlyWhereAMergeStopped() {
        XCTAssertTrue(CardMerge.fixOffered(mergeState: "conflict", daemonOffers: true))
        XCTAssertTrue(CardMerge.fixOffered(mergeState: "checks_failed", daemonOffers: true))
        // Unsaved edits on main clash with the merge: Fix commits them and
        // resolves on the card's branch.
        XCTAssertTrue(CardMerge.fixOffered(mergeState: "unsaved", daemonOffers: true))
        XCTAssertFalse(CardMerge.fixOffered(mergeState: "unsaved", daemonOffers: true,
                                            fixRunning: true))
        XCTAssertEqual(CardMerge.statusWord(mergeState: "unsaved"), "UNSAVED ON MAIN")
        // Uncommitted work in the card's own folder: Fix has the card's
        // assistant commit it on the card's branch; MERGE stays offered.
        XCTAssertTrue(CardMerge.fixOffered(mergeState: "folder_dirty", daemonOffers: true))
        XCTAssertFalse(CardMerge.fixOffered(mergeState: "folder_dirty", daemonOffers: false))
        XCTAssertFalse(CardMerge.fixOffered(mergeState: "folder_dirty", daemonOffers: true,
                                            fixRunning: true))
        XCTAssertTrue(CardMerge.openStates.contains("folder_dirty"))
        XCTAssertEqual(CardMerge.statusWord(mergeState: "folder_dirty"), "UNCOMMITTED IN FOLDER")
        XCTAssertEqual(CardMerge.stopStates,
                       ["blocked", "unsaved", "folder_dirty", "conflict", "checks_failed"])
        for state in ["", "blocked", "merging", "merged"] {
            XCTAssertFalse(CardMerge.fixOffered(mergeState: state, daemonOffers: true), state)
        }
    }

    func testReviewIsOfferedOnADoneCardWithABranchAndNoReviewRunning() {
        XCTAssertTrue(CardMerge.reviewOffered(column: "done", branch: "card/x",
                                              reviewRunning: false, manualDue: false,
                                              daemonOffers: true))
        XCTAssertFalse(CardMerge.reviewOffered(column: "done", branch: "card/x",
                                               reviewRunning: true, manualDue: false,
                                              daemonOffers: true))
        XCTAssertFalse(CardMerge.reviewOffered(column: "done", branch: "",
                                               reviewRunning: false, manualDue: false,
                                              daemonOffers: true))
        XCTAssertFalse(CardMerge.reviewOffered(column: "backlog", branch: "card/x",
                                               reviewRunning: false, manualDue: false,
                                              daemonOffers: true))
    }

    /// The daemon's own fact is part of the rule: without it (a Failed
    /// hand-check, or an older daemon that publishes no key) nothing is
    /// offered, and an open check hides Run review as it hides MERGE.
    func testTheDaemonsFactDecidesAndAnOpenCheckHidesReview() throws {
        XCTAssertFalse(CardMerge.offered(column: "done", branch: "card/x",
                                         mergeState: "", manualDue: false,
                                         daemonOffers: false))
        XCTAssertFalse(CardMerge.fixOffered(mergeState: "conflict",
                                            daemonOffers: false))
        XCTAssertFalse(CardMerge.reviewOffered(column: "done", branch: "card/x",
                                               reviewRunning: false, manualDue: false,
                                               daemonOffers: false))
        XCTAssertFalse(CardMerge.reviewOffered(column: "done", branch: "card/x",
                                               reviewRunning: false, manualDue: true,
                                               daemonOffers: true))
        let absent = try card(#"{"id":"a","column_name":"done","worktree_branch":"card/x"}"#)
        XCTAssertFalse(absent.mergeOffered)
        let present = try card(#"{"id":"a","merge_offered":true}"#)
        XCTAssertTrue(present.mergeOffered)
        let malformed = try card(#"{"id":"a","merge_offered":"yes"}"#)
        XCTAssertFalse(malformed.mergeOffered)
    }

    // MARK: - The words

    func testTheLabels() {
        XCTAssertEqual(CardMerge.mergeLabel(mergeState: "", armed: false), "Merge")
        XCTAssertEqual(CardMerge.mergeLabel(mergeState: "", armed: true),
                       "Merge into main?")
        XCTAssertEqual(CardMerge.mergeLabel(mergeState: "merging", armed: false),
                       "Merging…")
        XCTAssertEqual(CardMerge.mergeLabel(mergeState: "merging", armed: true),
                       "Merging…")
        XCTAssertEqual(CardMerge.fixLabel(armed: false), "Fix")
        XCTAssertEqual(CardMerge.fixLabel(armed: true), "Fix the merge?")
    }

    func testTheVerdictLine() {
        XCTAssertEqual(CardMerge.verdictLine(verdict: "ship", running: false,
                                             current: true), "Review: SHIP")
        XCTAssertEqual(CardMerge.verdictLine(verdict: "stop", running: false,
                                             current: false),
                       "Review: STOP — reviewed at an earlier version")
        XCTAssertEqual(CardMerge.verdictLine(verdict: "", running: true,
                                             current: true), "Review running…")
        XCTAssertEqual(CardMerge.verdictLine(verdict: "ship", running: true,
                                             current: false), "Review running…")
        XCTAssertNil(CardMerge.verdictLine(verdict: "", running: false, current: true))
        XCTAssertNil(CardMerge.verdictLine(verdict: "maybe", running: false,
                                           current: true))
    }

    /// `CardActionWeight` names no merge verb: every one is dim words, and an
    /// absent primary promotes nothing.
    func testNoMergeVerbIsPrimary() {
        XCTAssertNil(CardActionWeight.primary(column: "done"))
    }

    // MARK: - Review & merge

    /// Offered on a Done card with a branch on the daemon's fact alone, so an
    /// open hand-check does not hide it (the person asked for that); hidden
    /// while running, without the fact, off Done and with no branch.
    func testReviewMergeIsOfferedAlsoWhileAHandCheckIsOpen() {
        XCTAssertTrue(CardMerge.reviewMergeOffered(column: "done", branch: "card/x",
                                                   running: false, daemonOffers: true))
        XCTAssertFalse(CardMerge.reviewMergeOffered(column: "done", branch: "card/x",
                                                    running: true, daemonOffers: true))
        XCTAssertFalse(CardMerge.reviewMergeOffered(column: "done", branch: "card/x",
                                                    running: false, daemonOffers: false))
        XCTAssertFalse(CardMerge.reviewMergeOffered(column: "backlog", branch: "card/x",
                                                    running: false, daemonOffers: true))
        XCTAssertFalse(CardMerge.reviewMergeOffered(column: "done", branch: "",
                                                    running: false, daemonOffers: true))
    }

    func testReviewMergeLabels() {
        XCTAssertEqual(CardMerge.reviewMergeLabel(running: false, armed: false),
                       "Review & merge")
        XCTAssertEqual(CardMerge.reviewMergeLabel(running: false, armed: true),
                       "Review and merge into main?")
        XCTAssertEqual(CardMerge.reviewMergeLabel(running: true, armed: true),
                       "Reviewing…")
    }

    /// A press waiting its turn behind another card reads as queued, with its
    /// place, never as `Reviewing…` (two cards pressed at once).
    func testReviewMergeRunningLabelNamesTheQueue() {
        XCTAssertEqual(CardMerge.reviewMergeRunningLabel(place: 0), "Reviewing…")
        XCTAssertEqual(CardMerge.reviewMergeRunningLabel(place: 1), "Queued · 1st in line")
        XCTAssertEqual(CardMerge.reviewMergeRunningLabel(place: 2), "Queued · 2nd in line")
        XCTAssertEqual(CardMerge.reviewMergeRunningLabel(place: 3), "Queued · 3rd in line")
        XCTAssertEqual(CardMerge.reviewMergeRunningLabel(place: 11), "Queued · 11th in line")
        XCTAssertEqual(CardMerge.reviewMergeRunningLabel(place: 22), "Queued · 22nd in line")
    }

    /// A running review says how long it probably has left; a queued press
    /// keeps its place words whatever guess arrived.
    func testReviewMergeRunningLabelCarriesTheTimeLeft() {
        let left = RunEstimate.Estimate(progress: 0.4, expectedSeconds: 600,
                                        remainingSeconds: 360, basis: 4)
        XCTAssertEqual(CardMerge.reviewMergeRunningLabel(place: 0, timeLeft: RunEstimate.timeLeft(left)),
                       "Reviewing… · ~\(RunFigures.duration(360)) left")
        XCTAssertEqual(CardMerge.reviewMergeRunningLabel(place: 0, timeLeft: nil), "Reviewing…")
        let over = RunEstimate.Estimate(progress: 0.95, expectedSeconds: 600, over: true, basis: 4)
        XCTAssertEqual(CardMerge.reviewMergeRunningLabel(place: 0, timeLeft: RunEstimate.timeLeft(over)),
                       "Reviewing… · longer than usual")
        let done = RunEstimate.Estimate(progress: 0.8, expectedSeconds: 600, basis: 4)
        XCTAssertEqual(CardMerge.reviewMergeRunningLabel(place: 0, timeLeft: RunEstimate.timeLeft(done)),
                       "Reviewing… · about done")
        XCTAssertEqual(CardMerge.reviewMergeRunningLabel(place: 2, timeLeft: RunEstimate.timeLeft(left)),
                       "Queued · 2nd in line")
    }

    func testReviewMergeEstimateDecodesAndIsAbsentByDefault() throws {
        let with = try JSONDecoder().decode(BoardCard.self, from: Data("""
        {"id":"c","title":"t","review_merge_estimate":{"progress":0.5,"expected_seconds":600,
         "remaining_seconds":300,"over":false,"basis":3,"similar":3}}
        """.utf8))
        XCTAssertEqual(with.reviewMergeEstimate?.remainingSeconds, 300)
        let without = try JSONDecoder().decode(BoardCard.self, from: Data(#"{"id":"c","title":"t"}"#.utf8))
        XCTAssertNil(without.reviewMergeEstimate)
    }

    func testReviewMergeKeysDecodeTolerantly() throws {
        let absent = try card(#"{"id":"a","column_name":"done"}"#)
        XCTAssertFalse(absent.reviewMergeOffered)
        XCTAssertFalse(absent.reviewMergeRunning)
        let present = try card(#"{"id":"a","review_merge_offered":true,"review_merge_running":true}"#)
        XCTAssertTrue(present.reviewMergeOffered)
        XCTAssertTrue(present.reviewMergeRunning)
        let malformed = try card(#"{"id":"a","title":"kept","review_merge_offered":"yes","review_merge_running":3}"#)
        XCTAssertFalse(malformed.reviewMergeOffered)
        XCTAssertFalse(malformed.reviewMergeRunning)
        XCTAssertEqual(malformed.title, "kept")
    }

    func testReviewSessionIdDecodesTolerantly() throws {
        XCTAssertEqual(try card(#"{"id":"a"}"#).reviewSessionId, "")
        XCTAssertEqual(try card(#"{"id":"a","review_session_id":"rev-1"}"#).reviewSessionId,
                       "rev-1")
        let bad = try card(#"{"id":"a","title":"kept","review_session_id":7}"#)
        XCTAssertEqual(bad.reviewSessionId, "")
        XCTAssertEqual(bad.title, "kept")
    }

    @MainActor
    func testArmingReviewMergeDropsEveryOtherArm() {
        let state = BoardState()
        state.armMerge("a")
        state.armReviewMerge("a")
        XCTAssertNil(state.mergeArmed)
        XCTAssertEqual(state.reviewMergeArmed, "a")
        state.armFix("a")
        XCTAssertNil(state.reviewMergeArmed)
        state.armReviewMerge("a")
        state.disarm()
        XCTAssertNil(state.reviewMergeArmed)
    }

    /// A confirmed Review & merge stays disabled until a snapshot shows the
    /// daemon took it: a frame with the same merge facts keeps the hold, a
    /// frame where the card is running releases it, and so does the card
    /// leaving the board (5 Dec 2026: "it jumps back to being active").
    @MainActor
    func testAConfirmedVerbIsHeldUntilTheSnapshotShowsItPickedUp() throws {
        let state = BoardState()
        let offered = try card(#"{"id":"a","column_name":"done","worktree_branch":"card/a","merge_offered":true,"review_merge_offered":true}"#)
        state.verbPressed["a"] = BoardState.VerbPress(mark: BoardState.verbMark(offered), at: Date())
        var board = Board()
        board.cards = [offered]
        state.reconcile(with: board)
        XCTAssertNotNil(state.verbPressed["a"], "an unchanged frame keeps the hold")

        var running = offered
        running.reviewMergeOffered = false
        running.reviewMergeRunning = true
        board.cards = [running]
        state.reconcile(with: board)
        XCTAssertNil(state.verbPressed["a"], "the daemon picked it up")

        state.verbPressed["a"] = BoardState.VerbPress(mark: BoardState.verbMark(offered), at: Date())
        board.cards = []
        state.reconcile(with: board)
        XCTAssertNil(state.verbPressed["a"], "a card gone has nothing to wait for")
    }

    /// The tile's facts carry the hold, so the tile redraws disabled.
    @MainActor
    func testTheTileFactsCarryTheHold() throws {
        let state = BoardState()
        let c = try card(#"{"id":"a","column_name":"done"}"#)
        XCTAssertFalse(BoardTileFacts(card: c, state: state, chrome: BoardChrome(Board())).verbPressed)
        state.verbPressed["a"] = BoardState.VerbPress(mark: BoardState.verbMark(c), at: Date())
        XCTAssertTrue(BoardTileFacts(card: c, state: state, chrome: BoardChrome(Board())).verbPressed)
    }

    // MARK: - The CHANGES section

    func testChangesIsInTheDoneAndEndedOrdersBehindMore() {
        XCTAssertEqual(CardSections.Section.changes.rawValue, "CHANGES")
        for stage in [CardSections.Stage.done, .ended] {
            let order = CardSections.order(for: stage)
            XCTAssertEqual(order.filter { $0 == .changes }.count, 1, "\(stage)")
            XCTAssertGreaterThan(order.firstIndex(of: .changes)!,
                                 order.firstIndex(of: .more)!, "\(stage)")
            XCTAssertTrue(CardSections.hidden(for: stage).contains(.changes))
            XCTAssertFalse(CardSections.isOpen(.changes, stage: stage, opened: []))
        }
    }

    // MARK: - Decoding

    func testACardWithoutTheKeysDecodesEmpty() throws {
        let decoded = try card(#"{"id":"a","title":"kept","column_name":"done"}"#)
        XCTAssertEqual(decoded.mergeState, "")
        XCTAssertEqual(decoded.mergeLine, "")
        XCTAssertEqual(decoded.reviewVerdict, "")
        XCTAssertFalse(decoded.reviewRunning)
        XCTAssertEqual(decoded.title, "kept")
    }

    func testACardWithTheKeysDecodesThem() throws {
        let decoded = try card(#"""
            {"id":"a","column_name":"done","worktree_branch":"card/abcd1234-x",
             "merge_state":"conflict","merge_line":"Merge needs you: stopped.",
             "review_verdict":"stop","review_running":true}
            """#)
        XCTAssertEqual(decoded.mergeState, "conflict")
        XCTAssertEqual(decoded.mergeLine, "Merge needs you: stopped.")
        XCTAssertEqual(decoded.reviewVerdict, "stop")
        XCTAssertTrue(decoded.reviewRunning)
        XCTAssertTrue(CardMerge.offered(column: decoded.column,
                                        branch: decoded.worktreeBranch,
                                        mergeState: decoded.mergeState,
                                        manualDue: decoded.needsManualCheck, daemonOffers: true))
    }

    func testAMalformedKeyNeverBlanksTheCard() throws {
        let decoded = try card(#"""
            {"id":"a","title":"kept","merge_state":3,"merge_line":null,
             "review_verdict":{},"review_running":"yes"}
            """#)
        XCTAssertEqual(decoded.title, "kept")
        XCTAssertEqual(decoded.mergeState, "")
        XCTAssertEqual(decoded.mergeLine, "")
        XCTAssertEqual(decoded.reviewVerdict, "")
        XCTAssertFalse(decoded.reviewRunning)
    }

    /// A page with no `files` key decodes to an empty list, never a failure.
    func testAChangesReportWithoutFilesDecodesEmpty() throws {
        let decoded = try report(#"{"available":true,"branch":"card/x","ahead":0}"#)
        XCTAssertTrue(decoded.available)
        XCTAssertEqual(decoded.files, [])
        XCTAssertEqual(decoded.commits, [])
        XCTAssertEqual(decoded.ahead, 0)
        XCTAssertEqual(decoded.review, CardChangeReview())
        XCTAssertFalse(decoded.mergeOffered)
    }

    func testAChangesReportDecodesItsRowsAndKeepsTheTip() throws {
        let decoded = try report(#"""
            {"available":true,"card_id":"a","branch":"card/x","trunk":"main",
             "merge_base":"abcd1234","branch_tip":"\#(String(repeating: "a", count: 40))",
             "ahead":2,"behind":1,
             "commits":[{"sha8":"11112222","author":"Ada","at":1700000000,"subject":"edit"}],
             "files":[{"path":"a.txt","added":3,"removed":1,"binary":false},
                      {"path":"img.png","added":0,"removed":0,"binary":true}],
             "files_total":2,"files_truncated":false,"commits_truncated":false,
             "merge_offered":true,"merge_refusal":"",
             "review":{"verdict":"ship","tip":"aaaaaaaa","current":true}}
            """#)
        XCTAssertEqual(decoded.ahead, 2)
        XCTAssertEqual(decoded.behind, 1)
        XCTAssertEqual(decoded.commits.map(\.subject), ["edit"])
        XCTAssertEqual(decoded.files.map(\.path), ["a.txt", "img.png"])
        XCTAssertEqual(decoded.files[0].added, 3)
        XCTAssertTrue(decoded.files[1].binary)
        XCTAssertEqual(decoded.branchTip.count, 40)
        XCTAssertTrue(decoded.mergeOffered)
        XCTAssertEqual(decoded.review.verdict, "ship")
        XCTAssertTrue(decoded.review.current)
        // No `rubric_lines` (an older Mac's daemon): empty, nothing else lost.
        XCTAssertEqual(decoded.review.rubricLines, [])
    }

    func testTheReviewRubricLinesDecodeVerbatim() throws {
        let decoded = try report(#"""
            {"available":true,"branch":"card/x","ahead":1,
             "review":{"verdict":"ship","tip":"aaaaaaaa","current":true,
                       "rubric_lines":["Intent: stamp the review on the merge",
                                       "Door: two-way — cheap to reverse"]}}
            """#)
        XCTAssertEqual(decoded.review.rubricLines,
                       ["Intent: stamp the review on the merge",
                        "Door: two-way — cheap to reverse"])
        XCTAssertTrue(decoded.review.current)
    }

    func testAMalformedRubricNeverBlanksTheReport() throws {
        let decoded = try report(#"""
            {"available":true,"branch":"card/x","ahead":3,
             "review":{"verdict":"stop","tip":"bbbbbbbb","current":true,
                       "rubric_lines":"not a list"}}
            """#)
        XCTAssertTrue(decoded.available)
        XCTAssertEqual(decoded.ahead, 3)
        XCTAssertEqual(decoded.review.verdict, "stop")
        XCTAssertEqual(decoded.review.rubricLines, [])
    }

    func testADiffDecodesAndTheUnreadableOneHasWords() throws {
        let diff = try JSONDecoder().decode(CardChangeDiff.self, from: Data(
            #"{"available":true,"path":"a.txt","text":"+two","truncated":true}"#.utf8))
        XCTAssertTrue(diff.available)
        XCTAssertEqual(diff.text, "+two")
        XCTAssertTrue(diff.truncated)
        XCTAssertFalse(CardChangeDiff.unreadable.available)
        XCTAssertFalse(CardChangeDiff.unreadable.reason.isEmpty)
    }

    // MARK: - The armed slots

    @MainActor
    func testMergeAndFixArmInTheirOwnSlotsAndDisarmTogether() {
        let state = BoardState()
        state.armMerge("a")
        XCTAssertEqual(state.mergeArmed, "a")
        state.armFix("a")
        XCTAssertNil(state.mergeArmed)
        XCTAssertEqual(state.fixArmed, "a")
        state.arm("b")
        XCTAssertNil(state.fixArmed)
        state.armMerge("a")
        state.disarm()
        XCTAssertNil(state.mergeArmed)
        XCTAssertNil(state.fixArmed)
        XCTAssertNil(state.armed)
    }
}
