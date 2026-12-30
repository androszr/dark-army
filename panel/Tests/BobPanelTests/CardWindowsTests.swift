import AppKit
import XCTest
@testable import BobPanel

/// A window for each open card: which windows stand, what is kept when one
/// closes, and whose keys are whose. No window reaches the screen and the
/// client is never started.
@MainActor
final class CardWindowsTests: XCTestCase {
    private var made: [CardWindows] = []

    override func tearDown() async throws {
        made.forEach { $0.closeAll() }
        made = []
    }

    private func card(_ id: String) -> BoardCard {
        var card = BoardCard()
        card.id = id
        card.title = "Card \(id)"
        card.column = "backlog"
        card.project = "alpha"
        card.root = "/alpha"
        card.tool = "claude"
        return card
    }

    private func desk(_ cards: [BoardCard]) -> (CardWindows, BoardState, DaemonClient) {
        DemoWindow.stayAwake()
        let client = DaemonClient()
        var board = Board()
        board.available = true
        board.tools = ["claude"]
        board.cards = cards
        client.snapshot.board = board
        client.boardFeed.take(client.snapshot)
        let state = BoardState()
        let windows = CardWindows(client: client, state: state, ordersOnScreen: false)
        made.append(windows)
        return (windows, state, client)
    }

    func testEachCardHasItsOwnWindowAndOnlyOne() throws {
        let (a, b) = (card("a"), card("b"))
        let (windows, state, client) = desk([a, b])
        state.openEditor(a, client: client)
        let first = try XCTUnwrap(windows.windowForTesting("a"))
        state.openEditor(b, client: client)
        let second = try XCTUnwrap(windows.windowForTesting("b"))
        XCTAssertFalse(first === second)
        XCTAssertEqual(state.openCards, ["a", "b"])
        state.openEditor(a, client: client, page: .tab(.plan))
        XCTAssertTrue(windows.windowForTesting("a") === first, "the same card, one window")
        XCTAssertEqual(windows.countForTesting, 2)
        XCTAssertEqual(state.cardModel("a")?.page, .tab(.plan))
        XCTAssertEqual(first.title, "Card a")
        XCTAssertFalse(first.isVisible, "a test's window never reaches the screen")
        XCTAssertEqual(first.contentMinSize.width, CardWindowMetrics.minWidth)
        XCTAssertEqual(first.appearance?.name, .darkAqua)
        XCTAssertFalse(first.isReleasedWhenClosed)

        first.close()
        XCTAssertEqual(state.openCards, ["b"], "the red button closes its own card")
        XCTAssertNil(windows.windowForTesting("a"))
        state.openEditor(a, client: client)
        XCTAssertFalse(windows.windowForTesting("a") === first)
    }

    func testTheNewCardFormStaysBesideACardEvenWhileItSaves() {
        let a = card("a")
        let (_, state, client) = desk([a])
        state.openComposer(defaultProject: "alpha", defaultRoot: "/alpha", offeredTools: [])
        state.editor.draft.title = "half typed"
        state.composerSaving = true
        state.openEditor(a, client: client)
        XCTAssertTrue(state.isOpen("a"))
        XCTAssertEqual(state.editing, BoardState.newCard)
        XCTAssertEqual(state.editor.draft.title, "half typed")
        state.composerSaving = false
    }

    func testAClosedWindowKeepsEveryKindOfUnsentWordAndNothingElse() {
        let kinds: [(String, (CardWindowModel) -> Void)] = [
            ("message", { $0.message = "x" }),
            ("answer", { $0.answer = "x" }),
            ("check note", { $0.checkNote = "x" }),
            ("outcome", { $0.outcomeNote = "x" }),
            ("line note", {
                $0.noteAt = NoteSpot(path: "a", side: "new", line: 1); $0.noteWords = "x" }),
            ("title", { $0.editor.draft.title = "x" }),
            ("waits on", { $0.editor.draft.blockedBy = "b" }),
        ]
        for (name, type) in kinds {
            let (_, state, client) = desk([card("a")])
            state.openEditor(card("a"), client: client)
            let model = state.cardModel("a")
            type(model!)
            state.closeCard("a")
            XCTAssertNotNil(state.keptModel("a"), name)
            state.openEditor(card("a"), client: client)
            XCTAssertTrue(state.cardModel("a") === model, name)
        }
        let (_, state, client) = desk([card("a")])
        state.openEditor(card("a"), client: client)
        state.closeCard("a")
        XCTAssertNil(state.keptModel("a"), "nothing typed, nothing kept")
        state.openEditor(card("a"), client: client)
        state.cardModel("a")?.message = "x"
        state.closeCard("a", gone: true)
        XCTAssertNil(state.keptModel("a"), "a removed card's words go with it")
    }

    /// A kept message must not bring back an old title over a newer one.
    func testAFormNobodyChangedReadsTheCardAnew() {
        var now = card("a")
        let (windows, state, client) = desk([now])
        state.openEditor(now, client: client)
        state.cardModel("a")?.message = "still here"
        state.closeCard("a")
        now.title = "Renamed"
        now.revision += 1
        // The board has the new title too, as in the app: the window reads it
        // from there as soon as it is laid out, which some Macs do at once.
        client.snapshot.board.cards = [now]
        client.boardFeed.take(client.snapshot)
        state.openEditor(now, client: client)
        windows.windowForTesting("a")?.contentView?.layoutSubtreeIfNeeded()
        XCTAssertEqual(state.cardModel("a")?.editor.draft.title, "Renamed")
        XCTAssertEqual(state.cardModel("a")?.message, "still here")
    }

    func testClosingAllClosesEachCardAndKeepsItsWords() {
        let (windows, state, client) = desk([card("a"), card("b")])
        state.openEditor(card("a"), client: client)
        state.openEditor(card("b"), client: client)
        state.cardModel("b")?.message = "x"
        windows.closeAll()
        XCTAssertTrue(state.openCards.isEmpty)
        XCTAssertEqual(windows.countForTesting, 0)
        XCTAssertNotNil(state.keptModel("b"))
        XCTAssertFalse(windows.isVisiblyOnScreen)
    }

    func testTheKeysOfAWindowItsPopUpAndAStranger() throws {
        let (windows, state, client) = desk([card("a")])
        XCTAssertFalse(windows.owns(nil))
        state.openEditor(card("a"), client: client)
        let window = try XCTUnwrap(windows.windowForTesting("a"))
        XCTAssertTrue(windows.owns(window))
        let popUp = Child(contentRect: NSRect(x: 0, y: 0, width: 50, height: 50),
                          styleMask: [.borderless], backing: .buffered, defer: false)
        popUp.isReleasedWhenClosed = false
        XCTAssertFalse(windows.owns(popUp))
        popUp.over = window
        XCTAssertTrue(windows.owns(popUp))
    }

    /// A pop-up as AppKit makes it, without putting one on the screen.
    private final class Child: NSWindow {
        weak var over: NSWindow?
        override var parent: NSWindow? {
            get { over }
            set { over = newValue }
        }
    }

    func testACardGoneFromTheBoardSaysSo() {
        let (_, _, client) = desk([card("a")])
        let feed = CardSheetFeed(client: client, cardId: "a")
        XCTAssertEqual(feed.presence, .here)
        client.snapshot.board.cards = []
        client.boardFeed.take(client.snapshot)
        XCTAssertEqual(feed.presence, .gone)
        XCTAssertEqual(CardSheetFeed(client: DaemonClient(), cardId: "a").presence, .loading)
    }

    /// Another card's change redraws no window but its own, and a covered
    /// window takes nothing in until it is seen.
    func testAWindowHearsOnlyItsOwnCard() {
        let (_, _, client) = desk([card("a"), card("b")])
        let feed = CardSheetFeed(client: client, cardId: "a")
        var heard = 0
        let bag = feed.objectWillChange.sink { heard += 1 }
        defer { bag.cancel() }
        client.snapshot.board.cards[1].summary = "changed"
        client.boardFeed.take(client.snapshot)
        XCTAssertEqual(heard, 0)
        client.snapshot.board.cards[0].summary = "changed"
        client.boardFeed.take(client.snapshot)
        XCTAssertEqual(feed.card?.summary, "changed")
        feed.isSeen = false
        client.snapshot.board.cards[0].summary = "again"
        client.boardFeed.take(client.snapshot)
        XCTAssertEqual(feed.card?.summary, "changed")
        feed.isSeen = true
        XCTAssertEqual(feed.card?.summary, "again")
    }

    func testEachNewWindowStandsAStepOnInsideTheScreen() {
        let small = NSRect(x: 0, y: 0, width: 1280, height: 720)
        for factor in [1.0, 1.75] as [CGFloat] {
            var last: NSRect?
            for _ in 0..<30 {
                let next = CardWindowPlace.frame(after: last, visible: small, factor: factor)
                XCTAssertTrue(small.insetBy(dx: -1, dy: -1).contains(next), "\(next)")
                last = next
            }
        }
        let wide = NSRect(x: 0, y: 0, width: 2560, height: 1440)
        let first = CardWindowPlace.frame(after: nil, visible: wide, factor: 1)
        XCTAssertEqual(first.size, NSSize(width: CardWindowMetrics.defaultWidth,
                                          height: CardWindowMetrics.defaultHeight))
        let second = CardWindowPlace.frame(after: first, visible: wide, factor: 1)
        XCTAssertEqual(second.minX, first.minX + CardWindowPlace.step)
        XCTAssertEqual(second.minY, first.minY - CardWindowPlace.step)
        XCTAssertEqual(second.size, first.size)
    }
}
