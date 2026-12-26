import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// A tray of closed lines exists only near the viewport, and takes exactly
/// the same room either way (`NearbyLines`, 26 Dec 2026).
@MainActor
final class BoardNearbyLinesTests: XCTestCase {
    func testATrayIsDrawnWithinAScreenOfTheViewport() {
        func near(_ top: CGFloat, _ bottom: CGFloat) -> Bool {
            BoardVisible.near(top: top, bottom: bottom, seenTop: 1000, seenBottom: 1800)
        }
        XCTAssertTrue(near(1200, 1300), "on screen")
        XCTAssertTrue(near(0, 5000), "around the screen")
        XCTAssertTrue(near(2500, 2600), "the screenful below")
        XCTAssertTrue(near(100, 300), "the screenful above")
        XCTAssertFalse(near(2700, 2800))
        XCTAssertFalse(near(0, 100))
    }

    private func boardScroller(in view: NSView) -> NSScrollView? {
        func all(_ v: NSView) -> [NSScrollView] {
            ((v as? NSScrollView).map { [$0] } ?? []) + v.subviews.flatMap(all)
        }
        return all(view).max {
            ($0.documentView?.frame.height ?? 0) < ($1.documentView?.frame.height ?? 0)
        }
    }

    /// Forty epics of five cards: far trays draw no line, a scroll to the end
    /// draws them, and the board's length never moves.
    func testFarTraysDrawNoLinesAndKeepTheirRoom() throws {
        try PanelTestTier.skipIfFast()
        _ = NSApplication.shared
        let client = DaemonClient()
        var board = Board()
        board.available = true
        board.epics = (0..<40).map { i in
            var epic = BoardEpic()
            epic.id = "e\(i)"
            epic.title = "Epic \(i)"
            epic.project = "alpha"
            return epic
        }
        board.cards = (0..<200).map { i in
            var card = BoardCard()
            card.id = String(format: "%032x", i + 1)
            card.title = "Backlog card \(i)"
            card.column = "backlog"
            card.project = "alpha"
            card.epicId = "e\(i / 5)"
            card.position = Double(i)
            return card
        }
        board.counts = ["backlog": 200]
        var seed = Snapshot()
        seed.board = board
        client.apply(seed, normalized: "seed", via: "test")
        client.context.settings.boardCompact = true
        let state = BoardState()
        state.projectFilter = []
        state.query = ""
        state.rowFlips = []
        state.epicFolds = []
        #if DEBUG
        BoardCardView.bodyEvaluations = 0
        #endif
        let host = NSHostingView(rootView: PanelView(client: client, keys: KeyRouter(),
                                                     focus: FocusRouter(), board: state,
                                                     nav: boardNav()))
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1400, height: 800),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.orderFront(nil)
        defer { window.close() }
        func length() -> Int { Int(boardScroller(in: host)?.documentView?.frame.height ?? 0) }
        #if DEBUG
        XCTAssertTrue(PumpWait.until {
            host.layoutSubtreeIfNeeded()
            return length() > 200 * Int(BoardCardView.lineHeight) && BoardCardView.bodyEvaluations > 0
        }, "the board never drew its lines")
        XCTAssertTrue(PumpWait.quiet(host: host, hold: 0.2) {
            [length(), BoardCardView.bodyEvaluations]
        })
        let before = length()
        XCTAssertLessThan(BoardCardView.bodyEvaluations, 150, "a far tray drew its lines")
        let scroller = try XCTUnwrap(boardScroller(in: host))
        let clip = scroller.contentView
        BoardCardView.bodyEvaluations = 0
        clip.scroll(to: NSPoint(x: 0, y: CGFloat(before) - clip.bounds.height))
        scroller.reflectScrolledClipView(clip)
        XCTAssertTrue(PumpWait.until {
            host.layoutSubtreeIfNeeded()
            return BoardCardView.bodyEvaluations > 0
        }, "the last trays never drew their lines")
        XCTAssertTrue(PumpWait.quiet(host: host, hold: 0.2) { [length()] })
        XCTAssertEqual(length(), before, "the board's length moved under the reader")
        #endif
    }
}
