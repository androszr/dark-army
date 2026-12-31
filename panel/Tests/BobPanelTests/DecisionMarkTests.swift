import XCTest
@testable import BobPanel

/// The one-way question a session parked on a card, as the panel decodes it:
/// every key tolerant, a question with no answer is due, and the daemon's own
/// `decision_due` wins over the two strings.
final class DecisionMarkTests: XCTestCase {

    private func card(_ json: String) throws -> BoardCard {
        try JSONDecoder().decode(BoardCard.self, from: Data(json.utf8))
    }

    /// An older daemon sends none of the three keys; the card has no
    /// decision and the board does not blank.
    func testAbsentKeysDecodeToNoDecision() throws {
        let row = try card(#"{"id":"a","title":"t"}"#)
        XCTAssertEqual(row.decisionQuestion, "")
        XCTAssertEqual(row.decisionAnswer, "")
        XCTAssertFalse(row.decisionDue)
        XCTAssertNil(row.decisionChoices)
        // A damaged value is no choices, never a blank card.
        let damaged = try card(
            #"{"id":"a","title":"kept","decision_choices":{"options":7}}"#)
        XCTAssertNil(damaged.decisionChoices)
        XCTAssertEqual(damaged.title, "kept")
        let one = try card(
            #"{"id":"a","decision_choices":{"question":"q","options":[{"label":"x","answer":"x"}]}}"#)
        XCTAssertNil(one.decisionChoices)
    }

    /// A question with no answer is due, even from a daemon that sends no
    /// `decision_due` (the half-upgraded fallback shows it).
    func testAQuestionWithNoAnswerIsDue() throws {
        let row = try card(
            #"{"id":"a","title":"t","decision_question":"Keep the old column?"}"#)
        XCTAssertEqual(row.decisionQuestion, "Keep the old column?")
        XCTAssertTrue(row.decisionDue)
    }

    /// An answered question stays on the card but is no longer due.
    func testAnAnsweredQuestionIsNotDue() throws {
        let row = try card(
            #"{"id":"a","title":"t","decision_question":"Keep it?","decision_answer":"Drop it","decision_due":false}"#)
        XCTAssertEqual(row.decisionAnswer, "Drop it")
        XCTAssertFalse(row.decisionDue)
        let older = try card(
            #"{"id":"a","title":"t","decision_question":"Keep it?","decision_answer":"Drop it"}"#)
        XCTAssertFalse(older.decisionDue)
    }

    /// The daemon's `decision_due: false` wins over a non-empty question,
    /// and a due flag with no question is no line at all.
    func testTheDaemonsFlagWinsAndNothingDrawsWithoutAQuestion() throws {
        let held = try card(
            #"{"id":"a","title":"t","decision_question":"Keep it?","decision_due":false}"#)
        XCTAssertFalse(held.decisionDue)
        let empty = try card(#"{"id":"a","title":"t","decision_due":true}"#)
        XCTAssertFalse(empty.decisionDue)
    }

    /// The daemon's sentence for an answer that did not arrive: absent from
    /// an older daemon (and from a card with nothing to say), so no line and
    /// no Send again; present, it is kept word for word.
    func testTheUndeliveredSentenceDecodesTolerantly() throws {
        let absent = try card(#"{"id":"a","title":"t","decision_answer":"Drop it"}"#)
        XCTAssertEqual(absent.decisionUndelivered, "")
        XCTAssertEqual(absent.decisionSendWord, "Send again")
        XCTAssertFalse(absent.answerUnsent)
        let unsent = try card(#"{"id":"a","title":"t","answer_unsent":true}"#)
        XCTAssertTrue(unsent.answerUnsent)
        let now = try card(#"{"id":"a","title":"t","decision_send_word":"Send now"}"#)
        XCTAssertEqual(now.decisionSendWord, "Send now")
        let empty = try card(#"{"id":"a","title":"t","decision_undelivered":""}"#)
        XCTAssertEqual(empty.decisionUndelivered, "")
        let wrong = try card(#"{"id":"a","title":"kept","decision_undelivered":7}"#)
        XCTAssertEqual(wrong.decisionUndelivered, "")
        XCTAssertEqual(wrong.title, "kept")
        let present = try card(
            #"{"id":"a","title":"t","decision_question":"Keep it?","decision_answer":"Drop it","decision_undelivered":"This answer did not reach the agent."}"#)
        XCTAssertEqual(present.decisionUndelivered,
                       "This answer did not reach the agent.")
        XCTAssertFalse(present.decisionDue)
    }

    /// One press holds the choice's words for the Undo wait: taken back,
    /// nothing is sent; let through, the words go with the question they
    /// answer.
    @MainActor
    func testAChoiceIsHeldAndSendsItsWordsWithTheQuestion() async throws {
        let row = try card(
            #"{"id":"c","column_name":"in_progress","decision_question":"Which? (1) a (2) b","decision_choices":{"question":"Which?","risky":false,"options":[{"label":"Keep","detail":"","answer":"Keep"},{"label":"Drop","detail":"gone","answer":"Drop \u2014 gone"}]}}"#)
        XCTAssertEqual(row.decisionChoices?.options.map(\.label), ["Keep", "Drop"])
        let client = DaemonClient()
        var board = Board()
        board.cards = [row]
        client.snapshot.board = board
        var sent: [CardSend] = []
        let presses = LookPresses(seconds: 60, count: { _ in })
        let actions = BoardCardActions(
            state: BoardState(), client: client, presses: presses,
            transport: { write in
                sent.append(write)
                return ActionResult(ok: true, detail: "")
            })
        let words = try XCTUnwrap(row.decisionChoices?.options.last?.answer)

        actions.answer(row, words: words)
        XCTAssertEqual(presses.current?.id, "card:c:answer")
        presses.undo()
        presses.flush()
        for _ in 0..<60 { await Task.yield() }
        XCTAssertTrue(sent.isEmpty)

        // A typed answer drops the held choice.
        actions.answer(row, words: words)
        actions.dropHeldAnswer("c")
        XCTAssertNil(presses.current)
        presses.flush()
        for _ in 0..<60 { await Task.yield() }
        XCTAssertTrue(sent.isEmpty)

        actions.answer(row, words: words)
        presses.flush()
        for _ in 0..<60 { await Task.yield() }
        try? await Task.sleep(nanoseconds: 30_000_000)
        XCTAssertEqual(sent, [.answer("c", words: "Drop \u{2014} gone",
                                      question: "Which? (1) a (2) b")])

        // A choice the Mac refused goes once typed words landed; another
        // step's refusal stays.
        let refused = BoardState()
        let page = BoardCardActions(state: refused, client: client, presses: presses)
        page.noteAnswer("c", ActionResult(ok: false, detail: "It changed"))
        XCTAssertEqual(refused.refusals["c"], "It changed")
        page.noteAnswer("c", ActionResult(ok: true, detail: ""))
        XCTAssertEqual(refused.refusals["c"], "")
        refused.refuse("c", "No room", press: .start)
        page.noteAnswer("c", ActionResult(ok: true, detail: ""))
        XCTAssertEqual(refused.refusals["c"], "No room")
    }
}
