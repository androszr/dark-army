import XCTest
@testable import BobPanel

/// The one place a card's verb is sent from: held, asked about or sent, and
/// what stays on the card when the daemon says no. The client is never
/// started; every write lands in a list instead.
@MainActor
final class BoardCardActionsTests: XCTestCase {
    private final class Wire {
        var sent: [CardSend] = []
        var answer = ActionResult(ok: true, detail: "")
    }

    private struct Desk {
        let actions: BoardCardActions
        let state: BoardState
        let client: DaemonClient
        let presses: LookPresses
        let wire: Wire
    }

    private func card(_ id: String = "c", _ column: String = "backlog",
                      _ change: (inout BoardCard) -> Void = { _ in }) -> BoardCard {
        var card = BoardCard()
        card.id = id
        card.column = column
        card.title = "Card \(id)"
        card.project = "alpha"
        card.tool = "claude"
        card.planPath = "/p/plan.md"
        change(&card)
        return card
    }

    private func desk(_ cards: [BoardCard], seconds: Double = 60) -> Desk {
        let client = DaemonClient()
        var board = Board()
        board.available = true
        board.dispatchEnabled = true
        board.tools = ["claude"]
        board.cards = cards
        client.snapshot.board = board
        let state = BoardState()
        state.projectFilter = []
        state.query = ""
        let presses = LookPresses(seconds: seconds, count: { _ in })
        let wire = Wire()
        let actions = BoardCardActions(state: state, client: client, presses: presses,
                                       transport: { write in
                                           wire.sent.append(write)
                                           return wire.answer
                                       })
        return Desk(actions: actions, state: state, client: client, presses: presses,
                    wire: wire)
    }

    private func settle() async {
        for _ in 0..<60 { await Task.yield() }
        try? await Task.sleep(nanoseconds: 30_000_000)
    }

    func testEveryVerbIsHeldAskedOrSentAsItsWordsSay() async {
        for verb in BoardCardActions.sendable where verb != .answer {
            let card = card { $0.beingWorked = false }
            let d = desk([card, self.card("d")])
            d.actions.press(verb, card, via: .tile)
            await settle()
            let asked = d.state.cardAsk != nil
            let held = d.presses.current != nil
            switch CardVerbWords.confirm(verb, working: false) {
            case .ask:
                XCTAssertTrue(asked, verb.rawValue)
                XCTAssertFalse(held, verb.rawValue)
                XCTAssertTrue(d.wire.sent.isEmpty, verb.rawValue)
            case .now:
                XCTAssertFalse(asked, verb.rawValue)
                XCTAssertFalse(held, verb.rawValue)
            case .undo:
                // Merging with no review asks instead of holding.
                XCTAssertEqual(asked, verb == .merge, verb.rawValue)
                XCTAssertEqual(held, verb != .merge, verb.rawValue)
                XCTAssertTrue(d.wire.sent.isEmpty, verb.rawValue)
            }
        }
    }

    func testAHeldStartIsSentOnceWhenTheWaitEnds() async {
        let card = card()
        let d = desk([card], seconds: 0.05)
        d.actions.press(.start, card, via: .tile)
        XCTAssertEqual(d.presses.current?.id, "card:c:start")
        try? await Task.sleep(nanoseconds: 200_000_000)
        await settle()
        XCTAssertEqual(d.wire.sent,
                       [.dispatch("c", skipPlanGate: false, ownTerminal: false)])
    }

    func testUndoSendsNothing() async {
        let card = card()
        let d = desk([card])
        d.actions.press(.start, card, via: .tile)
        d.presses.undo()
        d.presses.flush()
        await settle()
        XCTAssertTrue(d.wire.sent.isEmpty)
    }

    func testTheSamePressTwiceSendsOnce() async {
        let card = card()
        let d = desk([card])
        d.actions.press(.start, card, via: .tile)
        d.actions.press(.start, card, via: .contextMenu)
        d.presses.flush()
        await settle()
        XCTAssertEqual(d.wire.sent.count, 1)
    }

    func testASecondCardsPressSendsTheFirst() async {
        let a = card("a"), b = card("b")
        let d = desk([a, b])
        d.actions.press(.start, a, via: .tile)
        d.actions.press(.start, b, via: .tile)
        await settle()
        XCTAssertEqual(d.wire.sent,
                       [.dispatch("a", skipPlanGate: false, ownTerminal: false)])
        XCTAssertEqual(d.presses.current?.id, "card:b:start")
    }

    func testAQuestionActsOnceAndCancelRunsNothing() async {
        let card = card { $0.planPath = "" }
        let d = desk([card])
        d.actions.press(.start, card, via: .tile)
        let question = try? XCTUnwrap(d.state.cardAsk)
        XCTAssertEqual(question?.verb, .startUnplanned)
        if let question { d.actions.cancelAsk(question) }
        await settle()
        XCTAssertNil(d.state.cardAsk)
        XCTAssertTrue(d.wire.sent.isEmpty)

        d.actions.press(.start, card, via: .tile)
        guard let asked = d.state.cardAsk else { return XCTFail("no question") }
        // The pop-up closes (clearing the binding) before it performs.
        d.actions.cancelAsk(asked)
        d.actions.confirm(asked)
        d.actions.confirm(asked)
        await settle()
        XCTAssertEqual(d.wire.sent,
                       [.dispatch("c", skipPlanGate: true, ownTerminal: false)])
    }

    func testAReplacedQuestionIsNotTakenByTheOldPopUp() async {
        let a = card("a"), b = card("b")
        let d = desk([a, b])
        d.actions.press(.remove, a, via: .contextMenu)
        guard let first = d.state.cardAsk else { return XCTFail("no question") }
        d.actions.press(.remove, b, via: .contextMenu)
        d.actions.cancelAsk(first)
        XCTAssertEqual(d.state.cardAsk?.cardId, "b")
    }

    func testMarkingDoneWhileASessionWorksAsksFirst() async {
        let card = card("c", "in_progress") {
            $0.linkState = "live"; $0.sessionId = "s"; $0.beingWorked = true
        }
        let d = desk([card])
        d.actions.press(.done, card, via: .contextMenu)
        XCTAssertEqual(d.state.cardAsk?.verb, .done)
        XCTAssertNil(d.presses.current)
        await settle()
        XCTAssertTrue(d.wire.sent.isEmpty)
    }

    func testADropIntoInProgressIsHeldAndKeepsItsSlot() async {
        let card = card()
        let d = desk([card])
        d.actions.move(card, to: .inProgress, beforeId: "z", via: .drop)
        XCTAssertEqual(d.presses.current?.id, "card:c:start")
        d.presses.flush()
        await settle()
        XCTAssertEqual(d.wire.sent, [
            .dispatch("c", skipPlanGate: false, ownTerminal: false),
            .reorder("c", column: "in_progress", beforeId: "z", skipPlanGate: false),
        ])
    }

    func testADropWithNoAssistantIsRefusedInWords() async {
        let card = card { $0.tool = "" }
        let d = desk([card])
        d.actions.move(card, to: .inProgress, via: .drop)
        await settle()
        XCTAssertTrue(d.wire.sent.isEmpty)
        XCTAssertTrue(d.state.refusals["c"]?.contains("assistant") ?? false)
    }

    func testMovingBackClearsTheLink() async {
        let card = card("c", "in_progress") { $0.sessionId = "s"; $0.beingWorked = false }
        let d = desk([card])
        d.actions.move(card, to: .backlog, via: .contextMenu)
        d.presses.flush()
        await settle()
        XCTAssertEqual(d.wire.sent, [.reset("c", fields: ["column_name": "backlog"])])
    }

    func testARefusalNamesItsVerbStaysAndIsPutAway() async {
        let card = card()
        let d = desk([card])
        d.wire.answer = ActionResult(ok: false, detail: "No places left")
        d.actions.press(.start, card, via: .tile)
        d.presses.flush()
        await settle()
        XCTAssertEqual(d.state.refusals["c"], "No places left")
        XCTAssertEqual(d.state.refusedVerbs["c"], .start)
        // Another verb's press leaves it standing.
        d.wire.answer = ActionResult(ok: true, detail: "")
        d.actions.press(.done, card, via: .contextMenu)
        XCTAssertEqual(d.state.refusals["c"], "No places left")
        d.presses.undo()
        d.actions.putAway("c")
        XCTAssertEqual(d.state.refusals["c"], "")
    }

    func testAnEmptyReasonIsStillARefusal() async {
        let card = card("c", "done")
        let d = desk([card])
        d.wire.answer = ActionResult(ok: false, detail: "")
        d.actions.press(.markRead, card, via: .tile)
        d.presses.flush()
        await settle()
        XCTAssertFalse((d.state.refusals["c"] ?? "").isEmpty)
    }

    func testACardThatIsGoneSendsNothing() async {
        let card = card()
        let d = desk([card])
        d.actions.press(.start, card, via: .tile)
        d.client.snapshot.board.cards = []
        d.presses.flush()
        await settle()
        XCTAssertTrue(d.wire.sent.isEmpty)
    }

    func testReturnAndLettersBelongToACardsQuestion() {
        XCTAssertTrue(AppDelegate.handsToCardQuestion(askUp: true, boardOnShow: true,
                                                      inPopover: false))
        XCTAssertTrue(AppDelegate.handsToCardQuestion(askUp: true, boardOnShow: false,
                                                      inPopover: true))
        XCTAssertFalse(AppDelegate.handsToCardQuestion(askUp: false, boardOnShow: true,
                                                       inPopover: true))
        XCTAssertFalse(AppDelegate.handsToCardQuestion(askUp: true, boardOnShow: false,
                                                       inPopover: false),
                       "a question nobody can see takes no keys")
    }

    func testTryAgainIsHeldLikeTheFirstPress() async throws {
        var card = card()
        card.worktreePrepare = try AskFixtures.decode(
            ["state": "failed", "retry": true, "own_terminal": true], as: WorktreePrepare.self)
        let d = desk([card])
        d.wire.answer = ActionResult(ok: false, detail: "Busy")
        d.actions.press(.start, card, via: .tile)
        d.presses.flush()
        await settle()
        d.state.retryOffers["c"] = .init(verb: "board_dispatch", code: "busy")
        d.wire.answer = ActionResult(ok: true, detail: "")
        d.actions.retry(card)
        await settle()
        XCTAssertEqual(d.wire.sent.count, 1, "nothing goes out before the wait")
        XCTAssertEqual(d.presses.current?.id, "card:c:start")
        d.presses.flush()
        await settle()
        XCTAssertEqual(d.wire.sent.count, 2)
        XCTAssertNil(d.presses.current)
        XCTAssertEqual(d.state.refusals["c"], "")

        // The same where setting up the card's folder failed.
        d.actions.perform(.retryPreparation, card, via: .cardWindow)
        await settle()
        XCTAssertEqual(d.wire.sent.count, 2, "nothing goes out before the wait")
        XCTAssertEqual(d.presses.current?.id, "card:c:startHere")
        d.presses.flush()
        await settle()
        XCTAssertEqual(d.wire.sent.last,
                       .dispatch("c", skipPlanGate: false, ownTerminal: true))

        d.state.refuse("c", "Busy", press: .refine)
        d.state.retryOffers["c"] = .init(verb: "board_refine", code: "busy")
        d.actions.retry(card)
        await settle()
        XCTAssertEqual(d.presses.current?.id, "card:c:refine")
        XCTAssertEqual(d.wire.sent.count, 3)
    }

    func testHidingOrQuittingSendsAHeldPress() async {
        let card = card()
        let d = desk([card])
        d.actions.press(.start, card, via: .tile)
        // What hide and quit both do (`Lifecycle.swift`, `main.swift`).
        d.presses.flush()
        await withCheckedContinuation { done in LastSends.settle { done.resume() } }
        XCTAssertEqual(d.wire.sent,
                       [.dispatch("c", skipPlanGate: false, ownTerminal: false)])
    }

    func testAMoveOrRemoveDropsTheCardsHeldStart() async {
        let card = card()
        for away in ["move", "done", "remove"] {
            let d = desk([card])
            d.actions.press(.start, card, via: .tile)
            switch away {
            case "move": d.actions.move(card, to: .prep, via: .contextMenu)
            case "done": d.actions.press(.done, card, via: .contextMenu)
            default:
                d.actions.press(.remove, card, via: .contextMenu)
                if let question = d.state.cardAsk { d.actions.confirm(question) }
            }
            d.presses.flush()
            await settle()
            XCTAssertFalse(d.wire.sent.contains(
                .dispatch("c", skipPlanGate: false, ownTerminal: false)), away)
        }
    }

    func testTheLastOfDoneAndMoveIsTheOnlyOneSent() async {
        let card = card("c", "in_progress") { $0.sessionId = "s"; $0.beingWorked = false }
        let d = desk([card])
        d.actions.press(.done, card, via: .tile)
        d.actions.move(card, to: .backlog, via: .contextMenu)
        d.presses.flush()
        await settle()
        XCTAssertEqual(d.wire.sent, [.reset("c", fields: ["column_name": "backlog"])])

        let other = desk([card])
        other.actions.move(card, to: .backlog, via: .contextMenu)
        other.actions.press(.done, card, via: .tile)
        other.presses.flush()
        await settle()
        XCTAssertEqual(other.wire.sent,
                       [.update("c", fields: ["column_name": "done"], skipPlanGate: false)])
    }

    func testAnotherNextStepReplacesTheHeldOneOnTheSameCard() async {
        let planned = card()
        let refined = desk([planned])
        refined.actions.press(.start, planned, via: .tile)
        refined.actions.press(.refine, planned, via: .contextMenu)
        XCTAssertEqual(refined.presses.current?.id, "card:c:refine")
        refined.presses.flush()
        await settle()
        XCTAssertEqual(refined.wire.sent, [.refine("c")])

        let bare = card { $0.planPath = "" }
        let started = desk([bare])
        started.actions.press(.refine, bare, via: .tile)
        started.actions.press(.start, bare, via: .contextMenu)
        guard let question = started.state.cardAsk else { return XCTFail("no question") }
        started.actions.confirm(question)
        started.presses.flush()
        await settle()
        XCTAssertEqual(started.wire.sent,
                       [.dispatch("c", skipPlanGate: true, ownTerminal: false)])

        let finished = card("c", "done") { $0.reviewVerdict = "ship" }
        let merged = desk([finished])
        merged.actions.press(.reviewMerge, finished, via: .tile)
        merged.actions.press(.merge, finished, via: .contextMenu)
        merged.presses.flush()
        await settle()
        XCTAssertEqual(merged.wire.sent, [.merge("c")])
    }

    func testCancellingRemoveLeavesTheHeldStartToGo() async {
        let card = card()
        let d = desk([card])
        d.actions.press(.start, card, via: .tile)
        d.actions.press(.remove, card, via: .contextMenu)
        XCTAssertEqual(d.presses.current?.id, "card:c:start")
        XCTAssertTrue(d.wire.sent.isEmpty)
        guard let question = d.state.cardAsk else { return XCTFail("no question") }
        d.actions.cancelAsk(question)
        d.presses.flush()
        await settle()
        XCTAssertEqual(d.wire.sent,
                       [.dispatch("c", skipPlanGate: false, ownTerminal: false)])
    }

    func testAQuestionInAFoldedSectionIsNotAtATile() {
        let epic = card("e") { $0.epicId = "ep" }
        let loose = card("l")
        let all = [epic, loose]
        func folded(_ card: BoardCard, _ folds: Set<String>, searching: Bool = false) -> Bool {
            BoardView.foldedAway(card, row: .backlog, cards: all, epicIds: ["ep"],
                                 folds: folds, searching: searching)
        }
        XCTAssertTrue(folded(epic, ["ep"]))
        XCTAssertTrue(folded(loose, [BoardEpics.looseKey("backlog")]))
        XCTAssertFalse(folded(epic, []))
        XCTAssertFalse(folded(epic, ["ep"], searching: true))
        XCTAssertFalse(BoardView.foldedAway(
            loose, row: .backlog, cards: [loose], epicIds: ["ep"],
            folds: [BoardEpics.looseKey("backlog")], searching: false),
            "a row with no epic card has no heading to fold")
    }

    func testAHeldDoneReadsTheCardAgain() async {
        let card = card("c", "in_progress") { $0.sessionId = "s"; $0.beingWorked = false }
        let d = desk([card])
        d.actions.press(.done, card, via: .tile)
        d.client.snapshot.board.cards[0].linkState = "live"
        d.client.snapshot.board.cards[0].beingWorked = true
        d.presses.flush()
        await settle()
        XCTAssertTrue(d.wire.sent.isEmpty)
        XCTAssertEqual(d.state.cardAsk?.verb, .done)

        d.client.snapshot.board.cards = [card]
        d.actions.press(.done, card, via: .tile)
        d.client.snapshot.board.cards[0].column = "done"
        d.presses.flush()
        await settle()
        XCTAssertTrue(d.wire.sent.isEmpty)
    }

    func testAHeldMoveIsNotSentOnceTheCardHasARun() async {
        let card = card()
        let d = desk([card])
        d.actions.move(card, to: .prep, via: .contextMenu)
        d.client.snapshot.board.cards[0].sessionId = "new"
        d.presses.flush()
        await settle()
        XCTAssertTrue(d.wire.sent.isEmpty)
    }

    func testADropThatJoinedTheQueueIsNotReordered() async {
        let card = card()
        let d = desk([card])
        var sent: [CardSend] = []
        let client = d.client
        let actions = BoardCardActions(state: d.state, client: client, presses: d.presses,
                                       transport: { write in
            sent.append(write)
            client.snapshot.board.cards[0].queueState = "queued"
            return ActionResult(ok: true, detail: "")
        })
        actions.move(card, to: .inProgress, beforeId: "z", via: .drop)
        d.presses.flush()
        await settle()
        XCTAssertEqual(sent, [.dispatch("c", skipPlanGate: false, ownTerminal: false)])
    }

    func testARefusedMoveOffersNoTryAgainAndTheNextSuccessClearsARefusal() async {
        let card = card("c", "in_progress") { $0.sessionId = "s"; $0.beingWorked = false }
        let d = desk([card])
        d.wire.answer = ActionResult(ok: false, detail: "Busy")
        d.actions.move(card, to: .backlog, via: .contextMenu)
        d.presses.flush()
        await settle()
        XCTAssertEqual(d.state.refusals["c"], "Busy")
        XCTAssertNil(d.state.retryOffers["c"])
        d.actions.putAway("c")
        d.actions.takeOut(card, via: .contextMenu)
        await settle()
        XCTAssertEqual(d.state.refusals["c"], "Busy")
        d.wire.answer = ActionResult(ok: true, detail: "")
        d.actions.takeOut(card, via: .contextMenu)
        await settle()
        XCTAssertEqual(d.state.refusals["c"], "")
    }

    func testMoveUpAndDownStayInTheCardsOwnSection() {
        let cards = [card("a") { $0.position = 1 },
                     card("g") { $0.position = 2; $0.goalId = "goal" },
                     card("b") { $0.position = 3 }, card("w") { $0.position = 4 }]
        let d = desk(cards)
        d.state.waitingCards = ["w"]
        // A goal's cards stand among the others; those that wait, above them.
        XCTAssertEqual(d.actions.facts(cards[2]).column.map(\.id), ["a", "g", "b"])
        XCTAssertEqual(d.actions.facts(cards[3]).column.map(\.id), ["w"])
        // Under another order there is no place to move by hand.
        d.state.sort = .name
        XCTAssertEqual(d.actions.facts(cards[2]).column.count, 0)
    }
}
