import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// The Board's Queue stage on the phone: where the lines stand, what an
/// older Mac's frame draws, and the pictures (`DARK_ARMY_QUEUE_OUT`, set as
/// `TEST_RUNNER_DARK_ARMY_QUEUE_OUT`). The client is never paired, so nothing
/// leaves the simulator.
@MainActor
final class BoardQueueScreenTests: XCTestCase {
    private var spokenBefore: Bool?

    override func setUp() async throws {
        spokenBefore = SpokenScreen.set(true)
        XCTAssertNotNil(spokenBefore, "the screen's labels cannot be read")
    }

    override func tearDown() async throws {
        SpokenScreen.set(spokenBefore ?? false)
    }

    private static let titles = [
        "Tidy the sample garden list", "Sort the pretend library shelf",
        "Rename the toy station signs", "Paint the model lighthouse",
        "Count the demo marbles", "Fold the example paper boats",
    ]

    private func card(_ n: Int, project: String = "alpha", place: Int?,
                      wait: String = "") -> BoardCard {
        var card = BoardCard()
        card.id = String(format: "%@%030x", project == "alpha" ? "a1" : "b2", n)
        card.title = "\(Self.titles[n % Self.titles.count]) \(n)"
        card.project = project
        card.column = "backlog"
        if let place {
            card.queueState = "queued"
            card.queuePlace = place
            card.queueReady = wait.isEmpty
            card.queueWait = wait
            card.queueReason = "Queued — Dark Army will start it when a place frees up"
        }
        return card
    }

    private func queue(_ count: Int, project: String = "alpha") -> [BoardCard] {
        (1...count).map { card($0, project: project, place: $0) }
    }

    private func board(_ cards: [BoardCard], supported: Bool = true) -> Board {
        var board = Board()
        board.available = true
        board.queueColumnSupported = supported
        board.queueWritable = true
        var working = card(99, place: nil)
        working.title = "A card being worked on"
        working.column = "in_progress"
        board.cards = cards + [working]
        board.queueLines = Array(Set(cards.map(\.project))).sorted().map { name in
            QueueLine(project: name, queued: cards.filter { $0.project == name }.count,
                      queueLimit: 20, taken: 1, places: 1)
        }
        return board
    }

    private final class Frames { var values: [String: CGRect] = [:] }

    private func mount(_ board: Board, size: CGSize, large: Bool = false,
                       project: String = "") throws -> (UIWindow, Frames) {
        let made = try mounted(board, size: size, large: large, project: project)
        return (made.0, made.1)
    }

    private func mounted(_ board: Board, size: CGSize, large: Bool = false,
                         project: String = "") throws -> (UIWindow, Frames, PhoneClient) {
        let client = PhoneClient()
        client.snapshot.board = board
        let choice = BoardStageScreenTests.freshChoice()
        choice.name = project
        let frames = Frames()
        let view = NavigationStack {
            BoardView(client: client, outbox: OutboxStore(), opening: .queue)
        }
        .environmentObject(PhoneSheetRouter())
        .environmentObject(choice)
        .environment(\.queueFrameReport) { key, frame in frames.values[key] = frame }
        .environment(\.dynamicTypeSize, large ? .accessibility5 : .large)
        .preferredColorScheme(.dark)
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(origin: .zero, size: size)
        window.windowLevel = .alert + 1
        window.rootViewController = UIHostingController(rootView: view)
        window.makeKeyAndVisible()
        RunLoop.current.run(until: Date().addingTimeInterval(1.0))
        // The next card of each line on screen, and every card of a line short
        // enough to be built whole: the list builds only what it draws.
        let queued = board.queueColumnSupported ? board.cards.filter {
            $0.queueState == "queued" && (project.isEmpty || $0.project == project)
        } : []
        let whole = !large && queued.count <= 3
        SpokenScreen.wait {
            queued.allSatisfy { card in
                guard card.queuePlace == 1 else {
                    return !whole || frames.values[card.id] != nil
                }
                guard let frame = frames.values[card.id] else { return false }
                return large ? frame.maxY > 0 && frame.minY < size.height
                    : frame.minY >= 0 && frame.maxY <= size.height
            }
        }
        return (window, frames, client)
    }

    private let sizes = [CGSize(width: 375, height: 667), CGSize(width: 402, height: 874)]

    func testTheNextCardIsTheLowest() throws {
        for size in sizes {
            let cards = queue(3)
            let (window, frames) = try mount(board(cards), size: size)
            defer { window.isHidden = true }
            let next = try XCTUnwrap(frames.values[cards[0].id])
            let second = try XCTUnwrap(frames.values[cards[1].id])
            let third = try XCTUnwrap(frames.values[cards[2].id])
            XCTAssertGreaterThan(next.minY, second.minY)
            XCTAssertGreaterThan(second.minY, third.minY)
        }
    }

    /// The line is drawn whole, opening at its bottom with Next on screen and
    /// the stages still above it; a card joining at the top moves nothing.
    func testTwentyCardsOpenAtNextAndHoldStillWhenOneJoins() throws {
        for size in sizes {
            let cards = queue(20)
            let (window, frames, client) = try mounted(board(cards), size: size)
            defer { window.isHidden = true }
            let next = try XCTUnwrap(frames.values[cards[0].id])
            XCTAssertGreaterThanOrEqual(next.minY, 0)
            XCTAssertLessThanOrEqual(next.maxY, size.height, "next line \(next)")
            var found: [(String, CGRect)] = []
            BoardStageScreenTests.elements(window) { element in
                if let label = element.accessibilityLabel {
                    found.append((label, element.accessibilityFrame))
                }
            }
            let stage = try XCTUnwrap(found.first { $0.0.hasPrefix("Queue, 20 cards") })
            XCTAssertLessThan(stage.1.maxY, next.minY)
            client.snapshot.board = board(queue(21))
            client.snapshot.generatedAt += 1
            RunLoop.current.run(until: Date().addingTimeInterval(1.0))
            let after = try XCTUnwrap(frames.values[cards[0].id])
            XCTAssertEqual(after.minY, next.minY, accuracy: 2)
        }
    }

    func testAQueuedCardStoredInProgressIsInQueueOnly() {
        var started = card(1, place: 1)
        started.column = "in_progress"
        let held = board([started])
        XCTAssertEqual(held.shownCards(in: "queue").map(\.id), [started.id])
        XCTAssertFalse(held.shownCards(in: "in_progress").contains { $0.id == started.id })
        XCTAssertEqual(held.shownCards(in: "in_progress").count, 1, "the worked card stays")
        let older = board([started], supported: false)
        XCTAssertTrue(older.shownCards(in: "in_progress").contains { $0.id == started.id })
    }

    func testTheProjectScreenKeepsADoneCardThatMovedToLive() {
        var finished = card(1, place: nil)
        finished.column = "done"
        var held = board([finished])
        held.live.offDone = [finished.id]
        XCTAssertEqual(held.shownCards(in: "done"), [])
        XCTAssertEqual(held.projectScreenCards(in: "done").map(\.id), [finished.id])
    }

    func testMoveUpTradesWithTheCardAboveAndNeverWithAQueuedOne() {
        let above = card(1, place: nil)
        let queued = card(2, place: 1)
        let below = card(3, place: nil)
        let elsewhere = card(4, project: "beta", place: nil)
        let held = board([above, queued, elsewhere, below])
        func up(_ card: BoardCard, in board: Board) -> String? {
            PhoneCardReorder.slot(
                moving: card.id, up: true, column: card.column,
                in: board.reorderNeighbours(of: card)
                    .map { (id: $0.id, priority: $0.priority) })?.beforeId
        }
        // The kept slot a Board row reads is the same answer, for every card.
        var snapshot = Snapshot()
        snapshot.board = held
        let index = SnapshotIndex(snapshot)
        for card in held.cards {
            XCTAssertEqual(index.sooner(id: card.id)?.beforeId, up(card, in: held), card.id)
        }
        XCTAssertEqual(up(below, in: held), above.id)
        XCTAssertNil(up(queued, in: held), "a column move would take it out of the queue")
        // An older Mac draws the queued card in Backlog, so it is a neighbour.
        let older = board([above, queued, elsewhere, below], supported: false)
        XCTAssertEqual(up(below, in: older), queued.id)
    }

    func testNothingIsWiderThanTheWindowAtTheLargestText() throws {
        for size in sizes {
            let cards = queue(3)
            let (window, frames) = try mount(board(cards), size: size, large: true)
            defer { window.isHidden = true }
            XCTAssertFalse(frames.values.isEmpty)
            for (_, frame) in frames.values {
                XCTAssertGreaterThanOrEqual(frame.minX, -0.5)
                XCTAssertLessThanOrEqual(frame.maxX, size.width + 0.5)
            }
        }
    }

    func testAnOlderMacsFrameDrawsNoQueueStage() throws {
        let cards = queue(3)
        let older = board(cards, supported: false)
        XCTAssertEqual(older.shownCards(in: "backlog").count, 3)
        let (window, frames) = try mount(older, size: sizes[1])
        defer { window.isHidden = true }
        XCTAssertTrue(frames.values.isEmpty)
    }

    func testTheBoardListsTheLineInTheMacsOrder() throws {
        let waiting = card(3, place: 3, wait: "Waits for \"A\"")
        let cards = [waiting, card(2, place: 2), card(1, place: 1)]
        let held = board(cards)
        XCTAssertEqual(held.queued(in: "alpha").map(\.queuePlace), [1, 2, 3])
        XCTAssertEqual(held.shownCards(in: "backlog"), [])
        let (window, frames) = try mount(held, size: sizes[1])
        defer { window.isHidden = true }
        XCTAssertEqual(frames.values.sorted { $0.value.minY < $1.value.minY }.map(\.key),
                       [waiting.id, cards[1].id, cards[2].id])
    }

    func testPictures() throws {
        guard let folder = ProcessInfo.processInfo.environment["DARK_ARMY_QUEUE_OUT"],
              !folder.isEmpty
        else { return }
        try FileManager.default.createDirectory(atPath: folder,
                                                withIntermediateDirectories: true)
        let waiting = (1...3).map {
            card($0, place: $0, wait: "Waits for \"Build the pretend bridge\"")
        }
        let two = queue(4) + queue(3, project: "beta")
        let shots: [(String, [BoardCard], String)] = [
            ("few", queue(3), ""), ("twenty", queue(20), ""),
            ("all-waiting", waiting, ""), ("two-projects", two, ""),
            ("one-project", two, "beta"),
        ]
        for (name, cards, project) in shots {
            var shown = board(cards)
            shown.projects = ["alpha", "beta"].map { name in
                var one = BoardProject()
                one.name = name
                one.root = "/tmp/\(name)"
                return one
            }
            // Taller for two projects, so both next cards are in the picture.
            let size = name == "two-projects" ? CGSize(width: 402, height: 1100) : sizes[1]
            let (window, _) = try mount(shown, size: size, project: project)
            defer { window.isHidden = true }
            let renderer = UIGraphicsImageRenderer(bounds: window.bounds)
            let png = renderer.pngData { _ in
                window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
            }
            try png.write(to: URL(fileURLWithPath: "\(folder)/\(name).png"))
        }
    }
}
