import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// The Board as drawn: it opens on Active with the waiting card on screen,
/// and nothing is wider than the window. The client is never paired, so
/// nothing leaves the simulator.
@MainActor
final class BoardStageScreenTests: XCTestCase {
    private let sizes = [CGSize(width: 402, height: 874), CGSize(width: 375, height: 667)]

    static func card(_ n: Int, column: String, title: String = "") -> BoardCard {
        var card = BoardCard()
        card.id = String(format: "a1%030x", n)
        card.title = title.isEmpty ? "Sample card \(n)" : title
        card.project = "alpha"
        card.column = column
        return card
    }

    private func crowded() -> Board {
        var board = Board()
        board.available = true
        board.queueColumnSupported = true
        var cards = (1...40).map { Self.card($0, column: "in_progress") }
        var waiting = Self.card(99, column: "in_progress", title: "The one that asks")
        waiting.decisionDue = true
        cards.append(waiting)
        board.cards = cards
        return board
    }

    private final class Frames { var values: [String: CGRect] = [:] }

    private func mount(_ board: Board, size: CGSize, large: Bool = false,
                       opening: BoardStage = BoardStage.launch,
                       type: DynamicTypeSize? = nil,
                       client made: PhoneClient? = nil) throws -> UIWindow {
        let client = made ?? PhoneClient()
        let choice = PhoneProjectChoice()
        client.snapshot.board = board
        let view = NavigationStack {
            BoardView(client: client, outbox: OutboxStore(), opening: opening)
        }
            .environmentObject(PhoneSheetRouter())
            .environmentObject(choice)
            .environment(\.dynamicTypeSize, type ?? (large ? .accessibility5 : .large))
            .preferredColorScheme(.dark)
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(origin: .zero, size: size)
        window.windowLevel = .alert + 1
        window.rootViewController = UIHostingController(rootView: view)
        window.makeKeyAndVisible()
        RunLoop.current.run(until: Date().addingTimeInterval(1.0))
        return window
    }

    /// Every accessibility element under `element`.
    static func elements(_ element: Any, depth: Int = 0, _ visit: (NSObject) -> Void) {
        guard depth < 40, let object = element as? NSObject else { return }
        visit(object)
        if let children = object.accessibilityElements, !children.isEmpty {
            for child in children { elements(child, depth: depth + 1, visit) }
        } else if let view = object as? UIView {
            for child in view.subviews { elements(child, depth: depth + 1, visit) }
        }
    }

    private func labels(_ element: Any, into out: inout [(String, CGRect)]) {
        Self.elements(element) { object in
            if let label = object.accessibilityLabel, !label.isEmpty {
                out.append((label, object.accessibilityFrame))
            }
        }
    }

    /// Presses the first element whose label begins so, as VoiceOver would.
    private func activate(_ prefix: String, in window: UIWindow) throws {
        var found: NSObject?
        Self.elements(window) { object in
            if found == nil, object.accessibilityLabel?.hasPrefix(prefix) == true,
               object.accessibilityTraits.contains(.button) { found = object }
        }
        let element = try XCTUnwrap(found, "no button \(prefix)")
        XCTAssertTrue(element.accessibilityActivate(), prefix)
        RunLoop.current.run(until: Date().addingTimeInterval(0.6))
    }

    private func scrollView(_ view: UIView) -> UICollectionView? {
        if let found = view as? UICollectionView { return found }
        for child in view.subviews {
            if let found = scrollView(child) { return found }
        }
        return nil
    }

    func testTheWaitingCardIsOnScreenWithoutScrolling() throws {
        for size in sizes {
            let window = try mount(crowded(), size: size)
            defer { window.isHidden = true }
            var found: [(String, CGRect)] = []
            labels(window, into: &found)
            let waiting = try XCTUnwrap(
                found.first { $0.0.hasPrefix("The one that asks") },
                "labels: \(found.map(\.0))")
            XCTAssertGreaterThanOrEqual(waiting.1.minY, 0)
            XCTAssertLessThanOrEqual(waiting.1.maxY, size.height, "\(waiting.1)")
        }
    }

    func testNothingIsWiderThanTheWindowAtTheLargestText() throws {
        for size in sizes {
            let window = try mount(crowded(), size: size, large: true)
            defer { window.isHidden = true }
            var found: [(String, CGRect)] = []
            labels(window, into: &found)
            for (label, frame) in found where label.hasPrefix("Sample card") {
                XCTAssertLessThanOrEqual(frame.maxX, size.width + 0.5, label)
                XCTAssertGreaterThanOrEqual(frame.minX, -0.5, label)
            }
        }
    }

    func testAHeldPressCanBeTakenBackAndSendsNothing() {
        let presses = LookPresses()
        var sent = 0
        presses.press(id: "board:mergeall", words: "Merge 2 cards") { sent += 1 }
        XCTAssertNotNil(presses.current)
        presses.undo()
        XCTAssertNil(presses.current)
        presses.press(id: "board:mergeall", words: "Merge 2 cards") { sent += 1 }
        presses.flush()
        XCTAssertEqual(sent, 1)
        XCTAssertEqual(BoardPress.undoWord("board:mergeall"), "merge_all")
        XCTAssertEqual(BoardPress.undoWord("board:start:a,b"), "start_batch")
    }

    private func preps(_ count: Int) -> Board {
        var board = Board()
        board.available = true
        board.queueColumnSupported = true
        board.cards = (1...count).map { Self.card($0, column: "prep") }
        return board
    }

    func testFourHundredCardsBuildOnlyWhatIsDrawnAndTheListEndsAtTheLast() throws {
        let window = try mount(preps(400), size: sizes[0], opening: .prep)
        defer { window.isHidden = true }
        var found: [(String, CGRect)] = []
        labels(window, into: &found)
        XCTAssertLessThan(found.filter { $0.0.hasPrefix("Sample card") }.count, 100)
        let list = try XCTUnwrap(scrollView(window))
        for _ in 0..<6 {
            let section = list.numberOfSections - 1
            list.scrollToItem(
                at: IndexPath(item: list.numberOfItems(inSection: section) - 1,
                              section: section),
                at: .bottom, animated: false)
            RunLoop.current.run(until: Date().addingTimeInterval(0.4))
        }
        found = []
        labels(window, into: &found)
        XCTAssertTrue(found.contains { $0.0.hasPrefix("Sample card 400") })
    }

    func testAChangeOfStageLandsAtTheTop() throws {
        var board = preps(40)
        board.cards += (101...140).map { Self.card($0, column: "backlog") }
        let window = try mount(board, size: sizes[0], opening: .prep)
        defer { window.isHidden = true }
        let list = try XCTUnwrap(scrollView(window))
        let top = list.contentOffset.y
        // Far enough to have moved, near enough that the stages are still up.
        list.setContentOffset(CGPoint(x: 0, y: top + 30), animated: false)
        RunLoop.current.run(until: Date().addingTimeInterval(0.4))
        try activate("Backlog, 40 cards", in: window)
        XCTAssertEqual(list.contentOffset.y, top, accuracy: 2)
    }

    func testBacklogAndItsNumberAreWholeAtTheLargestOrdinaryText() throws {
        var board = preps(3)
        board.counts = ["prep": 3, "backlog": 167]
        for size in sizes {
            let window = try mount(board, size: size, opening: .prep, type: .xxxLarge)
            defer { window.isHidden = true }
            var found: [(String, CGRect)] = []
            labels(window, into: &found)
            let segment = try XCTUnwrap(found.first { $0.0 == "Backlog, 167 cards" })
            XCTAssertGreaterThanOrEqual(segment.1.minX, 0)
            XCTAssertLessThanOrEqual(segment.1.maxX, size.width)
        }
    }

    /// The merge button on a Done card, through the Board's own press: Undo
    /// sends nothing, and the end of the wait sends once. The client is never
    /// paired, so a send answers with its refusal and nothing leaves.
    func testTheTilesMergeButtonIsHeldAndTakenBackOrSentOnce() throws {
        let presses = LookPresses()
        let before = (CardPress.presses, CardPress.isAway)
        CardPress.presses = presses
        CardPress.isAway = { _ in false }
        defer { (CardPress.presses, CardPress.isAway) = before }
        var board = Board()
        board.available = true
        board.mergeWritable = true
        var card = Self.card(1, column: "done", title: "Ready to merge")
        card.reviewMergeOffered = true
        card.worktreeBranch = "card/sample"
        board.cards = [card]
        let client = PhoneClient()
        let window = try mount(board, size: sizes[0], opening: .done, client: client)
        defer { window.isHidden = true }
        let word = CardVerbWords.title(.reviewMerge)
        try activate(word, in: window)
        XCTAssertEqual(presses.current?.id, CardPress.id(.reviewMerge, card: card.id))
        presses.undo()
        RunLoop.current.run(until: Date().addingTimeInterval(0.6))
        XCTAssertNil(client.pipelineNotices[card.id])
        try activate(word, in: window)
        presses.flush()
        RunLoop.current.run(until: Date().addingTimeInterval(0.6))
        XCTAssertNil(presses.current)
        XCTAssertEqual(client.pipelineNotices[card.id], "no longer paired")
    }
}
