import XCTest
@testable import BobPhone

final class HistoryRulesTests: XCTestCase {
    private var calendar: Calendar {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = TimeZone(identifier: "UTC")!
        return c
    }

    func testMonthOpensAndAMacWithoutInsightsShowsTheWeek() {
        XCTAssertEqual(HistoryRules.opening(insights: true), "30d")
        XCTAssertEqual(HistoryRules.opening(insights: false), "7d")
        XCTAssertEqual(Insights.ranges.map(HistoryRules.rangeLabel), ["Week", "Month", "3 months"])
    }

    func testALateAnswerForAnotherTimeIsDropped() {
        XCTAssertTrue(HistoryRules.keeps(asked: "7d", chosen: "7d"))
        XCTAssertFalse(HistoryRules.keeps(asked: "90d", chosen: "30d"))
    }

    func testNamesGoByTheExactIdAndNeverGuess() {
        let names = HistoryRules.names(ids: ["c1", "gone"], cards: [
            (id: "c1", title: "Widget colours", project: "pocket-weather"),
            (id: "gone-2", title: "Another card", project: "inkwell"),
        ])
        XCTAssertEqual(names["c1"], HistoryRules.Name(title: "Widget colours",
                                                      project: "pocket-weather"))
        XCTAssertNil(names["gone"])
    }

    func testGoneIsSaidOnlyWhenTheFinishedColumnIsWhole() {
        XCTAssertEqual(HistoryCardRow(id: "x", cost: 1).title, "Name not on this phone yet")
        XCTAssertEqual(HistoryCardRow(id: "x", cost: 1, finishedKnown: true).title,
                       "No longer on the board")
    }

    func testTheFinishedColumnIsReadPageByPageToItsEnd() {
        XCTAssertEqual(HistoryRules.finishedStep(offset: 0, next: 40, more: true, pages: 1), .fetch(40))
        XCTAssertEqual(HistoryRules.finishedStep(offset: 40, next: nil, more: false, pages: 2), .whole)
        // Cut with nowhere to go on, a place that does not move, or too many
        // pages: the column is not known.
        XCTAssertEqual(HistoryRules.finishedStep(offset: 0, next: nil, more: true, pages: 1), .short)
        XCTAssertEqual(HistoryRules.finishedStep(offset: 40, next: 40, more: true, pages: 2), .short)
        XCTAssertEqual(HistoryRules.finishedStep(offset: 0, next: 1, more: true,
                                                 pages: HistoryRules.finishedPageLimit), .short)
    }

    func testTheWeekSentenceNeverSaysZeroDollarsForNoPrice() {
        XCTAssertEqual(HistoryRules.weekSentence(cards: 23, total: "$41", priced: true),
                       "23 cards, $41 of work")
        XCTAssertEqual(HistoryRules.weekSentence(cards: 1, total: "$2", priced: true),
                       "1 card, $2 of work")
        XCTAssertEqual(HistoryRules.weekSentence(cards: 3, total: "not priced", priced: false),
                       "3 cards, not priced")
        XCTAssertEqual(HistoryRules.weekSentence(cards: 0, total: "not priced", priced: false),
                       "No cards this week")
    }

    func testTheBusiestDayAndATie() {
        let days = [(day: "2026-12-15", cost: 4.0, priced: true),
                    (day: "2026-12-16", cost: 0.0, priced: false),
                    (day: "2026-12-17", cost: 4.0, priced: true)]
        let busiest = HistoryRules.busiest(days)
        XCTAssertEqual(busiest, ["2026-12-15", "2026-12-17"])
        let names = busiest.map { HistoryRules.weekday($0, calendar: calendar) }
        XCTAssertEqual(HistoryRules.busiestLine(names),
                       "Tuesday and Thursday were the busiest days.")
        XCTAssertEqual(HistoryRules.busiestLine(["Thursday"]), "Thursday was the busiest day.")
        XCTAssertEqual(HistoryRules.busiest([(day: "d", cost: 0, priced: false)]), [])
    }

    func testTheShownDayFallsBackToTheLatestDayWithCards() {
        XCTAssertEqual(HistoryRules.shownDay(busiest: ["a", "b"], cardDays: ["c"]), "b")
        XCTAssertEqual(HistoryRules.shownDay(busiest: [], cardDays: ["2026-12-15", "2026-12-17"]),
                       "2026-12-17")
        XCTAssertNil(HistoryRules.shownDay(busiest: [], cardDays: []))
        XCTAssertEqual(HistoryRules.dayTitle("2026-12-17", calendar: calendar),
                       "Thursday, 17 December")
    }

    func testTheCautionsAreKeptInWords() {
        XCTAssertEqual(HistoryRules.cautions(truncated: false, partial: false, codexPartial: false), [])
        XCTAssertEqual(HistoryRules.cautions(truncated: true, partial: true, codexPartial: true),
                       ["Some cards were left out.",
                        "The Mac's history is a partial read.",
                        "Codex history is still being read."])
    }

    func testTheSlowestPartIsOnlyNamedWhenAPartHasTime() {
        XCTAssertEqual(HistoryRules.longest([5, 18, 2]), 1)
        XCTAssertNil(HistoryRules.longest([]))
        XCTAssertNil(HistoryRules.longest([0, 0]))
        XCTAssertEqual(HistoryRules.timeParts(lead: "Most of it waits.",
                                              parts: [("Work", "16 min"), ("Review", "10 h")]),
                       ["Where an average card's time goes", "Most of it waits.",
                        "Work, 16 min", "Review, 10 h"])
    }

    func testACardsLineSaysWhoRanItHowOftenAndEachPhasesCost() {
        var row = HistoryCardRow(id: "x", name: .init(title: "T", project: "inkwell"), cost: 3)
        XCTAssertEqual(row.detail, "inkwell", "nothing is said where nothing is known")
        row.provider = "grok"
        row.runs = 2
        row.phases = [.init(name: "implementation", cost: 2), .init(name: "review", cost: nil)]
        XCTAssertEqual(row.detail,
                       "inkwell · Grok · 2 runs · implementation \(LedgerWeek.usd(2)) · review not priced")
        XCTAssertTrue(row.detailHasMoney)
    }

    func testOnePageFailsOnlyWhenBothHalvesDid() {
        XCTAssertTrue(HistoryRules.failsWhole(weekFailed: true, figuresFailed: true))
        XCTAssertFalse(HistoryRules.failsWhole(weekFailed: true, figuresFailed: false))
        XCTAssertFalse(HistoryRules.failsWhole(weekFailed: false, figuresFailed: true))
        XCTAssertTrue(HistoryRules.failsWhole(weekFailed: true, figuresFailed: nil))
        XCTAssertFalse(HistoryRules.failsWhole(weekFailed: nil, figuresFailed: nil))
    }
}
