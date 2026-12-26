import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

@MainActor
final class AgentsPageTests: XCTestCase {
    private func row(_ id: String, _ category: BobPanel.Category, project: String = "p",
                     started: Double = 1, finished: Double = 0,
                     extra: [String: Any] = [:]) throws -> SectionRow {
        var raw: [String: Any] = ["session_id": id, "nickname": id, "project": project,
                                  "started_at": started, "finished_at": finished]
        raw.merge(extra) { _, new in new }
        return SectionRow(agent: try DemoShotsTests.decode(raw, as: Agent.self),
                          category: category)
    }

    func testTheGroupsStandInOrderAndAnEmptyOneIsLeftOut() throws {
        let groups = AgentsPageRules.groups(
            live: [try row("late", .running, started: 9), try row("early", .sleeping, started: 2),
                   try row("pilot", .sleeping, extra: ["goal_pilot": true])],
            finished: [try row("old", .finished, finished: 5), try row("new", .finished, finished: 8)],
            abandoned: [], projects: [])
        XCTAssertEqual(groups.map(\.section), [.pilot, .active, .category(.finished)])
        XCTAssertEqual(groups.map { $0.rows.map(\.id) },
                       [["pilot"], ["early", "late"], ["new", "old"]])
        XCTAssertFalse(AgentsPageRules.namesProjects(groups))
    }

    func testTheSidebarsProjectsNarrowIt() throws {
        let live = [try row("a", .running, project: "one"), try row("b", .running, project: "two")]
        let all = AgentsPageRules.groups(live: live, finished: [], abandoned: [], projects: [])
        XCTAssertTrue(AgentsPageRules.namesProjects(all))
        let one = AgentsPageRules.groups(live: live, finished: [], abandoned: [], projects: ["one"])
        XCTAssertEqual(one.flatMap { $0.rows.map(\.id) }, ["a"])
        XCTAssertTrue(AgentsPageRules.groups(live: live, finished: [], abandoned: [],
                                             projects: ["none"]).isEmpty)
    }

    func testRecentlyFinishedStartsOpen() {
        XCTAssertFalse(PanelSection.category(.finished).startsCollapsed)
        XCTAssertTrue(PanelSection.category(.abandoned).startsCollapsed)
    }

    func testAnAgentOpensOverThePageAndClosingReturnsToIt() {
        XCTAssertEqual(RailLayout.pane(for: WindowSpot(.sessions)), .agents)
        XCTAssertEqual(RailLayout.pane(for: WindowSpot(.sessions, agent: "s")), .detail("s"))
        XCTAssertEqual(PanelView.placeForAgent(from: .sessions, hosted: true), .sessions)
        XCTAssertEqual(PanelUsageRules.screen(
            dashboardOpen: false, pane: .agents, detailTab: .details,
            terminalsMission: false, terminalsGit: false), .agents)
    }

    /// The mounted window: the page draws the rows and the button, and a
    /// row's press opens that agent.
    func testTheWindowDrawsTheListWithOpenInTerminal() throws {
        _ = NSApplication.shared
        defer { DemoWindow.stopAccessibility() }
        let client = try crowdedClient()
        let project = client.snapshot.agents.running[0].project
        client.snapshot.agents.finished = [
            try row("done-one", .finished, project: project, finished: 5,
                    extra: ["can_reopen": true, "provider": "grok",
                            "name": "Reply with one word", "finish_word": "end"]).agent,
        ]
        let nav = WindowNav()
        nav.go(.sessions)
        let window = DemoWindow(size: NSSize(width: 1_440, height: 900)) {
            PanelView(client: client, board: BoardState(), nav: nav)
        }
        defer { window.close() }
        window.settle(0.5)
        if let out = ProcessInfo.processInfo.environment["DARK_ARMY_LOOK_OUT"], !out.isEmpty {
            try window.write(to: URL(fileURLWithPath: out).appendingPathComponent("agents.png"))
        }
        let labels = buttons(in: window).map(\.label)
        XCTAssertTrue(labels.contains("Open done-one in a terminal"), "\(labels)")
        XCTAssertTrue(labels.contains { $0.hasPrefix("done-one, ") }, "\(labels)")
        nav.openAgent("done-one", on: .sessions)
        window.settle(0.3)
        XCTAssertEqual(nav.spot, WindowSpot(.sessions, agent: "done-one"))
        nav.closeAgent()
        XCTAssertEqual(nav.spot, WindowSpot(.sessions))
    }
}
