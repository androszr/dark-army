import Combine
import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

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
        let stages = BoardStage.allCases.map { "\($0.title), " }
        SpokenScreen.wait {
            var found: [(String, CGRect)] = []
            labels(window, into: &found)
            return found.contains { label in stages.contains { label.0.hasPrefix($0) } }
        }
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
        SpokenScreen.wait {
            Self.elements(window) { object in
                if found == nil, object.accessibilityLabel?.hasPrefix(prefix) == true,
                   object.accessibilityTraits.contains(.button) { found = object }
            }
            return found != nil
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
            SpokenScreen.wait { shows("The one that asks", window) }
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
        SpokenScreen.wait { shows("The new idea", window) }
        XCTAssertTrue(shows("The new idea", window))
        XCTAssertFalse(shows("The finished one", window))
        PhoneRouter.shared.openBoard(.done)
        RunLoop.current.run(until: Date().addingTimeInterval(0.6))
        SpokenScreen.wait { shows("The finished one", window) }
        XCTAssertTrue(shows("The finished one", window))
        XCTAssertNil(PhoneRouter.shared.takeBoardStage(), "taken once")
    }

    func testNothingIsWiderThanTheWindowAtTheLargestText() throws {
        for size in sizes {
            let window = try mount(crowded(), size: size, large: true)
            defer { window.isHidden = true }
            SpokenScreen.wait { shows("Sample card", window) || shows("The one that asks", window) }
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

    /// The Board's long stage, and the page where several of its cards are
    /// chosen: both build what is near the screen. Counts, never a stopwatch.
    func testFourHundredCardsBuildOnlyWhatIsDrawnAndTheListEndsAtTheLast() throws {
        let scans = Board.neighbourScans
        var board = preps(400)
        board.cards += (501...540).map { Self.card($0, column: "backlog") }
        let window = try mount(board, size: sizes[0], opening: .prep)
        defer { window.isHidden = true }
        SpokenScreen.wait { shows("Sample card", window) }
        var found: [(String, CGRect)] = []
        labels(window, into: &found)
        let built = found.filter { $0.0.hasPrefix("Sample card") }.count
        XCTAssertGreaterThan(built, 0)
        XCTAssertLessThan(built, 100)
        let list = try XCTUnwrap(scrollView(window))
        // A change of stage lands at the top. Far enough to have moved, near
        // enough that the stages are still up.
        let top = list.contentOffset.y
        list.setContentOffset(CGPoint(x: 0, y: top + 30), animated: false)
        RunLoop.current.run(until: Date().addingTimeInterval(0.1))
        try activate("Backlog, 40 cards", in: window)
        SpokenScreen.wait { abs(list.contentOffset.y - top) <= 2 }
        XCTAssertEqual(list.contentOffset.y, top, accuracy: 2)
        try activate("Prep, 400 cards", in: window)
        for _ in 0..<6 where !shows("Sample card 400", window) {
            let section = list.numberOfSections - 1
            list.scrollToItem(
                at: IndexPath(item: list.numberOfItems(inSection: section) - 1,
                              section: section),
                at: .bottom, animated: false)
            RunLoop.current.run(until: Date().addingTimeInterval(0.1))
        }
        SpokenScreen.wait { shows("Sample card 400", window) }
        found = []
        labels(window, into: &found)
        XCTAssertTrue(found.contains { $0.0.hasPrefix("Sample card 400") })
        XCTAssertEqual(Board.neighbourScans, scans, "a row scanned the whole board")
        window.isHidden = true
        try choosingSixHundredBuildsOnlyWhatIsDrawn()
    }

    /// The ticks and the text size, held as the page that opens this one does.
    private final class Held: ObservableObject {
        @Published var type = DynamicTypeSize.large
        var ticks: [String] = []
    }

    private struct Choosing: View {
        @ObservedObject var client: PhoneClient
        @ObservedObject var held: Held
        @State private var ticks: [String] = []

        var body: some View {
            NavigationStack {
                BoardSelectView(client: client, stage: .prep, project: "",
                                selection: Binding(get: { ticks },
                                                   set: { ticks = $0; held.ticks = $0 }))
            }
            .environment(\.dynamicTypeSize, held.type)
            .preferredColorScheme(.dark)
        }
    }

    private func element(_ title: String, in window: UIWindow) -> NSObject? {
        var found: NSObject?
        Self.elements(window) { object in
            if found == nil, object.accessibilityLabel == title,
               object.accessibilityTraits.contains(.button) { found = object }
        }
        return found
    }

    private func pageScroll(_ view: UIView) -> UIScrollView? {
        if let found = view as? UIScrollView { return found }
        for child in view.subviews {
            if let found = pageScroll(child) { return found }
        }
        return nil
    }

    /// Until the choosing page has drawn nothing for two turns, so a slow
    /// machine's late rows are counted where they belong.
    private func settle() {
        let deadline = Date().addingTimeInterval(10)
        var quiet = 0
        while quiet < 2, Date() < deadline {
            let before = (BoardSelectView.rowsBuilt, BoardSelectView.walks)
            RunLoop.current.run(until: Date().addingTimeInterval(0.25))
            quiet = before == (BoardSelectView.rowsBuilt, BoardSelectView.walks)
                ? quiet + 1 : 0
        }
    }

    private func choosingSixHundredBuildsOnlyWhatIsDrawn() throws {
        var board = preps(600)
        board.dispatchEnabled = true
        for index in board.cards.indices { board.cards[index].root = "/sample/alpha" }
        board.cards[3].root = "/sample/beta"
        let client = PhoneClient()
        client.snapshot.board = board
        let held = Held()
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(origin: .zero, size: sizes[0])
        window.windowLevel = .alert + 1
        var rows = BoardSelectView.rowsBuilt
        window.rootViewController = UIHostingController(
            rootView: Choosing(client: client, held: held))
        window.makeKeyAndVisible()
        defer { window.isHidden = true }
        SpokenScreen.wait { element("Sample card 3", in: window) != nil }
        settle()
        XCTAssertGreaterThan(BoardSelectView.rowsBuilt - rows, 0)
        XCTAssertLessThanOrEqual(BoardSelectView.rowsBuilt - rows, 60, "built at opening")

        // A check-in with news, and nothing changed on this page.
        rows = BoardSelectView.rowsBuilt
        var walks = BoardSelectView.walks
        client.snapshot.generatedAt += 1
        SpokenScreen.wait { BoardSelectView.walks > walks }
        settle()
        XCTAssertEqual(BoardSelectView.rowsBuilt - rows, 0, "redrawn at a check-in")
        XCTAssertGreaterThan(BoardSelectView.walks, walks, "the walk is not counted")
        XCTAssertLessThanOrEqual(BoardSelectView.walks - walks, 4, "walks at a check-in")

        // The first tick: that card stands first, the other folder's says why
        // it cannot join, and only those two are redrawn.
        rows = BoardSelectView.rowsBuilt
        let third = try XCTUnwrap(element("Sample card 3", in: window))
        XCTAssertEqual(third.accessibilityValue, "not chosen")
        XCTAssertTrue(third.accessibilityActivate())
        SpokenScreen.wait {
            element("Sample card 3", in: window)?.accessibilityValue == "chosen"
        }
        settle()
        XCTAssertEqual(held.ticks, [board.cards[2].id])
        XCTAssertLessThanOrEqual(BoardSelectView.rowsBuilt - rows, 3, "redrawn by a tick")
        let ticked = try XCTUnwrap(element("Sample card 3", in: window))
        let first = try XCTUnwrap(element("Sample card 1", in: window))
        XCTAssertEqual(ticked.accessibilityValue, "chosen")
        XCTAssertLessThan(ticked.accessibilityFrame.minY, first.accessibilityFrame.minY)
        let other = try XCTUnwrap(element("Sample card 4", in: window))
        XCTAssertEqual(other.accessibilityValue, "cannot be chosen")
        XCTAssertEqual(other.accessibilityHint,
                       "Another project: one batch runs in one folder.")

        // To the end of the list and back: the tick is still there.
        let list = try XCTUnwrap(pageScroll(window))
        let top = list.contentOffset.y
        let deadline = Date().addingTimeInterval(20)
        while element("Sample card 600", in: window) == nil, Date() < deadline {
            let end = list.contentSize.height - list.bounds.height
                + list.adjustedContentInset.bottom
            list.contentOffset.y = max(top, end)
            RunLoop.current.run(until: Date().addingTimeInterval(0.1))
        }
        XCTAssertNotNil(element("Sample card 600", in: window))

        list.contentOffset.y = top
        SpokenScreen.wait { element("Sample card 3", in: window) != nil }
        XCTAssertEqual(element("Sample card 3", in: window)?.accessibilityValue, "chosen")

        // A larger text size reaches rows that are not drawn again for news.
        let height = try XCTUnwrap(element("Sample card 3", in: window))
            .accessibilityFrame.height
        held.type = .accessibility3
        SpokenScreen.wait {
            (element("Sample card 3", in: window)?.accessibilityFrame.height ?? 0)
                > height + 1
        }
        XCTAssertGreaterThan(
            element("Sample card 3", in: window)?.accessibilityFrame.height ?? 0,
            height + 1)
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
    /// paired, so a send answers with its refusal and nothing leaves. The
    /// result of a merge run offers the same card the same held press.
    func testTheTilesMergeButtonIsHeldAndTakenBackOrSentOnce() throws {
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
        store.removeObject(forKey: MergeRunRule.key)
        store.removeObject(forKey: MergeRunRule.notesKey)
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
        let held = CardPress.id(.reviewMerge, card: card.id)
        try activate(word, in: window)
        XCTAssertEqual(presses.current?.id, held)
        presses.undo()
        RunLoop.current.run(until: Date().addingTimeInterval(0.6))
        // The press itself clears the card's note; a send would write one.
        XCTAssertEqual(client.pipelineNotices[card.id] ?? "", "")
        // The run's result names the card on its button; the tile's does not.
        store.set(MergeRunRule.encode([card.id]), forKey: MergeRunRule.key)
        RunLoop.current.run(until: Date().addingTimeInterval(0.4))
        try activate("\(word), \(card.title)", in: window)
        XCTAssertEqual(presses.current?.id, held, "the result's button")
        presses.undo()
        store.removeObject(forKey: MergeRunRule.key)
        RunLoop.current.run(until: Date().addingTimeInterval(0.4))
        try activate(word, in: window)
        presses.flush()
        RunLoop.current.run(until: Date().addingTimeInterval(0.6))
        SpokenScreen.wait { client.pipelineNotices[card.id] == "no longer paired" }
        XCTAssertNil(presses.current)
        XCTAssertEqual(client.pipelineNotices[card.id], "no longer paired")

        // Done in its bands, each under its heading; a held card offers Do
        // next, held and taken back.
        var merging = Self.card(2, column: "done", title: "Going in")
        merging.mergeSpot = MergeSpot(state: "merging")
        var waiting = Self.card(3, column: "done", title: "Waiting its turn")
        waiting.worktreeBranch = "card/held"
        waiting.reviewMergeOffered = true
        waiting.mergeSpot = MergeSpot(state: "held", place: 2, action: "next")
        board.queueWritable = true
        board.cards = [card, waiting, merging]
        let banded = try mount(board, size: sizes[0], opening: .done, client: PhoneClient())
        defer { banded.isHidden = true }
        SpokenScreen.wait {
            [DoneBand.now.title, DoneBand.line.title, DoneBand.ready.title]
                .allSatisfy { shows($0, banded) }
        }
        var found: [(String, CGRect)] = []
        labels(banded, into: &found)
        let drawn = Set(found.map(\.0))
        XCTAssertTrue(drawn.isSuperset(of: [DoneBand.now.title, DoneBand.line.title,
                                            DoneBand.ready.title]), "\(drawn)")
        try activate(CardVerbWords.title(.mergeNext), in: banded)
        XCTAssertEqual(presses.current?.id, CardPress.id(.mergeNext, card: waiting.id))
        presses.undo()
        XCTAssertNil(presses.current)
    }

    // MARK: - A press under Needs you, on a board and a chat of real size

    private static let pressSession = "press"

    private final class Pick: ObservableObject {
        @Published var tab = "dashboard"
    }

    /// The three tabs as the app holds them, with its one sheet.
    private struct Tabs: View {
        @ObservedObject var client: PhoneClient
        @ObservedObject var pick: Pick
        @ObservedObject var sheets: PhoneSheetRouter
        let choice: PhoneProjectChoice
        let opening: BoardStage
        let outbox: OutboxStore

        var body: some View {
            TabView(selection: $pick.tab) {
                NavigationStack { DashboardView(client: client) }
                    .tabItem { Text("Dashboard") }.tag("dashboard")
                NavigationStack {
                    CommChatView(client: client, session: BoardStageScreenTests.pressSession,
                                 selected: pick.tab == "chat", status: "ready", echoes: [],
                                 name: "Holds", asksInField: true)
                }
                .tabItem { Text("Chat") }.tag("chat")
                NavigationStack {
                    BoardView(client: client, outbox: outbox, opening: opening)
                }
                .tabItem { Text("Board") }.tag("board")
            }
            .environmentObject(choice)
            .sheet(item: Binding(get: { sheets.presentation },
                                 set: { if $0 == nil { sheets.close() } })) { _ in
                PhoneSheetFrame(client: client, outbox: outbox)
                    .phoneSheets(sheets)
                    .environmentObject(choice)
            }
            .phoneSheets(sheets)
        }
    }

    private static let question = "Which way should this go? "
        + String(repeating: "It is one of the things the run could not settle. ", count: 17)

    private static let choiceWords = ["On the phone", "On the Mac",
                                      "In both places", "Nowhere yet"]

    /// 665 cards over several projects, two in progress asking.
    private static func heavy() -> Board {
        var board = Board()
        board.available = true
        board.queueColumnSupported = true
        let columns = [("prep", 471), ("backlog", 149), ("done", 39), ("in_progress", 4)]
        var cards: [BoardCard] = []
        for (column, count) in columns {
            for _ in 0..<count {
                var next = card(1000 + cards.count, column: column)
                next.project = ["alpha", "beta", "gamma", "delta"][cards.count % 4]
                cards.append(next)
            }
        }
        var asking = card(999, column: "in_progress", title: "The one that asks")
        asking.decisionDue = true
        asking.decisionQuestion = question
        var choosing = card(998, column: "in_progress", title: "The one with choices")
        choosing.decisionDue = true
        choosing.decisionQuestion = "Where should the ledger live, and why?"
        choosing.decisionChoices = DecisionChoices(
            question: "Where should the ledger live?",
            options: choiceWords.map {
                DecisionChoice(label: $0, detail: "", answer: $0)
            })
        board.cards = cards + [asking, choosing]
        board.decisionAnswerWritable = true
        return board
    }

    /// 1,890 turns in 315 exchanges.
    private static func longChat() -> [ConversationTurn] {
        let start = Date().timeIntervalSince1970 - 40_000
        return (0..<1890).map { i in
            let kind = i % 6 == 0 ? "user" : (i % 6 == 3 || i % 6 == 5 ? "agent" : "tool")
            return ConversationTurn(seq: i, kind: kind, ts: start + Double(i * 20),
                                    text: kind == "tool" ? "" : "Turn \(i) says a plain thing.",
                                    tool: kind == "tool" ? "Read" : "",
                                    brief: kind == "tool" ? "File\(i).swift" : "")
        }
    }

    private struct Phone {
        let client: PhoneClient
        let pick: Pick
        let sheets: PhoneSheetRouter
        let window: UIWindow
    }

    private func phone(opening: BoardStage = BoardStage.launch) throws -> Phone {
        let client = PhoneClient()
        var agent = Agent()
        agent.sessionId = Self.pressSession
        agent.nickname = "Holds"
        var snapshot = client.snapshot
        snapshot.board = Self.heavy()
        snapshot.agents.sleeping = [agent]
        client.snapshot = snapshot
        let turns = Self.longChat()
        client.conversationCache.apply(
            ConversationPage(available: true, provider: "claude", key: "1", reset: true,
                             turns: turns, nextSeq: turns.count, total: turns.count),
            session: Self.pressSession)
        var page = CardSyncPage()
        page.available = true
        page.cards = snapshot.board.cards
        client.cardCache.apply(page)
        client.onLive = { [unowned client] in
            client.cardCache.remember(board: client.snapshot.board)
        }
        let pick = Pick()
        let sheets = PhoneSheetRouter()
        let view = Tabs(client: client, pick: pick, sheets: sheets,
                        choice: Self.freshChoice(), opening: opening, outbox: OutboxStore())
            .preferredColorScheme(.dark)
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(origin: .zero, size: sizes[0])
        window.windowLevel = .alert + 1
        window.rootViewController = UIHostingController(rootView: view)
        window.makeKeyAndVisible()
        RunLoop.current.run(until: Date().addingTimeInterval(0.6))
        return Phone(client: client, pick: pick, sheets: sheets, window: window)
    }

    private func visit(_ tab: String, _ phone: Phone) {
        phone.pick.tab = tab
        RunLoop.current.run(until: Date().addingTimeInterval(0.8))
    }

    private func shows(_ start: String, _ element: Any) -> Bool {
        var found: [(String, CGRect)] = []
        labels(element, into: &found)
        return found.contains { $0.0.contains(start) }
    }

    /// Until true, never a fixed time.
    private func until(_ what: String, _ done: () -> Bool) {
        let deadline = Date().addingTimeInterval(10)
        while !done(), Date() < deadline {
            RunLoop.current.run(until: Date().addingTimeInterval(0.05))
        }
        XCTAssertTrue(done(), what)
    }

    private func askingLabel(_ client: PhoneClient) throws -> String {
        let item = try XCTUnwrap(client.decisionItems.first { $0.choices == 0 })
        return PhoneInbox.spokenLabel(for: item, card: client.boardCard(id: item.cardId))
    }

    /// One press opens the card with its question while the Mac says nothing
    /// (the client is never paired), and neither the press nor a check-in
    /// behind the open sheet works the chat, the board or the saved cards
    /// again.
    func testAPressUnderNeedsYouIsDrawnFromWhatThePhoneHolds() throws {
        let chatBefore = CommChatView.worked
        let phone = try phone()
        defer { phone.window.isHidden = true }
        visit("chat", phone)
        SpokenScreen.wait { CommChatView.worked > chatBefore }
        visit("board", phone)
        SpokenScreen.wait { shows("Sample card", phone.window) }
        XCTAssertTrue(shows("Sample card", phone.window), "the Board was not drawn")
        XCTAssertGreaterThan(CommChatView.worked, chatBefore, "the chat was not worked out")
        let counting = Board.neighbourScans
        _ = phone.client.snapshot.board.reorderNeighbours(of: phone.client.snapshot.board.cards[0])
        XCTAssertGreaterThan(Board.neighbourScans, counting, "the scan is not counted")
        visit("dashboard", phone)
        // The Dashboard's own drawing is not counted against the press.
        func choicesDrawn() -> Bool {
            var found: [(String, CGRect)] = []
            labels(phone.window, into: &found)
            return Self.choiceWords.allSatisfy { words in
                found.contains { $0.0.hasPrefix(words) }
            }
        }
        SpokenScreen.wait { choicesDrawn() }

        let chat = CommChatView.worked
        let scans = Board.neighbourScans
        var cached = 0
        let watching = phone.client.cardCache.objectWillChange.sink { _ in cached += 1 }
        defer { watching.cancel() }

        // A parked question with choices is answered where it stands.
        let record = try JSONDecoder().decode(PairingRecord.self, from: Data(
            #"{"token":"t","host":"127.0.0.1","port":1,"deviceId":"d"}"#.utf8))
        phone.client.receipts.forget()
        phone.client.standForTests(record: record)
        defer {
            LookPresses.shared.undo()
            phone.client.receipts.forget()
        }
        SpokenScreen.wait { choicesDrawn() }
        var spoken: [(String, CGRect)] = []
        labels(phone.window, into: &spoken)
        XCTAssertEqual(Self.choiceWords.filter { words in
            !spoken.contains { $0.0.hasPrefix(words) }
        }, [], "a choice has no button")
        try activate(Self.choiceWords[1], in: phone.window)
        LookPresses.shared.flush()
        let answers = phone.client.receipts.receipts
            .filter { $0.action == PhoneActions.boardDecisionAnswer }
        XCTAssertEqual(answers.map { $0.fields["answer"] }, [Self.choiceWords[1]])
        XCTAssertNil(phone.sheets.presentation, "a press on a choice opened a sheet")
        phone.client.receipts.forget()

        try activate(askingLabel(phone.client), in: phone.window)
        XCTAssertNotNil(phone.sheets.presentation, "the press opened nothing")
        // Inside the sheet only: the row behind it says the question too.
        func sheet() -> UIView? {
            let held = phone.window.rootViewController?.presentedViewController
            return held?.viewIfLoaded?.window == nil ? nil : held?.view
        }
        until("the sheet's question") {
            sheet().map { shows("Which way should this go?", $0) } ?? false
        }
        defer { phone.sheets.close() }

        var snapshot = phone.client.snapshot
        snapshot.generatedAt += 1
        snapshot.board.cards[3].title = "Changed under the sheet"
        phone.client.snapshot = snapshot
        phone.client.onLive?()
        RunLoop.current.run(until: Date().addingTimeInterval(0.6))

        XCTAssertEqual(CommChatView.worked, chat, "the chat was worked out again")
        XCTAssertEqual(Board.neighbourScans, scans, "the board was scanned again")
        XCTAssertEqual(cached, 0, "the saved cards published")
    }
}
