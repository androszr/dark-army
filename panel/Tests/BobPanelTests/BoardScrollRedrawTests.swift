import AppKit
import Combine
import SwiftUI
import XCTest
@testable import BobPanel

/// Scrolling the board must not redraw the board.
///
/// Reported 26 Sep 2026: scrolling the Backlog stuttered and froze. The rows
/// are lazy, so every scroll step tears down the tiles that left the view,
/// and each tile's assistant switcher reports "let go of the keyboard" from
/// its `onDisappear`. `BoardState.noteSwitcherFocus` wrote that answer —
/// `nil`, already held — into a `@Published` slot, and a `@Published` write
/// publishes whether or not the value moved. Every tile, every row and the
/// whole panel observe `BoardState`, so each tile scrolled out of view
/// re-ran the board, every tile on screen and the panel's inbox arithmetic:
/// measured against the live board (178 cards), 42 republishes and 380 tile
/// redraws in a 6,000pt scroll, against 44 tiles actually brought into view.
@MainActor
final class BoardScrollRedrawTests: XCTestCase {
    override func setUp() async throws {
        try PanelTestTier.skipIfFast()
    }


    // MARK: - The rule

    /// Releasing a slot nobody holds, or a slot another card holds, is not
    /// news: nothing is published. A real claim and a real release still are.
    func testOnlyAChangedSwitcherHolderPublishes() {
        let state = BoardState()
        var publishes = 0
        let sink = state.objectWillChange.sink { publishes += 1 }
        defer { sink.cancel() }

        state.noteSwitcherFocus(card: "a", focused: false)
        XCTAssertEqual(publishes, 0, "a release of an empty slot must not publish")

        state.noteSwitcherFocus(card: "a", focused: true)
        XCTAssertEqual(publishes, 1)
        XCTAssertEqual(state.switcherFocused, "a")

        state.noteSwitcherFocus(card: "a", focused: true)
        XCTAssertEqual(publishes, 1, "a repeated claim by the holder is not news")

        state.noteSwitcherFocus(card: "b", focused: false)
        XCTAssertEqual(publishes, 1, "another tile leaving must not publish")
        XCTAssertEqual(state.switcherFocused, "a")

        state.noteSwitcherFocus(card: "a", focused: false)
        XCTAssertEqual(publishes, 2)
        XCTAssertNil(state.switcherFocused)
    }

    // MARK: - The board, hosted and scrolled

    /// A long Backlog whose every tile carries the live assistant switcher
    /// (tools offered, no session bound), hosted the way the panel hosts it.
    private func hostedBoard() -> (DaemonClient, BoardState, NSWindow, NSHostingView<PanelView>) {
        _ = NSApplication.shared
        let client = DaemonClient()
        var board = Board()
        board.available = true
        board.dispatchEnabled = true
        board.tools = ["claude", "codex"]
        board.counts = ["backlog": 120]
        board.cards = (0..<120).map { i in
            var card = BoardCard()
            card.id = String(format: "%032x", i + 1)
            card.title = "Backlog card \(i)"
            card.summary = String(repeating: "What this card is for, in a sentence or two. ",
                                  count: 3)
            card.column = "backlog"
            card.project = "alpha"
            card.tool = "claude"
            card.position = Double(i)
            return card
        }
        // Through `apply`, the stream's own route, so the board is also the
        // carried section a later slim frame fills from.
        var seed = Snapshot()
        seed.board = board
        client.apply(seed, normalized: "seed", via: "test")
        let state = BoardState()
        state.projectFilter = []
        state.query = ""
        state.rowFlips = []
        // Tiles, the lazy grid these tests are about: the board draws lines
        // by default (`BoardRowDensity`). Set where
        // Settings sets it, on the context the panel carries to the board.
        client.context.settings.boardCompact = false
        // Opened past the tile cap, so the row's 120 tiles are past
        // `RowCardStack.eagerTileLimit` and draw in the lazy grid: an eager
        // row builds every tile once and a scroll brings none in.
        state.expandedRows = [.backlog]
        let host = NSHostingView(rootView: PanelView(client: client, keys: KeyRouter(),
                                                     focus: FocusRouter(), board: state,
                                                     nav: boardNav()))
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1400, height: 800),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.orderFront(nil)
        return (client, state, window, host)
    }

    /// Wait until the board is drawn (its scroller has the length of 120
    /// cards) and has held still.
    private func ready(_ host: NSView) {
        XCTAssertTrue(PumpWait.until {
            host.layoutSubtreeIfNeeded()
            let h = self.boardScroller(in: host)?.documentView?.frame.height ?? 0
            return h > 2000
        }, "the hosted board never drew its cards")
        settle(host, "the hosted board never held still", hold: 0.05) {
            [Int(self.boardScroller(in: host)?.documentView?.frame.height ?? 0)]
        }
    }

    /// Wait until `probe` has held still: the negative checks' "nothing more
    /// is coming". A change this follows waits for its own witness first.
    private func settle(_ host: NSView, _ what: String = "the board never held still",
                        hold: TimeInterval = 0.05, probe: () -> [Int] = { [] }) {
        XCTAssertTrue(PumpWait.quiet(host: host, hold: hold, probe: probe), what)
    }

    /// The tiles' draws, as one value to hold still.
    private func draws() -> [Int] {
        #if DEBUG
        return [BoardCardView.bodyEvaluations]
        #else
        return []
        #endif
    }

    /// The board's scroll view: the tallest document in the window.
    private func boardScroller(in view: NSView) -> NSScrollView? {
        func all(_ v: NSView) -> [NSScrollView] {
            ((v as? NSScrollView).map { [$0] } ?? []) + v.subviews.flatMap(all)
        }
        return all(view).max {
            ($0.documentView?.frame.height ?? 0) < ($1.documentView?.frame.height ?? 0)
        }
    }

    /// Scrolling a long row brings tiles in and tears tiles down, and none of
    /// it may publish `BoardState` — the object every tile observes. Fails
    /// without the guard in `noteSwitcherFocus`: each tile that leaves the
    /// view publishes once.
    func testScrollingTheBoardPublishesNothingToTheTiles() throws {
        let (_, state, window, host) = hostedBoard()
        defer { window.close() }
        ready(host)
        let scroller = try XCTUnwrap(boardScroller(in: host))
        let clip = scroller.contentView
        let reach = (scroller.documentView?.frame.height ?? 0) - clip.bounds.height
        XCTAssertGreaterThan(reach, 2000, "the board must be long enough to scroll")

        var publishes = 0
        let sink = state.objectWillChange.sink { publishes += 1 }
        defer { sink.cancel() }
        #if DEBUG
        BoardCardView.bodyEvaluations = 0
        #endif
        var y: CGFloat = 0
        while y < min(reach, 4000) {
            y += 40
            clip.scroll(to: NSPoint(x: 0, y: y))
            scroller.reflectScrolledClipView(clip)
            host.layoutSubtreeIfNeeded()
            window.displayIfNeeded()
        }
        // And back up, so the first tiles are torn down and rebuilt too.
        clip.scroll(to: .zero)
        scroller.reflectScrolledClipView(clip)
        #if DEBUG
        // The scroll's witness first (tiles were brought in), then quiet.
        XCTAssertTrue(PumpWait.until { BoardCardView.bodyEvaluations > 0 },
                      "the scroll brought no tile in")
        #endif
        settle(host, "the board never held still after the scroll") { [publishes] + self.draws() }

        XCTAssertEqual(publishes, 0,
                       "a tile leaving the view must not republish the board's state")
        #if DEBUG
        // Only tiles brought into view drew — each at most once per entry.
        // With the per-disappearance republish every tile on screen redrew
        // on every step, several hundred bodies for this scroll.
        XCTAssertGreaterThan(BoardCardView.bodyEvaluations, 0, "the scroll brought tiles in")
        XCTAssertLessThan(BoardCardView.bodyEvaluations, 120,
                          "tiles redrew beyond the ones the scroll brought into view")
        #endif
    }

    /// Arming a tile's START redraws that tile. The tile observes nothing
    /// (`BoardTileFacts`), so its row has to recompute its facts and hand
    /// them in; a row that does not leaves "START" drawn, and the second
    /// press — read from the stale face — only arms again (2 Oct 2026:
    /// "START and the rest do nothing in the Backlog").
    func testArmingStartRedrawsThatTile() throws {
        let (_, state, window, host) = hostedBoard()
        defer { window.close() }
        ready(host)
        #if DEBUG
        BoardCardView.bodyEvaluations = 0
        BoardCardView.armedDrawn = []
        #endif
        state.arm(String(format: "%032x", 1))
        #if DEBUG
        XCTAssertTrue(PumpWait.until { BoardCardView.armedDrawn == [String(format: "%032x", 1)] },
                      "arming never redrew the tile")
        #endif
        settle(host) { self.draws() }
        #if DEBUG
        XCTAssertGreaterThan(BoardCardView.bodyEvaluations, 0, "arming redrew no tile")
        XCTAssertEqual(BoardCardView.armedDrawn, [String(format: "%032x", 1)],
                       "the armed tile must draw its armed face")
        #endif
        state.disarm()
        #if DEBUG
        XCTAssertTrue(PumpWait.until { BoardCardView.armedDrawn == [] },
                      "disarming never redrew the tile")
        #endif
        settle(host) { self.draws() }
        #if DEBUG
        XCTAssertEqual(BoardCardView.armedDrawn, [], "disarming must redraw the face")
        #endif
    }

    /// An agents-only frame mid-scroll redraws no tile: the board observes
    /// `BoardFeed`, which that frame does not reach, and no tile observes
    /// the client.
    func testAnAgentsOnlyFrameRedrawsNoTile() async throws {
        let (client, _, window, host) = hostedBoard()
        defer { window.close() }
        ready(host)
        let scroller = try XCTUnwrap(boardScroller(in: host))
        scroller.contentView.scroll(to: NSPoint(x: 0, y: 1200))
        scroller.reflectScrolledClipView(scroller.contentView)
        settle(host) { self.draws() }

        var feedPublishes = 0
        let sink = client.boardFeed.objectWillChange.sink { feedPublishes += 1 }
        defer { sink.cancel() }
        #if DEBUG
        BoardCardView.bodyEvaluations = 0
        #endif
        for tick in 1...3 {
            let frame = """
            {"generated_at": \(tick + 10),
             "agents": {"running": [{"session_id": "s\(tick)", "nickname": "n\(tick)",
                                     "current_tool": "Edit", "idle_seconds": \(tick)}],
                        "waiting": [], "sleeping": [], "finished": [], "abandoned": []}}
            """
            let prepared = await DaemonClient.prepareFrame(frame, lastApplied: "", via: "test")
            let p = try XCTUnwrap(prepared)
            client.apply(p.snapshot, normalized: p.normalized, via: "test")
            XCTAssertEqual(client.snapshot.generatedAt, Double(tick + 10), "the frame landed")
            PumpWait.turn(0.01)
        }
        settle(host, "the board never held still after the frames") { [feedPublishes] + self.draws() }
        XCTAssertEqual(feedPublishes, 0, "an agents-only frame must not reach the board")
        #if DEBUG
        XCTAssertEqual(BoardCardView.bodyEvaluations, 0,
                       "an agents-only frame redrew board tiles")
        #endif
    }

    /// A keystroke in the card window publishes the editor's own object and
    /// nothing on `BoardState` — the object every tile and row observes
    /// (14 Nov 2026: each letter re-ran the whole board).
    func testTypingInTheCardEditorPublishesNothingToTheTiles() throws {
        let (client, state, window, host) = hostedBoard()
        defer { window.close() }
        ready(host)
        state.openEditor(client.snapshot.board.cards[0], client: client)
        settle(host) { self.draws() }

        var publishes = 0
        var editorPublishes = 0
        let sink = state.objectWillChange.sink { publishes += 1 }
        let editorSink = state.editor.objectWillChange.sink { editorPublishes += 1 }
        defer { sink.cancel(); editorSink.cancel() }
        #if DEBUG
        BoardCardView.bodyEvaluations = 0
        #endif
        for _ in 0..<20 {
            state.editor.draft.title.append("x")
            PumpWait.turn(0.01)
        }
        settle(host, "the board never held still after the keystrokes") {
            [publishes, editorPublishes] + self.draws()
        }
        XCTAssertEqual(publishes, 0, "typing must not republish the board's state")
        XCTAssertEqual(editorPublishes, 20, "each keystroke must reach the card window")
        #if DEBUG
        XCTAssertEqual(BoardCardView.bodyEvaluations, 0, "typing redrew board tiles")
        #endif
    }

    /// A hover step over a tile publishes nothing on `BoardState`; only the
    /// row it lands in re-runs, so the tile under the pointer draws lit and
    /// the latch still resolves the drop to it.
    func testADragHoverStepPublishesNothingToTheBoardAndLightsTheTargetedTile() throws {
        let (client, state, window, host) = hostedBoard()
        defer { window.close() }
        ready(host)
        let id2 = client.snapshot.board.cards[1].id

        var publishes = 0
        let sink = state.objectWillChange.sink { publishes += 1 }
        defer { sink.cancel() }
        #if DEBUG
        BoardCardView.bodyEvaluations = 0
        BoardCardView.dropTargetedDrawn = []
        #endif
        state.noteHover(.card(id2), row: .backlog, hovering: true)
        #if DEBUG
        XCTAssertTrue(PumpWait.until { BoardCardView.dropTargetedDrawn == [id2] },
                      "the targeted tile never drew its lit face")
        #endif
        settle(host) { [publishes] + self.draws() }
        XCTAssertEqual(publishes, 0, "a hover step must not republish the board's state")
        #if DEBUG
        XCTAssertEqual(BoardCardView.dropTargetedDrawn, [id2],
                       "the tile under the pointer must draw its lit face")
        XCTAssertGreaterThan(BoardCardView.bodyEvaluations, 0)
        XCTAssertLessThan(BoardCardView.bodyEvaluations, 6,
                          "a hover step redrew more than the tile under the pointer")
        #endif
        state.noteHover(.card(id2), row: .backlog, hovering: false)
        #if DEBUG
        XCTAssertTrue(PumpWait.until { BoardCardView.dropTargetedDrawn == [] },
                      "leaving never unlit the tile")
        #endif
        settle(host) { [publishes] + self.draws() }
        #if DEBUG
        XCTAssertEqual(BoardCardView.dropTargetedDrawn, [], "leaving must unlight the tile")
        #endif
        XCTAssertEqual(publishes, 0)
        XCTAssertEqual(state.takeDrop(fallback: .column(.backlog)), .card(id2),
                       "the latch must survive the leave")
    }
}
