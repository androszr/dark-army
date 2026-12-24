import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// SwiftUI draws its accessibility tree only when something on the phone asks
/// for it, and on a new simulator (CI's, or `simulator-own`'s) nothing does,
/// so a test that reads labels finds none. This is the switch the UI test
/// runner itself throws; it is put back after each test.
enum SpokenScreen {
    private static func symbol(_ name: String) -> UnsafeMutableRawPointer? {
        dlopen("/usr/lib/libAccessibility.dylib", RTLD_NOW).flatMap { dlsym($0, name) }
    }

    /// Sets the switch and answers what it was; nil when the phone has none.
    @discardableResult
    static func set(_ on: Bool) -> Bool? {
        typealias Get = @convention(c) () -> Int32
        typealias Set = @convention(c) (Int32) -> Void
        guard let get = symbol("_AXSAutomationEnabled"),
              let set = symbol("_AXSSetAutomationEnabled") else { return nil }
        let before = unsafeBitCast(get, to: Get.self)() != 0
        unsafeBitCast(set, to: Set.self)(on ? 1 : 0)
        return before
    }
}

/// The Board as drawn: it opens on Active with the waiting card on screen,
/// and nothing is wider than the window. The client is never paired, so
/// nothing leaves the simulator.
@MainActor
final class BoardStageScreenTests: XCTestCase {
    private var spokenBefore: Bool?

    override func setUp() async throws {
        spokenBefore = SpokenScreen.set(true)
        XCTAssertNotNil(spokenBefore, "the screen's labels cannot be read")
    }

    override func tearDown() async throws {
        SpokenScreen.set(spokenBefore ?? false)
    }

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

    /// A choice of its own, `ALL`: the standard defaults are the simulator
    /// app's, and a project saved there would filter every later screen.
    static func freshChoice() -> PhoneProjectChoice {
        let suite = "board-screen-tests"
        UserDefaults.standard.removePersistentDomain(forName: suite)
        return PhoneProjectChoice(defaults: UserDefaults(suiteName: suite)!)
    }

    private func mount(_ board: Board, size: CGSize, large: Bool = false,
                       opening: BoardStage = BoardStage.launch,
                       type: DynamicTypeSize? = nil,
                       client made: PhoneClient? = nil) throws -> UIWindow {
        let client = made ?? PhoneClient()
        let choice = Self.freshChoice()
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

    /// A project page's numbers and *Show* name a stage: a Board first
    /// drawn after the press opens on it, and one already up moves to it.
    func testAnotherPageOpensTheBoardAtItsStage() throws {
        _ = PhoneRouter.shared.takeBoardStage()
        var board = crowded()
        board.cards.append(Self.card(200, column: "done", title: "The finished one"))
        board.cards.append(Self.card(201, column: "prep", title: "The new idea"))
        func shows(_ title: String, _ window: UIWindow) -> Bool {
            var found: [(String, CGRect)] = []
            labels(window, into: &found)
            return found.contains { $0.0.hasPrefix(title) }
        }
        // One Board, as in the app: a second would take the first one's ask.
        PhoneRouter.shared.openBoard(.prep)
        let window = try mount(board, size: sizes[0])
        defer { window.isHidden = true }
        XCTAssertTrue(shows("The new idea", window))
        XCTAssertFalse(shows("The finished one", window))
        PhoneRouter.shared.openBoard(.done)
        RunLoop.current.run(until: Date().addingTimeInterval(0.6))
        XCTAssertTrue(shows("The finished one", window))
        XCTAssertNil(PhoneRouter.shared.takeBoardStage(), "taken once")
    }

    func testNothingIsWiderThanTheWindowAtTheLargestText() throws {
        for size in sizes {
            let window = try mount(crowded(), size: size, large: true)
            defer { window.isHidden = true }
            var found: [(String, CGRect)] = []
            labels(window, into: &found)
            let cards = found.filter {
                $0.0.hasPrefix("Sample card") || $0.0.hasPrefix("The one that asks")
            }
            XCTAssertFalse(cards.isEmpty, "no card was read")
            for (label, frame) in cards {
                XCTAssertLessThanOrEqual(frame.maxX, size.width + 0.5, label)
                XCTAssertGreaterThanOrEqual(frame.minX, -0.5, label)
            }
        }
    }

    /// Queue's stages stand above its list, where a stack can be squeezed:
    /// each is as tall there as in the scrolling list, and none overlaps.
    func testQueueStagesAreNotSquashedAtTheLargestText() throws {
        var board = preps(3)
        var queued = Self.card(50, column: "backlog", title: "Waiting in line")
        queued.queueState = "queued"
        queued.queuePlace = 1
        board.cards.append(queued)
        let names = BoardStage.allCases.map { "\($0.title), " }
        func stages(_ opening: BoardStage, _ size: CGSize) throws -> [String: CGRect] {
            let window = try mount(board, size: size, large: true, opening: opening)
            defer { window.isHidden = true }
            var found: [(String, CGRect)] = []
            labels(window, into: &found)
            var out: [String: CGRect] = [:]
            for (label, frame) in found {
                if let name = names.first(where: { label.hasPrefix($0) }) { out[name] = frame }
            }
            return out
        }
        for size in sizes {
            let whole = try stages(.backlog, size)
            let held = try stages(.queue, size)
            XCTAssertEqual(whole.count, names.count, "\(whole.keys)")
            XCTAssertEqual(held.count, names.count, "\(held.keys)")
            for (name, frame) in whole {
                XCTAssertEqual(held[name]?.height ?? 0, frame.height, accuracy: 1, name)
            }
            let down = held.values.sorted { $0.minY < $1.minY }
            for (above, below) in zip(down, down.dropFirst()) {
                XCTAssertLessThanOrEqual(above.maxY, below.minY + 0.5, "\(above) \(below)")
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
        let built = found.filter { $0.0.hasPrefix("Sample card") }.count
        XCTAssertGreaterThan(built, 0)
        XCTAssertLessThan(built, 100)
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
        // The press itself clears the card's note; a send would write one.
        XCTAssertEqual(client.pipelineNotices[card.id] ?? "", "")
        try activate(word, in: window)
        presses.flush()
        RunLoop.current.run(until: Date().addingTimeInterval(0.6))
        XCTAssertNil(presses.current)
        XCTAssertEqual(client.pipelineNotices[card.id], "no longer paired")
    }

    /// A card of a merge run that can still be merged has its button on the
    /// result, and it is the tile's own held press.
    func testAMergeResultOffersReviewAndMergeAsAHeldPress() throws {
        let presses = LookPresses()
        let before = (CardPress.presses, CardPress.isAway)
        CardPress.presses = presses
        CardPress.isAway = { _ in false }
        let store = UserDefaults.standard
        let saved = (store.string(forKey: MergeRunRule.key),
                     store.string(forKey: MergeRunRule.notesKey))
        defer {
            (CardPress.presses, CardPress.isAway) = before
            store.set(saved.0, forKey: MergeRunRule.key)
            store.set(saved.1, forKey: MergeRunRule.notesKey)
        }
        var board = Board()
        board.available = true
        board.mergeWritable = true
        var card = Self.card(1, column: "done", title: "Ready to merge")
        card.reviewMergeOffered = true
        card.worktreeBranch = "card/sample"
        board.cards = [card]
        let spoken = "\(CardVerbWords.title(.reviewMerge)), \(card.title)"
        store.set(MergeRunRule.encode([card.id]), forKey: MergeRunRule.key)
        store.removeObject(forKey: MergeRunRule.notesKey)
        let window = try mount(board, size: sizes[0], opening: .done)
        defer { window.isHidden = true }
        try activate(spoken, in: window)
        XCTAssertEqual(presses.current?.id, CardPress.id(.reviewMerge, card: card.id))
        presses.undo()
    }
}
