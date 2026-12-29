import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// `BoardTileFacts` is each tile's slice of `BoardState`: a press about one
/// card must change that card's facts and leave every other card's equal,
/// which is what lets `.equatable()` skip redrawing the rest of the board.
@MainActor
final class BoardTileFactsTests: XCTestCase {
    private func card(_ id: String, _ column: BoardColumn = .prep) -> BoardCard {
        var card = BoardCard()
        card.id = id
        card.column = column.rawValue
        card.project = "alpha"
        card.title = "Card \(id)"
        return card
    }

    private func openState() -> BoardState {
        let state = BoardState()
        state.projectFilter = []
        state.query = ""
        return state
    }

    func testAPressAboutOneCardLeavesTheOthersEqual() {
        let state = openState()
        let chrome = BoardChrome(Board())
        let a = card("a"), b = card("b")
        let before = BoardTileFacts(card: b, state: state, chrome: chrome)
        state.askCard(BoardCardAsk(cardId: "a", verb: .remove))
        state.starting.insert("a")
        state.refusals["a"] = "no"
        state.drag.dropTarget = .card("a")
        XCTAssertEqual(BoardTileFacts(card: b, state: state, chrome: chrome), before)
        let facts = BoardTileFacts(card: a, state: state, chrome: chrome)
        XCTAssertEqual(facts.ask?.verb, .remove)
        XCTAssertTrue(facts.starting)
        XCTAssertTrue(facts.dropTargeted)
        XCTAssertEqual(facts.refusal, "no")
        XCTAssertNil(BoardTileFacts(card: a, state: state, chrome: chrome,
                                    askAtEdge: true).ask)
    }

    private func rows(_ id: String, idle: Double, bucket: String = "waiting") throws -> FleetRow {
        let json = """
        {"session_id": "\(id)", "idle_seconds": \(idle), "can_jump": true}
        """
        return FleetRow(agent: try JSONDecoder().decode(Agent.self, from: Data(json.utf8)),
                        bucket: bucket)
    }

    /// A held row keeps the idle figure it came with, so the wait is counted
    /// from when the rows were composed and grows with the clock, not frames.
    func testAWaitIsCountedFromWhenItBegan() throws {
        var a = card("a", .inProgress)
        a.sessionId = "s"
        let row = try rows("s", idle: 60)
        let facts = BoardTileFacts(card: a, state: openState(), chrome: BoardChrome(Board()),
                                   row: { _ in row }, now: 10_000, rowsAt: 1_000)
        XCTAssertEqual(facts.waitingSince, 940)
        XCTAssertEqual(facts.detail(a, at: Date(timeIntervalSince1970: 940 + 600)),
                       "Waiting 10 minutes. The work is paused.")
        XCTAssertEqual(facts.detail(a, at: Date(timeIntervalSince1970: 940 + 1200)),
                       "Waiting 20 minutes. The work is paused.")
    }

    /// The jump mark is drawn only where the press goes somewhere: a reviewer
    /// is reached from Done alone.
    func testTheJumpMarkFollowsWhereThePressGoes() throws {
        let row = try rows("r", idle: 0, bucket: "running")
        func jumps(_ column: BoardColumn) -> Bool {
            var one = card("a", column)
            one.reviewSessionId = "r"
            return BoardTileFacts(card: one, state: openState(), chrome: BoardChrome(Board()),
                                  row: { $0 == "r" ? row : nil }).canJump
        }
        XCTAssertTrue(jumps(.done))
        XCTAssertFalse(jumps(.backlog))
    }

    /// The newest question replaces the one before it, and it is answered once.
    func testOneQuestionAtATime() {
        let state = openState()
        let chrome = BoardChrome(Board())
        let a = card("a", .done), b = card("b", .done)
        state.askCard(BoardCardAsk(cardId: "a", verb: .merge))
        let first = state.cardAsk
        state.askCard(BoardCardAsk(cardId: "b", verb: .remove))
        XCTAssertNil(BoardTileFacts(card: a, state: state, chrome: chrome).ask)
        XCTAssertEqual(BoardTileFacts(card: b, state: state, chrome: chrome).ask?.verb,
                       .remove)
        guard let second = state.cardAsk, let first else { return XCTFail("no question") }
        XCTAssertTrue(state.answer(second))
        XCTAssertFalse(state.answer(second))
        XCTAssertFalse(state.answer(first))
    }

    /// A card waiting for its review says its place, before its group's name,
    /// so a narrow line still shows it; and every form draws the score.
    func testAFinishedLineShowsItsReviewPlaceAndItsScore() throws {
        _ = NSApplication.shared
        func finished(place: Int, score: String = "") -> BoardCard {
            BoardTileTests.card("t", "done") {
                $0.title = String(repeating: "Mend the sample fence ", count: 6)
                $0.worktreeBranch = "card/a"
                $0.priority = score
                $0.reviewMergeRunning = true
                $0.reviewMergePlace = place
                $0.reviewMergePhase = place > 0 ? "waiting" : "reviewing"
                $0.reviewRunning = place == 0
            }
        }
        func view(_ card: BoardCard, face: BoardRowDensity.Face = .line) -> BoardCardView {
            let chrome = BoardTileTests.chrome()
            var facts = BoardTileFacts(card: card, state: openState(), chrome: chrome)
            facts.epicName = "Papercut badges, mirroring, and face"
            return BoardCardView(client: DaemonClient(), state: BoardState(), facts: facts,
                                 card: card, chrome: chrome, face: face)
        }
        func drawn(_ view: BoardCardView, width: CGFloat) throws -> Data {
            let host = NSHostingView(rootView: view.frame(width: width))
            host.frame = NSRect(x: 0, y: 0, width: width, height: 120)
            host.layoutSubtreeIfNeeded()
            let map = try XCTUnwrap(host.bitmapImageRepForCachingDisplay(in: host.bounds))
            host.cacheDisplay(in: host.bounds, to: map)
            return try XCTUnwrap(map.representation(using: .png, properties: [:]))
        }
        let second = view(finished(place: 2, score: "97"))
        XCTAssertEqual(second.stateWords(),
                       "Second in line for review \u{00B7} Papercut badges, mirroring, and face")
        XCTAssertTrue(second.spoken.contains(", priority 97, "), second.spoken)
        XCTAssertTrue(second.spoken.contains("Second in line for review"), second.spoken)
        XCTAssertFalse(second.spoken.contains("In review"), second.spoken)
        XCTAssertFalse(view(finished(place: 2)).spoken.contains("priority"))
        XCTAssertEqual(view(finished(place: 0)).stateWords(),
                       "In review \u{00B7} Papercut badges, mirroring, and face")
        var lined = finished(place: 2)
        lined.mergeSpot = MergeSpot(state: "line", place: 2, why: "waits for the restart")
        XCTAssertEqual(view(lined).stateWords(),
                       "2nd in line \u{00B7} waits for the restart"
                       + " \u{00B7} Papercut badges, mirroring, and face")
        for width in [CGFloat(420), 700, 1000] {
            let places = try (0...4).map { try drawn(view(finished(place: $0)), width: width) }
            XCTAssertEqual(try drawn(view(finished(place: 1)), width: width), places[1])
            XCTAssertEqual(Set(places).count, 5, "\(width)")
            for face in [BoardRowDensity.Face.line, .tile] {
                let scores = try ["", "0", "97"].map {
                    try drawn(view(finished(place: 1, score: $0), face: face), width: width)
                }
                XCTAssertEqual(Set(scores).count, 3, "\(face) \(width)")
            }
        }
    }

    func testSelectModeReachesOnlyItsOwnRow() {
        let state = openState()
        let chrome = BoardChrome(Board())
        let prep = card("p"), backlog = card("b", .backlog)
        state.enterRowSelection(.prep)
        let p = BoardTileFacts(card: prep, state: state, chrome: chrome)
        XCTAssertEqual(p.selectingRow, .prep)
        XCTAssertFalse(p.ticked)
        XCTAssertNil(BoardTileFacts(card: backlog, state: state, chrome: chrome).selectingRow)
        state.rowSelection = ["p"]
        let ticked = BoardTileFacts(card: prep, state: state, chrome: chrome)
        XCTAssertTrue(ticked.ticked)
        XCTAssertTrue(ticked.tickAdmitted, "a ticked card may always be unticked")
        XCTAssertNotEqual(ticked, p)
    }
}
