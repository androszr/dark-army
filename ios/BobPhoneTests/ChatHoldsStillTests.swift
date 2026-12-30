import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// The phone chat holds still under a reader who has scrolled up
/// (`plans/2026-12-22-chat-holds-still.md`).
///
/// The chat is hosted in a window of the test app and scrolled by moving its
/// scroll view. A message is found by the mark behind its row, and its place
/// is its top in the window: what the reader sees. Every run-loop turn is
/// sampled after the frame is committed, not only the last.
@MainActor
final class ChatHoldsStillTests: XCTestCase {
    private let session = "holds-still"
    private var windows: [UIWindow] = []
    private var now: Double = 0

    override func setUp() async throws {
        try await super.setUp()
        now = Date().timeIntervalSince1970
    }

    override func tearDown() async throws {
        for window in windows {
            window.rootViewController = nil
            window.isHidden = true
        }
        windows = []
        try await super.tearDown()
    }

    // MARK: - The harness

    /// What a test changes around the chat.
    private final class Around: ObservableObject {
        @Published var typing = false
        @Published var checking = false
        /// The height a header takes from above.
        @Published var above: CGFloat = 0
        /// The height the keyboard takes from below.
        @Published var keyboard: CGFloat = 0
        @Published var echoes: [CommChat.Echo] = []
        /// Another conversation chosen on the same page.
        @Published var session: String?
        /// The agent sheet's chat: its field's place and its step line.
        var agentSheet = false
        /// Whether the chat's tab is the one showing.
        @Published var selected = true
        /// The person's text size.
        @Published var textSize = DynamicTypeSize.large
    }

    private struct Hosted: View {
        @ObservedObject var client: PhoneClient
        @ObservedObject var around: Around
        let session: String

        var body: some View {
            VStack(spacing: 0) {
                Color.clear.frame(height: around.above)
                CommChatView(client: client, session: around.session ?? session,
                             selected: around.selected,
                             status: "ready", echoes: around.echoes, name: "Holds",
                             typing: around.typing, checking: around.checking,
                             asksInField: around.agentSheet, showsStep: around.agentSheet)
                Color.clear.frame(height: around.keyboard)
            }
            // A hosting controller a test makes is not `.active` by itself,
            // and the lights would rest.
            .environment(\.scenePhase, .active)
            .environment(\.dynamicTypeSize, around.textSize)
        }
    }

    private struct Chat {
        let client: PhoneClient
        let around: Around
        let view: UIView
        let scroll: UIScrollView
        let window: UIWindow
    }

    private func words(_ i: Int) -> String {
        let line = "The part under review is read again here, in plain words, so the row has height."
        return "M\(i). " + Array(repeating: line, count: 1 + (i * 7) % 4).joined(separator: "\n\n")
    }

    private func turns(_ count: Int) -> [ConversationTurn] {
        (0..<count).map { i in
            ConversationTurn(seq: i, kind: i % 2 == 0 ? "user" : "agent",
                             ts: now - 4000 + Double(i), text: words(i))
        }
    }

    private func plus(_ list: [ConversationTurn], _ count: Int) -> [ConversationTurn] {
        var out = list
        for _ in 0..<count {
            let seq = (out.last?.seq ?? -1) + 1
            out.append(ConversationTurn(seq: seq, kind: "agent", ts: now + Double(seq),
                                        text: words(seq)))
        }
        return out
    }

    private func hold(_ client: PhoneClient, _ list: [ConversationTurn], reset: Bool = false,
                      session other: String? = nil) {
        let next = (list.last?.seq ?? -1) + 1
        client.conversationCache.apply(
            ConversationPage(available: true, provider: "claude", key: "1", reset: reset,
                             turns: list, nextSeq: next, total: next),
            session: other ?? session)
    }

    private func feed(_ client: PhoneClient, running: Bool, permissions: Int = 0,
                      compacting: Double = 0) {
        var agent = Agent()
        agent.sessionId = session
        agent.nickname = "Holds"
        agent.compactingSince = compacting
        var snap = client.snapshot
        snap.generatedAt += 1
        snap.agents.running = running ? [agent] : []
        snap.agents.sleeping = running ? [] : [agent]
        snap.permissions = (0..<permissions).map { n in
            var prompt = PermissionPrompt()
            prompt.requestId = "req-\(n)"
            prompt.sessionId = session
            prompt.toolName = "Bash"
            return prompt
        }
        client.snapshot = snap
    }

    private static let cardID = "3c4112cd-0000-4000-a000-000000000000"

    private func board(_ client: PhoneClient, title: String) {
        var card = BoardCard()
        card.id = Self.cardID
        card.title = title
        var snap = client.snapshot
        snap.generatedAt += 1
        snap.board.cards = [card]
        client.snapshot = snap
    }

    /// A check-in that brought nothing new.
    private func refresh(_ client: PhoneClient) {
        var snap = client.snapshot
        snap.generatedAt += 1
        client.snapshot = snap
    }

    /// How many rows `change` made the chat draw again.
    private func drawnRows(_ chat: Chat, _ change: () -> Void) -> Int {
        let before = CommChatView.rowsDrawn
        change()
        settle(chat.view)
        return CommChatView.rowsDrawn - before
    }

    private func looping(_ view: UIView) -> Int {
        all(LayerLoopView.self, in: view).filter(\.isLooping).count
    }

    private func spoken(_ view: UIView) -> String {
        var out: [String] = []
        BoardStageScreenTests.elements(view) { object in
            if let label = object.accessibilityLabel, !label.isEmpty { out.append(label) }
        }
        return out.joined(separator: "\n")
    }

    private struct Decorations: View {
        @ObservedObject var around: Around

        var body: some View {
            VStack {
                CommPhoneSweep(phase: .working, ticking: around.selected)
                WorkPhoneLiveDot(pulsing: true)
                    .environment(\.agentChatterRunning, around.selected)
            }
            .environment(\.scenePhase, .active)
        }
    }

    /// The header's sweep and the work card's live dot, mounted once: they
    /// loop while shown and rest when not, and wake no clock either way.
    private func assertDecorationsLoopAndRest() throws {
        let around = Around()
        let host = UIHostingController(rootView: Decorations(around: around))
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(x: 0, y: 0, width: 390, height: 120)
        window.rootViewController = host
        window.makeKeyAndVisible()
        windows.append(window)
        settle(host.view)
        XCTAssertEqual(looping(host.view), 2, "the sweep and the live dot are not looping")
        let ticks = CommChatView.ticks
        turn(0.3)
        XCTAssertEqual(CommChatView.ticks, ticks, "a decoration woke a clock")
        around.selected = false
        settle(host.view)
        XCTAssertEqual(looping(host.view), 0, "a decoration kept looping out of sight")
        window.isHidden = true
    }

    private func turn(_ seconds: TimeInterval) {
        RunLoop.main.run(until: Date().addingTimeInterval(seconds))
    }

    private func settle(_ view: UIView, _ turns: Int = 15) {
        for _ in 0..<turns {
            view.layoutIfNeeded()
            turn(0.02)
        }
    }

    private func all<T: UIView>(_ type: T.Type, in view: UIView) -> [T] {
        var out: [T] = []
        if let hit = view as? T { out.append(hit) }
        for sub in view.subviews { out += all(type, in: sub) }
        return out
    }

    private func wait(_ what: String, _ done: () -> Bool) {
        let deadline = Date().addingTimeInterval(10)
        while !done(), Date() < deadline { turn(0.02) }
        XCTAssertTrue(done(), what)
    }

    /// Waits until the chat has finished opening: at its end, and still for
    /// ten looks in a row.
    private func rest(_ scroll: UIScrollView) {
        var last: [CGFloat] = []
        var still = 0
        SpokenScreen.wait {
            let now = [scroll.contentSize.height, scroll.contentOffset.y, scroll.bounds.height]
            still = now == last ? still + 1 : 0
            last = now
            return still >= 10 && gap(scroll) <= Self.resting
        }
    }

    private func open(_ count: Int = 45, running: Bool = false,
                      list: [ConversationTurn]? = nil, agentSheet: Bool = false,
                      card: String? = nil) throws -> Chat {
        let client = PhoneClient()
        feed(client, running: running)
        if let card { board(client, title: card) }
        hold(client, list ?? turns(count), reset: true)
        let around = Around()
        around.agentSheet = agentSheet
        let host = UIHostingController(rootView: Hosted(client: client, around: around,
                                                        session: session))
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(x: 0, y: 0, width: 390, height: 760)
        window.rootViewController = host
        window.makeKeyAndVisible()
        windows.append(window)
        wait("the chat never drew") {
            host.view.layoutIfNeeded()
            // The probe, not a message's mark: a dark chat has no mark.
            return !self.all(ChatPlaceProbe.View.self, in: host.view).isEmpty
        }
        settle(host.view, 40)
        let probe = try XCTUnwrap(all(ChatPlaceProbe.View.self, in: host.view).first)
        var parent: UIView? = probe
        while let next = parent, !(next is UIScrollView) { parent = next.superview }
        let scroll = try XCTUnwrap(parent as? UIScrollView)
        rest(scroll)
        return Chat(client: client, around: around, view: host.view,
                    scroll: scroll, window: window)
    }

    // MARK: - Reading the screen

    private func gap(_ scroll: UIScrollView) -> CGFloat {
        scroll.contentSize.height + scroll.adjustedContentInset.bottom
            - (scroll.contentOffset.y + scroll.bounds.height)
    }

    /// Where following rests at the latest: the end, or in the helper's pane
    /// the foot row on the lower edge with 12 pt of padding below it.
    private static let resting: CGFloat = 13

    /// The person scrolls to `y`: a finger down for as long as it moves.
    private func drag(_ chat: Chat, to y: CGFloat) {
        let probe = all(ChatPlaceProbe.View.self, in: chat.view).first
        probe?.keeper?.touchedInTest = true
        chat.scroll.setContentOffset(CGPoint(x: 0, y: y), animated: false)
        settle(chat.view, 15)
        probe?.keeper?.touchedInTest = false
        settle(chat.view, 15)
    }

    private func scrollUp(_ chat: Chat, _ dy: CGFloat = 900) {
        drag(chat, to: max(0, chat.scroll.contentOffset.y - dy))
        XCTAssertGreaterThan(gap(chat.scroll), 100, "the chat did not scroll up")
    }

    private func top(of view: UIView) -> CGFloat { view.convert(view.bounds, to: nil).minY }

    private func place(_ id: Int, _ chat: Chat) -> CGFloat? {
        all(ChatPlaceMarkView.self, in: chat.view)
            .first { $0.id == id && $0.window != nil }.map { top(of: $0) }
    }

    /// The first message wholly below the top of the chat: what is being read.
    private func anchor(_ chat: Chat) -> (id: Int, y: CGFloat) {
        let ceiling = top(of: chat.scroll)
        let rows = all(ChatPlaceMarkView.self, in: chat.view)
            .map { (id: $0.id, y: top(of: $0)) }
            .filter { $0.y >= ceiling }
            .sorted { $0.y < $1.y }
        guard let first = rows.first else {
            XCTFail("no message on screen")
            return (0, 0)
        }
        return first
    }

    /// The furthest the anchor was ever seen from where it stood.
    private func moved(_ chat: Chat, _ change: () -> Void) -> CGFloat {
        let held = anchor(chat)
        var worst: CGFloat = 0
        let sample = { [unowned self] in
            MainActor.assumeIsolated {
                let y = self.place(held.id, chat)
                worst = max(worst, y.map { abs($0 - held.y) } ?? 10_000)
            }
        }
        let watch = CFRunLoopObserverCreateWithHandler(
            nil, CFRunLoopActivity.beforeWaiting.rawValue, true, 3_000_000) { _, _ in sample() }
        CFRunLoopAddObserver(CFRunLoopGetMain(), watch, .commonModes)
        change()
        settle(chat.view, 40)
        CFRunLoopRemoveObserver(CFRunLoopGetMain(), watch, .commonModes)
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
        settle(chat.view, 50)
        atNewest(chat.scroll, what, file: file, line: line)
    }

    /// The chat rests at its newest. Asked until it is true, so a slow
    /// machine still finishing the scroll is not called short of it.
    private func atNewest(_ scroll: UIScrollView, _ what: String,
                          file: StaticString = #filePath, line: UInt = #line) {
        let deadline = Date().addingTimeInterval(10)
        while gap(scroll) > Self.resting, Date() < deadline { turn(0.02) }
        let left = gap(scroll)
        XCTAssertLessThanOrEqual(left, Self.resting, "\(what): \(left) pt short of the newest",
                                 file: file, line: line)
    }

    /// The rows have finished measuring: a move from here is read as the
    /// person's own, however long this machine took over the last resize.
    private func quiet(_ view: UIView) throws {
        let keeper = try XCTUnwrap(all(ChatPlaceProbe.View.self, in: view).first?.keeper)
        wait("the rows never stopped measuring") {
            view.layoutIfNeeded()
            return ProcessInfo.processInfo.systemUptime - keeper.resizedAt
                > ChatPlaceKeeper.measuring + 0.1
        }
    }

    // MARK: - Holds

    /// The message field growing from one line to eight and to full height
    /// takes room from below, and the bar folding into the strip gives some
    /// back above. A reader above the newest keeps the same line.
    func testAGrowingFieldAndAFoldingBarLeaveTheWordsWhereTheyAre() throws {
        let chat = try open()
        chat.around.above = 56
        settle(chat.view, 40)
        scrollUp(chat)
        try quiet(chat.view)
        assertHolds(chat, "the bar folds into the strip") { chat.around.above = 40 }
        assertHolds(chat, "the strip gives way to the bar") { chat.around.above = 56 }
        assertHolds(chat, "one line to eight") {
            chat.around.above = 40
            for line in 1...7 {
                chat.around.keyboard = CGFloat(line) * 22
                settle(chat.view, 2)
            }
        }
        assertHolds(chat, "full height and back") {
            chat.around.keyboard = 420
            settle(chat.view, 8)
            chat.around.keyboard = 154
        }
    }

    /// A reader at the newest keeps its last line in view through the same
    /// changes, the question standing in the field's place included.
    func testAGrowingFieldKeepsAReaderAtTheNewest() throws {
        let chat = try open()
        chat.around.above = 56
        settle(chat.view, 40)
        atNewest(chat.scroll, "opening")
        for above in [40, 56] {
            assertFollows(chat, "bar \(above)") { chat.around.above = CGFloat(above) }
        }
        for height in [22, 154, 420, 154, 0, 300, 0] {
            assertFollows(chat, "field \(height)") { chat.around.keyboard = CGFloat(height) }
        }
    }

    func testTenMessagesInARowLeaveTheWordsWhereTheyAre() throws {
        let chat = try open()
        scrollUp(chat)
        assertHolds(chat, "ten in a row") {
            for n in 1...10 {
                hold(chat.client, plus(turns(45), n))
                settle(chat.view, 3)
            }
        }
    }

    func testAGrowingReplyLeavesTheWordsWhereTheyAre() throws {
        let chat = try open()
        scrollUp(chat)
        var list = turns(45)
        assertHolds(chat, "a growing reply") {
            for _ in 0..<4 {
                list[list.count - 2].text += "\n\nMore of the reply, and a little more."
                list[list.count - 1].text += "\n\nMore of the reply, and a little more."
                hold(chat.client, list, reset: true)
                settle(chat.view, 3)
            }
        }
    }

    func testToolStepsAndTheirReceiptLeaveTheWordsWhereTheyAre() throws {
        let chat = try open(running: true)
        scrollUp(chat)
        var list = turns(45)
        assertHolds(chat, "steps and a receipt") {
            for i in 0..<4 {
                list.append(ConversationTurn(seq: 45 + i, kind: "tool", ts: now + Double(i),
                                             tool: "Read", brief: "File\(i).swift"))
                hold(chat.client, list)
                settle(chat.view, 3)
            }
            hold(chat.client, plus(list, 1))
            feed(chat.client, running: false)
        }
    }

    func testACardLeavesTheWordsWhereTheyAre() throws {
        let chat = try open()
        scrollUp(chat)
        let shape = try XCTUnwrap(try JSONDecoder().decode(
            CommChat.Shape.self,
            from: Data(#"{"kind": "milestone", "title": "Built", "body": "Checked."}"#.utf8)))
        var list = turns(45)
        list.append(ConversationTurn(seq: 45, kind: "agent", ts: now, text: words(45),
                                     shape: shape))
        assertHolds(chat, "a card") { hold(chat.client, list) }
    }

    func testANameLongerThanItsCodeLeavesTheWordsWhereTheyAre() throws {
        let chat = try open()
        var list = turns(45)
        for i in list.indices { list[i].text += "\n\nStart 3c4112cd and 3c4112cd." }
        hold(chat.client, list, reset: true)
        settle(chat.view, 40)
        scrollUp(chat)
        let name = String(repeating: "A much longer card name ", count: 2) + "here"
        for i in list.indices {
            list[i].names = [CommChat.NameRef(code: "3c4112cd", kind: "card",
                                              id: "full", name: name)]
        }
        assertHolds(chat, "names arriving") { hold(chat.client, list, reset: true) }
    }

    func testTheWorkingLineComingAndGoingLeavesTheWordsWhereTheyAre() throws {
        let chat = try open()
        scrollUp(chat)
        let now = Date().timeIntervalSince1970
        var heights: [CGFloat] = []
        assertHolds(chat, "the working line") {
            // Nothing, working, both lines, compacting alone, a start past the
            // limit, nothing.
            for (running, since) in [(false, 0.0), (true, 0.0), (true, now), (false, now),
                                     (true, now - 301), (false, 0.0)] {
                feed(chat.client, running: running, compacting: since)
                settle(chat.view, 8)
                SpokenScreen.wait {
                    let h = chat.scroll.contentSize.height
                    switch heights.count {
                    case 1: return h > heights[0] + 10
                    case 2: return h > heights[1] + 10
                    case 3: return h > heights[0] + 10 && h < heights[2] - 1
                    case 4: return abs(h - heights[1]) <= 1
                    case 5: return abs(h - heights[0]) <= 1
                    default: return true
                    }
                }
                heights.append(chat.scroll.contentSize.height)
            }
        }
        // Mid-turn the compacting line stands under the working line, and it
        // stands alone under an idle agent, adding the same room either way.
        XCTAssertGreaterThan(heights[2], heights[1] + 10)
        XCTAssertGreaterThan(heights[3], heights[0] + 10)
        XCTAssertEqual(heights[2] - heights[1], heights[3] - heights[0], accuracy: 2)
        XCTAssertEqual(heights[4], heights[1], accuracy: 1)
        // The agent's own chat, the field standing where it asks, still says
        // the step under way.
        let own = try open(agentSheet: true)
        scrollUp(own)
        var tall: [CGFloat] = []
        assertHolds(own, "the step line on an agent's chat") {
            for running in [false, true] {
                feed(own.client, running: running)
                settle(own.view, 8)
                SpokenScreen.wait {
                    tall.first.map { own.scroll.contentSize.height > $0 + 10 } ?? true
                }
                tall.append(own.scroll.contentSize.height)
            }
        }
        XCTAssertGreaterThan(tall[1], tall[0] + 10)
        // The words, and the row field as an older or newer Mac sends it.
        XCTAssertEqual(CompactingRule.line(42.9), "Compacting its memory · 0:42")
        XCTAssertEqual(CompactingRule.spoken(name: "Vex"), "Vex is compacting its memory")
        XCTAssertEqual(CompactingRule.elapsed(since: 100, now: 399), 299)
        XCTAssertNil(CompactingRule.elapsed(since: 100, now: 400))
        XCTAssertEqual(CompactingRule.elapsed(since: 500, now: 400), 0)
        let row = { try JSONDecoder().decode(Agent.self, from: Data($0.utf8)).compactingSince }
            as (String) throws -> Double
        XCTAssertEqual(try row(#"{"compacting_since": 120.5}"#), 120.5)
        XCTAssertEqual(try row(#"{"compacting_since": "soon"}"#), 0)
        XCTAssertEqual(try row(#"{}"#), 0)
        XCTAssertEqual(ChatPageRules.stateWords(status: "compacting", waiting: false,
                                                silent: "", working: nil), "Compacting")
    }

    func testCheckingWithTheMacLeavesTheWordsWhereTheyAre() throws {
        let chat = try open()
        scrollUp(chat)
        assertHolds(chat, "checking with the Mac") {
            chat.around.checking = true
            settle(chat.view, 10)
            chat.around.checking = false
        }
    }

    func testAfterShowEarlierANewMessageLeavesTheWordsWhereTheyAre() throws {
        let chat = try open()
        // To the top, a page at a time: the earlier messages load there.
        for _ in 0..<12 { drag(chat, to: 0) }
        wait("the earlier messages were never drawn") { self.place(0, chat) != nil }
        drag(chat, to: 300)
        assertHolds(chat, "after Show earlier") { hold(chat.client, plus(turns(45), 1)) }
    }

    func testAPermissionLeavesTheWordsWhereTheyAre() throws {
        let chat = try open()
        scrollUp(chat)
        assertHolds(chat, "a permission") { feed(chat.client, running: false, permissions: 1) }
    }

    func testTheKeyboardLeavesTheWordsWhereTheyAre() throws {
        let chat = try open()
        scrollUp(chat)
        assertHolds(chat, "the keyboard") {
            chat.around.keyboard = 300
            chat.around.typing = true
        }
    }

    /// How much of row `id` is drawn: its words' light pixels, and the green
    /// ones of the edge at its left.
    private func ink(_ id: Int, _ chat: Chat) throws -> (words: Int, edge: Int) {
        let mark = try XCTUnwrap(all(ChatPlaceMarkView.self, in: chat.view)
            .first { $0.id == id && $0.window != nil })
        let row = mark.convert(mark.bounds, to: nil).insetBy(dx: -8, dy: 0)
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        let image = UIGraphicsImageRenderer(size: row.size, format: format).image { _ in
            chat.window.drawHierarchy(
                in: chat.window.bounds.offsetBy(dx: -row.minX, dy: -row.minY),
                afterScreenUpdates: false)
        }
        let picture = try XCTUnwrap(image.cgImage)
        let wide = picture.width, high = picture.height
        var bytes = [UInt8](repeating: 0, count: wide * high * 4)
        let context = try XCTUnwrap(CGContext(
            data: &bytes, width: wide, height: high, bitsPerComponent: 8, bytesPerRow: wide * 4,
            space: CGColorSpaceCreateDeviceRGB(),
            bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue))
        context.draw(picture, in: CGRect(x: 0, y: 0, width: wide, height: high))
        var words = 0, edge = 0
        for at in stride(from: 0, to: bytes.count, by: 4) {
            let red = Int(bytes[at]), green = Int(bytes[at + 1])
            if red > 150, green > 150 { words += 1 }
            if (at / 4) % wide < 8, green > red + 60 { edge += 1 }
        }
        return (words, edge)
    }

    /// The chat can note a reply as new only after its row is drawn: the held
    /// turns are at their limit, so one in is one out. The row is not drawn
    /// again by itself, so the fade and the green edge must still finish.
    func testAReplyNotedLateIsNotLeftBlank() throws {
        let chat = try open()
        turn(0.5)
        func give(_ list: [ConversationTurn], total: Int) {
            chat.client.conversationCache.apply(
                ConversationPage(available: true, provider: "claude", key: "1", reset: true,
                                 turns: list, nextSeq: (list.last?.seq ?? -1) + 1, total: total),
                session: session)
            settle(chat.view)
        }
        let list = Array(plus(turns(45), 1).dropFirst())
        give(turns(45), total: 46)
        give(list, total: 47)
        XCTAssertGreaterThan(try ink(45, chat).words, 50, "the reply was never drawn")
        give(list, total: 46)
        turn(0.4)
        let noted = try ink(45, chat)
        XCTAssertGreaterThan(noted.words, 50, "the reply went blank")
        XCTAssertGreaterThan(noted.edge, 10, "the reply was not noted as new")
        turn(CommChat.edgeHold + CommChat.edgeFade + 0.4)
        XCTAssertEqual(try ink(45, chat).edge, 0, "the green edge stayed")
    }

    // MARK: - Follows

    func testAtTheBottomTenMessagesAreFollowed() throws {
        let before = SpokenScreen.set(true)
        defer { SpokenScreen.set(before ?? false) }
        var list = turns(45)
        list[43].text = "Card 3c4112cd is ready."
        list[43].names = [CommChat.NameRef(code: "3c4112cd", id: Self.cardID,
                                           name: "Old name")]
        let chat = try open(list: list, card: "First title")

        // A row is drawn again only when something it shows has changed.
        XCTAssertEqual(drawnRows(chat) { refresh(chat.client) }, 0,
                       "a check-in that changed nothing drew rows again")
        // Between two of the person's messages: a run of its own.
        list[41].text += " Changed."
        XCTAssertEqual(drawnRows(chat) { hold(chat.client, list, reset: true) }, 1,
                       "one changed message")
        XCTAssertEqual(drawnRows(chat) { board(chat.client, title: "Second title") }, 1,
                       "a renamed card")
        XCTAssertTrue(spoken(chat.view).contains("Second title"),
                      "the new name is not on the page")
        XCTAssertGreaterThanOrEqual(
            drawnRows(chat) { chat.around.textSize = .xxxLarge }, CommChat.shownAtFirst,
            "larger text did not draw every row again")
        chat.around.textSize = .large
        settle(chat.view)
        rest(chat.scroll)

        let worked = CommChatView.worked
        assertFollows(chat, "ten in a row") {
            for n in 1...10 {
                hold(chat.client, plus(list, n))
                settle(chat.view, 3)
            }
        }
        // Turns, bubbles, names and receipts: one set for each message,
        // however often the chat was redrawn.
        XCTAssertLessThanOrEqual(CommChatView.worked - worked, 10 * 4)

        let shape = try XCTUnwrap(try JSONDecoder().decode(
            CommChat.Shape.self,
            from: Data(#"{"kind": "milestone", "title": "Built", "body": "Checked."}"#.utf8)))
        var carded = plus(list, 10)
        carded.append(ConversationTurn(seq: 55, kind: "agent", ts: now, text: words(55),
                                       shape: shape))
        assertFollows(chat, "a card") { hold(chat.client, carded) }
    }

    func testAtTheBottomAGrowingReplyIsFollowed() throws {
        let chat = try open()
        var list = turns(45)
        assertFollows(chat, "a growing reply") {
            for _ in 0..<4 {
                list[list.count - 1].text += "\n\nMore of the reply, and a little more."
                hold(chat.client, list, reset: true)
                settle(chat.view, 3)
            }
        }
        assertFollows(chat, "a permission") { feed(chat.client, running: false, permissions: 1) }
        assertFollows(chat, "the keyboard") {
            chat.around.keyboard = 300
            chat.around.typing = true
        }
    }

    func testAtTheBottomToolStepsAndTheirReceiptAreFollowed() throws {
        let chat = try open(running: true)

        // The agent works and nothing arrives: the caret is moved by the
        // phone's graphics system, and only the seconds wake the page.
        XCTAssertGreaterThan(looping(chat.view), 0, "the caret is not looping")
        let drawn = CommChatView.rowsDrawn, ticks = CommChatView.ticks
        turn(1)
        XCTAssertEqual(CommChatView.rowsDrawn - drawn, 0, "working drew rows again")
        XCTAssertLessThanOrEqual(CommChatView.ticks - ticks, 2, "working woke the page")
        // Another tab: everything rests.
        chat.around.selected = false
        settle(chat.view)
        XCTAssertEqual(looping(chat.view), 0, "a light kept looping out of sight")
        let resting = CommChatView.ticks
        turn(1)
        XCTAssertEqual(CommChatView.ticks - resting, 0, "a clock woke out of sight")
        chat.around.selected = true
        settle(chat.view)
        try assertDecorationsLoopAndRest()

        var list = turns(45)
        assertFollows(chat, "steps") {
            for i in 0..<4 {
                list.append(ConversationTurn(seq: 45 + i, kind: "tool", ts: now + Double(i),
                                             tool: "Read", brief: "File\(i).swift"))
                hold(chat.client, list)
                settle(chat.view, 3)
            }
        }
        assertFollows(chat, "the receipt") {
            hold(chat.client, plus(list, 1))
            feed(chat.client, running: false)
        }
        assertFollows(chat, "the working line") { feed(chat.client, running: true) }
        assertFollows(chat, "the line going") { feed(chat.client, running: false) }
    }

    // MARK: - Around the chat

    func testTheCheckingLineHasItsOwnRoomAboveTheWords() throws {
        let chat = try open()
        scrollUp(chat)
        let ceiling = top(of: chat.scroll)
        XCTAssertGreaterThan(ceiling, chat.view.safeAreaInsets.top + 10,
                             "no room above the chat for the line")
        chat.around.checking = true
        settle(chat.view, 20)
        XCTAssertEqual(top(of: chat.scroll), ceiling, "the chat moved for the line")
    }

    /// Switch Control, Voice Control or a keyboard scroll with no finger.
    func testAScrollWithNoFingerIsNotPulledBack() throws {
        let chat = try open()
        try quiet(chat.view)
        chat.scroll.setContentOffset(
            CGPoint(x: 0, y: chat.scroll.contentOffset.y - 400), animated: false)
        settle(chat.view, 30)
        SpokenScreen.wait { button(chat) != nil }
        XCTAssertGreaterThan(gap(chat.scroll), 200, "pulled back to the bottom")
        XCTAssertNotNil(button(chat), "no way back")
    }

    /// Scrolled up less than what goes away above: the raw gap reads as
    /// the end until the place has been put back. (A fold of messages does
    /// not do it here: the lazy stack applies only part of it.)
    func testAShrinkAboveAReaderLeavesThemScrolledUp() throws {
        let chat = try open()
        chat.around.above = 200
        settle(chat.view, 30)
        scrollUp(chat, 150)
        SpokenScreen.wait { button(chat) != nil }
        assertHolds(chat, "a header going above") { chat.around.above = 0 }
        XCTAssertNotNil(button(chat), "released: the button went")
        assertHolds(chat, "the next arrival") { hold(chat.client, plus(turns(45), 1)) }
    }

    /// Room opening below does bring the end to them: released and followed.
    func testRoomOpeningBelowReleasesThem() throws {
        let chat = try open()
        chat.around.keyboard = 300
        settle(chat.view, 30)
        scrollUp(chat, 150)
        chat.around.keyboard = 0
        wait("still held at the end") { self.button(chat) == nil }
        assertFollows(chat, "after release") { hold(chat.client, plus(turns(45), 1)) }
    }

    // MARK: - At the end, whatever was heard on the way there

    private func keeper(_ chat: Chat) throws -> ChatPlaceKeeper {
        try XCTUnwrap(all(ChatPlaceProbe.View.self, in: chat.view).first?.keeper)
    }

    /// Scrolled up a little, the button on screen, then a finger put down and
    /// dragged to the end: within reach of it, a few points short, so the
    /// scroll view's own bottom anchor does not carry the chat along. The
    /// finger is left down.
    private func toTheEndUnderAFinger(_ chat: Chat) throws -> ChatPlaceKeeper {
        scrollUp(chat, 150)
        wait("no button to hide") { self.button(chat) != nil }
        let keeper = try keeper(chat)
        keeper.touchedInTest = true
        chat.scroll.setContentOffset(
            CGPoint(x: 0, y: chat.scroll.contentOffset.y + gap(chat.scroll) - 20),
            animated: false)
        settle(chat.view, 15)
        SpokenScreen.wait { button(chat) == nil }
        XCTAssertNil(button(chat), "the finger never reached the end")
        return keeper
    }

    private func oneMore(_ text: String) -> [ConversationTurn] {
        turns(45) + [ConversationTurn(seq: 45, kind: "agent", ts: now, text: text)]
    }

    private func assertButtonHides(_ chat: Chat, _ what: String,
                                   file: StaticString = #filePath, line: UInt = #line) {
        settle(chat.view, 50)
        let deadline = Date().addingTimeInterval(10)
        while button(chat) != nil, Date() < deadline { turn(0.02) }
        XCTAssertNil(button(chat),
                     "\(what): the button stayed, \"\(label(chat))\", \(gap(chat.scroll)) pt from the end",
                     file: file, line: line)
    }

    func testAMessageLandingUnderTheFingerAtTheEndHidesTheButton() throws {
        let line = "The part under review is read again here, in plain words, so the row has height."
        for text in ["M45. Done.",
                     "M45. " + Array(repeating: line, count: 12).joined(separator: "\n\n")] {
            let chat = try open()
            let keeper = try toTheEndUnderAFinger(chat)
            hold(chat.client, oneMore(text))
            settle(chat.view, 15)
            keeper.touchedInTest = false
            assertButtonHides(chat, "\(text.count) characters landing")
            atNewest(chat.scroll, "\(text.count) characters landing")
        }
    }

    func testTheKeyboardOrTheFieldMovingUnderTheFingerAtTheEndHidesTheButton() throws {
        for (from, to) in [(CGFloat(0), CGFloat(30)), (CGFloat(300), CGFloat(330))] {
            let chat = try open()
            chat.around.keyboard = from
            settle(chat.view, 30)
            let keeper = try toTheEndUnderAFinger(chat)
            chat.around.keyboard = to
            settle(chat.view, 15)
            keeper.touchedInTest = false
            assertButtonHides(chat, "the keyboard from \(from) to \(to)")
        }
    }

    /// The same on a phone that is slow to draw the button leaving: the chat
    /// is back at a spot it was seen at before, and the place is read again.
    func testNothingMovesUnderTheFingerAfterASlowTurn() throws {
        let line = "The part under review is read again here, in plain words, so the row has height."
        for text in ["M45. Done.",
                     "M45. " + Array(repeating: line, count: 12).joined(separator: "\n\n")] {
            let chat = try open()
            scrollUp(chat, 150)
            wait("no button to hide") { self.button(chat) != nil }
            let keeper = try keeper(chat)
            keeper.touchedInTest = true
            chat.scroll.setContentOffset(
                CGPoint(x: 0, y: chat.scroll.contentOffset.y + gap(chat.scroll) - 20),
                animated: false)
            for _ in 0..<4 {
                chat.view.layoutIfNeeded()
                Thread.sleep(forTimeInterval: 0.15)
                turn(0.02)
            }
            wait("the button stayed") { self.button(chat) == nil }
            assertHolds(chat, "\(text.count) characters after a slow turn") {
                hold(chat.client, oneMore(text))
            }
            keeper.touchedInTest = false
            atNewest(chat.scroll, "\(text.count) characters after a slow turn, the finger up")
        }
    }

    /// The chat is at its very end by then: the button's line has gone and
    /// given it the room. A message lands below and the oldest one drawn
    /// leaves above, and neither may move the words.
    func testNothingMovesWhileTheFingerIsDown() throws {
        let line = "The part under review is read again here, in plain words, so the row has height."
        for text in ["M45. Done.",
                     "M45. " + Array(repeating: line, count: 12).joined(separator: "\n\n")] {
            let chat = try open()
            let keeper = try toTheEndUnderAFinger(chat)
            assertHolds(chat, "\(text.count) characters under the finger") {
                hold(chat.client, oneMore(text))
            }
            keeper.touchedInTest = false
            atNewest(chat.scroll, "\(text.count) characters, the finger up")
        }
    }

    /// The finger only rests on a chat that opened at its end: no move of the
    /// reader's own says they are there, and it still follows once it lifts.
    func testAFingerThatOnlyRestsAtTheEndIsFollowedOnceItLifts() throws {
        let line = "The part under review is read again here, in plain words, so the row has height."
        let short = turns(45)[43].text
        let long = "M45. " + Array(repeating: line, count: 12).joined(separator: "\n\n")
        // Also down to the phone's own lower edge: the button's line takes the
        // chat off that edge and its bottom inset with it, and no words move.
        for (text, toTheEdge) in [(short, false), (long, false), (short, true)] {
            let chat = try open()
            if toTheEdge {
                chat.window.frame = try XCTUnwrap(chat.window.windowScene).screen.bounds
                settle(chat.view, 40)
                SpokenScreen.wait { chat.scroll.adjustedContentInset.bottom > 0 }
                XCTAssertGreaterThan(chat.scroll.adjustedContentInset.bottom, 0,
                                     "the chat does not reach the phone's edge")
            }
            atNewest(chat.scroll, "opened")
            let keeper = try keeper(chat)
            keeper.touchedInTest = true
            assertHolds(chat, "\(text.count) characters under a resting finger") {
                hold(chat.client, oneMore(text))
            }
            keeper.touchedInTest = false
            assertButtonHides(chat, "\(text.count) characters, the resting finger up")
            atNewest(chat.scroll, "\(text.count) characters, the resting finger up")
        }
    }

    func testAShortChatStaysAtItsTopWhenAnEarlierPageLoads() throws {
        let list = (0..<40).map {
            ConversationTurn(seq: $0, kind: $0 % 2 == 0 ? "user" : "agent",
                             ts: now - 4000 + Double($0), text: "M\($0). Go.")
        }
        let chat = try open(list: list)
        chat.window.frame = CGRect(x: 0, y: 0, width: 390, height: 1500)
        settle(chat.view, 40)
        let rows = { Set(self.all(ChatPlaceMarkView.self, in: chat.view).map(\.id)) }
        let before = rows()
        drag(chat, to: 0)
        settle(chat.view, 40)
        SpokenScreen.wait { rows().count > before.count && button(chat) != nil }
        XCTAssertGreaterThan(rows().count, before.count, "no earlier page loaded")
        let first = try XCTUnwrap(before.min())
        let y = try XCTUnwrap(place(first, chat))
        XCTAssertLessThan(abs(y - top(of: chat.scroll)), 120, "the words being read moved")
        XCTAssertNotNil(button(chat), "taken to the end")
    }

    func testScrollingUpAfterwardsBringsTheButtonBack() throws {
        let chat = try open()
        let keeper = try toTheEndUnderAFinger(chat)
        keeper.touchedInTest = false
        assertButtonHides(chat, "at the end")
        scrollUp(chat, 150)
        wait("the button never came back") { self.button(chat) != nil }
        assertHolds(chat, "a message after scrolling up again") {
            hold(chat.client, plus(turns(45), 2))
        }
        wait("the count: \(label(chat))") { self.label(chat) == "2 new messages, go to them" }
    }

    /// What the resting check runs holds the view that holds the keeper, so
    /// it is dropped with the view.
    func testUnmountingTheChatLetsTheRestingCheckGo() throws {
        let chat = try open()
        let keeper = try keeper(chat)
        XCTAssertNotNil(keeper.rested, "the resting check was never set")
        chat.window.rootViewController = nil
        wait("the check was kept") { keeper.rested == nil }
    }

    func testAnotherConversationOpensOnItsNewest() throws {
        let chat = try open()
        scrollUp(chat)
        hold(chat.client, turns(45), reset: true, session: "another")
        chat.around.session = "another"
        settle(chat.view, 60)
        atNewest(chat.scroll, "another conversation")
        wait("the button stayed") { self.button(chat) == nil }
    }

    // MARK: - The helper's pane

    private func openHelper() throws -> (PhoneClient, UIView, UIScrollView) {
        let client = PhoneClient()
        feed(client, running: true)
        holdHelper(client, turns(45), reset: true)
        let host = UIHostingController(rootView: HelperConversationPane(
            client: client, session: session, agentId: "helper", label: "helper",
            row: nil, selected: true))
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(x: 0, y: 0, width: 390, height: 760)
        window.rootViewController = host
        window.makeKeyAndVisible()
        windows.append(window)
        wait("the helper's list never drew") {
            host.view.layoutIfNeeded()
            return self.all(UIScrollView.self, in: host.view)
                .contains { $0.contentSize.height > 900 }
        }
        settle(host.view, 40)
        let scroll = try XCTUnwrap(all(UIScrollView.self, in: host.view)
            .max { $0.contentSize.height < $1.contentSize.height })
        rest(scroll)
        return (client, host.view, scroll)
    }

    private func holdHelper(_ client: PhoneClient, _ list: [ConversationTurn],
                            reset: Bool = false) {
        hold(client, list, reset: reset,
             session: ConversationSubject.key(session: session, agent: "helper"))
    }

    func testTheHelperPaneFollowsAtTheBottomAndStaysWhereItIsLeft() throws {
        let (client, view, scroll) = try openHelper()
        holdHelper(client, plus(turns(45), 1))
        settle(view, 50)
        atNewest(scroll, "followed at the bottom")
        try quiet(view)
        // A finger does it. A pending `scrollTo` once took them back down.
        let keeper = try XCTUnwrap(all(ChatPlaceProbe.View.self, in: view).first?.keeper)
        keeper.touchedInTest = true
        scroll.setContentOffset(CGPoint(x: 0, y: scroll.contentOffset.y - 400), animated: false)
        settle(view, 30)
        try quiet(view)
        keeper.touchedInTest = false
        settle(view, 15)
        XCTAssertGreaterThan(gap(scroll), 100, "the pane did not scroll up")
        let left = scroll.contentOffset.y
        holdHelper(client, plus(turns(45), 3))
        settle(view, 50)
        XCTAssertEqual(scroll.contentOffset.y, left, accuracy: 1, "pulled down")
    }

    // MARK: - The button and the person's own acts

    private func button(_ chat: Chat) -> ChatPillMarkView? {
        all(ChatPillMarkView.self, in: chat.view).first { $0.window != nil }
    }

    private func label(_ chat: Chat) -> String { button(chat)?.spoken ?? "" }

    func testTheButtonCountsAndOnePressGoesToTheNewest() throws {
        let chat = try open()
        XCTAssertNil(button(chat), "no button at the bottom")
        scrollUp(chat)
        wait("no plain button: \(label(chat))") { self.label(chat) == "Go to the newest messages" }
        // On its own line under the chat, so no word is behind it.
        let mark = try XCTUnwrap(button(chat))
        let words = chat.scroll.convert(chat.scroll.bounds, to: nil).insetBy(dx: 0, dy: 1)
        XCTAssertFalse(mark.convert(mark.bounds, to: nil).intersects(words), "the button covers words")
        hold(chat.client, plus(turns(45), 2))
        wait("the count: \(label(chat))") { self.label(chat) == "2 new messages, go to them" }
        feed(chat.client, running: false, permissions: 1)
        wait("needs you: \(label(chat))") { self.label(chat) == "Needs your OK, go to it" }
        button(chat)?.press()
        settle(chat.view, 50)
        atNewest(chat.scroll, "one press takes them there")
        wait("the button clears") { self.button(chat) == nil }
    }

    func testTheirOwnMessageSentWhileScrolledUpGoesToIt() throws {
        let chat = try open()
        scrollUp(chat)
        chat.around.echoes = [CommChat.Echo(id: "own", text: "and one more thing", sentAt: now)]
        settle(chat.view, 50)
        atNewest(chat.scroll, "their own message")
    }

    // MARK: - Never dark

    /// Mixed like the Chief Agent's chat: one-liners, lists, a table, code and
    /// long reports. Rows of one height never showed the fault.
    private func mixed(_ i: Int) -> String {
        let line = "The part under review is read again here, in plain words, so the row has height."
        switch (i * 7) % 11 {
        case 0, 1, 2: return "M\(i). Go."
        case 3, 4: return "M\(i). " + line
        case 5, 6: return "M\(i).\n\n" + (0..<6).map { "- **Item \($0)**: \(line)" }.joined(separator: "\n")
        case 7: return "M\(i).\n\n" + Array(repeating: line, count: 30).joined(separator: "\n\n")
        case 8: return "M\(i).\n\n```\n" + Array(repeating: "let x = 1", count: 25).joined(separator: "\n") + "\n```\n\n" + line
        case 9: return "M\(i).\n\n| a | b |\n|---|---|\n" + (0..<12).map { "| row \($0) | \(line) |" }.joined(separator: "\n")
        default: return "M\(i). " + Array(repeating: line, count: 4).joined(separator: "\n\n")
        }
    }

    private func mixedTurn(_ i: Int) -> ConversationTurn {
        ConversationTurn(seq: i, kind: i % 3 == 0 ? "user" : "agent",
                         ts: now - 4000 + Double(i), text: mixed(i))
    }

    private func mixedTurns(_ count: Int) -> [ConversationTurn] { (0..<count).map(mixedTurn) }

    /// Points of message rows inside the visible part of the chat: 0 is dark.
    private func drawn(_ chat: Chat) -> CGFloat {
        let seen = CGRect(origin: chat.scroll.contentOffset, size: chat.scroll.bounds.size)
        return all(ChatPlaceMarkView.self, in: chat.view)
            .filter { $0.window != nil }
            .map { $0.convert($0.bounds, to: chat.scroll).intersection(seen) }
            .reduce(0) { $0 + ($1.isNull ? 0 : $1.height) }
    }

    /// Messages are on screen in every committed frame while `change` plays
    /// out, and still are at the end.
    private func assertNeverDark(_ chat: Chat, _ what: String, file: StaticString = #filePath,
                                 line: UInt = #line, _ change: () -> Void) {
        XCTAssertGreaterThan(drawn(chat), 0, "\(what): it opened dark", file: file, line: line)
        var dark = 0, total = 0
        let watch = CFRunLoopObserverCreateWithHandler(
            nil, CFRunLoopActivity.beforeWaiting.rawValue, true, 3_000_000) { [unowned self] _, _ in
                MainActor.assumeIsolated {
                    total += 1
                    if self.drawn(chat) < 1 { dark += 1 }
                }
            }
        CFRunLoopAddObserver(CFRunLoopGetMain(), watch, .commonModes)
        change()
        settle(chat.view, 50)
        CFRunLoopRemoveObserver(CFRunLoopGetMain(), watch, .commonModes)
        print("DRAWN \(what): dark in \(dark) of \(total) frames, \(drawn(chat)) pt at the end, gap \(gap(chat.scroll))")
        XCTAssertEqual(dark, 0, "\(what): dark in \(dark) of \(total) frames", file: file, line: line)
        XCTAssertGreaterThan(drawn(chat), 0, "\(what): it stayed dark", file: file, line: line)
    }

    private func helpers(_ chat: Chat, _ count: Int) {
        var agent = Agent()
        agent.sessionId = session
        agent.nickname = "Holds"
        agent.subagentRows = (0..<count).compactMap { n in
            try? JSONDecoder().decode(SubagentRow.self, from: Data(
                #"{"agent_id": "h\#(n)", "subagent_type": "Explore", "description": "Reads the part"}"#.utf8))
        }
        var snap = chat.client.snapshot
        snap.generatedAt += 1
        snap.agents.running = [agent]
        snap.agents.sleeping = []
        chat.client.snapshot = snap
    }

    func testHelpersComingAndGoingNeverEmptyTheChat() throws {
        let chat = try open(list: mixedTurns(40))
        assertNeverDark(chat, "helpers") {
            for n in [3, 1, 4, 0] { helpers(chat, n); settle(chat.view, 20) }
        }
        atNewest(chat.scroll, "helpers")
    }

    func testMessagesInTurnNeverEmptyTheChat() throws {
        var list = mixedTurns(40)
        let chat = try open(list: list)
        assertNeverDark(chat, "five in turn") {
            for _ in 0..<5 {
                list.append(mixedTurn(list.count))
                hold(chat.client, list)
                settle(chat.view, 25)
            }
        }
        atNewest(chat.scroll, "five in turn")
    }

    func testAPressAfterAMessageArrivedAboveLandsOnTheNewest() throws {
        let chat = try open(list: mixedTurns(40))
        scrollUp(chat, 1500)
        hold(chat.client, mixedTurns(41))
        wait("the count: \(label(chat))") { self.label(chat) == "1 new message, go to it" }
        SpokenScreen.wait { button(chat) != nil }
        assertNeverDark(chat, "a press after a message") { button(chat)?.press() }
        SpokenScreen.wait { abs(gap(chat.scroll)) <= 1 && button(chat) == nil }
        XCTAssertEqual(gap(chat.scroll), 0, accuracy: 1, "not at the end")
        XCTAssertNil(button(chat), "the button stayed")
    }

    func testAPressFromFarUpLandsOnTheNewest() throws {
        for (count, pages) in [(45, 1), (200, 6)] {
            let chat = try open(list: mixedTurns(count))
            for _ in 0..<pages { drag(chat, to: 0) }
            SpokenScreen.wait { button(chat) != nil }
            assertNeverDark(chat, "a press from \(pages) pages up") { button(chat)?.press() }
            SpokenScreen.wait { abs(gap(chat.scroll)) <= 1 && button(chat) == nil }
            XCTAssertEqual(gap(chat.scroll), 0, accuracy: 1, "\(pages) pages up: not at the end")
            XCTAssertNil(button(chat), "\(pages) pages up: the button stayed")
        }
    }

    /// A finger or its fling is still moving the chat as the button is pressed.
    func testAPressDuringAFlingLandsOnTheNewest() throws {
        let chat = try open(list: mixedTurns(60))
        drag(chat, to: max(0, chat.scroll.contentOffset.y - 6000))
        let keeper = try XCTUnwrap(all(ChatPlaceProbe.View.self, in: chat.view).first?.keeper)
        SpokenScreen.wait { button(chat) != nil }
        assertNeverDark(chat, "a press in a fling") {
            keeper.touchedInTest = true
            button(chat)?.press()
            settle(chat.view, 5)
            keeper.touchedInTest = false
        }
        SpokenScreen.wait { abs(gap(chat.scroll)) <= 1 }
        XCTAssertEqual(gap(chat.scroll), 0, accuracy: 1, "not at the end")
    }

    /// The correction after the press is held off (a finger down), so only
    /// the animated scroll decides where the chat rests. Its last frame can
    /// land after that correction on a busy phone, and must be the end too.
    func testThePressItselfAimsAtTheEnd() throws {
        let chat = try open(list: mixedTurns(45))
        drag(chat, to: max(0, chat.scroll.contentOffset.y - 3000))
        let keeper = try XCTUnwrap(all(ChatPlaceProbe.View.self, in: chat.view).first?.keeper)
        keeper.touchedInTest = true
        SpokenScreen.wait { button(chat) != nil }
        button(chat)?.press()
        settle(chat.view, 50)
        // With the finger still down: only the scroll decides where it rests.
        SpokenScreen.wait { abs(gap(chat.scroll)) <= 1 }
        keeper.touchedInTest = false
        XCTAssertEqual(gap(chat.scroll), 0, accuracy: 1, "the scroll aimed short of the end")
    }

    func testAChatOpensOnItsNewestWhateverItHolds() throws {
        for count in [31, 40, 45, 60, 90, 120] {
            let chat = try open(list: mixedTurns(count))
            XCTAssertGreaterThan(drawn(chat), 0, "\(count) messages: it opened dark")
            atNewest(chat.scroll, "\(count) messages")
        }
    }

    /// Opened with nothing held yet: the messages land in a chat already on
    /// screen, whole or a page at a time. Its top passing by on the way is
    /// not the reader scrolling up to it.
    func testAChatFilledAfterItOpenedRestsOnItsNewest() throws {
        for steps in [[45], [120], [10, 31, 60, 120]] {
            let chat = try open(list: [])
            for count in steps {
                hold(chat.client, mixedTurns(count))
                settle(chat.view, 10)
            }
            settle(chat.view, 40)
            XCTAssertGreaterThan(drawn(chat), 0, "\(steps): it stayed dark")
            atNewest(chat.scroll, "\(steps)")
            XCTAssertNil(button(chat), "\(steps): the button came, and nobody scrolled")
            XCTAssertLessThanOrEqual(Set(all(ChatPlaceMarkView.self, in: chat.view).map(\.id)).count,
                                     CommChat.shownAtFirst, "\(steps): an earlier page loaded by itself")
        }
    }

    /// On a busy phone the last frame of the chat's own scroll lands after the
    /// correction, on the end as it was before the last row grew. Near enough
    /// to count as the end, it stayed there, a line short. A reader's own few
    /// points up are left alone.
    func testALateFrameOfTheScrollDoesNotLeaveTheChatALineShort() throws {
        let chat = try open()
        let keeper = try keeper(chat)
        keeper.toEnd()
        chat.scroll.setContentOffset(
            CGPoint(x: 0, y: chat.scroll.contentOffset.y - 46.0 / 3), animated: false)
        XCTAssertGreaterThan(gap(chat.scroll), Self.resting, "the late frame did not land")
        atNewest(chat.scroll, "a late frame")
        settle(chat.view, 40)
        drag(chat, to: chat.scroll.contentOffset.y - 25)
        settle(chat.view, 40)
        XCTAssertEqual(gap(chat.scroll), 25, accuracy: 1, "the reader's own place was taken")
    }

    /// Reaching the top loads one earlier page, above the words being read.
    func testReachingTheTopLoadsOnePageAndHoldsThePlace() throws {
        let chat = try open(list: mixedTurns(200))
        let rows = { Set(self.all(ChatPlaceMarkView.self, in: chat.view).map(\.id)) }
        let before = rows()
        drag(chat, to: 0)
        SpokenScreen.wait { rows().count >= before.count + CommChat.shownPerPress }
        let after = rows()
        XCTAssertEqual(after.count, before.count + CommChat.shownPerPress, "not one page")
        XCTAssertGreaterThan(drawn(chat), 0, "it went dark")
        let first = try XCTUnwrap(before.min())
        let y = try XCTUnwrap(place(first, chat))
        XCTAssertLessThan(abs(y - top(of: chat.scroll)), 120, "the words being read moved")
    }

    /// Messages taller than the screen, one close behind another: the chat's
    /// own scroll to them is not the reader leaving, so no button comes.
    func testTallMessagesAtTheBottomAreFollowed() throws {
        for turnsApart in [1, 4, 10, 40] {
            var list = mixedTurns(40)
            let chat = try open(list: list)
            for _ in 0..<4 {
                list.append(ConversationTurn(seq: list.count, kind: "agent", ts: now + Double(list.count),
                                             text: mixed(12)))
                hold(chat.client, list)
                settle(chat.view, turnsApart)
            }
            settle(chat.view, 60)
            atNewest(chat.scroll, "tall messages, \(turnsApart) turns apart")
            XCTAssertNil(button(chat), "\(turnsApart) turns apart: the button came, and nobody scrolled")
        }
    }

    /// The helper's pane is lazy too, with no jump of its own onto a guess.
    func testTheHelperPaneNeverGoesDark() throws {
        let (client, view, scroll) = try openHelper()
        for count in [46, 48, 51] {
            holdHelper(client, plus(turns(45), count - 45))
            settle(view, 40)
            atNewest(scroll, "the helper's pane at \(count)")
        }
    }
}
