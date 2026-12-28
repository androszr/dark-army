import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// An agent opened on the Board stands beside it where both fit.
@MainActor
final class BoardBesideTests: XCTestCase {
    func testBothKeepTheirFloorsAndShareTheWholeWidth() {
        let bounds = CGRect(x: 0, y: 0, width: 1_000, height: 600)
        for dragged: CGFloat in [0, 480, 520, 5_000] {
            let parts = BoardBeside.frames(in: bounds, dragged: dragged)
            XCTAssertGreaterThanOrEqual(parts.board.width, WindowLayout.boardBeside)
            XCTAssertGreaterThanOrEqual(parts.agent.width, WindowLayout.agentBeside)
            XCTAssertEqual(parts.board.maxX, parts.divider.minX)
            XCTAssertEqual(parts.divider.maxX, parts.agent.minX)
            XCTAssertEqual(parts.agent.maxX, bounds.maxX)
        }
    }

    /// The whole frame: beside, the Board and the divider are there; too
    /// narrow, the agent covers the Board and there is no divider.
    func testTheAgentStandsBesideTheBoardOrOverIt() throws {
        _ = NSApplication.shared
        defer { DemoWindow.stopAccessibility() }
        let snapshot = try madeUpSnapshot()
        // Every one of them: an agent of any project opens, not only one of
        // the project the key walk is on.
        for agent in snapshot.agents.running {
            for (width, beside) in [(CGFloat(1_600), true), (CGFloat(1_100), false)] {
                let client = DaemonClient()
                client.snapshot = snapshot
                client.visible = true
                client.connected = true
                let nav = boardNav()
                let keys = KeyRouter()
                nav.openAgent(agent.id)
                let window = DemoWindow(size: NSSize(width: width, height: 900)) {
                    PanelView(client: client, keys: keys, board: BoardState(), nav: nav)
                }
                defer { window.close() }
                window.settle(0.6)
                let divider = window.elements().first { DemoWindow.label($0) == "Agent width" }
                XCTAssertEqual(divider != nil, beside, "\(agent.id) at \(width)")
                if let screen: NSRect = divider?.accessibilityFrame?() {
                    let x = window.window.convertFromScreen(screen).midX
                    XCTAssertGreaterThan(x, WindowLayout.sidebar + WindowLayout.inset
                                            + WindowLayout.boardBeside, "\(width)")
                    XCTAssertLessThanOrEqual(x, width - WindowLayout.agentBeside + 1, "\(width)")
                }
                // Back to the Board: Escape, or its row in the sidebar.
                keys.send(.deselect)
                PumpWait.until(timeout: 3) { nav.spot.agent == nil }
                XCTAssertEqual(nav.spot, WindowSpot(.board), "Escape, \(agent.id) at \(width)")
                nav.openAgent(agent.id)
                window.settle(0.2)
                XCTAssertTrue(buttons(in: window).contains { $0.label.hasPrefix("Board") })
                XCTAssertTrue(window.press { $0.hasPrefix("Board") }, "\(width)")
                PumpWait.until(timeout: 3) { nav.spot.agent == nil }
                XCTAssertEqual(nav.spot, WindowSpot(.board), "\(agent.id) at \(width)")
            }
        }
    }
}
