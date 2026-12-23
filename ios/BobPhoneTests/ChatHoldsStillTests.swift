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
    }

    private struct Hosted: View {
        @ObservedObject var client: PhoneClient
        @ObservedObject var around: Around
        let session: String

        var body: some View {
            VStack(spacing: 0) {
                Color.clear.frame(height: around.above)
                CommChatView(client: client, session: around.session ?? session,
                             selected: true,
                             status: "ready", echoes: around.echoes, name: "Holds",
                             typing: around.typing, checking: around.checking)
                Color.clear.frame(height: around.keyboard)
            }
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

    private func feed(_ client: PhoneClient, running: Bool, permissions: Int = 0) {
        var agent = Agent()
        agent.sessionId = session
        agent.nickname = "Holds"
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

    private func open(_ count: Int = 45, running: Bool = false) throws -> Chat {
        let client = PhoneClient()
        feed(client, running: running)
        hold(client, turns(count), reset: true)
        let around = Around()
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
            return !self.all(ChatPlaceMarkView.self, in: host.view).isEmpty
        }
        settle(host.view, 40)
        let mark = try XCTUnwrap(all(ChatPlaceMarkView.self, in: host.view).first)
        var parent: UIView? = mark
        while let next = parent, !(next is UIScrollView) { parent = next.superview }
        return Chat(client: client, around: around, view: host.view,
                    scroll: try XCTUnwrap(parent as? UIScrollView), window: window)
    }

    // MARK: - Reading the screen

    private func gap(_ scroll: UIScrollView) -> CGFloat {
        scroll.contentSize.height + scroll.adjustedContentInset.bottom
            - (scroll.contentOffset.y + scroll.bounds.height)
    }

    /// Where following rests: the foot row on the lower edge, the stack's
    /// 12 pt of padding below it.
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

    func testANewMessageLeavesTheWordsWhereTheyAre() throws {
        let chat = try open()
        scrollUp(chat)
        assertHolds(chat, "a new message") { hold(chat.client, plus(turns(45), 1)) }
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
        assertHolds(chat, "the working line") {
            feed(chat.client, running: true)
            settle(chat.view, 8)
            feed(chat.client, running: false)
        }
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

    // MARK: - Follows

    func testAtTheBottomANewMessageIsFollowed() throws {
        let chat = try open()
        assertFollows(chat, "a new message") { hold(chat.client, plus(turns(45), 1)) }
    }

    func testAtTheBottomTenMessagesAreFollowed() throws {
        let chat = try open()
        assertFollows(chat, "ten in a row") {
            for n in 1...10 {
                hold(chat.client, plus(turns(45), n))
                settle(chat.view, 3)
            }
        }
    }

    func testAtTheBottomAPermissionAndTheKeyboardAreFollowed() throws {
        let chat = try open()
        assertFollows(chat, "a permission") { feed(chat.client, running: false, permissions: 1) }
        assertFollows(chat, "the keyboard") {
            chat.around.keyboard = 300
            chat.around.typing = true
        }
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
    }

    func testAtTheBottomToolStepsAndTheirReceiptAreFollowed() throws {
        let chat = try open(running: true)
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
    }

    func testAtTheBottomACardIsFollowed() throws {
        let chat = try open()
        let shape = try XCTUnwrap(try JSONDecoder().decode(
            CommChat.Shape.self,
            from: Data(#"{"kind": "milestone", "title": "Built", "body": "Checked."}"#.utf8)))
        var list = turns(45)
        list.append(ConversationTurn(seq: 45, kind: "agent", ts: now, text: words(45),
                                     shape: shape))
        assertFollows(chat, "a card") { hold(chat.client, list) }
    }

    func testAtTheBottomTheWorkingLineIsFollowed() throws {
        let chat = try open()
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
        scroll.setContentOffset(CGPoint(x: 0, y: scroll.contentOffset.y - 400), animated: false)
        settle(view, 30)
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
        let height = chat.scroll.bounds.height
        scrollUp(chat)
        wait("no plain button: \(label(chat))") { self.label(chat) == "Go to the newest messages" }
        XCTAssertEqual(chat.scroll.bounds.height, height, "the button took height")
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
}
