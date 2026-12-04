import XCTest
@testable import BobPhone

/// Quick decisions: which cards qualify and in what order, which verb each
/// wears and sends, the counter, the empty state, and the change digest from
/// whatever the card carries — partial or absent.
final class QuickDecisionsTests: XCTestCase {
    private func card(_ id: String, _ fields: [String: Any] = [:]) -> [String: Any] {
        var json: [String: Any] = ["id": id, "title": "T \(id)", "project": "p",
                                   "column_name": "backlog", "plan_path": "plans/x.md",
                                   "tool": "claude"]
        for (key, value) in fields { json[key] = value }
        return json
    }

    private func doneCard(_ id: String, _ fields: [String: Any] = [:]) -> [String: Any] {
        card(id, ["column_name": "done", "worktree_branch": "card/\(id)",
                  "review_merge_offered": true, "merge_offered": true].merging(fields) { $1 })
    }

    private func board(_ cards: [[String: Any]], merge: Bool = true,
                       dispatch: Bool = true) -> Board {
        let json: [String: Any] = ["cards": cards, "merge_writable": merge,
                                   "dispatch_enabled": dispatch]
        let data = try! JSONSerialization.data(withJSONObject: json)
        return try! JSONDecoder().decode(Board.self, from: data)
    }

    private func decoded(_ json: [String: Any]) -> BoardCard {
        let data = try! JSONSerialization.data(withJSONObject: json)
        return try! JSONDecoder().decode(BoardCard.self, from: data)
    }

    // MARK: Which cards, in what order

    func testDoneWalksFirstThenBacklogEachInBoardOrder() {
        let b = board([card("b1"), doneCard("d1"), card("b2"), doneCard("d2")])
        let items = QuickDecisions.items(board: b, needsYouIds: [])
        XCTAssertEqual(items.map(\.id), ["d1", "d2", "b1", "b2"])
        XCTAssertEqual(items.map(\.verb), [.reviewMerge, .reviewMerge, .start, .start])
        XCTAssertEqual(items.map(\.group), [.done, .done, .backlog, .backlog])
    }

    func testACardAlreadyOnNeedsYouIsNotListed() {
        let b = board([doneCard("d1"), card("b1"), card("b2", ["start_ask_id": "a1"]),
                       doneCard("d2", ["manual_check_due": true]),
                       doneCard("d3", ["needs_you": true])])
        XCTAssertEqual(QuickDecisions.items(board: b, needsYouIds: ["b1"]).map(\.id), ["d1"])
    }

    func testDoneNeedsTheMacsOfferAndTheWritableSwitch() {
        XCTAssertTrue(QuickDecisions.items(board: board([doneCard("d1")], merge: false),
                                           needsYouIds: []).isEmpty)
        XCTAssertTrue(QuickDecisions.items(
            board: board([doneCard("d1", ["review_merge_offered": false])]),
            needsYouIds: []).isEmpty)
        XCTAssertTrue(QuickDecisions.items(
            board: board([doneCard("d1", ["worktree_branch": ""])]), needsYouIds: []).isEmpty)
        XCTAssertTrue(QuickDecisions.items(
            board: board([doneCard("d1", ["review_merge_running": true])]),
            needsYouIds: []).isEmpty)
    }

    func testAStoppedMergeOffersFixAheadOfReviewAndMerge() {
        let b = board([doneCard("d1", ["merge_state": "conflict"])])
        XCTAssertEqual(QuickDecisions.items(board: b, needsYouIds: []).map(\.verb), [.fix])
        let running = board([doneCard("d1", ["merge_state": "conflict",
                                             "merge_fix_running": true])])
        XCTAssertEqual(QuickDecisions.items(board: running, needsYouIds: []).map(\.verb),
                       [.reviewMerge])
    }

    func testBacklogNeedsAPlanTheLauncherAndTheCardScreensStartGate() {
        XCTAssertTrue(QuickDecisions.items(board: board([card("b1")], dispatch: false),
                                           needsYouIds: []).isEmpty)
        for broken: [String: Any] in [
            ["plan_path": ""], ["tool": ""], ["queue_state": "queued"], ["session_id": "s1"],
            ["link_state": "live"], ["kind": "scout"],
            ["batch": ["rank": 2, "size": 3, "state": "waiting"]],
        ] {
            XCTAssertTrue(QuickDecisions.items(board: board([card("b1", broken)]),
                                               needsYouIds: []).isEmpty, "\(broken)")
        }
    }

    func testPrepAndInProgressCardsAreNeverListed() {
        let b = board([card("p", ["column_name": "prep"]),
                       card("i", ["column_name": "in_progress"])])
        XCTAssertTrue(QuickDecisions.items(board: b, needsYouIds: []).isEmpty)
    }

    func testADuplicateIdIsListedOnce() {
        let b = board([doneCard("d1"), doneCard("d1")])
        XCTAssertEqual(QuickDecisions.items(board: b, needsYouIds: []).count, 1)
    }

    // MARK: The walk

    func testCounterIsOneBasedAndClamped() {
        XCTAssertEqual(QuickDecisions.counter(index: 2, count: 7), "3 of 7")
        XCTAssertEqual(QuickDecisions.counter(index: 0, count: 1), "1 of 1")
        XCTAssertEqual(QuickDecisions.counter(index: 9, count: 3), "3 of 3")
        XCTAssertEqual(QuickDecisions.counter(index: 0, count: 0), "")
    }

    func testClampKeepsThePlaceWhenTheListShrinks() {
        XCTAssertEqual(QuickDecisions.clamp(5, count: 3), 2)
        XCTAssertEqual(QuickDecisions.clamp(-1, count: 3), 0)
        XCTAssertEqual(QuickDecisions.clamp(1, count: 3), 1)
        XCTAssertEqual(QuickDecisions.clamp(4, count: 0), 0)
    }

    func testSkipStopsAtTheLastCard() {
        XCTAssertTrue(QuickDecisions.canSkip(index: 0, count: 2))
        XCTAssertFalse(QuickDecisions.canSkip(index: 1, count: 2))
        XCTAssertFalse(QuickDecisions.canSkip(index: 0, count: 0))
    }

    func testTheEmptyStateIsInWords() {
        XCTAssertTrue(QuickDecisions.emptyLine.hasPrefix("Nothing is waiting"))
        XCTAssertEqual(QuickDecisions.entryLine(count: 4), "Quick decisions · 4")
    }

    // MARK: The wire is the Board's own

    func testEachVerbSendsTheBoardsActionAndFields() {
        let start = QuickDecisions.send(.start, card: decoded(card("b1")))
        XCTAssertEqual(start.action, PhoneActions.boardDispatch)
        XCTAssertEqual(start.fields, ["card_id": "b1"])
        let planless = QuickDecisions.send(.start, card: decoded(card("b1", ["plan_path": ""])))
        XCTAssertEqual(planless.fields["skip_plan_gate"], "true")
        let scout = QuickDecisions.send(
            .start, card: decoded(card("b1", ["plan_path": "", "kind": "scout"])))
        XCTAssertNil(scout.fields["skip_plan_gate"])
        let merge = QuickDecisions.send(.reviewMerge, card: decoded(doneCard("d1")))
        XCTAssertEqual(merge.action, PhoneActions.boardReviewMerge)
        XCTAssertEqual(merge.fields, ["card_id": "d1"])
        let fix = QuickDecisions.send(.fix, card: decoded(doneCard("d1")))
        XCTAssertEqual(fix.action, PhoneActions.boardMergeFix)
    }

    func testTheWordsAreTheBoardsWords() {
        XCTAssertEqual(QuickDecisions.label(.reviewMerge), PhoneCardSwipe.reviewMergeShort)
        XCTAssertEqual(QuickDecisions.label(.start), PhoneCardSwipe.startLabel)
        XCTAssertEqual(QuickDecisions.label(.fix), PhoneCardSwipe.fixShort)
    }

    func testApproveIsOfferedUntilTheDigestIsApproved() {
        XCTAssertTrue(QuickDecisions.approveOffered(supported: true, planDigest: "d", approved: ""))
        XCTAssertTrue(QuickDecisions.approveOffered(supported: true, planDigest: "d", approved: "old"))
        XCTAssertFalse(QuickDecisions.approveOffered(supported: true, planDigest: "d", approved: "d"))
        XCTAssertFalse(QuickDecisions.approveOffered(supported: false, planDigest: "d", approved: ""))
        XCTAssertFalse(QuickDecisions.approveOffered(supported: true, planDigest: "", approved: ""))
        let fields = QuickDecisions.approveFields(card: decoded(card("b1")), planPath: "p.md",
                                                  planDigest: "d")
        XCTAssertEqual(fields, ["card_id": "b1", "plan_path": "p.md", "plan_digest": "d"])
    }

    // MARK: The digest

    func testADigestWithNothingIsEmptyAndDoesNotCrash() {
        let d = QuickDecisions.digest(card: decoded(["id": "c"]), report: nil, record: nil,
                                      planText: nil)
        XCTAssertTrue(d.isEmpty)
    }

    func testTheSummaryAloneIsTheHeadline() {
        let d = QuickDecisions.digest(card: decoded(card("c", ["summary": "  Adds a pager.  "])),
                                      report: nil, record: nil, planText: nil)
        XCTAssertEqual(d.headline, "Adds a pager.")
        XCTAssertTrue(d.sections.isEmpty)
    }

    func testTheWorkReportFillsAskedChangedVerifiedAndUnchecked() {
        let report = WorkReport.Parsed(
            labelled: true, asked: "Add a pager", changed: ["a.swift", "b.swift"],
            verified: ["tests pass"], unchecked: ["Open the app", "Swipe once"],
            whyNotAutomated: "needs a screen", headline: "Pager added")
        let d = QuickDecisions.digest(card: decoded(card("c", ["summary": "old"])),
                                      report: report, record: nil, planText: nil)
        XCTAssertEqual(d.headline, "Pager added")
        XCTAssertEqual(d.sections.map(\.kind), [.asked, .changed, .verified, .unchecked])
        let unchecked = d.sections.first { $0.kind == .unchecked }!
        XCTAssertEqual(unchecked.lines, ["1. Open the app", "2. Swipe once",
                                         "Why not automated: needs a screen"])
        XCTAssertTrue(unchecked.openByDefault)
        XCTAssertFalse(d.sections.first { $0.kind == .asked }!.openByDefault)
    }

    func testAClampedListSaysHowManyMore() {
        let report = WorkReport.Parsed(labelled: true, changed: ["a", "b", "c", "d"],
                                       changedTotal: 9)
        let d = QuickDecisions.digest(card: decoded(card("c")), report: report, record: nil,
                                      planText: nil)
        let changed = d.sections.first { $0.kind == .changed }!
        XCTAssertEqual(changed.lines.last, "+5 more")
        XCTAssertFalse(changed.openByDefault, "five lines fold")
    }

    func testNothingUncheckedIsSaidInWords() {
        let report = WorkReport.Parsed(labelled: true, nothingUnchecked: true)
        let d = QuickDecisions.digest(card: decoded(card("c")), report: report, record: nil,
                                      planText: nil)
        XCTAssertEqual(d.sections.first { $0.kind == .unchecked }?.lines,
                       [WorkReport.nothingUnchecked])
    }

    func testFilesComeFromTheRecordElseTheCardsHead() {
        let head = decoded(card("c", ["work_record": ["files_available": true,
                                                       "files_total": 2, "added": 10,
                                                       "removed": 3]]))
        XCTAssertEqual(QuickDecisions.filesLine(card: head, record: nil),
                       "2 files changed, +10 −3.")
        let recordData = try! JSONSerialization.data(withJSONObject: [
            "files_available": true, "files_total": 1, "lines_added": 4, "lines_removed": 0,
            "files_changed": 1])
        let record = try! JSONDecoder().decode(WorkRecord.self, from: recordData)
        XCTAssertEqual(QuickDecisions.filesLine(card: head, record: record),
                       "1 file changed, +4 −0.")
        XCTAssertNil(QuickDecisions.filesLine(card: decoded(card("c")), record: nil))
    }

    func testRisksAreReadFromThePlanUnderTheirOwnHeading() {
        let plan = """
        # Plan
        ## Steps
        - one
        ## Risks
        - The pager may fight the scroll view.
        * Receipts replay after a restart.

        Plain sentence.
        ### Deeper
        stays in
        ## Acceptance criteria
        - not a risk
        """
        XCTAssertEqual(QuickDecisions.risks(inPlan: plan), [
            "The pager may fight the scroll view.", "Receipts replay after a restart.",
            "Plain sentence.", "### Deeper", "stays in"])
        XCTAssertEqual(QuickDecisions.risks(inPlan: "## Steps\n- one"), [])
        XCTAssertEqual(QuickDecisions.risks(inPlan: ""), [])
        XCTAssertEqual(QuickDecisions.risks(inPlan: "## Risks"), [])
    }

    func testRisksAndManualCheckAreOpenAndTheRest() {
        let c = decoded(card("c", ["manual_check_due": true, "manual_steps": "1. Look",
                                    "run_figures": ["cost_usd": 1.4, "cost_coverage": "full",
                                                    "active_seconds": 1380],
                                    "run_health": ["class": "worrying", "attention": true]]))
        let d = QuickDecisions.digest(card: c, report: nil, record: nil,
                                      planText: "## Risks\n- Heavy")
        XCTAssertEqual(d.sections.map(\.kind), [.risks, .manualCheck, .cost, .health])
        XCTAssertEqual(d.sections.map(\.openByDefault), [true, true, false, true])
        XCTAssertEqual(d.sections[1].lines, ["A check is waiting for a person.", "1. Look"])
        XCTAssertEqual(d.sections[2].lines, ["$1.40 · 23 min"])
    }

    func testTheMergeAndReviewLinesUseTheMacsOwnWords() {
        let c = decoded(doneCard("d1", ["merge_state": "conflict",
                                        "merge_line": "Conflict in a.swift",
                                        "review_verdict": "ship"]))
        let lines = QuickDecisions.reviewLines(c)
        XCTAssertEqual(lines, ["Branch card/d1 — not on main yet", "Conflict",
                               "Conflict in a.swift",
                               "Review: SHIP"])
    }

    func testAWrongTypedKeyNeverBlanksTheDigest() {
        let c = decoded(card("c", ["summary": "Kept", "run_figures": "nope",
                                    "run_health": 3, "work_record": []]))
        let d = QuickDecisions.digest(card: c, report: nil, record: nil, planText: nil)
        XCTAssertEqual(d.headline, "Kept")
    }
}
