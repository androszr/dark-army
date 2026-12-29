import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The column has one scroll (`plans/2026-12-22-queue-shares-one-scroll.md`):
/// the queue is as tall as its questions, it moves with the list below, every
/// answer wraps, and his chat is never mounted twice. Views mounted in an
/// `NSHostingView` at a fixed size and laid out in the test process.
@MainActor
final class ChiefColumnScrollTests: XCTestCase {
    private let chiefSession = "s-scroll-chief"
    private let leadSession = "s-scroll-lead"
    private let suite = "ChiefColumnScrollTests-\(UUID().uuidString)"
    private var windows: [NSWindow] = []
    private var frames = 0

    override func setUp() async throws {
        try await super.setUp()
        _ = NSApplication.shared
        CommDrafts.defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        CommDrafts.reset()
        MissionTabChoice.shared.selected = "chief"
        MissionTabChoice.shared.flipped = false
        MissionTabChoice.shared.chiefSide = .chat
    }

    override func tearDown() async throws {
        for window in windows {
            window.contentView = nil
            window.orderOut(nil)
            window.close()
        }
        windows = []
        MissionTabChoice.shared.selected = ""
        MissionTabChoice.shared.flipped = false
        MissionTabChoice.shared.chiefSide = .chat
        CommDrafts.defaults.removePersistentDomain(forName: suite)
        CommDrafts.defaults = .standard
        CommDrafts.reset()
        try await super.tearDown()
    }

    // MARK: - The harness

    /// A stand-in that takes whatever it is proposed, findable by name.
    private struct Probe: NSViewRepresentable {
        let name: String
        func makeNSView(context: Context) -> NSView {
            let view = NSView()
            view.identifier = NSUserInterfaceItemIdentifier(name)
            return view
        }
        func updateNSView(_ view: NSView, context: Context) {}
    }

    private func all<T: NSView>(_ type: T.Type, in view: NSView) -> [T] {
        var out: [T] = []
        if let hit = view as? T { out.append(hit) }
        for sub in view.subviews { out += all(type, in: sub) }
        return out
    }

    private func probe(_ name: String, in view: NSView) -> NSView? {
        all(NSView.self, in: view).first { $0.identifier?.rawValue == name }
    }

    /// Waits for what is looked for, not for the clock.
    private func shows(_ host: NSView, _ what: String, _ ready: () -> Bool,
                       file: StaticString = #filePath, line: UInt = #line) {
        XCTAssertTrue(PumpWait.until {
            host.layoutSubtreeIfNeeded()
            return ready()
        }, what, file: file, line: line)
    }

    private func settle(_ host: NSView, turns: Int = 8) {
        for _ in 0..<turns {
            host.layoutSubtreeIfNeeded()
            PumpWait.turn(0.02)
        }
        host.layoutSubtreeIfNeeded()
    }

    private func mount<V: View>(_ view: V, width: CGFloat, height: CGFloat,
                                turns: Int = 8) -> NSHostingView<V> {
        let host = NSHostingView(rootView: view)
        host.sizingOptions = []
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: width, height: height),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.setContentSize(NSSize(width: width, height: height))
        window.orderFront(nil)
        windows.append(window)
        settle(host, turns: turns)
        return host
    }

    private func height<V: View>(_ view: V, width: CGFloat) -> CGFloat {
        let host = NSHostingView(rootView: view.frame(width: width)
            .fixedSize(horizontal: false, vertical: true))
        host.layoutSubtreeIfNeeded()
        return host.fittingSize.height
    }

    private func ask(_ i: Int, label: String = "Yes", second: String = "No") -> ChiefAsk {
        ChiefAsk(id: "a\(i)", who: "Lead \(i)", question: "Question number \(i), shall it go ahead?",
                 options: [ChiefAsk.Option(label: label), ChiefAsk.Option(label: second)])
    }

    private func list(_ asks: [ChiefAsk], presses: AskPresses? = nil,
                      desk: ChiefQueueDesk? = nil) -> ChiefQueueList {
        ChiefQueueList(asks: asks, snoozeChoices: [.init(key: "hour", label: "For an hour")],
                       onSnooze: { _, _ in "" }, onDismiss: { _ in "" }, onChat: { _ in },
                       presses: presses ?? AskPresses(), desk: desk ?? ChiefQueueDesk())
    }

    private func mission(_ asks: [ChiefAsk]) -> MissionSection {
        var m = MissionSection(available: true, alive: true, sessionId: leadSession)
        m.tabs = [MissionTab(id: "chief", sessionId: chiefSession, alive: true, chief: true)]
        m.chiefAsks = asks
        return m
    }

    private func feed(_ client: DaemonClient, _ asks: [ChiefAsk]) {
        frames += 1
        var snap = Snapshot()
        snap.generatedAt = Double(frames)
        snap.mission = mission(asks)
        client.apply(snap, normalized: "scroll-\(frames)", via: "test")
    }

    private func client(_ asks: [ChiefAsk]) -> DaemonClient {
        let client = DaemonClient()
        client.context.settings.commChat = true
        feed(client, asks)
        return client
    }

    private typealias Column = ChiefColumn<ChiefQueueList, Probe, AnyView>

    private func column(_ client: DaemonClient, missionShown: Bool,
                        agents: AnyView? = nil, asking: Bool = false,
                        presses: AskPresses? = nil, desk: ChiefQueueDesk? = nil,
                        queued: [ChiefAsk]? = nil) -> Column {
        ChiefColumn(client: client, missionShown: missionShown,
                    hasOwnQuestion: asking, onOpenChief: {},
                    asks: { [unowned client] in
                        self.list(queued ?? client.snapshot.mission.chiefAsks,
                                  presses: presses, desk: desk)
                    },
                    chat: { Probe(name: "chat") },
                    agents: { _, _ in agents ?? AnyView(Color.clear.frame(height: 700)) })
    }

    private func agents(_ client: DaemonClient) -> AgentsColumn {
        AgentsColumn(client: client, board: BoardState(), needs: NeedsYou(items: []),
                     sessionCards: [:], width: 360, onOpen: { _ in }, onShowCard: { _ in },
                     onJump: { _ in }, state: AgentsColumnState(), presses: LookPresses())
    }

    // MARK: - The queue

    func testTheQueueGrowsWithItsQuestionsPastTheOldCap() {
        for width: CGFloat in [360, 400] {
            let one = height(list([ask(1)]), width: width)
            let five = height(list((1...5).map { ask($0) }), width: width)
            XCTAssertGreaterThan(five, one + 100, "at \(width)")
            XCTAssertGreaterThan(five, 220, "at \(width)")
        }
    }

    /// The wheel over a tile's words moves the column.
    func testTheWheelOverATilesWordsMovesTheColumn() throws {
        MissionTabChoice.shared.flipped = ChiefPlacement.flippedForTerminal(preference: true)
        let c = client((1...5).map { ask($0) })
        var snap = c.snapshot
        snap.generatedAt += 1
        snap.agents.running = (0..<12).map { i in
            var agent = Agent.stub(sessionId: "s-tile-\(i)")
            agent.nickname = "Agent \(i)"
            agent.startedAt = Double(i + 1)
            return agent
        }
        c.apply(snap, normalized: "scroll-wheel", via: "test")
        let host = mount(column(c, missionShown: true, agents: AnyView(agents(c))),
                         width: 360, height: 400)
        let scrolls = all(NSScrollView.self, in: host)
        XCTAssertEqual(scrolls.count, 1)
        let scroll = try XCTUnwrap(scrolls.first)
        XCTAssertEqual(try XCTUnwrap(scroll.documentView).frame.height,
                       height(agents(c), width: 360), accuracy: 4)
        let words = try XCTUnwrap(all(ChatProseTextView.self, in: host)
            .first { $0.string == "Agent 0" })
        XCTAssertTrue(words.isDescendant(of: try XCTUnwrap(scroll.documentView)))
        XCTAssertTrue(words.isSelectable)
        let top = scroll.contentView.bounds.minY
        let wheel = try XCTUnwrap(CGEvent(scrollWheelEvent2Source: nil, units: .pixel,
                                          wheelCount: 1, wheel1: -200, wheel2: 0, wheel3: 0))
        words.scrollWheel(with: try XCTUnwrap(NSEvent(cgEvent: wheel)))
        settle(host)
        XCTAssertNotEqual(scroll.contentView.bounds.minY, top, "the column did not move")
    }

    func testTheChatFillsTheColumnWithNoQueueAndSurvivesOneArriving() throws {
        let c = client([])
        let host = mount(column(c, missionShown: false), width: 360, height: 900)
        let chat = try XCTUnwrap(probe("chat", in: host))
        let tall = chat.frame.height
        // All that the head and the switch leave.
        XCTAssertGreaterThan(tall, 900 - 130)
        XCTAssertEqual(all(NSScrollView.self, in: host).count, 0, "his chat is in no scroll")
        feed(c, [ask(1)])
        settle(host)
        let after = try XCTUnwrap(probe("chat", in: host))
        XCTAssertTrue(after === chat, "the chat was rebuilt when a question arrived")
        XCTAssertEqual(after.frame.height, tall, accuracy: 1)
        feed(c, [])
        settle(host)
        XCTAssertTrue(try XCTUnwrap(probe("chat", in: host)) === chat)
    }

    // MARK: - One side at a time

    private func hold(_ one: ChiefAsk, in presses: AskPresses) {
        presses.answer(ChiefQueueRules.card(one, now: Date()), option: 0,
                       from: .queue, byKey: false)
    }

    func testEachSideStandsAloneUnderTheSwitch() throws {
        let asks = [ask(1)]
        let c = client(asks)
        let presses = AskPresses(seconds: 60, send: { _ in ActionResult(ok: true, detail: "") },
                                 snapshot: { c.snapshot }, track: { _, _ in },
                                 countUndo: { _ in })
        hold(asks[0], in: presses)
        let key = Ask.Key.queue(id: "a1")
        let host = mount(column(c, missionShown: false, presses: presses), width: 360, height: 700, turns: 2)
        func onChat() -> Bool { probe("chat", in: host) != nil && presses.awayHeld?.key == key }
        shows(host, "Undo is offered from the hidden side", onChat)
        XCTAssertEqual(all(NSScrollView.self, in: host).count, 0, "no queue on Chat")
        MissionTabChoice.shared.chiefSide = .queue
        shows(host, "the queue's own card holds the Undo, and no chat") {
            probe("chat", in: host) == nil && presses.awayHeld == nil
        }
        XCTAssertEqual(all(NSScrollView.self, in: host).count, 1, "one scroll on Queue")
        MissionTabChoice.shared.chiefSide = .chat
        shows(host, "back on Chat", onChat)
        presses.undo(key)
    }

    private func typedFields(in host: NSView) -> [String] {
        all(NSTextField.self, in: host).filter(\.isEditable).map(\.stringValue)
    }

    func testHalfWrittenAnswersComeBackWithTheQueue() throws {
        let c = client([parts("Green"), ask(2)])
        let desk = ChiefQueueDesk()
        desk.picks["p1"] = [ChiefQueueRules.PartPick(option: 0, text: "half typed")]
        desk.drafts["a2"] = "and this"
        MissionTabChoice.shared.chiefSide = .queue
        let host = mount(column(c, missionShown: false, desk: desk), width: 360, height: 900,
                         turns: 2)
        shows(host, "the typed words") { typedFields(in: host).contains("half typed") }
        MissionTabChoice.shared.chiefSide = .chat
        shows(host, "the chat") { probe("chat", in: host) != nil }
        MissionTabChoice.shared.chiefSide = .queue
        shows(host, "the part's words were lost") { typedFields(in: host).contains("half typed") }
        XCTAssertEqual(desk.drafts["a2"], "and this")
        feed(c, [])
        shows(host, "kept after the items left") { desk.drafts.isEmpty && desk.picks.isEmpty }
    }

    func testALongQuestionOfHisLeavesTheSwitchOnScreen() throws {
        defer { DemoWindow.stopAccessibility() }
        let many = (1...22).map { i -> ChiefAsk in
            var one = ask(i)
            if i > 12 { one.snoozedUntil = Date().timeIntervalSince1970 + 3_600 }
            return one
        }
        let c = client(many)
        var mine = Agent.stub(sessionId: chiefSession)
        mine.askNote = String(repeating: "Shall the station stay green? ", count: 80)
        var snap = c.snapshot
        snap.generatedAt += 1
        snap.agents.waiting = [mine]
        c.apply(snap, normalized: "scroll-long", via: "test")
        let width: CGFloat = 260, tall: CGFloat = 550
        let window = DemoWindow(size: NSSize(width: width, height: tall)) {
            // The switch counts the wire's; drawing them all proves nothing.
            self.column(c, missionShown: false, asking: true, queued: [many[0]])
        }
        defer { window.close() }
        XCTAssertTrue(window.rest())
        let chat = try XCTUnwrap(probe("chat", in: window.host))
        XCTAssertGreaterThanOrEqual(chat.frame.height, 200)
        func count(_ match: (String) -> Bool) -> Int {
            buttons(in: window).filter { match($0.label) }.count
        }
        for side: ChiefSide in [.chat, .queue] {
            MissionTabChoice.shared.chiefSide = side
            XCTAssertTrue(window.rest { (probe("chat", in: window.host) != nil) == (side == .chat) })
            let all = buttons(in: window)
            for name in ["Queue", "Chat"] {
                let frame = try XCTUnwrap(all.first { $0.label.hasPrefix(name) }?.frame, name)
                XCTAssertTrue(CGRect(x: 0, y: 0, width: width, height: tall).contains(frame),
                              "\(name) left the window at \(frame)")
            }
            XCTAssertEqual(count { $0 == ChiefOwnQuestionRules.openLabel }, 1,
                           "his question on \(side)")
        }
    }

    // MARK: - Answers wrap

    func testALongAnswerIsTallerThanAShortOne() {
        let long = String(repeating: "word ", count: 30)
        XCTAssertEqual(long.count, 150)
        let short = "Short word"
        for width: CGFloat in [360, 400] {
            // The recommended answer, then a plain one.
            XCTAssertGreaterThan(height(list([ask(1, label: long)]), width: width),
                                 height(list([ask(1, label: short)]), width: width) + 10,
                                 "recommended at \(width)")
            XCTAssertGreaterThan(height(list([ask(1, second: long)]), width: width),
                                 height(list([ask(1, second: short)]), width: width) + 10,
                                 "plain at \(width)")
            XCTAssertGreaterThan(height(list([parts(long)]), width: width),
                                 height(list([parts(short)]), width: width) + 10,
                                 "part at \(width)")
        }
        // Several questions at once, in the narrowest column and a short
        // window: every button keeps the height of its words.
        MissionTabChoice.shared.chiefSide = .queue
        defer { DemoWindow.stopAccessibility() }
        for width in [WindowLayout.columnSqueezed, WindowLayout.columnMin] {
            for more in ["", " The little station stays closed until every train is counted twice."] {
                let options = (1...4).flatMap { i in ["Keep", "Drop"].map {
                    LookOption(id: "\(i)\($0)", label: "\($0) plan \(i) as it is",
                               detail: "\($0) \(i): it takes an afternoon." + more,
                               recommended: false)
                } }
                let client = client((1...4).map { severalAsks($0, options) })
                let window = DemoWindow(size: NSSize(width: width, height: 400)) {
                    self.column(client, missionShown: false)
                }
                window.settle(0.4)
                window.answersAreWhole(options, select: true, "\(width), \(more.count) more letters")
                window.close()
            }
        }
    }

    /// One that waits, one that spends, and two suggestions of one agent.
    private func severalAsks(_ i: Int, _ options: [LookOption]) -> ChiefAsk {
        var one = ask(i)
        one.about = "The toy station is half built."
        one.at = Date().timeIntervalSince1970 - 300
        one.lane = ["blocking", "risky", "next", "next"][i - 1]
        one.group = i > 2 ? "Hex" : "Lead \(i)"
        one.groupLabel = one.group
        one.groupBulk = i > 2
        one.expiresAt = i > 2 ? Date().timeIntervalSince1970 + 7_200 : 0
        one.options = options.filter { $0.id.hasPrefix("\(i)") }
            .map { ChiefAsk.Option(label: $0.label, detail: $0.detail) }
        return one
    }

    private func parts(_ label: String) -> ChiefAsk {
        let json = """
            {"header": "One", "question": "Which?",
             "options": [{"label": "\(label)"}, {"label": "Other one"}]}
            """
        let part = try! JSONDecoder().decode(ChiefAskPart.self, from: Data(json.utf8))
        return ChiefAsk(id: "p1", who: "Lead", question: "Which?", questions: [part])
    }

    // MARK: - His chat once

    private func composers(in host: NSView) -> [CyberNSTextView] {
        all(CyberNSTextView.self, in: host)
    }

    func testACoveredColumnDoesNotMountHisChatAndTheDraftComesBack() {
        CommDrafts.set(chiefSession, "half typed")
        let c = client([])
        let host = mount(MissionTerminalColumn(client: c, covered: true), width: 700, height: 600)
        XCTAssertTrue(composers(in: host).isEmpty)
        host.rootView = MissionTerminalColumn(client: c, covered: false)
        settle(host)
        XCTAssertEqual(composers(in: host).map(\.string), ["half typed"])
        host.rootView = MissionTerminalColumn(client: c, covered: true)
        settle(host)
        XCTAssertTrue(composers(in: host).isEmpty)
    }

    func testALeadsChatIsUntouchedByTheCover() {
        MissionTabChoice.shared.selected = ""
        CommDrafts.set(leadSession, "for the lead")
        let host = mount(MissionTerminalColumn(client: client([]), covered: true),
                         width: 700, height: 600)
        XCTAssertEqual(composers(in: host).map(\.string), ["for the lead"])
    }
}
