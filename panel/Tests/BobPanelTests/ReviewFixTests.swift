import Combine
import XCTest
@testable import BobPanel

/// The review findings on `plans/2026-12-05-history-speed.md` and
/// `plans/2026-12-05-panel-redraw-speed.md`: a held History report that did
/// not refresh, a work record held for another run, the agent filter's
/// settled signal and the Reports highlight and date lines.
@MainActor
final class ReviewFixTests: XCTestCase {
    private var utc: Calendar {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = TimeZone(identifier: "UTC")!
        return c
    }

    private func date(_ s: String) -> Date {
        let f = ISO8601DateFormatter()
        return f.date(from: s)!
    }

    // MARK: History hold

    func testAHeldReportAgesOutAfterTenMinutes() {
        let at = date("2026-12-05T10:00:00Z")
        XCTAssertTrue(HistoryHold.usable(range: "30d", heldAt: at,
                                         now: at.addingTimeInterval(599), calendar: utc))
        XCTAssertFalse(HistoryHold.usable(range: "30d", heldAt: at,
                                          now: at.addingTimeInterval(601), calendar: utc))
    }

    func testAHeldTodayNeverCrossesIntoAnotherDay() {
        let at = date("2026-12-05T23:58:00Z")
        let now = date("2026-12-06T00:01:00Z")
        XCTAssertFalse(HistoryHold.usable(range: "today", heldAt: at, now: now, calendar: utc))
        XCTAssertTrue(HistoryHold.usable(range: "7d", heldAt: at, now: now, calendar: utc))
    }

    func testTheTaskGuardAsksAgainForAStaleReportOrANewDay() {
        let at = date("2026-12-05T10:00:00Z")
        let soon = at.addingTimeInterval(60)
        XCTAssertFalse(HistoryHold.needsFetch(loadedMatches: true, stale: false, range: "30d",
                                              loadedAt: at, now: soon, calendar: utc))
        XCTAssertTrue(HistoryHold.needsFetch(loadedMatches: true, stale: true, range: "30d",
                                             loadedAt: at, now: soon, calendar: utc))
        XCTAssertTrue(HistoryHold.needsFetch(loadedMatches: false, stale: false, range: "30d",
                                             loadedAt: at, now: soon, calendar: utc))
        XCTAssertTrue(HistoryHold.needsFetch(loadedMatches: true, stale: false, range: "today",
                                             loadedAt: at,
                                             now: date("2026-12-06T00:05:00Z"), calendar: utc))
    }

    func testAFailedRefreshIsStaleAndSaysSoACancelOnlyMarksItStale() {
        XCTAssertTrue(HistoryHold.flags(after: .failed).stale)
        XCTAssertTrue(HistoryHold.flags(after: .failed).failed)
        XCTAssertTrue(HistoryHold.flags(after: .cancelled).stale)
        XCTAssertFalse(HistoryHold.flags(after: .cancelled).failed)
        XCTAssertFalse(HistoryHold.flags(after: .landed).stale)
        XCTAssertFalse(HistoryHold.flags(after: .landed).failed)
        XCTAssertEqual(HistoryHold.subtitleSuffix(refreshing: true, failed: false), " · refreshing…")
        XCTAssertEqual(HistoryHold.subtitleSuffix(refreshing: false, failed: true),
                       " · could not refresh")
        XCTAssertEqual(HistoryHold.subtitleSuffix(refreshing: false, failed: false), "")
    }

    // MARK: Work record

    func testAWorkRecordIsHeldPerRunNotPerCard() throws {
        let first = CardFetchHold.workRecordKey(id: "c1", at: 100)
        let second = CardFetchHold.workRecordKey(id: "c1", at: 200)
        XCTAssertNotEqual(first, second)
        var hold = CardFetchHold().workRecord
        let old = try JSONDecoder().decode(
            WorkRecord.self, from: Data(#"{"session_id":"old-run"}"#.utf8))
        hold.store(old, for: first)
        XCTAssertNil(hold.value(for: second), "a new run never draws the last run's record")
        XCTAssertEqual(hold.value(for: first)?.sessionId, "old-run")
    }

    // MARK: Agent filter

    func testTheSettledSignalIsBuiltOnceAndFollowsAPause() {
        let state = AgentFilterState()
        var seen: [String] = []
        let bag = state.settled.sink { seen.append($0) }
        defer { bag.cancel() }
        state.text = "a"
        state.text = "ab"
        XCTAssertEqual(seen, [""], "nothing settles mid-typing")
        let done = expectation(description: "settled")
        let wait = state.settled.dropFirst().sink { _ in done.fulfill() }
        defer { wait.cancel() }
        waitForExpectations(timeout: 2)
        XCTAssertEqual(seen, ["", "ab"])
    }

    // MARK: Reports

    private func report(_ path: String) throws -> ScoutReportRow {
        let json = #"{"path":"\#(path)","project":"p","title":"t","written_at":1}"#
        return try JSONDecoder().decode(ScoutReportRow.self, from: Data(json.utf8))
    }

    func testTheHighlightIsClearedWhenTheIndexOrHitsAreReplaced() throws {
        let page = ReportsPageState()
        var index = ScoutReportIndex()
        index.rows = [try report("/a"), try report("/b")]
        page.index = index
        page.highlight = 1
        page.index = index
        XCTAssertNil(page.highlight)
        page.highlight = 0
        page.hits = ScoutReportIndex()
        XCTAssertNil(page.highlight)
    }

    func testTheDateLineIsMemoisedAndMatchesTheRow() throws {
        let row = try report("/a")
        let before = ScoutDateLines.computed
        let one = ScoutDateLines.line(row)
        let two = ScoutDateLines.line(row)
        XCTAssertEqual(one, row.dateLine)
        XCTAssertEqual(one, two)
        XCTAssertLessThanOrEqual(ScoutDateLines.computed - before, 1)
    }
}
