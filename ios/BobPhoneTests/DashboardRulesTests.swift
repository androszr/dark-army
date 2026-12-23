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

    func testTheProjectChoiceNarrowsAndNamesWhatWaitsElsewhere() {
        XCTAssertTrue(DashboardRules.inScope("a", chosen: ""))
        XCTAssertTrue(DashboardRules.inScope("a", chosen: "a"))
        XCTAssertFalse(DashboardRules.inScope("b", chosen: "a"))
        XCTAssertNil(DashboardRules.elsewhere(total: 2, shown: 2))
        XCTAssertEqual(DashboardRules.elsewhere(total: 3, shown: 2),
                       "1 more waiting in another project")
        XCTAssertEqual(DashboardRules.elsewhere(total: 5, shown: 2),
                       "3 more waiting in other projects")
    }

    private func owner(_ session: String) -> VitalsOwner {
        VitalsOwner(sessionId: session, cpuPct: nil, ramMb: 0)
    }

    func testResourcesKeepOnlyTheChosenProjectsSessions() {
        let owners = [owner("a1"), owner(""),
                      owner("mc"), owner("b1"),
                      owner("gone")]
        let projects = ["a1": "trains", "mc": "trains", "b1": "dark-army"]
        XCTAssertEqual(DashboardRules.scopedOwners(owners, chosen: "", projects: projects,
                                                   missions: ["mc"]), owners)
        XCTAssertEqual(DashboardRules.scopedOwners(owners, chosen: "trains", projects: projects,
                                                   missions: ["mc"]).map(\.sessionId), ["a1"])
    }

    func testListsAreCutAndCountWhatIsLeft() {
        XCTAssertEqual(DashboardRules.shown(count: 4, cap: 6).rows, 4)
        XCTAssertEqual(DashboardRules.shown(count: 4, cap: 6).more, 0)
        XCTAssertEqual(DashboardRules.shown(count: 9, cap: 6).rows, 6)
        XCTAssertEqual(DashboardRules.shown(count: 9, cap: 6).more, 3)
    }

    func testTheHeadlineAndMissionControlWords() {
        XCTAssertEqual(DashboardRules.pulseWords(connected: false, working: 3, narrowed: false),
                       "offline — the Mac is not answering")
        XCTAssertEqual(DashboardRules.pulseWords(connected: true, working: 2, narrowed: false),
                       "live · 2 working")
        XCTAssertEqual(DashboardRules.pulseWords(connected: true, working: 0, narrowed: true),
                       "live · quiet · all projects")
        XCTAssertEqual(DashboardRules.missionLine(title: "[Lead]: Fix the bar", running: false),
                       "Fix the bar")
        XCTAssertEqual(DashboardRules.missionLine(title: "Lead Agents", running: true),
                       "working on a request")
        XCTAssertEqual(DashboardRules.missionTab(sessionId: "m", mainSessionId: "m",
                                                 mainName: "", tabs: []), "main")
        XCTAssertEqual(DashboardRules.missionCount(0), "none open")
        XCTAssertEqual(DashboardRules.workingLine(helpers: 1, idle: 2), "incl. 1 helper · 2 idle")
        XCTAssertEqual(DashboardRules.workingLine(helpers: nil, idle: 2), "2 idle")
    }

    func testWorkingLineNamesMissionControlAndHelpers() {
        XCTAssertEqual(DashboardRules.workingLine(missions: 1, helpers: 3, idle: 1),
                       "incl. 1 MC · 3 helpers · 1 idle")
        XCTAssertEqual(DashboardRules.workingLine(missions: 0, helpers: 1, idle: 2),
                       "incl. 1 helper · 2 idle")
        XCTAssertEqual(DashboardRules.workingLine(missions: 2, helpers: 0, idle: 0),
                       "incl. 2 MC · 0 idle")
        XCTAssertEqual(DashboardRules.workingLine(missions: 0, helpers: 0, idle: 1), "1 idle")
    }

    func testTheLastChangeStampIsDatedOrAbsent() {
        XCTAssertNil(DashboardRules.lastChange(generatedAt: 0, now: 10))
        let utc = TimeZone(identifier: "UTC")!
        XCTAssertEqual(DashboardRules.lastChange(generatedAt: 3600, now: 3612, timeZone: utc),
                       "last change 01:00:00 · 12s ago")
    }
}
