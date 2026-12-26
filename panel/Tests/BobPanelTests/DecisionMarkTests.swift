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

    /// The title is never rewritten to say a decision waits.
    func testTheTitleIsUntouched() throws {
        let row = try card(
            #"{"id":"a","title":"Rewrite the store","decision_question":"Keep it?"}"#)
        XCTAssertEqual(row.title, "Rewrite the store")
    }
}
