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
            dashboardOpen: false, pane: .agents, detailTab: .summary,
            terminalsMission: false, terminalsGit: false), .agents)
    }

    /// One agent at work beside the finished ones each test adds.
    private func client(_ project: String) throws -> DaemonClient {
        let client = DaemonClient()
        client.visible = true
        client.connected = true
        client.snapshot.generatedAt = 1
        client.snapshot.agents.running = [try row("at-work", .running, project: project).agent]
        return client
    }

    /// The mounted window: the page draws the rows and the button, and a
    /// row's press opens that agent.
    func testTheWindowDrawsTheListWithOpenInTerminal() throws {
        DemoWindow.startAccessibility()
        defer { DemoWindow.stopAccessibility() }
        let project = "a-very-long-project-name-that-never-ends-at-all"
        let client = try client(project)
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
        window.comes { window.says("Open done-one in a terminal") }
        if let out = ProcessInfo.processInfo.environment["DARK_ARMY_LOOK_OUT"], !out.isEmpty {
            try window.write(to: URL(fileURLWithPath: out).appendingPathComponent("agents.png"))
        }
        let labels = buttons(in: window).map(\.label)
        XCTAssertTrue(labels.contains("Open done-one in a terminal"), "\(labels)")
        XCTAssertTrue(labels.contains { $0.hasPrefix("done-one, ") }, "\(labels)")
        nav.openAgent("done-one", on: .sessions)
        window.comes { !window.says("Open done-one in a terminal") }
        XCTAssertEqual(nav.spot, WindowSpot(.sessions, agent: "done-one"))
        nav.closeAgent()
        XCTAssertEqual(nav.spot, WindowSpot(.sessions))
    }

    /// Back brings the list back where it was: the row just closed is in
    /// view, and an abandoned agent can be reached again with Forward.
    func testBackKeepsThePlaceInTheListAndForwardReachesAnAbandonedOne() throws {
        DemoWindow.startAccessibility()
        defer { DemoWindow.stopAccessibility() }
        let project = "a-very-long-project-name-that-never-ends-at-all"
        let client = try client(project)
        client.snapshot.agents.finished = try (0..<30).map {
            try row("done-\($0)", .finished, project: project, finished: Double(100 - $0)).agent
        }
        client.snapshot.agents.abandoned = [try row("lost", .abandoned, project: project).agent]
        let nav = WindowNav()
        nav.go(.sessions)
        let window = DemoWindow(size: NSSize(width: 1_100, height: 700)) {
            PanelView(client: client, board: BoardState(), nav: nav)
        }
        defer { window.close() }
        func shown() -> CGRect? {
            let row = window.first {
                $0.accessibilityRole?() == .button && DemoWindow.label($0).hasPrefix("done-29, ")
            }
            guard let screen: NSRect = row?.accessibilityFrame?(), screen.height > 1
            else { return nil }
            let inside = window.window.convertFromScreen(screen)
            return CGRect(x: inside.minX, y: window.size.height - inside.maxY,
                          width: inside.width, height: inside.height)
        }
        window.comes { shown() != nil }
        XCTAssertGreaterThan(try XCTUnwrap(shown()).minY, 700, "the last row starts below the window")
        nav.openAgent("done-29")
        window.comes { shown() == nil }
        nav.back()
        window.comes { (shown()?.maxY ?? 700) < 700 }
        XCTAssertEqual(nav.spot, WindowSpot(.sessions))
        XCTAssertLessThan(try XCTUnwrap(shown()).maxY, 700, "Back shows the row just closed")

        nav.openAgent("lost")
        nav.back()
        nav.forward()
        XCTAssertEqual(nav.spot, WindowSpot(.sessions, agent: "lost"))
        nav.go(.board)
        XCTAssertNil(nav.lastAgent, "another place forgets it")
    }
}
