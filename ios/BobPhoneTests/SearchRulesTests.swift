import XCTest
@testable import BobPhone

/// One search finds cards, agents, plans and reports.
final class SearchRulesTests: XCTestCase {
    private let now = 1_800_000_000.0

    private func card(_ id: String, _ title: String, summary: String = "",
                      source: String = "owner", needsYou: Bool = false,
                      age: Double = 0) -> SearchRules.Card {
        SearchRules.Card(id: id, title: title, summary: summary, project: "trailhead",
                         source: source, column: "backlog", createdAt: now - age,
                         needsYou: needsYou)
    }

    private func agent(_ id: String, _ title: String, line: String = "", waiting: Bool = false,
                       working: Bool = false, age: Double = 0,
                       cardId: String = "") -> SearchRules.Agent {
        SearchRules.Agent(id: id, title: title, line: line, fields: [title, line],
                          waiting: waiting, working: working, startedAt: now - age,
                          cardId: cardId)
    }

    private func plan(_ title: String, card: String = "", age: Double = 0) throws -> PlanRow {
        try JSONDecoder().decode(PlanRow.self, from: JSONSerialization.data(withJSONObject: [
            "path": "/p/\(title)", "title": title, "card_id": card, "written_at": now - age]))
    }

    private func report(_ title: String, card: String = "",
                        age: Double = 0) throws -> ScoutReportRow {
        try JSONDecoder().decode(ScoutReportRow.self, from: JSONSerialization.data(withJSONObject: [
            "path": "/r/\(title)", "title": title, "card_id": card, "written_at": now - age]))
    }

    private func run(_ query: String, _ chip: SearchRules.Chip = .everything,
                     cards: [SearchRules.Card] = [], agents: [SearchRules.Agent] = [],
                     plans: [PlanRow] = [], reports: [ScoutReportRow] = [],
                     hits: ScoutReportIndex = ScoutReportIndex()) -> SearchRules.Results {
        SearchRules.search(query: query, chip: chip, cards: cards, agents: agents,
                           plans: plans, reports: reports, hits: hits, now: now)
    }

    func testOneWordFindsACardAnAgentAPlanAndAReport() throws {
        let found = try run("trail", cards: [card("c1", "Faster trail search")],
                            agents: [agent("s1", "Vex", line: "Checking the trail search")],
                            plans: [plan("Trail map plan")],
                            reports: [report("How to store the trails")])
        XCTAssertEqual(found.cards.map(\.id), ["c1"])
        XCTAssertEqual(found.agents.map(\.id), ["s1"])
        XCTAssertEqual(Set(found.docs.map(\.kind)), [.plan, .report])
        XCTAssertFalse(found.isEmpty)
    }

    func testAQueuedCardIsUnderQueueWhereTheMacDrawsIt() {
        XCTAssertEqual(SearchRules.column(stored: "backlog", queued: true, queueColumn: true), "queue")
        XCTAssertEqual(SearchRules.column(stored: "backlog", queued: true, queueColumn: false), "backlog")
        XCTAssertEqual(SearchRules.column(stored: "done", queued: true, queueColumn: true), "done")
        XCTAssertEqual(SearchRules.column(stored: "prep", queued: false, queueColumn: true), "prep")
        XCTAssertEqual(["prep", "ready", "queue", "in_progress"].map(SearchRules.columnWord),
                       ["Prep", "Backlog", "Queue", "In progress"])
    }

    func testBeforeTypingThereIsNothing() {
        XCTAssertTrue(run("  ", cards: [card("c1", "Trail")]).isEmpty)
    }

    func testAnIdFindsOneCard() {
        let cards = [card("4c7814aa", "One"), card("99aa0000", "Two")]
        XCTAssertEqual(run("#4c7814", cards: cards).cards.map(\.id), ["4c7814aa"])
    }

    func testTitleMatchesComeFirstThenNewest() {
        let cards = [card("new-summary", "Other", summary: "trail", age: 0),
                     card("old-title", "Trail old", age: 500),
                     card("new-title", "Trail new", age: 10)]
        XCTAssertEqual(run("trail", cards: cards).cards.map(\.id),
                       ["new-title", "old-title", "new-summary"])

        // A thousand results, 600 found by title and 400 by summary alone,
        // with many equal dates: the same order, and each title asked once.
        let titled = (0..<1000).map { $0 % 5 < 3 }
        let many = (0..<1000).map { n in
            card("m\(n)", titled[n] ? "Trail \(n)" : "Other \(n)",
                 summary: titled[n] ? "" : "trail", age: Double(n % 7))
        }
        let expected = [true, false].flatMap { byTitle in
            (0..<7).flatMap { age in
                (0..<1000).filter { titled[$0] == byTitle && $0 % 7 == age }.map { "m\($0)" }
            }
        }
        let asked = SearchRules.titlesAsked
        let found = run("trail", cards: many).cards.map(\.id)
        XCTAssertLessThanOrEqual(SearchRules.titlesAsked - asked, 1000)
        XCTAssertEqual(found, expected)
    }

    func testAccentsAndCaseFollowTheExistingRules() {
        XCTAssertEqual(run("CAFE", cards: [card("c1", "Café menu")]).cards.count, 1)
    }

    func testEachChipNarrows() throws {
        let cards = [card("mine-wait", "trail a", needsYou: true),
                     card("bot", "trail b", source: "workflow"),
                     card("old", "trail c", age: 8 * 86400)]
        let agents = [agent("w", "trail waiting", waiting: true, age: 30 * 86400),
                      agent("r", "trail old rest", age: 30 * 86400, cardId: "mine-wait"),
                      agent("k", "trail working", working: true, age: 30 * 86400)]
        let plans = try [plan("trail linked", card: "mine-wait"),
                         plan("trail bot", card: "bot"),
                         plan("trail loose", age: 9 * 86400)]
        XCTAssertEqual(run("trail", cards: cards, agents: agents, plans: plans).cards.count, 3)
        let waiting = run("trail", .waiting, cards: cards, agents: agents, plans: plans)
        XCTAssertEqual(waiting.cards.map(\.id), ["mine-wait"])
        XCTAssertEqual(waiting.agents.map(\.id), ["w"])
        XCTAssertEqual(waiting.docs.map(\.title), ["trail linked"])
        let mine = run("trail", .mine, cards: cards, agents: agents, plans: plans)
        XCTAssertEqual(Set(mine.cards.map(\.id)), ["mine-wait", "old"])
        XCTAssertEqual(mine.agents.map(\.id), ["r"])
        XCTAssertEqual(mine.docs.map(\.title), ["trail linked"])
        let week = run("trail", .week, cards: cards, agents: agents, plans: plans)
        XCTAssertEqual(Set(week.cards.map(\.id)), ["mine-wait", "bot"])
        XCTAssertEqual(Set(week.agents.map(\.id)), ["w", "k"])
        XCTAssertEqual(Set(week.docs.map(\.title)), ["trail linked", "trail bot"])
    }

    func testAGroupShowsEightThenTheRest() {
        XCTAssertEqual(SearchRules.shown(count: 11, expanded: false).rows, 8)
        XCTAssertEqual(SearchRules.shown(count: 11, expanded: false).more, 3)
        XCTAssertEqual(SearchRules.shown(count: 11, expanded: true).rows, 11)
        XCTAssertEqual(SearchRules.shown(count: 5, expanded: false).more, 0)
    }

    func testReportTextHitsForAnOlderQueryAreDropped() throws {
        let hits = try JSONDecoder().decode(ScoutReportIndex.self,
            from: JSONSerialization.data(withJSONObject: [
                "query": "trail", "rows": [["path": "/r/x", "title": "Storage",
                                            "snippet": "the trail"]]]))
        XCTAssertEqual(run("trail", reports: [], hits: hits).docs.map(\.title), ["Storage"])
        XCTAssertTrue(run("trailer", reports: [], hits: hits).docs.isEmpty)
    }

    func testTheMatchedWordsAreMarked() {
        let text = "Trail photos, one trail"
        XCTAssertEqual(SearchRules.ranges(query: "trail", in: text).map { String(text[$0]) },
                       ["Trail", "trail"])
        XCTAssertTrue(SearchRules.ranges(query: "", in: text).isEmpty)
    }

    func testOneFileInBothIndexesKeepsTwoRows() {
        let plan = SearchRules.Doc(kind: .plan, path: "/p/a.md", title: "a", cardId: "",
                                   writtenAt: 0, snippet: "")
        var report = plan
        report.kind = .report
        XCTAssertNotEqual(plan.key, report.key)
    }
}
