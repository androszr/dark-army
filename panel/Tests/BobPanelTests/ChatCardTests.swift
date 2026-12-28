import SwiftUI
import XCTest
@testable import BobPanel

/// A chat card's buttons are the queue item's options, it remembers what was
/// answered from it, and a report on one card offers that card's own
/// Review & merge.
@MainActor
final class ChatCardTests: XCTestCase {
    func testTheCardKeepsWhatWasAnsweredAndNotWhatWasTakenBack() {
        typealias State = AskPresses.State
        let held = State.held(words: "You answered: Push", since: Date())
        XCTAssertEqual(ChatGiven.keep(.open, held, queued: true, had: nil), "You answered: Push")
        XCTAssertNil(ChatGiven.keep(held, .sending, queued: true, had: "x"))
        XCTAssertEqual(ChatGiven.keep(held, .open, queued: true, had: "x"), "", "Undo")
        XCTAssertNil(ChatGiven.keep(.sending, .open, queued: false, had: "x"),
                     "answered: it left the queue")
        XCTAssertEqual(ChatGiven.keep(.sending, .refused("no"), queued: true, had: "x"), "")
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
