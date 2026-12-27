import SwiftUI
import XCTest
@testable import BobPanel

/// The three pages of a card's window: what stands first, which words and how
/// wide (`docs/panel-window-contract.md`, *A card's three pages*). The client
/// is never started.
@MainActor
final class CardPagesTests: XCTestCase {
    private func view(_ card: BoardCard, _ snapshot: Snapshot = Snapshot()) -> CardWindowView {
        let client = DaemonClient()
        client.snapshot = snapshot
        var board = Board()
        board.available = true
        board.dispatchEnabled = true
        board.cards = [card]
        client.snapshot.board = board
        client.boardFeed.take(client.snapshot)
        let state = BoardState()
        state.openEditor(card, client: client)
        return CardWindowView(client: client, state: state, card: card,
                              model: state.cardModel(card.id) ?? CardWindowModel(card: card),
                              feed: CardSheetFeed(client: client, cardId: card.id))
    }

    private func card(_ column: String,
                      _ change: (inout BoardCard) -> Void = { _ in }) -> BoardCard {
        BoardTileTests.card("p1", column, change)
    }

    func testWhatNeedsThePersonStandsFirst() throws {
        let asked = try AskFixtures.snapshot()
        XCTAssertEqual(view(card("in_progress")).needs, [])
        XCTAssertEqual(view(card("in_progress") { $0.sessionId = "cipher-1" }, asked).needs,
                       [.question])
        XCTAssertEqual(view(card("in_progress") {
            $0.decisionDue = true; $0.decisionQuestion = "Which one?"
        }).needs, [.decision])
        XCTAssertEqual(view(card("done") { $0.manualSteps = "1. Read it out loud." }).needs, [.check])
        XCTAssertEqual(view(card("done") {
            $0.sessionId = "cipher-1"; $0.manualSteps = "1. Read it out loud."
        }, asked).needs, [.question, .check])
        XCTAssertEqual(view(card("in_progress") { $0.sessionId = "ledger-1" }, asked).needs, [],
                       "a permission is answered on the agent")
    }

    func testTheHeadlineIsTheTiles() {
        let cards = [
            card("prep"), card("backlog"), card("done"),
            card("prep") { $0.refineState = "live"; $0.refineSessionId = "r" },
            card("backlog") { $0.queueState = "queued"; $0.queuePlace = 2 },
            card("in_progress") { $0.linkState = "live"; $0.beingWorked = true },
            card("in_progress") { $0.decisionDue = true },
            card("done") { $0.mergeState = "merged" },
            card("done") { $0.reviewMergeRunning = true },
        ]
        for card in cards {
            let shown = view(card)
            let facts = BoardTileFacts.stateFacts(card: card, board: shown.board,
                                                  row: { shown.boardFeed.rows[$0] },
                                                  rowsAt: shown.boardFeed.rowsTime)
            XCTAssertEqual(shown.reading,
                           CardStateRule.read(card, facts: facts, now: shown.boardFeed.frameTime))
        }
    }

    func testTheAnswersThatNeedWords() {
        XCTAssertFalse(CardCheckBlock.mayFail(" \n"))
        XCTAssertTrue(CardCheckBlock.mayFail("The door sticks"))
        XCTAssertFalse(OutcomeEditor.mayRefuse(" "))
        XCTAssertEqual(OutcomeEditor.acceptNote(" "), "Accepted on the Mac, without a note.")
        XCTAssertEqual(OutcomeEditor.acceptNote("Lovely"), "Lovely")
    }

    func testARoadTurnedDownSaysWhyAndEveryStopHasItsTime() {
        let card = card("done") { $0.manualSteps = "1. Read it out loud."; $0.manualCheckDue = true }
        let steps = CardJourney.steps(card: card, report: nil)
        let stops = CardRoad.stops(steps, marks: [])
        XCTAssertEqual(stops.map(\.name), steps.map { $0.stage.spoken })
        XCTAssertEqual(stops.flatMap(\.why), steps.flatMap(\.diverted))
        XCTAssertFalse(stops.flatMap(\.why).isEmpty)
        XCTAssertFalse(CardRoad.isWide(759))
        XCTAssertTrue(CardRoad.isWide(760))
    }

    func testTheApprovalIsOfTheTextOnScreen() {
        XCTAssertEqual(PlanApprovalStatus.decide(approved: "", digest: "a", approvedAt: 0), .notYet)
        XCTAssertEqual(PlanApprovalStatus.decide(approved: "b", digest: "a", approvedAt: 9), .changed)
        XCTAssertEqual(PlanApprovalStatus.decide(approved: "a", digest: "a", approvedAt: 0),
                       .approved(nil))
    }

    func testThePlanIsNeverWiderThanAPage() {
        let source = "# A plan\n\n" + String(repeating: "A long line of plain words. ", count: 40)
        for width in [700.0, 1080, 1600] {
            let host = NSHostingController(
                rootView: CardPlanBody(source: source, detailOpen: .constant(false)))
            XCTAssertLessThanOrEqual(
                host.sizeThatFits(in: CGSize(width: width, height: 900)).width, 720.5)
        }
    }

    func testTheWorkPageSaysFiveDifferentThings() {
        let words = [CardWorkWords.reading, CardWorkWords.unreadable, CardWorkWords.cutShort,
                     CardWorkWords.binary, CardWorkWords.none]
        XCTAssertEqual(Set(words).count, 5)
        XCTAssertEqual(CardWorkWords.notes(2, for: "Vex"),
                       "2 notes for Vex \u{2014} they go as one message")
        XCTAssertEqual(CardWorkWords.notes(1, for: "Vex"), "1 note for Vex")
    }

    func testAFileStandsOpenWithoutAPress() {
        let files = [CardWorkFile(id: 0, path: "a.swift", counts: ""),
                     CardWorkFile(id: 1, path: "tests/a.swift", counts: "", isTest: true),
                     CardWorkFile(id: 2, path: "b.swift", counts: "")]
        XCTAssertEqual(CardWorkFile.opened(files), 1, "the first one drawn")
        XCTAssertEqual(CardWorkFile.opened(files, kept: "b.swift"), 2, "the one being read stays")
        XCTAssertEqual(CardWorkFile.opened(files, kept: "gone.swift"), 1)
        XCTAssertNil(CardWorkFile.opened([]))
    }
}
