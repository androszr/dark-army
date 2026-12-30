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

    /// Forty epics of five cards on a hosted board of closed lines.
    private func hosted() -> (BoardState, NSWindow, NSHostingView<PanelView>) {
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
        state.columnFlips = []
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
        return (state, window, host)
    }

    private func length(_ host: NSView) -> Int {
        Int(boardScroller(in: host)?.documentView?.frame.height ?? 0)
    }

    private func settle(_ host: NSView) {
        XCTAssertTrue(PumpWait.until {
            host.layoutSubtreeIfNeeded()
            return self.length(host) > 200 * Int(BoardCardView.lineHeight)
        }, "the board never drew its lines")
        XCTAssertTrue(PumpWait.quiet(host: host, hold: 0.2) { [self.length(host)] })
    }

    /// A refused line says why under itself, so its tray is taller than its
    /// lines alone and the epic below moves down instead of being drawn over.
    func testARefusedLineTakesItsRoom() throws {
        try PanelTestTier.skipIfFast()
        func item(_ refusal: String) -> BoardTileItem {
            var facts = BoardTileFacts()
            facts.refusal = refusal
            return BoardTileItem(card: BoardCard(), facts: facts,
                                 chrome: BoardChrome(Board()), face: .line)
        }
        XCTAssertEqual(BoardRowDensity.trayHeight([item(""), item("")]),
                       2 * BoardCardView.lineHeight)
        XCTAssertNil(BoardRowDensity.trayHeight([item(""), item("no")]))

        let (state, window, host) = hosted()
        defer { window.close() }
        settle(host)
        let before = length(host)
        state.refuse(String(format: "%032x", 1), "the folder is busy")
        XCTAssertTrue(PumpWait.until {
            host.layoutSubtreeIfNeeded()
            return self.length(host) > before
        }, "the refusal was drawn over the line below it")
    }

    /// A question about a line far off screen has no tile to be asked at: it
    /// is asked at the board's top edge, never left unseen holding the keys.
    func testAQuestionAboutAFarLineIsStillAsked() throws {
        try PanelTestTier.skipIfFast()
        let (state, window, host) = hosted()
        defer { window.close() }
        settle(host)
        XCTAssertTrue(window.childWindows?.isEmpty ?? true)
        state.askCard(BoardCardAsk(cardId: String(format: "%032x", 200), verb: .remove))
        XCTAssertTrue(PumpWait.until { window.childWindows?.isEmpty == false },
                      "nothing asked the question")
        XCTAssertNotNil(state.cardAsk)
        state.cardAsk = nil
    }

    /// Far trays draw no line, a scroll to the end draws them, and the
    /// board's length never moves.
    func testFarTraysDrawNoLinesAndKeepTheirRoom() throws {
        try PanelTestTier.skipIfFast()
        let (_, window, host) = hosted()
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
