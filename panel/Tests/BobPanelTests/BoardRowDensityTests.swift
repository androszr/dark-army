import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The board as one line per card, opened by a click.
///
/// 13 Nov 2026: with 48 cards in Backlog, reading the row for what is worth
/// starting meant scrolling through every card's summary. `BoardRowDensity`
/// is the whole decision — which rows draw lines under the Settings
/// choice, which face one card wears and what a press on a line does — and
/// the views re-derive none of it. The same day: every row, not only
/// Backlog; the opened card across the row's width; the choice in Settings.
@MainActor
final class BoardRowDensityTests: XCTestCase {
    override func setUp() async throws {
        try PanelTestTier.skipIfFast()
    }

    // MARK: - The rule

    /// One choice for the whole board: on, every row draws lines; off, only
    /// Queue does, which is lines always. An id the daemon does not speak draws tiles either way.
    func testEveryRowFollowsTheOneChoice() {
        XCTAssertEqual(BoardRowDensity.rows, BoardColumn.allCases.map(\.rawValue))
        for id in BoardRowDensity.rows {
            XCTAssertTrue(BoardRowDensity.compact(id, enabled: true), id)
            XCTAssertEqual(BoardRowDensity.compact(id, enabled: false),
                           id == "queue", id)
        }
        XCTAssertFalse(BoardRowDensity.compact("bogus", enabled: true))
    }

    /// A tile row draws tiles and a compact row draws lines; there is no
    /// third face.
    func testACompactRowDrawsLines() {
        XCTAssertEqual(BoardRowDensity.face(compact: false), .tile)
        XCTAssertEqual(BoardRowDensity.face(compact: true), .line)
    }

    /// Every mark the old line carried is now the card's one state, or lives
    /// somewhere named here: REVIEW is the list's "Mark as read", SENSITIVE
    /// and AUTOPILOT are read in the card window, ATTENTION is the refusal
    /// under the card.
    func testEveryOldLineMarkIsAStateOfTheCard() {
        func kind(_ column: String, facts: CardStateFacts = CardStateFacts(),
                  _ change: (inout BoardCard) -> Void) -> CardStateKind {
            var card = BoardCard()
            card.column = column
            change(&card)
            return CardStateRule.read(card, facts: facts, now: 0).kind
        }
        var waiting = CardStateFacts()
        waiting.bucket = "waiting"
        XCTAssertEqual(kind("done") { $0.manualCheckDue = true }, .check)
        XCTAssertEqual(kind("in_progress", facts: waiting) { _ in }, .needsAnswer)
        XCTAssertEqual(kind("in_progress") { $0.sessionId = "s"; $0.beingWorked = false },
                       .stopped)
        XCTAssertEqual(kind("backlog") { $0.dispatchError = "no" }, .notStarted)
        XCTAssertEqual(kind("backlog") { $0.linkState = "dispatching" }, .starting)
        XCTAssertEqual(kind("prep") { $0.refineState = "live" }, .planning)
        var unplanned = BoardCard()
        unplanned.column = "prep"
        unplanned.refineState = "ended"
        XCTAssertEqual(CardStateRule.read(unplanned, facts: CardStateFacts(), now: 0)
            .headline, "Planning ended without a plan")
        XCTAssertEqual(kind("in_progress") { $0.beingWorked = true }, .building)
        XCTAssertEqual(kind("backlog") { $0.queueState = "queued" }, .inLine)
        XCTAssertEqual(kind("backlog") {
            var dependency = CardDependency()
            dependency.met = false
            $0.dependencies = [dependency]
        }, .waitsForCard)
    }

    // MARK: - The state

    /// A fresh board draws cards, and the choice turns every part to lines
    /// together.
    func testAFreshBoardIsCardsAndTheChoiceTurnsEveryPart() {
        let state = BoardState()
        XCTAssertFalse(state.compactCards)
        state.compactCards = true
        for column in BoardColumn.allCases {
            XCTAssertTrue(state.rowCompact(column), column.rawValue)
        }
        state.compactCards = false
        for column in BoardColumn.allCases {
            XCTAssertEqual(state.rowCompact(column), column == .queue,
                           column.rawValue)
        }
    }

    /// The choice arrives on the context push under `board_compact`; an
    /// absent key is cards, the default.
    func testTheChoiceDecodesFromTheContextAndDefaultsOff() {
        let base = DaemonClient.Settings()
        XCTAssertFalse(base.boardCompact)
        XCTAssertFalse(DaemonClient.Settings([:], base: base).boardCompact)
        let on = DaemonClient.Settings(["board_compact": true], base: base)
        XCTAssertTrue(on.boardCompact)
        // A push that leaves the key out keeps what is held.
        XCTAssertTrue(DaemonClient.Settings([:], base: on).boardCompact)
        // Epics are shown until the person says otherwise.
        XCTAssertTrue(DaemonClient.Settings([:], base: base).boardShowEpics)
        let hidden = DaemonClient.Settings(["board_show_epics": false], base: base)
        XCTAssertFalse(hidden.boardShowEpics)
        XCTAssertFalse(DaemonClient.Settings([:], base: hidden).boardShowEpics)
        // Score, the usual way round, until the person says otherwise.
        XCTAssertEqual(base.boardSort, "score")
        XCTAssertFalse(base.boardSortTurned)
        let sorted = DaemonClient.Settings(
            ["board_sort": "name", "board_sort_turned": true], base: base)
        let kept = DaemonClient.Settings([:], base: sorted)
        XCTAssertEqual(kept.boardSort, "name")
        XCTAssertTrue(kept.boardSortTurned)
    }

    // MARK: - The board, hosted

    /// A window tall enough that every row is laid out: the board's outer
    /// stack is lazy and estimates the rows below the fold.
    private func hostedBoard(cards count: Int, columns: [String] = ["backlog"])
        -> (DaemonClient, BoardState, NSWindow, NSHostingView<PanelView>) {
        _ = NSApplication.shared
        let client = DaemonClient()
        var board = Board()
        board.available = true
        board.dispatchEnabled = true
        board.tools = ["claude", "codex"]
        board.counts = Dictionary(columns.map { ($0, count / columns.count) },
                                  uniquingKeysWith: { a, _ in a })
        board.cards = (0..<count).map { i in
            var card = BoardCard()
            card.id = String(format: "%032x", i + 1)
            card.title = "Backlog card \(i)"
            card.summary = String(repeating: "What this card is for, in a sentence or two. ",
                                  count: 3)
            card.column = columns[i % columns.count]
            card.project = "alpha"
            card.tool = "claude"
            card.priority = String(90 - i)
            card.position = Double(i)
            return card
        }
        var seed = Snapshot()
        seed.board = board
        client.apply(seed, normalized: "seed", via: "test")
        client.context.settings.boardCompact = true
        let state = BoardState()
        state.projectFilter = []
        state.query = ""
        // Every row unfolded, Done included (folded by default).
        state.columnFlips = BoardRowFold.decode(
            columns.filter { BoardRowFold.folded($0, flipped: []) })
        let host = NSHostingView(rootView: PanelView(client: client, keys: KeyRouter(),
                                                     focus: FocusRouter(), board: state,
                                                     nav: boardNav()))
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1400, height: 5000),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.orderFront(nil)
        return (client, state, window, host)
    }

    /// Wait until the board is taller than `above` — the state the check is
    /// about, so a still board at the old layout is not mistaken for the
    /// new one — then until its height holds still.
    private func settle(_ host: NSView, above: CGFloat = 0,
                        _ what: String = "the board never reached its layout") {
        XCTAssertTrue(PumpWait.until {
            host.layoutSubtreeIfNeeded()
            return self.boardHeight(in: host) > above
        }, what)
        XCTAssertTrue(PumpWait.quiet(host: host, hold: 0.05) { Int(self.boardHeight(in: host)) },
                      "the board never held still")
    }

    /// Wait until the card's button is drawn or gone, then for the board to
    /// hold still.
    private func settle(_ host: NSView, button id: String, drawn: Bool) {
        #if DEBUG
        XCTAssertTrue(PumpWait.until { BoardCardView.verbDrawn.contains(id) == drawn },
                      "the line never redrew")
        #endif
        XCTAssertTrue(PumpWait.quiet(host: host) { Int(self.boardHeight(in: host)) },
                      "the board never held still")
    }

    private func boardHeight(in view: NSView) -> CGFloat {
        func all(_ v: NSView) -> [NSScrollView] {
            ((v as? NSScrollView).map { [$0] } ?? []) + v.subviews.flatMap(all)
        }
        // The board's side of the window only: the Chief column on the right
        // has a scroll of its own, as tall as the window.
        return all(view)
            .filter { $0.convert($0.bounds, to: view).minX < view.bounds.width / 2 }
            .map { $0.documentView?.frame.height ?? 0 }.max() ?? 0
    }

    /// Lines take less height than tiles, on the hosted board, with the
    /// Settings choice arriving the way it does: on the client's context.
    func testLinesTakeLessHeightThanTiles() {
        let (client, state, window, host) = hostedBoard(cards: 24)
        defer { window.close() }
        settle(host, above: 24 * BoardCardView.lineHeight - 1)
        let lines = boardHeight(in: host)
        client.context.settings.boardCompact = false
        settle(host, above: lines)
        XCTAssertFalse(state.compactCards, "the choice must reach the board")
        XCTAssertGreaterThan(lines, 24 * BoardCardView.lineHeight - 1)
        XCTAssertLessThan(lines, boardHeight(in: host))
    }

    /// Every part draws lines, in one list. Done folds what is finished,
    /// so its cards are not counted here.
    func testEveryPartDrawsLines() {
        let (_, _, window, host) = hostedBoard(
            cards: 36, columns: ["prep", "backlog", "in_progress"])
        defer { window.close() }
        settle(host, above: 36 * BoardCardView.lineHeight - 1)
        XCTAssertGreaterThan(boardHeight(in: host), 36 * BoardCardView.lineHeight - 1)
    }

    /// A press on a line redraws that line: it observes nothing, so the row
    /// has to hand it fresh facts.
    func testAPressRedrawsThatLine() {
        let (_, state, window, host) = hostedBoard(cards: 24)
        defer { window.close() }
        settle(host, above: 24 * BoardCardView.lineHeight - 1)
        let id = String(format: "%032x", 1)
        settle(host, button: id, drawn: true)
        state.starting.insert(id)
        settle(host, button: id, drawn: false)
        state.starting.remove(id)
        settle(host, button: id, drawn: true)
    }

    /// A compact row draws every card: 120 lines are all laid out, where
    /// 120 tiles are held back at `BoardVisible.rowTileCap`.
    func testACompactRowIsNotHeldBackAtTheTileCap() {
        let (_, _, window, host) = hostedBoard(cards: 120)
        defer { window.close() }
        settle(host, above: 120 * BoardCardView.lineHeight - 1)
        XCTAssertGreaterThan(boardHeight(in: host),
                             120 * BoardCardView.lineHeight - 1)
    }
}
