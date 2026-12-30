import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// The field keeps its text view, its words and its pictures while it changes
/// shape, and the strip stands only while the field has the caret.
@MainActor
final class MessageFieldFocusTests: XCTestCase {
    private var windows: [UIWindow] = []

    override func tearDown() async throws {
        for window in windows {
            window.endEditing(true)
            window.isHidden = true
            window.rootViewController = nil
        }
        windows = []
        ChatChrome.shared.fieldOwner = ""
        ChatChrome.shared.jumpLabel = ""
        ChatChrome.shared.standIn = ""
        _ = PhoneRouter.shared.takeQueue()
        try await super.tearDown()
    }

    // MARK: - the real bar and field, on a lead's page

    private func pause(_ seconds: TimeInterval = 0.8) {
        RunLoop.main.run(until: Date().addingTimeInterval(seconds))
    }

    /// `pause`, then as long as a busy Mac needs, at most ten seconds more.
    private func pause(_ seconds: TimeInterval = 0.8, until done: () -> Bool) {
        pause(seconds)
        let deadline = Date().addingTimeInterval(10)
        while !done(), Date() < deadline { pause(0.05) }
    }

    private func find<T: UIView>(_ type: T.Type, in view: UIView) -> T? {
        if let hit = view as? T { return hit }
        return view.subviews.lazy.compactMap { self.find(type, in: $0) }.first
    }

    /// The top of the chat in the window: what the bar or the strip leaves.
    private func chatTop(_ window: UIWindow) throws -> CGFloat {
        let probe = try XCTUnwrap(find(ChatPlaceProbe.View.self, in: window))
        var parent: UIView? = probe
        while let next = parent, !(next is UIScrollView) { parent = next.superview }
        let scroll = try XCTUnwrap(parent)
        return scroll.convert(scroll.bounds, to: nil).minY
    }

    private func leadPage(token: String) throws -> (PhoneClient, UIWindow) {
        let now = Date().timeIntervalSince1970
        let raw: [String: Any] = [
            "generated_at": now,
            "mission": ["available": true, "alive": true, "session_id": "lead-s", "tabs": []],
            "agents": ["sleeping": [["session_id": "lead-s", "nickname": "Mira"]]],
        ]
        let client = PhoneClient()
        client.standForTests(record: PairingRecord(token: token, host: "10.255.0.8",
                                                   port: 19875, deviceId: "d"))
        client.snapshot = try JSONDecoder().decode(
            Snapshot.self, from: JSONSerialization.data(withJSONObject: raw))
        client.status = .live
        client.clock.lastHeard = Date()
        client.conversationCache.apply(
            ConversationPage(available: true, provider: "claude", key: "1", reset: true,
                             turns: [ConversationTurn(seq: 0, kind: "agent", ts: now,
                                                      text: "Ready when you are.")],
                             nextSeq: 1, total: 1),
            session: "lead-s")
        client.chatDrafts.clear(ChatDrafts.leadKey(""))
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        // Never taller than the glass: on a shorter iPhone the page's foot would
        // hang below the screen, where the keyboard cannot push it up.
        window.frame = CGRect(x: 0, y: 0, width: 393,
                              height: min(852, scene.screen.bounds.height))
        window.rootViewController = UIHostingController(rootView: NavigationStack {
            CommView(client: client, selected: true).toolbar(.hidden, for: .navigationBar)
        }.environmentObject(PhoneSheetRouter()))
        window.makeKeyAndVisible()
        windows.append(window)
        pause(1.5) {
            find(CyberTextView.self, in: window) != nil
                && find(ChatPlaceProbe.View.self, in: window) != nil
        }
        return (client, window)
    }

    // MARK: - the Chief Agent's Queue | Chat switch, in his real tab

    private func chiefSnapshot(asks: [[String: Any]] = [],
                               heAsks: Bool = false) throws -> Snapshot {
        let now = Date().timeIntervalSince1970
        var chief: [String: Any] = ["session_id": "chief-s", "nickname": "Chief"]
        if heAsks {
            chief["questions"] = [["id": "his-1", "text": "Ship it today?",
                                   "options": ["Yes", "No"]]]
        }
        let raw: [String: Any] = [
            "generated_at": now,
            "mission": ["available": true, "chief_asks": asks,
                        "tabs": [["id": "chief-t", "chief": true, "alive": true,
                                  "session_id": "chief-s"]]],
            "agents": [heAsks ? "waiting" : "sleeping": [chief]],
        ]
        return try JSONDecoder().decode(
            Snapshot.self, from: JSONSerialization.data(withJSONObject: raw))
    }

    private func ask(_ id: String, snoozedUntil: Double = 0) -> [String: Any] {
        ["id": id, "who": "Cipher", "question": "Which search do we keep?", "lane": "blocking",
         "snoozed_until": snoozedUntil,
         "options": [["label": "The new one"], ["label": "The old one"]]]
    }

    /// The invisible marks the page hangs on the things a test looks for.
    private func marks(_ view: UIView) -> [ChatFrameMarkView] {
        var out: [ChatFrameMarkView] = []
        if let mark = view as? ChatFrameMarkView { out.append(mark) }
        for sub in view.subviews { out += marks(sub) }
        return out
    }

    private func has(_ kind: String, in window: UIWindow) -> Bool {
        marks(window).contains { $0.kind == kind }
    }

    private func fields(_ view: UIView) -> [String] {
        var out: [String] = []
        if let field = view as? UITextField { out.append(field.text ?? "") }
        for sub in view.subviews { out += fields(sub) }
        return out
    }

    func testTheQueueSwitchIsAlwaysThereAndASwitchLosesNothing() throws {
        let client = PhoneClient()
        client.standForTests(record: PairingRecord(token: "switch-test", host: "10.255.0.8",
                                                   port: 19875, deviceId: "d"))
        client.snapshot = try chiefSnapshot()
        client.status = .live
        client.clock.lastHeard = Date()
        client.chatDrafts.clear(ChatDrafts.chiefKey)
        let now = Date().timeIntervalSince1970
        client.conversationCache.apply(
            ConversationPage(available: true, provider: "claude", key: "1", reset: true,
                             turns: (0..<30).map {
                                 ConversationTurn(seq: $0, kind: $0 % 2 == 0 ? "user" : "agent",
                                                  ts: now, text: "M\($0). The search again.")
                             },
                             nextSeq: 30, total: 30),
            session: "chief-s")
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(x: 0, y: 0, width: 393, height: 852)
        window.rootViewController = UIHostingController(rootView: NavigationStack {
            CommView(client: client, selected: true, chief: true)
                .modifier(PhoneTopBar(tab: .chief, answersSignals: true, client: client,
                                      outbox: OutboxStore(), pairing: PairingStore(),
                                      onForget: {}, onMask: {}))
                .toolbar(.hidden, for: .navigationBar)
        }.environmentObject(PhoneSheetRouter()).environmentObject(PhoneProjectChoice()))
        window.makeKeyAndVisible()
        windows.append(window)

        // The switch and its number: at zero, all put off, and a silent Mac.
        pause(0.5) { has("panes Queue \u{00B7} 0", in: window) }
        XCTAssertTrue(has("panes Queue \u{00B7} 0", in: window), "no questions")
        client.snapshot = try chiefSnapshot(
            asks: [ask("later", snoozedUntil: Date().timeIntervalSince1970 + 3600)])
        pause(0.2) { has("panes Queue \u{00B7} 0 \u{00B7} 1 snoozed", in: window) }
        XCTAssertTrue(has("panes Queue \u{00B7} 0 \u{00B7} 1 snoozed", in: window), "all snoozed")
        client.status = .unreachable
        client.clock.lastHeard = Date().addingTimeInterval(-720)
        pause(0.2)
        XCTAssertTrue(has("panes Queue \u{00B7} 0 \u{00B7} 1 snoozed", in: window), "a silent Mac")

        // To the queue, with half a message in the field and the caret in it.
        client.status = .live
        client.clock.lastHeard = Date()
        client.snapshot = try chiefSnapshot(asks: [ask("q0"), ask("q1")])
        client.chatDrafts.setText("half a message", for: ChatDrafts.chiefKey)
        pause(0.2) { has("panes Queue \u{00B7} 2", in: window) }
        XCTAssertTrue(has("panes Queue \u{00B7} 2", in: window))
        XCTAssertFalse(has("queue", in: window), "the tab opens on the chat")
        let text = try XCTUnwrap(find(CyberTextView.self, in: window))
        let probe = try XCTUnwrap(find(ChatPlaceProbe.View.self, in: window))
        var above: UIView? = probe
        while let next = above, !(next is UIScrollView) { above = next.superview }
        let scroll = try XCTUnwrap(above as? UIScrollView)
        _ = text.becomeFirstResponder()
        pause(0.3) { ChatChrome.shared.fieldOwner == "chief" }
        PhoneRouter.shared.openQuestions()
        pause(0.2) { has("queue", in: window) && !text.isFirstResponder }
        XCTAssertTrue(has("queue", in: window))
        XCTAssertFalse(text.isFirstResponder)
        XCTAssertEqual(client.chatDrafts.text(ChatDrafts.chiefKey), "half a message")
        XCTAssertFalse(has("his-ask", in: window))
        ChatChrome.shared.standIn = "other:q0:my own words"
        pause(0.2) { fields(window).contains("my own words") }
        XCTAssertTrue(fields(window).contains("my own words"))

        // Back: the same field and chat, where they stood.
        ChatChrome.shared.standIn = "chat"
        pause(0.2) { !has("queue", in: window) }
        XCTAssertFalse(has("queue", in: window))
        XCTAssertTrue(find(CyberTextView.self, in: window) === text)
        XCTAssertTrue(find(ChatPlaceProbe.View.self, in: window) === probe)
        XCTAssertEqual(text.text, "half a message")

        // A reader part way up stands there after a look at the queue. No
        // caret this time, so nothing but the switch can move the chat.
        pause(0.3)
        probe.keeper?.touchedInTest = true
        scroll.setContentOffset(CGPoint(x: 0, y: 120), animated: false)
        pause(0.2)
        probe.keeper?.touchedInTest = false
        let offset = scroll.contentOffset.y
        PhoneRouter.shared.openQuestions()
        pause(0.2) { has("queue", in: window) }
        ChatChrome.shared.standIn = "chat"
        pause(0.3) { !has("queue", in: window) }
        XCTAssertEqual(scroll.contentOffset.y, offset, accuracy: 1)

        // His own question: one line on the Queue side, and the typed words.
        client.snapshot = try chiefSnapshot(asks: [ask("q0"), ask("q1")], heAsks: true)
        PhoneRouter.shared.openQuestions()
        pause(0.2) { has("his-ask", in: window) }
        XCTAssertEqual(marks(window).filter { $0.kind == "his-ask" }.count, 1)
        XCTAssertTrue(has("queue", in: window))
        XCTAssertTrue(fields(window).contains("my own words"), "typed words outlive a look")
        // A question that is gone takes its words with it.
        client.snapshot = try chiefSnapshot(asks: [ask("q1")])
        pause(0.2) { !fields(window).contains("my own words") }
        client.snapshot = try chiefSnapshot(asks: [ask("q0"), ask("q1")])
        pause(0.2)
        XCTAssertFalse(fields(window).contains("my own words"))

        // A talk link while he is off waits for him; going to the queue
        // meanwhile ends it, so the microphone never opens under the queue.
        client.snapshot = try JSONDecoder().decode(Snapshot.self, from: Data(
            #"{"generated_at": 1, "mission": {"available": true}}"#.utf8))
        PhoneRouter.shared.open(try XCTUnwrap(URL(string: "bobphone://chief?talk=1")))
        pause(0.3) { !has("queue", in: window) }
        XCTAssertFalse(has("queue", in: window), "a talk link shows the chat")
        PhoneRouter.shared.openQuestions()
        pause(0.3) { has("queue", in: window) }
        XCTAssertFalse(PhoneRouter.shared.takeTalk())
        _ = PhoneRouter.shared.take()
    }

    func testARefusedMessageBroughtBackByEditSurvivesEveryShapeAndSend() throws {
        let (client, window) = try leadPage(token: "focus-test")
        defer { client.receipts.receipts.forEach { client.receipts.remove($0.id) } }
        let key = ChatDrafts.leadKey("")
        client.chatDrafts.setText("half a sentence", for: key)
        client.chatDrafts.add(ChatDrafts.Picture(path: "s/a.jpg", name: "a.jpg"), to: key)
        let refused = client.receipts.open(
            action: PhoneActions.terminalInput, scope: "lead-s",
            fields: ["session_id": "lead-s", "text": "the refused words",
                     "attachments": "s/r.jpg"],
            effect: .none, pairingToken: "focus-test")
        client.receipts.refuse(refused.id, detail: "a question is open")
        pause()
        // Edit first; every shape after it must keep what it brought.
        ChatChrome.shared.standIn = "edit:\(refused.id)"
        let words = "half a sentence\nthe refused words"
        pause { client.chatDrafts.text(key) == words }
        XCTAssertEqual(client.chatDrafts.text(key), words)
        XCTAssertEqual(client.chatDrafts.draft(key).paths, ["s/a.jpg", "s/r.jpg"])
        XCTAssertFalse(client.receipts.receipts.contains { $0.id == refused.id })

        let text = try XCTUnwrap(find(CyberTextView.self, in: window))
        let open = try chatTop(window)
        _ = text.becomeFirstResponder()
        pause { ChatChrome.shared.fieldOwner == "lead"
            && (try? chatTop(window)).map { $0 < open - 4 } == true }
        XCTAssertEqual(ChatChrome.shared.fieldOwner, "lead")
        let folded = try chatTop(window)
        // The strip's chevron.
        ChatChrome.shared.closeSignal += 1
        pause { ChatChrome.shared.fieldOwner.isEmpty
            && (try? chatTop(window)).map { $0 > folded + 4 } == true }
        XCTAssertFalse(text.isFirstResponder)
        XCTAssertEqual(ChatChrome.shared.fieldOwner, "")
        XCTAssertGreaterThan(try chatTop(window), folded + 4, "the strip is lower than the bar")

        _ = text.becomeFirstResponder()
        for step in ["full", "smaller"] {
            pause()
            ChatChrome.shared.standIn = step
            pause()
            XCTAssertTrue(find(CyberTextView.self, in: window) === text, step)
            XCTAssertEqual(text.text, words, step)
            XCTAssertEqual(client.chatDrafts.draft(key).paths, ["s/a.jpg", "s/r.jpg"], step)
        }

        ChatChrome.shared.standIn = "send"
        pause(1.2) { client.chatDrafts.text(key).isEmpty && ChatChrome.shared.fieldOwner.isEmpty }
        XCTAssertEqual(client.chatDrafts.text(key), "")
        XCTAssertFalse(text.isFirstResponder, "Send puts the keyboard away")
        XCTAssertEqual(ChatChrome.shared.fieldOwner, "")
    }

    // MARK: - the keyboard's room

    func testAChatKeepsRoomForItsOwnKeyboardAlone() throws {
        // Without this the simulator may use the Mac's keyboard and nothing moves.
        for mode in UITextInputMode.activeInputModes {
            let set = NSSelectorFromString("setHardwareLayout:")
            if mode.responds(to: set) { mode.perform(set, with: nil) }
        }
        let keyboard = KeyboardTop()
        let seen = NotificationCenter.default.addObserver(
            forName: UIResponder.keyboardDidShowNotification, object: nil, queue: .main) { note in
                let end = note.userInfo?[UIResponder.keyboardFrameEndUserInfoKey] as? CGRect
                keyboard.top = end?.minY
            }
        defer { NotificationCenter.default.removeObserver(seen) }

        let (_, lead) = try leadPage(token: "keyboard-room")
        try keepsRoomForItsOwn(lead, "the leads' page", keyboard)
        lead.isHidden = true
        try keepsRoomForItsOwn(try agentSheet(), "an agent's chat", keyboard)
    }

    /// At rest, with its own keyboard, closed again, and while somebody types
    /// in an alert over the page.
    private func keepsRoomForItsOwn(_ window: UIWindow, _ page: String,
                                    _ keyboard: KeyboardTop) throws {
        let text = try XCTUnwrap(find(CyberTextView.self, in: window), page)
        func bottom() -> CGFloat { text.convert(text.bounds, to: nil).maxY }
        let rest = bottom()

        keyboard.top = nil
        XCTAssertTrue(text.becomeFirstResponder(), page)
        pause(0.3) { keyboard.top.map { bottom() < $0 } == true }
        let top = try XCTUnwrap(keyboard.top, "no keyboard came up on \(page)")
        XCTAssertLessThan(bottom(), top, "\(page): under the keyboard")
        XCTAssertLessThanOrEqual(top - bottom(), 60, "\(page): far above the keyboard")

        window.endEditing(true)
        // Past the half second the page holds the room for.
        pause(0.7) { abs(bottom() - rest) <= 1 }
        XCTAssertEqual(bottom(), rest, accuracy: 1, "\(page): closed")

        var front = try XCTUnwrap(window.rootViewController, page)
        while let next = front.presentedViewController { front = next }
        let alert = UIAlertController(title: "Rename", message: nil, preferredStyle: .alert)
        alert.addTextField()
        keyboard.top = nil
        ChatKeyboardRoom.lastInset = 0
        front.present(alert, animated: true)
        let other = try XCTUnwrap(alert.textFields?.first, page)
        pause(0.1) { other.window != nil }
        _ = other.becomeFirstResponder()
        pause(0.6) { keyboard.top != nil && other.isFirstResponder }
        XCTAssertTrue(other.isFirstResponder, "\(page): nobody types over the page")
        XCTAssertNotNil(keyboard.top, "no keyboard came up over \(page)")
        XCTAssertFalse(text.isFirstResponder, page)
        XCTAssertEqual(bottom(), rest, accuracy: 1, "\(page): room kept for an alert's keyboard")
        // The room iOS keeps, as the count reads it: not counted while somebody
        // types over the page, counted with nobody typing and nothing over it.
        let room = ChatKeyboardRoom.lastInset
        XCTAssertGreaterThan(room, KeyboardRoomRule.kept, "\(page): the reading changed")
        XCTAssertFalse(KeyboardRoomRule.stuck(inset: room, typing: false,
                                              responder: true, covered: true), page)
        XCTAssertTrue(KeyboardRoomRule.stuck(inset: room, typing: false,
                                             responder: false, covered: false), page)

        window.endEditing(true)
        alert.dismiss(animated: true)
        pause(0.3) { front.presentedViewController !== alert && abs(bottom() - rest) <= 1 }
        XCTAssertEqual(bottom(), rest, accuracy: 1, "\(page): alert gone")
    }

    /// A sleeping agent's chat, in its real sheet.
    private func agentSheet() throws -> UIWindow {
        let now = Date().timeIntervalSince1970
        let raw: [String: Any] = [
            "generated_at": now,
            "agents": ["sleeping": [["session_id": "cipher-s", "nickname": "Cipher",
                                     "channel": true, "can_type": true]]],
            "board": ["available": true, "conversation_supported": true],
        ]
        let client = PhoneClient()
        client.standForTests(record: PairingRecord(token: "keyboard-room", host: "10.255.0.8",
                                                   port: 19875, deviceId: "d"))
        client.snapshot = try JSONDecoder().decode(
            Snapshot.self, from: JSONSerialization.data(withJSONObject: raw))
        client.status = .live
        client.clock.lastHeard = Date()
        client.conversationCache.apply(
            ConversationPage(available: true, provider: "claude", key: "1", reset: true,
                             turns: [ConversationTurn(seq: 0, kind: "agent", ts: now,
                                                      text: "Ready when you are.")],
                             nextSeq: 1, total: 1),
            session: "cipher-s")
        let router = PhoneSheetRouter()
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.rootViewController = UIHostingController(rootView: SheetHost(
            router: router, client: client, outbox: OutboxStore(),
            choice: PhoneProjectChoice()))
        window.makeKeyAndVisible()
        windows.append(window)
        pause(0.3)
        let agent = try XCTUnwrap(client.agent(session: "cipher-s"))
        router.show(.agent(agent, .sleeping))
        router.topState?.agentScreen = .conversation
        router.topState?.opensFromMemory = false
        pause(0.8) { find(CyberTextView.self, in: window) != nil }
        return window
    }

    // MARK: - the field alone

    func testEightLinesFourWhereShortAndThreeWithTheKeyboardDown() throws {
        let field = try MessageFieldHarness(width: 393)
        defer { field.close() }
        field.drafts.setText(String(repeating: "one more line of words\n", count: 20),
                             for: ChatDrafts.chiefKey)
        field.settle()
        let text = try XCTUnwrap(field.textView)
        let pitch = CyberFieldView.plainPitch
        func height() -> CGFloat { text.bounds.height }
        field.settle(0) { abs(height() - 3 * pitch) <= 2 }
        XCTAssertEqual(height(), 3 * pitch, accuracy: 2, "keyboard down")
        _ = text.becomeFirstResponder()
        field.settle { abs(height() - 8 * pitch) <= 2 }
        XCTAssertEqual(height(), 8 * pitch, accuracy: 2, "room for eight")
        field.box.room = 250
        field.settle { abs(height() - 4 * pitch) <= 2 }
        XCTAssertEqual(height(), 4 * pitch, accuracy: 2, "a short screen")
        field.close()
        try checkAFingersScrollSettlesWhereItLeftNotAtTheCaret()
    }

    private func checkAFingersScrollSettlesWhereItLeftNotAtTheCaret() throws {
        let field = try MessageFieldHarness(width: 393)
        defer { field.close() }
        field.drafts.setText(String(repeating: "one more line of words\n", count: 20),
                             for: ChatDrafts.chiefKey)
        let text = try XCTUnwrap(field.textView)
        _ = text.becomeFirstResponder()
        // The system scrolls to the caret by itself a moment after the focus.
        field.settle(2)
        let view = try XCTUnwrap(find(CyberFieldView.self, in: field.window))
        field.settle(0) {
            let lines = view.liveLines()
            return lines.count > 6 && text.contentOffset.y > CGFloat(lines[6].top)
        }
        let lines = view.liveLines()
        XCTAssertGreaterThan(text.contentOffset.y, CGFloat(lines[6].top), "the caret is at the end")
        // The finger's own scroll is not ruled.
        let rule = text.lineRule
        text.lineRule = nil
        text.contentOffset.y = CGFloat(lines[3].top) + 6
        text.lineRule = rule
        view.settleLines()
        field.settle(1) { abs(text.contentOffset.y - CGFloat(lines[3].top)) <= 1 }
        XCTAssertEqual(text.contentOffset.y, CGFloat(lines[3].top), accuracy: 1)
        // The next key brings the caret's line back.
        text.insertText("x")
        field.settle { text.contentOffset.y > CGFloat(lines[6].top) }
        XCTAssertGreaterThan(text.contentOffset.y, CGFloat(lines[6].top))
    }

    func testOneTextViewKeepsItsCaretAndWordsThroughEveryShape() throws {
        let field = try MessageFieldHarness(width: 393)
        defer { field.close() }
        field.drafts.setText("hi", for: ChatDrafts.chiefKey)
        field.settle()
        let first = try XCTUnwrap(field.textView)
        XCTAssertTrue(first.becomeFirstResponder())
        field.settle()
        let words = String(repeating: "a longer line of words to fill the field ", count: 20)
        for step in 0..<5 {
            switch step {
            case 0: field.drafts.setText(words, for: ChatDrafts.chiefKey)
            case 1:
                field.drafts.add(ChatDrafts.Picture(path: "s/a.jpg", name: "a.jpg"),
                                 to: ChatDrafts.chiefKey)
                field.drafts.add(ChatDrafts.Picture(path: "s/b.jpg", name: "b.jpg"),
                                 to: ChatDrafts.chiefKey)
            case 2: field.box.full = true
            case 3: field.box.full = false
            default: field.drafts.restore(text: "brought back", paths: [], reason: "Not sent",
                                          to: ChatDrafts.chiefKey)
            }
            field.settle(0.6) {
                first.isFirstResponder && first.text == field.drafts.text(ChatDrafts.chiefKey)
            }
            XCTAssertTrue(field.textView === first, "the text view was rebuilt at step \(step)")
            XCTAssertTrue(first.isFirstResponder, "the caret left at step \(step)")
            XCTAssertEqual(first.text, field.drafts.text(ChatDrafts.chiefKey), "step \(step)")
        }
        XCTAssertEqual(field.drafts.text(ChatDrafts.chiefKey), words + "\nbrought back")
        XCTAssertEqual(field.drafts.draft(ChatDrafts.chiefKey).paths, ["s/a.jpg", "s/b.jpg"])

        // Text still being composed outlives a change of shape too.
        first.setMarkedText("\u{306B}\u{307B}", selectedRange: NSRange(location: 2, length: 0))
        field.settle()
        for full in [true, false] {
            field.box.full = full
            field.settle(0.6)
            XCTAssertTrue(field.textView === first)
            XCTAssertNotNil(first.markedTextRange, "full \(full)")
        }
    }

    func testTheStripBelongsToTheFieldWithTheCaret() {
        let chrome = ChatChrome.shared
        chrome.field("chief", focused: true)
        XCTAssertEqual(chrome.fieldOwner, "chief")
        chrome.jumpLabel = "Newest"
        chrome.field("lead", focused: false)
        XCTAssertEqual(chrome.fieldOwner, "chief", "another field's blur is not this one's")
        chrome.field("chief", focused: false)
        XCTAssertEqual(chrome.fieldOwner, "")
        XCTAssertEqual(chrome.jumpLabel, "")
        XCTAssertEqual(FocusStrip.height, 40)
        // And it is drawn that high.
        let strip = FocusStrip(face: LookTopFace(slug: "mira", state: .quiet),
                               name: "Mira", state: "Ready", count: 2)
        let host = UIHostingController(rootView: strip)
        XCTAssertEqual(host.sizeThatFits(in: CGSize(width: 375, height: 200)).height,
                       FocusStrip.height + 2 * LookTopBar.verticalPadding, accuracy: 0.5)
    }
}

/// Where the keyboard's top stood when it last came up.
private final class KeyboardTop: @unchecked Sendable { var top: CGFloat? }

/// The app's one sheet over a bare page.
private struct SheetHost: View {
    @ObservedObject var router: PhoneSheetRouter
    let client: PhoneClient
    let outbox: OutboxStore
    let choice: PhoneProjectChoice

    var body: some View {
        Theme.bg.ignoresSafeArea()
            .sheet(item: Binding(get: { router.presentation },
                                 set: { if $0 == nil { router.close() } })) { _ in
                PhoneSheetFrame(client: client, outbox: outbox)
                    .phoneSheets(router)
                    .environmentObject(choice)
                    .environment(\.scenePhase, .active)
            }
    }
}
