import Combine
import XCTest
@testable import BobPanel

/// The folds and caches `plans/2026-12-05-panel-redraw-speed.md` moved off
/// `PanelView`'s body: each gives the answer the old per-body code gave, is
/// hit on unchanged inputs and misses on a changed one.
@MainActor
final class PanelRedrawSpeedTests: XCTestCase {
    private func agent(_ id: String, project: String = "p", origin: String = "",
                       started: Double = 1, helpers: Int = 0) throws -> Agent {
        let json = #"{"session_id":"\#(id)","project":"\#(project)","origin_by":"\#(origin)","started_at":\#(started),"subagents":\#(helpers)}"#
        return try JSONDecoder().decode(Agent.self, from: Data(json.utf8))
    }

    private func report(_ path: String, project: String, title: String = "",
                        at: Double = 1) throws -> ScoutReportRow {
        let json = #"{"path":"\#(path)","project":"\#(project)","title":"\#(title)","written_at":\#(at)}"#
        return try JSONDecoder().decode(ScoutReportRow.self, from: Data(json.utf8))
    }

    // MARK: Reports

    func testReportsRowsMatchTheOldPerBodyFold() throws {
        let page = ReportsPageState()
        var index = ScoutReportIndex()
        index.rows = [try report("/a", project: "x", title: "alpha", at: 1),
                      try report("/b", project: "y", title: "beta", at: 3),
                      try report("/c", project: "x", title: "gamma", at: 2)]
        page.index = index
        page.project = "x"
        let sort = ScoutReportSort.newest.rawValue
        let old = ScoutReportSort.named(sort)
            .sorted(ScoutReportsPane.visible(index, search: "", project: "x", hits: ScoutReportIndex()))
        XCTAssertEqual(page.shown(sortRaw: sort).map(\.path), old.map(\.path))
        XCTAssertEqual(page.lines(sortRaw: sort).map(\.id), ["/c", "/a"])
        XCTAssertEqual(page.lines(sortRaw: sort).map(\.dateLine), old.map(\.dateLine))
    }

    func testReportsFoldsHitOnUnchangedInputsAndMissOnAChange() throws {
        let page = ReportsPageState()
        var index = ScoutReportIndex()
        index.rows = [try report("/a", project: "x"), try report("/b", project: "y")]
        page.index = index
        let sort = "newest"
        _ = page.lines(sortRaw: sort)
        _ = page.lines(sortRaw: sort)
        _ = page.shown(sortRaw: sort)
        _ = page.visible()
        XCTAssertEqual(page.visibleFolds, 1)
        XCTAssertEqual(page.rowFolds, 1)
        // A new order re-sorts but does not re-merge.
        _ = page.lines(sortRaw: "oldest")
        XCTAssertEqual(page.visibleFolds, 1)
        XCTAssertEqual(page.rowFolds, 2)
        // A project, a search and a new index each re-merge.
        page.project = "x"
        XCTAssertEqual(page.visible().map(\.path), ["/a"])
        XCTAssertEqual(page.visibleFolds, 2)
        page.search = "zzzzz"
        XCTAssertTrue(page.visible().isEmpty)
        XCTAssertEqual(page.visibleFolds, 3)
        page.search = ""
        page.index = ScoutReportIndex()
        XCTAssertTrue(page.visible().isEmpty)
        XCTAssertEqual(page.visibleFolds, 4)
        // The hits count too.
        var hits = ScoutReportIndex()
        hits.query = "q"
        hits.rows = [try report("/h", project: "x")]
        let before = page.visibleFolds
        page.hits = hits
        _ = page.visible()
        XCTAssertEqual(page.visibleFolds, before + 1)
    }

    func testReportsCountsAreOnePassAndMatchTheFilter() throws {
        let page = ReportsPageState()
        var index = ScoutReportIndex()
        index.rows = [try report("/a", project: "x"), try report("/b", project: "y"),
                      try report("/c", project: "x")]
        page.index = index
        let counts = page.counts()
        XCTAssertEqual(counts.all, 3)
        XCTAssertEqual(counts.projects, index.projects)
        for name in index.projects {
            XCTAssertEqual(counts.perProject[name], index.rows.filter { $0.project == name }.count)
        }
        _ = page.counts()
        page.search = "typing"          // the rail's counts do not read the search
        _ = page.counts()
        XCTAssertEqual(page.countFolds, 1)
        index.rows.append(try report("/d", project: "y"))
        page.index = index
        XCTAssertEqual(page.counts().perProject["y"], 2)
        XCTAssertEqual(page.countFolds, 2)
    }

    // MARK: Fleet

    /// No Team agent is on any list of project work, helpers or not.
    func testFleetFoldLeavesMissionOutAndGroupsByProject() throws {
        var agents = Agents()
        agents.running = [try agent("s2", project: "b", started: 5, helpers: 1),
                          try agent("s1", project: "a", started: 1),
                          try agent("mc", project: "a", helpers: 1),
                          try agent("viaOrigin", project: "a", origin: "mission", helpers: 2),
                          try agent("chief", project: "a", helpers: 1),
                          try agent("card", project: "a", origin: "card-start", started: 4, helpers: 1),
                          try agent("merge", project: "b", origin: "card-review-merge", started: 6)]
        agents.waiting = [try agent("s3", project: "a", started: 3),
                          try agent("support", project: "a", helpers: 1)]
        agents.sleeping = [try agent("delivery", project: "a", helpers: 1),
                           try agent("scout", project: "a", helpers: 1)]
        agents.finished = [try agent("f1", project: "c"),
                           try agent("ended", project: "c", origin: "mission", helpers: 1)]
        agents.abandoned = [try agent("left", project: "c", origin: "mission", helpers: 1)]
        let team = ["mc", "viaOrigin", "chief", "support", "delivery", "scout", "ended", "left"]
        let fold = FleetFold.build(agents: agents, missionSessionId: "mc",
                                   missionTabIds: ["chief", "support", "delivery", "scout"])
        XCTAssertEqual(fold.live.map(\.agent.sessionId), ["s3", "s2", "s1", "card", "merge"])
        XCTAssertEqual(fold.rows(.sleeping).map(\.agent.sessionId), [])
        XCTAssertEqual(fold.rows(.finished).map(\.agent.sessionId), ["f1"])
        XCTAssertEqual(fold.rows(.abandoned).map(\.agent.sessionId), [])
        XCTAssertEqual(fold.gridByProject["a"]?.map(\.agent.sessionId), ["s1", "s3", "card"])
        XCTAssertEqual(fold.liveProjectNames, ["a", "b"])
        XCTAssertEqual(fold.projectTabs, [.project("a"), .project("b"), .project("c")])
        XCTAssertEqual(fold.tabCounts[.project("a")], 3)
        XCTAssertEqual(fold.tabCounts[.project("c")], 0)
        func check(_ projects: Set<String>) {
            let groups = AgentsPageRules.groups(
                live: fold.live, finished: fold.rows(.finished),
                abandoned: fold.rows(.abandoned), projects: projects)
            let listed = groups.flatMap { $0.rows.map(\.agent.sessionId) }
            XCTAssertTrue(Set(listed).isDisjoint(with: team), "\(projects): \(listed)")
            let live = groups.filter { $0.section == .active || $0.section == .pilot }
            XCTAssertEqual(live.reduce(0) { $0 + $1.rows.count },
                           AgentsPageRules.inScope(fold.live, projects: projects).count)
        }
        check([])
        check(["a"])
    }

    func testFleetFoldCacheHitsOnTheSameAgentsAndMissesOnAChange() throws {
        let cache = FleetFoldCache()
        var agents = Agents()
        agents.running = [try agent("s1")]
        let mission = MissionSection()
        _ = cache.fold(agents: agents, mission: mission)
        _ = cache.fold(agents: agents, mission: mission)
        XCTAssertEqual(cache.folds, 1)
        agents.running.append(try agent("s2"))
        XCTAssertEqual(cache.fold(agents: agents, mission: mission).live.count, 2)
        XCTAssertEqual(cache.folds, 2)
        var other = mission
        other.sessionId = "s2"
        XCTAssertEqual(cache.fold(agents: agents, mission: other).live.count, 1)
        XCTAssertEqual(cache.folds, 3)
    }

    // MARK: Session cards

    func testCardsBySessionAnswersWhatCardForSessionAnswers() {
        var own = BoardCard(); own.id = "1"; own.sessionId = "s1"
        var refining = BoardCard(); refining.id = "2"; refining.refineState = "live"
        refining.refineSessionId = "s1"
        var refiningOnly = BoardCard(); refiningOnly.id = "3"; refiningOnly.refineState = "dispatching"
        refiningOnly.refineSessionId = "s2"
        var stale = BoardCard(); stale.id = "4"; stale.refineSessionId = "s3"   // not refining
        var board = Board()
        board.cards = [refining, own, refiningOnly, stale]
        let map = board.cardsBySession()
        for id in ["s1", "s2", "s3", "nobody", ""] {
            XCTAssertEqual(map[id]?.id, board.card(forSession: id)?.id, id)
        }
        XCTAssertEqual(map["s1"]?.id, "1")
    }

    func testSessionCardCacheBuildsOncePerChangeOfCards() {
        let cache = SessionCardCache()
        var card = BoardCard(); card.id = "1"; card.sessionId = "s1"
        var board = Board()
        board.cards = [card]
        _ = cache.map(for: board)
        _ = cache.map(for: board)
        XCTAssertEqual(cache.builds, 1)
        card.sessionId = "s9"
        board.cards = [card]
        XCTAssertNotNil(cache.map(for: board)["s9"])
        XCTAssertEqual(cache.builds, 2)
    }

    // MARK: Process rows

    func testProcessRowEqualityIsTheDataNotTheClosures() throws {
        let a = try agent("s1")
        let base = ProcessRow(agent: a, category: .running, selected: false,
                              attention: false, ticking: true, onSelect: {},
                              onShowCard: nil, onJump: nil, cardLine: "")
        let closures = ProcessRow(agent: a, category: .running, selected: false,
                                  attention: false, ticking: true, onSelect: { print("x") },
                                  onShowCard: nil, onJump: nil, cardLine: "")
        XCTAssertEqual(base, closures)
        var selected = base; selected.selected = true
        XCTAssertNotEqual(base, selected)
        let chip = ProcessRow(agent: a, category: .running, selected: false,
                              attention: false, ticking: true, onSelect: {},
                              onShowCard: {}, onJump: nil, cardLine: "")
        XCTAssertNotEqual(base, chip)
        XCTAssertEqual(chip, ProcessRow(agent: a, category: .running, selected: false,
                                        attention: false, ticking: true, onSelect: {},
                                        onShowCard: { print("y") }, onJump: nil, cardLine: ""))
        var titled = base; titled.cardLine = "card"
        XCTAssertNotEqual(base, titled)
        XCTAssertNotEqual(base, ProcessRow(agent: try agent("s2"), category: .running))
    }

    // MARK: The board mirror

    func testTheMirrorFollowsItsFieldsAndIgnoresTheRest() {
        let board = BoardState()
        let mirror = board.panelMirror
        var fires = 0
        let bag = mirror.objectWillChange.sink { fires += 1 }
        defer { bag.cancel() }
        board.query = "typing"
        board.query = "typing more"
        board.cardAsk = BoardCardAsk(cardId: "x", verb: .remove)
        XCTAssertEqual(fires, 0, "a search keystroke is not the window's business")
        board.searchFocused = true
        XCTAssertTrue(mirror.searchFocused)
        board.searchFocused = true
        XCTAssertEqual(fires, 1, "an unchanged value is not a change")
        board.projectFilter = ["alpha"]
        XCTAssertEqual(mirror.projectFilter, ["alpha"])
        board.switcherFocused = "card"
        XCTAssertEqual(mirror.switcherFocused, "card")
        board.compactCards = true
        XCTAssertTrue(mirror.compactCards)
        board.refusals["c"] = "no"
        XCTAssertEqual(mirror.refusals["c"], "no")
        XCTAssertEqual(fires, 5)
    }

    func testTheAgentFilterPublishesItsText() {
        let state = AgentFilterState()
        var seen: [String] = []
        let bag = state.$text.sink { seen.append($0) }
        defer { bag.cancel() }
        state.text = "ab"
        XCTAssertEqual(seen, ["", "ab"])
    }
}
