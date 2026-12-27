import XCTest
@testable import BobPanel

/// The Dock icon's menu, and the one limit the menu bar's ring shows, on the
/// readings the Python rule is held to.
@MainActor
final class DockMenuTests: XCTestCase {
    private func titles(_ rows: [DockMenuRules.Row?]) -> [String] {
        rows.map { $0?.title ?? "—" }
    }

    func testNothingIsClaimedBeforeTheFirstPicture() {
        XCTAssertEqual(titles(DockMenuRules.rows(in: Snapshot(), now: 1_000)),
                       ["Show Dark Army", "Next Waiting"])
    }

    func testAQuietPictureSaysSo() {
        var quiet = Snapshot()
        quiet.generatedAt = 1_000
        let rows = DockMenuRules.rows(in: quiet, now: 1_000)
        XCTAssertEqual(titles(rows),
                       ["Nothing needs you", "—", "Show Dark Army", "Next Waiting"])
        XCTAssertEqual(rows.last??.enabled, false)
    }

    func testWhatWaitsIsListedInTheWindowsOrder() throws {
        let picture = try AskFixtures.snapshot()
        let needs = NeedsYou.waiting(in: picture, now: 1_000)
        XCTAssertFalse(needs.items.isEmpty)
        let rows = DockMenuRules.rows(in: picture, now: 1_000)
        let asks = AskModel.asks(needs.items, in: picture)
        XCTAssertTrue(rows[0]?.title.hasPrefix("Needs you · ") ?? false)
        XCTAssertNil(rows[0]?.pick, "the heading is words, not a press")
        let listed = rows.compactMap { row -> String? in
            if case .need(let id) = row?.pick { return id }
            return nil
        }
        XCTAssertEqual(listed, asks.prefix(DockMenuRules.limit).map(\.itemID))
        XCTAssertEqual(titles(rows).suffix(4),
                       ["Show all", "—", "Show Dark Army", "Next Waiting"])
    }

    func testARowSaysWhoWhatAndHowLong() throws {
        var ask = AskModel.asks([AskFixtures.question], in: try AskFixtures.snapshot())[0]
        ask.who = "Cipher"
        ask.question = "Which forecast\nsource?"
        ask.since = 1_000
        XCTAssertEqual(DockMenuRules.title(ask, now: 1_240),
                       "Cipher: Which forecast source? · 4 min")
        ask.since = 0
        ask.question = String(repeating: "long ", count: 40)
        XCTAssertEqual(DockMenuRules.title(ask, now: 1_240).count, DockMenuRules.titleCap)
    }

    func testAPressPicksItsOwnRow() {
        var picked: [DockMenuRules.Pick] = []
        let dock = DockMenu { picked.append($0) }
        let menu = dock.menu([.init(title: "Needs you · 2"),
                              .init(title: "a", pick: .need("a")),
                              .init(title: "b", pick: .need("b")), nil,
                              .init(title: "Show Dark Army", pick: .window)])
        XCTAssertFalse(menu.items[0].isEnabled)
        dock.press(menu.items[2])
        dock.press(menu.items[4])
        XCTAssertEqual(picked, [.need("b"), .window])
    }

    // MARK: - the one limit

    private struct Shared: Decodable {
        struct Want: Decodable { let brand: String; let kind: String; let figure: Int?; let elapsed: Int? }
        struct Grok: Decodable {
            let percent: Double?
            let resets_at: Double?
            let stale: Bool?
        }
        struct Case: Decodable {
            let name: String
            let claude: [UsageBar]
            let codex: [UsageBar]
            let grok: Grok
            let want: Want?
        }
        let now: Double
        let cases: [Case]
    }

    func testTheTopBarsLastRingIsTheMenuBarsRing() throws {
        let file = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .appendingPathComponent("../../../host/tests/fixtures/strip_reading_cases.json")
        let shared = try JSONDecoder().decode(Shared.self, from: Data(contentsOf: file))
        XCTAssertFalse(shared.cases.isEmpty)
        for one in shared.cases {
            var bars = one.claude
            bars += one.codex.map { bar in
                var bar = bar
                bar.provider = "codex"
                return bar
            }
            if let percent = one.grok.percent {
                var grok = UsageBar.grok(percent: percent, resetsAt: one.grok.resets_at)
                grok.stale = one.grok.stale ?? false
                bars.append(grok)
            }
            let rings = UsageDialRules.windowRings(UsageDialRules.dials(bars))
            let first = UsageDialRules.busiest(rings, room: 1).shown.first
            XCTAssertEqual(first?.bar.kind, one.want?.kind, one.name)
            guard let bar = first?.bar, let want = one.want else { continue }
            XCTAssertEqual(first?.dial.provider, want.brand, one.name)
            XCTAssertEqual(UsageDialRules.live(bar).map { Int($0) }, want.figure, one.name)
            let gone = UsageDialRules.elapsed(bar, now: Date(timeIntervalSince1970: shared.now))
            XCTAssertEqual(gone.map { Int($0 * 12) }, want.elapsed, one.name)
        }
    }
}
