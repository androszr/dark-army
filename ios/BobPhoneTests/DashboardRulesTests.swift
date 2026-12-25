import UIKit
import XCTest
@testable import BobPhone

/// The phone dashboard's words and figures (`DashboardRules`), and the tab
/// it took over from Needs you.
final class DashboardRulesTests: XCTestCase {
    func testTheDashboardIsTheFirstTabAndOldNamesLandOnIt() {
        XCTAssertEqual(PhoneTab.allCases.first, .dashboard)
        XCTAssertEqual(PhoneTab(stored: "needs"), .dashboard)
        XCTAssertEqual(PhoneTab(stored: "review"), .dashboard)
        XCTAssertEqual(PhoneTab(stored: "dashboard"), .dashboard)
    }

    func testAFreshLaunchOpensTheDashboard() {
        XCTAssertEqual(PhoneTab.launch, .dashboard)
    }

    /// Links name their tab, so the bar's order never decides a destination.
    @MainActor
    func testEveryLinkLandsOnTheTabItNames() throws {
        let file = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString + ".json")
        defer { try? FileManager.default.removeItem(at: file) }
        let router = PhoneRouter(storageURL: file)
        let links: [(String, PhoneTab)] = [
            ("needs", .dashboard), ("review", .dashboard), ("worktrees", .board),
            ("scouting", .menu), ("chief", .chief), ("chief?talk=1", .chief),
            ("board", .board), ("usage", .dashboard), ("fleet", .fleet),
        ]
        for (link, tab) in links {
            router.open(try XCTUnwrap(URL(string: "bobphone://" + link)))
            XCTAssertEqual(router.take(), tab, link)
        }
    }

    /// Through `PhoneRouter.open`, which keeps only the section of a moved
    /// word: the page it names has to reach the spot all the same.
    @MainActor
    func testAMovedLinkKeepsItsPageThroughTheRouter() throws {
        let file = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString + ".json")
        defer { try? FileManager.default.removeItem(at: file) }
        let router = PhoneRouter(storageURL: file)
        for (link, part) in [("maintenance", "maintenance"), ("flags", "advanced"),
                             ("accounts", ""), ("rebuild", "")] {
            router.open(try XCTUnwrap(URL(string: "bobphone://" + link)))
            let spot = router.takeLanding(for: try XCTUnwrap(router.take()))
            XCTAssertEqual(spot?.section, "yourMac", link)
            XCTAssertEqual(spot?.part, part, link)
        }
    }

    func testTheChiefAgentsIconIsABriefcaseThatExists() {
        XCTAssertEqual(ChiefAgent.tabSymbol, "briefcase")
        XCTAssertNotNil(UIImage(systemName: ChiefAgent.tabSymbol))
    }

    func testBacklogSaysHowManyOfItsCardsAreQueued() {
        let note = { (queued: Int) in
            DashboardRules.stages(counts: ["backlog": 9], working: 0, queued: queued)
                .first { $0.column == "backlog" }?.note
        }
        XCTAssertEqual(note(8), "planned, 8 of them queued")
        XCTAssertEqual(note(0), "planned, ready to START")
    }

    func testThePipelineSaysWhyInProgressIsEmpty() {
        let idle = DashboardRules.stages(counts: ["backlog": 2], working: 0)
        let inProgress = idle.first { $0.column == "in_progress" }
        XCTAssertEqual(inProgress?.warn, true)
        XCTAssertEqual(inProgress?.note, "idle while Backlog waits")
        let offBoard = DashboardRules.stages(counts: ["ready": 2], working: 1)
        XCTAssertEqual(offBoard.first { $0.column == "backlog" }?.count, 2)
        XCTAssertEqual(offBoard.first { $0.column == "in_progress" }?.note,
                       "1 session off the board")
        let done = DashboardRules.stages(counts: ["done": 3], working: 0, deploy: 1)
        XCTAssertEqual(done.first { $0.column == "done" }?.warn, true)
        XCTAssertEqual(done.map(\.column), ["prep", "backlog", "in_progress", "done", "deploy"])
        XCTAssertEqual(done.last?.count, 1)
    }

    func testLeadAgentsRowsAreNamed() {
        XCTAssertEqual(DashboardRules.missionLine(title: "[Lead]: Fix the bar", running: false),
                       "Fix the bar")
        XCTAssertEqual(DashboardRules.missionLine(title: "Lead Agents", running: true),
                       "working on a request")
        XCTAssertEqual(DashboardRules.missionTab(sessionId: "m", mainSessionId: "m",
                                                 mainName: "", tabs: []), "main")
    }
}
