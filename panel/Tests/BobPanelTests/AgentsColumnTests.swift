import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

enum AgentFixtures {
    /// A Needs you list with one entry for each of these sessions.
    static func needs(_ sessions: [String]) -> NeedsYou {
        NeedsYou(items: sessions.map {
            InboxItem(wire: .question, project: "", title: $0, detail: "",
                      target: .session($0), cardId: "", sessionId: $0)
        })
    }
}

/// The list of agents, drawn (`AgentsColumn.swift`): its presses, its
/// selectable words, Restart and its Undo, and what it keeps.
@MainActor
final class AgentsColumnTests: XCTestCase {
    // MARK: selectable words

    private var windows: [NSWindow] = []
    private var opened: [URL] = []
    private var presses = 0
    private var jumps = 0
    private var cardShows = 0
    private let keptOpen = ChatProseTextView.open
    private let keptWait = ChatProseTextView.clickWait

    override func setUp() async throws {
        try await super.setUp()
        _ = NSApplication.shared
        ChatProseTextView.open = { [unowned self] url in self.opened.append(url) }
        ChatProseTextView.clickWait = { 0.05 }
        ChatProseTextView.showsContextMenu = false
    }

    override func tearDown() async throws {
        for window in windows {
            window.contentView = nil
            window.orderOut(nil)
            window.close()
        }
        windows = []
        ChatProseTextView.open = keptOpen
        ChatProseTextView.clickWait = keptWait
        ChatProseTextView.showsContextMenu = true
        ColumnPress.drop()
        try await super.tearDown()
    }

    private let width: CGFloat = 400
    private let tall: CGFloat = 200
    private nonisolated static let job = "See claude.ai/artifact/abc today"

    private func worker() throws -> AgentTile {
        let s = try JSONDecoder().decode(Snapshot.self, from: Data(#"""
        {"agents":{"running":[{"session_id":"a","nickname":"Ada","can_jump":true,"started_at":10}]},
         "board":{"available":true,"cards":[{"id":"x","title":"\#(Self.job)",
          "column_name":"in_progress","session_id":"a"}]}}
        """#.utf8))
        return try XCTUnwrap(AgentOrder.groups(
            snapshot: s, sessionCards: s.board.cardsBySession(), needs: NeedsYou(items: []))
            .first?.tiles.first)
    }

    private func mount<V: View>(_ view: V, height: CGFloat,
                                quickly: Bool = false) -> NSHostingView<some View> {
        let host = NSHostingView(rootView: view
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top))
        host.sizingOptions = []
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: width, height: height),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.setContentSize(NSSize(width: width, height: height))
        window.orderFront(nil)
        windows.append(window)
        if quickly { rest(host) } else { settle(host) }
        return host
    }

    /// Until the list says the same words in the same places.
    private func rest(_ host: NSView) {
        PumpWait.quiet(host: host) {
            texts(in: host).map { "\($0.string) \($0.convert($0.bounds, to: nil))" }
        }
    }

    private func settle(_ host: NSView) {
        for _ in 0..<8 {
            host.layoutSubtreeIfNeeded()
            PumpWait.turn(0.02)
        }
        host.layoutSubtreeIfNeeded()
    }

    private func mountTile() throws -> (NSView, ChatProseTextView) {
        // A row keeps its icons; a tile shows them under the pointer.
        let view = AgentTileView(tile: try worker(), look: .rows, ticking: false,
                                 onVerb: { [unowned self] verb in
                                     switch verb {
                                     case .open: self.presses += 1
                                     case .card: self.cardShows += 1
                                     case .jump: self.jumps += 1
                                     case .restart: XCTFail("no Restart here")
                                     }
                                 })
        let host = mount(view, height: tall)
        return (host, try words(Self.job, in: host))
    }

    private func texts(in view: NSView) -> [ChatProseTextView] {
        var out: [ChatProseTextView] = []
        if let hit = view as? ChatProseTextView { out.append(hit) }
        for sub in view.subviews { out += texts(in: sub) }
        return out
    }

    private func words(_ string: String, in host: NSView) throws -> ChatProseTextView {
        try XCTUnwrap(texts(in: host).first { $0.string == string }, string)
    }

    private func event(_ type: NSEvent.EventType, _ window: NSWindow, _ point: NSPoint,
                       clicks: Int) -> NSEvent {
        NSEvent.mouseEvent(with: type, location: point, modifierFlags: [],
                           timestamp: ProcessInfo.processInfo.systemUptime,
                           windowNumber: window.windowNumber, context: nil,
                           eventNumber: 0, clickCount: clicks, pressure: 1)!
    }

    private func drain() {
        while NSApp.nextEvent(matching: [.leftMouseUp, .leftMouseDragged], until: Date(),
                              inMode: .default, dequeue: true) != nil {}
    }

    /// One press on a text view, through the view itself.
    private func press(_ view: ChatProseTextView, at point: NSPoint = NSPoint(x: 3, y: 6),
                       dragTo: NSPoint? = nil, clicks: Int = 1) {
        guard let window = view.window else { return XCTFail("no window") }
        let start = view.convert(point, to: nil)
        let end = view.convert(dragTo ?? point, to: nil)
        if dragTo != nil {
            NSApp.postEvent(event(.leftMouseDragged, window, end, clicks: clicks), atStart: false)
        }
        NSApp.postEvent(event(.leftMouseUp, window, end, clicks: clicks), atStart: false)
        view.mouseDown(with: event(.leftMouseDown, window, start, clicks: clicks))
        drain()
    }

    /// A real click through the window.
    private func click(_ host: NSView, at point: NSPoint, onWords: Bool = false) {
        guard let window = host.window else { return XCTFail("no window") }
        if onWords {
            NSApp.postEvent(event(.leftMouseUp, window, point, clicks: 1), atStart: false)
            window.sendEvent(event(.leftMouseDown, window, point, clicks: 1))
        } else {
            window.sendEvent(event(.leftMouseDown, window, point, clicks: 1))
            window.sendEvent(event(.leftMouseUp, window, point, clicks: 1))
        }
        PumpWait.turn(0.05)
        drain()
    }

    private func clickWords(_ view: ChatProseTextView, in host: NSView) {
        click(host, at: view.convert(NSPoint(x: 3, y: 6), to: nil), onWords: true)
    }

    /// The two icons' centres: trailing, in the row's middle.
    private func iconPoint(_ from: CGFloat, _ view: NSView) -> NSPoint {
        let line = view.convert(view.bounds, to: nil)
        return NSPoint(x: width - 8 - from, y: line.midY + 8)
    }

    private func wait() { PumpWait.turn(0.2) }

    private func endTheWait() {
        ColumnPress.settle([])
        PumpWait.turn(0.05)
    }

    func testAPlainClickOnTheJobOpensTheAgentOnce() throws {
        let (host, view) = try mountTile()
        clickWords(view, in: host)
        wait()
        XCTAssertEqual(presses, 1)
        wait()
        XCTAssertEqual(presses, 1)
    }

    func testAPlainClickBesideTheWordsOpensTheAgentOnce() throws {
        let (host, view) = try mountTile()
        let line = view.convert(view.bounds, to: nil)
        XCTAssertLessThan(line.maxX, width - 160, "the words are as wide as the tile")
        click(host, at: NSPoint(x: width - 150, y: line.midY))
        wait()
        XCTAssertEqual(presses, 1)
        // And on the portrait.
        click(host, at: NSPoint(x: 22, y: line.midY + 8))
        wait()
        XCTAssertEqual(presses, 2)
    }

    func testADragSelectsTheWordsAndOpensNothing() throws {
        let (_, view) = try mountTile()
        press(view, dragTo: NSPoint(x: 90, y: 6))
        wait()
        XCTAssertGreaterThan(view.selectedRange().length, 0, "the drag selected nothing")
        let board = NSPasteboard(name: .init("AgentsColumnTests-\(UUID().uuidString)"))
        defer { board.releaseGlobally() }
        let types = view.writablePasteboardTypes
        board.declareTypes(types, owner: nil)
        XCTAssertTrue(view.writeSelection(to: board, types: types))
        XCTAssertFalse((board.string(forType: .string) ?? "").isEmpty)
        XCTAssertEqual(presses, 0)
    }

    func testADoubleClickOpensNothing() throws {
        holdPresses()
        let (_, view) = try mountTile()
        press(view)
        press(view, clicks: 2)
        endTheWait()
        XCTAssertEqual(presses, 0)
    }

    private func holdPresses() { ChatProseTextView.clickWait = { 600 } }

    func testAClickOnALinkOpensItAndNotTheAgent() throws {
        let (_, view) = try mountTile()
        let layout = try XCTUnwrap(view.layoutManager)
        let container = try XCTUnwrap(view.textContainer)
        let range = (view.string as NSString).range(of: "claude.ai/artifact/abc")
        let glyphs = layout.glyphRange(
            forCharacterRange: NSRange(location: range.location + 2, length: 1),
            actualCharacterRange: nil)
        let rect = layout.boundingRect(forGlyphRange: glyphs, in: container)
        press(view, at: NSPoint(x: rect.midX, y: rect.midY))
        wait()
        XCTAssertEqual(opened.map(\.absoluteString), ["https://claude.ai/artifact/abc"])
        XCTAssertEqual(presses, 0)
    }

    func testTheArrowOnlyJumpsAlsoRightAfterAPressOnTheWords() throws {
        holdPresses()
        let (host, view) = try mountTile()
        click(host, at: iconPoint(12, view))
        XCTAssertEqual([presses, jumps, cardShows], [0, 1, 0])
        clickWords(view, in: host)
        click(host, at: iconPoint(12, view))
        endTheWait()
        XCTAssertEqual([presses, jumps, cardShows], [0, 2, 0])
        clickWords(view, in: host)
        click(host, at: iconPoint(36, view))
        endTheWait()
        XCTAssertEqual([presses, jumps, cardShows], [0, 2, 1])
    }

    // MARK: - the list

    private func picture(_ count: Int = 1) -> Snapshot {
        var s = Snapshot()
        s.generatedAt = 1
        s.agents.running = (0..<count).map { i in
            var agent = Agent.stub(sessionId: "s\(i)")
            agent.nickname = "Agent \(i)"
            agent.startedAt = Double(i + 1)
            return agent
        }
        return s
    }

    private func gone(_ working: Bool = false) -> Snapshot {
        var s = picture()
        var card = BoardCard()
        card.id = "g1"
        card.title = "Mend the toy fence"
        card.column = "in_progress"
        card.needsYou = !working
        card.sessionId = working ? "s0" : "tomb"
        s.board.cards = [card]
        return s
    }

    private func column(_ client: DaemonClient, board: BoardState? = nil,
                        state: AgentsColumnState? = nil,
                        presses: LookPresses? = nil, width: CGFloat = 400,
                        overlay: Bool = false,
                        onOpen: @escaping (AgentTile) -> Void = { _ in }) -> AgentsColumn {
        AgentsColumn(client: client, board: board ?? BoardState(), needs: NeedsYou(items: []),
                     sessionCards: client.snapshot.board.cardsBySession(), width: width,
                     overlay: overlay, onOpen: onOpen, onShowCard: { _ in }, onJump: { _ in },
                     state: state ?? AgentsColumnState(),
                     presses: presses ?? LookPresses(seconds: 60))
    }

    private func said(_ host: NSView) -> [String] { texts(in: host).map(\.string) }

    func testANewerPressDropsTheOneStillWaiting() throws {
        holdPresses()
        let client = DaemonClient()
        client.snapshot = picture(2)
        var pressed: [String] = []
        let host = mount(column(client) { pressed.append($0.sessionId) }, height: 500)
        clickWords(try words("Agent 0", in: host), in: host)
        clickWords(try words("Agent 1", in: host), in: host)
        endTheWait()
        XCTAssertEqual(pressed, ["s1"])
        // A redraw that skips the equal tiles still opens the right agent.
        pressed = []
        client.snapshot.generatedAt += 1
        settle(host)
        clickWords(try words("Agent 0", in: host), in: host)
        endTheWait()
        XCTAssertEqual(pressed, ["s0"])
    }

    func testTheListIsNoWiderThanTheColumn() throws {
        let client = DaemonClient()
        client.snapshot = picture(5)
        for width in [300.0, 340, 380, 560] {
            for overlay in [true, false] {
                let size = NSHostingController(rootView: column(
                    client, width: width, overlay: overlay))
                    .sizeThatFits(in: CGSize(width: width, height: 900))
                XCTAssertLessThanOrEqual(size.width, width + 0.5, "at \(width)")
            }
        }
    }

    func testTwoColumnsStandWhereThereIsRoom() throws {
        func rows(_ width: CGFloat) throws -> CGFloat {
            let client = DaemonClient()
            client.snapshot = picture(4)
            let host = NSHostingView(rootView: column(client, width: width)
                .frame(width: width).fixedSize(horizontal: false, vertical: true))
            host.layoutSubtreeIfNeeded()
            return host.fittingSize.height
        }
        let was = PanelPlacement.agentsLook()
        PanelPlacement.saveAgentsLook(.tiles)
        defer { PanelPlacement.saveAgentsLook(was) }
        XCTAssertGreaterThan(try rows(370), try rows(380) + 60)

        // A tile grows to its title's lines and no further, however long it is.
        func height(_ title: String, _ look: AgentsLook = .tiles) throws -> CGFloat {
            var tile = try worker()
            tile.title = title
            let host = NSHostingView(rootView: AgentTileView(tile: tile, look: look, ticking: false)
                .frame(width: 360).fixedSize(horizontal: false, vertical: true))
            host.layoutSubtreeIfNeeded()
            return host.fittingSize.height
        }
        let endless = String(repeating: "a very long title ", count: 20)
        let one = try height("Short"), long = try height(endless)
        XCTAssertGreaterThan(long, one + 8, "a second line")
        XCTAssertLessThan(long, one + 60, "and an end to them")
        XCTAssertEqual(long, try height(endless + endless), accuracy: 1)
        XCTAssertEqual(try height(endless, .rows), try height("Short", .rows), accuracy: 1)
    }

    func testTheChosenLookIsKeptAndAnUnknownOneIsTiles() throws {
        let was = PanelPlacement.agentsLook()
        defer { PanelPlacement.saveAgentsLook(was) }
        PanelPlacement.saveAgentsLook(.rows)
        XCTAssertEqual(PanelPlacement.agentsLook(), .rows)
        var body = try XCTUnwrap(JSONSerialization.jsonObject(
            with: Data(contentsOf: PanelPlacement.path)) as? [String: Any])
        for odd: Any? in ["shelves", 7, nil] {
            body[PanelPlacement.agentsLookKey] = odd
            try JSONSerialization.data(withJSONObject: body).write(to: PanelPlacement.path)
            XCTAssertEqual(PanelPlacement.agentsLook(), .tiles)
        }
    }

    func testTheArrowsStopAtTheEnds() {
        let ids = ["a", "b", "c"]
        XCTAssertEqual(AgentsColumn.next("a", by: 1, in: ids), "b")
        XCTAssertEqual(AgentsColumn.next("a", by: -1, in: ids), "a")
        XCTAssertEqual(AgentsColumn.next("c", by: 1, in: ids), "c")
        XCTAssertEqual(AgentsColumn.next("gone", by: 1, in: ids), "a")
    }

    func testWhatATileOffers() throws {
        XCTAssertEqual(AgentVerb.offered(try worker()), [.open, .jump, .card])
        XCTAssertEqual(AgentVerb.allCases.map(\.title),
                       ["Open", "Jump to terminal", "Open card", "Restart"])
    }

    // MARK: - Restart

    /// The tile's own Restart, pressed through the list.
    private func pressRestart(_ host: NSView, _ list: AgentsColumn) throws {
        let sections = AgentOrder.groups(
            snapshot: list.client.snapshot, sessionCards: list.sessionCards, needs: list.needs)
        let tile = try XCTUnwrap(sections.flatMap(\.tiles).first(where: \.gone))
        list.restart(tile)
        rest(host)
    }

    func testRestartWaitsAndUndoSendsNothing() throws {
        let client = DaemonClient(), state = AgentsColumnState()
        client.snapshot = gone()
        var counted: [UndoAction] = []
        let presses = LookPresses(seconds: 60) { counted.append($0) }
        let list = column(client, state: state, presses: presses)
        let host = mount(list, height: 500, quickly: true)
        try pressRestart(host, list)
        XCTAssertEqual(presses.current?.id, "card:g1:start")
        XCTAssertEqual(presses.current?.words, "Restarting Mend the toy fence")
        presses.undo()
        rest(host)
        XCTAssertNil(presses.current)
        XCTAssertEqual(counted, [.start])
        XCTAssertTrue(state.restarted.isEmpty)
        XCTAssertTrue(state.notes.isEmpty)
    }

    func testACardTakenMeanwhileIsNotStartedAgainAndSaysSo() throws {
        let client = DaemonClient(), state = AgentsColumnState()
        client.snapshot = gone()
        let presses = LookPresses(seconds: 60) { _ in }
        let list = column(client, state: state, presses: presses)
        let host = mount(list, height: 500, quickly: true)
        try pressRestart(host, list)
        client.snapshot = gone(true)
        presses.flush()
        rest(host)
        XCTAssertEqual(state.notes, ["g1": "Mend the toy fence is back"])
    }

    func testAFlushSendsTheStartAndARefusalStaysOnItsTileUntilPutAway() throws {
        let client = DaemonClient(), state = AgentsColumnState(), board = BoardState()
        client.snapshot = gone()
        let presses = LookPresses(seconds: 60) { _ in }
        let list = column(client, board: board, state: state, presses: presses)
        let host = mount(list, height: 500, quickly: true)
        try pressRestart(host, list)
        presses.flush()
        // The client was never started, so the start itself is refused.
        XCTAssertTrue(PumpWait.until(timeout: 5) { !(board.refusals["g1"] ?? "").isEmpty })
        XCTAssertEqual(state.restarted, ["g1"])
        client.snapshot.generatedAt += 1
        rest(host)
        let tile = try XCTUnwrap(AgentOrder.groups(
            snapshot: client.snapshot, sessionCards: [:], needs: NeedsYou(items: []))
            .flatMap(\.tiles).first(where: \.gone))
        XCTAssertEqual(list.refusal(tile), board.refusals["g1"])
        list.putAway(tile)
        XCTAssertEqual(list.refusal(tile), "")
    }

    func testAnotherRefusalOfTheCardIsNotTheLists() throws {
        let client = DaemonClient(), board = BoardState()
        client.snapshot = gone()
        board.refusals["g1"] = "from the board"
        var list = column(client, board: board)
        XCTAssertEqual(list.refusal(AgentTile(id: "card:g1", group: .cards, gone: true,
                                              cardId: "g1")), "")
        // A refused jump says why on its own agent and on no other.
        list.refusals = ["a": "no terminal to open"]
        XCTAssertEqual(list.refusal(AgentTile(id: "a", group: .cards, sessionId: "a")),
                       "no terminal to open")
        XCTAssertEqual(list.refusal(AgentTile(id: "b", group: .cards, sessionId: "b")), "")
    }
}
