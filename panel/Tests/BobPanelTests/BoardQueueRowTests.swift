import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The Queue row in a real window: the next card lowest, how
/// full each project is, the drop table, and the pictures (`DARK_ARMY_QUEUE_OUT`).
final class BoardQueueRowTests: XCTestCase {
    private static let reason = "Queued — Dark Army will start it when a place frees up"
    private static let titles = [
        "Tidy the sample garden list", "Sort the pretend library shelf",
        "Rename the toy station signs", "Paint the model lighthouse",
        "Count the demo marbles", "Fold the example paper boats",
    ]

    @MainActor
    private func card(_ n: Int, project: String = "alpha", place: Int?,
                      wait: String = "") -> BoardCard {
        var card = BoardCard()
        card.id = String(format: "%@%030x", project == "alpha" ? "a1" : "b2", n)
        card.title = "\(Self.titles[n % Self.titles.count]) \(n)"
        card.project = project
        card.priority = "\(max(0, 97 - n))"
        card.column = "backlog"
        if let place {
            card.queueState = "queued"
            card.queuePlace = place
            card.queueReady = wait.isEmpty
            card.queueWait = wait
            card.queueReason = Self.reason
        }
        return card
    }

    @MainActor
    private func queue(_ count: Int, project: String = "alpha") -> [BoardCard] {
        (1...count).map { card($0, project: project, place: $0) }
    }

    @MainActor
    private func board(_ cards: [BoardCard], supported: Bool = true) -> Board {
        var board = Board()
        board.available = true
        board.queueColumnSupported = supported
        var working = card(99, place: nil)
        working.title = "A card being worked on"
        working.column = "in_progress"
        board.cards = cards + [working]
        board.counts = ["backlog": cards.count, "in_progress": 1]
        board.queueLines = Array(Set(cards.map(\.project))).sorted().map { name in
            QueueLine(project: name, queued: cards.filter { $0.project == name }.count,
                      queueLimit: 20, taken: 1, places: 1)
        }
        return board
    }

    private final class Frames { var values: [String: CGRect] = [:] }

    @MainActor
    private func mount(_ board: Board, compact: Bool = true, project: String? = nil,
                       width: CGFloat = 1000)
    -> (NSWindow, NSView, Frames, DaemonClient, BoardState) {
        _ = NSApplication.shared
        let client = DaemonClient()
        client.snapshot.board = board
        let state = BoardState()
        state.columnFlips = []
        state.compactCards = compact
        state.projectFilter = project.map { [$0] } ?? []
        let frames = Frames()
        let view = BoardView(client: client, state: state)
            .environment(\.boardFrameReport) { key, frame in frames.values[key] = frame }
        let host = NSHostingView(rootView: view)
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: width, height: 650),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.orderFront(nil)
        settle(host)
        return (window, host, frames, client, state)
    }

    @MainActor
    private func settle(_ host: NSView, turns: Int = 30) {
        var left = turns
        PumpWait.until(timeout: 10, step: 0.01) {
            host.layoutSubtreeIfNeeded()
            left -= 1
            return left <= 0
        }
    }

    private let after = "row:in_progress"

    @MainActor
    func testTheNextLineIsTheLowestOfTheQueue() throws {
        let cards = queue(3)
        let (window, _, frames, _, _) = mount(board(cards))
        defer { window.close() }
        let next = try XCTUnwrap(frames.values[cards[0].id])
        let second = try XCTUnwrap(frames.values[cards[1].id])
        let third = try XCTUnwrap(frames.values[cards[2].id])
        let heading = try XCTUnwrap(frames.values[after])
        XCTAssertGreaterThan(next.minY, second.minY)
        XCTAssertGreaterThan(second.minY, third.minY)
        XCTAssertLessThanOrEqual(next.maxY, heading.minY + 0.5)
        XCTAssertLessThan(heading.minY - next.maxY, 16, "nothing stands between them")
        let score = try XCTUnwrap(frames.values["score:\(cards[1].id)"])
        XCTAssertGreaterThan(score.width, 0)
        XCTAssertTrue(second.contains(score), "the score stands on its own card's line")
    }

    /// Three cards start under their group; forty open at the foot, where the
    /// next one stands, and a card that joins above moves nothing.
    @MainActor
    func testAShortQueueStartsAtTheTopAndALongOneOpensAtItsFoot() throws {
        let few = queue(3)
        let (short, _, near, _, _) = mount(board(few), compact: false, width: 1300)
        defer { short.close() }
        let group = try XCTUnwrap(near.values["group:alpha"])
        XCTAssertLessThan(try XCTUnwrap(near.values[few[2].id]).minY - group.maxY, 12)

        let many = queue(40)
        let (long, host, far, client, _) = mount(board(many), compact: false, width: 1300)
        defer { long.close() }
        let next = try XCTUnwrap(far.values[many[0].id])
        XCTAssertLessThanOrEqual(next.maxY, 650)
        XCTAssertGreaterThan(next.minY, 100)
        client.snapshot.board = board(queue(41))
        settle(host)
        XCTAssertEqual(try XCTUnwrap(far.values[many[0].id]).minY, next.minY, accuracy: 1)
    }

    @MainActor
    func testAGroupSaysHowFullItIsAndAHeldDropKeepsItsPlaces() {
        let figures = QueueLine(project: "alpha", queued: 3, queueLimit: 7, taken: 2, places: 4)
        XCTAssertEqual(BoardQueueRow.queuedWords(figures), "3 of 7 queued")
        XCTAssertEqual(BoardQueueRow.placeWords(figures), "2 working \u{00B7} 4 places")
        XCTAssertEqual(BoardQueueRow.groups([]), [])
        XCTAssertEqual(BoardQueueRow.groups(queue(2)).count, 1)
        let cards = Array(queue(3).reversed())
        let order = [cards[2].id, cards[0].id, cards[1].id]
        let drawn = BoardQueueRow.drawn(cards, held: .init(order: order, since: Date()))
        XCTAssertEqual(drawn.map(\.card.id), order)
        XCTAssertEqual(drawn.map(\.place), [3, 2, 1])
    }

    @MainActor
    func testTilesOnOrOffIsOneCardPerLineAndItsTitleTakesTheFreeRoom() throws {
        for compact in [true, false] {
            var cards = queue(3)
            cards[1].title = String(repeating: "Count the demo marbles again ", count: 6)
            cards[1].priority = "97"
            let (window, _, frames, _, _) = mount(board(cards), compact: compact)
            defer { window.close() }
            let drawn = try cards.map { try XCTUnwrap(frames.values[$0.id]) }
            XCTAssertEqual(Set(drawn.map { Int($0.minX) }).count, 1)
            XCTAssertEqual(Set(drawn.map { Int($0.minY) }).count, 3)
            let title = try XCTUnwrap(frames.values["title:\(cards[1].id)"])
            XCTAssertGreaterThan(title.width, drawn[1].width * 0.6)
        }
    }

    @MainActor
    func testNoQueueRowFromAMacWithoutThePlaces() {
        let cards = queue(3)
        let (window, _, frames, _, _) = mount(board(cards, supported: false))
        defer { window.close() }
        XCTAssertNil(frames.values["row:queue"])
        // It stands in its own column instead.
        XCTAssertNotNil(frames.values[cards[0].id])
        XCTAssertNotNil(frames.values["row:backlog"])
    }

    @MainActor
    func testAQueuedCardLeavesBacklogAndPrep() {
        var scout = card(2, place: 1)
        scout.column = "prep"
        scout.kind = "scout"
        let plain = card(3, place: nil)
        var out = BoardVisible()
        let state = BoardState()
        out = BoardVisible.compute(board: board([card(1, place: 2), scout, plain]),
                                   state: state)
        XCTAssertEqual(out.cards(.prep), [])
        XCTAssertEqual(out.cards(.backlog).map(\.id), [plain.id])
        XCTAssertEqual(out.cards(.queue).map(\.queuePlace), [2, 1])
        let old = BoardVisible.compute(
            board: board([card(1, place: 2), scout], supported: false), state: state)
        XCTAssertEqual(old.cards(.prep).map(\.id), [scout.id])
        XCTAssertEqual(old.cards(.queue), [])
    }

    @MainActor
    func testEachRowOfTheDropTable() {
        let next = card(1, place: 1)
        let second = card(2, place: 2)
        let waiting = card(3, place: 3, wait: "Waits for \"A\"")
        let elsewhere = card(4, project: "beta", place: 1)
        let backlog = card(5, place: nil)
        var prep = card(6, place: nil)
        prep.column = "prep"
        var running = card(7, place: nil)
        running.column = "in_progress"
        var done = card(8, place: nil)
        done.column = "done"
        func act(_ card: BoardCard, _ target: BoardCard?, _ column: BoardColumn)
        -> BoardQueueDrop.Action {
            BoardQueueDrop.action(card: card, onto: target, column: column,
                                  supported: true)
        }
        XCTAssertEqual(act(second, next, .queue), .move(onto: next.id))
        XCTAssertEqual(act(second, nil, .queue), .nothing)
        XCTAssertEqual(act(second, second, .queue), .nothing)
        XCTAssertEqual(act(second, elsewhere, .queue), .nothing)
        XCTAssertEqual(act(second, waiting, .queue), .nothing)
        XCTAssertEqual(act(waiting, next, .queue), .nothing)
        XCTAssertEqual(act(second, nil, .backlog), .unqueue)
        for column in [BoardColumn.prep, .inProgress, .done] {
            XCTAssertEqual(act(second, nil, column), .asToday)
        }
        XCTAssertEqual(act(backlog, nil, .queue), .join)
        XCTAssertEqual(act(prep, next, .queue), .join)
        XCTAssertEqual(act(running, nil, .queue), .refuse(BoardQueueDrop.refusal))
        XCTAssertEqual(act(done, nil, .queue), .refuse(BoardQueueDrop.refusal))
        XCTAssertEqual(act(backlog, nil, .done), .asToday)
        XCTAssertEqual(
            BoardQueueDrop.action(card: second, onto: nil, column: .backlog,
                                  supported: false), .asToday)
    }

    @MainActor
    func testTheQueueDecodesTolerantly() throws {
        let decoder = JSONDecoder()
        let old = try decoder.decode(Board.self, from: Data("{}".utf8))
        XCTAssertFalse(old.queueColumnSupported)
        XCTAssertEqual(old.queueLines, [])
        let new = try decoder.decode(Board.self, from: Data("""
        {"queue_column_supported": true,
         "queue_lines": [{"project": "p", "queued": 2, "queue_limit": 20,
                          "taken": 1, "places": 4}],
         "cards": [{"id": "x", "queue_state": "queued", "queue_place": 2,
                    "queue_ready": false, "queue_wait": "Waits for \\"A\\""}]}
        """.utf8))
        XCTAssertEqual(new.queueLines.first?.queueLimit, 20)
        XCTAssertEqual(new.cards.first?.queuePlace, 2)
        XCTAssertEqual(new.cards.first?.queueReady, false)
    }

    @MainActor
    func testPictures() throws {
        guard let folder = ProcessInfo.processInfo.environment["DARK_ARMY_QUEUE_OUT"]
        else { return }
        try FileManager.default.createDirectory(atPath: folder,
                                                withIntermediateDirectories: true)
        let waiting = (1...3).map {
            card($0, place: $0, wait: "Waits for \"Build the pretend bridge\"")
        }
        let two = queue(4) + queue(3, project: "beta")
        var long = queue(4)
        long.append(card(5, place: 5, wait: "Waits for \"Build the pretend bridge\""))
        for at in long.indices {
            long[at].title += " and then check every made-up corner of it twice over"
        }
        let shots: [(String, [BoardCard], String?)] = [
            ("long", long, nil), ("long-narrow", long, nil), ("few", queue(3), nil), ("twenty", queue(20), nil),
            ("all-waiting", waiting, nil), ("two-projects", two, nil),
            ("one-project", two, "beta"),
        ]
        for (name, cards, project) in shots {
            let (window, host, _, _, _) = mount(
                board(cards), project: project, width: name.hasSuffix("narrow") ? 420 : 1000)
            defer { window.close() }
            let bitmap = try XCTUnwrap(
                host.bitmapImageRepForCachingDisplay(in: host.bounds))
            host.cacheDisplay(in: host.bounds, to: bitmap)
            let png = try XCTUnwrap(bitmap.representation(using: .png, properties: [:]))
            try png.write(to: URL(fileURLWithPath: "\(folder)/\(name).png"))
        }
    }
}
