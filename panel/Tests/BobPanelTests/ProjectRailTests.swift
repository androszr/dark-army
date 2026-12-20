import XCTest
@testable import BobPanel

/// The project rail's pure rules: tile order and numbers, the monogram, the
/// two press verbs, the ALL tile and the Fleet tab it turns to.
final class ProjectRailTests: XCTestCase {
    private let onBoard = [
        BoardProject(name: "bob-public-staging", root: "/c/bob-public-staging"),
        BoardProject(name: "dark-army", root: "/c/dark-army"),
        BoardProject(name: "model-trains", root: "/c/model-trains"),
        BoardProject(name: "stock-follow", root: "/c/stock-follow"),
    ]

    func testTilesKeepTheListOrderWhateverIsHappening() {
        // model-trains needs you and dark-army is busiest; neither moves.
        let tiles = ProjectRailRules.tiles(
            onBoard: onBoard, waiting: ["model-trains"],
            working: ["dark-army", "dark-army", "bob-public-staging"], selected: [])
        XCTAssertEqual(tiles.map(\.name),
                       ["bob-public-staging", "dark-army", "model-trains", "stock-follow"])
        XCTAssertEqual(tiles.map(\.number), [1, 2, 3, 4])
        XCTAssertEqual(tiles[2].needsYou, 1)
        XCTAssertEqual(tiles[1].working, 2)
        XCTAssertEqual(tiles[3].working, 0)
    }

    func testNumbersStopAtNineAndNamesAreUnique() {
        var many = (0..<12).map { BoardProject(name: "p\($0)", root: "/c/p\($0)") }
        many.append(BoardProject(name: "p0", root: "/elsewhere/p0"))
        many.append(BoardProject(name: "", root: "/c/nameless"))
        let tiles = ProjectRailRules.tiles(onBoard: many, waiting: [], working: [], selected: ["p3"])
        XCTAssertEqual(tiles.count, 12)
        XCTAssertEqual(tiles.compactMap(\.number), Array(1...9))
        XCTAssertNil(tiles[9].number)
        XCTAssertEqual(tiles.filter(\.selected).map(\.name), ["p3"])
    }

    func testMonogram() {
        XCTAssertEqual(ProjectRailRules.monogram("dark-army"), "DA")
        XCTAssertEqual(ProjectRailRules.monogram("bob-public-staging"), "BP")
        XCTAssertEqual(ProjectRailRules.monogram("fit_app"), "FA")
        XCTAssertEqual(ProjectRailRules.monogram("jar"), "JA")
        XCTAssertEqual(ProjectRailRules.monogram("x"), "X")
    }

    func testSoloShowsOneAndASecondSoloGoesBackToAll() {
        XCTAssertEqual(ProjectRailRules.selection(after: .solo, on: "a", current: []), ["a"])
        XCTAssertEqual(ProjectRailRules.selection(after: .solo, on: "a", current: ["b", "c"]), ["a"])
        XCTAssertEqual(ProjectRailRules.selection(after: .solo, on: "a", current: ["a"]), [])
        XCTAssertEqual(ProjectRailRules.selection(after: .solo, on: "a", current: ["a", "b"]), ["a"])
    }

    func testToggleAddsAndRemoves() {
        XCTAssertEqual(ProjectRailRules.selection(after: .toggle, on: "a", current: []), ["a"])
        XCTAssertEqual(ProjectRailRules.selection(after: .toggle, on: "b", current: ["a"]), ["a", "b"])
        XCTAssertEqual(ProjectRailRules.selection(after: .toggle, on: "a", current: ["a", "b"]), ["b"])
        XCTAssertEqual(ProjectRailRules.selection(after: .toggle, on: "a", current: ["a"]), [])
    }

    func testAllIsLitWhenNothingNarrowsOrEverythingIsChosen() {
        let names = onBoard.map(\.name)
        XCTAssertTrue(ProjectRailRules.allLit(selected: [], names: names))
        XCTAssertTrue(ProjectRailRules.allLit(selected: Set(names), names: names))
        XCTAssertFalse(ProjectRailRules.allLit(selected: ["dark-army"], names: names))
    }

    func testFleetFollowsOnlyASingleChoiceItHasATabFor() {
        let tabs: [ProjectTab] = [.project("dark-army"), .project("model-trains")]
        XCTAssertEqual(ProjectRailRules.fleetTab(for: ["dark-army"], in: tabs), .project("dark-army"))
        XCTAssertNil(ProjectRailRules.fleetTab(for: ["stock-follow"], in: tabs))
        XCTAssertNil(ProjectRailRules.fleetTab(for: ["dark-army", "model-trains"], in: tabs))
        XCTAssertNil(ProjectRailRules.fleetTab(for: [], in: tabs))
    }

    func testSpokenNamesStateAndSelection() {
        let tile = ProjectRailRules.Tile(name: "model-trains", root: "/c/mt", monogram: "MT",
                                         working: 2, needsYou: 1, selected: true, number: 3)
        XCTAssertEqual(ProjectRailRules.spoken(tile), "model-trains, 1 needs you, 2 working, shown")
    }
}

/// The rail is the window's project: what Terminals, Reports, History and
/// Review turn to when it changes.
final class ProjectRailFollowTests: XCTestCase {
    private let projects = [
        BoardProject(name: "dark-army", root: "/c/dark-army"),
        BoardProject(name: "model-trains", root: "/c/model-trains"),
    ]

    func testOneProjectTurnsEveryViewThatCanShowIt() {
        let f = ProjectRailRules.follow(selected: ["model-trains"], projects: projects,
                                        terminalProjects: ["dark-army", "model-trains"])
        XCTAssertEqual(f, .init(terminalsProject: "model-trains", reportsProject: "model-trains",
                                historyRoot: "/c/model-trains"))
    }

    func testAViewThatCannotShowTheProjectStaysPut() {
        let f = ProjectRailRules.follow(selected: ["model-trains"], projects: projects,
                                        terminalProjects: ["dark-army"])
        XCTAssertNil(f.terminalsProject)
        XCTAssertEqual(f.reportsProject, "model-trains")
        XCTAssertEqual(f.historyRoot, "/c/model-trains")
    }

    func testAllGoesBackToAllWhereAViewHasOne() {
        let f = ProjectRailRules.follow(selected: [], projects: projects,
                                        terminalProjects: ["dark-army"])
        XCTAssertEqual(f, .init(reportsProject: "", historyRoot: ""))
    }

    func testSeveralLeaveEverythingBe() {
        let f = ProjectRailRules.follow(selected: ["dark-army", "model-trains"], projects: projects,
                                        terminalProjects: ["dark-army"])
        XCTAssertEqual(f, .init())
    }

    // MARK: Mission Control's tile and the scoped terminals (1 Dec 2026)

    private func entry(_ sid: String, _ project: String) -> TerminalTabs.Entry {
        TerminalTabs.Entry(sessionId: sid, project: project, cardTitle: "",
                           nickname: sid, bucket: "running", startedAt: 1)
    }

    func testTerminalsFollowTheRailsChoice() {
        let all = [entry("a", "dark-army"), entry("b", "model-trains"), entry("c", "jar")]
        XCTAssertEqual(ProjectRailRules.terminalsInScope(all, selected: []), all)
        XCTAssertEqual(ProjectRailRules.terminalsInScope(all, selected: ["jar"]).map(\.sessionId), ["c"])
        XCTAssertEqual(ProjectRailRules.terminalsInScope(all, selected: ["jar", "dark-army"])
                        .map(\.sessionId), ["a", "c"])
        XCTAssertEqual(ProjectRailRules.terminalsInScope(all, selected: ["fit-app"]), [])
    }

    func testGitFoldersFollowTheRailsChoice() {
        let roots = ["dark-army": "/c/da", "jar": "/c/jar"]
        XCTAssertEqual(ProjectRailRules.gitRootsInScope(roots, selected: []), roots)
        XCTAssertEqual(ProjectRailRules.gitRootsInScope(roots, selected: ["jar"]), ["jar": "/c/jar"])
    }

    func testMissionTileOpensMissionControlAndASecondPressCloses() {
        let closed = ProjectRailRules.missionPress(terminalsOpen: false, missionShown: false)
        XCTAssertTrue(closed.terminalsOpen && closed.missionShown)
        // From a project's terminals it turns to Mission Control's, view kept open.
        let onProject = ProjectRailRules.missionPress(terminalsOpen: true, missionShown: false)
        XCTAssertTrue(onProject.terminalsOpen && onProject.missionShown)
        let shown = ProjectRailRules.missionPress(terminalsOpen: true, missionShown: true)
        XCTAssertFalse(shown.terminalsOpen || shown.missionShown)
    }

    /// Mission Control's question counts on its own tile, never on the
    /// project whose checkout it lives in.
    func testMissionControlsSessionsCountOnItsTileNotTheProjects() throws {
        func agent(_ id: String, _ project: String, origin: String = "") throws -> Agent {
            try JSONDecoder().decode(Agent.self, from: Data(
                #"{"session_id":"\#(id)","project":"\#(project)","origin_by":"\#(origin)"}"#.utf8))
        }
        let rows = [try agent("mc", "dark-army", origin: "mission"),
                    try agent("quiet-mc", "dark-army"),
                    try agent("work", "dark-army"),
                    try agent("other", "jar")]
        let mission = MissionSection(sessionId: "quiet-mc")
        let split = ProjectRailRules.split(rows, mission: mission)
        XCTAssertEqual(split.mission, 2)
        XCTAssertEqual(split.projects, ["dark-army", "jar"])
        let tiles = ProjectRailRules.tiles(
            onBoard: [BoardProject(name: "dark-army", root: "/a/dark-army")],
            waiting: split.projects, working: [], selected: [])
        XCTAssertEqual(tiles.first?.needsYou, 1)
    }

    /// Support Control's session counts on its own tile, never on Mission
    /// Control's, and its tile is lit only while its tab is the one shown.
    func testSupportControlCountsOnItsOwnTileAndLightsOnlyOnItsTab() throws {
        func agent(_ id: String, origin: String = "") throws -> Agent {
            try JSONDecoder().decode(Agent.self, from: Data(
                #"{"session_id":"\#(id)","project":"dark-army","origin_by":"\#(origin)"}"#.utf8))
        }
        var mission = MissionSection(sessionId: "mc")
        mission.tabs = [MissionTab(id: "t1", sessionId: "plus", alive: true),
                        MissionTab(id: "t2", sessionId: "sup", alive: true,
                                   localModel: "qwen3.8:27b", support: true)]
        let rows = [try agent("mc"), try agent("plus", origin: "mission"),
                    try agent("sup", origin: "mission"), try agent("work")]
        let split = ProjectRailRules.split(rows, mission: mission)
        XCTAssertEqual(split.support, 1)
        XCTAssertEqual(split.mission, 2)
        XCTAssertEqual(split.projects, ["dark-army"])
        XCTAssertEqual(ProjectRailRules.supportTab(in: mission)?.id, "t2")
        XCTAssertTrue(ProjectRailRules.supportShown(missionShown: true, selected: "t2", mission: mission))
        XCTAssertFalse(ProjectRailRules.supportShown(missionShown: true, selected: "", mission: mission))
        XCTAssertFalse(ProjectRailRules.supportShown(missionShown: false, selected: "t2", mission: mission))
        // Support Control's strip holds its own tabs; Mission Control's never does.
        XCTAssertEqual(ProjectRailRules.stripIds(selected: "t2", mission: mission), ["t2"])
        XCTAssertFalse(ProjectRailRules.stripIds(selected: "", mission: mission).contains("t2"))
        XCTAssertEqual(ProjectRailRules.stripIds(selected: "", mission: mission).first, "")
        let tab = try JSONDecoder().decode(MissionTab.self, from: Data(#"{"id":"x","support":true}"#.utf8))
        XCTAssertTrue(tab.support)
        let old = try JSONDecoder().decode(MissionTab.self, from: Data(#"{"id":"x"}"#.utf8))
        XCTAssertFalse(old.support)
    }
}
