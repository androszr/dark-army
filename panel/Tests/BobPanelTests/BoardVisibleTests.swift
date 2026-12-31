import XCTest
@testable import BobPanel

/// `BoardVisible.compute` — the board's one filter-and-sort pass per redraw —
/// must answer exactly what the per-row calls it replaced answered: each
/// column's cards, admitted by the project filter and the search, in
/// `cardOrder`.
@MainActor
final class BoardVisibleTests: XCTestCase {
    private func card(_ id: String, _ column: BoardColumn, project: String = "alpha",
                      title: String = "", priority: String = "",
                      position: Double = 0, createdAt: Double = 0) -> BoardCard {
        var card = BoardCard()
        card.id = id
        card.column = column.rawValue
        card.project = project
        card.title = title.isEmpty ? "Card \(id)" : title
        card.priority = priority
        card.position = position
        card.createdAt = createdAt
        return card
    }

    /// A state with nothing narrowing it — the habit file is not consulted.
    private func openState() -> BoardState {
        let state = BoardState()
        state.projectFilter = []
        state.query = ""
        return state
    }

    private var board: Board {
        var board = Board()
        board.available = true
        board.cards = [
            card("b3", .backlog, priority: "10", position: 2),
            card("p1", .prep, project: "beta"),
            card("b1", .backlog, priority: "90"),
            card("b2", .backlog, priority: "10", position: 1),
            card("i1", .inProgress, project: "beta", title: "Wire the feed"),
            card("d1", .done, createdAt: 5),
            card("d2", .done, createdAt: 1),
        ]
        return board
    }

    func testEachColumnIsSortedByCardOrder() {
        let visible = BoardVisible.compute(board: board, state: openState())
        for column in BoardColumn.allCases {
            let expected = board.cards(in: column.rawValue)
                .sorted { BoardVisible.cardOrder($0, $1, column: column) }
                .map(\.id)
            XCTAssertEqual(visible.cards(column).map(\.id), expected, column.rawValue)
        }
        XCTAssertEqual(visible.cards(.backlog).map(\.id), ["b1", "b2", "b3"])
        XCTAssertEqual(visible.cards(.done).map(\.id), ["d2", "d1"])
        XCTAssertTrue(visible.anyVisible)
        // Done stands in the rule's bands: a card in line leads the ready one.
        var lined = board
        for index in lined.cards.indices where lined.cards[index].id == "d1" {
            lined.cards[index].mergeSpot = MergeSpot(state: "line", place: 1)
        }
        XCTAssertEqual(BoardVisible.compute(board: lined, state: openState())
                        .cards(.done).map(\.id), ["d1", "d2"])
        // Turned by name: every column, and the Queue inside each project, its
        // projects where they were and its places untouched.
        var named = board
        named.queueColumnSupported = true
        for (id, project, place) in [("q1", "alpha", 1), ("q2", "alpha", 2),
                                     ("q3", "beta", 1)] {
            var queued = card(id, .backlog, project: project,
                              title: id == "q1" ? "Zed" : "Ant \(id)")
            queued.queueState = "queued"
            queued.queuePlace = place
            named.cards.append(queued)
        }
        let state = openState()
        XCTAssertEqual(BoardVisible.compute(board: named, state: state)
                        .cards(.queue).map(\.id), ["q2", "q1", "q3"])
        state.sort = .name
        state.sortTurned = true
        let turned = BoardVisible.compute(board: named, state: state)
        XCTAssertEqual(turned.cards(.backlog).map(\.id), ["b3", "b2", "b1"])
        XCTAssertEqual(turned.cards(.queue).map(\.id), ["q1", "q2", "q3"])
        XCTAssertEqual(turned.cards(.queue).map(\.queuePlace), [1, 2, 1])
        // A refused ranking goes with the order it named; any other stays.
        state.refuse("b1", BoardSort.refusal(.name, turned: true))
        state.refuse("b2", "The launcher is off.")
        // So does the Queue order a drop left.
        state.holdQueue("alpha", .init(order: ["q1", "q2"], since: Date(), moved: "q1"))
        state.setSortTurned(false)
        XCTAssertTrue(state.queueHeld.isEmpty)
        XCTAssertNil(state.refusals["b1"])
        XCTAssertEqual(state.refusals["b2"], "The launcher is off.")
        state.refuse("b1", BoardSort.refusal(.name, turned: false))
        state.setSort(.epic)
        XCTAssertNil(state.refusals["b1"])
    }

    func testTheProjectFilterIsApplied() {
        let state = openState()
        state.projectFilter = ["beta"]
        let visible = BoardVisible.compute(board: board, state: state)
        XCTAssertEqual(visible.cards(.prep).map(\.id), ["p1"])
        XCTAssertEqual(visible.cards(.inProgress).map(\.id), ["i1"])
        XCTAssertTrue(visible.cards(.backlog).isEmpty)
        XCTAssertTrue(visible.cards(.done).isEmpty)
        XCTAssertTrue(visible.anyVisible)
    }

    func testTheSearchIsApplied() {
        let state = openState()
        state.query = "wire the"
        let visible = BoardVisible.compute(board: board, state: state)
        XCTAssertEqual(visible.byColumn.values.flatMap { $0 }.map(\.id), ["i1"])
        // And a `#card` token names exactly one card by id.
        state.query = CardToken.query(for: card("b2", .backlog))
        let token = BoardVisible.compute(board: board, state: state)
        XCTAssertEqual(token.byColumn.values.flatMap { $0 }.map(\.id), ["b2"])
    }

    func testAnyVisibleIsFalseExactlyWhenEveryColumnIsEmpty() {
        let state = openState()
        state.query = "nothing on this board says this"
        let none = BoardVisible.compute(board: board, state: state)
        XCTAssertFalse(none.anyVisible)
        for column in BoardColumn.allCases {
            XCTAssertTrue(none.cards(column).isEmpty, column.rawValue)
        }
        // One card in one column is enough.
        state.query = "Card d2"
        let one = BoardVisible.compute(board: board, state: state)
        XCTAssertTrue(one.anyVisible)
        XCTAssertEqual(one.cards(.done).map(\.id), ["d2"])
        // An empty board has nothing visible.
        XCTAssertFalse(BoardVisible.compute(board: Board(), state: openState()).anyVisible)
    }

    func testAFoldDoesNotNarrowTheCards() {
        let state = openState()
        state.columnFlips = []                    // Done folded by default
        XCTAssertTrue(state.rowFolded(.done))
        let folded = BoardVisible.compute(board: board, state: state)
        state.columnFlips = ["done"]              // Done flipped open
        XCTAssertFalse(state.rowFolded(.done))
        let open = BoardVisible.compute(board: board, state: state)
        XCTAssertEqual(folded, open, "folding is rowFolded's rule, never this one's")
        XCTAssertEqual(folded.cards(.done).map(\.id), ["d2", "d1"])
    }

    /// A tick never reorders the row: the card just clicked stays under the
    /// pointer. Ticked cards used to lead the selecting row, which moved the
    /// card being read off the screen on every tick (28 Sep 2026).
    func testTickingNeverReordersTheSelectingRow() {
        let state = openState()
        state.pick.column = "backlog"
        state.pick.ticked = ["b3", "b2"]
        let visible = BoardVisible.compute(board: board, state: state)
        XCTAssertEqual(visible.cards(.backlog).map(\.id), ["b1", "b2", "b3"])
        state.pick.clear()
        let plain = BoardVisible.compute(board: board, state: state)
        XCTAssertEqual(plain.cards(.backlog).map(\.id), ["b1", "b2", "b3"])
    }

    /// The slot recomputes only when the board, the project filter or the
    /// query changed — a tick, an arm or a hover reuses the last pass.
    func testTheSlotReusesThePassUntilItsInputsChange() {
        let state = openState()
        let slot = BoardVisible.Slot()
        slot.refresh(board: board, state: state)
        XCTAssertEqual(slot.value.cards(.backlog).count, 3)
        slot.value = BoardVisible()                     // a sentinel
        state.pick.column = "backlog"
        state.pick.ticked = ["b1"]
        state.reopenAsk = "b2"
        slot.refresh(board: board, state: state)
        XCTAssertFalse(slot.value.anyVisible, "nothing the pass reads changed")
        state.query = "Wire"
        slot.refresh(board: board, state: state)
        XCTAssertEqual(slot.value.cards(.inProgress).map(\.id), ["i1"])
        var moved = board
        moved.cards.removeAll { $0.id == "i1" }
        slot.refresh(board: moved, state: state)
        XCTAssertFalse(slot.value.anyVisible, "a new board is a new pass")
        // A new choice is a new pass, and no open menu holds it back.
        state.query = ""
        slot.refresh(board: board, state: state)
        state.sort = .added
        slot.refresh(board: board, state: state, hold: true)
        XCTAssertEqual(slot.value.cards(.done).map(\.id), ["d1", "d2"])
        let sorts = slot.sorts
        var ticked = board
        ticked.cards[0].runFigures = try? JSONDecoder().decode(
            RunFigures.Figures.self, from: Data(#"{"attempts":2}"#.utf8))
        ticked.cards[0].summary = "moved on"
        slot.refresh(board: ticked, state: state)
        XCTAssertEqual(slot.sorts, sorts, "nothing the sort reads changed")
        // The board's type stays short: reading a long one from its name was
        // most of what a first opening cost (175,898 letters).
        XCTAssertLessThan(String(reflecting: BoardView.Body.self).count, 20_000)
    }

    /// Merged and read: one short line, in the order it finished, so no
    /// *Move up*. The same card with Review & merge still offered keeps it.
    func testAFinishedCardHasNoPlaceToMoveAndAnOfferedOneIsNotFinished() {
        let state = openState()
        let slot = BoardVisible.Slot()
        var merged = card("m", .done)
        merged.mergeState = "merged"
        var offered = card("o", .done)
        offered.sessionId = "s"
        offered.mergeState = "offered"
        var shown = board
        shown.dispatchEnabled = true
        shown.cards = [merged, offered]
        slot.refresh(board: shown, state: state)
        XCTAssertTrue(state.finishedCards.contains("m"))
        for card in shown.cards where CardMainVerb.of(card, board: BoardChrome(shown)) != nil {
            XCTAssertFalse(state.finishedCards.contains(card.id), card.id)
        }
        let client = DaemonClient()
        client.snapshot.board = shown
        let actions = BoardCardActions(state: state, client: client, presses: LookPresses())
        XCTAssertEqual(actions.facts(merged).column.count, 0)
    }

    /// A long row draws its first `rowTileCap` cards and says how many it
    /// holds back; Done, a search and an opened row draw everything.
    func testALongRowIsHeldBackUntilOpenedOrSearched() {
        let cap = BoardVisible.rowTileCap
        let many = (0..<(cap + 5)).map { card("c\($0)", .prep) }
        let short = BoardVisible.shown(many, column: .prep, expanded: false, searching: false)
        XCTAssertEqual(short.cards.map(\.id), many.prefix(cap).map(\.id))
        XCTAssertEqual(short.held, 5)
        for (column, expanded, searching) in [(BoardColumn.prep, true, false),
                                              (.prep, false, true),
                                              (.done, false, false)] {
            let all = BoardVisible.shown(many, column: column,
                                         expanded: expanded, searching: searching)
            XCTAssertEqual(all.cards.count, many.count)
            XCTAssertEqual(all.held, 0)
        }
        let few = Array(many.prefix(cap))
        XCTAssertEqual(BoardVisible.shown(few, column: .backlog, expanded: false,
                                          searching: false).held, 0)
    }

    /// The heading that read 47 on a project holding 3: Done's heading was
    /// the store-wide count whatever the project filter said.
    func testTheDoneHeadingFollowsTheProjectFilterOnceTheArchiveIsIn() {
        var board = self.board
        board.counts = ["done": 47]
        let state = openState()
        let open = BoardVisible.compute(board: board, state: state)
        XCTAssertFalse(open.narrowed)
        XCTAssertEqual(open.headingCount(.done, storeDone: 47, archiveReady: false), 47)
        XCTAssertEqual(open.headingCount(.done, storeDone: 47, archiveReady: true), 47)

        state.projectFilter = ["beta"]
        let beta = BoardVisible.compute(board: board, state: state)
        XCTAssertTrue(beta.narrowed)
        XCTAssertEqual(beta.headingCount(.done, storeDone: 47, archiveReady: true), 0)
        XCTAssertNil(beta.headingCount(.done, storeDone: 47, archiveReady: false),
                     "counted off the preview it would be a smaller wrong number")
        XCTAssertEqual(beta.headingCount(.prep, storeDone: 47, archiveReady: false), 1)
        XCTAssertEqual(beta.headingCount(.backlog, storeDone: 47, archiveReady: false), 0)

        state.projectFilter = ["alpha"]
        let alpha = BoardVisible.compute(board: board, state: state)
        XCTAssertEqual(alpha.headingCount(.done, storeDone: 47, archiveReady: true), 2)
        XCTAssertEqual(alpha.headingCount(.backlog, storeDone: 47, archiveReady: true), 3)
    }

    func testASearchNarrowsTheDoneHeadingToo() {
        let state = openState()
        state.query = "   "
        XCTAssertFalse(BoardVisible.compute(board: board, state: state).narrowed,
                       "blank text is no search — matches() admits everything")
        state.query = "Card d2"
        let found = BoardVisible.compute(board: board, state: state)
        XCTAssertEqual(found.headingCount(.done, storeDone: 47, archiveReady: true), 1)
    }
}
