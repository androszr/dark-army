import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// History's insights on the Mac: the shared models decode tolerantly, the
/// chart's geometry breaks at a day with no value, and the page's insights
/// block lays out and names its headline and its button
/// (`host/tests/test_insights_pin.py` pins the shared file against the phone's).
final class InsightsTests: XCTestCase {

    // MARK: decoding

    private func decode(_ json: String) -> Insights.Report {
        (try? JSONDecoder().decode(Insights.Report.self, from: Data(json.utf8)))
            ?? Insights.Report()
    }

    func testAnEmptyObjectDecodesAsAnEmptyUnavailableReport() throws {
        let report = try JSONDecoder().decode(Insights.Report.self, from: Data("{}".utf8))
        XCTAssertFalse(report.available)
        XCTAssertTrue(report.figures.isEmpty)
        XCTAssertTrue(report.findings.isEmpty)
        XCTAssertTrue(report.chart.days.isEmpty)
        XCTAssertEqual(report.range, "30d")
    }

    func testAPayloadMissingChartAndFindingsNeverThrows() throws {
        let report = try JSONDecoder().decode(Insights.Report.self, from: Data("""
            {"available": true, "headline": "Agents finish a card in 16 min.",
             "figures": [{"key": "work", "value_text": "16 min"}]}
            """.utf8))
        XCTAssertTrue(report.available)
        XCTAssertEqual(report.figures.first?.valueText, "16 min")
        XCTAssertEqual(report.figures.first?.tone, "green")
        XCTAssertTrue(report.chart.days.isEmpty)
        XCTAssertTrue(report.findings.isEmpty)
    }

    func testARaggedFindingAndTheSealedAnswerWithoutCards() {
        let report = decode("""
            {"available": true, "findings": [{"kind": "unmerged", "verb": "open_board"}, {}],
             "chart": {"end_labels": {"review_text": "10.4 h"},
                       "days": [{"day": "2026-12-01", "review_hours": 1.5}, {"finished": 4}]}}
            """)
        XCTAssertEqual(report.findings.count, 2)
        XCTAssertEqual(report.findings[0].verb, "open_board")
        XCTAssertTrue(report.findings[0].cards.isEmpty)
        XCTAssertEqual(report.chart.reviewText, "10.4 h")
        XCTAssertEqual(report.chart.days[0].reviewHours, 1.5)
        XCTAssertNil(report.chart.days[0].workHours)
        XCTAssertEqual(report.chart.days[1].finished, 4)
    }

    // MARK: geometry

    func testTheLineBreaksAtADayWithNoValue() {
        let runs = Insights.Layout.points(days: [1, 2, nil, 3], width: 300, height: 100,
                                          maxHours: 4)
        XCTAssertEqual(runs.count, 2)
        XCTAssertEqual(runs[0].count, 2)
        XCTAssertEqual(runs[1].count, 1)
        XCTAssertEqual(runs[0][0].x, 0)
        XCTAssertEqual(runs[1][0].x, 300)
        XCTAssertEqual(runs[0][1].y, 50, accuracy: 1e-9)
        XCTAssertTrue(Insights.Layout.points(days: [nil, nil], width: 10, height: 10,
                                             maxHours: 1).isEmpty)
    }

    func testAValueAboveTheScaleStopsAtTheTop() {
        let runs = Insights.Layout.points(days: [99], width: 10, height: 100, maxHours: 4)
        XCTAssertEqual(runs[0][0].y, 0)
    }

    func testASegmentWritesItsTimeOnlyFromTwelvePercent() {
        XCTAssertFalse(Insights.Layout.segmentShowsText(share: 0.11))
        XCTAssertTrue(Insights.Layout.segmentShowsText(share: 0.12))
    }

    func testLabelsThinOutAsTheChartNarrows() {
        XCTAssertEqual(Insights.Layout.xLabelStride(width: 1200, count: 30), 2)
        XCTAssertGreaterThan(Insights.Layout.xLabelStride(width: 300, count: 30),
                             Insights.Layout.xLabelStride(width: 1200, count: 30))
        XCTAssertEqual(Insights.Layout.xLabelStride(width: 0, count: 30), 1)
        XCTAssertEqual(Insights.Layout.barHeight(value: 5, max: 10, height: 60), 30)
        XCTAssertEqual(Insights.Layout.barHeight(value: 5, max: 0, height: 60), 0)
    }

    func testARangeOutsideTheSwitchReadsAsThirtyDays() {
        XCTAssertEqual(Insights.normalizedRange("today"), "30d")
        XCTAssertEqual(Insights.normalizedRange("all"), "30d")
        XCTAssertEqual(Insights.normalizedRange("7d"), "7d")
        XCTAssertEqual(Insights.ranges, ["7d", "30d", "90d"])
    }

    // MARK: the page's insights block

    private func fixture() -> Insights.Report {
        decode("""
        {"available": true, "range": "30d", "range_days": 30, "scope": "All projects",
         "headline": "Agents finish a card in 16 min. Then it waits 10.4 h for you.",
         "headline_kind": "wait",
         "sub": "All projects · last 30 days · 317 cards finished their run",
         "figures": [
           {"key": "work", "tone": "green", "label": "Agent work per card",
            "value_text": "16 min", "detail": "Median run.", "change_text": "Was 19 min the previous 30 days.",
            "spoken": "Agent work per card: 16 min."},
           {"key": "review", "tone": "amber", "label": "Waiting for your review",
            "value_text": "10.4 h", "spoken": "Waiting for your review: 10.4 h."},
           {"key": "second_runs", "tone": "red", "label": "Needed a second run",
            "value_text": "8%", "spoken": "Needed a second run: 8%."}],
         "chart": {"caption": "Hours per finished card, daily median", "source": "Source: x",
           "max_hours": 20, "ticks": [0, 10, 20],
           "end_labels": {"review_text": "10.4 h", "work_text": "23 min"},
           "days": [{"day": "2026-12-18", "label": "Dec 18", "finished": 4,
                     "review_hours": 12, "work_hours": 0.3},
                    {"day": "2026-12-19", "label": "Dec 19", "finished": 1},
                    {"day": "2026-12-20", "label": "Dec 20", "finished": 5,
                     "review_hours": 10.4, "work_hours": 0.4}],
           "markers": [{"day": "2026-12-19", "label": "0.7.0"}],
           "spans": [{"from_day": "2026-12-18", "to_day": "2026-12-18", "label": "3 second runs",
                      "kind": "second_runs"}]},
         "findings": [
           {"kind": "unmerged", "tone": "amber", "title": "6 finished cards are not merged",
            "detail": "Merging promptly is the biggest lever.", "count": 6,
            "verb": "review_merge_all", "verb_label": "Review & merge all",
            "cards": [{"card_id": "c1", "title": "A card", "on_board": true}]}],
         "breakdown": {"lead": "23.7 h from Start to merged. The agent is busy for 2% of it.",
           "efficiency_pct": 2,
           "segments": [{"key": "queue", "label": "Queued", "minutes": 25, "text": "25 min"},
                        {"key": "execution", "label": "Agent working", "minutes": 27, "text": "27 min"},
                        {"key": "review", "label": "Waiting for your review", "minutes": 1015, "text": "16.9 h"}]},
         "tokens": {"lead": "Dec 13 was the expensive day.",
           "days": [{"day": "2026-12-13", "label": "Dec 13", "tokens_k": 379, "text": "379k"}]},
         "footnote": "Review time counts nights and weekends.", "tokens_kept_since": "2026-12-07"}
        """)
    }

    private func host(width: CGFloat) -> NSHostingView<InsightsBlock> {
        let host = NSHostingView(rootView: InsightsBlock(
            report: fixture(), wide: width >= HistoryDeskLayout.twoFrom, findingOpen: "",
            onFinding: { _ in }, onOpenCard: { _ in }))
        host.frame = NSRect(x: 0, y: 0, width: width, height: 10)
        host.layoutSubtreeIfNeeded()
        return host
    }

    func testTheInsightsBlockLaysOutWithARealHeightAtBothWidths() {
        for width in [520, 1100] as [CGFloat] {
            let height = host(width: width).fittingSize.height
            XCTAssertGreaterThan(height, 600, "width \(width)")
        }
    }

    /// The accessibility tree holds the headline and the Review & merge all
    /// button, which is what "the page shows a sentence and a button" means to
    /// VoiceOver and to the person.
    @MainActor
    func testTheAccessibilityTreeHoldsTheHeadlineAndTheMergeButton() {
        let host = host(width: 1100)
        let window = NSWindow(contentRect: host.frame, styleMask: [.borderless],
                              backing: .buffered, defer: false)
        window.contentView = host
        host.layoutSubtreeIfNeeded()
        // SwiftUI builds its accessibility nodes only while an assistive
        // client is attached; ask for them, then take the request back.
        let enhanced = NSAccessibility.Attribute(rawValue: "AXEnhancedUserInterface")
        NSApp.accessibilitySetValue(true, forAttribute: enhanced)
        defer { NSApp.accessibilitySetValue(false, forAttribute: enhanced) }
        func read() -> String {
            var queue: [AnyObject] = [host]
            var labels: [String] = []
            var seen = 0
            while !queue.isEmpty, seen < 5000 {
                let element = queue.removeFirst()
                seen += 1
                for name in ["accessibilityLabel", "accessibilityTitle", "accessibilityValue"] {
                    let selector = NSSelectorFromString(name)
                    if element.responds(to: selector),
                       let answer = element.perform(selector)?.takeUnretainedValue() {
                        if let text = answer as? NSAttributedString { labels.append(text.string) }
                        else if let text = answer as? String { labels.append(text) }
                    }
                }
                let kids = element.accessibilityChildren?() ?? nil ?? []
                queue += kids.map { $0 as AnyObject }
            }
            return labels.joined(separator: "\n")
        }
        // Looked at until it is built: a busy machine takes more than one turn.
        var joined = ""
        PumpWait.until(step: 0.1) {
            joined = read()
            return joined.contains("Agents finish a card in 16 min")
                && joined.contains("Review & merge all")
        }
        XCTAssertTrue(joined.contains("Agents finish a card in 16 min"), joined)
        XCTAssertTrue(joined.contains("Review & merge all"), joined)
        XCTAssertTrue(joined.contains("Agent work per card: 16 min."), joined)
    }
}
