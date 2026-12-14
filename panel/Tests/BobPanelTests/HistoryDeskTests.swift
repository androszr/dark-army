import XCTest
@testable import BobPanel

/// The History tab's desk arithmetic, with no window and no daemon: the
/// scale, the average, the tiles, the chosen day's cards, the findings and
/// the panels under the chart. The money itself is `LedgerFold`'s and is
/// proved in `LedgerFoldTests`; these prove what the desk adds around it.
final class HistoryDeskTests: XCTestCase {
    private let now = Date(timeIntervalSince1970: 1_758_000_000)

    // MARK: - The scale

    func testTheAxisMaximumIsNiceRoundedAndNeverBelowTheData() {
        XCTAssertEqual(HistoryDesk.niceMax(0), 1)
        XCTAssertEqual(HistoryDesk.niceMax(-3), 1)
        XCTAssertEqual(HistoryDesk.niceMax(0.7), 0.8, accuracy: 1e-9)
        XCTAssertEqual(HistoryDesk.niceMax(13), 15, accuracy: 1e-9)
        XCTAssertEqual(HistoryDesk.niceMax(100), 100, accuracy: 1e-9)
        XCTAssertEqual(HistoryDesk.niceMax(101), 150, accuracy: 1e-9)
        XCTAssertEqual(HistoryDesk.niceMax(9.1), 10, accuracy: 1e-9)
        for value in [0.03, 0.4, 2.2, 7, 47, 310, 8800] {
            XCTAssertGreaterThanOrEqual(HistoryDesk.niceMax(value), value)
        }
    }

    func testTheAxisIsZeroHalfAndTheMaximum() {
        XCTAssertEqual(HistoryDesk.ticks(max: 20), [0, 10, 20])
    }

    func testAxisWordsFollowTheLens() {
        XCTAssertEqual(HistoryDesk.axisLabel(12.5, lens: .spent), "$12.50")
        XCTAssertEqual(HistoryDesk.axisLabel(250, lens: .spent), "$250")
        XCTAssertEqual(HistoryDesk.axisLabel(1500, lens: .spent), "$1.5k")
        XCTAssertEqual(HistoryDesk.axisLabel(2500, lens: .tokens), "2.5k")
        XCTAssertEqual(HistoryDesk.axisLabel(3, lens: .time), "3")
        XCTAssertEqual(HistoryDesk.axisLabel(3600, lens: .waiting), "1h 00m")
    }

    func testTheAverageIsPerActiveDayAndAbsentWhenNothingRan() {
        var days = (0..<4).map { index -> DeskDay in
            var day = DeskDay()
            day.day = "2026-09-0\(index + 1)"
            return day
        }
        XCTAssertNil(HistoryDesk.average(days, lens: .spent))
        days[0].token = 2
        days[2].token = 4
        XCTAssertEqual(HistoryDesk.average(days, lens: .spent), 3)
        XCTAssertNil(HistoryDesk.average(days, lens: .waiting))
        days[3].waitSeconds = 60
        XCTAssertEqual(HistoryDesk.average(days, lens: .waiting), 60)
    }

    func testSteppingStopsAtBothEndsAndEntersFromTheEnd() {
        let keys = ["a", "b", "c"]
        XCTAssertEqual(HistoryDesk.step(keys, from: "b", by: 1), "c")
        XCTAssertEqual(HistoryDesk.step(keys, from: "b", by: -1), "a")
        XCTAssertNil(HistoryDesk.step(keys, from: "c", by: 1))
        XCTAssertNil(HistoryDesk.step(keys, from: "a", by: -1))
        XCTAssertEqual(HistoryDesk.step(keys, from: "", by: -1), "c")
        XCTAssertEqual(HistoryDesk.step(keys, from: "", by: 1), "a")
    }

    // MARK: - The pinned panel

    func testThePinnedPanelFollowsTheScrollButNeverPastTheColumnsFoot() {
        XCTAssertEqual(HistoryDeskLayout.pinOffset(scrolled: -40, columnHeight: 900,
                                                   panelHeight: 400), 0)
        XCTAssertEqual(HistoryDeskLayout.pinOffset(scrolled: 120, columnHeight: 900,
                                                   panelHeight: 400), 120)
        XCTAssertEqual(HistoryDeskLayout.pinOffset(scrolled: 800, columnHeight: 900,
                                                   panelHeight: 400), 500)
        XCTAssertEqual(HistoryDeskLayout.pinOffset(scrolled: 50, columnHeight: 300,
                                                   panelHeight: 400), 0)
        XCTAssertEqual(HistoryDeskLayout.panelCap(viewport: 700), 676)
        XCTAssertEqual(HistoryDeskLayout.panelCap(viewport: 100), 240)
    }

    func testSparklinePointsFillTheWidthAndStayInsideTheHeight() {
        let points = DeskSpark.points([0, 5, 10], size: CGSize(width: 100, height: 30))
        XCTAssertEqual(points.count, 3)
        XCTAssertEqual(points.first?.x, 0)
        XCTAssertEqual(points.last?.x, 100)
        XCTAssertTrue(points.allSatisfy { $0.y >= 0 && $0.y <= 30 })
        XCTAssertLessThan(points[2].y, points[0].y)
        XCTAssertTrue(DeskSpark.points([4], size: CGSize(width: 100, height: 30)).isEmpty)
    }

    // MARK: - The fold

    func testTheTilesCarryTheFiguresAndOnlyWaitingIsAmber() {
        let desk = fold(cards: [card("a", token: 4, reported: 9, tokens: 1200),
                                card("b", token: 1, tokens: 300, daysAgo: 1)],
                        column: ["a": "done", "b": "in_progress"])
        XCTAssertEqual(desk.tiles.map(\.label),
                       ["Token cost", "Tokens out", "Cards worked", "Waiting on you"])
        XCTAssertEqual(desk.tiles.map(\.lens), [.spent, .tokens, .time, .waiting])
        XCTAssertEqual(desk.tiles.map(\.amber), [false, false, false, true])
        XCTAssertEqual(desk.tiles[0].value, "$5.00")
        XCTAssertEqual(desk.tiles[0].sub, "$9.00 reported")
        XCTAssertEqual(desk.tiles[1].value, "1.5k")
        XCTAssertEqual(desk.tiles[2].value, "2")
        XCTAssertEqual(desk.tiles[2].sub, "1 now done")
        for tile in desk.tiles {
            XCTAssertEqual(tile.series.count, 7, tile.label)
        }
        XCTAssertEqual(desk.tiles[0].series.last, 4)
        XCTAssertFalse(desk.tiles[0].value.contains("14"), "a reported dollar is never added in")
    }

    func testWaitingComesFromTheReportsDaysAndCountsTheAsks() {
        let today = LedgerFold.localDay(LedgerFold.timestamp(daysAgo: 0, now: now))
        let desk = fold(cards: [], waiting: [(today, 3, 600)], median: 120)
        XCTAssertEqual(desk.tiles[3].value, "10m")
        XCTAssertEqual(desk.tiles[3].sub, "3 asks · median 2m")
        XCTAssertEqual(desk.days.last?.waitSeconds, 600)
        XCTAssertEqual(desk.days.last?.value(.waiting), 600)
        let quiet = fold(cards: [])
        XCTAssertEqual(quiet.tiles[3].sub, "no asks")
    }

    func testTheChosenDayListsEveryCardBiggestFirstAndSplitsBoardFromOff() {
        let desk = fold(cards: [card("small", token: 1), card("big", token: 6)],
                        other: 3, column: ["big": "done"])
        XCTAssertEqual(desk.selected, desk.days.last?.day)
        XCTAssertEqual(desk.dayCards.map(\.id), ["big", "small"])
        XCTAssertEqual(desk.dayCards.first?.share, 1)
        XCTAssertEqual(desk.dayCards.first?.column, "done")
        XCTAssertEqual(desk.dayCards[1].column, "")
        XCTAssertEqual(desk.dayOnBoard, 7, accuracy: 1e-9)
        XCTAssertEqual(desk.dayOff, 3, accuracy: 1e-9)
    }

    func testACardWithNoPriceIsADashAndNeverZeroDollars() {
        let desk = fold(cards: [card("free", token: nil)])
        let row = desk.dayCards.first
        XCTAssertNil(row?.token)
        XCTAssertEqual(row?.figure, "—")
        XCTAssertEqual(row?.share, 0)
    }

    func testAnOpenedCardCarriesPhaseCostsModelsAndTheResumeCommand() {
        var one = card("a", token: 2, reported: 3, tokens: 500)
        var second = one.sessions[0]
        second.sessionId = "s2"
        second.phase = "review"
        second.tokenCostUsd = 1
        second.model = "claude-sonnet"
        one.sessions.append(second)
        let desk = fold(cards: [one])
        let row = desk.dayCards.first
        XCTAssertEqual(row?.phases.map(\.name), ["implementation", "review"])
        XCTAssertEqual(row?.phases.map(\.text), ["$2.00", "$1.00"])
        XCTAssertEqual(row?.runs, 2)
        XCTAssertEqual(row?.models, ["claude-opus", "claude-sonnet"])
        XCTAssertEqual(row?.tokensOut, 1000)
        XCTAssertNil(row?.resume, "two sessions have no single thing to resume")
        let alone = fold(cards: [card("b", token: 1)]).dayCards.first
        XCTAssertEqual(alone?.resume, "claude --resume s-b")
    }

    func testAnEmptyDayHasNoCardsAndAGridOfDaysStillExists() {
        let desk = fold(cards: [card("old", token: 2, daysAgo: 3)])
        XCTAssertEqual(desk.days.count, 7)
        XCTAssertTrue(desk.dayCards.isEmpty)
        XCTAssertEqual(desk.dayOnBoard, 0)
    }

    func testTheLeaderboardIsTopTwelveSearchableAndCountsEveryCard() {
        let cards = (0..<15).map { card("c\($0)", token: Double($0 + 1), daysAgo: $0 % 7) }
        let all = fold(cards: cards)
        XCTAssertEqual(all.leaderCount, 15)
        XCTAssertEqual(all.leaderboard.count, 12)
        XCTAssertEqual(all.leaderboard.first?.id, "c14")
        XCTAssertEqual(all.leaderboard.first?.share, 1)
        let found = fold(cards: cards, query: "C3")
        XCTAssertEqual(found.leaderboard.map(\.id), ["c3"])
        XCTAssertEqual(found.leaderCount, 15)
        XCTAssertTrue(fold(cards: cards, query: "nothing like it").leaderboard.isEmpty)
    }

    func testFindingsNameTheBusiestDayTheCostliestCardAndTheLongestWait() {
        let cards = [card("a", token: 9, daysAgo: 0), card("b", token: 1, daysAgo: 2),
                     card("c", token: 2, daysAgo: 3)]
        let desk = fold(cards: cards, longest: 1800)
        let kinds = desk.insights.map(\.kicker)
        XCTAssertTrue(kinds.contains("Busiest day"))
        XCTAssertTrue(kinds.contains("Costliest card"))
        XCTAssertTrue(kinds.contains("Longest wait"))
        let busiest = desk.insights.first { $0.kicker == "Busiest day" }
        XCTAssertEqual(busiest?.go, .day(desk.days.last?.day ?? ""))
        XCTAssertTrue(busiest?.rest.contains("× a typical working day") ?? false)
        let big = desk.insights.first { $0.kicker == "Costliest card" }
        XCTAssertEqual(big?.go, .card(day: desk.days.last?.day ?? "", id: "a"))
        let wait = desk.insights.first { $0.kicker == "Longest wait" }
        XCTAssertEqual(wait?.warn, true)
        XCTAssertTrue(wait?.lead.contains("30m") ?? false)
    }

    func testAHelperNeedsFiveDispatchesToBeNamedPriciest() {
        var cheap = HistoryAgent()
        cheap.name = "scout"
        cheap.dispatches = 20
        cheap.costUsd = 4
        var dear = HistoryAgent()
        dear.name = "reviewer"
        dear.dispatches = 5
        dear.costUsd = 25
        var rare = HistoryAgent()
        rare.name = "once"
        rare.dispatches = 1
        rare.costUsd = 50
        let desk = fold(cards: [], machineAgents: [cheap, dear, rare])
        let item = desk.insights.first { $0.kicker == "Priciest helper" }
        XCTAssertEqual(item?.lead, "reviewer")
        XCTAssertTrue(item?.rest.contains("$5.00 a dispatch") ?? false)
    }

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

    func testTheWaitingLensChangesTheScaleAndNothingInTheFoldsMoney() {
        let today = LedgerFold.localDay(LedgerFold.timestamp(daysAgo: 0, now: now))
        let desk = fold(cards: [card("a", token: 4)], lens: .waiting,
                        waiting: [(today, 1, 90)])
        XCTAssertEqual(desk.axisMax, 100, accuracy: 1e-9)
        XCTAssertEqual(desk.average, 90)
        XCTAssertEqual(desk.days.last?.token, 4)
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

    /// The cached base answers every day, lens and search exactly as the old
    /// one-shot fold did — with the pictures folded *for* that day and run,
    /// the way the page used to fold them on every click
    /// (`plans/2026-12-05-history-speed.md`, A).
    func testTheCachedBaseAnswersEveryDayLensAndSearchLikeTheFullFold() {
        let people = ["Ada", "Grace", "Linus"]
        let cards = (0..<10).map {
            card("c\($0)", token: Double($0 + 1), daysAgo: $0 % 7, who: people[$0 % 3])
        }
        var report = HistoryReport()
        report.available = true
        report.range = "7d"
        report.effectiveness.available = true
        report.effectiveness.cards = cards
        let projects = [project]
        let board: [BoardCard] = ["c1": "done", "c4": "in_progress"].map { id, column in
            var card = BoardCard()
            card.id = id
            card.column = column
            return card
        }
        // The person narrows the pictures before the base is built, so the
        // cached base has to answer like the full fold for every person too:
        // everyone, and each real name in the fixture.
        for person in [""] + people {
            func picture(_ lens: LedgerLens, day: String, run: String) -> LedgerPicture {
                LedgerFold.picture(report: report, projects: projects, range: "7d", lens: lens,
                                   claude: true, grok: true, person: person, selectedDay: day,
                                   openCard: run, now: now)
            }
            let base = HistoryDesk.prepare(
                report: report, spent: picture(.spent, day: "", run: ""),
                tokens: picture(.tokens, day: "", run: ""), projects: projects,
                columns: HistoryDesk.boardColumns(board), claude: true, grok: true)
            let days = base.desk.days.map(\.day)
            XCTAssertEqual(days.count, 7, "person \(person)")
            for day in days + ["", "not-a-day"] {
                for lens in [LedgerLens.spent, .tokens, .time, .waiting] {
                    for query in ["", "c3", "nothing"] {
                        let full = HistoryDesk.fold(
                            report: report, spent: picture(.spent, day: day, run: "c1"),
                            tokens: picture(.tokens, day: day, run: "c1"), projects: projects,
                            boardCards: board, lens: lens, claude: true, grok: true,
                            selectedDay: day, query: query)
                        XCTAssertEqual(HistoryDesk.select(base, lens: lens, selectedDay: day,
                                                          query: query), full,
                                       "person \(person) day \(day) lens \(lens) query \(query)")
                    }
                }
            }
        }
    }

    /// The fold cache folds once for a report and its filters, whatever the
    /// day; a new report stamp or a moved card column folds again.
    @MainActor
    func testTheFoldCacheIgnoresTheDayAndFoldsAgainForANewReport() {
        let cache = HistoryFoldCache()
        var runs = 0
        let key = HistoryFoldCache.Key(stamp: 1, range: "7d", person: "", claude: true,
                                       grok: true, projects: [project], columns: ["a": "done"])
        func ask(_ key: HistoryFoldCache.Key) {
            _ = cache.folds(key) {
                runs += 1
                return .init(spent: LedgerPicture(), base: HistoryDesk.Base())
            }
        }
        for _ in 0..<5 { ask(key) }
        XCTAssertEqual(runs, 1)
        var next = key
        next.stamp = 2
        ask(next)
        XCTAssertEqual(runs, 2)
        next.columns = ["a": "in_progress"]
        ask(next)
        XCTAssertEqual(runs, 3)
    }

    // swiftlint:disable:next function_parameter_count
    private func fold(cards: [HistoryOutcomeCard],
                      other: Double = 0,
                      root: String = "",
                      lens: LedgerLens = .spent,
                      grok: Bool = true,
                      query: String = "",
                      waiting: [(String, Int, Double)] = [],
                      median: Double = 0,
                      longest: Double = 0,
                      machineAgents: [HistoryAgent] = [],
                      projectAgents: [HistoryAgent] = [],
                      models: [(String, Double?)] = [],
                      hours: [(Int, Int)] = [],
                      limits: [(Double, Double)] = [],
                      unpriced: Int = 0,
                      extraProjects: [BoardProject] = [],
                      column: [String: String] = [:]) -> DeskPicture {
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
        let board = column.map { id, value -> BoardCard in
            var card = BoardCard()
            card.id = id
            card.column = value
            return card
        }
        let spent = LedgerFold.picture(report: report, projects: projects, range: "7d",
                                       lens: .spent, claude: true, grok: grok, person: "",
                                       selectedDay: "", openCard: "", now: now)
        let tokens = LedgerFold.picture(report: report, projects: projects, range: "7d",
                                        lens: .tokens, claude: true, grok: grok, person: "",
                                        selectedDay: "", openCard: "", now: now)
        return HistoryDesk.fold(report: report, spent: spent, tokens: tokens,
                                projects: projects, boardCards: board, lens: lens,
                                claude: true, grok: grok, selectedDay: "", query: query)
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
