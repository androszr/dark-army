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
        var unplanned = card("prep")
        unplanned.refineState = "ended"
        XCTAssertEqual(read(unplanned).headline, "Planning ended without a plan")
        var facts = CardStateFacts()
        facts.bucket = "waiting"
        facts.agent = "Mira"
        facts.waitingSince = 10_000 - 600
        let reading = read(card("in_progress"), facts)
        XCTAssertEqual(reading.headline, "Mira needs your answer")
        XCTAssertEqual(reading.detail, "Waiting 10 minutes. The work is paused.")
        XCTAssertTrue(reading.waitsOnPerson)
        var stuck = card("in_progress")
        stuck.needsYou = true
        stuck.decisionUndelivered = "You wrote to the agent yourself."
        XCTAssertNotEqual(read(stuck).headline, "Your answer is stuck")
        stuck.answerUnsent = true
        XCTAssertEqual(read(stuck).headline, "Your answer is stuck")
        XCTAssertEqual(read(stuck).short, "Answer stuck")
    }

    /// The Board's own tile: its line, its score and what VoiceOver hears.
    func testAFinishedCardSaysItsPlaceInTheReviewLineOrWhyTheMergeStopped() {
        var waiting = card("done")
        waiting.title = "Mend the toy fence"
        waiting.project = "alpha"
        waiting.priority = "0"
        waiting.reviewMergeRunning = true
        waiting.reviewMergePlace = 2
        waiting.reviewMergePhase = "waiting"
        var tile = BoardTileFacts(card: waiting, reading: read(waiting), stage: .done)
        XCTAssertEqual(tile.stageLine, "alpha \u{00B7} second in line for review")
        XCTAssertEqual(waiting.scoreWords, "P\u{00A0}0")
        XCTAssertEqual(tile.spoken,
                       "Mend the toy fence, priority 0, alpha, Second in line for review")
        waiting.priority = ""
        waiting.reviewMergePlace = 0
        waiting.reviewMergePhase = "reviewing"
        waiting.reviewRunning = true
        tile = BoardTileFacts(card: waiting, reading: read(waiting), stage: .done)
        XCTAssertEqual(tile.stageLine, "alpha \u{00B7} in review")
        XCTAssertEqual(waiting.scoreWords, "")
        XCTAssertFalse(tile.spoken.contains("priority"))

        var c = card("done")
        c.mergeState = "conflict"
        let reading = read(c)
        XCTAssertEqual(reading.kind, .mergeStopped)
        XCTAssertEqual(reading.detail, "It clashes with newer work.")

        let wire = #"{"id":"c1","column_name":"done","review_verdict":"stop","limits_stop":"approved"}"#
        let approved = try? JSONDecoder().decode(BoardCard.self, from: Data(wire.utf8))
        XCTAssertEqual(approved.map { read($0).kind }, .ready)

        // The Mac's one status, from the wire: merging, in line, held.
        let spotted = #"{"id":"c1","column_name":"done","lead_label":"Delta","merge_spot":{"state":"held","place":2,"why":"waits for the restart","action":"next"}}"#
        var held = try? JSONDecoder().decode(BoardCard.self, from: Data(spotted.utf8))
        XCTAssertEqual(held.map { read($0).short }, "2nd in line")
        XCTAssertEqual(held.map { read($0).detail },
                       "waits for the restart \u{00B7} Delta")
        XCTAssertEqual(held.map { CardStateRule.offersReviewMerge($0) }, false)
        XCTAssertEqual(held.map { CardStateRule.offersMergeNext($0) }, true)
        held?.mergeSpot = MergeSpot(state: "held")
        XCTAssertEqual(held.map { read($0).short }, "Delta has it")
        held?.mergeSpot = MergeSpot(state: "merging", step: "the tests")
        XCTAssertEqual(held.map { read($0).short }, "Merging")
        XCTAssertEqual(held.map { CardStateRule.band($0, read($0)) }, .now)
        // A card on its way in says so, over an open check.
        held?.manualCheckDue = true
        XCTAssertEqual(held.map { read($0).kind }, .merging)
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
