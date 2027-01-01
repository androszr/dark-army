import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The chat holds still under a reader who has scrolled up
/// (`plans/2026-12-22-chat-holds-still.md`).
///
/// The pane is hosted in a real window of this process and scrolled with real
/// wheel events handed straight to its scroll view, so nothing on the screen
/// moves. A message is found by the tag its words start with, and its place is
/// its top measured from the top of the window: what the reader sees. Every
/// run-loop turn is sampled after the frame is committed, not only the last.
@MainActor
final class ChatHoldsStillTests: XCTestCase {
    private let session = "comm-holds-still"
    private var suite = ""
    private var windows: [NSWindow] = []
    private var frames = 0
    private var observer: CFRunLoopObserver?
    private var now: Double = 0
    /// The time the messages carry: noon yesterday, so no check depends on
    /// the hour it runs. The app's own clock comparisons keep the real `now`.
    private var said: Double = 0

    override func setUp() async throws {
        try await super.setUp()
        _ = NSApplication.shared
        suite = "comm-holds-\(UUID().uuidString)"
        CommDrafts.defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        CommDrafts.reset()
        now = Date().timeIntervalSince1970
        said = try yesterday(hour: 12, minute: 0)
    }

    private func yesterday(hour: Int, minute: Int) throws -> Double {
        let calendar = Calendar.current
        let day = try XCTUnwrap(calendar.date(byAdding: .day, value: -1, to: Date()))
        return try XCTUnwrap(calendar.date(bySettingHour: hour, minute: minute,
                                           second: 0, of: day)).timeIntervalSince1970
    }

    override func tearDown() async throws {
        if let observer { CFRunLoopRemoveObserver(CFRunLoopGetMain(), observer, .commonModes) }
        observer = nil
        for window in windows {
            window.contentView = nil
            window.orderOut(nil)
            window.close()
        }
        windows = []
        CommChatFeed.shared.forget(session)
        CommChatFeed.shared.forget(session + "-other")
        CommDrafts.defaults.removePersistentDomain(forName: suite)
        CommDrafts.defaults = .standard
        CommDrafts.reset()
        try await super.tearDown()
    }

    // MARK: - The conversation

    private func words(_ i: Int) -> String {
        let line = "The part under review is read again here, in plain words, so the row has height."
        return "M\(i). " + Array(repeating: line, count: 1 + (i * 7) % 5).joined(separator: "\n\n")
    }

    /// `count` bubbles, the person and the agent by turns, of mixed height.
    private func turns(_ count: Int) -> [CommChat.Turn] {
        (0..<count).map { i in
            CommChat.Turn(seq: i, kind: i % 2 == 0 ? "user" : "agent",
                          ts: said - 4000 + Double(i), text: words(i))
        }
    }

    private func adopt(_ turns: [CommChat.Turn]) {
        CommChatFeed.shared.adopt(turns: turns, session: session)
    }

    // MARK: - The hosted pane

    /// What a test changes above the pane: a bar or a queued question.
    private final class Above: ObservableObject {
        @Published var height: CGFloat = 0
        /// The height something takes from below.
        @Published var below: CGFloat = 0
        /// Another conversation chosen in the same pane.
        @Published var session: String?
    }

    private struct Hosted: View {
        @ObservedObject var above: Above
        let client: DaemonClient
        let session: String
        let chief: Bool
        private var pane: MissionChatPane {
            MissionChatPane(session: above.session ?? session, client: client, status: "ready",
                            name: "Holds", canSend: true, chips: false, chief: chief)
        }
        var body: some View {
            VStack(spacing: 0) {
                Color.clear.frame(height: above.height)
                pane
                Color.clear.frame(height: above.below)
            }
        }
    }

    private struct Chat {
        let client: DaemonClient
        let host: NSView
        let above: Above
        let scroll: NSScrollView
        let window: NSWindow
    }

    private func agent(running: Bool) -> Agent {
        var a = Agent.stub(sessionId: session)
        a.nickname = "Holds"
        a.canTerminalInput = true
        a.startedAt = now - 5000
        return a
    }

    private func feed(_ client: DaemonClient, running: Bool,
                      questions: [AgentQuestion] = [], compacting: Double = 0) {
        frames += 1
        var snap = Snapshot()
        snap.generatedAt = Double(frames)
        var row = agent(running: running)
        row.questions = questions
        row.compactingSince = compacting
        if running { snap.agents.running = [row] } else { snap.agents.sleeping = [row] }
        client.apply(snap, normalized: "holds-\(frames)", via: "test")
    }

    private func all<T: NSView>(_ type: T.Type, in view: NSView) -> [T] {
        var out: [T] = []
        if let hit = view as? T { out.append(hit) }
        for sub in view.subviews { out += all(type, in: sub) }
        return out
    }

    private func chatScroll(in view: NSView) -> NSScrollView? {
        all(NSScrollView.self, in: view).max {
            ($0.documentView?.frame.height ?? 0) < ($1.documentView?.frame.height ?? 0)
        }
    }

    private func settle(_ host: NSView, _ turns: Int = 12) {
        for _ in 0..<turns {
            host.layoutSubtreeIfNeeded()
            host.window?.displayIfNeeded()
            PumpWait.turn(0.02)
        }
    }

    private func mount<V: View>(_ view: V, width: CGFloat = 900, height: CGFloat = 640) -> (NSHostingView<V>, NSWindow) {
        let host = NSHostingView(rootView: view)
        host.sizingOptions = []
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: width, height: height),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.setContentSize(NSSize(width: width, height: height))
        window.orderFront(nil)
        windows.append(window)
        return (host, window)
    }

    private func open(_ count: Int = 45, running: Bool = false, chief: Bool = false) -> Chat {
        let client = DaemonClient()
        feed(client, running: running)
        adopt(turns(count))
        let above = Above()
        let (host, window) = mount(Hosted(above: above, client: client, session: session,
                                          chief: chief))
        XCTAssertTrue(PumpWait.until {
            host.layoutSubtreeIfNeeded()
            return (self.chatScroll(in: host)?.documentView?.frame.height ?? 0) > 900
        }, "the hosted chat never drew its conversation")
        settle(host, 25)
        return Chat(client: client, host: host, above: above,
                    scroll: chatScroll(in: host)!, window: window)
    }

    // MARK: - Reading the screen

    /// Where following rests: the foot row on the lower edge, the column's
    /// 14 pt of padding below it.
    private static let resting: CGFloat = 15

    private func gap(_ scroll: NSScrollView) -> CGFloat {
        (scroll.documentView?.frame.height ?? 0)
            - (scroll.contentView.bounds.origin.y + scroll.contentView.bounds.height)
    }

    /// A wheel turn handed to the scroll view itself. Positive reads back.
    private func wheel(_ chat: Chat, _ dy: CGFloat) {
        var left = dy
        while abs(left) > 0.5 {
            let step = max(-60, min(60, left))
            left -= step
            guard let cg = CGEvent(scrollWheelEvent2Source: nil, units: .pixel, wheelCount: 1,
                                   wheel1: Int32(step), wheel2: 0, wheel3: 0),
                  let event = NSEvent(cgEvent: cg) else { return XCTFail("no wheel event") }
            chat.scroll.scrollWheel(with: event)
            PumpWait.turn(0.005)
        }
    }

    private func stand(_ chat: Chat, at y: CGFloat) {
        let clip = chat.scroll.contentView
        clip.scroll(to: NSPoint(x: clip.bounds.origin.x, y: y))
        chat.scroll.reflectScrolledClipView(clip)
        settle(chat.host, 3)
    }

    private func scrollUp(_ chat: Chat, _ dy: CGFloat = 900) {
        let before = gap(chat.scroll)
        wheel(chat, dy)
        settle(chat.host, 20)
        XCTAssertGreaterThan(gap(chat.scroll), before + dy / 2, "the wheel did not move the chat")
    }

    private func texts(_ chat: Chat) -> [NSTextView] {
        all(NSTextView.self, in: chat.scroll).filter { $0.string.hasPrefix("M") }
    }

    private func top(of view: NSView, in window: NSWindow) -> CGFloat {
        window.contentView!.frame.height - view.convert(view.bounds, to: nil).maxY
    }

    private func scrollTop(_ chat: Chat) -> CGFloat { top(of: chat.scroll, in: chat.window) }

    private func tag(_ text: String) -> String { String(text.prefix(while: { $0 != " " })) }

    /// The first message wholly below the top of the chat: what is being read.
    private func anchor(_ chat: Chat) -> (tag: String, y: CGFloat) {
        let ceiling = scrollTop(chat)
        let rows = texts(chat).map { (tag: tag($0.string), y: top(of: $0, in: chat.window)) }
            .filter { $0.y >= ceiling }
            .sorted { $0.y < $1.y }
        guard let first = rows.first else {
            XCTFail("no message on screen")
            return ("", 0)
        }
        return first
    }

    private func place(_ tag: String, _ chat: Chat) -> CGFloat? {
        texts(chat).first { self.tag($0.string) == tag }.map { top(of: $0, in: chat.window) }
    }

    /// Run `change` and report the furthest the anchor was ever seen from
    /// where it stood, over every committed frame and at the end.
    private func moved(_ chat: Chat, _ change: () -> Void) -> CGFloat {
        let held = anchor(chat)
        var worst: CGFloat = 0
        let sample = { [unowned self] in
            MainActor.assumeIsolated {
                let y = self.place(held.tag, chat)
                worst = max(worst, y.map { abs($0 - held.y) } ?? 10_000)
            }
        }
        let watch = CFRunLoopObserverCreateWithHandler(
            nil, CFRunLoopActivity.beforeWaiting.rawValue, true, 3_000_000) { _, _ in sample() }
        CFRunLoopAddObserver(CFRunLoopGetMain(), watch, .commonModes)
        observer = watch
        change()
        settle(chat.host, 30)
        CFRunLoopRemoveObserver(CFRunLoopGetMain(), watch, .commonModes)
        observer = nil
        sample()
        return worst
    }

    private func assertHolds(_ chat: Chat, _ what: String, file: StaticString = #filePath,
                             line: UInt = #line, _ change: () -> Void) {
        let by = moved(chat, change)
        print("HOLDS \(what): moved \(by) pt")
        XCTAssertLessThanOrEqual(by, 1, "\(what): the words moved \(by) pt", file: file, line: line)
    }

    private func assertFollows(_ chat: Chat, _ what: String, file: StaticString = #filePath,
                               line: UInt = #line, _ change: () -> Void) {
        change()
        settle(chat.host, 40)
        atNewest(chat.scroll, what, file: file, line: line)
    }

    /// The chat rests at its newest. Asked until it is true, so a slow
    /// machine still finishing the scroll is not called short of it.
    private func atNewest(_ scroll: NSScrollView, _ what: String,
                          file: StaticString = #filePath, line: UInt = #line) {
        _ = PumpWait.until { self.gap(scroll) <= Self.resting }
        let left = gap(scroll)
        XCTAssertLessThanOrEqual(left, Self.resting, "\(what): \(left) pt short of the newest",
                                 file: file, line: line)
    }

    // MARK: - The changes

    private func plus(_ turns: [CommChat.Turn], _ count: Int, kind: String = "agent") -> [CommChat.Turn] {
        var out = turns
        for _ in 0..<count {
            let seq = (out.last?.seq ?? -1) + 1
            out.append(CommChat.Turn(seq: seq, kind: kind, ts: said + Double(seq),
                                     text: words(seq)))
        }
        return out
    }

    private func grown(_ turns: [CommChat.Turn]) -> [CommChat.Turn] {
        var out = turns
        out[out.count - 1].text += "\n\n" + String(repeating: "More of the reply. ", count: 40)
        return out
    }

    // MARK: - Holds

    func testANewMessageLeavesTheWordsWhereTheyAre() {
        let chat = open()
        scrollUp(chat)
        assertHolds(chat, "a new message") { adopt(plus(turns(45), 1)) }
        assertHolds(chat, "ten in a row") {
            for n in 2...11 {
                adopt(plus(turns(45), n))
                settle(chat.host, 3)
            }
        }
    }

    func testAGrowingReplyLeavesTheWordsWhereTheyAre() {
        let chat = open()
        scrollUp(chat)
        var list = turns(45)
        assertHolds(chat, "a growing reply") {
            for _ in 0..<5 {
                list = grown(list)
                adopt(list)
                settle(chat.host, 3)
            }
        }
    }

    func testToolStepsAndTheirReceiptLeaveTheWordsWhereTheyAre() {
        let chat = open(45, running: true)
        scrollUp(chat)
        var list = turns(45)
        assertHolds(chat, "steps and a receipt") {
            for i in 0..<4 {
                list.append(CommChat.Turn(seq: 45 + i, kind: "tool", ts: said + Double(i),
                                          text: "", tool: "Read", brief: "File\(i).swift"))
                adopt(list)
                settle(chat.host, 3)
            }
            adopt(plus(list, 1))
            feed(chat.client, running: false)
        }
    }

    func testACardLeavesTheWordsWhereTheyAre() throws {
        let chat = open()
        scrollUp(chat)
        let shape = try XCTUnwrap(CommChat.shape(fromJSON: [
            "kind": "milestone", "title": "Built", "body": "The part is built and checked.",
        ]))
        var list = turns(45)
        list.append(CommChat.Turn(seq: 45, kind: "agent", ts: said, text: words(45), shape: shape))
        assertHolds(chat, "a card") { adopt(list) }
    }

    func testANameLongerThanItsCodeLeavesTheWordsWhereTheyAre() {
        let chat = open()
        var list = turns(45)
        for i in list.indices { list[i].text += "\n\nStart 3c4112cd and 3c4112cd." }
        adopt(list)
        settle(chat.host, 30)
        scrollUp(chat)
        let name = String(repeating: "A much longer card name ", count: 2) + "here"
        for i in list.indices {
            list[i].names = [CommChat.NameRef(code: "3c4112cd", kind: "card",
                                              id: "full", name: name)]
        }
        assertHolds(chat, "names arriving") { adopt(list) }
        XCTAssertTrue(texts(chat).contains { $0.string.contains("A much longer card name") },
                      "the names never drew")
    }

    /// A picture the person sent, above the reader, finishes loading: its
    /// slot held its height from the first frame, so nothing moves.
    func testAPictureLoadingAboveTheReaderLeavesTheWordsWhereTheyAre() throws {
        let base = FileManager.default.temporaryDirectory
            .appendingPathComponent("chat-holds-\(UUID().uuidString)", isDirectory: true)
            .resolvingSymlinksInPath()
        let folder = base.appendingPathComponent(".dark-army/attachments/0a1b2c3d-4e5f",
                                                 isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let path = folder.appendingPathComponent("shot.png").path
        let rep = try XCTUnwrap(NSBitmapImageRep(
            bitmapDataPlanes: nil, pixelsWide: 500, pixelsHigh: 400, bitsPerSample: 8,
            samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
            colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0))
        try XCTUnwrap(rep.representation(using: .png, properties: [:]))
            .write(to: URL(fileURLWithPath: path))
        let savedDir = CardAttachments.dir
        CardAttachments.dir = folder.deletingLastPathComponent()
        var closed = true
        var waiting = 0
        CommSentPicture.beforeLoad = {
            waiting += 1
            while closed && !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 10_000_000)
            }
        }
        defer {
            closed = false
            CommSentPicture.beforeLoad = nil
            CardAttachments.dir = savedDir
            try? FileManager.default.removeItem(at: base)
        }

        let chat = open()
        var list = turns(45)
        list[30].text = path + " " + words(30)
        adopt(list)
        settle(chat.host, 20)
        // Bring the picture's message on screen, so its row is drawn and its
        // load is waiting, then read on until it is above the reader.
        for _ in 0..<40 where (place("M30.", chat) ?? -10_000) < scrollTop(chat) {
            wheel(chat, 200)
            settle(chat.host, 4)
        }
        for _ in 0..<40 where (place("M30.", chat) ?? -10_000) > scrollTop(chat) - 60 {
            wheel(chat, -120)
            settle(chat.host, 4)
        }
        settle(chat.host, 20)
        XCTAssertLessThan(place("M30.", chat) ?? -10_000, scrollTop(chat),
                          "the picture's message is not above the reader")
        XCTAssertGreaterThan(waiting, 0, "the picture never began to load")
        XCTAssertFalse(CommSentPicture.isMade(path))
        let height = chat.scroll.documentView?.frame.height ?? 0

        assertHolds(chat, "a picture loading above") {
            closed = false
            XCTAssertTrue(PumpWait.until { CommSentPicture.isMade(path) },
                          "the picture never loaded")
        }
        XCTAssertEqual(chat.scroll.documentView?.frame.height ?? 0, height, accuracy: 1,
                       "the conversation changed height as the picture loaded")
    }

    func testTheWorkingLineComingAndGoingLeavesTheWordsWhereTheyAre() {
        let chat = open()
        scrollUp(chat)
        var heights: [CGFloat] = []
        assertHolds(chat, "the working line") {
            // Nothing, working, both lines, compacting alone, a start past the
            // limit, nothing.
            for (running, since) in [(false, 0.0), (true, 0.0), (true, now), (false, now),
                                     (true, now - 301), (false, 0.0)] {
                feed(chat.client, running: running, compacting: since)
                settle(chat.host, 8)
                heights.append(chatScroll(in: chat.host)?.documentView?.frame.height ?? 0)
            }
        }
        // Mid-turn the compacting line stands under the working line, and it
        // stands alone under an idle agent, adding the same room either way.
        XCTAssertGreaterThan(heights[2], heights[1] + 10)
        XCTAssertGreaterThan(heights[3], heights[0] + 10)
        XCTAssertEqual(heights[2] - heights[1], heights[3] - heights[0], accuracy: 2)
        XCTAssertEqual(heights[4], heights[1], accuracy: 1)
    }

    func testAfterShowEarlierANewMessageLeavesTheWordsWhereTheyAre() throws {
        let chat = open(75)
        // To the top: nothing loads by itself there.
        wheel(chat, 60_000)
        settle(chat.host, 30)
        XCTAssertNotNil(place("M45.", chat), "the chat does not open on its newest 30")
        XCTAssertNil(place("M44.", chat), "older messages loaded without a press")
        assertHolds(chat, "Load more") { pressLoadMore(chat) }
        XCTAssertNotNil(place("M15.", chat), "the press did not load 30 older messages")
        XCTAssertNil(place("M14.", chat), "the press loaded more than 30")
        wheel(chat, -300)
        settle(chat.host, 20)
        assertHolds(chat, "after Load more") { adopt(plus(turns(75), 1)) }
    }

    func testABarAboveTheChatMovesTheInnerScrollNotTheWords() {
        let chat = open()
        scrollUp(chat)
        assertHolds(chat, "a bar above") { chat.above.height = 26 }
        assertHolds(chat, "the bar going") { chat.above.height = 0 }
    }

    func testThePhaseBarGoingLeavesTheWordsWhereTheyAre() throws {
        let chat = open(45, chief: true)
        scrollUp(chat)
        let question = try JSONDecoder().decode(AgentQuestion.self, from: Data(
            #"{"id": "q", "text": "Which one?", "options": ["One", "Two"]}"#.utf8))
        // His chat drops the phase bar above the conversation while he asks.
        assertHolds(chat, "a question in his chat") {
            feed(chat.client, running: false, questions: [question])
        }
    }

    func testTheLinkStripComingAndGoingLeavesTheWordsWhereTheyAre() {
        let chat = open()
        scrollUp(chat)
        assertHolds(chat, "the link strip") {
            CommChatFeed.shared.adoptLink(down: true, session: session)
        }
        assertHolds(chat, "the link coming back") {
            CommChatFeed.shared.adoptLink(down: false, session: session)
            PumpWait.turn(CommChat.linkBackHold + 0.3)
        }
    }

    /// The column on the dashboard: his own question arriving above the
    /// switch moves the chat's own scroll, never the words.
    func testAQueuedQuestionAboveTheColumnsChatLeavesTheWordsWhereTheyAre() throws {
        MissionTabChoice.shared.selected = "chief"
        MissionTabChoice.shared.flipped = false
        MissionTabChoice.shared.chiefSide = .chat
        defer { MissionTabChoice.shared.selected = "" }
        let client = DaemonClient()
        client.context.settings.commChat = true
        feed(client, running: false)
        adopt(turns(45))
        let above = Above()
        let session = self.session
        let column = ChiefColumn<AnyView, AnyView, AnyView>(
            client: client, missionShown: false,
            hasOwnQuestion: true, onOpenChief: {},
            asks: { AnyView(Color.clear) },
            chat: { AnyView(MissionChatPane(session: session, client: client, status: "ready",
                                            name: "Holds", canSend: true, chips: false)) },
            agents: { _, _ in AnyView(Color.clear.frame(height: 100)) })
        let (host, window) = mount(column, width: 400, height: 900)
        XCTAssertTrue(PumpWait.until {
            host.layoutSubtreeIfNeeded()
            return (self.chatScroll(in: host)?.documentView?.frame.height ?? 0) > 900
        }, "the column never drew the chat")
        settle(host, 25)
        let scroll = chatScroll(in: host)!
        let chat = Chat(client: client, host: host, above: above, scroll: scroll, window: window)
        scrollUp(chat)
        assertHolds(chat, "his own question") {
            var mine = Agent.stub(sessionId: "s-own")
            mine.askNote = "Shall the station be green?"
            var picture = client.snapshot
            picture.mission.tabs = [MissionTab(id: "chief", sessionId: "s-own",
                                               alive: true, chief: true)]
            picture.agents.waiting = [mine]
            picture.generatedAt += 1
            client.snapshot = picture
        }
        XCTAssertTrue(chatScroll(in: host) === scroll, "the chat was rebuilt")
    }

    /// The field growing to its last line, made large and small again, and
    /// folding what stands above it: a reader up in the chat keeps the words
    /// they read, one at the end keeps the last.
    func testTheFieldChangingItsHeightMovesNoWords() throws {
        for scrolledUp in [true, false] {
            let chat = open(chief: true)
            defer { CommDrafts.set(session, "") }
            if scrolledUp { scrollUp(chat) }
            let field = try XCTUnwrap(all(CyberNSTextView.self, in: chat.host).first)
            func check(_ what: String, _ change: () -> Void) {
                if scrolledUp { assertHolds(chat, what, change) }
                else { assertFollows(chat, what, change) }
            }
            XCTAssertTrue(chat.window.makeFirstResponder(field))
            settle(chat.host)
            check("the first letter") {
                field.insertText("a", replacementRange: field.selectedRange())
            }
            check("fourteen lines") {
                for _ in 0..<13 { field.insertText("\na", replacementRange: field.selectedRange()) }
            }
            check("large") { MessageFieldFocus.shared.expand() }
            check("small again") { MessageFieldFocus.shared.expand() }
        }
    }

    // MARK: - The button

    /// SwiftUI builds its accessibility tree only for a client that asked
    /// (`AnswerBarRedrawTests`' way of asking).
    private static let enhanced = NSAccessibility.Attribute(rawValue: "AXEnhancedUserInterface")

    private func button(_ chat: Chat) -> AnyObject? {
        element(chat, Self.isNewest)
    }

    private func pressLoadMore(_ chat: Chat, file: StaticString = #filePath,
                               line: UInt = #line) {
        XCTAssertTrue(PumpWait.until {
            self.element(chat) { $0 == "Load more" }?.accessibilityPerformPress?() == true
        }, "no Load more to press", file: file, line: line)
        settle(chat.host, 30)
    }

    private func element(_ chat: Chat, _ matches: (String) -> Bool) -> AnyObject? {
        if NSApp.accessibilityAttributeValue(Self.enhanced) as? Bool != true {
            NSApp.accessibilitySetValue(true, forAttribute: Self.enhanced)
            addTeardownBlock { @MainActor in
                NSApp.accessibilitySetValue(false, forAttribute: Self.enhanced)
            }
            PumpWait.turn(0.5)
        }
        var queue: [AnyObject] = [chat.host]
        var seen = 0
        while !queue.isEmpty, seen < 20_000 {
            let element = queue.removeFirst()
            seen += 1
            if matches(spoken(element)) { return element }
            queue += (element.accessibilityChildren?() ?? nil ?? []).map { $0 as AnyObject }
        }
        return nil
    }

    private static func isNewest(_ words: String) -> Bool {
        words.hasSuffix("go to it") || words.hasSuffix("go to them")
            || words == "Go to the newest messages"
    }

    /// What an element says. Asked untyped: some elements answer with an
    /// attributed string where a plain one is declared.
    private func spoken(_ element: AnyObject) -> String {
        for name in ["accessibilityLabel", "accessibilityTitle"] {
            guard let object = element as? NSObject,
                  object.responds(to: NSSelectorFromString(name)),
                  let said = object.perform(NSSelectorFromString(name))?.takeUnretainedValue()
            else { continue }
            let words = (said as? NSAttributedString)?.string ?? (said as? String) ?? ""
            if !words.isEmpty { return words }
        }
        return ""
    }

    private func label(_ chat: Chat) -> String {
        button(chat).map(spoken) ?? ""
    }

    func testTheButtonCountsTakesNoHeightAndOnePressGoesToTheNewest() {
        let chat = open()
        XCTAssertNil(button(chat), "no button at the bottom")
        let height = chat.scroll.frame.height
        scrollUp(chat)
        let read = anchor(chat)
        XCTAssertTrue(PumpWait.until { self.label(chat) == "Go to the newest messages" },
                      "no plain button: \(label(chat))")
        XCTAssertEqual(chat.scroll.frame.height, height, "the button took height from the chat")
        XCTAssertEqual(place(read.tag, chat) ?? -10_000, read.y, accuracy: 1,
                       "the button moved the words")
        adopt(plus(turns(45), 2))
        XCTAssertTrue(PumpWait.until { self.label(chat) == "2 new messages, go to them" },
                      "the count: \(label(chat))")
        XCTAssertEqual(chat.scroll.frame.height, height)
        XCTAssertTrue(PumpWait.until { self.button(chat)?.accessibilityPerformPress?() == true })
        settle(chat.host, 40)
        atNewest(chat.scroll, "one press takes them there")
        XCTAssertTrue(PumpWait.until { self.button(chat) == nil }, "the button clears")
    }

    // MARK: - At the end, whatever was heard on the way there

    /// Scrolled up a little, the button on screen.
    private func openScrolledUpALittle(file: StaticString = #filePath,
                                       line: UInt = #line) -> Chat {
        let chat = open()
        scrollUp(chat, 80)
        let left = gap(chat.scroll)
        XCTAssertGreaterThan(left, 40, "not far enough up", file: file, line: line)
        XCTAssertLessThanOrEqual(left, 110, "too far up", file: file, line: line)
        XCTAssertTrue(PumpWait.until { self.button(chat) != nil }, "no button to hide",
                      file: file, line: line)
        return chat
    }

    /// The reader reaches the end in this very turn of the run loop, so what
    /// the test changes next is reported together with the move.
    private func toEndNow(_ chat: Chat) {
        let clip = chat.scroll.contentView
        let y = (chat.scroll.documentView?.frame.height ?? 0) - clip.bounds.height
        clip.scroll(to: NSPoint(x: clip.bounds.origin.x, y: y))
        chat.scroll.reflectScrolledClipView(clip)
    }

    private func assertButtonHides(_ chat: Chat, _ what: String,
                                   file: StaticString = #filePath, line: UInt = #line) {
        settle(chat.host, 40)
        XCTAssertTrue(PumpWait.until { self.button(chat) == nil },
                      "\(what): the button stayed, \"\(label(chat))\", \(gap(chat.scroll)) pt from the end",
                      file: file, line: line)
    }

    private func oneMore(_ text: String) -> [CommChat.Turn] {
        turns(45) + [CommChat.Turn(seq: 45, kind: "agent", ts: said, text: text)]
    }

    private func assertALandingHides(_ text: String, file: StaticString = #filePath,
                                     line: UInt = #line) {
        let chat = openScrolledUpALittle(file: file, line: line)
        toEndNow(chat)
        adopt(oneMore(text))
        assertButtonHides(chat, "a message landing", file: file, line: line)
        atNewest(chat.scroll, "a message landing", file: file, line: line)
        scrollUp(chat, 200)
        XCTAssertTrue(PumpWait.until { self.label(chat) == "Go to the newest messages" },
                      "the count was not cleared: \(label(chat))", file: file, line: line)
    }

    func testALineLandingAsTheyReachTheEndHidesTheButton() {
        assertALandingHides("M45. Done.")
    }

    func testALongMessageLandingAsTheyReachTheEndHidesTheButton() {
        let line = "The part under review is read again here, in plain words, so the row has height."
        assertALandingHides("M45. " + Array(repeating: line, count: 12).joined(separator: "\n\n"))
    }

    func testTheFieldGrowingAsTheyReachTheEndHidesTheButton() {
        let chat = openScrolledUpALittle()
        toEndNow(chat)
        chat.above.below = 20
        assertButtonHides(chat, "the field growing")
    }

    func testTheFieldGrowingALotAsTheyReachTheEndHidesTheButton() {
        let chat = openScrolledUpALittle()
        toEndNow(chat)
        chat.above.below = 100
        assertButtonHides(chat, "the field growing a lot")
        atNewest(chat.scroll, "the field growing a lot")
    }

    func testTheWindowShrinkingAsTheyReachTheEndHidesTheButton() {
        let chat = openScrolledUpALittle()
        toEndNow(chat)
        chat.window.setContentSize(NSSize(width: 860, height: 600))
        assertButtonHides(chat, "a smaller window")
    }

    func testTheWayDownWithTheWheelHidesTheButton() {
        let chat = openScrolledUpALittle()
        wheel(chat, -400)
        assertButtonHides(chat, "the wheel")
    }

    func testTheWorkingLineAppearingOnArrivalLeavesNoButton() {
        let chat = openScrolledUpALittle()
        toEndNow(chat)
        feed(chat.client, running: true)
        assertButtonHides(chat, "the working line")
    }

    func testThePressWhileAReplyGrowsHidesTheButton() {
        let chat = openScrolledUpALittle()
        var list = turns(45)
        XCTAssertTrue(PumpWait.until { self.button(chat)?.accessibilityPerformPress?() == true })
        for _ in 0..<4 {
            list = grown(list)
            adopt(list)
            settle(chat.host, 3)
        }
        assertButtonHides(chat, "a press as a reply grows")
        atNewest(chat.scroll, "a press as a reply grows")
    }

    func testTheWayDownWhileAReplyGrowsHidesTheButton() {
        let chat = openScrolledUpALittle()
        var list = turns(45)
        for _ in 0..<4 {
            list = grown(list)
            adopt(list)
            wheel(chat, -600)
            settle(chat.host, 3)
        }
        wheel(chat, -600)
        assertButtonHides(chat, "the wheel as a reply grows")
    }

    func testScrollingUpAgainBringsTheButtonBack() {
        let chat = openScrolledUpALittle()
        toEndNow(chat)
        adopt(oneMore("M45. Done."))
        wheel(chat, -600)
        assertButtonHides(chat, "at the end")
        scrollUp(chat, 80)
        XCTAssertTrue(PumpWait.until { self.button(chat) != nil }, "the button never came back")
        assertHolds(chat, "a message after scrolling up again") { adopt(plus(turns(45), 2)) }
    }

    /// What the resting check runs holds the view that holds the keeper, so
    /// it is dropped with the view.
    func testLeavingTheChatLetsTheRestingCheckGo() throws {
        let chat = open()
        let keeper = try XCTUnwrap(all(CommPlaceProbe.View.self, in: chat.host).first?.keeper)
        XCTAssertNotNil(keeper.rested, "the resting check was never set")
        chat.window.contentView = nil
        XCTAssertTrue(PumpWait.until { keeper.rested == nil }, "the check was kept")
    }

    // MARK: - Messages not sent

    func testTheStripComesGrowsAndGoesAndTheChatStays() {
        ChatUnsent.shared.reload()
        defer { for r in ChatUnsent.shared.records(session) { ChatUnsent.shared.remove(r.id) } }
        func refuse(_ text: String) {
            let record = ChatUnsent.Record(text: text)
            ChatUnsent.shared.add(record, chat: session)
            ChatUnsent.shared.refuse(record.id, reason: "The tab is gone.", cause: .refused)
        }
        let chat = open()
        refuse("one")
        settle(chat.host, 30)
        atNewest(chat.scroll, "the strip came")
        refuse("two")
        settle(chat.host, 30)
        atNewest(chat.scroll, "the strip grew")
        scrollUp(chat)
        assertHolds(chat, "the strip went") {
            for record in ChatUnsent.shared.records(session) { ChatUnsent.shared.remove(record.id) }
        }
    }

    // MARK: - The person's own acts

    func testTheirOwnMessageSentWhileScrolledUpGoesToIt() {
        let chat = open()
        scrollUp(chat)
        CommChatFeed.shared.addEcho(CommChat.Echo(id: "own", text: "and one more thing",
                                                  sentAt: now), session: session)
        settle(chat.host, 40)
        atNewest(chat.scroll, "their own message")
    }

    func testTheWindowTrimsAgainOnceTheyAreBackAtTheBottom() {
        let chat = open()
        scrollUp(chat)
        adopt(plus(turns(45), 5))
        settle(chat.host, 20)
        XCTAssertNotNil(place("M15.", chat), "held: the oldest drawn row is kept")
        wheel(chat, -30_000)
        settle(chat.host, 20)
        assertFollows(chat, "after release") { adopt(plus(turns(45), 6)) }
        XCTAssertNil(place("M15.", chat), "released: the oldest rows are trimmed")

        // A loaded page folds back once they rest at the newest, but not
        // while words are marked. The new messages came hours later, so the
        // first window is the newest ten: from M41.
        scrollUp(chat)
        pressLoadMore(chat)
        XCTAssertNotNil(place("M11.", chat), "the press loaded no older page")
        let marked = texts(chat).last
        marked?.setSelectedRange(NSRange(location: 0, length: 4))
        #if DEBUG
        MissionChatPane.foldLooks = 0
        wheel(chat, -60_000)
        XCTAssertTrue(PumpWait.until { MissionChatPane.foldLooks > 0 },
                      "nobody looked whether the page may fold")
        settle(chat.host, 10)
        #endif
        XCTAssertNotNil(place("M11.", chat), "folded while words were marked")
        marked?.setSelectedRange(NSRange(location: 0, length: 0))
        scrollUp(chat, 200)
        wheel(chat, -60_000)
        settle(chat.host, 5)
        assertHolds(chat, "folding back") {
            XCTAssertTrue(PumpWait.until { self.place("M11.", chat) == nil },
                          "the loaded page never folded away")
        }
        atNewest(chat.scroll, "folded at the end")
    }

    // MARK: - Follows

    func testAtTheBottomANewMessageIsFollowed() {
        let chat = open()
        assertFollows(chat, "a new message") { adopt(plus(turns(45), 1)) }
        assertFollows(chat, "a long message") {
            var list = plus(turns(45), 2)
            list[list.count - 1].text += String(repeating: "\n\nOne more paragraph of it.", count: 8)
            adopt(list)
        }
    }

    func testAtTheBottomTenMessagesAreFollowed() {
        let chat = open()
        assertFollows(chat, "ten in a row") {
            for n in 1...10 {
                adopt(plus(turns(45), n))
                settle(chat.host, 3)
            }
        }
    }

    func testAtTheBottomAGrowingReplyIsFollowed() {
        let chat = open()
        var list = turns(45)
        assertFollows(chat, "a growing reply") {
            for _ in 0..<5 {
                list = grown(list)
                adopt(list)
                settle(chat.host, 3)
            }
        }
        // The reader moving while that follow is still owed lets them go.
        adopt(grown(list))
        chat.host.layoutSubtreeIfNeeded()
        let clip = chat.scroll.contentView
        clip.scroll(to: NSPoint(x: clip.bounds.origin.x, y: clip.bounds.origin.y - 200))
        chat.scroll.reflectScrolledClipView(clip)
        chat.host.layoutSubtreeIfNeeded()
        settle(chat.host, 30)
        XCTAssertGreaterThan(gap(chat.scroll), CGFloat(CommChat.bottomSlack),
                             "held at the end while scrolling up")
    }

    func testAtTheBottomTheWorkingLineAndABarAreFollowed() {
        let chat = open()
        assertFollows(chat, "the working line") { feed(chat.client, running: true) }
        assertFollows(chat, "a bar above") { chat.above.height = 26 }
        assertFollows(chat, "the line going") { feed(chat.client, running: false) }
    }

    func testAtTheBottomToolStepsAndTheirReceiptAreFollowed() throws {
        // The old turns fall on the day before and the new ones do not, so
        // the first new one arrives under a day line.
        said = try yesterday(hour: 0, minute: 30)
        let chat = open(45, running: true)
        var list = turns(45)
        assertFollows(chat, "steps") {
            for i in 0..<4 {
                list.append(CommChat.Turn(seq: 45 + i, kind: "tool", ts: said + Double(i),
                                          text: "", tool: "Read", brief: "File\(i).swift"))
                adopt(list)
                settle(chat.host, 3)
            }
        }
        assertFollows(chat, "the receipt") {
            adopt(plus(list, 1))
            feed(chat.client, running: false)
        }
    }

    func testAtTheBottomACardIsFollowed() throws {
        let chat = open()
        let shape = try XCTUnwrap(CommChat.shape(fromJSON: [
            "kind": "milestone", "title": "Built", "body": "The part is built and checked.",
        ]))
        var list = turns(45)
        list.append(CommChat.Turn(seq: 45, kind: "agent", ts: said, text: words(45), shape: shape))
        assertFollows(chat, "a card") { adopt(list) }
    }

    /// Scrolled up less than what folds away above: the raw gap reads as
    /// the end until the place has been put back.
    func testAShrinkAboveAReaderLeavesThemScrolledUp() {
        let chat = open()
        scrollUp(chat, 150)
        var list = turns(45)
        for i in 30..<36 { list[i].text = "M\(i). Folded." }
        assertHolds(chat, "a fold above") { adopt(list) }
        XCTAssertNotNil(button(chat), "released: the button went")
        assertHolds(chat, "the next arrival") { adopt(plus(list, 1)) }
    }

    /// Room opening below does bring the end to them: released and followed.
    func testRoomOpeningBelowReleasesThem() {
        let chat = open()
        chat.above.below = 200
        settle(chat.host, 30)
        // The reader starts from the newest message. A slow machine may not
        // have followed the smaller pane yet; scrolled up from there, 200 pt
        // coming back would rightly leave them short of the end.
        if !PumpWait.until({ self.gap(chat.scroll) <= Self.resting }) {
            wheel(chat, -400)
            settle(chat.host, 20)
        }
        atNewest(chat.scroll, "before scrolling up")
        scrollUp(chat, 150)
        XCTAssertNotNil(button(chat))
        let before = gap(chat.scroll)
        chat.above.below = 0
        XCTAssertTrue(PumpWait.until { self.button(chat) == nil },
                      "still held at the end: \(numbers(chat.scroll, before: before))")
        assertFollows(chat, "after release") { adopt(plus(turns(45), 1)) }
    }

    /// What a failure needs said, so another machine's log explains it.
    private func numbers(_ scroll: NSScrollView, before: CGFloat) -> String {
        "gap before \(before), after \(gap(scroll)), clip height \(scroll.contentView.bounds.height), "
            + "document height \(scroll.documentView?.frame.height ?? 0), "
            + "macOS \(ProcessInfo.processInfo.operatingSystemVersionString)"
    }

    // MARK: - The order the screen settles in

    private final class Flipped: NSView {
        override var isFlipped: Bool { true }
    }

    /// A keeper over a bare scroll view: 1000 pt of content, 400 pt of it
    /// in view, the reader 150 pt short of the end.
    private func heldScroll() -> (CommPlaceKeeper, NSScrollView) {
        let content = NSView(frame: NSRect(x: 0, y: 0, width: 300, height: 800))
        let window = NSWindow(contentRect: content.frame, styleMask: [.borderless],
                              backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = content
        windows.append(window)
        let scroll = NSScrollView(frame: NSRect(x: 0, y: 0, width: 300, height: 400))
        scroll.documentView = Flipped(frame: NSRect(x: 0, y: 0, width: 300, height: 1000))
        content.addSubview(scroll)
        window.orderFront(nil)
        scroll.contentView.scroll(to: NSPoint(x: 0, y: 450))
        let keeper = CommPlaceKeeper()
        keeper.attach(scroll)
        addTeardownBlock { @MainActor in keeper.detach() }
        PumpWait.turn(0.05)
        XCTAssertEqual(gap(scroll), 150, accuracy: 1)
        return (keeper, scroll)
    }

    /// The end is asked about while the scroll view still has its old size,
    /// and the size that brings the end into view arrives afterwards.
    func testAnArrivalAskedBeforeTheNewSizeIsStillHeard() {
        let (keeper, scroll) = heldScroll()
        var arrived = false
        // The geometry already reads the taller view; the scroll view does not.
        keeper.whenSettled(content: 1000, frame: 600) { arrived = true }
        PumpWait.turn(0.1)
        XCTAssertFalse(arrived, "the end is not in view yet")
        let before = gap(scroll)
        scroll.setFrameSize(NSSize(width: 300, height: 600))
        XCTAssertTrue(PumpWait.until(timeout: 2) { arrived },
                      "the arrival was lost: \(numbers(scroll, before: before))")
    }

    /// The scroll view has the sizes the end was read from and the end is
    /// out of reach: nothing is left waiting for a later change.
    func testAnArrivalTheSettledShapeRefusesIsDropped() {
        let (keeper, scroll) = heldScroll()
        var arrived = false
        keeper.whenSettled(content: 1000, frame: 400) { arrived = true }
        PumpWait.turn(0.1)
        scroll.setFrameSize(NSSize(width: 300, height: 600))
        PumpWait.turn(0.3)
        XCTAssertFalse(arrived)
    }

    func testAnArrivalIsDroppedWhenTheReaderScrolls() {
        let (keeper, scroll) = heldScroll()
        var arrived = false
        keeper.whenSettled(content: 1000, frame: 600) { arrived = true }
        PumpWait.turn(0.1)
        scroll.contentView.scroll(to: NSPoint(x: 0, y: 300))
        PumpWait.turn(0.1)
        scroll.setFrameSize(NSSize(width: 300, height: 800))
        PumpWait.turn(0.3)
        XCTAssertLessThanOrEqual(gap(scroll), CGFloat(CommChat.bottomSlack))
        XCTAssertFalse(arrived)
    }

    func testAnArrivalIsDroppedByRelease() {
        let (keeper, scroll) = heldScroll()
        var arrived = false
        keeper.whenSettled(content: 1000, frame: 600) { arrived = true }
        PumpWait.turn(0.1)
        keeper.release()
        scroll.setFrameSize(NSSize(width: 300, height: 600))
        PumpWait.turn(0.3)
        XCTAssertFalse(arrived)
    }

    func testAnotherConversationOpensOnItsNewest() {
        let chat = open()
        scrollUp(chat)
        CommChatFeed.shared.adopt(turns: turns(45), session: session + "-other")
        chat.above.session = session + "-other"
        settle(chat.host, 60)
        let scroll = chatScroll(in: chat.host)!
        atNewest(scroll, "another conversation")
        XCTAssertTrue(PumpWait.until { self.button(chat) == nil }, "the button stayed")
    }
}
