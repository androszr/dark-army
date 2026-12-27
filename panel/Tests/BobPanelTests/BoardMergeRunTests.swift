import XCTest
@testable import BobPanel

/// Merging several cards, with the sends stubbed: what goes, what does not,
/// and what stays on screen.
@MainActor
final class BoardMergeRunTests: XCTestCase {
    private func ready(_ id: String) -> BoardCard {
        var card = BoardCard()
        card.id = id
        card.title = "Card \(id)"
        card.project = "alpha"
        card.column = "done"
        card.worktreeBranch = "card/\(id)"
        card.reviewMergeOffered = true
        return card
    }

    private func desk(_ ids: [String]) -> (DaemonClient, BoardState) {
        let client = DaemonClient()
        client.snapshot.board.available = true
        client.snapshot.board.cards = ids.map(ready)
        XCTAssertEqual(ReviewMergeAll.ids(client.snapshot.board.cards), ids)
        let state = BoardState()
        state.projectFilter = []
        return (client, state)
    }

    private func rows(_ state: BoardState, _ client: DaemonClient,
                      _ kinds: [String: CardStateKind] = [:]) -> [BoardMergeRun.Row] {
        let cards = Dictionary(client.snapshot.board.cards.map { ($0.id, $0) },
                               uniquingKeysWith: { a, _ in a })
        return state.mergeRun?.rows(cards, archiveReady: true, refusals: state.refusals) {
            CardStateRule.read($0, facts: BoardTileFacts.stateFacts(
                card: $0, board: client.snapshot.board, row: { _ in nil }, rowsAt: 0), now: 0)
        } ?? []
    }

    func testOneRefusedNeedsYouAndTheRestAreMergedAndStayUntilClosed() async throws {
        let (client, state) = desk(["a", "b", "c"])
        await state.reviewMergeAll(["a", "b", "c"], client: client) { id in
            ActionResult(ok: id != "b", detail: id == "b" ? "Its branch is gone." : "")
        }
        XCTAssertEqual(state.mergeRun?.sending, false)
        XCTAssertEqual(rows(state, client).map(\.outcome), [.working, .needsYou, .working])
        for at in [0, 2] { client.snapshot.board.cards[at].mergeState = "merged" }
        state.noteMergeRun(client.snapshot.board)
        let result = rows(state, client)
        XCTAssertEqual(MergeRunRule.headline(result.map(\.outcome)), "2 merged, 1 needs you")
        XCTAssertEqual(result[1].words, "Its branch is gone.")
        // Another page and a new board: it is still there.
        state.disarm()
        client.snapshot.board.cards.removeAll { $0.id == "a" }
        state.noteMergeRun(client.snapshot.board)
        XCTAssertEqual(rows(state, client).map(\.title), ["Card a", "Card b", "Card c"])
    }

    func testStopSendsNoMoreAndAChangedCardIsNotSent() async throws {
        let (client, state) = desk(["a", "b", "c"])
        var sent: [String] = []
        await state.reviewMergeAll(["a", "b", "c"], client: client) { id in
            sent.append(id)
            state.mergeRun?.stopped = true
            return ActionResult(ok: true, detail: "")
        }
        XCTAssertEqual(sent, ["a"])
        XCTAssertEqual(state.mergeRun?.sendingWords, "1 of 3 sent")
        XCTAssertEqual(rows(state, client)[2].words, "It was not sent.")

        let (other, second) = desk(["a", "b"])
        sent = []
        await second.reviewMergeAll(["a", "b"], client: other) { id in
            sent.append(id)
            other.snapshot.board.cards[1].column = "backlog"
            return ActionResult(ok: true, detail: "")
        }
        XCTAssertEqual(sent, ["a"])
        XCTAssertFalse(second.mergeRun?.notes["b"]?.isEmpty ?? true)
    }

    func testUndoSendsNoneAndACardThatFinishesMeanwhileStaysOut() async throws {
        let (client, state) = desk(["a", "b"])
        let presses = LookPresses()
        var sent: [String] = []
        let send: @MainActor (String) async -> ActionResult = { id in
            sent.append(id)
            return ActionResult(ok: true, detail: "")
        }
        state.holdMergeAll(client: client, presses: presses, send: send)
        XCTAssertNotNil(presses.current)
        presses.undo()
        await Task.yield()
        XCTAssertTrue(sent.isEmpty)
        XCTAssertNil(state.mergeRun)

        state.holdMergeAll(client: client, presses: presses, send: send)
        client.snapshot.board.cards.append(ready("late"))
        presses.flush()
        for _ in 0..<50 where state.mergeRun?.sending != false {
            try await Task.sleep(for: .milliseconds(10))
        }
        XCTAssertEqual(sent, ["a", "b"])
    }

    func testTryingAgainJoinsTheResultAndForgetsTheOldWords() async throws {
        let (client, state) = desk(["a", "b"])
        await state.reviewMergeAll(["a", "b"], client: client) { _ in
            ActionResult(ok: false, detail: "Busy.")
        }
        await state.reviewMergeAll(["b"], client: client) { _ in
            ActionResult(ok: true, detail: "")
        }
        XCTAssertEqual(state.mergeRun?.ids, ["b", "a"])
        XCTAssertEqual(state.mergeRun?.notes, ["a": "Busy."])
        // Picked up, then refused later by the merge itself.
        client.snapshot.board.cards[1].mergeState = "reviewing"
        state.noteMergeRun(client.snapshot.board)
        XCTAssertEqual(state.mergeRun?.waiting, [:])
    }
}
