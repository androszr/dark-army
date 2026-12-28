import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// Made-up History and Scouting pages for the frame and picture tests. The
/// client is never started and nothing is read.
@MainActor
enum HistoryScoutingFixtures {
    static func insights(findings: Int = 3, long: Bool = false) throws -> Insights.Report {
        let tail = long ? String(repeating: " and one more long word", count: 8) : ""
        let all: [[String: Any]] = [
            ["kind": "unmerged", "tone": "amber", "title": "2 cards are finished and wait for a merge" + tail,
             "detail": "Both passed their checks.", "count": 2, "verb": "review_merge_all",
             "verb_label": "Review & merge all",
             "cards": [["card_id": "c1", "title": "Failed links get a Retry button" + tail, "on_board": true],
                       ["card_id": "c2", "title": "A wider map on the start page", "on_board": true]]],
            ["kind": "backlog", "tone": "amber", "title": "Prep holds 9 old ideas",
             "detail": "Nobody opened them for two weeks.", "count": 9, "verb": "mission_control",
             "verb_label": "Tidy Prep with Lead Agents"],
            ["kind": "second_runs", "tone": "red", "title": "4 cards needed a second run",
             "detail": "Most of them on one day.", "count": 4, "verb": "show_cards",
             "verb_label": "Show the 4 cards",
             "cards": (0..<4).map { ["card_id": "r\($0)", "title": "Second run \($0)", "on_board": false] }],
        ]
        let finished = [3, 1, 0, 2, 4, 5, 2]
        var days: [[String: Any]] = []
        for index in 0..<30 {
            let day: String = String(format: "2026-12-%02d", index + 1)
            let review: Double = 4 + Double(index % 5)
            let work: Double = 0.4 + Double(index % 3) / 4
            var row: [String: Any] = ["day": day, "label": "Dec \(index + 1)"]
            row["finished"] = finished[index % 7]
            row["review_hours"] = review
            row["work_hours"] = work
            days.append(row)
        }
        return try LibraryFixtures.decode([
            "available": true, "range": "30d", "range_days": 30, "generated_at": 1,
            "headline": "Cards finish a third faster than last month" + tail,
            "headline_kind": "wait",
            "sub": "41 minutes on average, down from 62.",
            "figures": [
                ["key": "work", "tone": "green", "label": "Agent work per card",
                 "value_text": "41 min", "detail": "Middle run.",
                 "change_text": "Was 62 min the 30 days before.", "spoken": "Agent work per card, 41 min"],
                ["key": "review", "tone": "amber", "label": "Waiting for your review",
                 "value_text": "6.2 h", "detail": "Middle wait.", "spoken": "Waiting for your review, 6.2 h"],
                ["key": "second_runs", "tone": "red", "label": "Needed a second run",
                 "value_text": "8%", "spoken": "Needed a second run, 8 percent"]],
            "chart": ["caption": "Hours per finished card, the middle of each day",
                      "source": "Counted from finished cards on this Mac.",
                      "max_hours": 10, "ticks": [0, 5, 10],
                      "end_labels": ["review_text": "6.2 h", "work_text": "41 min"], "days": days,
                      "markers": [["day": "2026-12-12", "label": "1.4.0"]],
                      "spans": [["from_day": "2026-12-18", "to_day": "2026-12-20",
                                 "label": "4 second runs", "kind": "second_runs"]]],
            "findings": Array(all.prefix(findings)),
            "breakdown": ["lead": "6.9 h from Start to merged.", "efficiency_pct": 10,
                          "segments": [["key": "queue", "label": "Queued", "minutes": 8, "text": "8 min"],
                                       ["key": "execution", "label": "Agent working", "minutes": 41, "text": "41 min"],
                                       ["key": "review", "label": "Waiting for your review", "minutes": 90, "text": "90 min"]]],
            "tokens": ["lead": "The last week, by day.",
                       "days": (10..<17).map { ["day": "2026-12-\($0)", "label": "Dec \($0)",
                                                "tokens_k": Double(80 + $0 * 9), "text": "\(80 + $0 * 9)k"] }]])
    }

    static func client(findings: Int = 3, long: Bool = false) throws -> DaemonClient {
        let client = DaemonClient()
        client.snapshot.board = try LibraryFixtures.decode([
            "available": true,
            "projects": [["name": "magpie", "root": "/w/magpie"],
                         ["name": "pocket-weather", "root": "/w/pocket-weather"],
                         ["name": "trailhead-api", "root": "/w/trailhead-api"]]])
        let report: HistoryReport = try LibraryFixtures.decode(["available": true, "range": "30d"])
        client.historyStamp = 1
        client.historyLoad = .loaded(report)
        client.historyLoadedAt = Date()
        client.insightsLoad = .loaded(try insights(findings: findings, long: long))
        client.insightsLoadedAt = Date()
        return client
    }

    static func history(_ client: DaemonClient) -> HistoryView {
        HistoryView(client: client, feed: client.historyFeed, page: HistoryPageState(),
                    link: .live, reads: false)
    }

    static func scouting(_ page: ScoutingPageState) -> ScoutingPane {
        ScoutingPane(client: DaemonClient(), page: page, loadKey: "", reads: false)
    }
}

/// The two pages in a window far off every screen, read as VoiceOver reads it.
@MainActor
final class HistoryScoutingFrameTests: XCTestCase {
    private typealias F = HistoryScoutingFixtures

    override func setUp() async throws { _ = NSApplication.shared }
    override func tearDown() async throws { DemoWindow.stopAccessibility() }

    private func draw<V: View>(_ view: V, width: CGFloat, height: CGFloat,
                               says: String = "") -> DemoWindow {
        DemoWindow.startAccessibility()
        let window = DemoWindow(size: NSSize(width: width, height: height)) { view }
        window.rest { says.isEmpty || window.says(says) }
        return window
    }

    /// How far below the window's top the named element's edges are.
    private func span(_ words: String, in window: DemoWindow) throws -> (top: CGFloat, bottom: CGFloat) {
        let found = window.first { element in
            let texts = ["accessibilityLabel", "accessibilityTitle", "accessibilityValue"].compactMap { name -> String? in
                let selector = NSSelectorFromString(name)
                guard element.responds(to: selector),
                      let answer = element.perform(selector)?.takeUnretainedValue() else { return nil }
                return (answer as? NSAttributedString)?.string ?? answer as? String
            }
            guard texts.contains(where: { $0.contains(words) }),
                  let frame: NSRect = element.accessibilityFrame?() else { return false }
            return frame.width > 0
        }
        if let frame: NSRect = found?.accessibilityFrame?() {
            let top = window.window.frame.maxY
            return (top - frame.maxY, top - frame.minY)
        }
        let none: (CGFloat, CGFloat)? = nil
        return try XCTUnwrap(none, "the page did not name \(words): \(window.words())")
    }

    private func staysInside(_ window: DemoWindow, _ note: String) {
        let page = window.window.frame
        var measured = 0
        for element in window.elements() {
            guard let frame: NSRect = element.accessibilityFrame?(), frame.width > 0 else { continue }
            measured += 1
            XCTAssertGreaterThanOrEqual(frame.minX, page.minX - 1, note)
            XCTAssertLessThanOrEqual(frame.maxX, page.maxX + 1, note)
        }
        XCTAssertGreaterThan(measured, 5, note)
    }

    /// Every finding ends above the fold and above the first chart.
    func testWhatToDoNextIsOnScreenWithoutScrolling() throws {
        let window = draw(F.history(try F.client()), width: 1_180, height: 844)
        defer { window.close() }
        let last = try span("4 cards needed a second run", in: window)
        XCTAssertLessThan(last.bottom, 844)
        let chart = try span("Bar chart of cards finished per day", in: window)
        XCTAssertLessThan(last.bottom, chart.top, "the charts come after")
    }

    func testWhatToDoNextStartsAboveTheFoldOfTheSmallestWindow() throws {
        let window = draw(F.history(try F.client()), width: 724, height: 544)
        defer { window.close() }
        XCTAssertLessThan(try span("What to do next", in: window).top, 544)
    }

    func testHistoryStaysInsideItsPageWithLongWordsAndWithNothing() throws {
        for (findings, long) in [(3, true), (0, false)] {
            for width in [CGFloat(724), 510] {
                let window = draw(F.history(try F.client(findings: findings, long: long)),
                                  width: width, height: 544)
                staysInside(window, "\(findings) at \(width)")
                if findings == 0 {
                    XCTAssertFalse(window.words().contains("What to do next"), "no empty box")
                }
                window.close()
            }
        }
    }

    private func ticked(_ width: CGFloat) throws -> (DemoWindow, ScoutingPageState) {
        DemoWindow.startAccessibility()
        let page = ScoutingPageState(presses: LibraryFixtures.presses())
        page.take(try ScoutingPageTests.list(Array(0..<40)))
        let window = DemoWindow(size: NSSize(width: width, height: 700)) { F.scouting(page) }
        window.comes { true }
        page.openSources = ["2026-12-20-scouting-maps"]
        page.toggle("f/39")
        window.rest { window.says("1 idea ticked") && window.says("Idea number 0") }
        return (window, page)
    }

    /// Ticking the last of forty ideas shows its button without a scroll.
    func testTheBarStandsOnScreenHoweverFarDownTheTickIs() throws {
        for width in [CGFloat(1_180), 380] {
            let (window, _) = try ticked(width)
            let bar = try span("Create 1 plan", in: window)
            XCTAssertGreaterThan(bar.top, 350, "\(width)")
            XCTAssertLessThan(bar.bottom, 700, "\(width)")
            staysInside(window, "\(width)")
            window.close()
        }
    }

    /// The room under the last row is at least as tall as the bar.
    func testTheBarCoversNoRow() throws {
        let (window, _) = try ticked(380)
        defer { window.close() }
        let bar = try span("1 idea ticked", in: window)
        XCTAssertLessThan(700 - bar.top + 8, ScoutingPane.barRoom)
    }

    func testAnEmptyListAndAFailedOneSayWhatTheyAre() throws {
        let empty = ScoutingPageState(presses: LibraryFixtures.presses())
        empty.take(try ScoutingPageTests.list([]))
        var window = draw(F.scouting(empty), width: 800, height: 600,
                          says: "No pages scouted yet")
        XCTAssertTrue(window.words().contains("No pages scouted yet"), window.words())
        window.close()
        let failed = ScoutingPageState(presses: LibraryFixtures.presses())
        failed.take(nil)
        window = draw(F.scouting(failed), width: 800, height: 600,
                      says: "The scouted pages did not load")
        XCTAssertTrue(window.words().contains("The scouted pages did not load"), window.words())
        window.close()
    }
}
