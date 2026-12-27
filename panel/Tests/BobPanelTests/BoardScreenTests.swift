import SwiftUI
import XCTest
@testable import BobPanel

/// The real board in an off-screen window: what waits is on screen, nothing
/// is wider than the board, and a card that is asked for is shown. The client
/// is never started. With `DARK_ARMY_LOOK_OUT` set the pictures are drawn too.
@MainActor
final class BoardScreenTests: XCTestCase {
    private final class Frames { var values: [String: CGRect] = [:] }

    private static let long = String(repeating: "A made-up title that is quite long ", count: 3)

    private func card(_ n: Int, _ column: String,
                      _ change: (inout BoardCard) -> Void = { _ in }) -> BoardCard {
        var card = BoardCard()
        card.id = String(format: "%032x", n)
        card.title = n % 3 == 0 ? Self.long : "Made-up card \(n)"
        card.project = "alpha"
        card.column = column
        card.priority = "\(max(1, 99 - n))"
        change(&card)
        return card
    }

    /// Forty in In progress with the waiting one last, and a few elsewhere.
    private func board() -> Board {
        var board = Board()
        board.available = true
        board.dispatchEnabled = true
        board.queueColumnSupported = true
        board.cards = (1...40).map { card($0, "in_progress") }
            + [card(41, "in_progress") { $0.decisionDue = true; $0.priority = "1" }]
            + (50...55).map { card($0, "done") } + (60...64).map { card($0, "backlog") }
            + (70...99).map { card($0, "prep") }
        board.counts = ["in_progress": 41, "done": 6, "backlog": 5, "prep": 30]
        return board
    }

    private func mount(_ size: NSSize, narrow: Bool = false, board shown: Board? = nil)
    -> (DemoWindow, Frames, BoardState) {
        _ = NSApplication.shared
        let client = DaemonClient()
        client.snapshot.board = shown ?? board()
        let state = BoardState()
        state.projectFilter = []
        state.query = ""
        state.columnFlips = ["done"]
        state.windowNarrow = narrow
        let frames = Frames()
        let window = DemoWindow(size: size) {
            BoardView(client: client, state: state)
                .environment(\.boardFrameReport) { key, frame in frames.values[key] = frame }
        }
        window.settle(0.5)
        return (window, frames, state)
    }

    private func id(_ n: Int) -> String { String(format: "%032x", n) }

    func testTheWaitingCardIsOnScreenWithoutScrolling() throws {
        for size in [NSSize(width: 1440, height: 900), NSSize(width: 1100, height: 700),
                     NSSize(width: 900, height: 700), NSSize(width: 618, height: 600)] {
            let (window, frames, state) = mount(size)
            defer { window.close() }
            let waiting = try XCTUnwrap(frames.values[id(41)], "\(size)")
            XCTAssertGreaterThanOrEqual(waiting.minY, 0)
            XCTAssertLessThan(waiting.maxY, 320, "\(size): the first card of its column")
            for (key, frame) in frames.values {
                XCTAssertLessThanOrEqual(frame.width, size.width, "\(key) at \(size)")
            }
            XCTAssertEqual(state.waitingCards, [id(41)])
            XCTAssertEqual(state.drawnLayout, size.width < 672 ? "stages" : "columns")
            // A long column draws its first cards alone.
            XCTAssertNil(frames.values[id(40)])
        }
    }

    func testAnAskedForCardOpensItsStripItsFoldAndItsStage() throws {
        for (size, narrow) in [(NSSize(width: 900, height: 700), false),
                               (NSSize(width: 900, height: 700), true),
                               (NSSize(width: 1440, height: 900), false)] {
            let (window, frames, state) = mount(size, narrow: narrow)
            defer { window.close() }
            if size.width > 1400 {
                state.toggleRowFold(.prep)
                window.settle(0.3)
            }
            frames.values = [:]
            state.requestReveal(id(95))
            XCTAssertTrue(PumpWait.until { frames.values[self.id(95)] != nil }, "\(size)")
            XCTAssertEqual(state.stage, .prep)
        }
    }

    func testAHeldPressKeepsTheOrderOnScreen() {
        let slot = BoardVisible.Slot()
        let state = BoardState()
        state.projectFilter = []
        state.query = ""
        var now = board()
        slot.refresh(board: now, state: state)
        let before = slot.value.cards(.inProgress).map(\.id)
        now.cards[4].decisionDue = true
        slot.refresh(board: now, state: state, hold: true)
        XCTAssertEqual(slot.value.cards(.inProgress).map(\.id), before)
        slot.refresh(board: now, state: state)
        XCTAssertEqual(Set(slot.value.cards(.inProgress).prefix(2).map(\.id)), [id(5), id(41)])
    }

    func testAKeyWalksToACardAndTheLookFollows() {
        let (window, _, state) = mount(NSSize(width: 1440, height: 900))
        defer { window.close() }
        state.keyPresses.send(.move(.down))
        XCTAssertEqual(state.pick.chosen, id(41), "the card that waits")
        state.keyPresses.send(.look)
        XCTAssertEqual(state.look, id(41))
        state.keyPresses.send(.move(.down))
        XCTAssertEqual(state.look, state.pick.chosen)
        XCTAssertNotEqual(state.look, id(41))
        window.settle(0.2)
        XCTAssertEqual(state.matchCount, 82)
        // What a search hides, no key acts on.
        state.query = "nothing says this"
        XCTAssertNil(state.chosenCard(in: board()))
    }

    /// Pictures of the board's shapes, beside the signed-off drawings.
    func testPictures() throws {
        guard let folder = ProcessInfo.processInfo.environment["DARK_ARMY_LOOK_OUT"]
        else { throw XCTSkip("set DARK_ARMY_LOOK_OUT to draw") }
        let out = URL(fileURLWithPath: folder)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        let snapshot = try madeUpSnapshot()
        let shots: [(String, NSSize, (BoardState) -> Void)] = [
            ("wide", NSSize(width: 1240, height: 820), { _ in }),
            ("strips", NSSize(width: 970, height: 760), { _ in }),
            ("narrow", NSSize(width: 660, height: 640), { _ in }),
            ("narrow-queue", NSSize(width: 660, height: 640), { $0.show(stage: .queue) }),
            ("one-button", NSSize(width: 480, height: 640), { _ in }),
            ("lines", NSSize(width: 1240, height: 820), { $0.compactCards = true }),
            ("drop", NSSize(width: 1240, height: 820), { state in
                _ = state.drag.carry(snapshot.board.cards.first { $0.column == "backlog" }?.id ?? "")
                state.noteHover(.column(.inProgress), hovering: true)
            }),
            ("search-none", NSSize(width: 1240, height: 820), { $0.query = "nothing says this" }),
            ("look", NSSize(width: 1240, height: 820), { state in
                state.keyPresses.send(.move(.down))
                state.keyPresses.send(.look)
            }),
            ("several", NSSize(width: 1240, height: 820), { state in
                let ids = snapshot.board.cards.filter { $0.column == "backlog" }.map(\.id)
                state.select(in: "backlog", holding: Set(ids))
                for id in ids.prefix(3) { state.pick.toggle(id) }
            }),
            ("everything", NSSize(width: 1240, height: 820), { state in
                state.projectFilter = Set(snapshot.board.cards.first.map { [$0.project] } ?? [])
                let done = snapshot.board.cards.filter { $0.column == "done" }
                state.mergeRun = BoardMergeRun(
                    ids: done.prefix(3).map(\.id), batch: done.prefix(3).map(\.id), sent: 3,
                    sending: false)
                state.mergedOpen = true
            }),
            ("ship", NSSize(width: 1440, height: 900), { $0.shipOpen = true }),
            ("ship-narrow", NSSize(width: 960, height: 700), { $0.shipOpen = true }),
        ]
        for (name, size, change) in shots {
            let client = DaemonClient()
            client.snapshot = snapshot
            let state = BoardState()
            state.projectFilter = []
            state.query = ""
            state.columnFlips = ["done"]
            state.needsYouCards = Set(snapshot.board.cards.filter(\.needsYou).map(\.id))
            let window = DemoWindow(size: size) { BoardView(client: client, state: state) }
            defer { window.close() }
            window.settle(0.3)
            change(state)
            window.settle(0.6)
            try window.write(to: out.appendingPathComponent("board-\(name).png"))
        }
    }
}
