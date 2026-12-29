import XCTest
@testable import BobPanel

/// How Prep and Backlog group their cards under epics, tabled
/// (`docs/epics.md`). Every rule is a pure static over plain strings, so this
/// file is the whole decision; the phone carries a byte copy of the enum.
final class BoardEpicsTests: XCTestCase {

    private func m(_ id: String, _ epic: String = "", _ rank: Int = 0) -> BoardEpics.Member {
        BoardEpics.Member(id: id, epic: epic, rank: rank)
    }

    func testOnlyPrepAndBacklogAreGrouped() {
        XCTAssertEqual(BoardEpics.groupedRows, ["prep", "backlog"])
        XCTAssertTrue(BoardEpics.groups("prep"))
        XCTAssertTrue(BoardEpics.groups("backlog"))
        XCTAssertFalse(BoardEpics.groups("in_progress"))
        XCTAssertFalse(BoardEpics.groups("done"))
    }

    func testRankIsAPositiveNumberAndZeroOtherwise() {
        XCTAssertEqual(BoardEpics.rank("3"), 3)
        XCTAssertEqual(BoardEpics.rank(" 2 "), 2)
        XCTAssertEqual(BoardEpics.rank(""), 0)
        XCTAssertEqual(BoardEpics.rank("x"), 0)
        XCTAssertEqual(BoardEpics.rank("-4"), 0)
        XCTAssertEqual(BoardEpics.rank("0"), 0)
    }

    func testEpicsComeFirstAndEveryLooseCardGathersAtTheEnd() {
        let cards = [m("a"), m("b"), m("c", "E1", 1), m("d"), m("e", "E1", 2), m("f", "E2", 1)]
        let sections = BoardEpics.sections(cards, known: ["E1", "E2"])
        XCTAssertEqual(sections, [
            .epic(id: "E1", members: ["c", "e"]),
            .epic(id: "E2", members: ["f"]),
            .loose(["a", "b", "d"]),
        ])
        XCTAssertTrue(BoardEpics.hasEpics(sections))
        // No loose card sits between two epic headings.
        let loose = sections.indices.filter { if case .loose = sections[$0] { return true } else { return false } }
        XCTAssertEqual(loose, [sections.count - 1])
    }

    func testARowWithNoEpicIsOneLooseSectionDrawnFlat() {
        let sections = BoardEpics.sections([m("a"), m("b")], known: ["E1"])
        XCTAssertEqual(sections, [.loose(["a", "b"])])
        XCTAssertFalse(BoardEpics.hasEpics(sections))
    }

    func testTheLooseSectionFoldsOnItsOwnKeyAndSurvivesPruning() {
        let key = BoardEpics.looseKey("backlog")
        XCTAssertEqual(key, "none:backlog")
        XCTAssertTrue(BoardEpics.drawnFolded(key, folds: [key], searching: false))
        XCTAssertFalse(BoardEpics.drawnFolded(key, folds: [key], searching: true))
        XCTAssertEqual(BoardEpics.pruned([key, "gone"], known: ["E"]), [key])
    }

    /// The row arrives in the board's order — priority first — and an epic
    /// keeps it: its rank orders its starts, never its drawing.
    func testMembersKeepTheRowsPriorityOrderNotTheirRank() {
        let cards = [m("a", "E", 0), m("b", "E", 2), m("c", "E", 1), m("d", "E", 0)]
        XCTAssertEqual(BoardEpics.sections(cards, known: ["E"]),
                       [.epic(id: "E", members: ["a", "b", "c", "d"])])
    }

    func testAnUnknownEpicIdIsLoose() {
        let cards = [m("a", "gone", 1), m("b")]
        XCTAssertEqual(BoardEpics.sections(cards, known: ["E1"]), [.loose(["a", "b"])])
        XCTAssertEqual(BoardEpics.sections([], known: ["E1"]), [])
    }

    func testASearchOverridesAFold() {
        XCTAssertTrue(BoardEpics.drawnFolded("E", folds: ["E"], searching: false))
        XCTAssertFalse(BoardEpics.drawnFolded("E", folds: ["E"], searching: true))
        XCTAssertFalse(BoardEpics.drawnFolded("E", folds: [], searching: false))
    }

    func testToggledAndPrunedRoundTrip() {
        let once = BoardEpics.toggled([], "E")
        XCTAssertEqual(once, ["E"])
        XCTAssertEqual(BoardEpics.toggled(once, "E"), [])
        XCTAssertEqual(BoardEpics.pruned(["E", "gone"], known: ["E"]), ["E"])
    }

    func testEncodeAndDecodeRoundTripAndCap() {
        let folds: Set<String> = ["b", "a", "c"]
        XCTAssertEqual(BoardEpics.encode(joined: folds), "a,b,c")
        XCTAssertEqual(BoardEpics.decode(joined: "a,b,c"), folds)
        XCTAssertEqual(BoardEpics.decode(joined: ""), [])
        XCTAssertEqual(BoardEpics.decode(joined: ",a,,b"), ["a", "b"])
        let many = Set((0..<300).map { "e\($0)" })
        XCTAssertEqual(BoardEpics.decode(joined: BoardEpics.encode(joined: many)).count,
                       BoardEpics.foldCap)
        XCTAssertEqual(BoardEpics.foldCap, 200)
    }

    @MainActor
    func testHiddenEpicsAreOneFlatListAndNothingIsForgotten() {
        func card(_ id: String, _ epic: String, _ priority: String,
                  _ column: String = "prep") -> BoardCard {
            var card = BoardCard()
            card.id = id
            card.column = column
            card.project = "alpha"
            card.title = "Card \(id)"
            card.epicId = epic
            card.priority = priority
            return card
        }
        var board = Board()
        board.epics = ["e1", "e2"].map { id in
            var epic = BoardEpic()
            epic.id = id
            epic.title = "Epic \(id)"
            epic.project = "alpha"
            return epic
        }
        let done = card("d", "e1", "1", "done")
        board.cards = [card("a", "e1", "10"), card("b", "e2", "30"),
                       card("c", "", "20"), done]
        let prep = board.cards.filter { $0.column == "prep" }
            .sorted { BoardVisible.cardOrder($0, $1, column: .prep) }
        let client = DaemonClient()
        client.snapshot.board = board
        let state = BoardState()
        state.projectFilter = []
        state.query = ""
        state.epicFolds = ["e1"]
        state.renamingEpic = "e2"
        let actions = BoardCardActions(state: state, client: client)
        func plan() -> BoardRowPlan {
            let ids = state.epicIds(of: board)
            return BoardRowPlan(prep, waiting: [], epicIds: ids, grouped: !ids.isEmpty)
        }
        func named() -> String {
            BoardTileFacts(card: done, state: state, chrome: BoardChrome(board),
                           board: board).epicName
        }
        func listed() -> Bool {
            actions.menu(prep[0]).contains { $0.id == "epicMenu" }
        }
        let shown = plan().sections
        XCTAssertEqual(shown.count, 3)
        XCTAssertEqual(named(), "Epic e1")
        XCTAssertTrue(listed())

        state.setShowsEpics(false)
        XCTAssertEqual(state.epicIds(of: board), [])
        XCTAssertNil(state.renamingEpic)
        XCTAssertEqual(plan().sections, [.loose(["b", "c", "a"])])
        XCTAssertFalse(BoardView.foldedAway(
            prep[2], row: .prep, cards: prep, epicIds: state.epicIds(of: board),
            folds: state.epicFolds, searching: false))
        XCTAssertEqual(named(), "")
        XCTAssertFalse(listed())
        XCTAssertEqual(state.epicFolds, ["e1"])
        XCTAssertEqual(board.cards.map(\.epicId), ["e1", "e2", "", "e1"])

        state.setShowsEpics(true)
        XCTAssertEqual(plan().sections, shown)
        XCTAssertTrue(listed())
    }

    func testTheStageBarCountsTheWholeBoardInBoardOrder() {
        XCTAssertEqual(BoardEpics.stageRows, ["prep", "backlog", "in_progress", "done"])
        let cards: [(epic: String, row: String)] = [
            ("e", "prep"), ("e", "backlog"), ("e", "backlog"), ("e", "in_progress"),
            ("e", "done"), ("e", "done"), ("e", "done"), ("f", "done"), ("e", "deploy"),
        ]
        XCTAssertEqual(BoardEpics.stageCounts("e", cards: cards), [1, 2, 1, 3])
        XCTAssertEqual(BoardEpics.stageCounts("x", cards: cards), [0, 0, 0, 0])
    }

    func testTheTallyLineSaysDoneOfTotalAndHere() {
        XCTAssertEqual(BoardEpics.tallyLine(stages: [1, 2, 1, 3], here: 2), "3 of 7 done · 2 here")
        XCTAssertEqual(BoardEpics.tallyLine(stages: [0, 3, 0, 0], here: 3), "0 of 3 done · 3 here")
        XCTAssertEqual(BoardEpics.tallyLine(stages: [], here: -1), "0 of 0 done · 0 here")
    }

    func testStartSaysHowManyItWillStart() {
        XCTAssertEqual(BoardEpics.startWord(planned: 2, armed: false), "START 2 PLANNED")
        XCTAssertEqual(BoardEpics.startWord(planned: 2, armed: true), "CONFIRM START 2")
        XCTAssertEqual(BoardEpics.startWord(planned: -3, armed: false), "START 0 PLANNED")
        XCTAssertEqual(BoardEpics.looseTitle, "Not in an epic")
    }

    func testTheRegroupLineReadsInThreeStates() {
        var s = EpicRegroupStatus()
        XCTAssertEqual(EpicRegroupStatus.line(s), "Not regrouped yet")
        s.lastAt = 100
        s.note = "grouped 9 cards into 3 epics"
        XCTAssertEqual(EpicRegroupStatus.line(s, when: { _ in "today" }),
                       "Last regrouped today — grouped 9 cards into 3 epics")
        s.running = true
        XCTAssertEqual(EpicRegroupStatus.line(s), "Regrouping now…")
    }

    func testABadEpicDoesNotBlankTheOthers() throws {
        let json = #"{"epics":[{"id":"e1","title":"Good"},5,{"id":"e2"}],"cards":[]}"#
        let board = try JSONDecoder().decode(Board.self, from: Data(json.utf8))
        XCTAssertEqual(board.epics.map(\.id), ["e1", "e2"])
        XCTAssertEqual(board.epics[1].title, "")
        XCTAssertFalse(board.startEpicSupported)
    }
}
