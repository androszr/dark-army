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
        window.frame = CGRect(x: 0, y: 0, width: 393, height: 852)
        window.rootViewController = UIHostingController(rootView: NavigationStack {
            CommView(client: client, selected: true).toolbar(.hidden, for: .navigationBar)
        }.environmentObject(PhoneSheetRouter()))
        window.makeKeyAndVisible()
        windows.append(window)
        pause(1.5)
        return (client, window)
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

    func testTheStripIsFortyHigh() {
        let strip = FocusStrip(face: LookTopFace(slug: "mira", state: .quiet),
                               name: "Mira", state: "Ready", count: 2)
        let host = UIHostingController(rootView: strip)
        XCTAssertEqual(host.sizeThatFits(in: CGSize(width: 375, height: 200)).height,
                       FocusStrip.height + 2 * LookTopBar.verticalPadding, accuracy: 0.5)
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
        XCTAssertEqual(height(), 3 * pitch, accuracy: 2, "keyboard down")
        _ = text.becomeFirstResponder()
        field.settle()
        XCTAssertEqual(height(), 8 * pitch, accuracy: 2, "room for eight")
        field.box.room = 250
        field.settle()
        XCTAssertEqual(height(), 4 * pitch, accuracy: 2, "a short screen")
    }

    func testAFingersScrollSettlesWhereItLeftNotAtTheCaret() throws {
        let field = try MessageFieldHarness(width: 393)
        defer { field.close() }
        field.drafts.setText(String(repeating: "one more line of words\n", count: 20),
                             for: ChatDrafts.chiefKey)
        let text = try XCTUnwrap(field.textView)
        _ = text.becomeFirstResponder()
        // The system scrolls to the caret by itself a moment after the focus.
        field.settle(2)
        let view = try XCTUnwrap(find(CyberFieldView.self, in: field.window))
        let lines = view.liveLines()
        XCTAssertGreaterThan(text.contentOffset.y, CGFloat(lines[6].top), "the caret is at the end")
        // The finger's own scroll is not ruled.
        let rule = text.lineRule
        text.lineRule = nil
        text.contentOffset.y = CGFloat(lines[3].top) + 6
        text.lineRule = rule
        view.settleLines()
        field.settle(1)
        XCTAssertEqual(text.contentOffset.y, CGFloat(lines[3].top), accuracy: 1)
        // The next key brings the caret's line back.
        text.insertText("x")
        field.settle()
        XCTAssertGreaterThan(text.contentOffset.y, CGFloat(lines[6].top))
    }

    func testMarkedTextOutlivesAChangeOfShape() throws {
        let field = try MessageFieldHarness(width: 393)
        defer { field.close() }
        let text = try XCTUnwrap(field.textView)
        _ = text.becomeFirstResponder()
        field.settle()
        text.setMarkedText("\u{306B}\u{307B}", selectedRange: NSRange(location: 2, length: 0))
        field.settle()
        for full in [true, false] {
            field.box.full = full
            field.settle(0.6)
            XCTAssertTrue(field.textView === text)
            XCTAssertNotNil(text.markedTextRange, "full \(full)")
        }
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
            field.settle(0.6)
            XCTAssertTrue(field.textView === first, "the text view was rebuilt at step \(step)")
            XCTAssertTrue(first.isFirstResponder, "the caret left at step \(step)")
            XCTAssertEqual(first.text, field.drafts.text(ChatDrafts.chiefKey), "step \(step)")
        }
        XCTAssertEqual(field.drafts.text(ChatDrafts.chiefKey), words + "\nbrought back")
        XCTAssertEqual(field.drafts.draft(ChatDrafts.chiefKey).paths, ["s/a.jpg", "s/b.jpg"])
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
    }
}
