import AppKit
import XCTest
@testable import BobPanel

/// The real window with the Dashboard open: the Map draws the agents of the
/// projects chosen on the rail, and all of them when none is.
@MainActor
final class MapFollowsRailTests: XCTestCase {
    override func setUpWithError() throws {
        try PanelTestTier.skipIfFast()
    }

    func testTheMapDrawsTheProjectsChosenOnTheRail() throws {
        DemoWindow.startAccessibility()
        defer { DemoWindow.stopAccessibility() }
        let client = DaemonClient()
        client.visible = true
        client.connected = true
        client.snapshot.generatedAt = 1
        defer { client.stop() }
        func agent(_ name: String, _ project: String, _ started: Double,
                   pilot: Bool = false) throws -> Agent {
            try DemoShotsTests.decode(
                ["session_id": name.lowercased(), "nickname": name, "project": project,
                 "started_at": started, "goal_pilot": pilot] as [String: Any], as: Agent.self)
        }
        client.snapshot.fleetActivity = FleetActivitySection(
            available: true, stations: [FleetStation(id: "you", label: "you"),
                                        FleetStation(id: "tools", label: "tools"),
                                        FleetStation(id: "files", label: "files")])
        client.snapshot.agents.running = [
            try agent("Vex", "bob-2", 1), try agent("Cipher", "dark-army", 2),
            try agent("Mira", "magpie", 3), try agent("Tyrell", "dark-army", 4, pilot: true),
        ]
        let board = BoardState()
        board.projectFilter = []
        let nav = WindowNav()
        nav.go(.dashboard)
        let window = DemoWindow(size: NSSize(width: 1_500, height: 1_000)) {
            PanelView(client: client, board: board, nav: nav)
        }
        defer { window.close() }
        let everybody = ["Vex", "Cipher", "Mira", "Tyrell"]
        func expect(_ who: [String], _ state: String, line: UInt = #line) {
            var drawn: [String] = []
            PumpWait.until(timeout: 10) {
                let labels = window.labels()
                drawn = everybody.filter { labels.contains("\($0), working") }
                return drawn == who
            }
            XCTAssertEqual(drawn, who, state, line: line)
        }
        expect(everybody, "all, from a fresh window")
        board.projectFilter = ["dark-army"]
        expect(["Cipher", "Tyrell"], "one, its goal pilot too")
        board.projectFilter = []
        expect(everybody, "all again")
        board.projectFilter = ["bob-2", "magpie"]
        expect(["Vex", "Mira"], "several")
    }
}
