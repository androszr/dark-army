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

/// The phone's redraw-speed folds: each is the rule it replaced, once.
@MainActor
final class PhoneRedrawSpeedTests: XCTestCase {
    private func snapshot(_ json: String) throws -> Snapshot {
        try JSONDecoder().decode(Snapshot.self, from: Data(json.utf8))
    }

    private let fleetJSON = """
    {
      "agents": {
        "waiting": [{"session_id":"w1","nickname":"Wait","project":"P"}],
        "running": [{"session_id":"r1","nickname":"Run","project":"P"},
                    {"session_id":"w1","nickname":"Dup","project":"P"}],
        "finished": [{"session_id":"f1","nickname":"Done","project":"P"}],
        "abandoned": [{"session_id":"a1","nickname":"Dead","project":"P"}]
      },
      "board": {"cards": [
        {"id":"c1","title":"Bound","project":"P","session_id":"r1"},
        {"id":"c1","title":"Second same id","project":"P"},
        {"id":"c2","title":"Refining","project":"P","refine_state":"live",
         "refine_session_id":"w1"},
        {"id":"c3","title":"Stale refine","project":"P",
         "refine_session_id":"f1"}
      ]}
    }
    """

    func testTheStoredNeedsYouListEqualsTheComputedOne() throws {
        let client = PhoneClient()
        XCTAssertTrue(client.decisionItems.isEmpty)
        let snap = try snapshot("""
        {"agents": {"waiting": [{"session_id":"q1","nickname":"Ask","project":"P",
           "questions":[{"text":"ok?"}]}]},
         "board": {"cards": [{"id":"e1","title":"Ended","project":"P","needs_you":true}]}}
        """)
        client.snapshot = snap
        XCTAssertFalse(snap.decisionItems.isEmpty)
        XCTAssertEqual(client.decisionItems.map(\.id), snap.decisionItems.map(\.id))
        XCTAssertEqual(client.needsYouCount, snap.needsYouCount)
        // An in-place change (the hide list, a card) moves it too.
        client.snapshot.board.cards = []
        XCTAssertEqual(client.decisionItems.map(\.id),
                       client.snapshot.decisionItems.map(\.id))
        XCTAssertEqual(client.needsYouCount, client.snapshot.needsYouCount)
        client.snapshot = Snapshot()
        XCTAssertEqual(client.needsYouCount, 0)
    }

    func testTheLookupsAnswerLikeTheScansTheyReplaced() throws {
        let snap = try snapshot(fleetJSON)
        let index = SnapshotIndex(snap)
        for sid in ["w1", "r1", "f1", "a1", "none", ""] {
            let scan = snap.agents.all.first { $0.sessionId == sid }
            XCTAssertEqual(index.agentBySession[sid]?.nickname, scan?.nickname, sid)
            let row = snap.agents.row(session: sid)
            XCTAssertEqual(index.rowBySession[sid]?.0.nickname, row?.0.nickname, sid)
            XCTAssertEqual(index.rowBySession[sid]?.1, row?.1, sid)
            XCTAssertEqual(index.card(forSession: sid)?.id,
                           snap.board.card(forSession: sid)?.id, sid)
        }
        for id in ["c1", "c2", "c3", "zz"] {
            XCTAssertEqual(index.card(id: id)?.title,
                           snap.board.cards.first { $0.id == id }?.title, id)
        }
        // The first card of a repeated id wins, as `first` did.
        XCTAssertEqual(index.card(id: "c1")?.title, "Bound")
        // `f1` is an audit trail on c3, not a live refinement.
        XCTAssertNil(index.card(forSession: "f1"))
    }

    func testTheClientsLookupsFollowTheSnapshot() throws {
        let client = PhoneClient()
        client.snapshot = try snapshot(fleetJSON)
        XCTAssertEqual(client.fleetRow(session: "r1")?.1, "running")
        XCTAssertEqual(client.boardCard(id: "c2")?.title, "Refining")
        client.snapshot.board.cards = []
        XCTAssertNil(client.boardCard(id: "c2"))
        XCTAssertNil(client.boardCard(forSession: "r1"))
    }

    func testTheReadMemoHitsMissesAndKeepsTheHeldCopy() {
        let memo = ReadMemo(capacity: 2)
        let a = ReadMemo.key("scout_reports", ["q": "a"])
        let b = ReadMemo.key("scout_reports", ["q": "b"])
        XCTAssertNotEqual(a, b)
        XCTAssertNil(memo.held(a, as: String.self))
        memo.hold("first", for: a)
        XCTAssertEqual(memo.held(a, as: String.self), "first")
        XCTAssertNil(memo.held(b, as: String.self), "another argument is another entry")
        // A failed refresh never writes, so the held copy stays.
        XCTAssertEqual(memo.held(a, as: String.self), "first")
        memo.hold("second", for: a)
        XCTAssertEqual(memo.held(a, as: String.self), "second")
        // Capped, least recently used out.
        memo.hold("b", for: b)
        _ = memo.held(a, as: String.self)
        memo.hold("c", for: ReadMemo.key("plans"))
        XCTAssertEqual(memo.count, 2)
        XCTAssertNil(memo.held(b, as: String.self))
        XCTAssertEqual(memo.held(a, as: String.self), "second")
    }

    func testTheReadMemoIsPairingScoped() {
        let memo = ReadMemo()
        memo.adopt("one")
        memo.hold(1, for: "k")
        memo.adopt("one")
        XCTAssertEqual(memo.held("k", as: Int.self), 1)
        memo.adopt("two")
        XCTAssertNil(memo.held("k", as: Int.self))
    }

    func testTheWeekIsFoldedOnceAndMatchesTheDirectFold() throws {
        let report = try JSONDecoder().decode(HistoryWeekReport.self, from: Data(#"""
        {"available": true, "cards": [{"card_id": "c", "sessions": [
          {"session_id": "s", "provider": "claude", "phase": "implementation",
           "bound_at": 1758000000, "known": true, "token_cost_usd": 1.5}]}]}
        """#.utf8))
        let fold = HistoryWeekFold(report)
        let input = report.asLedgerInput()
        let direct = LedgerWeek.picture(cards: input.cards, others: input.others)
        XCTAssertEqual(fold.picture?.total, direct.total)
        XCTAssertEqual(fold.picture?.days.count, direct.days.count)
        XCTAssertEqual(fold.lines.count, HistoryWeekCards.lines(report.cards).count)
        XCTAssertNil(HistoryWeekFold(nil).picture)
        XCTAssertNil(HistoryWeekFold(HistoryWeekReport()).picture)
    }

    func testThePlanIsSplitOncePerText() {
        let text = "plain\n## Technical detail\nfine\n"
        let before = PlanSplitMemo.folds
        let first = PlanSplitMemo.split(text)
        let second = PlanSplitMemo.split(text)
        XCTAssertEqual(PlanSplitMemo.folds, before + 1)
        XCTAssertEqual(first.summary, second.summary)
        XCTAssertEqual(first.summary, PlanSplit.split(text).summary)
        XCTAssertEqual(first.detail, PlanSplit.split(text).detail)
        _ = PlanSplitMemo.split(text + "more")
        XCTAssertEqual(PlanSplitMemo.folds, before + 2, "a changed plan re-folds")
    }

    func testACachedFormatterStillFormatsInTheCurrentZone() {
        let date = Date(timeIntervalSince1970: 1_758_000_000)
        let built = FormatterMemo.built
        let a = FormatterMemo.string(date, pattern: "HH:mm")
        let b = FormatterMemo.string(date, pattern: "HH:mm")
        XCTAssertEqual(a, b)
        XCTAssertLessThanOrEqual(FormatterMemo.built, built + 1)
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone.current
        let direct = DateFormatter()
        direct.calendar = calendar
        direct.dateFormat = "HH:mm"
        XCTAssertEqual(a, direct.string(from: date))
        // Another zone is another entry, never the first one's text.
        var tokyo = Calendar(identifier: .gregorian)
        tokyo.timeZone = TimeZone(identifier: "Asia/Tokyo")!
        let key = FormatterMemo.string(date, pattern: "d MMM HH:mm", calendar: tokyo)
        XCTAssertFalse(key.isEmpty)
    }

    func testTheScoutDateLineIsMemoisedAndEqualsTheRow() throws {
        let row = try JSONDecoder().decode(ScoutReportRow.self, from: Data(
            #"{"path":"p","day":"","written_at":1758000000}"#.utf8))
        let before = ScoutDateLines.computed
        let first = ScoutDateLines.line(row)
        let second = ScoutDateLines.line(row)
        XCTAssertEqual(first, row.dateLine)
        XCTAssertEqual(first, second)
        XCTAssertLessThanOrEqual(ScoutDateLines.computed, before + 1)
    }
}


/// A failed ask over a held week says so above the week; with nothing held
/// the line stands alone; an ask in flight or a landed one shows no line.
final class HistoryWeekFailurePlaceTests: XCTestCase {
    func testAFailedAskOverAHeldWeekSitsAboveIt() {
        XCTAssertEqual(HistoryWeekFailure.place(hasPicture: true, asked: true,
                                                askFailed: true, loading: false), .aboveHeldWeek)
    }

    func testNothingHeldAndAskedShowsTheLineAlone() {
        XCTAssertEqual(HistoryWeekFailure.place(hasPicture: false, asked: true,
                                                askFailed: true, loading: false), .alone)
    }

    func testNoLineWhileAskingOrAfterALandedAsk() {
        XCTAssertEqual(HistoryWeekFailure.place(hasPicture: true, asked: true,
                                                askFailed: true, loading: true), .none)
        XCTAssertEqual(HistoryWeekFailure.place(hasPicture: false, asked: true,
                                                askFailed: true, loading: true), .none)
        XCTAssertEqual(HistoryWeekFailure.place(hasPicture: true, asked: true,
                                                askFailed: false, loading: false), .none)
        XCTAssertEqual(HistoryWeekFailure.place(hasPicture: false, asked: false,
                                                askFailed: false, loading: false), .none)
    }

    // MARK: - History's insights

    func testAnEmptyInsightsBodyIsAnUnavailableEmptyReport() throws {
        let decoded = try JSONDecoder().decode(Insights.Report.self, from: Data("{}".utf8))
        XCTAssertFalse(decoded.available)
        XCTAssertTrue(decoded.figures.isEmpty)
        XCTAssertTrue(decoded.findings.isEmpty)
        XCTAssertTrue(decoded.chart.days.isEmpty)
    }

    func testAProjectedInsightsAnswerDecodesWithoutCardsAndKeepsTheOneButton() throws {
        let decoded = try JSONDecoder().decode(Insights.Report.self, from: Data(#"""
        {"available": true, "range": "7d", "range_days": 7,
         "headline": "Agents finish a card in 16 min. Then it waits 10.4 h for you.",
         "headline_kind": "wait", "sub": "All projects · last 7 days · 40 cards finished their run",
         "figures": [{"key": "work", "tone": "green", "label": "Agent work per card",
                      "value_text": "16 min", "spoken": "Agent work per card: 16 min."}],
         "chart": {"max_hours": 20, "ticks": [0, 10, 20],
                   "end_labels": {"review_text": "10.4 h", "work_text": "16 min"},
                   "days": [{"day": "2026-12-20", "label": "Dec 20", "finished": 5,
                             "review_hours": 10.4, "work_hours": 0.27}],
                   "markers": [{"day": "2026-12-18", "label": "0.7.0"}]},
         "findings": [{"kind": "unmerged", "tone": "amber", "title": "6 finished cards are not merged",
                       "detail": "d", "count": 6, "verb": "open_board", "verb_label": "Open the board"},
                      {"kind": "model_share", "tone": "blue", "title": "Opus wrote 72%",
                       "detail": "d", "count": 72, "verb": "", "verb_label": ""}],
         "breakdown": {"lead": "x", "efficiency_pct": 2,
                       "segments": [{"key": "queue", "label": "Queued", "minutes": 25, "text": "25 min"}]},
         "tokens": {"lead": "", "days": []}, "footnote": "f"}
        """#.utf8))
        XCTAssertTrue(decoded.available)
        XCTAssertEqual(decoded.range, "7d")
        XCTAssertEqual(decoded.figures.first?.valueText, "16 min")
        XCTAssertEqual(decoded.chart.reviewText, "10.4 h")
        XCTAssertEqual(decoded.chart.days.first?.reviewHours, 10.4)
        XCTAssertEqual(decoded.findings.map(\.verb), ["open_board", ""])
        XCTAssertTrue(decoded.findings.allSatisfy { $0.cards.isEmpty })
        XCTAssertEqual(decoded.breakdown.segments.first?.minutes, 25)
    }

    func testTheInsightsLineBreaksAtADayWithNoValue() {
        let runs = Insights.Layout.points(days: [1, nil, 2], width: 100, height: 50, maxHours: 2)
        XCTAssertEqual(runs.count, 2)
    }
}
