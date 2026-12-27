import XCTest
@testable import BobPanel

final class DashboardRulesTests: XCTestCase {
    private func owner(_ session: String) -> VitalsOwner {
        VitalsOwner(sessionId: session, cpuPct: nil, ramMb: 0)
    }

    func testResourcesKeepOnlyTheChosenProjectsSessions() {
        let owners = [owner("a1"), owner(""),
                      owner("mc"), owner("b1"),
                      owner("gone")]
        let projects = ["a1": "trains", "mc": "trains", "b1": "dark-army"]
        XCTAssertEqual(DashboardRules.scopedOwners(owners, selected: [], projects: projects,
                                                   missions: ["mc"]), owners)
        XCTAssertEqual(DashboardRules.scopedOwners(owners, selected: ["trains"],
                                                   projects: projects, missions: ["mc"])
                        .map(\.sessionId), ["a1"])
        XCTAssertEqual(DashboardRules.scopedOwners(owners, selected: ["trains", "dark-army"],
                                                   projects: projects, missions: ["mc"])
                        .map(\.sessionId), ["a1", "b1"])
    }

    private func mapRow(_ id: String, started: Double) throws -> Agent {
        try JSONDecoder().decode(Agent.self, from: Data(
            #"{"session_id":"\#(id)","started_at":\#(started),"origin_by":"mission"}"#.utf8))
    }

    func testTheMapKeepsAFinishedLeadInItsPlace() throws {
        let mission = try JSONDecoder().decode(MissionSection.self, from: Data(
            (#"{"available":true,"alive":true,"session_id":"a","tabs":["#
             + #"{"id":"t1","session_id":"b","alive":true},"#
             + #"{"id":"t2","session_id":"c","alive":true},"#
             + #"{"id":"tc","session_id":"k","alive":true,"chief":true}]}"#).utf8))
        let a = try mapRow("a", started: 1), b = try mapRow("b", started: 2)
        let c = try mapRow("c", started: 3), k = try mapRow("k", started: 4)
        let gone = try mapRow("gone", started: 0)
        let row = { SectionRow(agent: $0, category: BobPanel.Category.running) }
        let before = DashboardRules.mapRows(live: [], missions: [a, b, c].map(row), selected: [],
                                            finished: [], mission: mission)
        let after = DashboardRules.mapRows(live: [], missions: [a, c].map(row), selected: ["p"],
                                           finished: [gone, b, k], mission: mission)
        XCTAssertEqual(before.map(\.agent.sessionId), ["a", "b", "c"])
        XCTAssertEqual(after.map(\.agent.sessionId), ["a", "b", "c", "k"])
        XCTAssertEqual(after.map(\.category), [.running, .finished, .running, .finished])
    }

    func testTheMapFollowsTheRailsChoice() throws {
        func live(_ id: String, _ project: String, _ started: Double,
                  pilot: Bool = false) throws -> SectionRow {
            SectionRow(agent: try JSONDecoder().decode(Agent.self, from: Data(
                #"{"session_id":"\#(id)","project":"\#(project)","started_at":\#(started),"goal_pilot":\#(pilot)}"#
                    .utf8)), category: .running)
        }
        let fleet = [try live("vex", "bob-2", 3), try live("pilot", "dark-army", 2, pilot: true),
                     try live("mira", "magpie", 1), try live("nameless", "", 4)]
        let lead = SectionRow(agent: try mapRow("lead", started: 9), category: .running)
        func drawn(_ chosen: Set<String>, missions: [SectionRow]? = nil) -> [String] {
            DashboardRules.mapRows(live: fleet, missions: missions ?? [lead], selected: chosen,
                                   finished: [], mission: MissionSection()).map(\.agent.sessionId)
        }
        XCTAssertEqual(drawn([]), ["mira", "pilot", "vex", "nameless", "lead"])
        XCTAssertEqual(drawn(["dark-army"]), ["pilot", "lead"])
        XCTAssertEqual(drawn(["bob-2", "magpie"]), ["mira", "vex", "lead"])
        XCTAssertEqual(drawn(["bob-2"], missions: [fleet[0], lead]), ["vex", "lead"],
                       "a session on both lists is drawn once")
        let cards = ["magpie", "bob-2", "", "bob-2"].map { name -> BoardCard in
            var card = BoardCard()
            card.project = name
            return card
        }
        XCTAssertEqual(DashboardRules.mapProjects(cards, selected: []), ["bob-2", "magpie"])
        XCTAssertEqual(DashboardRules.mapProjects(cards, selected: ["trains"]), ["trains"])
    }

    func testAnOlderDaemonDrawsNoGauges() {
        XCTAssertEqual(DashboardRules.gauges(vitals: VitalsSection(), power: PowerSection()), [])
    }

    func testGaugesInOrderWithDashesForUnmeasured() {
        let vitals = VitalsSection(available: true, cpuPct: nil, ramPct: 90,
                                   pingMs: 15, online: true)
        let gauges = DashboardRules.gauges(vitals: vitals, power: PowerSection())
        XCTAssertEqual(gauges.map(\.label), ["cpu", "gpu", "ram", "net"])
        XCTAssertEqual(gauges[0].value, "—")
        XCTAssertNil(gauges[0].fill)
        XCTAssertEqual(gauges[1].value, "—")     // an older daemon sends no gpu
        XCTAssertEqual(gauges[2].value, "90%")
        XCTAssertTrue(gauges[2].hot)
        XCTAssertEqual(gauges[3].value, "15 ms")
        XCTAssertFalse(gauges[3].hot)
        let gpu = DashboardRules.gauges(
            vitals: VitalsSection(available: true, cpuPct: 10, gpuPct: 40, ramPct: 10,
                                  pingMs: 15, online: true), power: PowerSection())[1]
        XCTAssertEqual(gpu.value, "40%")
        XCTAssertEqual(gpu.fill, 0.4)
    }

    func testAResourcesRowReadsPercentOfOneCore() throws {
        let json = #"{"session_id": "a", "cpu_pct": 0.4, "cpu_core_pct": 8.1, "ram_mb": 460}"#
        let row = try JSONDecoder().decode(VitalsOwner.self, from: Data(json.utf8))
        XCTAssertEqual(row.rowPct, 8.1)
        XCTAssertEqual(VitalsOwner.cpuText(row.rowPct), "8.1%")
        // An older daemon sends no per-core figure: the machine share stands in.
        let old = try JSONDecoder().decode(VitalsOwner.self,
                                           from: Data(#"{"session_id": "a", "cpu_pct": 0.4}"#.utf8))
        XCTAssertEqual(old.rowPct, 0.4)
        XCTAssertEqual(VitalsOwner.cpuText(727.3), "727%")
    }

    func testOfflineIsSaidAndHot() {
        let vitals = VitalsSection(available: true, cpuPct: 10, ramPct: 10,
                                   pingMs: nil, online: false)
        let net = DashboardRules.gauges(vitals: vitals, power: PowerSection())[3]
        XCTAssertEqual(net.value, "offline")
        XCTAssertTrue(net.hot)
    }

    func testBatteryLowOnlyHotOffPower() throws {
        var power = PowerSection()
        power.available = true
        power.present = true
        power.percent = 10
        power.source = "battery"
        let bat = try XCTUnwrap(DashboardRules.gauges(vitals: VitalsSection(), power: power).first)
        XCTAssertEqual(bat.label, "bat")
        XCTAssertTrue(bat.hot)
        power.source = "ac"
        XCTAssertFalse(DashboardRules.gauges(vitals: VitalsSection(), power: power)[0].hot)
    }

    func testBacklogSaysHowManyOfItsCardsAreQueued() {
        let note = { (queued: Int) in
            DashboardRules.stages(counts: ["backlog": 9], openCounts: nil, working: 0,
                                  queued: queued)
                .first { $0.column == "backlog" }?.note
        }
        XCTAssertEqual(note(8), "planned, 8 of them queued")
        XCTAssertEqual(note(0), "planned, ready to START")
    }

    func testStagesCountAndWarn() {
        let counts = DashboardRules.columnCounts(["prep", "backlog", "ready", "done"])
        let stages = DashboardRules.stages(counts: counts, openCounts: nil, working: 0)
        XCTAssertEqual(stages.map(\.count), [1, 2, 0, 1, 0, 0])
        XCTAssertTrue(stages[2].warn, "nothing running while Backlog waits")
        XCTAssertEqual(stages[2].note, "idle while Backlog waits")
        XCTAssertTrue(stages[3].warn, "Done waits on a review")
        XCTAssertFalse(DashboardRules.stages(counts: [:], openCounts: nil, working: 0)[2].warn)
        XCTAssertEqual(stages.map(\.closed), [nil, nil, nil, nil, nil, nil])
    }

    /// The live figures of 6 Dec 2026: every card 244 / 112, the open
    /// projects 160 / 70; the daemon's `ready` alias mirrors Backlog and is
    /// never added to it.
    func testStagesShowTheOpenProjectsAndSayWhatIsClosed() {
        let counts = ["prep": 244, "backlog": 112, "in_progress": 0, "done": 13, "ready": 112]
        let open = ["prep": 160, "backlog": 70, "in_progress": 0, "done": 13, "ready": 70]
        let stages = DashboardRules.stages(counts: counts, openCounts: open, working: 0)
        XCTAssertEqual(stages.map(\.count), [160, 70, 0, 13, 0, 0])
        XCTAssertEqual(stages.map(\.closed), ["+84 in closed projects",
                                              "+42 in closed projects", nil, nil, nil, nil])
    }

    func testEmptyOrAbsentOpenCountsCountEverything() {
        let counts = ["prep": 5, "backlog": 2]
        for open in [nil, [:]] as [[String: Int]?] {
            let stages = DashboardRules.stages(counts: counts, openCounts: open, working: 0)
            XCTAssertEqual(stages.map(\.count), [5, 2, 0, 0, 0, 0])
            XCTAssertEqual(stages.compactMap(\.closed), [])
        }
    }

    /// The road's last two stages: Deploy and Live after Done, and the
    /// cards that moved on to Live taken off Done.
    func testDeployAndLiveStagesTakeLiveCardsOffDone() {
        let counts = ["done": 9]
        let stages = DashboardRules.stages(counts: counts, openCounts: nil, working: 0,
                                           deploy: 2, live: 7, liveDone: 7)
        XCTAssertEqual(stages.map(\.column),
                       ["prep", "backlog", "in_progress", "done", "deploy", "live"])
        XCTAssertEqual(stages.map(\.count), [0, 0, 0, 2, 2, 7])
        XCTAssertEqual(DashboardRules.stages(counts: counts, openCounts: nil, working: 0,
                                             liveDone: 20)[3].count, 0)
    }

    func testInProgressNote() {
        let cases: [(running: Int, backlog: Int, working: Int, warn: Bool, note: String)] = [
            (0, 3, 2, false, "2 sessions working off the board"),
            (0, 3, 1, false, "1 session working off the board"),
            (0, 0, 1, false, "1 session working off the board"),
            (0, 3, 0, true, "idle while Backlog waits"),
            (0, 0, 0, false, "nothing running"),
            (2, 3, 5, false, "assistants on cards"),
        ]
        for c in cases {
            let stage = DashboardRules.stages(
                counts: ["in_progress": c.running, "backlog": c.backlog],
                openCounts: nil, working: c.working)[2]
            XCTAssertEqual(stage.warn, c.warn, c.note)
            XCTAssertEqual(stage.note, c.note)
        }
    }

    // MARK: - the project rail's scope (plans/2026-12-06-dashboard-live-control.md)

    private func item(_ title: String, _ project: String) -> InboxItem {
        InboxItem(wire: .waiting, project: project, title: title, detail: "",
                  target: .session(title), cardId: "")
    }

    private func row(_ id: String, _ project: String,
                     _ category: BobPanel.Category = .running) -> SectionRow {
        var agent = Agent.stub(sessionId: id)
        agent.project = project
        return SectionRow(agent: agent, category: category)
    }

    private func card(_ id: String, _ project: String, _ column: String) -> BoardCard {
        var card = BoardCard()
        card.id = id
        card.project = project
        card.column = column
        return card
    }

    func testInScopeEmptySelectionAdmitsEverything() {
        XCTAssertTrue(DashboardRules.inScope("dark-army", selected: []))
        XCTAssertTrue(DashboardRules.inScope("", selected: []), "a nameless row shows under All")
    }

    func testInScopeChosenProjectExcludesOthersAndNameless() {
        let chosen: Set<String> = ["dark-army"]
        XCTAssertTrue(DashboardRules.inScope("dark-army", selected: chosen))
        XCTAssertFalse(DashboardRules.inScope("site", selected: chosen))
        XCTAssertFalse(DashboardRules.inScope("", selected: chosen))
    }

    func testScopedInboxKeepsOrder() {
        let items = [item("c", "a"), item("x", "b"), item("a", "a"), item("b", "a")]
        XCTAssertEqual(DashboardRules.scoped(items, selected: ["a"]).map(\.title), ["c", "a", "b"])
        XCTAssertEqual(DashboardRules.scoped(items, selected: []).map(\.title), ["c", "x", "a", "b"])
    }

    func testScopedLiveRowsFilterOnAgentProject() {
        let rows = [row("s1", "a"), row("s2", "b"), row("s3", ""), row("s4", "a")]
        XCTAssertEqual(DashboardRules.scoped(rows, selected: ["a"]).map(\.id), ["s1", "s4"])
        XCTAssertEqual(DashboardRules.scoped(rows, selected: ["b", ""]).map(\.id), ["s2", "s3"])
        XCTAssertEqual(DashboardRules.scoped(rows, selected: []).count, 4)
    }

    func testScopedCardsFilterOnCardProject() {
        let cards = [card("1", "a", "prep"), card("2", "b", "prep"), card("3", "a", "done")]
        XCTAssertEqual(DashboardRules.scoped(cards, selected: ["a"]).map(\.id), ["1", "3"])
        XCTAssertEqual(DashboardRules.scoped(cards, selected: ["c"]).map(\.id), [])
    }

    func testScopedCountsCountFromCardsAndFoldReady() {
        let cards = [card("1", "a", "ready"), card("2", "a", "backlog"),
                     card("3", "a", "in_progress"), card("4", "b", "backlog")]
        XCTAssertEqual(DashboardRules.scopedCounts(cards: cards, selected: ["a"]),
                       ["backlog": 2, "in_progress": 1])
    }

    func testStagesUnderScopeCarryNoClosedProjectsLine() {
        let cards = [card("1", "a", "prep"), card("2", "a", "done"), card("3", "b", "prep")]
        let stages = DashboardRules.stages(
            counts: DashboardRules.scopedCounts(cards: cards, selected: ["a"]),
            openCounts: nil, working: 0)
        XCTAssertEqual(stages[0].count, 1)
        XCTAssertEqual(stages[3].count, 1)
        XCTAssertEqual(stages.compactMap(\.closed), [])
    }

    func testScopeLabelAllOneMany() {
        let names = ["a", "b", "c", "d"]
        XCTAssertEqual(DashboardRules.scopeLabel(selected: [], allNames: names), "All projects")
        XCTAssertEqual(DashboardRules.scopeLabel(selected: Set(names), allNames: names),
                       "All projects")
        XCTAssertEqual(DashboardRules.scopeLabel(selected: ["b"], allNames: names), "b")
        XCTAssertEqual(DashboardRules.scopeLabel(selected: [""], allNames: names), "Other")
        XCTAssertEqual(DashboardRules.scopeLabel(selected: ["a", "b", "c"], allNames: names),
                       "3 projects")
        // A stale tick still names itself, and is counted beside a live one.
        XCTAssertEqual(DashboardRules.scopeLabel(selected: ["gone"], allNames: names), "gone")
        XCTAssertEqual(DashboardRules.scopeLabel(selected: ["gone", "a"], allNames: names),
                       "2 projects")
    }

    func testElsewhereNilAtZeroSingularPlural() {
        XCTAssertNil(DashboardRules.elsewhere(total: 3, shown: 3))
        XCTAssertNil(DashboardRules.elsewhere(total: 0, shown: 0))
        XCTAssertEqual(DashboardRules.elsewhere(total: 3, shown: 2),
                       "1 more waiting in another project")
        XCTAssertEqual(DashboardRules.elsewhere(total: 5, shown: 0),
                       "5 more waiting in other projects")
    }

    func testShownCapsAndExpands() {
        XCTAssertEqual(DashboardRules.shown(count: 3, cap: 8, expanded: false).rows, 3)
        XCTAssertEqual(DashboardRules.shown(count: 3, cap: 8, expanded: false).more, 0)
        XCTAssertEqual(DashboardRules.shown(count: 8, cap: 8, expanded: false).more, 0)
        let over = DashboardRules.shown(count: 14, cap: 8, expanded: false)
        XCTAssertEqual(over.rows, 8)
        XCTAssertEqual(over.more, 6)
        let open = DashboardRules.shown(count: 14, cap: 8, expanded: true)
        XCTAssertEqual(open.rows, 14)
        XCTAssertEqual(open.more, 0)
    }

    func testWorkingLineOmitsHelpersWhenUnknown() {
        XCTAssertEqual(DashboardRules.workingLine(helpers: nil, idle: 2), "2 idle")
        XCTAssertEqual(DashboardRules.workingLine(helpers: 2, idle: 0), "incl. 2 helpers · 0 idle")
    }

    func testWorkingLineNamesMissionControlAndHelpers() {
        XCTAssertEqual(DashboardRules.workingLine(missions: 1, helpers: 3, idle: 1),
                       "incl. 1 MC · 3 helpers · 1 idle")
        XCTAssertEqual(DashboardRules.workingLine(missions: 0, helpers: 1, idle: 2),
                       "incl. 1 helper · 2 idle")
        XCTAssertEqual(DashboardRules.workingLine(missions: 2, helpers: 0, idle: 0),
                       "incl. 2 MC · 0 idle")
        XCTAssertEqual(DashboardRules.workingLine(missions: 0, helpers: 0, idle: 1), "1 idle")
    }

    func testHelpersArePlural() {
        XCTAssertEqual(DashboardRules.workingLine(helpers: 1, idle: 2), "incl. 1 helper · 2 idle")
        XCTAssertEqual(DashboardRules.workingLine(helpers: 0, idle: 0), "0 idle")
        XCTAssertEqual(DashboardRules.workingLine(helpers: 3, idle: 1), "incl. 3 helpers · 1 idle")
    }

    func testSpendIsADashWhileUnavailable() {
        var figures = FleetFigures()
        figures.costUsd = 253
        figures.costUsdHour = 60
        let spend = DashboardRules.spend(figures)
        XCTAssertEqual(spend.value, "—")
        XCTAssertEqual(spend.line, "still counting")
        XCTAssertTrue(spend.empty)
        XCTAssertEqual(spend.bars, [])
    }

    func testSpendWhileCountingKeepsTheFigure() {
        var section = SpendSection(available: true, todayUsd: 31.8, todayTurns: 820, days: [])
        section.counting = true
        let spend = DashboardRules.spend(FleetFigures(), section: section)
        XCTAssertEqual(spend.value, "$31.80")
        XCTAssertEqual(spend.line, "still counting")
    }

    func testTheSpendTileSaysItIsStillCounting() {
        func cell(_ section: SpendSection) -> DashboardDense.Cell {
            DashboardDense.cells(waiting: 0, elsewhere: 0, anyWaiting: false, sessions: 0,
                                 helpers: 0, review: 0,
                                 spend: DashboardRules.spend(FleetFigures(), section: section),
                                 gauges: [], narrowed: false)[3]
        }
        XCTAssertEqual(cell(SpendSection()).value, "—")
        XCTAssertEqual(cell(SpendSection()).subtitle, "still counting")
        var section = SpendSection(available: true, todayUsd: 3, todayTurns: 9, days: [])
        section.counting = true
        XCTAssertEqual(cell(section).value, "$3.00")
        XCTAssertEqual(cell(section).subtitle, "still counting")
        section.counting = false
        XCTAssertEqual(cell(section).subtitle, "today")
    }

    func testSpendNobodyCouldPriceIsADashNotTheLiveTotal() {
        var figures = FleetFigures()
        figures.costUsd = 0.78
        let section = SpendSection(available: true, todayUsd: nil, todayTurns: 4, days: [])
        let spend = DashboardRules.spend(figures, section: section)
        XCTAssertEqual(spend.value, "—")
        XCTAssertEqual(spend.line, "not priced · 4 turns")
    }

    func testSpendTodayAtApiPrices() {
        let days = [8.74, 34.21, 125.17, 383.59, 469.23].enumerated().map {
            SpendSection.Day(day: "2026-12-0\($0.offset + 2)", costUsd: $0.element)
        }
        let section = SpendSection(available: true, todayUsd: 469.23, todayTurns: 7302, days: days)
        var figures = FleetFigures()
        figures.costUsd = 0.78
        let spend = DashboardRules.spend(figures, section: section)
        XCTAssertEqual(spend.value, "$469")
        XCTAssertEqual(spend.line, "API-priced · 7.3k turns")
        XCTAssertEqual(spend.bars, [8.74, 34.21, 125.17, 383.59, 469.23])
        let small = SpendSection(available: true, todayUsd: 31.834, todayTurns: 820, days: [])
        XCTAssertEqual(DashboardRules.spend(FleetFigures(), section: small).value, "$31.83")
        XCTAssertEqual(DashboardRules.spend(FleetFigures(), section: small).line,
                       "API-priced · 820 turns")
    }

    func testMoney() {
        XCTAssertEqual(DashboardRules.money(100), "$100")
        XCTAssertEqual(DashboardRules.money(99.999), "$100.00")
        XCTAssertEqual(DashboardRules.money(0), "$0.00")
        XCTAssertEqual(DashboardRules.money(1234.6), "$1235")
    }

    func testSpendSectionDecodesTolerantly() throws {
        let empty = try JSONDecoder().decode(SpendSection.self, from: Data("{}".utf8))
        XCTAssertFalse(empty.available)
        XCTAssertNil(empty.todayUsd)
        XCTAssertFalse(empty.counting)
        let counting = try JSONDecoder().decode(
            SpendSection.self, from: Data(#"{"available": true, "counting": true}"#.utf8))
        XCTAssertTrue(counting.counting)
        let full = try JSONDecoder().decode(SpendSection.self, from: Data("""
        {"available": true, "today_usd": 469.23, "today_turns": 7302,
         "days": [{"day": "2026-12-06", "cost_usd": 469.23}, {"day": "x"}], "priced": "api"}
        """.utf8))
        XCTAssertEqual(full.todayTurns, 7302)
        XCTAssertEqual(full.days.map(\.costUsd), [469.23, 0])
        XCTAssertEqual(full.priced, "api")
    }

    func testIconTone() {
        XCTAssertEqual(DashboardRules.tone(warn: true, empty: true), .warn)
        XCTAssertEqual(DashboardRules.tone(warn: false, empty: true), .empty)
        XCTAssertEqual(DashboardRules.tone(warn: false, empty: false), .normal)
    }

    // MARK: - the machine panel

    private func sample(_ ts: Double, cpu: Int? = 40, ram: Int? = 50, ping: Int? = 10,
                        online: Bool = true, bat: Int? = nil, source: String = "") -> VitalsHistory.Sample {
        VitalsHistory.Sample(ts: ts, cpuPct: cpu, ramPct: ram, pingMs: online ? ping : nil,
                             online: online, percent: bat, source: source)
    }

    func testFewerThanTwoSamplesIsCollecting() {
        XCTAssertTrue(MachineChartRules.collecting(VitalsHistory()))
        XCTAssertTrue(MachineChartRules.collecting(VitalsHistory(samples: [sample(0)])))
        XCTAssertFalse(MachineChartRules.collecting(VitalsHistory(samples: [sample(0), sample(15)])))
        XCTAssertEqual(MachineChartRules.series(VitalsHistory()), [])
    }

    func testSeriesNotesPeakLowAndOffline() {
        let samples = [
            sample(0, cpu: 46, ram: 58, ping: 6, bat: 96, source: "battery"),
            sample(15, cpu: 92, ram: 60, ping: 41, bat: 81, source: "battery"),
            sample(30, online: false, bat: 82, source: "ac"),
            sample(45, online: false, bat: 83, source: "ac"),
            sample(60, cpu: 70, ram: 68, ping: 5, bat: 95, source: "ac"),
        ]
        let series = MachineChartRules.series(VitalsHistory(samples: samples))
        XCTAssertEqual(series.map(\.label), ["cpu", "gpu", "ram", "net round trip", "battery",
                                                "chip (hottest)"])
        XCTAssertEqual(series.map(\.now), ["70%", "—", "68%", "5 ms", "95%", "—"])
        XCTAssertEqual(series[0].note, "peak 92%")
        XCTAssertEqual(series[1].note, "—")
        XCTAssertEqual(series[2].note, "peak 68%")
        XCTAssertEqual(series[3].note, "peak 41 ms · offline 1m")
        XCTAssertEqual(series[4].note, "low 81% · on power")
        XCTAssertEqual(series[0].threshold, 85)
        XCTAssertNil(series[3].threshold)
        // The offline stretch is a gap in the net line and nowhere else.
        XCTAssertEqual(series[3].runs.count, 2)
        XCTAssertEqual(series[3].gaps.count, 1)
        XCTAssertEqual(series[0].gaps, [])
    }

    func testOfflineNowAndNoBattery() {
        let series = MachineChartRules.series(VitalsHistory(samples: [
            sample(0), sample(15, online: false)]))
        XCTAssertEqual(series[3].now, "offline")
        XCTAssertEqual(series[3].note, "peak 10 ms · offline 1m")
        XCTAssertEqual(series[4].now, "—")
        XCTAssertEqual(series[4].note, "no battery")
        XCTAssertEqual(series[4].runs, [])
    }

    func testTheGpuChartReadsTheGpuSamples() {
        let series = MachineChartRules.series(VitalsHistory(samples: [
            VitalsHistory.Sample(ts: 0, cpuPct: 10, gpuPct: 30, ramPct: 50, pingMs: 10),
            VitalsHistory.Sample(ts: 15, cpuPct: 10, gpuPct: 60, ramPct: 50, pingMs: 10)]))
        XCTAssertEqual(series[1].label, "gpu")
        XCTAssertEqual(series[1].now, "60%")
        XCTAssertEqual(series[1].note, "peak 60%")
        XCTAssertEqual(series[1].runs.flatMap { $0 }.map(\.y), [30, 60])
    }

    private func sensors(_ ts: Double, chip: Int?, fans: [Int?]) -> VitalsHistory.Sample {
        VitalsHistory.Sample(ts: ts, chipC: chip, fanRpm: fans)
    }

    func testTheChipAndFanRowsSayTheirWords() {
        let series = MachineChartRules.series(VitalsHistory(samples: [
            sensors(0, chip: 68, fans: [1200, 900]), sensors(15, chip: 98, fans: [0, nil])]))
        XCTAssertEqual(series.map(\.label).suffix(3), ["chip (hottest)", "fan 1", "fan 2"])
        XCTAssertEqual(series.map(\.now).suffix(3), ["98 °C", "off", "—"])
        XCTAssertEqual(series[5].spoken, "hottest chip sensor")
        XCTAssertEqual(series[5].top, 110)
        XCTAssertNil(series[5].threshold)
        XCTAssertNil(series[6].threshold)
        XCTAssertEqual(series[6].spoken, "fan 1")
        XCTAssertEqual(series[6].top, 1320, accuracy: 0.001)
        XCTAssertEqual(series[7].top, 1000)
        XCTAssertEqual(series[5].note, "peak 98 °C")
        let running = MachineChartRules.series(VitalsHistory(samples: [
            sensors(0, chip: 1, fans: [4950]), sensors(15, chip: 1, fans: [4950])]))
        XCTAssertEqual(running.last?.now, "4950 rpm")
    }

    func testNoFanRowsWithoutFans() {
        let series = MachineChartRules.series(VitalsHistory(samples: [
            sensors(0, chip: 50, fans: []), sensors(15, chip: 50, fans: [])]))
        XCTAssertFalse(series.contains { $0.label.hasPrefix("fan") })
    }

    func testAMissedNewestFanReadingIsADash() {
        let series = MachineChartRules.series(VitalsHistory(samples: [
            sensors(0, chip: 50, fans: [3000, 3100]), sensors(15, chip: nil, fans: [])]))
        XCTAssertEqual(series.map(\.now).suffix(3), ["—", "—", "—"])
        XCTAssertEqual(series.last?.label, "fan 2")
    }

    func testTheTwoColumnsAreFixed() {
        let series = MachineChartRules.series(VitalsHistory(samples: [
            sensors(0, chip: 50, fans: [1, 2]), sensors(15, chip: 50, fans: [1, 2])]))
        let split = MachineChartRules.columns(series)
        XCTAssertEqual(split.left.map(\.label), ["cpu", "gpu", "ram", "chip (hottest)"])
        XCTAssertEqual(split.right.map(\.label), ["net round trip", "battery", "fan 1", "fan 2"])
    }

    func testTheSensorKeysDecodeTolerantly() throws {
        func decode(_ json: String) throws -> VitalsHistory.Sample {
            try JSONDecoder().decode(VitalsHistory.Sample.self, from: Data(json.utf8))
        }
        let full = try decode(#"{"ts": 1, "chip_c": 71, "fan_rpm": [4950, null]}"#)
        XCTAssertEqual(full.chipC, 71)
        XCTAssertEqual(full.fanRpm, [4950, nil])
        for json in [#"{"ts": 1}"#, #"{"ts": 1, "chip_c": null, "fan_rpm": null}"#,
                     #"{"ts": 1, "chip_c": "hot", "fan_rpm": "fast"}"#] {
            let sample = try decode(json)
            XCTAssertNil(sample.chipC, json)
            XCTAssertEqual(sample.fanRpm, [], json)
            XCTAssertEqual(sample.ts, 1, json)
        }
    }

    func testRunsBreakOnNilAndOnALongSilence() {
        let x = { (t: Double) in t }
        let runs = MachineChartRules.runs([1, 2, nil, 4, 5, 6], ts: [0, 15, 30, 45, 60, 600],
                                          x: x, breakAfter: 45)
        XCTAssertEqual(runs.map { $0.map(\.y) }, [[1, 2], [4, 5], [6]])
    }

    func testOfflineGapsWidenByHalfAnInterval() {
        let samples = [sample(0), sample(15, online: false), sample(30, online: false),
                       sample(45)]
        let gaps = MachineChartRules.offlineGaps(samples, x: { $0 }, interval: 15)
        XCTAssertEqual(gaps, [7.5...37.5])
    }

    func testAboveSplitsAtTheThresholdCrossings() {
        typealias P = MachineChartRules.Point
        let run = [P(x: 0, y: 80), P(x: 1, y: 90), P(x: 2, y: 90), P(x: 3, y: 80)]
        let hot = MachineChartRules.above(run, threshold: 85)
        XCTAssertEqual(hot, [[P(x: 0.5, y: 85), P(x: 1, y: 90), P(x: 2, y: 90), P(x: 2.5, y: 85)]])
        XCTAssertEqual(MachineChartRules.above([P(x: 0, y: 10), P(x: 1, y: 20)], threshold: 85), [])
        // Starts above and stays: the whole run.
        XCTAssertEqual(MachineChartRules.above([P(x: 0, y: 90), P(x: 1, y: 95)], threshold: 85).count, 1)
    }

    func testTheChartReachesBackOneHourFromTheNewest() {
        let series = MachineChartRules.series(VitalsHistory(samples: [sample(1000), sample(4600)]))
        XCTAssertEqual(series[0].runs.flatMap { $0 }.map(\.x), [0, 1])
    }

    // MARK: - the limits row

    func testResetTextIsEnglishAndSaysResets() {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "Europe/Warsaw")!
        calendar.locale = Locale(identifier: "pl_PL")
        let now = calendar.date(from: DateComponents(year: 2026, month: 12, day: 6, hour: 10))!
        let later = calendar.date(from: DateComponents(year: 2026, month: 12, day: 6,
                                                       hour: 19, minute: 20))!
        let other = calendar.date(from: DateComponents(year: 2026, month: 12, day: 13, hour: 1))!
        XCTAssertEqual(UsageResetText.label(at: later, now: now, calendar: calendar), "resets 19:20")
        XCTAssertEqual(UsageResetText.label(at: other, now: now, calendar: calendar),
                       "resets 13 Dec, 01:00")
    }

    /// The working figure counts the listed rows' running ones only, so it
    /// cannot exceed what the live-fleet panel shows.
    func testWorkingCountIsTheListedRunningRows() {
        XCTAssertEqual(DashboardRules.workingCount([]), 0)
        XCTAssertEqual(DashboardRules.workingCount([.running, .waiting, .sleeping, .running]), 2)
        XCTAssertEqual(DashboardRules.workingCount([.waiting, .sleeping]), 0)
        // Helpers count towards working, a waiting lead's included.
        XCTAssertEqual(DashboardRules.workingCount([.running, .waiting], helpers: [2, 1]), 4)
        XCTAssertEqual(DashboardRules.workingCount([.sleeping], helpers: [-3]), 0)
    }

    // MARK: - Lead Agents panel

    func testMissionCountWords() {
        XCTAssertEqual(DashboardRules.missionCount(0), "none open")
        XCTAssertEqual(DashboardRules.missionCount(1), "1 active")
        XCTAssertEqual(DashboardRules.missionCount(4), "4 active")
    }

    func testMissionLineStripsThePrefixAndFallsBack() {
        XCTAssertEqual(DashboardRules.missionLine(title: "[Lead]: Simplify chat tool display",
                                                  activity: "busy"),
                       "Simplify chat tool display")
        XCTAssertEqual(DashboardRules.missionLine(title: "Lead Agents - Ready", activity: "idle"),
                       "waiting for a message")
        XCTAssertEqual(DashboardRules.missionLine(title: "", activity: "busy"),
                       "working on a request")
        XCTAssertEqual(DashboardRules.missionLine(title: "Audit the board", activity: "idle"),
                       "Audit the board")
    }

    func testMissionLineTakesTheLeadFaceOff() {
        XCTAssertEqual(DashboardRules.missionLine(title: "LA Alpha: Fix the map",
                                                  activity: "busy"),
                       "Fix the map")
        XCTAssertEqual(DashboardRules.missionLine(title: "LA Alpha", activity: "idle"),
                       "waiting for a message")
        XCTAssertEqual(DashboardRules.missionLine(title: "LA Alpha", activity: "busy"),
                       "working on a request")
        // A name of the person's own that merely starts "LA " is kept.
        XCTAssertEqual(DashboardRules.missionLine(title: "LA traffic report",
                                                  activity: "idle"),
                       "LA traffic report")
    }

    func testMissionTabNamesMainAndExtraTabs() {
        let tabs = [MissionTab(id: "a", sessionId: "s2"),
                    MissionTab(id: "b", sessionId: "s3", name: "review")]
        XCTAssertEqual(DashboardRules.missionTab(sessionId: "s1", mainSessionId: "s1",
                                                 mainName: "", tabs: tabs), "main")
        XCTAssertEqual(DashboardRules.missionTab(sessionId: "s1", mainSessionId: "s1",
                                                 mainName: "chief", tabs: tabs), "chief")
        XCTAssertEqual(DashboardRules.missionTab(sessionId: "s2", mainSessionId: "s1",
                                                 mainName: "", tabs: tabs), "tab 2")
        XCTAssertEqual(DashboardRules.missionTab(sessionId: "s3", mainSessionId: "s1",
                                                 mainName: "", tabs: tabs), "review")
    }
}
