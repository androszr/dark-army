import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The column has one scroll (`plans/2026-12-22-queue-shares-one-scroll.md`):
/// the queue is as tall as its questions, it moves with the team below, every
/// answer wraps, and his chat is never mounted twice. Views mounted in an
/// `NSHostingView` at a fixed size and laid out in the test process.
@MainActor
final class ChiefColumnScrollTests: XCTestCase {
    private let chiefSession = "s-scroll-chief"
    private let leadSession = "s-scroll-lead"
    private let suite = "ChiefColumnScrollTests"
    private var windows: [NSWindow] = []
    private var frames = 0

    override func setUp() async throws {
        try await super.setUp()
        _ = NSApplication.shared
        CommDrafts.defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        CommDrafts.reset()
        MissionTabChoice.shared.selected = "chief"
        MissionTabChoice.shared.flipped = false
        ChiefTeamChoice.shared.chatHere = false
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
        ChiefTeamChoice.shared.chatHere = false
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

    private func settle(_ host: NSView) {
        for _ in 0..<8 {
            host.layoutSubtreeIfNeeded()
            PumpWait.turn(0.02)
        }
        host.layoutSubtreeIfNeeded()
    }

    private func mount<V: View>(_ view: V, width: CGFloat, height: CGFloat) -> NSHostingView<V> {
        let host = NSHostingView(rootView: view)
        host.sizingOptions = []
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: width, height: height),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.setContentSize(NSSize(width: width, height: height))
        window.orderFront(nil)
        windows.append(window)
        settle(host)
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

    private func list(_ asks: [ChiefAsk]) -> ChiefQueueList {
        ChiefQueueList(asks: asks, snoozeChoices: [],
                       onSnooze: { _, _ in "" }, onParts: { _, _ in "" },
                       onOption: { _, _ in "" }, onText: { _, _ in "" },
                       onGroup: { _ in "" }, onChat: { _ in }, onDismiss: { _ in })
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

    private typealias Column = ChiefColumn<AnyView, ChiefQueueList, Probe, AnyView>

    private func column(_ client: DaemonClient, missionShown: Bool,
                        missionOpen: Bool? = nil, team: AnyView? = nil) -> Column {
        ChiefColumn(client: client, missionShown: missionShown,
                    missionOpen: missionOpen ?? missionShown,
                    hasOwnQuestion: false, onOpenChief: {},
                    counts: { AnyView(Color.clear.frame(height: 24)) },
                    asks: { [unowned client] in self.list(client.snapshot.mission.chiefAsks) },
                    chat: { Probe(name: "chat") },
                    team: { team ?? AnyView(Color.clear.frame(height: 700)) })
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

    func testTheQueueHasNoScrollOfItsOwn() {
        for width: CGFloat in [360, 400] {
            let host = mount(list((1...5).map { ask($0) }), width: width, height: 300)
            XCTAssertEqual(all(NSScrollView.self, in: host).count, 0, "at \(width)")
        }
    }

    // MARK: - One scroll

    func testTheQueueAndTheTeamShareOneScroll() throws {
        // His terminal in the middle: the slot is the team.
        MissionTabChoice.shared.flipped = ChiefPlacement.flippedForTerminal(preference: true)
        let asks = (1...5).map { ask($0) }
        for width: CGFloat in [360, 400] {
            for tall: CGFloat in [400, 900] {
                let host = mount(column(client(asks), missionShown: true),
                                 width: width, height: tall)
                let scrolls = all(NSScrollView.self, in: host)
                XCTAssertEqual(scrolls.count, 1, "at \(width)x\(tall)")
                let document = try XCTUnwrap(scrolls.first?.documentView)
                let queue = height(list(asks), width: width)
                XCTAssertEqual(document.frame.height, queue + 1 + 700, accuracy: 4,
                               "at \(width)x\(tall)")
            }
        }
    }

    /// The real tiles in the slot: as tall as they need, under the queue, in
    /// the column's one scroll.
    func testTheFleetTilesMoveWithTheQueueInTheOneScroll() throws {
        MissionTabChoice.shared.flipped = ChiefPlacement.flippedForTerminal(preference: true)
        let asks = (1...5).map { ask($0) }
        let c = client(asks)
        var snap = c.snapshot
        snap.generatedAt += 1
        snap.agents.running = (0..<12).map { i in
            var agent = Agent.stub(sessionId: "s-tile-\(i)")
            agent.nickname = "Agent \(i)"
            agent.startedAt = Double(i + 1)
            return agent
        }
        c.apply(snap, normalized: "scroll-tiles", via: "test")
        let tiles = ChiefTeamPanel(client: c, needsYou: [], sessionCards: [:],
                                   onPress: { _ in }, onShowCard: { _ in }, onJump: { _ in },
                                   onRestartCard: { _ in }, onBringChatHere: {})
        for width: CGFloat in [360, 400] {
            let fleet = height(tiles, width: width)
            XCTAssertGreaterThan(fleet, 12 * 40, "at \(width)")
            let queue = height(list(asks), width: width)
            for tall: CGFloat in [400, 900] {
                let host = mount(column(c, missionShown: true, team: AnyView(tiles)),
                                 width: width, height: tall)
                let scrolls = all(NSScrollView.self, in: host)
                XCTAssertEqual(scrolls.count, 1, "at \(width)x\(tall)")
                let document = try XCTUnwrap(scrolls.first?.documentView)
                XCTAssertEqual(document.frame.height, queue + 1 + fleet, accuracy: 4,
                               "at \(width)x\(tall)")
            }
        }
    }

    /// The footer link is in the one scroll's document, and the wheel over a
    /// tile's words moves the column.
    func testTheWheelOverATilesWordsMovesTheColumnDownToTheFooterLink() throws {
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
        var chatHere = 0
        let tiles = ChiefTeamPanel(client: c, needsYou: [], sessionCards: [:],
                                   onPress: { _ in }, onShowCard: { _ in }, onJump: { _ in },
                                   onRestartCard: { _ in }, onBringChatHere: { chatHere += 1 })
        let host = mount(column(c, missionShown: true, team: AnyView(tiles)),
                         width: 360, height: 400)
        let scroll = try XCTUnwrap(all(NSScrollView.self, in: host).first)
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
        // To the end, and press the link that brings the chat back.
        let document = try XCTUnwrap(scroll.documentView)
        document.scroll(NSPoint(x: 0, y: document.frame.height))
        settle(host)
        let window = try XCTUnwrap(host.window)
        let end = scroll.convert(scroll.bounds, to: nil)
        for type: NSEvent.EventType in [.leftMouseDown, .leftMouseUp] {
            window.sendEvent(try XCTUnwrap(NSEvent.mouseEvent(
                with: type, location: NSPoint(x: end.minX + 40, y: end.minY + 21),
                modifierFlags: [], timestamp: ProcessInfo.processInfo.systemUptime,
                windowNumber: window.windowNumber, context: nil, eventNumber: 0,
                clickCount: 1, pressure: 1)))
        }
        settle(host)
        XCTAssertEqual(chatHere, 1)
    }

    func testTheChatKeepsAUsableHeightUnderALongQueue() throws {
        let asks = (1...5).map { ask($0) }
        for width: CGFloat in [360, 400] {
            for tall: CGFloat in [500, 900] {
                let host = mount(column(client(asks), missionShown: false),
                                 width: width, height: tall)
                let chat = try XCTUnwrap(probe("chat", in: host))
                XCTAssertGreaterThanOrEqual(chat.frame.height,
                                            ChiefColumnRules.chatMinHeight - 1,
                                            "at \(width)x\(tall)")
            }
        }
    }

    func testTheChatFillsTheColumnWithNoQueueAndSurvivesOneArriving() throws {
        let c = client([])
        let host = mount(column(c, missionShown: false), width: 360, height: 900)
        let scroll = try XCTUnwrap(all(NSScrollView.self, in: host).first)
        let chat = try XCTUnwrap(probe("chat", in: host))
        XCTAssertEqual(chat.frame.height, scroll.frame.height, accuracy: 1)
        XCTAssertEqual(try XCTUnwrap(scroll.documentView).frame.height, scroll.frame.height,
                       accuracy: 1)
        feed(c, [ask(1)])
        settle(host)
        let after = try XCTUnwrap(probe("chat", in: host))
        XCTAssertTrue(after === chat, "the chat was rebuilt when a question arrived")
        XCTAssertLessThan(after.frame.height, scroll.frame.height)
        feed(c, [])
        settle(host)
        XCTAssertTrue(try XCTUnwrap(probe("chat", in: host)) === chat)
    }

    func testThePinOutlivesTheDashboardAndNotTheLeave() {
        MissionTabChoice.shared.flipped = ChiefPlacement.flippedForTerminal(preference: true)
        let c = client([])
        let host = mount(column(c, missionShown: true), width: 360, height: 600)
        ChiefTeamChoice.shared.chatHere = true
        settle(host)
        host.rootView = column(c, missionShown: false, missionOpen: true)
        settle(host)
        XCTAssertTrue(ChiefTeamChoice.shared.chatHere, "the dashboard forgot the pin")
        host.rootView = column(c, missionShown: false, missionOpen: false)
        settle(host)
        XCTAssertFalse(ChiefTeamChoice.shared.chatHere)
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
