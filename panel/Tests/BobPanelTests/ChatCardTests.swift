import SwiftUI
import XCTest
@testable import BobPanel

/// A chat card's buttons are the queue item's options, it remembers what was
/// answered from it, and a report on one card offers that card's own
/// Review & merge.
@MainActor
final class ChatCardTests: XCTestCase {
    func testTheCardKeepsWhatWasAnsweredAndNotWhatWasTakenBack() {
        let one = ChiefAsk(id: "a", who: "Vex", question: "Do a?",
                           options: [.init(label: "Push (Recommended)"), .init(label: "Wait")],
                           lane: "next", group: "vex", groupBulk: true)
        var two = one
        two.id = "b"
        let a = AskModel.ask(queue: one), b = AskModel.ask(queue: two)
        var picture = Snapshot()
        var sent: [AskWire] = []
        var result = ActionResult(ok: true, detail: "answered 2")
        func desk() -> AskPresses {
            sent = []
            picture.mission.chiefAsks = [one, two]
            return AskPresses(seconds: 60, send: { sent.append($0); return result },
                              snapshot: { picture }, track: { _, _ in }, countUndo: { _ in })
        }
        /// The card once its question has left the queue.
        func card(_ presses: AskPresses, says words: String) -> Bool {
            let env = ChatCardEnv(session: "s", speaker: "Chief", entries: [],
                                  selection: CommTranscriptSelection(), openCard: { _ in },
                                  ask: { _ in nil })
            func box(_ entry: CommChat.QueueEntry?) -> DemoWindow {
                DemoWindow(size: NSSize(width: 360, height: 200)) {
                    ChatQuestionBox(key: "given", question: "Do b?", written: [], entry: entry,
                                    note: "", kind: "question", env: env, presses: presses)
                }
            }
            let queued = box(ChatCardEnv.entries([two]).first)
            XCTAssertTrue(queued.comes { ChatGiven.items["given"] == "b" })
            queued.close()
            let window = box(nil)
            defer { window.close() }
            return window.says(words)
        }

        // One by itself: only what went is kept.
        var presses = desk()
        presses.answer(b, option: 1, from: .chat, byKey: false)
        XCTAssertNil(presses.given(b.id), "held is not given")
        presses.undo(b.id)
        XCTAssertNil(presses.given(b.id), "Undo")
        presses.answer(b, option: 1, from: .chat, byKey: false)
        presses.flush()
        XCTAssertEqual(presses.given(b.id), "You answered: Wait", "on its way")
        XCTAssertTrue(PumpWait.until { !sent.isEmpty })
        picture.mission.chiefAsks = [one]
        presses.prune()
        XCTAssertTrue(card(presses, says: "You answered: Wait"), "answered: it left the queue")
        // It left while the answer waited, so the answer never went.
        presses = desk()
        presses.answer(b, option: 1, from: .chat, byKey: false)
        picture.mission.chiefAsks = [one]
        XCTAssertFalse(card(presses, says: "You answered"))
        presses.flush()
        XCTAssertFalse(card(presses, says: "You answered"))
        result = ActionResult(ok: false, detail: "no")
        presses = desk()
        presses.answer(b, option: 1, from: .chat, byKey: false)
        presses.flush()
        XCTAssertTrue(PumpWait.until { presses.state(b.id) == .refused("no") })
        XCTAssertNil(presses.given(b.id), "refused")
        result = ActionResult(ok: true, detail: "answered 2")

        // One press for both holds each of them, wherever it is drawn.
        presses = desk()
        presses.answerAll([one, two], group: "vex", from: .queue)
        presses.answer(b, option: 1, from: .chat, byKey: false)
        XCTAssertEqual(presses.held.count, 1, "b was held on its own as well")
        XCTAssertNotEqual(presses.state(of: b), .open)
        presses.undo(b.id)
        XCTAssertEqual(presses.held.count, 0, "its Undo is the group's")
        presses.answer(b, option: 1, from: .chat, byKey: false)
        XCTAssertEqual(presses.held.map(\.words), ["You answered: Wait"], "free again")
        presses.answerAll([one, two], group: "vex", from: .queue)
        XCTAssertEqual(presses.held.count, 1, "one of them held blocks the press for both")
        presses.undo(b.id)

        presses.answerAll([one, two], group: "vex", from: .queue)
        presses.flush()
        presses.answer(b, option: 1, from: .chat, byKey: false)
        XCTAssertTrue(PumpWait.until { !sent.isEmpty })
        picture.mission.chiefAsks = []
        presses.prune()
        XCTAssertEqual(sent, [.queueGroup(group: "vex")])
        XCTAssertTrue(card(presses, says: "You answered: Push, the recommended choice for both"))
        XCTAssertFalse(card(presses, says: "Wait"))
        XCTAssertEqual(presses.state(of: a), .open)
        // Through the window's own client: named only where Dark Army says
        // that every one of them was answered.
        XCTAssertTrue(URLProtocol.registerClass(ChatQueueReply.self))
        defer { URLProtocol.unregisterClass(ChatQueueReply.self) }
        func named(after reply: String) -> String? {
            ChatQueueReply.detail = reply
            ChatQueueReply.groups = []
            let client = DaemonClient(), actions = RowActions()
            client.snapshot.mission.chiefAsks = [one, two]
            let presses = AskPresses(seconds: 60, track: { _, _ in }, countUndo: { _ in })
            presses.attach(client: client, actions: actions)
            let before = LastSends.count
            presses.answerAll([one, two], group: "vex", from: .queue)
            presses.flush()
            XCTAssertTrue(PumpWait.until { LastSends.count == before })
            XCTAssertEqual(ChatQueueReply.groups, ["vex"])
            client.snapshot.mission.chiefAsks = []
            presses.prune()
            return presses.given(b.id)
        }
        XCTAssertEqual(named(after: "answered 2"),
                       "You answered: Push, the recommended choice for both")
        XCTAssertNil(named(after: "answered 1; that question is no longer waiting"))
        XCTAssertNil(named(after: "answered 1"))
        XCTAssertNil(named(after: ""))
        // Refused as a whole: each may be answered by itself again.
        result = ActionResult(ok: false, detail: "no")
        presses = desk()
        presses.answerAll([one, two], group: "vex", from: .queue)
        presses.flush()
        XCTAssertTrue(PumpWait.until { presses.state(of: b) == .open })
        presses.answer(b, option: 1, from: .chat, byKey: false)
        XCTAssertEqual(presses.held.count, 1)
        // Tried again it holds each of them again, and not while one is held.
        result.refusalCode = "busy"
        presses = desk()
        presses.answerAll([one, two], group: "vex", from: .queue)
        presses.flush()
        XCTAssertTrue(PumpWait.until { presses.state(of: b) == .open })
        if let group = presses.pressed(group: "vex")?.id {
            presses.answer(b, option: 1, from: .chat, byKey: false)
            presses.retry(group)
            XCTAssertEqual(presses.held.map(\.words), ["You answered: Wait"])
            presses.undo(b.id)
            presses.retry(group)
            presses.answer(b, option: 1, from: .chat, byKey: false)
            XCTAssertEqual(presses.held.map(\.key), [group])
        } else {
            XCTFail("the refused press for both is gone")
        }
        DemoWindow.stopAccessibility()
    }

    func testReviewAndMergeIsOfferedOnlyForOneCardThatOffersIt() {
        var board = Board()
        board.dispatchEnabled = true
        var card = BoardTileTests.card("a", "done") { _ in }
        card.worktreeBranch = "card/a"
        card.reviewMergeOffered = true
        board.cards = [card]
        var one = CommChat.ShapeCard(), other = CommChat.ShapeCard()
        one.id = "a"
        other.id = "b"
        XCTAssertEqual(ChatMerge.offered([one], on: board), "a")
        XCTAssertNil(ChatMerge.offered([one, other], on: board), "two cards: open them instead")
        XCTAssertNil(ChatMerge.offered([other], on: board), "not on the board")
        board.dispatchEnabled = false
        XCTAssertNil(ChatMerge.offered([one], on: board), "the card itself offers nothing")
    }

    func testTheRowsOfARightClick() {
        XCTAssertEqual(ChatMenuRow.rows(quotes: true, received: false).map(\.title),
                       ["Copy", "Copy as Markdown", "Quote in reply", "Show what was received"])
        XCTAssertEqual(ChatMenuRow.rows(quotes: false, received: true).map(\.title),
                       ["Copy", "Copy as Markdown", "Hide what was received"])
    }

    /// The question view draws plain words: the cards they name stay a press.
    func testTheCardsAQuestionNamesAreEachOfferedOnce() {
        var env = ChatCardEnv(session: "s", speaker: "Chief", entries: [],
                              selection: CommTranscriptSelection(), openCard: { _ in },
                              ask: { _ in nil })
        env.names = [CommChat.NameRef(code: "0c76cd92", id: "one", name: "Weather"),
                     CommChat.NameRef(code: "1b7c43a9", id: "two", name: "Trail")]
        env.titles = ["one": "Weather on the home page"]
        XCTAssertEqual(env.cardsNamed(in: "Merge 0c76cd92 now? 0c76cd92 is built.").map(\.id), ["one"])
        XCTAssertEqual(env.cardsNamed(in: "Merge 0c76cd92 now?").first?.title, "Weather on the home page")
        XCTAssertTrue(env.cardsNamed(in: "Push now?").isEmpty)
    }

    func testTheButtonsAreTheQueueItemsOptions() throws {
        let ask = try JSONDecoder().decode(ChiefAsk.self, from: Data("""
            {"id": "a", "who": "Lead Agents (Alpha)", "question": "What next?", "lane": "blocking",
             "options": [{"label": "Push", "detail": "push main"}]}
            """.utf8))
        let entries = ChatCardEnv.entries([ask])
        let found = CommChat.queueMatch(question: "What next?", who: "Lead Agents (Alpha)", prefix: false,
                                        among: entries)
        XCTAssertEqual(found?.options,
                       [CommChat.ShapeOption(label: "Push", detail: "push main")])

        // The card and the queue offer them at once, through one holder: what
        // two places press goes once. Put off, the queue offers only Wake and
        // the card still answers.
        var asleep = ask
        asleep.snoozedUntil = 5_000
        for (item, buttons) in [(ask, 2), (asleep, 1)] {
            var picture = Snapshot()
            picture.mission.chiefAsks = [item]
            var sent: [AskWire] = []
            let presses = AskPresses(
                seconds: 60, send: { sent.append($0); return ActionResult(ok: true, detail: "") },
                snapshot: { picture }, track: { _, _ in }, countUndo: { _ in })
            let env = ChatCardEnv(session: "s", speaker: "Chief", entries: entries,
                                  selection: CommTranscriptSelection(), openCard: { _ in },
                                  ask: { ChatCardEnv.ask($0, among: [item]) })
            let window = DemoWindow(size: NSSize(width: 360, height: 700)) {
                VStack {
                    ChatQuestionBox(key: "test|\(buttons)", question: "What next?", written: [],
                                    entry: found, note: "", kind: "question", env: env,
                                    presses: presses)
                    ChiefQueueList(asks: [item], snoozeChoices: [], onSnooze: { _, _ in "" },
                                   onDismiss: { _ in "" }, onChat: { _ in }, presses: presses)
                }
            }
            func offered() -> Int {
                window.elements().filter { $0.accessibilityRole?() == .button
                    && DemoWindow.label($0).contains("Push") }.count
            }
            // A queue of only snoozed items is one line until it is opened.
            XCTAssertEqual(window.press { $0 == "Show the queue" }, item == asleep)
            XCTAssertTrue(window.comes {
                (window.first { DemoWindow.label($0).hasPrefix("Wake ") } != nil) == (item == asleep)
            }, "Wake, and only on what is put off")
            XCTAssertTrue(window.comes { offered() == buttons }, "\(offered()) of \(buttons)")
            XCTAssertFalse(window.says(AgentAskView.elsewhere))
            XCTAssertTrue(window.press { $0.contains("Push") }, "the card's own, which is first")
            presses.answer(AskModel.ask(queue: ask), option: 0, from: .queue, byKey: false)
            XCTAssertEqual(presses.held.count, 1)
            XCTAssertEqual(presses.place(of: .queue(id: "a")), .chat)
            presses.flush()
            XCTAssertTrue(PumpWait.until { !sent.isEmpty })
            PumpWait.turn(0.02)
            XCTAssertEqual(sent, [.queue(id: "a", option: 1, text: "")], "one press, one answer")
            window.close()
        }
        DemoWindow.stopAccessibility()
        // A briefing's question that calls nobody still gets the box while
        // the Chief Agent has it, and once it is in the queue.
        var row = CommChat.ShapeRow()
        row.mark = "\u{2753}"
        row.who = "Lead Agents (Alpha)"
        row.ask = "What next?"
        XCTAssertTrue(CommChat.quietAsk(row, among: [], held: entries))
        XCTAssertTrue(CommChat.quietAsk(row, among: entries, held: []))
        XCTAssertFalse(CommChat.quietAsk(row, among: [], held: []))
        XCTAssertEqual(CommChat.cardHeader([row]).needs, "")
        row.needs = true
        XCTAssertFalse(CommChat.quietAsk(row, among: entries, held: []))
    }

    func testAPageTurnCarriesItsShape() throws {
        let page = CommChatPage(json: ["turns": [
            ["seq": 1, "kind": "agent", "text": "q",
             "shape": ["kind": "question", "question": "q"]],
            ["seq": 2, "kind": "agent", "text": "q", "shape": ["kind": "poster"]],
        ]])
        XCTAssertEqual(page.turns[0].shape?.kind, .question)
        XCTAssertNil(page.turns[1].shape)
    }

    func testTheLetGoLineIsAQuietUpdate() {
        var row = CommChat.ShapeRow()
        row.mark = "\u{21E0}"
        row.needs = false
        XCTAssertEqual(CommChat.markTag(row.mark), "")
        XCTAssertEqual(CommChat.markSymbol(row.mark), "tray.and.arrow.up")
        XCTAssertEqual(CommChat.updateLine([row]), "1 Lead full")
        XCTAssertEqual(CommChat.cardHeader([row]).needs, "")
    }
}

/// Dark Army's own reply to a press for several, on the shared URL session.
private final class ChatQueueReply: URLProtocol {
    static var detail = ""
    static var groups: [String] = []

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        var data = request.httpBody ?? Data()
        if let stream = request.httpBodyStream {
            stream.open()
            var buffer = [UInt8](repeating: 0, count: 4096)
            while case let read = stream.read(&buffer, maxLength: buffer.count), read > 0 {
                data.append(buffer, count: read)
            }
            stream.close()
        }
        let body = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:]
        let reply = DispatchQueue.main.sync { () -> [String: Any] in
            guard body["action"] as? String == "chief_queue_answer" else { return ["ok": true] }
            Self.groups.append(body["group"] as? String ?? "")
            return ["ok": true, "detail": Self.detail]
        }
        let response = HTTPURLResponse(url: request.url!, statusCode: 200,
                                       httpVersion: nil, headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: (try? JSONSerialization.data(withJSONObject: reply)) ?? Data())
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}
}
