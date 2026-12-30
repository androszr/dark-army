import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// The agent's short sheet: what fits at half height, and what a press on it
/// writes. Sample data only; the client is never started and has no channel to
/// the Mac.
@MainActor
final class AgentSheetTests: XCTestCase {
    private var client: PhoneClient!
    private var windows: [UIWindow] = []
    private var folder = FileManager.default.temporaryDirectory
    private var asks = 0

    override func setUp() async throws {
        try await super.setUp()
        client = PhoneClient()
        client.receipts.forget()
        client.answerDrafts.prune(keeping: [])
        client.standForTests(record: try record())
        RemoteAuth.shared.reset()
        asks = 0
        folder = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString, isDirectory: true)
    }

    override func tearDown() async throws {
        for window in windows {
            window.rootViewController = nil
            window.isHidden = true
        }
        windows = []
        ChatChrome.shared.fieldOwner = ""
        ChatChrome.shared.jumpLabel = ""
        client.receipts.forget()
        client = nil
        RemoteAuth.shared.reset()
        try? FileManager.default.removeItem(at: folder)
        try await super.tearDown()
    }

    // MARK: - the invented Mac

    private func record() throws -> PairingRecord {
        try JSONDecoder().decode(PairingRecord.self, from: Data(
            #"{"token":"t","host":"127.0.0.1","port":1,"deviceId":"d"}"#.utf8))
    }

    private static let twoLines = "The forecast source changed its format. Which way do we go?"

    private func question(_ id: String, _ text: String, _ options: [String],
                          multi: Bool = false) -> [String: Any] {
        ["id": id, "text": text, "options": options, "multi_select": multi]
    }

    private func show(_ questions: [[String: Any]]) throws {
        var row: [String: Any] = [
            "session_id": "a", "nickname": "Cipher", "project": "pocket-weather",
            "can_type": true,
        ]
        if let first = questions.first {
            row["question"] = first
            row["questions"] = questions
        }
        let object: [String: Any] = [
            "generated_at": Date().timeIntervalSince1970,
            "agents": ["waiting": [row]],
        ]
        client.snapshot = try JSONDecoder().decode(
            Snapshot.self, from: JSONSerialization.data(withJSONObject: object))
    }

    private func agent() throws -> Agent {
        try XCTUnwrap(client.agent(session: "a"))
    }

    private func shown() throws -> AgentQuestion {
        try XCTUnwrap(AskPress.question(session: "a", snapshot: client.snapshot))
    }

    /// Short holds, so a case can wait one out.
    private func press(allow: Bool = true) -> AskPress {
        AskPress(verdicts: VerdictHold(seconds: 0.05),
                 answers: VerdictHold(seconds: 0.05),
                 presses: LookPresses(hold: VerdictHold(seconds: 0.05)),
                 authorize: { [weak self] in
                     self?.asks += 1
                     if allow { RemoteAuth.shared.grantForSession() }
                     return allow
                 })
    }

    private func wait() async {
        try? await Task.sleep(nanoseconds: 300_000_000)
    }

    private func written(_ action: String) -> [Receipt] {
        client.receipts.receipts.filter { $0.action == action }
    }

    // MARK: - what fits

    private struct Laid {
        let window: UIWindow
        let parts: () -> [String: CGRect]
    }

    private final class Frames { var parts: [String: CGRect] = [:] }

    private func turn(_ seconds: TimeInterval) {
        RunLoop.main.run(until: Date().addingTimeInterval(seconds))
    }

    private func window<V: View>(_ view: V,
                                 size: UIContentSizeCategory = .large) throws -> UIWindow {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(x: 0, y: 0, width: 402, height: 874)
        window.traitOverrides.preferredContentSizeCategory = size
        window.rootViewController = UIHostingController(rootView: view)
        window.makeKeyAndVisible()
        // 402 points are the sheet's own. The iPhone Duo keeps some of its
        // right side for itself, in a window of any width.
        let kept = window.safeAreaInsets
        window.frame.size.width = 402 + kept.left + kept.right
        windows.append(window)
        turn(1.5)
        return window
    }

    private func lay(size: UIContentSizeCategory = .large) throws -> Laid {
        let frames = Frames()
        let view = AgentDetailView(seed: try agent(), category: .waiting, client: client)
            .environmentObject(PhoneSheetRouter())
            .environment(\.lookProbe) { part, frame in frames.parts[part] = frame }
        let window = try window(view, size: size)
        SpokenScreen.wait { frames.parts["agent.head"] != nil }
        return Laid(window: window, parts: { frames.parts })
    }

    private func all<T: UIView>(_ type: T.Type, in view: UIView) -> [T] {
        var out: [T] = []
        if let hit = view as? T { out.append(hit) }
        for sub in view.subviews { out += all(type, in: sub) }
        return out
    }

    /// The lowest point the sheet's own scroll can bring into view, in the
    /// window's coordinates.
    private func reach(_ window: UIWindow) throws -> CGFloat {
        let root = try XCTUnwrap(window.rootViewController?.view)
        let scroll = try XCTUnwrap(all(UIScrollView.self, in: root)
            .max { $0.contentSize.height < $1.contentSize.height })
        return scroll.convert(CGPoint(x: 0, y: scroll.contentSize.height), to: nil).y
    }

    func testATwoLineQuestionAndThreeAnswersFitTheHalfSheet() throws {
        try show([question("q1", Self.twoLines,
                           ["Read both formats", "Move to the new one", "Keep the old one"])])
        let laid = try lay()
        let parts = laid.parts()
        let head = try XCTUnwrap(parts["agent.head"])
        for part in ["agent.question", "agent.option.0", "agent.option.1",
                     "agent.option.2", "agent.other"] {
            let frame = try XCTUnwrap(parts[part], part)
            // Half of the screen, less the room above the head and the home
            // indicator below the sheet.
            XCTAssertLessThanOrEqual(frame.maxY - head.minY, 874 / 2 - 34, part)
        }
    }

    func testFourLongAnswersScrollAndNoneIsCut() throws {
        let long = "Read both formats for one release, warn where the old one still "
            + "arrives, and then take the old reader out in the release after it"
        let options = (1...4).map { "\($0). \(long)" }
        try show([question("q1", Self.twoLines, options)])
        let laid = try lay()
        let parts = laid.parts()
        let reach = try reach(laid.window)
        var last: CGFloat = 0
        for index in 0..<4 {
            let frame = try XCTUnwrap(parts["agent.option.\(index)"], "\(index)")
            XCTAssertGreaterThanOrEqual(frame.minY, last, "\(index) overlaps the one above")
            XCTAssertGreaterThan(frame.height, 60, "\(index) is cut to a line or two")
            XCTAssertLessThanOrEqual(frame.maxX, 402)
            XCTAssertLessThanOrEqual(frame.maxY, reach + 1, "\(index) cannot be scrolled to")
            last = frame.maxY
        }
    }

    func testEveryAnswerCanBeReachedAtTheLargestText() throws {
        try show([question("q1", Self.twoLines,
                           ["Read both formats", "Move to the new one", "Keep the old one"])])
        let laid = try lay(size: .accessibilityExtraExtraExtraLarge)
        let parts = laid.parts()
        let reach = try reach(laid.window)
        for part in ["agent.option.0", "agent.option.1", "agent.option.2", "agent.other"] {
            let frame = try XCTUnwrap(parts[part], part)
            XCTAssertLessThanOrEqual(frame.maxY, reach + 1, part)
            XCTAssertLessThanOrEqual(frame.maxX, 402, part)
        }
    }

    // MARK: - what a press writes

    private static let three: [[String: Any]] = [
        ["id": "q1", "text": "Which source?", "options": ["One", "Two"]],
        ["id": "q1", "text": "Which days?", "options": ["Three", "Five"]],
        ["id": "q1", "text": "Keep the old?", "options": ["Yes", "No"]],
    ]

    func testThreeQuestionsGoAsOneRequestInOrder() async throws {
        try show(Self.three)
        let press = press()
        let indexes = try XCTUnwrap(AnswerBox.optionIndexes([2: [0], 0: [1], 1: [1]], count: 3))
        await press.answerAll(session: "a", question: try shown(), indexes: indexes,
                              count: 3, client: client)
        XCTAssertTrue(written(PhoneActions.answerQuestions).isEmpty, "held, not sent")
        await wait()
        for _ in 0..<200 where written(PhoneActions.answerQuestions).isEmpty {
            try? await Task.sleep(nanoseconds: 50_000_000)
        }
        let sent = written(PhoneActions.answerQuestions)
        XCTAssertEqual(sent.count, 1)
        XCTAssertEqual(sent.first?.fields["option_indexes"], "1,1,0")
        XCTAssertEqual(sent.first?.fields["question_id"], "q1")
        XCTAssertEqual(sent.first?.fields["session_id"], "a")
    }

    func testAQuestionWithNoPickIsNotSendable() {
        XCTAssertNil(AnswerBox.optionIndexes([0: [1], 2: [0]], count: 3))
        XCTAssertEqual(AnswerBox.optionIndexes([0: [2, 0]], count: 1), "0+2")
    }

    func testUndoSendsNothing() async throws {
        try show(Self.three)
        let press = press()
        let question = try shown()
        await press.answerAll(session: "a", question: question, indexes: "0,0,0",
                              count: 3, client: client)
        press.undoAnswer(session: "a", question: question.id)
        await wait()
        XCTAssertTrue(client.receipts.receipts.isEmpty)
    }

    func testAQuestionThatChangedUnderTheHeldAnswerDropsIt() async throws {
        try show([question("q1", "Which?", ["One", "Two"])])
        let press = press()
        await press.answer(session: "a", question: try shown(), index: 0, client: client)
        try show([question("q2", "And now?", ["One", "Two"])])
        await wait()
        XCTAssertTrue(written(PhoneActions.answerQuestion).isEmpty)
    }

    func testAllowAwayAsksAtThePressAndDeclinedHoldsNothing() async throws {
        client.standForTests(record: try record(), away: true)
        client.snapshot = try JSONDecoder().decode(Snapshot.self, from: Data(
            #"{"agents":{"waiting":[{"session_id":"a","nickname":"Vex"}]},"permissions":[{"request_id":"r1","session_id":"a","tool_name":"Bash","description":"ls"}]}"#.utf8))
        let press = press(allow: false)
        await press.verdict(requestId: "r1", scope: "a", behavior: "allow", client: client)
        XCTAssertEqual(asks, 1)
        XCTAssertNil(press.verdicts.behavior(for: "r1"))
        await wait()
        XCTAssertTrue(client.receipts.receipts.isEmpty)
    }

    /// An answer half typed: back in its box after the app is ended, and in
    /// the agent's chat, after the words already there, once its question has
    /// gone.
    func testOwnWordsOutliveTheAppAndMoveToChatWithTheirQuestion() throws {
        let chat = ChatDrafts.agentKey("a")
        defer { client.chatDrafts.drop() }
        client.chatDrafts.drop()
        try show([question("q1", Self.twoLines, ["Read both", "Keep the old one"])])
        _ = try lay()
        client.setOwnWords("half an answer", session: "a", question: "q1")
        client.chatDrafts.setText("already in chat", for: chat)
        client.chatDrafts.flushNow()

        client = PhoneClient()
        client.standForTests(record: try record())
        try show([question("q1", Self.twoLines, ["Read both", "Keep the old one"])])
        let laid = try lay()
        let root = try XCTUnwrap(laid.window.rootViewController?.view)
        XCTAssertTrue(FieldFinder.fields(in: root).contains { $0.text == "half an answer" })
        client.pruneAnswerDrafts()
        XCTAssertEqual(client.chatDrafts.text(chat), "already in chat",
                       "a question still open keeps its words")

        try show([question("q2", "And now?", ["One", "Two"])])
        client.pruneAnswerDrafts()
        XCTAssertEqual(client.wordsMoved, ["a"])
        XCTAssertEqual(client.chatDrafts.text(chat), "already in chat\nhalf an answer")
        turn(0.5)
        SpokenScreen.wait { client.wordsMoved.isEmpty }
        XCTAssertEqual(client.wordsMoved, [], "the open sheet said so")
        let again = ChatDrafts()
        again.open(pairingToken: "t")
        XCTAssertEqual(again.text(chat), "already in chat\nhalf an answer")
    }

    /// The sheet's pages are rebuilt on the way back, so the box starts over.
    func testTheSheetDrawsTheOwnWordsTypedBeforeItWasRebuilt() throws {
        try show([question("q1", Self.twoLines, ["Read both", "Keep the old one"])])
        let key = AnswerDrafts.key(sessionId: "a", questionId: "q1")
        client.answerDrafts.setWriting(key, true)
        client.answerDrafts.setWords(key, "half an answer")
        for _ in 0..<2 {
            let laid = try lay()
            let root = try XCTUnwrap(laid.window.rootViewController?.view)
            XCTAssertTrue(FieldFinder.fields(in: root).contains { $0.text == "half an answer" })
        }
    }

    // MARK: - the old reply box

    func testAnOldDraftIsOnDiskInTheNewStoreBeforeTheOldOneIsEmptied() {
        let drafts = ChatDrafts(directory: folder)
        drafts.open(pairingToken: "one")
        let old = PhoneReplyDraft()
        old.text = "half a sentence"
        let key = ChatDrafts.agentKey("a")
        drafts.adopt(old, key: key)
        XCTAssertEqual(old.text, "")
        let again = ChatDrafts(directory: folder)
        again.open(pairingToken: "one")
        XCTAssertEqual(again.text(key), "half a sentence")
    }

    func testAnOldDraftIsKeptWhereNothingCanBeWritten() {
        let drafts = ChatDrafts(directory: folder)
        let old = PhoneReplyDraft()
        old.text = "kept"
        drafts.adopt(old, key: ChatDrafts.agentKey("a"))
        XCTAssertEqual(old.text, "kept")
    }

    // MARK: - the chat's jump button

    private final class FieldFinder {
        static func fields(in view: UIView) -> [UITextView] {
            var out: [UITextView] = []
            if let hit = view as? UITextView, hit.isEditable { out.append(hit) }
            for sub in view.subviews { out += fields(in: sub) }
            return out
        }
    }

    private func gap(_ scroll: UIScrollView) -> CGFloat {
        scroll.contentSize.height + scroll.adjustedContentInset.bottom
            - (scroll.contentOffset.y + scroll.bounds.height)
    }

    func testTheJumpButtonStandsClearOfTheAgentsMessageField() throws {
        try show([])
        client.snapshot.board.conversationSupported = true
        let turns = (0..<60).map { i in
            ConversationTurn(seq: i, kind: i % 2 == 0 ? "user" : "agent",
                             ts: Date().timeIntervalSince1970 - Double(60 - i),
                             text: "M\(i). The part under review is read again here.")
        }
        client.conversationCache.apply(
            ConversationPage(available: true, provider: "claude", key: "1", reset: true,
                             turns: turns, nextSeq: 60, total: 60), session: "a")
        let view = ConversationScreen(agent: try agent(), client: client, back: {})
            .environmentObject(PhoneSheetRouter())
        let window = try window(view)
        let root = try XCTUnwrap(window.rootViewController?.view)
        SpokenScreen.wait { !all(ChatPlaceProbe.View.self, in: root).isEmpty }
        let probe = try XCTUnwrap(all(ChatPlaceProbe.View.self, in: root).first)
        var parent: UIView? = probe
        while let next = parent, !(next is UIScrollView) { parent = next.superview }
        let scroll = try XCTUnwrap(parent as? UIScrollView)
        // A slow machine is still opening the chat: wait until it stands still.
        var last: [CGFloat] = []
        var still = 0
        SpokenScreen.wait {
            let now = [scroll.contentSize.height, scroll.contentOffset.y, scroll.bounds.height]
            still = now == last ? still + 1 : 0
            last = now
            return still >= 10 && gap(scroll) <= 14
        }
        let rest = gap(scroll)

        func up() {
            probe.keeper?.touchedInTest = true
            // A slow machine draws the button later than half a second.
            let late = Date().addingTimeInterval(10)
            repeat {
                scroll.setContentOffset(.zero, animated: false)
                turn(0.5)
            } while !all(ChatPillMarkView.self, in: root).contains { $0.window != nil }
                && Date() < late
            probe.keeper?.touchedInTest = false
            turn(0.5)
        }
        func clear(_ what: String) throws -> ChatPillMarkView {
            let pill = try XCTUnwrap(all(ChatPillMarkView.self, in: root)
                .first { $0.window != nil }, "no jump button, \(what)")
            let field = try XCTUnwrap(FieldFinder.fields(in: root).first, "no field, \(what)")
            XCTAssertLessThanOrEqual(pill.convert(pill.bounds, to: nil).maxY,
                                     field.convert(field.bounds, to: nil).minY + 1,
                                     "the button covers the field, \(what)")
            return pill
        }

        up()
        _ = try clear("keyboard down")
        let field = try XCTUnwrap(FieldFinder.fields(in: root).first)
        field.becomeFirstResponder()
        turn(1.0)
        up()
        let pill = try clear("keyboard up")
        field.resignFirstResponder()
        turn(1.0)
        up()
        _ = pill
        try clear("keyboard down again").press()
        let deadline = Date().addingTimeInterval(5)
        while abs(gap(scroll) - rest) > 1, Date() < deadline { turn(0.05) }
        XCTAssertEqual(gap(scroll), rest, accuracy: 1, "one press ends at the newest")
    }

    // MARK: - a finished agent still running

    func testAFinishedAliveRowCanStillBeWrittenTo() throws {
        let alive = try JSONDecoder().decode(Agent.self, from: Data(
            #"{"session_id":"a","alive":true}"#.utf8))
        let gone = try JSONDecoder().decode(Agent.self, from: Data(
            #"{"session_id":"a"}"#.utf8))
        XCTAssertTrue(alive.alive)
        XCTAssertFalse(gone.alive)
        XCTAssertFalse(ConversationScreen.ended(category: .finished, alive: alive.alive))
        XCTAssertTrue(ConversationScreen.ended(category: .finished, alive: gone.alive))
        XCTAssertTrue(ConversationScreen.ended(category: .abandoned, alive: false))
        XCTAssertFalse(ConversationScreen.ended(category: .waiting, alive: false))
    }

    func testDismissLeavesTheSheetAsHideDoes() {
        XCTAssertTrue(AgentDetailView.leaves(PhoneActions.hideSession))
        XCTAssertTrue(AgentDetailView.leaves(PhoneActions.dismissFinished))
        XCTAssertFalse(AgentDetailView.leaves(PhoneActions.stopSession))
        XCTAssertFalse(AgentDetailView.leaves(nil))
    }

    // MARK: - words are never lost

    /// A cold start straight to the agent: nothing but the sheet opens the
    /// store, and the draft saved before is still there after it.
    func testOldWordsMoveWhenTheSheetItselfAppears() throws {
        try show([])
        let key = ChatDrafts.agentKey("a")
        let before = ChatDrafts()
        before.drop()
        before.open(pairingToken: "t")
        before.setText("saved earlier", for: key)
        before.flushNow()
        defer { client.chatDrafts.drop() }
        let entry = PhoneSheetEntryState()
        entry.replyDraft(for: "a").text = "not yet sent"
        let view = AgentDetailView(seed: try agent(), category: .waiting, client: client)
            .environmentObject(PhoneSheetRouter())
            .environment(\.phoneSheetEntry, entry)
        _ = try window(view)
        SpokenScreen.wait { client.chatDrafts.text(key) == "saved earlier\nnot yet sent" }
        XCTAssertEqual(client.chatDrafts.text(key), "saved earlier\nnot yet sent")
        XCTAssertEqual(entry.replyDraft(for: "a").text, "")
        let again = ChatDrafts()
        again.open(pairingToken: "t")
        XCTAssertEqual(again.text(key), "saved earlier\nnot yet sent")
    }

    func testARefusedReplysWordsComeBackAndAnOfferedOneDoesNot() throws {
        try show([])
        client.snapshot.agents.waiting[0].replyOptions = ["Accept"]
        let key = ChatDrafts.agentKey("a")
        ChatDrafts().drop()
        defer { client.chatDrafts.drop() }
        for text in ["Accept", "please also check the widget"] {
            let receipt = client.receipts.open(
                action: PhoneActions.reply, scope: "a",
                fields: ["session_id": "a", "text": text], effect: .none,
                pairingToken: "t")
            client.receipts.refuse(receipt.id, detail: "Not now.")
            let note = QueueNote(id: receipt.id, action: PhoneActions.reply,
                                 text: "Not now.", refused: true)
            // The sheet reads the refusal; a later reader finds it done.
            _ = try lay()
            client.keepRefusedWords(note, agent: try agent())
        }
        XCTAssertEqual(client.chatDrafts.text(key), "please also check the widget")
        let again = ChatDrafts()
        again.open(pairingToken: "t")
        XCTAssertEqual(again.text(key), "please also check the widget")
    }

    func testRestoredWordsStayRestoredAfterARelaunch() throws {
        let folder = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: folder) }
        let key = ChatDrafts.agentKey("a")
        let first = ChatDrafts(directory: folder)
        first.open(pairingToken: "t")
        first.restoreOnce("r1", text: "words", reason: "No.", to: key)
        first.clear(key)
        first.flushNow()
        let again = ChatDrafts(directory: folder)
        again.open(pairingToken: "t")
        again.restoreOnce("r1", text: "words", reason: "No.", to: key)
        XCTAssertEqual(again.text(key), "", "cleared words do not come back")
        // A file written before the list existed still reads.
        let old = #"{"pairing":"\#(ChatDrafts.digest("t"))","drafts":{"chief":{"text":"hi","saved":\#(Date().timeIntervalSince1970)}}}"#
        try Data(old.utf8).write(to: folder.appendingPathComponent("chat-drafts.json"))
        let older = ChatDrafts(directory: folder)
        older.open(pairingToken: "t")
        XCTAssertEqual(older.text(ChatDrafts.chiefKey), "hi")
    }

    // MARK: - the terminal

    func testAnswerOnAPagedTerminalLandsOnThatAgentsSheet() throws {
        client.snapshot = try JSONDecoder().decode(Snapshot.self, from: Data(
            #"{"agents":{"waiting":[{"session_id":"a"},{"session_id":"b"}]}}"#.utf8))
        let sheets = PhoneSheetRouter()
        sheets.show(.agent(try agent(), .waiting))
        XCTAssertTrue(TerminalSwitcher.answer("b", client: client, sheets: sheets))
        XCTAssertEqual(sheets.stack.count, 1)
        XCTAssertEqual(sheets.top?.id, PhoneSheet.agent(
            try XCTUnwrap(client.agent(session: "b")), .waiting).id)
        XCTAssertEqual(sheets.topState?.agentScreen, .main)
        XCTAssertEqual(sheets.topState?.opensFromMemory, false)
        XCTAssertNil(sheets.terminalRequest)
    }

    func testAnEndedTerminalOffersNoReconnect() {
        let gone = PhoneTerminalHost.Coordinator.unreachableNote
        XCTAssertNil(PhoneTerminalPane.lostReason(exited: true, away: true,
                                                  feed: .lost(reason: "x"),
                                                  linked: false, note: gone))
        XCTAssertNil(PhoneTerminalPane.lostReason(exited: true, away: false, feed: nil,
                                                  linked: false, note: gone))
        XCTAssertNotNil(PhoneTerminalPane.lostReason(exited: false, away: false, feed: nil,
                                                     linked: false, note: gone))
        XCTAssertNotNil(PhoneTerminalPane.lostReason(exited: false, away: true,
                                                     feed: .lost(reason: "x"),
                                                     linked: false, note: ""))
    }

    private final class Retries: ObservableObject { @Published var count = 0 }

    private struct Rig: View {
        @ObservedObject var retries: Retries
        let client: PhoneClient

        var body: some View {
            PhoneTerminalHost(session: "a", client: client, fontSize: 12, active: true,
                              away: true, onSize: { _, _ in }, onTitle: { _ in },
                              onNote: { _ in }, onExit: {}, onLink: { _ in },
                              onSpoken: { _ in }, retries: retries.count)
        }
    }

    func testReconnectAfterGivingUpAttachesAgain() throws {
        client.standForTests(record: try record(), away: true)
        let retries = Retries()
        _ = try window(Rig(retries: retries, client: client))
        SpokenScreen.wait { client.onTerminalBytes != nil }
        XCTAssertNotNil(client.onTerminalBytes, "the pane attached")
        for _ in 0..<8 { client.onTerminalTrouble?("Your Mac did not answer.") }
        client.onTerminalBytes = nil
        retries.count = 1
        turn(0.5)
        SpokenScreen.wait { client.onTerminalBytes != nil }
        XCTAssertNotNil(client.onTerminalBytes, "Reconnect attached again")
        client.watchTerminal(nil)
    }

    // MARK: - New terminal and the usage notes

    func testAPressTheMacNeverTookIsNotSearchedFor() {
        XCTAssertNil(PhoneAdhocTerminal.halt(state: .done, lastError: "", note: ""))
        XCTAssertNil(PhoneAdhocTerminal.halt(state: .accepted, lastError: "", note: ""))
        XCTAssertEqual(PhoneAdhocTerminal.halt(state: nil, lastError: "", note: ""),
                       "Not started.")
        XCTAssertEqual(PhoneAdhocTerminal.halt(state: .refused, lastError: "No.", note: ""),
                       "No.")
        XCTAssertEqual(PhoneAdhocTerminal.halt(state: .stuck, lastError: "Look there.",
                                               note: ""), "Look there.")
        let silent = PhoneAdhocTerminal.halt(state: .stuck, lastError: "", note: "")
        XCTAssertFalse((silent ?? "did not start").contains("did not start"))
    }

    func testTheAgentChatsFieldIsCountedAsTheAgents() {
        XCTAssertEqual(MessageField.surface(chief: false, key: ChatDrafts.agentKey("a")),
                       "agent")
        XCTAssertEqual(MessageField.surface(chief: true, key: ChatDrafts.chiefKey), "chief")
        XCTAssertEqual(MessageField.surface(chief: false, key: "lead:x"), "lead")
    }

}
