import XCTest
@testable import BobPanel

/// The History page's lower-panel arithmetic, with no window and no daemon:
/// the helpers, projects, model mix, rhythm, limits and footnote under the
/// insights. The money itself is `LedgerFold`'s and is
/// proved in `LedgerFoldTests`; these prove what the desk adds around it.
final class HistoryDeskTests: XCTestCase {
    private let now = Date(timeIntervalSince1970: 1_758_000_000)

    // MARK: - The lower panels

    func testHelpersNeverShowTheMachineListUnderAProject() {
        var machine = HistoryAgent()
        machine.name = "machine-wide"
        machine.dispatches = 9
        machine.costUsd = 10
        var mine = HistoryAgent()
        mine.name = "this-project"
        mine.dispatches = 2
        mine.costUsd = 1
        let whole = fold(cards: [], machineAgents: [machine], projectAgents: [mine])
        XCTAssertEqual(whole.helpers.map(\.name), ["machine-wide"])
        XCTAssertEqual(whole.helperScope, "every project on this Mac")
        let scoped = fold(cards: [], root: "/proj", machineAgents: [machine],
                          projectAgents: [mine])
        XCTAssertEqual(scoped.helpers.map(\.name), ["this-project"])
        XCTAssertEqual(scoped.helperScope, "this project's sessions")
        XCTAssertEqual(scoped.helpers.first?.detail, "2 runs · $0.50 per run")
    }

    func testProjectsKeepTheirNameAndNoFigureWhenTheReportHoldsNoCardOfTheirs() {
        var other = BoardProject()
        other.name = "elsewhere"
        other.root = "/else"
        let desk = fold(cards: [card("a", token: 3)], extraProjects: [other])
        let mine = desk.projects.first { $0.root == "/proj" }
        let none = desk.projects.first { $0.root == "/else" }
        XCTAssertEqual(mine?.value, "$3.00")
        XCTAssertEqual(mine?.share, 1)
        XCTAssertEqual(none?.value, "")
        XCTAssertEqual(none?.share, 0)
        XCTAssertEqual(desk.projects.first?.root, "/proj")
    }

    func testTheModelMixSharesTheTokenCostAndShowsADashForNoPrice() throws {
        let desk = fold(cards: [], models: [("claude-opus-4-5", 6), ("claude-sonnet-4-5", 2),
                                            ("mystery", nil)])
        XCTAssertEqual(desk.models.map(\.id), ["claude-opus-4-5", "claude-sonnet-4-5", "mystery"])
        XCTAssertEqual(desk.models[0].share, 0.75, accuracy: 1e-9)
        XCTAssertEqual(desk.models[0].detail, "75%")
        XCTAssertEqual(desk.models[2].value, "—")
        let noGrok = fold(cards: [], grok: false, models: [("grok-4", 3), ("claude-opus-4-5", 1)])
        XCTAssertEqual(noGrok.models.map(\.id), ["claude-opus-4-5"])
    }

    func testRhythmNamesThePeakHourAndLimitsCountRisesIntoAFullWindow() {
        let desk = fold(cards: [], hours: [(9, 4), (14, 11), (30, 99)],
                        limits: [(1, 40), (2, 100), (3, 100), (4, 20), (5, 99.5), (6, 10)])
        XCTAssertEqual(desk.hours[14], 11)
        XCTAssertEqual(desk.peakHour, 14)
        XCTAssertEqual(desk.limits.full, 2)
        XCTAssertEqual(desk.limits.fiveHour, "10%")
        let none = fold(cards: [])
        XCTAssertNil(none.peakHour)
        XCTAssertEqual(none.limits.fiveHour, "—")
        XCTAssertEqual(none.limits.full, 0)
    }

    func testTheFootnoteKeepsTheReportedRuleAndTheUnpricedCount() {
        let desk = fold(cards: [], unpriced: 3)
        XCTAssertTrue(desk.footnote.contains("never added in"))
        XCTAssertTrue(desk.footnote.contains("3 sessions could not be priced"))
        XCTAssertFalse(fold(cards: []).footnote.contains("could not be priced"))
    }

    // MARK: - The Skills box

    private func skillReport(_ json: String) -> HistoryReport {
        (try? JSONDecoder().decode(HistoryReport.self, from: Data(json.utf8))) ?? HistoryReport()
    }

    func testAReportWithoutBySkillDecodesAsNoSkillsAndARaggedRowKeepsItsDefaults() {
        XCTAssertTrue(skillReport("{\"available\": true}").bySkill.isEmpty)
        let ragged = skillReport("""
            {"available": true, "by_skill": [{"skill": "review", "invocations": 4}]}
            """)
        XCTAssertEqual(ragged.bySkill.count, 1)
        XCTAssertEqual(ragged.bySkill[0].skill, "review")
        XCTAssertTrue(ragged.bySkill[0].versions.isEmpty)
        XCTAssertNil(ragged.bySkill[0].meanCostUsd)
        XCTAssertNil(ragged.bySkill[0].changePct)
    }

    func testTheSkillsFoldNamesTheEstimatedCostPerRunAndHowRunsStarted() {
        var skill = HistorySkill()
        skill.skill = "buildidea"
        skill.invocations = 5
        skill.agent = 3
        skill.typed = 2
        skill.estimatedCostUsd = 6
        skill.meanCostUsd = 1.2
        let bars = HistoryDesk.skills([skill])
        XCTAssertEqual(bars.count, 1)
        XCTAssertEqual(bars[0].name, "buildidea")
        XCTAssertEqual(bars[0].value, "$1.20 per run")
        XCTAssertTrue(bars[0].detail.contains("by agent"))
        XCTAssertTrue(bars[0].detail.contains("typed"))
        XCTAssertFalse(bars[0].detail.contains("vs before"))
    }

    func testTheSkillsFoldSaysHowTheNewestVersionChangedAndDashesAnUnpricedSkill() {
        var changed = HistorySkill()
        changed.skill = "review"
        changed.estimatedCostUsd = 3
        changed.meanCostUsd = 1
        changed.versions = [HistorySkillVersion(), HistorySkillVersion()]
        changed.changePct = -18
        XCTAssertTrue(HistoryDesk.skills([changed])[0].detail.contains("newest −18% vs before"))
        changed.changePct = 7
        XCTAssertTrue(HistoryDesk.skills([changed])[0].detail.contains("newest +7% vs before"))
        changed.changePct = nil
        XCTAssertTrue(HistoryDesk.skills([changed])[0].detail.contains("2 versions"))

        var unpriced = HistorySkill()
        unpriced.skill = "loop"
        unpriced.invocations = 1
        XCTAssertEqual(HistoryDesk.skills([unpriced])[0].value, LedgerFold.dash)
    }

    // MARK: - Fixtures

    private var project: BoardProject {
        var project = BoardProject()
        project.name = "dark-army"
        project.root = "/proj"
        return project
    }

    /// The fold cache folds once for a report and its filters; a new report
    /// stamp or a moved project folds again.
    @MainActor
    func testTheFoldCacheFoldsOnceForAReportAndAgainForANewOne() {
        let cache = HistoryFoldCache()
        var runs = 0
        let key = HistoryFoldCache.Key(stamp: 1, range: "7d", claude: true,
                                       grok: true, projects: [project])
        func ask(_ key: HistoryFoldCache.Key) {
            _ = cache.folds(key) {
                runs += 1
                return .init(spent: LedgerPicture(), desk: DeskPicture())
            }
        }
        for _ in 0..<5 { ask(key) }
        XCTAssertEqual(runs, 1)
        var next = key
        next.stamp = 2
        ask(next)
        XCTAssertEqual(runs, 2)
        next.projects = []
        ask(next)
        XCTAssertEqual(runs, 3)
    }

    // swiftlint:disable:next function_parameter_count
    private func fold(cards: [HistoryOutcomeCard],
                      other: Double = 0,
                      root: String = "",
                      grok: Bool = true,
                      waiting: [(String, Int, Double)] = [],
                      median: Double = 0,
                      longest: Double = 0,
                      machineAgents: [HistoryAgent] = [],
                      projectAgents: [HistoryAgent] = [],
                      models: [(String, Double?)] = [],
                      hours: [(Int, Int)] = [],
                      limits: [(Double, Double)] = [],
                      unpriced: Int = 0,
                      extraProjects: [BoardProject] = []) -> DeskPicture {
        var report = (try? JSONDecoder().decode(HistoryReport.self, from: json(
            waiting: waiting, median: median, longest: longest, hours: hours,
            limits: limits, models: models))) ?? HistoryReport()
        report.available = true
        report.range = "7d"
        report.byAgent = machineAgents
        report.totals.unpricedSessions = unpriced
        report.effectiveness.available = true
        report.effectiveness.root = root
        report.effectiveness.cards = cards
        report.effectiveness.agents = projectAgents
        if other > 0 {
            var row = HistoryOtherDay()
            row.day = LedgerFold.localDay(LedgerFold.timestamp(daysAgo: 0, now: now))
            row.claudeTokenCostUsd = other
            report.otherDays = [row]
        }
        let projects = [project] + extraProjects
        return HistoryDesk.prepare(report: report, projects: projects,
                                   claude: true, grok: grok)
    }

    private func json(waiting: [(String, Int, Double)], median: Double, longest: Double,
                      hours: [(Int, Int)], limits: [(Double, Double)],
                      models: [(String, Double?)]) -> Data {
        let days = waiting.map { ["day": $0.0, "spans": $0.1, "total_seconds": $0.2] as [String: Any] }
        let total = waiting.reduce(0) { $0 + $1.2 }
        let object: [String: Any] = [
            "waiting": ["total_seconds": total, "median_seconds": median,
                        "longest_seconds": longest, "spans": waiting.reduce(0) { $0 + $1.1 },
                        "by_day": days],
            "hourly": hours.map { ["hour": $0.0, "turns": $0.1] },
            "limits": ["series": limits.map { ["ts": $0.0, "five_hour_pct": $0.1] }],
            "by_model": models.map { pair -> [String: Any] in
                var row: [String: Any] = ["model": pair.0, "turns": 1]
                if let cost = pair.1 { row["cost_usd"] = cost }
                return row
            },
        ]
        return (try? JSONSerialization.data(withJSONObject: object)) ?? Data()
    }

    private func card(_ id: String, token: Double?, reported: Double? = nil,
                      tokens: Int? = nil, daysAgo: Int = 0,
                      who: String = "Ada") -> HistoryOutcomeCard {
        var card = HistoryOutcomeCard()
        card.cardId = id
        card.title = id
        card.root = "/proj"
        card.who = who
        var session = HistoryOutcomeSession()
        session.sessionId = "s-\(id)"
        session.provider = "claude"
        session.phase = "implementation"
        session.boundAt = LedgerFold.timestamp(daysAgo: daysAgo, now: now)
        session.known = token != nil
        session.tokenCostUsd = token
        session.reportedCostUsd = reported
        session.outputTokens = tokens
        session.model = "claude-opus"
        card.sessions = [session]
        return card
    }
}
