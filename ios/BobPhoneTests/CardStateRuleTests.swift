import XCTest
@testable import BobPhone

final class CardStateRuleTests: XCTestCase {
    private func card(_ column: String) -> BoardCard {
        var c = BoardCard()
        c.id = "c1"
        c.column = column
        return c
    }

    private func read(_ card: BoardCard, _ facts: CardStateFacts = CardStateFacts()) -> CardStateReading {
        CardStateRule.read(card, facts: facts, now: 10_000)
    }

    func testAWaitingSessionAsksForAnAnswerWithHowLong() {
        var facts = CardStateFacts()
        facts.bucket = "waiting"
        facts.agent = "Mira"
        facts.waitingSince = 10_000 - 600
        let reading = read(card("in_progress"), facts)
        XCTAssertEqual(reading.headline, "Mira needs your answer")
        XCTAssertEqual(reading.detail, "Waiting 10 minutes. The work is paused.")
        XCTAssertTrue(reading.waitsOnPerson)
    }

    func testAFinishedCardSaysWhyTheMergeStopped() {
        var c = card("done")
        c.mergeState = "conflict"
        let reading = read(c)
        XCTAssertEqual(reading.kind, .mergeStopped)
        XCTAssertEqual(reading.detail, "It clashes with newer work.")
    }

    func testEveryKindHasWords() {
        for column in ["prep", "backlog", "in_progress", "done", ""] {
            let reading = read(card(column))
            XCTAssertFalse(reading.headline.isEmpty, column)
            XCTAssertFalse(reading.short.isEmpty, column)
        }
    }

    func testOrdinalsAndTimeLeft() {
        XCTAssertEqual(CardStateRule.ordinal(2), "Second")
        XCTAssertEqual(CardStateRule.ordinal(12), "12th")
        XCTAssertEqual(CardStateRule.ordinal(23), "23rd")
        XCTAssertEqual(CardStateRule.timeLeft(over: false, seconds: 30), "Almost done")
        XCTAssertEqual(CardStateRule.timeLeft(over: true, seconds: 900), "Longer than usual")
    }
}
