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

    /// The `n`th queued card's id; place 1 stands lowest, so farthest down.
    private func queued(_ n: Int) -> String { String(format: "%032x", 1000 + n) }

    /// Twenty-four queued cards: a long title, `Next`, a mark and a card
    /// that waits among them.
    private func queue() -> [BoardCard] {
        (1...24).map { n in
            var card = BoardCard()
            card.id = queued(n)
            card.title = n == 2
                ? String(repeating: "A very long queued title ", count: 20)
                : "Queued card \(n)"
            card.column = "backlog"
            card.project = "alpha"
            card.queueState = "queued"
            card.queuePlace = n
            card.queueReady = n != 4
            card.queueWait = n == 4 ? "Waits for \"A\"" : ""
            card.decisionDue = n == 3
            return card
        }
    }

    /// Forty epics of five cards on a hosted board of closed lines, with the
    /// Queue under them.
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
        board.queueColumnSupported = true
        board.cards += queue()
        board.queueLines = [QueueLine(project: "alpha", queued: 24, queueLimit: 30,
                                      taken: 0, places: 1)]
        board.counts = ["backlog": 224]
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
        BoardQueueCell.bodyEvaluations = 0
        BoardQueueCell.drawnPlaces = [:]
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
        XCTAssertTrue(PumpWait.quiet(host: host, hold: 0.2) { [self.length(host)] })
        let refused = length(host)
        state.refuse(queued(1), "the folder is busy")
        XCTAssertTrue(PumpWait.until {
            host.layoutSubtreeIfNeeded()
            return self.length(host) > refused
        }, "a queued card's refusal took no room")
    }

    /// A question about a line far off screen has no tile to be asked at: it
    /// is asked at the board's top edge, never left unseen holding the keys.
    /// A queued line is drawn for its question however far it stands.
    func testAQuestionAboutAFarLineIsStillAsked() throws {
        try PanelTestTier.skipIfFast()
        try assertAsked(String(format: "%032x", 200))
        try assertAsked(queued(1))
        #if DEBUG
        XCTAssertNotNil(BoardQueueCell.drawnPlaces[queued(1)],
                        "the asked queued line was never drawn")
        #endif
        try assertKeysReachTheFarQueue()
    }

    /// The arrows step from the first card straight to the far Queue: its
    /// line has no place until it is drawn, and the board still goes there.
    private func assertKeysReachTheFarQueue() throws {
        let (state, window, host) = hosted()
        defer { window.close() }
        settle(host)
        let clip = try XCTUnwrap(boardScroller(in: host)).contentView
        XCTAssertEqual(clip.bounds.minY, 0)
        state.pick.choose(String(format: "%032x", 1))
        XCTAssertTrue(PumpWait.quiet(host: host, hold: 0.2) { [Int(clip.bounds.minY)] })
        state.keyPresses.send(.move(.right))
        if state.pick.chosen != queued(24) { state.keyPresses.send(.move(.left)) }
        XCTAssertEqual(state.pick.chosen, queued(24))
        XCTAssertTrue(PumpWait.until {
            host.layoutSubtreeIfNeeded()
            return clip.bounds.minY > 0
        }, "the chosen queued line was left out of sight")
    }

    private func assertAsked(_ id: String) throws {
        let (state, window, host) = hosted()
        defer { window.close() }
        settle(host)
        XCTAssertTrue(window.childWindows?.isEmpty ?? true)
        state.askCard(BoardCardAsk(cardId: id, verb: .remove))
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
        XCTAssertEqual(BoardQueueCell.bodyEvaluations, 0, "the far Queue drew its lines")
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
        // Once drawn, the Queue's lines stay: back to the top and down again.
        XCTAssertGreaterThan(BoardQueueCell.bodyEvaluations, 0,
                             "the Queue never drew its lines")
        func scroll(to y: CGFloat) {
            clip.scroll(to: NSPoint(x: 0, y: y))
            scroller.reflectScrolledClipView(clip)
            XCTAssertTrue(PumpWait.quiet(host: host, hold: 0.2) {
                [length(), BoardQueueCell.bodyEvaluations]
            })
        }
        BoardQueueCell.bodyEvaluations = 0
        scroll(to: 0)
        scroll(to: CGFloat(before) - clip.bounds.height)
        XCTAssertEqual(BoardQueueCell.bodyEvaluations, 0, "the Queue's lines were drawn anew")
        XCTAssertEqual(length(), before, "the board's length moved under the reader")
        #endif
    }
}
