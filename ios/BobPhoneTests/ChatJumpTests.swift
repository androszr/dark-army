import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// The jump to the newest (`plans/2026-12-22-phone-redesign/chat-jump-rules.md`):
/// its numbers, and one press from the top of a long chat in a real window.
@MainActor
final class ChatJumpTests: XCTestCase {
    private let session = "jump"
    private var windows: [UIWindow] = []

    override func tearDown() async throws {
        for window in windows {
            window.rootViewController = nil
            window.isHidden = true
        }
        windows = []
        ChatChrome.shared.fieldOwner = ""
        ChatChrome.shared.jumpLabel = ""
        try await super.tearDown()
    }

    func testTheNumbers() {
        XCTAssertEqual(ChatJump.glideSeconds, 0.25)
        XCTAssertEqual(ChatJump.start(offset: 0, end: 10_000, viewport: 600, reduced: false), 9550)
        XCTAssertEqual(ChatJump.start(offset: 9800, end: 10_000, viewport: 600, reduced: false), 9800)
        XCTAssertEqual(ChatJump.start(offset: 0, end: 10_000, viewport: 600, reduced: true), 10_000)
        XCTAssertEqual(ChatJump.position(elapsed: 0, from: 100, end: 500), 100)
        XCTAssertEqual(ChatJump.position(elapsed: 0.25, from: 100, end: 500), 500)
        XCTAssertEqual(ChatJump.distance(offset: 0, end: 1800, viewport: 600), "near")
        XCTAssertEqual(ChatJump.distance(offset: 0, end: 1801, viewport: 600), "far")
    }

    /// One line, several paragraphs, a list, a table and a code block, so the
    /// rows' heights are anything but even.
    private func words(_ i: Int) -> String {
        let line = "The part under review is read again here."
        switch i % 5 {
        case 0: return "M\(i). \(line)"
        case 1: return "M\(i). " + Array(repeating: line, count: 6).joined(separator: "\n\n")
        case 2: return "M\(i).\n\n- one\n- two\n- three\n- four"
        case 3: return "M\(i).\n\n| Part | State |\n| --- | --- |\n| pin | done |\n| map | open |"
        default: return "M\(i).\n\n```\nswift build\nswift test\n```"
        }
    }

    private func turns(_ count: Int) -> [ConversationTurn] {
        (0..<count).map { i in
            ConversationTurn(seq: i, kind: i % 2 == 0 ? "user" : "agent",
                             ts: Date().timeIntervalSince1970 - Double(count - i),
                             text: words(i))
        }
    }

    private func hold(_ client: PhoneClient, _ list: [ConversationTurn], reset: Bool = true) {
        let next = (list.last?.seq ?? -1) + 1
        client.conversationCache.apply(
            ConversationPage(available: true, provider: "claude", key: "1", reset: reset,
                             turns: list, nextSeq: next, total: next),
            session: session)
    }

    private func turn(_ seconds: TimeInterval) {
        RunLoop.main.run(until: Date().addingTimeInterval(seconds))
    }

    /// `turn`, then as long as a busy Mac needs, at most ten seconds more.
    private func turn(_ seconds: TimeInterval, until done: () -> Bool) {
        turn(seconds)
        let deadline = Date().addingTimeInterval(10)
        while !done(), Date() < deadline { turn(0.05) }
    }

    /// Waits until the chat has finished opening: at its end, and still for
    /// ten looks in a row.
    private func rest(_ scroll: UIScrollView) {
        var last: [CGFloat] = []
        var still = 0
        turn(0) {
            let now = [scroll.contentSize.height, scroll.contentOffset.y, scroll.bounds.height]
            still = now == last ? still + 1 : 0
            last = now
            return still >= 10 && gap(scroll) <= 14
        }
    }

    private func all<T: UIView>(_ type: T.Type, in view: UIView) -> [T] {
        var out: [T] = []
        if let hit = view as? T { out.append(hit) }
        for sub in view.subviews { out += all(type, in: sub) }
        return out
    }

    private struct Chat {
        let client: PhoneClient
        let window: UIWindow
        let view: UIView
        let scroll: UIScrollView
    }

    /// Where the sign over the field stands, for the overlap check.
    private final class SignView: UIView {}
    private struct Sign: UIViewRepresentable {
        func makeUIView(context: Context) -> SignView { SignView() }
        func updateUIView(_ view: SignView, context: Context) {}
    }

    private func open(_ count: Int, owner: String = "", width: CGFloat = 390,
                      height: CGFloat = 760, size: UIContentSizeCategory = .large,
                      sign: Bool = false) throws -> Chat {
        let client = PhoneClient()
        client.snapshot.generatedAt = 1
        hold(client, turns(count))
        let beside = sign ? AnyView(Text(ChatPageRules.working(72, helpers: 2))
            .lookFont(.detail, .semibold)
            .frame(minHeight: 44)
            .background(Sign())) : nil
        let chat = CommChatView(client: client, session: session, selected: true,
                                status: "ready", echoes: [], asksInField: true,
                                chromeOwner: owner, beside: beside)
            .environmentObject(PhoneSheetRouter())
        let host = UIHostingController(rootView: chat)
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(x: 0, y: 0, width: width, height: height)
        window.traitOverrides.preferredContentSizeCategory = size
        window.rootViewController = host
        window.makeKeyAndVisible()
        windows.append(window)
        turn(1.5) { !all(ChatPlaceProbe.View.self, in: host.view).isEmpty }
        let probe = try XCTUnwrap(all(ChatPlaceProbe.View.self, in: host.view).first)
        var parent: UIView? = probe
        while let next = parent, !(next is UIScrollView) { parent = next.superview }
        let scroll = try XCTUnwrap(parent as? UIScrollView)
        rest(scroll)
        return Chat(client: client, window: window, view: host.view, scroll: scroll)
    }

    /// A person's scroll to `y`.
    private func stand(_ chat: Chat, at y: CGFloat) {
        let probe = all(ChatPlaceProbe.View.self, in: chat.view).first
        probe?.keeper?.touchedInTest = true
        chat.scroll.setContentOffset(CGPoint(x: 0, y: y), animated: false)
        turn(0.5)
        probe?.keeper?.touchedInTest = false
        turn(0.3)
    }

    private func drawn(_ chat: Chat) -> Int {
        all(ChatPlaceMarkView.self, in: chat.view).count
    }

    /// Up to the top again and again, each time drawing *Show earlier*'s next
    /// page, until at least `rows` are drawn; then stand at the very top.
    private func showEarlier(_ chat: Chat, rows: Int) {
        for _ in 0..<30 where drawn(chat) < rows {
            let had = drawn(chat)
            stand(chat, at: 0)
            turn(0.4)
            // The next page loads on arriving at the top. On a slow machine
            // the chat may still stand there: come from further down.
            if drawn(chat) == had { stand(chat, at: chat.scroll.bounds.height) }
        }
        XCTAssertGreaterThanOrEqual(drawn(chat), rows)
        stand(chat, at: 0)
    }

    private func gap(_ scroll: UIScrollView) -> CGFloat {
        scroll.contentSize.height + scroll.adjustedContentInset.bottom
            - (scroll.contentOffset.y + scroll.bounds.height)
    }

    private func pill(_ chat: Chat) -> ChatPillMarkView? {
        all(ChatPillMarkView.self, in: chat.view).first { $0.window != nil }
    }

    /// Where the chat stood, for a button that is not there.
    private func stood(_ chat: Chat) -> String {
        let reading = all(ChatPlaceProbe.View.self, in: chat.view).first?.keeper?.reading()
        return "\(gap(chat.scroll)) from the end, \(drawn(chat)) rows, "
            + "reading \(String(describing: reading))"
    }

    /// The tallest stretch of the visible chat with no message row on it.
    /// Visible leaves out what the safe area covers; the foot, the 13 points
    /// kept under the last message, is no empty stretch. Blank past the end
    /// still counts.
    private func widestBare(_ chat: Chat) -> CGFloat {
        let inset = chat.scroll.adjustedContentInset
        let area = chat.scroll.convert(chat.scroll.bounds.inset(
            by: UIEdgeInsets(top: inset.top, left: 0, bottom: inset.bottom, right: 0)), to: nil)
        let end = chat.scroll.convert(CGPoint(x: 0, y: chat.scroll.contentSize.height), to: nil).y
        let foot = max(0, min(area.maxY, end) - max(area.minY, end - 13))
        let rows = all(ChatPlaceMarkView.self, in: chat.view)
            .filter { $0.window != nil }
            .map { $0.convert($0.bounds, to: nil) }
            .filter { $0.maxY > area.minY && $0.minY < area.maxY }
            .sorted { $0.minY < $1.minY }
        var edge = area.minY
        var worst: CGFloat = 0
        for row in rows {
            worst = max(worst, row.minY - edge)
            edge = max(edge, row.maxY)
        }
        return max(worst, area.maxY - edge - foot)
    }

    /// Presses the pill; the seconds until the chat rests at `rest`. Every
    /// committed frame from the press to a second after arrival is looked at.
    private func press(_ chat: Chat, rest: CGFloat) throws -> TimeInterval {
        let button = try XCTUnwrap(pill(chat), "no jump button while scrolled up")
        var bare: CGFloat = 0
        var frames = 0
        let sample = { [unowned self] in
            MainActor.assumeIsolated {
                bare = max(bare, self.widestBare(chat))
                frames += 1
            }
        }
        let watch = CFRunLoopObserverCreateWithHandler(
            nil, CFRunLoopActivity.beforeWaiting.rawValue, true, 3_000_000) { _, _ in sample() }
        CFRunLoopAddObserver(CFRunLoopGetMain(), watch, .commonModes)
        defer { CFRunLoopRemoveObserver(CFRunLoopGetMain(), watch, .commonModes) }
        let started = Date()
        button.press()
        let deadline = started.addingTimeInterval(5)
        while abs(gap(chat.scroll) - rest) > 1, Date() < deadline { turn(0.016) }
        let took = Date().timeIntervalSince(started)
        XCTAssertEqual(gap(chat.scroll), rest, accuracy: 1, "not where a fresh chat rests")
        let after = Date().addingTimeInterval(1)
        while Date() < after { turn(0.016) }
        XCTAssertEqual(gap(chat.scroll), rest, accuracy: 1, "moved after arriving")
        XCTAssertGreaterThan(frames, 10, "the frames were not seen")
        XCTAssertLessThanOrEqual(bare, 60, "an empty stretch on the way")
        return took
    }

    private func median(_ values: [TimeInterval]) -> TimeInterval {
        values.sorted()[values.count / 2]
    }

    func testFromFarUpItTakesAsLongAsFromTwoScreens() throws {
        for width in [CGFloat(375), 402] {
            // The same press on a short chat says how fast this machine is:
            // a busy CI runner is allowed more, a long chat never is.
            let short = try open(30, width: width)
            let shortRest = gap(short.scroll)
            var plain: [TimeInterval] = []
            for _ in 0..<5 {
                stand(short, at: 0)
                plain.append(try press(short, rest: shortRest))
            }
            let base = median(plain)
            let chat = try open(400, width: width)
            let rest = gap(chat.scroll)
            showEarlier(chat, rows: 300)
            var far: [TimeInterval] = []
            var near: [TimeInterval] = []
            for _ in 0..<5 {
                stand(chat, at: 0)
                XCTAssertGreaterThanOrEqual(drawn(chat), 300)
                far.append(try press(chat, rest: rest))
                stand(chat, at: chat.scroll.contentOffset.y - 2 * chat.scroll.bounds.height)
                near.append(try press(chat, rest: rest))
            }
            let top = median(far), two = median(near)
            // Quickest against quickest: a busy runner only ever adds time, and
            // a jump that costs more from far up is slower in its best run too.
            XCTAssertLessThanOrEqual(
                abs(try XCTUnwrap(far.min()) - (try XCTUnwrap(near.min()))), max(0.1, base / 3),
                "width \(width): far \(far), near \(near)")
            XCTAssertLessThan(top, max(0.6, base * 2), "a short chat took \(base)")
            XCTAssertLessThan(two, max(0.6, base * 2), "a short chat took \(base)")
        }
    }

    /// The environment's Reduce Motion cannot be set here, so the keeper's
    /// own call is made as the button makes it with it on.
    func testWithReducedMotionTheEndIsThereInTheNextFrame() throws {
        let chat = try open(120)
        // A slow machine is still opening the chat after `open`'s wait; its
        // rest is the end itself, not where it stood on the way there.
        turn(0) { abs(gap(chat.scroll)) <= 1 }
        let rest = gap(chat.scroll)
        XCTAssertEqual(rest, 0, accuracy: 1, "a fresh chat stands short of its end")
        showEarlier(chat, rows: 90)
        let keeper = try XCTUnwrap(all(ChatPlaceProbe.View.self, in: chat.view).first?.keeper)
        keeper.jumpToEnd(reduced: true)
        turn(0.02)
        XCTAssertEqual(gap(chat.scroll), rest, accuracy: 1)
    }

    func testTheButtonCoversNothingAtEitherWidthSizeAndKeyboard() throws {
        for width in [CGFloat(375), 402] {
            for size in [UIContentSizeCategory.large, .accessibilityExtraExtraExtraLarge] {
                let chat = try open(60, width: width, size: size, sign: true)
                stand(chat, at: 0)
                func check(_ spoken: String) throws {
                    turn(0.5) { pill(chat)?.spoken == spoken }
                    let button = try XCTUnwrap(pill(chat), stood(chat))
                    XCTAssertEqual(button.spoken, spoken)
                    let frame = button.convert(button.bounds, to: nil)
                    let words = chat.scroll.convert(chat.scroll.bounds, to: nil)
                        .insetBy(dx: 0, dy: 1)
                    let sign = try XCTUnwrap(all(SignView.self, in: chat.view).first)
                    let what = "width \(width), \(size.rawValue): \(spoken)"
                    XCTAssertFalse(frame.intersects(words), "over words, " + what)
                    XCTAssertFalse(frame.intersects(sign.convert(sign.bounds, to: nil)
                        .insetBy(dx: 0, dy: 1)), "over the working sign, " + what)
                    XCTAssertGreaterThanOrEqual(frame.minX, 0, what)
                    XCTAssertLessThanOrEqual(frame.maxX, width + 0.5, what)
                }
                try check(CommChat.newestSpoken(unseen: 0, needsOK: false))
                // Two more messages, one the person's and one his.
                hold(chat.client, turns(62), reset: false)
                try check(CommChat.newestSpoken(unseen: 2, needsOK: false))
            }
        }
    }

    // MARK: - over the real dock and field

    /// A lead's page as the app draws it, asking something or not.
    private func leadPage(question: Bool, width: CGFloat,
                          size: UIContentSizeCategory) throws -> Chat {
        var row: [String: Any] = ["session_id": session, "nickname": "Mira"]
        if question {
            row["questions"] = [["id": "ask-1", "text": "Keep the old trail search?",
                                 "options": ["Keep it", "Remove it"]]]
        }
        let raw: [String: Any] = [
            "generated_at": Date().timeIntervalSince1970,
            "mission": ["available": true, "alive": true, "session_id": session, "tabs": []],
            "agents": [question ? "waiting" : "sleeping": [row]],
        ]
        let client = PhoneClient()
        client.snapshot = try JSONDecoder().decode(
            Snapshot.self, from: JSONSerialization.data(withJSONObject: raw))
        client.status = .live
        client.clock.lastHeard = Date()
        client.chatDrafts.clear(ChatDrafts.leadKey(""))
        hold(client, turns(60))
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(x: 0, y: 0, width: width, height: 852)
        window.traitOverrides.preferredContentSizeCategory = size
        let host = UIHostingController(rootView: NavigationStack {
            CommView(client: client, selected: true).toolbar(.hidden, for: .navigationBar)
        }.environmentObject(PhoneSheetRouter()))
        window.rootViewController = host
        window.makeKeyAndVisible()
        windows.append(window)
        turn(1.5) { !all(ChatPlaceProbe.View.self, in: window).isEmpty }
        let probe = try XCTUnwrap(all(ChatPlaceProbe.View.self, in: window).first)
        var parent: UIView? = probe
        while let next = parent, !(next is UIScrollView) { parent = next.superview }
        let scroll = try XCTUnwrap(parent as? UIScrollView)
        rest(scroll)
        return Chat(client: client, window: window, view: window, scroll: scroll)
    }

    private func mark(_ kind: String, _ chat: Chat) -> CGRect? {
        all(ChatFrameMarkView.self, in: chat.view)
            .first { $0.kind == kind && $0.window != nil }
            .map { $0.convert($0.bounds, to: nil) }
    }

    private func assertClear(_ frame: CGRect, of other: CGRect, _ what: String,
                             file: StaticString = #filePath, line: UInt = #line) {
        XCTAssertFalse(frame.intersects(other.insetBy(dx: 0, dy: 1)),
                       "\(what): \(frame) meets \(other)", file: file, line: line)
    }

    func testTheButtonMeetsNeitherTheQuestionNorTheField() throws {
        for width in [CGFloat(375), 402] {
            for size in [UIContentSizeCategory.large, .accessibilityExtraExtraExtraLarge] {
                for (question, kind) in [(true, "ask"), (false, "field")] {
                    let chat = try leadPage(question: question, width: width, size: size)
                    stand(chat, at: 0)
                    func check(unseen: Int) throws {
                        let spoken = CommChat.newestSpoken(unseen: unseen, needsOK: false)
                        turn(0.5) { pill(chat)?.spoken == spoken }
                        let what = "width \(width), \(size.rawValue), \(kind), \(unseen) new"
                        let button = try XCTUnwrap(pill(chat), "\(what): \(stood(chat))")
                        XCTAssertEqual(button.spoken, spoken, what)
                        assertClear(button.convert(button.bounds, to: nil),
                                    of: try XCTUnwrap(mark(kind, chat), what), what)
                    }
                    try check(unseen: 0)
                    hold(chat.client, turns(62), reset: false)
                    try check(unseen: 2)
                }
            }
        }
    }

    func testWithTheKeyboardUpTwoNewStandInTheStripClearOfTheField() throws {
        for width in [CGFloat(375), 402] {
            for size in [UIContentSizeCategory.large, .accessibilityExtraExtraExtraLarge] {
                let chat = try leadPage(question: false, width: width, size: size)
                let text = try XCTUnwrap(all(CyberTextView.self, in: chat.view).first)
                XCTAssertTrue(text.becomeFirstResponder())
                turn(1.0) { ChatChrome.shared.fieldOwner == "lead" }
                XCTAssertEqual(ChatChrome.shared.fieldOwner, "lead", "the field has no caret")
                stand(chat, at: 0)
                let none = CommChat.newestLabel(unseen: 0, needsOK: false)
                turn(0) { pill(chat) == nil && ChatChrome.shared.jumpLabel == none }
                XCTAssertNil(pill(chat), "the chat draws none of its own")
                XCTAssertEqual(ChatChrome.shared.jumpLabel, none)
                let strip = UIHostingController(rootView: FocusStrip(
                    face: LookTopFace(slug: "overwatch", state: .quiet), name: "Chief Agent",
                    state: "Working", count: 3))
                XCTAssertLessThanOrEqual(
                    strip.sizeThatFits(in: CGSize(width: width, height: 200)).width, width + 0.5)
                hold(chat.client, turns(62), reset: false)
                let label = CommChat.newestLabel(unseen: 2, needsOK: false)
                turn(0.8) { pill(chat) == nil && ChatChrome.shared.jumpLabel == label
                    && mark("strip-jump", chat) != nil }
                let what = "width \(width), \(size.rawValue)"
                XCTAssertNil(pill(chat), what)
                XCTAssertEqual(ChatChrome.shared.jumpLabel, label, what)
                let button = try XCTUnwrap(mark("strip-jump", chat), what)
                assertClear(button, of: try XCTUnwrap(mark("field", chat), what), what)
                XCTAssertGreaterThanOrEqual(button.minX, 0, what)
                XCTAssertLessThanOrEqual(button.maxX, width + 0.5, what)
                ChatChrome.shared.jumpSignal += 1
                turn(1.5) { gap(chat.scroll) <= 14 }
                XCTAssertLessThanOrEqual(gap(chat.scroll), 14, what)
                // The app has one lead's page. This one's late blur would
                // take the caret's owner from the next, so it goes first.
                chat.window.endEditing(true)
                turn(0.3) { ChatChrome.shared.fieldOwner.isEmpty }
                XCTAssertEqual(ChatChrome.shared.fieldOwner, "", what)
                chat.window.rootViewController = nil
                chat.window.isHidden = true
                turn(0.1)
            }
        }
    }
}
