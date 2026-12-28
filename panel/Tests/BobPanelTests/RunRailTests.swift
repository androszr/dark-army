import XCTest
@testable import BobPanel

/// The other runs' rails (`CardJourney.runRails`): Prep, Review & merge and
/// Deploy, each from the board card (Deploy: the project's newest run) and
/// nothing guessed. The rule is byte-pinned to the phone's copy by
/// `host/tests/test_card_journey_parity.py`.
final class RunRailTests: XCTestCase {
    private func card(_ column: String) -> BoardCard {
        var c = BoardCard()
        c.id = "c1"
        c.column = column
        return c
    }

    private func marks(_ rail: CardJourney.RunRail?) -> [CardJourney.Mark] {
        rail?.stops.map(\.mark) ?? []
    }

    private func run(_ state: String, findings: Int = 0,
                     _ steps: [(String, String)] = []) -> DeployRun {
        var r = DeployRun()
        r.id = "r1"
        r.state = state
        r.findings = findings
        r.steps = steps.map { id, status in
            var s = DeployStep()
            s.id = id
            s.status = status
            return s
        }
        return r
    }

    // MARK: Prep

    func testPrepFollowsTheRefinement() {
        var c = card("prep")
        XCTAssertNil(CardJourney.prepRail(card: c, planner: false, report: nil))
        c.refineState = "dispatching"
        XCTAssertEqual(marks(CardJourney.prepRail(card: c, planner: false, report: nil)),
                       [.current, .ahead, .ahead, .ahead])
        c.refineState = "live"
        XCTAssertEqual(marks(CardJourney.prepRail(card: c, planner: false, report: nil)),
                       [.passed, .current, .ahead, .ahead])
        XCTAssertEqual(marks(CardJourney.prepRail(card: c, planner: true, report: nil)),
                       [.passed, .passed, .current, .ahead])
        c.refineState = "ended"
        let ended = CardJourney.prepRail(card: c, planner: true, report: nil)
        XCTAssertEqual(marks(ended), [.passed, .passed, .stopped, .ahead])
        XCTAssertEqual(ended?.caption, "Planning ended without a plan")
    }

    func testAFiledPlanIsReachedAndTimedOnlyWhereWitnessed() {
        var c = card("backlog")
        c.planPath = "plans/x.md"
        let report = CardTimelineReport(steps: [
            CardTimelineStep(kind: "refine_started", label: "", at: 1000),
            CardTimelineStep(kind: "plan_attached", label: "", at: 1720),
        ])
        let rail = CardJourney.prepRail(card: c, planner: false, report: report)
        XCTAssertEqual(marks(rail), [.passed, .passed, .passed, .current])
        XCTAssertEqual(rail?.caption, "Planned in 12m")
        XCTAssertNil(CardJourney.prepRail(card: c, planner: false, report: nil)?.caption)
        XCTAssertEqual(CardJourney.stopWords(rail!.stops[3], last: true), "✓")
        // Built: the journey's PLAN covers it, and a scout has no plan.
        c.column = "in_progress"
        XCTAssertNil(CardJourney.prepRail(card: c, planner: false, report: nil))
    }

    // MARK: Review & merge

    func testReviewAndMergeWalksThePhases() {
        var c = card("done")
        XCTAssertNil(CardJourney.reviewMergeRail(card: c))
        c.reviewMergePhase = "waiting"
        XCTAssertEqual(marks(CardJourney.reviewMergeRail(card: c)),
                       [.current, .ahead, .ahead, .ahead, .ahead])
        c.reviewMergePhase = "reviewing"
        XCTAssertEqual(marks(CardJourney.reviewMergeRail(card: c)),
                       [.passed, .current, .ahead, .ahead, .ahead])
        c.reviewMergePhase = "approved"
        c.reviewVerdict = "ship"
        XCTAssertEqual(marks(CardJourney.reviewMergeRail(card: c)),
                       [.passed, .passed, .passed, .current, .ahead])
        c.reviewMergePhase = ""
        c.mergeState = "merging"
        XCTAssertEqual(marks(CardJourney.reviewMergeRail(card: c)),
                       [.passed, .passed, .passed, .current, .ahead])
        c.mergeState = "merged"
        c.mergeLine = "Merged into main."
        let merged = CardJourney.reviewMergeRail(card: c)
        XCTAssertEqual(marks(merged), [.passed, .passed, .passed, .passed, .current])
        XCTAssertEqual(merged?.caption, "Merged into main.")
    }

    func testAStopIsDrawnWhereItHappened() {
        var c = card("done")
        c.reviewVerdict = "stop"
        XCTAssertEqual(marks(CardJourney.reviewMergeRail(card: c)),
                       [.passed, .passed, .stopped, .ahead, .ahead])
        c.limitsStop = "approved"
        let approved = CardJourney.reviewMergeRail(card: c)
        XCTAssertEqual(marks(approved), [.passed, .passed, .current, .ahead, .ahead])
        XCTAssertEqual(approved?.caption, "Test limits approved. Waiting to merge")
        c.reviewVerdict = "ship"
        c.mergeState = "conflict"
        XCTAssertEqual(marks(CardJourney.reviewMergeRail(card: c)),
                       [.passed, .passed, .passed, .stopped, .ahead])
        // Every stop Fix answers is drawn stopped, the card's own
        // uncommitted folder included (`CardMerge.stopStates`).
        for state in ["blocked", "unsaved", "folder_dirty", "checks_failed"] {
            c.mergeState = state
            XCTAssertEqual(marks(CardJourney.reviewMergeRail(card: c)),
                           [.passed, .passed, .passed, .stopped, .ahead], state)
        }
    }

    func testAMergeNobodyReviewedSkipsTheReview() {
        var c = card("done")
        c.mergeState = "merged"
        XCTAssertEqual(marks(CardJourney.reviewMergeRail(card: c)),
                       [.skipped, .skipped, .skipped, .passed, .current])
        XCTAssertNil(CardJourney.reviewMergeRail(card: card("in_progress")))
    }

    // MARK: Deploy

    func testDeployFollowsTheRunsSteps() {
        XCTAssertEqual(marks(CardJourney.deployRail(run: DeployRun())),
                       [.ahead, .ahead, .ahead, .ahead, .ahead])
        XCTAssertEqual(marks(CardJourney.deployRail(run: run("reviewing"))),
                       [.current, .ahead, .ahead, .ahead, .ahead])
        XCTAssertEqual(marks(CardJourney.deployRail(run: run("fixing", findings: 2))),
                       [.passed, .current, .ahead, .ahead, .ahead])
        XCTAssertEqual(marks(CardJourney.deployRail(run: run("fixing"))),
                       [.passed, .skipped, .current, .ahead, .ahead])
        XCTAssertEqual(marks(CardJourney.deployRail(
            run: run("fixing", findings: 1, [("security", "done")]))),
                       [.passed, .passed, .passed, .current, .ahead])
        XCTAssertEqual(marks(CardJourney.deployRail(
            run: run("done", findings: 1, [("security", "done"), ("commit", "done"),
                                           ("push", "done")]))),
                       [.passed, .passed, .passed, .passed, .current])
        XCTAssertEqual(marks(CardJourney.deployRail(
            run: run("done", findings: 1, [("security", "failed"), ("commit", "skipped"),
                                           ("push", "skipped")]))),
                       [.passed, .passed, .stopped, .ahead, .ahead])
        XCTAssertEqual(marks(CardJourney.deployRail(
            run: run("done", findings: 1, [("security", "done"), ("commit", "done"),
                                           ("push", "failed")]))),
                       [.passed, .passed, .passed, .passed, .stopped])
    }

    func testACardListedInDeployDrawsItsProjectsRail() {
        var c = card("done")
        c.mergeState = "merged"
        var listed = DeployCard()
        listed.id = "c1"
        var project = DeployProject()
        project.cards = [listed]
        project.run = run("reviewing")
        let group = DeployGroup(available: true, projects: [project])
        let rails = CardJourney.runRails(card: c, planner: false, report: nil, deploy: group)
        XCTAssertEqual(rails.map(\.kind), [.reviewMerge, .deploy])
        XCTAssertEqual(CardJourney.deployRail(runId: "r1", deploy: group)?.kind, .deploy)
        XCTAssertNil(CardJourney.deployRail(runId: "other", deploy: group))
    }

    func testAFinishedPushedRunWasNotANewCardsDeploy() {
        var c = card("done")
        c.mergeState = "merged"
        var listed = DeployCard()
        listed.id = "c1"
        var project = DeployProject()
        project.cards = [listed]
        project.run = run("done", findings: 1, [("push", "done"), ("ci", "failed")])
        let group = DeployGroup(available: true, projects: [project])
        let rail = CardJourney.runRails(card: c, planner: false, report: nil,
                                        deploy: group).last
        XCTAssertEqual(rail?.caption, "Merged to main, not yet on the remote")
        XCTAssertEqual(marks(rail), [.ahead, .ahead, .ahead, .ahead, .ahead])
        // The deploy session's own rail still follows its run.
        XCTAssertNotEqual(CardJourney.deployRail(runId: "r1", deploy: group)?.caption,
                          "Merged to main, not yet on the remote")
    }

    func testARunRailIsOneSentence() {
        var c = card("done")
        c.reviewMergePhase = "reviewing"
        let rail = CardJourney.reviewMergeRail(card: c)!
        XCTAssertTrue(CardJourney.spoken(rail).hasPrefix(
            "Review & Merge. Start, passed; Review, now; Verdict, ahead"))
    }
}
