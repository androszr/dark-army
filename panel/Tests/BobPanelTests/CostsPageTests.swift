import XCTest
import SwiftUI
@testable import BobPanel

/// The Costs page: the daemon's answer decoded, the words over it, the way
/// down from a role to a helper, and the two Dashboard presses that open it.
@MainActor
final class CostsPageTests: XCTestCase {
    static let wire = """
    {"available": true, "range": "today", "as_of": 1798657440, "counting": false,
     "total_usd": 1015.21, "turns": 1754, "unpriced_turns": 2, "codex_turns": 0,
     "roles": [
      {"key": "checks", "name": "Card checks", "usd": 214.1, "turns": 400, "items": [
        {"kind": "card", "card_id": "c1", "title": "Show where the money went",
         "usd": 214.1, "turns": 400,
         "steps": [{"key": "verify", "name": "Verify", "usd": 214.1}],
         "helpers": [{"name": "bc-verifier", "count": 3, "usd": 214.1,
                      "dearest_usd": 120.0}]}]},
      {"key": "no_card", "name": "No card", "usd": 1.0, "turns": 4,
       "count": 41, "cards_only": false, "helpers": 0, "items": [
        {"kind": "terminal", "key": "k1", "card_id": "", "title": "A question",
         "usd": 0.6, "turns": 3, "steps": [],
         "helpers": [{"name": "", "count": 1, "usd": 0.6, "dearest_usd": 0.6}]},
        {"kind": "terminal", "key": "k2", "card_id": "", "title": "A question",
         "usd": 0.4, "turns": 1, "steps": [],
         "helpers": [{"name": "", "count": 1, "usd": 0.4, "dearest_usd": 0.4}]}]}
    ]}
    """

    private func report(_ text: String = wire) throws -> CostReport {
        try JSONDecoder().decode(CostReport.self, from: Data(text.utf8))
    }

    func testTheAnswerAndAnOlderDaemonsDecode() throws {
        let report = try report()
        XCTAssertEqual(report.roles.map(\.key), ["checks", "no_card"])
        XCTAssertEqual(report.roles[0].items[0].helpers[0].dearestUsd, 120)
        XCTAssertEqual(report.totalUsd, 1015.21)
        let old = try self.report("{}")
        XCTAssertFalse(old.available)
        XCTAssertNil(old.totalUsd)
        XCTAssertEqual(old.roles, [])
        let ragged = try self.report(#"{"available": true, "roles": [{"key": "new"}]}"#)
        XCTAssertEqual(CostRules.roleName(ragged.roles[0]), "new")
    }

    func testTheWordsPercentagesAndSpokenRows() throws {
        let report = try report()
        let total = report.totalUsd
        XCTAssertEqual(CostRules.total(report), "$1,015.21")
        XCTAssertEqual(CostRules.dayMoney(1015.21), "$1,015")
        XCTAssertEqual(CostRules.line(report.roles[0], total: total), "21% · 3 helpers")
        XCTAssertEqual(CostRules.line(report.roles[1], total: total),
                       "under 1% · 41 terminals")
        XCTAssertEqual(CostRules.helperName(report.roles[1].items[0].helpers[0]),
                       "The agent itself")
        XCTAssertEqual(
            CostRules.spoken("Card checks", usd: 214.1, total: total,
                             opens: CostRules.opens(report.roles[0])),
            "Card checks, 214 dollars 10 cents, 21 percent. Opens its cards.")
        XCTAssertEqual(CostRules.timeLine(report, zone: TimeZone(identifier: "UTC")!),
                       "Counted at 19:04")
        XCTAssertEqual(CostRules.notes(report),
                       [CostRules.listPrices,
                        "2 replies had no known price and are not in the total."])
    }

    func testThePageGoesDownToAHelperAndBack() throws {
        let report = try report()
        let client = DaemonClient()
        client.snapshot = try AskFixtures.snapshot()
        let state = CostsState(report: report) { _ in .report(report) }
        let size = NSSize(width: WindowLayout.minWidth - WindowLayout.sidebar, height: 900)
        let window = DemoWindow(size: size) { CostsPage(client: client, state: state) }
        defer { window.window.close() }
        let first = said(in: window, until: "Card checks, 214 dollars", CostRules.limitsTitle)
        XCTAssertTrue(first.contains { $0.contains("Card checks, 214 dollars") }, "\(first)")
        XCTAssertTrue(first.contains { $0.contains(CostRules.limitsTitle) }, "\(first)")
        XCTAssertFalse(first.contains {
            $0.contains("$") && $0.lowercased().contains("limit")
        })
        state.open(report.roles[0])
        state.open(report.roles[0].items[0])
        XCTAssertTrue(said(in: window, until: "bc-verifier, 214 dollars")
            .contains { $0.contains("bc-verifier, 214 dollars") })
        state.back(toRoles: false)
        XCTAssertTrue(said(in: window, until: "Show where the money went, 214 dollars")
            .contains { $0.contains("Show where the money went, 214 dollars") })
        XCTAssertEqual(state.role?.key, "checks")
        XCTAssertNil(state.item)
        state.back(toRoles: true)
        XCTAssertNil(state.role)
        // Two terminals of one name open their own figures.
        let twins = report.roles[1].items
        XCTAssertNotEqual(twins[0].id, twins[1].id)
        state.open(report.roles[1])
        state.open(twins[1])
        XCTAssertEqual(state.item?.usd, 0.4)
    }

    func testBothDashboardPressesOpenThePlace() throws {
        let source = try String(contentsOf: URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent()
            .appendingPathComponent("Sources/BobPanel/DashboardView.swift"), encoding: .utf8)
        XCTAssertEqual(source.components(separatedBy: "onCosts()").count - 1, 2)
        XCTAssertEqual(RailLayout.pane(for: WindowSpot(.costs)), .costs)
        XCTAssertNil(WindowPlace.costs.number)
        XCTAssertFalse(WindowPlace.sidebarTop.contains(.costs))
    }

    /// Every label the hosted page says, read again until all of `wanted` are
    /// among them, five seconds at most. The caller's assertion follows.
    private func said(in window: DemoWindow, until wanted: String...) -> [String] {
        let enhanced = NSAccessibility.Attribute(rawValue: "AXEnhancedUserInterface")
        NSApp.accessibilitySetValue(true, forAttribute: enhanced)
        addTeardownBlock { @MainActor in
            NSApp.accessibilitySetValue(false, forAttribute: enhanced)
        }
        let deadline = Date().addingTimeInterval(5)
        var found: [String] = []
        repeat {
            PumpWait.turn(0.03)
            found = labels(in: window)
        } while Date() < deadline
            && !wanted.allSatisfy { want in found.contains { $0.contains(want) } }
        return found
    }

    private func labels(in window: DemoWindow) -> [String] {
        var queue: [AnyObject] = [window.host]
        var found: [String] = []
        var seen = 0
        while !queue.isEmpty, seen < 20_000 {
            let element = queue.removeFirst()
            seen += 1
            // Plain text says itself as a value.
            let value = NSSelectorFromString("accessibilityValue")
            let object = element as? NSObject
            let spoken = object?.responds(to: value) == true
                ? object?.perform(value)?.takeUnretainedValue() as? String : nil
            let words = [element.accessibilityLabel?() ?? nil,
                         element.accessibilityTitle?() ?? nil, spoken]
                .compactMap { $0 }.joined(separator: " ")
            if !words.isEmpty { found.append(words) }
            queue += (element.accessibilityChildren?() ?? nil ?? []).map { $0 as AnyObject }
        }
        return found
    }
}
