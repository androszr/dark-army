import XCTest
@testable import BobPhone

/// The sealed `history_week` read decodes tolerantly, and absent money is
/// never zero money on the way into the week fold.
@MainActor
final class HistoryWeekTests: XCTestCase {
    private func report(_ json: String) throws -> HistoryWeekReport {
        try JSONDecoder().decode(HistoryWeekReport.self, from: Data(json.utf8))
    }

    func testAnEmptyBodyIsNotAvailable() throws {
        let decoded = try report("{}")
        XCTAssertFalse(decoded.available)
        XCTAssertTrue(decoded.cards.isEmpty)
        XCTAssertTrue(decoded.otherDays.isEmpty)
    }

    func testMissingOtherDaysIsAnEmptyList() throws {
        let decoded = try report(#"{"available": true, "cards": []}"#)
        XCTAssertTrue(decoded.available)
        XCTAssertTrue(decoded.otherDays.isEmpty)
    }

    func testAnAbsentTokenCostIsNilAndAReportedZeroIsZero() throws {
        let decoded = try report(#"""
        {"available": true, "cards": [{"card_id": "c", "sessions": [
          {"session_id": "s", "provider": "claude", "phase": "implementation",
           "bound_at": 1758000000, "known": true, "reported_cost_usd": 0}]}]}
        """#)
        let session = try XCTUnwrap(decoded.cards.first?.sessions.first)
        XCTAssertNil(session.tokenCostUsd)
        XCTAssertEqual(session.reportedCostUsd, 0)
        let input = decoded.asLedgerInput()
        XCTAssertNil(input.cards.first?.sessions.first?.tokenCostUsd)
        XCTAssertEqual(input.cards.first?.sessions.first?.reportedCostUsd, 0)
    }

    func testAWeekWithNoPriceSaysSoRatherThanZero() throws {
        let decoded = try report(#"""
        {"available": true, "cards": [{"card_id": "c", "sessions": [
          {"session_id": "s", "provider": "grok", "phase": "implementation",
           "bound_at": 1758000000, "known": false}]}]}
        """#)
        let input = decoded.asLedgerInput()
        let now = Date(timeIntervalSince1970: 1_758_000_000)
        let picture = LedgerWeek.picture(cards: input.cards, others: input.others, now: now)
        XCTAssertEqual(picture.total, "not priced")
        XCTAssertEqual(picture.days.last?.figure, "—")
    }

    // MARK: - Claude's limit pressure

    func testAbsentLimitsGiveAnEmptyReportAndNoPicture() throws {
        let decoded = try report(#"{"available": true, "cards": []}"#)
        XCTAssertTrue(decoded.limits.series.isEmpty)
        XCTAssertNil(decoded.limits.pressure())
    }

    func testANullFiveHourReadingStaysNil() throws {
        let decoded = try report(#"""
        {"available": true, "limits": {"from": 0, "to": 86400,
          "series": [{"ts": 100, "five_hour_pct": null, "seven_day_pct": 40}],
          "resets": []}}
        """#)
        XCTAssertNil(decoded.limits.series[0].fiveHourPct)
        XCTAssertEqual(decoded.limits.series[0].sevenDayPct, 40)
        let picture = decoded.limits.pressure()
        XCTAssertNil(picture?.fiveHourPeak)
        XCTAssertEqual(picture?.sevenDayPeak, 40)
        XCTAssertEqual(picture?.headline, "7d peak 40%")
    }

    func testAFullBlockGivesTheSharedFoldsPicture() throws {
        let decoded = try report(#"""
        {"available": true, "limits": {"from": 0, "to": 604800,
          "series": [{"ts": 100, "five_hour_pct": 10, "seven_day_pct": 5},
                     {"ts": 200, "five_hour_pct": 80, "seven_day_pct": 6}],
          "resets": [150]}}
        """#)
        let direct = LimitPressure.picture(
            points: [LimitPressure.Point(ts: 100, fiveHour: 10, sevenDay: 5),
                     LimitPressure.Point(ts: 200, fiveHour: 80, sevenDay: 6)],
            resets: [150], from: 0, to: 604800)
        XCTAssertEqual(decoded.limits.pressure(), direct)
        XCTAssertEqual(direct?.columns.count, 84)
        XCTAssertEqual(direct?.columns[0].fiveHour, 80)
        XCTAssertEqual(direct?.columns[0].reset, true)
    }

    // MARK: - The day's cards

    private let now = Date(timeIntervalSince1970: 1_758_000_000)

    private func card(_ id: String, token: Double?, reported: Double? = nil,
                      daysAgo: Int = 0, phase: String = "implementation") -> HistoryWeekCard {
        var session = HistoryWeekSession()
        session.sessionId = "s-\(id)"
        session.provider = "claude"
        session.phase = phase
        session.boundAt = now.addingTimeInterval(-Double(daysAgo) * 86_400).timeIntervalSince1970
        session.known = token != nil
        session.tokenCostUsd = token
        session.claudeTokenCostUsd = token
        session.reportedCostUsd = reported
        var card = HistoryWeekCard()
        card.cardId = id
        card.sessions = [session]
        return card
    }

    func testTheDaysCardsAreLargestFirstAndShareTheDaysLargest() {
        let lines = HistoryWeekCards.lines(
            [card("small", token: 1), card("big", token: 4), card("old", token: 9, daysAgo: 3)],
            now: now)
        let day = lines.first { $0.id == "big" }?.day ?? ""
        let today = HistoryWeekCards.onDay(lines, day)
        XCTAssertEqual(today.map(\.id), ["big", "small"])
        XCTAssertEqual(today.first?.share, 1)
        XCTAssertEqual(today[1].share, 0.25, accuracy: 1e-9)
        XCTAssertEqual(lines.first?.id, "old")
    }

    func testACardWithNoPriceIsNotPricedAndNeverZero() {
        let lines = HistoryWeekCards.lines([card("free", token: nil, reported: 2)], now: now)
        XCTAssertNil(lines.first?.token)
        XCTAssertEqual(lines.first?.reported, 2)
        XCTAssertTrue(HistoryWeekCards.costliest(lines).isEmpty)
    }

    func testTheCostliestListIsTopFiveWithAPrice() {
        let cards = (0..<7).map { card("c\($0)", token: Double($0 + 1)) } + [card("free", token: nil)]
        let top = HistoryWeekCards.costliest(HistoryWeekCards.lines(cards, now: now))
        XCTAssertEqual(top.map(\.id), ["c6", "c5", "c4", "c3", "c2"])
        XCTAssertEqual(top.first?.share, 1)
    }

    func testPhasesSumPerPhaseAndAreNamedByTheSealedPayloadOnly() throws {
        var one = card("a", token: 2)
        var review = one.sessions[0]
        review.sessionId = "s2"
        review.phase = "review"
        review.tokenCostUsd = 1
        one.sessions.append(review)
        let line = try XCTUnwrap(HistoryWeekCards.lines([one], now: now).first)
        XCTAssertEqual(line.phases.map(\.name), ["implementation", "review"])
        XCTAssertEqual(line.phases.map(\.cost), [2, 1])
        XCTAssertEqual(line.runs, 2)
    }

    func testTheAxisIsRoundAndTheAverageIsOverDaysWithAPrice() {
        XCTAssertEqual(HistoryWeekCards.niceMax(0), 1)
        XCTAssertEqual(HistoryWeekCards.niceMax(13), 15, accuracy: 1e-9)
        XCTAssertEqual(HistoryWeekCards.niceMax(100), 100, accuracy: 1e-9)
        XCTAssertEqual(HistoryWeekCards.axis(12.5), "$12.50")
        XCTAssertEqual(HistoryWeekCards.axis(250), "$250")
        XCTAssertEqual(HistoryWeekCards.axis(1500), "$1.5k")
        let cards = [card("a", token: 2), card("b", token: 4, daysAgo: 2)]
        let picture = LedgerWeek.picture(cards: cards.map(\.ledger), others: [], now: now)
        XCTAssertEqual(HistoryWeekCards.average(picture.days), 3)
        XCTAssertEqual(HistoryWeekCards.busiest(picture.days)?.tokenCost, 4)
        let empty = LedgerWeek.picture(cards: [], others: [], now: now)
        XCTAssertNil(HistoryWeekCards.average(empty.days))
        XCTAssertNil(HistoryWeekCards.busiest(empty.days))
    }

    func testALongCardIdIsShortenedAndAShortOneIsKept() {
        XCTAssertEqual(HistoryWeekCards.short("abc"), "abc")
        XCTAssertEqual(HistoryWeekCards.short("0123456789abcdef"), "01234567…")
    }
}
