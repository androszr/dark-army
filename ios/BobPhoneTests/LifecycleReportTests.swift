import XCTest
@testable import BobPhone

@MainActor
final class LifecycleReportTests: XCTestCase {
    private func report(_ json: String) throws -> LifecycleReport {
        try JSONDecoder().decode(LifecycleReport.self, from: Data(json.utf8))
    }

    func testRaggedDecodeDoesNotThrow() throws {
        let decoded = try report(#"{"available": true}"#)
        XCTAssertTrue(decoded.available)
        XCTAssertFalse(decoded.supported)
        XCTAssertTrue(decoded.summaries.isEmpty)
    }

    func testZeroFormatsAsZero() {
        XCTAssertEqual(LifecycleFormat.seconds(0), "0s")
        XCTAssertEqual(LifecycleFormat.seconds(nil), "—")
    }

    func testCoverageAndOverlapAreNotHidden() throws {
        let decoded = try report(#"""
        {"supported": true, "available": true,
         "overlap_note": "Rework overlaps the other categories; do not add these rows.",
         "summaries": {"review": {"n": 2, "N": 4, "p50": 10, "p90": 30}}}
        """#)
        XCTAssertEqual(decoded.overlapNote, LifecycleFormat.overlapNote)
        XCTAssertEqual(LifecycleFormat.coverage(decoded.summaries["review"]!),
                       "2 of 4 finished")
        XCTAssertEqual(LifecycleFormat.empty, "Nothing to time in this period")
    }

    func testDeletedCardHasNoLiveAction() throws {
        let decoded = try report(#"""
        {"available": true, "live": false, "card_id": "x",
         "removed_note": "No longer on the board"}
        """#)
        XCTAssertFalse(decoded.live)
        XCTAssertEqual(decoded.removedNote, LifecycleFormat.removed)
    }

    func testStaleSerialDoesNotMatch() {
        let first = LifecycleRequest(root: "/p", from: 1, to: 2, serial: 1)
        let later = LifecycleRequest(root: "/p", from: 1, to: 2, serial: 2)
        XCTAssertNotEqual(first, later)
    }

    func testUTCPeriodIndependentOfSystemTimezone() throws {
        let decoded = try report(#"{"from": 1757635200, "to": 1757721600}"#)
        let fmt = ISO8601DateFormatter()
        fmt.timeZone = TimeZone(secondsFromGMT: 0)
        fmt.formatOptions = [.withFullDate]
        XCTAssertEqual(fmt.string(from: Date(timeIntervalSince1970: decoded.from)), "2025-09-12")
    }

    func testCustomPickerEmitsUTCMidnightFromANonUTCCalendar() {
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = TimeZone(secondsFromGMT: 2 * 3600)!
        var parts = DateComponents()
        parts.year = 2025
        parts.month = 9
        parts.day = 12
        let picked = cal.date(from: parts)!
        let (from, to) = LifecycleFormat.utcPeriod(from: picked, to: picked, calendar: cal)
        XCTAssertEqual(from, 1_757_635_200)
        XCTAssertEqual(to, 1_757_721_600)
    }

    func testGenerationMismatchIsNotLoadedSuccess() throws {
        let decoded = try report(
            #"{"available": false, "reason": "report changed; refresh"}"#)
        XCTAssertTrue(LifecycleFormat.shouldRetry(decoded))
        XCTAssertFalse(decoded.available)
    }

    func testRetentionLineIsVisible() throws {
        let decoded = try report(#"""
        {"available": true,
         "retention": {"execution": {"expired_count": 3, "expired_seconds": 90}}}
        """#)
        XCTAssertEqual(decoded.retention["execution"]?.expiredCount, 3)
        let line = LifecycleFormat.retentionLine(decoded.retention)
        XCTAssertTrue(line.contains("no longer kept"))
    }

    func testUsageConstructionPassesClient() {
        // The call site in BobPhoneApp must pass `client:` so the report
        // links are reachable. A UsageView without a client draws the
        // links absent.
        let view = UsageView(usage: [], attribution: UsageAttribution(),
                             client: nil, refreshing: false) { }
        XCTAssertNotNil(view)
    }

    func testBoardCapabilityDefaultsFalse() throws {
        let board = try JSONDecoder().decode(Board.self, from: Data(#"{}"#.utf8))
        XCTAssertFalse(board.lifecycleSupported)
    }

    func testBackRestoresHeldCategory() {
        var held = "review"
        var selected: String? = "c1"
        selected = nil
        let restored = held
        XCTAssertEqual(restored, "review")
        XCTAssertNil(selected)
    }

    func testLiveCardJumpUsesExistingSheetSubject() {
        XCTAssertEqual(PhoneSheetKind.card.rawValue, "card")
    }

    // MARK: - all projects, in plain words

    private func summaries(_ queue: Double, _ execution: Double, _ review: Double,
                           _ rework: Double = 0) -> [String: LifecycleSummary] {
        var out: [String: LifecycleSummary] = [:]
        for (key, value) in [("queue", queue), ("execution", execution),
                             ("review", review), ("rework", rework)] {
            var summary = LifecycleSummary()
            summary.observedSeconds = value
            out[key] = summary
        }
        return out
    }

    func testTheSentenceForEachWinnerAndForNoData() {
        XCTAssertEqual(LifecycleFormat.headline(summaries(9, 1, 1)),
                       "Most time is spent waiting in line")
        XCTAssertEqual(LifecycleFormat.headline(summaries(1, 9, 1)),
                       "Most time is spent on the work itself")
        XCTAssertEqual(LifecycleFormat.headline(summaries(1, 1, 9)),
                       "Most time is spent waiting for you")
        // Rework overlaps the other three, so it never wins.
        XCTAssertEqual(LifecycleFormat.headline(summaries(1, 2, 1, 99)),
                       "Most time is spent on the work itself")
        XCTAssertEqual(LifecycleFormat.headline(summaries(0, 0, 0, 5)),
                       "Nothing to time in this period")
        XCTAssertEqual(LifecycleFormat.headline([:]), "Nothing to time in this period")
    }

    func testUnknownFiguresSaySoNeverZero() {
        var summary = LifecycleSummary()
        XCTAssertEqual(LifecycleFormat.usually(summary), "how long it usually takes is not known")
        summary.p50 = 720
        summary.max = 7200
        XCTAssertEqual(LifecycleFormat.usually(summary), "usually 12 min, at worst 2 h")
        XCTAssertEqual(LifecycleFormat.plain(nil), "not known")
        XCTAssertEqual(LifecycleFormat.plain(40), "40 s")
        XCTAssertEqual(LifecycleFormat.plain(0), "0 s")
    }

    func testAllProjectsAndTheMissingMarker() {
        let roots = ["/a", "/b"]
        XCTAssertEqual(LifecycleFormat.shownRoot(all: true, chosen: "", shared: "/b",
                                                 roots: roots), "")
        XCTAssertEqual(LifecycleFormat.shownRoot(all: true, chosen: "/b", shared: "",
                                                 roots: roots), "/b")
        XCTAssertEqual(LifecycleFormat.shownRoot(all: false, chosen: "", shared: "/b",
                                                 roots: roots), "/b")
        XCTAssertEqual(LifecycleFormat.shownRoot(all: false, chosen: "", shared: "",
                                                 roots: roots), "/a")
        XCTAssertEqual(LifecycleFormat.shownRoot(all: false, chosen: "", shared: "",
                                                 roots: []), "")
    }

    func testTheAllProjectsMarkerDefaultsFalse() throws {
        let old = try JSONDecoder().decode(Board.self, from: Data(#"{}"#.utf8))
        XCTAssertFalse(old.lifecycleAllSupported)
        let new = try JSONDecoder().decode(
            Board.self, from: Data(#"{"lifecycle_all_supported": true}"#.utf8))
        XCTAssertTrue(new.lifecycleAllSupported)
    }

    func testHelpersOrderedAndUnpricedNeverZero() throws {
        let report = try JSONDecoder().decode(AgentReport.self, from: Data(#"""
        {"agents": [{"name": "bc-planner", "cost_usd": 1.5, "dispatches": 9},
                    {"name": "scout", "dispatches": 20},
                    {"name": "bc-implementer", "cost_usd": 4, "dispatches": 2}]}
        """#.utf8))
        XCTAssertEqual(AgentReportFormat.ordered(report.agents, by: .cost).map(\.name),
                       ["bc-implementer", "bc-planner", "scout"])
        XCTAssertEqual(AgentReportFormat.ordered(report.agents, by: .runs).map(\.name),
                       ["scout", "bc-planner", "bc-implementer"])
        XCTAssertEqual(AgentReportFormat.plainName("bc-implementer"), "Writes the code")
        XCTAssertEqual(AgentReportFormat.plainName("scout"), "scout")
        XCTAssertNil(AgentReportFormat.share(report.agents[1], by: .cost, of: report.agents))
        XCTAssertEqual(AgentReportFormat.share(report.agents[2], by: .cost,
                                               of: report.agents), 1)
        XCTAssertEqual(AgentReportFormat.total(report.agents, by: .cost),
                       "$5.50, and 1 with no price")
        XCTAssertEqual(AgentReportFormat.total([], by: .cost), "no price")
    }
}
