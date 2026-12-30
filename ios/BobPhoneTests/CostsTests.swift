import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// The Costs pages: the Mac's answer decoded, the words over it, the way in
/// from the Dashboard and Limits, and the three levels on a small screen.
@MainActor
final class CostsTests: XCTestCase {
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

    private var windows: [UIWindow] = []

    override func tearDown() async throws {
        for window in windows {
            window.isHidden = true
            window.rootViewController = nil
        }
        windows = []
        try await super.tearDown()
    }

    private func report() throws -> CostReport {
        try JSONDecoder().decode(CostReport.self, from: Data(Self.wire.utf8))
    }

    private func client() throws -> PhoneClient {
        let raw = """
        {"spend": {"available": true, "today_usd": 1015.21, "today_turns": 1754},
         "board": {"available": true, "costs_supported": true}}
        """
        let client = PhoneClient()
        client.snapshot = try JSONDecoder().decode(Snapshot.self, from: Data(raw.utf8))
        return client
    }

    private func window<V: View>(_ view: V, scheme: UIUserInterfaceStyle = .dark,
                                 size: UIContentSizeCategory = .large) throws -> UIWindow {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(x: 0, y: 0, width: 375, height: 667)
        window.overrideUserInterfaceStyle = scheme
        window.traitOverrides.preferredContentSizeCategory = size
        window.rootViewController = UIHostingController(
            rootView: NavigationStack { view }.environmentObject(PhoneSheetRouter()))
        window.makeKeyAndVisible()
        windows.append(window)
        RunLoop.main.run(until: Date().addingTimeInterval(1.0))
        return window
    }

    private func said(_ window: UIWindow, until wanted: String) -> [String] {
        let before = SpokenScreen.set(true)
        defer { SpokenScreen.set(before ?? false) }
        var out: [String] = []
        SpokenScreen.wait {
            out = []
            BoardStageScreenTests.elements(window) { object in
                if let label = object.accessibilityLabel, !label.isEmpty { out.append(label) }
            }
            return out.contains { $0.contains(wanted) }
        }
        return out
    }

    func testTheAnswerDecodesInTheMacsOrder() throws {
        let report = try report()
        XCTAssertEqual(report.roles.map(\.key), ["checks", "no_card"])
        XCTAssertEqual(report.roles[0].items[0].helpers[0].count, 3)
        // Two terminals of one name are two rows, each opening its own.
        let twins = report.roles[1].items
        XCTAssertEqual(twins.map(\.title), ["A question", "A question"])
        XCTAssertNotEqual(twins[0].id, twins[1].id)
        XCTAssertEqual(twins.first { $0.id == twins[1].id }?.usd, 0.4)
        XCTAssertEqual(CostRules.line(report.roles[1], total: report.totalUsd),
                       "under 1% · 41 terminals")
        let old = try JSONDecoder().decode(CostReport.self, from: Data("{}".utf8))
        XCTAssertFalse(old.available)
        let snapshot = try JSONDecoder().decode(Snapshot.self, from: Data("{}".utf8))
        XCTAssertFalse(snapshot.spend.available)
        XCTAssertFalse(snapshot.board.costsSupported)
    }

    func testTheWords() throws {
        let report = try report()
        XCTAssertEqual(CostRules.total(report), "$1,015.21")
        XCTAssertEqual(CostRules.line(report.roles[0], total: report.totalUsd),
                       "21% · 3 helpers")
        XCTAssertEqual(
            CostRules.spoken("Card checks", usd: 214.1, total: report.totalUsd,
                             opens: CostRules.opens(report.roles[0])),
            "Card checks, 214 dollars 10 cents, 21 percent. Opens its cards.")
    }

    func testTheDashboardRowWithAFigureCountingAndAnOlderMac() throws {
        let figure = DashboardRules.spendRow(SpendSection(available: true, todayUsd: 1015.21))
        XCTAssertEqual(figure?.title, "Spend today, $1,015")
        XCTAssertEqual(figure?.detail, "List prices, not money charged")
        let counting = DashboardRules.spendRow(SpendSection(available: true, counting: true))
        XCTAssertEqual(counting?.title, "Spend today")
        XCTAssertEqual(counting?.detail, "Still counting")
        XCTAssertNil(DashboardRules.spendRow(SpendSection()))
        // An answer that leaves `spend` out keeps the row.
        var fresh = Snapshot()
        XCTAssertTrue(fresh.carry("spend", from: try client().snapshot))
        XCTAssertEqual(DashboardRules.spendRow(fresh.spend)?.title, "Spend today, $1,015")
    }

    func testLimitsSaysTheSameFigure() throws {
        let client = try client()
        let window = try window(UsageView(usage: [], attribution: UsageAttribution(),
                                          client: client) {})
        let words = said(window, until: "Spend today")
        XCTAssertTrue(words.contains { $0.contains("Spend today, $1,015") }, "\(words)")
        // Open card from a page inside the Limits sheet: the sheet goes
        // first, then the card comes up.
        let card = try JSONDecoder().decode(
            BoardCard.self, from: Data(#"{"id":"c1","root":"/p","title":"A"}"#.utf8))
        let router = PhoneRouter.shared
        let sheets = PhoneSheetRouter()
        var closed = false
        router.sheetUp(PhoneRouter.usageSheet) { closed = true }
        defer { router.forgetSheets() }
        CostsItemView.present(card, on: sheets)
        XCTAssertTrue(closed)
        XCTAssertNil(sheets.top)
        router.sheetGone(PhoneRouter.usageSheet)
        XCTAssertNotNil(sheets.top)
    }

    func testTheThreeLevelsFitASmallScreen() throws {
        let report = try report()
        let client = try client()
        let role = report.roles[0]
        let levels: [(String, AnyView)] = [
            ("Card checks, 214 dollars", AnyView(CostsView(client: client, preview: report))),
            ("Show where the money went",
             AnyView(CostsRoleView(client: client, role: role, total: report.totalUsd,
                                   range: "today"))),
            ("bc-verifier, 214 dollars",
             AnyView(CostsItemView(client: client, item: role.items[0], role: role.key,
                                   total: report.totalUsd, range: "today"))),
        ]
        let looks: [(UIUserInterfaceStyle, UIContentSizeCategory)] = [
            (.light, .large), (.dark, .large),
            (.dark, .accessibilityExtraExtraExtraLarge),
        ]
        for (wanted, level) in levels {
            for (scheme, size) in looks {
                let window = try window(level, scheme: scheme, size: size)
                let words = said(window, until: wanted)
                XCTAssertTrue(words.contains { $0.contains(wanted) }, "\(wanted): \(words)")
                var views: [UIView] = [window]
                while let view = views.popLast() {
                    views += view.subviews
                    if let scroll = view as? UIScrollView, scroll.contentSize.height > 100 {
                        XCTAssertLessThanOrEqual(scroll.contentSize.width,
                                                 window.bounds.width + 0.5, wanted)
                    }
                }
                window.isHidden = true
            }
        }
    }
}
