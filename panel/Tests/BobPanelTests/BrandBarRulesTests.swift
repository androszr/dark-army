import XCTest
@testable import BobPanel

/// The top bar's rules: the prompt names the view on screen, the tally says
/// only what is not zero, and the rebuild button shows only when there is
/// something to rebuild.
final class BrandBarRulesTests: XCTestCase {
    private let pages = ["Reports", "Review", "History"]

    func testBoardIsTheHome() {
        XCTAssertEqual(BrandBarRules.shown(terminals: false, page: "Inbox", pages: pages), .board)
        XCTAssertEqual(BrandBarRules.shown(terminals: false, page: nil, pages: pages), .board)
        XCTAssertEqual(BrandBarRules.View.board.path, "~/board")
    }

    func testAPageNamesItsOwnPath() {
        let shown = BrandBarRules.shown(terminals: false, page: "Review", pages: pages)
        XCTAssertEqual(shown, .page("Review"))
        XCTAssertEqual(shown.path, "~/review")
    }

    func testTerminalsWinOverAPage() {
        let shown = BrandBarRules.shown(terminals: true, page: "Reports", pages: pages)
        XCTAssertEqual(shown, .terminals)
        XCTAssertEqual(shown.path, "~/terminals")
    }

    func testOfflineIsTheWholeTally() {
        XCTAssertEqual(BrandBarRules.status(connected: false, working: 3, attention: 1, idle: 2),
                       [.init(text: "offline", alarm: true)])
    }

    func testTheTallySkipsZeroesAndOnlyNeedYouIsTheAlarm() {
        XCTAssertEqual(BrandBarRules.status(connected: true, working: 4, attention: 0, idle: 3),
                       [.init(text: "4 working", alarm: false), .init(text: "3 idle", alarm: false)])
        XCTAssertEqual(BrandBarRules.status(connected: true, working: 0, attention: 2, idle: 0),
                       [.init(text: "2 need you", alarm: true)])
    }

    func testAnEmptyFleetIsQuiet() {
        XCTAssertEqual(BrandBarRules.status(connected: true, working: 0, attention: 0, idle: 0),
                       [.init(text: "quiet", alarm: false)])
    }

    func testRebuildShowsOnlyWhenThereIsSomethingToDo() {
        XCTAssertFalse(BrandBarRules.rebuildOnBar(canRebuild: true, stale: false,
                                                  rebuilding: false, outcome: ""))
        XCTAssertTrue(BrandBarRules.rebuildOnBar(canRebuild: true, stale: true,
                                                 rebuilding: false, outcome: ""))
        XCTAssertTrue(BrandBarRules.rebuildOnBar(canRebuild: true, stale: false,
                                                 rebuilding: true, outcome: ""))
        XCTAssertTrue(BrandBarRules.rebuildOnBar(canRebuild: true, stale: false,
                                                 rebuilding: false, outcome: "failed"))
        XCTAssertFalse(BrandBarRules.rebuildOnBar(canRebuild: false, stale: true,
                                                  rebuilding: true, outcome: "failed"))
    }

    /// The ‹ arrow: only for a view a dashboard press opened, never over the
    /// dashboard itself.
    func testBackArrowOnlyAfterADashboardPressAndNeverOnTheDashboard() {
        XCTAssertTrue(BrandBarRules.showsBackToDashboard(cameFromDashboard: true,
                                                         dashboardShown: false))
        XCTAssertFalse(BrandBarRules.showsBackToDashboard(cameFromDashboard: true,
                                                          dashboardShown: true))
        XCTAssertFalse(BrandBarRules.showsBackToDashboard(cameFromDashboard: false,
                                                          dashboardShown: false))
        XCTAssertFalse(BrandBarRules.showsBackToDashboard(cameFromDashboard: false,
                                                          dashboardShown: true))
        XCTAssertEqual(BrandBarRules.backToDashboardLabel, "Back to dashboard")
    }

    /// The board coming back by its own route ends the way back; the pane
    /// the dashboard press itself landed on, the board included, keeps it.
    func testBackArrowSurvivesItsOwnLandingButNotTheBoardComingBack() {
        XCTAssertTrue(BrandBarRules.keepsBackToDashboard(paneIsBoard: true, isLandingPane: true))
        XCTAssertTrue(BrandBarRules.keepsBackToDashboard(paneIsBoard: false, isLandingPane: true))
        XCTAssertTrue(BrandBarRules.keepsBackToDashboard(paneIsBoard: false, isLandingPane: false))
        XCTAssertFalse(BrandBarRules.keepsBackToDashboard(paneIsBoard: true, isLandingPane: false))
    }

    // MARK: the waiting tally's press

    private func waiting(_ id: String) throws -> SectionRow {
        let agent = try JSONDecoder().decode(
            Agent.self, from: Data(#"{"session_id":"\#(id)","idle_seconds":90}"#.utf8))
        return SectionRow(agent: agent, category: .waiting)
    }

    func testTheTallyOpensTheTopEntry() throws {
        let items = Inbox.items(rows: [try waiting("s1"), try waiting("s2")],
                                prompts: [], cards: [])
        XCTAssertEqual(items.count, 2)
        XCTAssertEqual(BrandBarRules.tallyTarget(items), items.first)
    }

    func testTheTallyHasNoTargetWhenNothingWaits() {
        XCTAssertNil(BrandBarRules.tallyTarget([]))
    }

    func testTheTallyHintNamesNoInbox() {
        XCTAssertFalse(BrandBarRules.tallyHint.contains("Inbox"))
    }
}
