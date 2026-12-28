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

    func testTheButtonsAreTheQueueItemsOptionsInOnePlace() throws {
        let ask = try JSONDecoder().decode(ChiefAsk.self, from: Data("""
            {"id": "a", "who": "Lead Agents (Alpha)", "question": "What next?", "lane": "blocking",
             "options": [{"label": "Push", "detail": "push main"}]}
            """.utf8))
        let entries = ChatCardEnv.entries([ask])
        let found = CommChat.queueMatch(question: "What next?", who: "Lead Agents (Alpha)", prefix: false,
                                        among: entries)
        XCTAssertEqual(found?.options,
                       [CommChat.ShapeOption(label: "Push", detail: "push main")])

        // On a page the queue leads where it draws the answers, then the work
        // card's row, then this card.
        let places = QuestionPlaces()
        func away(_ kind: String) -> String? { ChatQuestionBox.elsewhere("a", kind: kind, places) }
        XCTAssertNil(away("question"))
        let row = UUID()
        places.claim(["a"], at: .work, by: row)
        XCTAssertEqual(away("question"), ChatQuestionBox.answerBelow)
        XCTAssertNil(away("work"))

        // The queue itself says what it answers: all of it, or nothing while
        // it is folded behind his own question.
        for (behindHis, line) in [(false, CommChat.answerInQueueLine), (true, nil)] as [(Bool, String?)] {
            let window = DemoWindow(size: NSSize(width: 360, height: 400)) {
                ChiefQueueList(asks: [ask], snoozeChoices: [], behindHis: behindHis,
                               onSnooze: { _, _ in "" }, onDismiss: { _ in "" }, onChat: { _ in },
                               presses: AskPresses(), places: places)
            }
            PumpWait.quiet(host: window.host) { away("work") }
            XCTAssertEqual(away("work"), line)
            window.window.contentView = nil
            window.window.close()
            XCTAssertTrue(PumpWait.until { away("work") == nil }, "the column closed")
        }
        places.claim([], at: .work, by: row)
        XCTAssertNil(away("question"), "answered here again")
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
