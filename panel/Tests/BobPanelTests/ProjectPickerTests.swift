import XCTest
@testable import BobPanel

/// The project picker's pure rules: grouping, ordering, the prompt's scope
/// words and the solo verb on `BoardState`.
final class ProjectPickerTests: XCTestCase {
    private let onBoard = [
        BoardProject(name: "bob-public-staging", root: "/c/bob-public-staging"),
        BoardProject(name: "dark-army", root: "/c/dark-army"),
        BoardProject(name: "model-trains", root: "/c/model-trains"),
        BoardProject(name: "stock-follow", root: "/c/stock-follow"),
    ]
    private let hidden = [
        BoardProject(name: "arpg-web", root: "/c/arpg-web"),
        BoardProject(name: "fit-app", root: "/c/fit-app"),
    ]

    private func groups(query: String = "", selected: Set<String> = []) -> ProjectPickerRules.Groups {
        ProjectPickerRules.groups(
            onBoard: onBoard, hidden: hidden,
            waiting: ["model-trains"],
            working: ["dark-army", "dark-army", "bob-public-staging"],
            cardProjects: ["stock-follow", "stock-follow", "fit-app"],
            selected: selected, query: query)
    }

    @MainActor
    func testActiveRowsPutTheOneWaitingOnYouFirstThenTheBusiest() throws {
        // A Lead's work marks no project: only the card agent's does.
        let snapshot = try JSONDecoder().decode(Snapshot.self, from: Data(#"""
        {"board": {"projects": [{"name": "dark-army", "root": "/c/dark-army"},
                                {"name": "model-trains", "root": "/c/model-trains"}]},
         "mission": {"available": true, "session_id": "lead"},
         "agents": {"running": [{"session_id": "lead", "project": "dark-army", "subagents": 1},
                                {"session_id": "c", "project": "model-trains",
                                 "origin_by": "card-start"}]}}
        """#.utf8))
        let shown = ProjectPickerView.groups(snapshot: snapshot, selected: [], query: "")
        XCTAssertEqual(shown.active.map(\.name), ["model-trains"])

        let g = groups()
        XCTAssertEqual(g.active.map(\.name), ["model-trains", "dark-army", "bob-public-staging"])
        XCTAssertEqual(g.active.first?.needsYou, 1)
        XCTAssertEqual(g.active[1].working, 2)
        XCTAssertEqual(g.quiet.map(\.name), ["stock-follow"])
        XCTAssertEqual(g.quiet.first?.cards, 2)
        XCTAssertEqual(g.hidden.map(\.name), ["arpg-web", "fit-app"])
    }

    func testNumberedRowsAreActiveThenQuietCappedAtNine() {
        XCTAssertEqual(groups().numbered.map(\.name),
                       ["model-trains", "dark-army", "bob-public-staging", "stock-follow"])
        let many = (0..<12).map { BoardProject(name: "p\($0)", root: "/c/p\($0)") }
        let g = ProjectPickerRules.groups(onBoard: many, hidden: [], waiting: [], working: [],
                                          cardProjects: [], selected: [], query: "")
        XCTAssertEqual(g.numbered.count, 9)
    }

    func testQueryFiltersEveryGroupCaseInsensitively() {
        let g = groups(query: "ARMY")
        XCTAssertEqual(g.active.map(\.name), ["dark-army"])
        XCTAssertTrue(g.quiet.isEmpty)
        XCTAssertTrue(g.hidden.isEmpty)
        XCTAssertEqual(groups(query: "fit").hidden.map(\.name), ["fit-app"])
        XCTAssertTrue(groups(query: "zzz").isEmpty)
    }

    func testTickedFollowsTheSelection() {
        let g = groups(selected: ["dark-army"])
        XCTAssertEqual(g.active.filter(\.ticked).map(\.name), ["dark-army"])
    }

    func testScopeWords() {
        let names = onBoard.map(\.name)
        XCTAssertEqual(ProjectPickerRules.scope(selected: [], allNames: names), "all")
        XCTAssertEqual(ProjectPickerRules.scope(selected: Set(names), allNames: names), "all")
        XCTAssertEqual(ProjectPickerRules.scope(selected: ["dark-army"], allNames: names), "dark-army")
        XCTAssertEqual(ProjectPickerRules.scope(selected: ["model-trains", "dark-army"], allNames: names),
                       "{dark-army,model-trains}")
        XCTAssertEqual(ProjectPickerRules.scope(selected: ["model-trains", "dark-army", "stock-follow"],
                                                allNames: names),
                       "{dark-army,model-trains,+1}")
    }

    func testStateWords() {
        let g = groups()
        XCTAssertEqual(ProjectPickerRules.stateWords(g.active[0]), "1 needs you")
        XCTAssertEqual(ProjectPickerRules.stateWords(g.active[1]), "2 working")
        XCTAssertEqual(ProjectPickerRules.stateWords(g.quiet[0]), "2 cards")
        XCTAssertNil(ProjectPickerRules.stateWords(.init(name: "x", root: "/x")))
    }

    func testBoardNameIsTheFolderName() {
        XCTAssertEqual(ProjectPickerRules.boardName(forRoot: "/Users/me/Code/new-thing/"), "new-thing")
        XCTAssertEqual(ProjectPickerRules.boardName(forRoot: "/Users/me/Code/new-thing"), "new-thing")
    }

    @MainActor
    func testSoloReplacesTheSelectionAndPersists() throws {
        let original = PanelPlacement.root
        let temp = FileManager.default.temporaryDirectory
            .appendingPathComponent("bob-picker-tests-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: temp, withIntermediateDirectories: true)
        PanelPlacement.root = temp
        defer {
            PanelPlacement.root = original
            try? FileManager.default.removeItem(at: temp)
        }
        let board = BoardState()
        board.toggleProjectFilter("a")
        board.toggleProjectFilter("b")
        board.soloProjectFilter("c")
        XCTAssertEqual(board.projectFilter, ["c"])
        XCTAssertEqual(BoardState().projectFilter, ["c"], "the solo choice is saved")
    }
}
