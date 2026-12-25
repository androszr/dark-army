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

    /// The whole frame: beside, the agent's way back stands to the right of
    /// the Board's share and the divider is there; too narrow, the agent
    /// starts where the content starts and there is no divider.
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
                nav.openAgent(agent.id)
                let window = DemoWindow(size: NSSize(width: width, height: 900)) {
                    PanelView(client: client, board: BoardState(), nav: nav)
                }
                defer { window.close() }
                window.settle(0.6)
                let back = try XCTUnwrap(
                    buttons(in: window).first { $0.label == "Back to the board" },
                    "\(agent.id) at \(width)")
                let content = WindowLayout.sidebar + WindowLayout.inset
                if beside {
                    XCTAssertGreaterThan(back.frame.minX,
                                         content + WindowLayout.boardBeside, "\(width)")
                } else {
                    XCTAssertLessThan(back.frame.minX, content + 100, "\(width)")
                }
                XCTAssertEqual(window.labels().contains("Agent width"), beside, "\(width)")
            }
        }
    }
}
