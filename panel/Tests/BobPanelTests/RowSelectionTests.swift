import XCTest
@testable import BobPanel

/// `RowSelection`: which cards can take a step together, and why others not.
final class RowSelectionTests: XCTestCase {
    private func chrome(dispatch: Bool = true) -> BoardChrome {
        var board = Board()
        board.dispatchEnabled = dispatch
        return BoardChrome(board)
    }

    private func prep(_ id: String, root: String = "/p/one") -> BoardCard {
        var card = BoardCard()
        card.id = id
        card.column = BoardColumn.prep.rawValue
        card.root = root
        card.tool = "claude"
        return card
    }

    /// Every one of today's seven Refine terms, each broken alone.
    func testTickableMirrorsTheSevenTermsOfRefine() {
        let ok = prep("a")
        XCTAssertTrue(RowSelection.tickable(.prep, card: ok, chrome: chrome()))

        XCTAssertFalse(RowSelection.tickable(.prep, card: ok,
                                             chrome: chrome(dispatch: false)))
        var moved = ok; moved.column = BoardColumn.backlog.rawValue
        var planned = ok; planned.planPath = "/p/one/plans/x.md"
        var scout = ok; scout.kind = "scout"
        var refining = ok; refining.refineState = "live"
        var dispatchingRefine = ok; dispatchingRefine.refineState = "dispatching"
        var bound = ok; bound.sessionId = "s1"
        var starting = ok; starting.linkState = "dispatching"
        for card in [moved, planned, scout, refining, dispatchingRefine,
                     bound, starting] {
            XCTAssertFalse(RowSelection.tickable(.prep, card: card,
                                                 chrome: chrome()), card.id)
        }
        // An ended refinement may be refined again, as Refine allows.
        var ended = ok; ended.refineState = "ended"
        XCTAssertTrue(RowSelection.tickable(.prep, card: ended, chrome: chrome()))
    }
}

/// Backlog: one session for several planned cards, worked one at a time.
extension RowSelectionTests {
    private func planned(_ id: String, root: String = "/p/one") -> BoardCard {
        var card = BoardCard()
        card.id = id
        card.column = BoardColumn.backlog.rawValue
        card.root = root
        card.tool = "claude"
        card.planPath = "\(root)/plans/\(id).md"
        return card
    }

    private func dispatchOn() -> BoardChrome {
        var board = Board()
        board.dispatchEnabled = true
        return BoardChrome(board)
    }

    func testBacklogTicksAPlannedCardAndRefusesEachTermBrokenAlone() {
        let ok = planned("a")
        XCTAssertTrue(RowSelection.tickable(.backlog, card: ok, chrome: dispatchOn()))

        var off = Board(); off.dispatchEnabled = false
        XCTAssertFalse(RowSelection.tickable(.backlog, card: ok,
                                             chrome: BoardChrome(off)))
        var unplanned = ok; unplanned.planPath = ""
        var scout = ok; scout.kind = "scout"
        var queued = ok; queued.queueState = "queued"
        var waiting = ok
        waiting.batch = BatchMark(rank: 2, size: 3, state: "waiting")
        var bound = ok; bound.sessionId = "s1"
        var starting = ok; starting.linkState = "dispatching"
        var toolless = ok; toolless.tool = ""
        var inPrep = ok; inPrep.column = BoardColumn.prep.rawValue
        for card in [unplanned, scout, queued, waiting, bound, starting,
                     toolless, inPrep] {
            XCTAssertFalse(RowSelection.tickable(.backlog, card: card,
                                                 chrome: dispatchOn()), card.id)
        }
        // A Prep card is never a Backlog tick, and the other way round.
        XCTAssertFalse(RowSelection.tickable(.prep, card: ok, chrome: dispatchOn()))
    }

    func testTheStepCardsShare() {
        func shared(_ cards: [BoardCard]) -> (RowSelection.Step?, [String], String) {
            let got = RowSelection.shared(cards, chrome: dispatchOn(), supported: true)
            return (got.step, got.ids, got.why)
        }
        let none = "These cards have no next step in common"
        XCTAssertEqual(shared([planned("a")]).2, "Choose at least two cards")
        let start = shared([planned("a"), planned("b")])
        XCTAssertEqual(start.0, .start)
        XCTAssertEqual(start.1, ["a", "b"])
        XCTAssertEqual(shared([prep("a"), prep("b")]).0, .plan)
        XCTAssertEqual(shared([planned("a"), prep("b")]).2, none)
        XCTAssertEqual(shared([planned("a"), planned("b", root: "/p/two")]).2,
                       "Choose cards of one project")
        // One that cannot take it is left out; one alone is not several.
        var bare = planned("c"); bare.planPath = ""
        XCTAssertEqual(shared([planned("a"), planned("b"), bare]).1, ["a", "b"])
        XCTAssertEqual(shared([planned("a"), bare]).2, none)
        var going = planned("d"); going.column = BoardColumn.inProgress.rawValue
        var also = going; also.id = "e"
        XCTAssertEqual(shared([going, also]).2, none)
        XCTAssertEqual(RowSelection.Step.start.words(3), "Start 3 together")
        XCTAssertEqual(RowSelection.Step.plan.words(3), "Plan 3 together")
        XCTAssertEqual(RowSelection.Step.merge.words(3), "Merge 3")
    }

    func testAColumnOffersSelectFromTwoCards() {
        XCTAssertTrue(RowSelection.offersSelect(
            .backlog, cards: [planned("a"), planned("b")], chrome: dispatchOn()))
        XCTAssertFalse(RowSelection.offersSelect(
            .backlog, cards: [planned("a")], chrome: dispatchOn()))
        XCTAssertFalse(RowSelection.offersSelect(
            .prep, cards: [prep("a"), prep("b")], chrome: chrome(dispatch: false)))
        XCTAssertNil(RowSelection.step(.queue))
        XCTAssertNil(RowSelection.step(.inProgress))
    }

    /// Several cards wait behind Undo like one, and what goes is what was
    /// pressed, read again at the end of the wait.
    @MainActor
    func testSeveralCardsWaitForUndoAndAreReadAgain() async {
        func desk(_ cards: [BoardCard], pick: [String]) -> (BoardPickActions, () -> [BoardPickSend]) {
            final class Wire { var sent: [BoardPickSend] = [] }
            let wire = Wire(), state = BoardState(), client = DaemonClient()
            client.snapshot.board.dispatchEnabled = true
            client.snapshot.board.cards = cards
            pick.forEach { state.pick.toggle($0) }
            let actions = BoardPickActions(
                state: state, client: client, presses: LookPresses(seconds: 60) { _ in },
                transport: { wire.sent.append($0); return ActionResult(ok: true, detail: "") })
            return (actions, { wire.sent })
        }
        func settle() async { for _ in 0..<60 { await Task.yield() } }
        let four = ["a", "b", "c", "d"].map { planned($0) }

        let (undone, none) = desk([prep("a"), prep("b")], pick: ["a", "b"])
        undone.press()
        await settle()
        XCTAssertEqual(none(), [], "a press alone sends nothing")
        XCTAssertNotNil(undone.presses.current)
        undone.presses.undo()
        await settle()
        XCTAssertEqual(none(), [], "Undo takes it back")
        XCTAssertEqual(undone.state.pick.ticked, ["a", "b"])
        undone.press()
        undone.presses.flush()
        await settle()
        XCTAssertEqual(none(), [.plan(["a", "b"])])

        let (start, sent) = desk(four, pick: ["a", "b", "c"])
        start.press()
        start.state.pick.toggle("d")
        start.client.snapshot.board.cards[2].sessionId = "taken"
        start.presses.flush()
        await settle()
        XCTAssertEqual(sent(), [.start(["a", "b"])],
                       "the cards that were pressed, less the one that began meanwhile")
        XCTAssertEqual(start.state.pickRefusal, "Left out: \(four[2].title)")
        XCTAssertEqual(start.state.pick.ticked, ["c", "d"], "both stay picked")

        let (late, nothing) = desk(four, pick: ["a", "b"])
        late.press()
        late.client.snapshot.board.cards[0].column = BoardColumn.done.rawValue
        late.presses.flush()
        await settle()
        XCTAssertEqual(nothing(), [], "no step in common any more")
        XCTAssertTrue(late.state.pickRefusal.hasPrefix("Those cards have changed"))
    }

    @MainActor
    func testPicksOutliveASearchAndLeaveWithTheirCard() {
        let state = BoardState()
        state.columnsOnScreen = { [.init(id: "backlog", cards: ["a", "b"])] }
        state.select(in: "backlog", holding: ["a", "b"])
        XCTAssertTrue(state.picks("a", []))
        XCTAssertTrue(state.picks("b", .command))
        _ = state.picks("b", .command)
        XCTAssertEqual(state.pick.ticked, ["a"], "a second press takes it out")
        _ = state.picks("b", .command)
        state.projectFilter = ["elsewhere"]
        XCTAssertEqual(state.pick.ticked, ["a", "b"], "another project on show")
        state.projectFilter = []
        state.query = "b"
        state.toggleRowFold(.backlog)
        XCTAssertEqual(state.pick.ticked, ["a", "b"])
        state.toggleRowFold(.backlog)
        var board = Board()
        board.cards = [planned("b")]
        state.reconcile(with: board)
        XCTAssertEqual(state.pick.ticked, ["b"])
        // A goal is matched by its card's own words for it, blanks aside.
        var filed = planned("b")
        filed.goalId = "  "
        XCTAssertEqual(BoardState.goal(of: filed), "", "no goal")
        filed.goalId = " g "
        XCTAssertEqual(BoardState.goal(of: filed), "g")
        filed.kind = "goal"
        XCTAssertEqual(BoardState.goal(of: filed), "b", "a goal's own card")

        // Escape on the board: typing first, then the search, then the picks.
        let app = AppDelegate(), desk = app.boardState
        // The Dock hand-off copy never makes a window; coming to the front
        // or being opened again must do nothing there, not crash.
        XCTAssertNil(app.panel)
        app.applicationDidBecomeActive(Notification(name: NSApplication.didBecomeActiveNotification))
        app.show(x: nil, y: nil)
        app.windowNav.go(.board)
        desk.query = "zebra"
        desk.pick = state.pick
        app.keys.editing = true
        app.backOut()
        XCTAssertEqual(app.keys.event?.intent, .endEditing)
        XCTAssertEqual(desk.query, "zebra", "the words stay")
        app.keys.editing = false
        app.backOut()
        XCTAssertEqual(desk.query, "")
        XCTAssertEqual(desk.pick.ticked, ["b"])
        app.backOut()
        XCTAssertTrue(desk.pick.isEmpty)
    }
}
