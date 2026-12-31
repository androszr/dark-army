import XCTest
@testable import BobPhone

/// The Scouting screen's grep rule and the header's order — the same
/// `ScoutReports.swift` the Mac runs, byte-pinned by
/// `test_scout_reports_surface.py`.
final class ScoutReportSearchTests: XCTestCase {
    private func row() -> ScoutReportRow {
        var row = ScoutReportRow()
        row.title = "Why the relay is busy"
        row.verdict = "The idle poll is most of the bill"
        row.question = "What drives Upstash?"
        row.project = "dark-army"
        row.cardTitle = "Scout: Redis"
        row.recommendation = "build"
        return row
    }

    func testEachSearchedFieldMatches() {
        for query in ["relay", "idle poll", "upstash", "dark-army", "redis", "build"] {
            XCTAssertTrue(ScoutReportSearch.matches(query: query, row: row()), query)
        }
        XCTAssertFalse(ScoutReportSearch.matches(query: "zzqx", row: row()))
    }

    func testMatchingIgnoresCaseAndDiacritics() {
        var r = row()
        r.title = "Café report"
        XCTAssertTrue(ScoutReportSearch.matches(query: "CAFE", row: r))
    }

    func testAnEmptyOrBlankQueryMatchesEverythingAndIsNotASearch() {
        XCTAssertTrue(ScoutReportSearch.matches(query: "", row: row()))
        XCTAssertTrue(ScoutReportSearch.matches(query: "   ", row: row()))
        XCTAssertFalse(ScoutReportSearch.isSearching("  "))
        XCTAssertTrue(ScoutReportSearch.isSearching("relay"))
    }

    func testHeaderRowsFollowTheBlocksOrder() {
        let header: [String: ScoutHeaderValue] = [
            "sources": .items(["a.py", "b.js"]),
            "verdict": .text("V"),
            "card": .text("Scout: x"),
            "follow_ups": .items(["One — first", "Two — second"]),
        ]
        let lines = ScoutReportHeader.rows(header).map { "\($0.label)=\($0.value)" }
        XCTAssertEqual(lines, ["Card=Scout: x", "Verdict=V",
                               "Follow-up=One — first", "Follow-up=Two — second",
                               "Sources=a.py, b.js"])
    }


    // The text search merged into the instant filter — the panel's
    // `ScoutReportsTests` cases, mirrored.

    private func hitRow(_ path: String, title: String = "", at writtenAt: Double,
                        snippet: String = "") -> ScoutReportRow {
        var row = ScoutReportRow()
        row.path = path
        row.title = title
        row.writtenAt = writtenAt
        row.snippet = snippet
        if !snippet.isEmpty {
            row.matchLine = 3
            row.match = "body"
        }
        return row
    }

    func testAHitRowDecodesItsSnippetAndAnEmptyOneStillDecodes() throws {
        let hit = try JSONDecoder().decode(ScoutReportRow.self, from: Data(#"""
        {"path":"/p/r.md","snippet":"the box.js loop","match_line":7,"match":"body"}
        """#.utf8))
        XCTAssertEqual(hit.snippet, "the box.js loop")
        XCTAssertEqual(hit.matchLine, 7)
        XCTAssertEqual(hit.match, "body")
        let empty = try JSONDecoder().decode(ScoutReportRow.self, from: Data("{}".utf8))
        XCTAssertEqual(empty.snippet, "")
        XCTAssertEqual(empty.matchLine, 0)
    }

    func testWantsBodySearchFromThreeCharacters() {
        XCTAssertFalse(ScoutReportSearch.wantsBodySearch("ab"))
        XCTAssertFalse(ScoutReportSearch.wantsBodySearch("  ab  "))
        XCTAssertTrue(ScoutReportSearch.wantsBodySearch("abc"))
    }

    func testMergeListsABodyOnlyHitOnceWithItsSnippet() {
        let rows = [hitRow("/a", title: "Relay", at: 30), hitRow("/b", title: "Widget", at: 20)]
        let hits = [hitRow("/c", title: "Mailbox", at: 25, snippet: "the relay loop")]
        let merged = ScoutReportSearch.merge(query: "relay", rows: rows, hits: hits)
        XCTAssertEqual(merged.map(\.path), ["/a", "/c"])
        XCTAssertEqual(merged[1].snippet, "the relay loop")
    }

    func testMergeKeepsAnIndexRowFoundBothWaysWithTheHitsSnippet() {
        let rows = [hitRow("/a", title: "Relay", at: 30)]
        let hits = [hitRow("/a", title: "Relay", at: 30, snippet: "relay in the body")]
        let merged = ScoutReportSearch.merge(query: "relay", rows: rows, hits: hits)
        XCTAssertEqual(merged.map(\.path), ["/a"])
        XCTAssertEqual(merged[0].snippet, "relay in the body")
    }

    func testMergeIsNewestFirst() {
        let rows = [hitRow("/new", title: "box", at: 50), hitRow("/old", title: "box", at: 10)]
        let hits = [hitRow("/mid", at: 30, snippet: "box"), hitRow("/tie", at: 50, snippet: "box")]
        let merged = ScoutReportSearch.merge(query: "box", rows: rows, hits: hits)
        XCTAssertEqual(merged.map(\.path), ["/new", "/tie", "/mid", "/old"])
    }

    func testAnEmptyQueryYieldsTheIndexRowsAlone() {
        let rows = [hitRow("/a", title: "Relay", at: 30), hitRow("/b", title: "Widget", at: 20)]
        let hits = [hitRow("/c", at: 25, snippet: "x")]
        XCTAssertEqual(ScoutReportSearch.merge(query: "", rows: rows, hits: hits), rows)
    }

    func testNoMatchLineNamesTheTextOnceItWasSearched() {
        XCTAssertTrue(ScoutReportSearch.noMatchLine(query: "zzqx", searchedText: true)
                          .hasSuffix("any report's text."))
    }



    // MARK: pages-usability (R2, R3, R4, R5, R6) — shared rules

    private func usabilityRow(_ path: String, at: Double, rec: String = "",
                              confidence: String = "", checked: Bool? = nil) -> ScoutReportRow {
        var r = ScoutReportRow()
        r.path = path
        r.writtenAt = at
        r.recommendation = rec
        r.confidence = confidence
        r.checked = checked
        return r
    }





    func testFollowUpNeedsTwoPressesOnTheSameLine() {
        var step = ScoutFollowUp.press(armed: nil, line: "A")
        XCTAssertEqual(step.armed, "A"); XCTAssertFalse(step.confirmed)
        step = ScoutFollowUp.press(armed: "A", line: "B")
        XCTAssertEqual(step.armed, "B"); XCTAssertFalse(step.confirmed)
        step = ScoutFollowUp.press(armed: "B", line: "B")
        XCTAssertNil(step.armed); XCTAssertTrue(step.confirmed)
    }

}
