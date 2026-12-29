import XCTest
@testable import BobPanel

/// The one list of what a card can do, held against every state a card can
/// be in: never empty, Open first and Remove last, nothing its gate refuses,
/// and the tile's button the same verb as the list's second entry.
@MainActor
final class BoardCardMenuTests: XCTestCase {
    private func chrome(dispatch: Bool = true, ownTerminal: Bool = false) -> BoardChrome {
        var board = Board()
        board.dispatchEnabled = dispatch
        board.ownTerminalEnabled = ownTerminal
        board.tools = ["claude", "codex"]
        return BoardChrome(board)
    }

    private func card(_ column: String, _ change: (inout BoardCard) -> Void = { _ in })
        -> BoardCard {
        var card = BoardCard()
        card.id = "c"
        card.column = column
        card.title = "Card"
        card.project = "alpha"
        card.tool = "claude"
        change(&card)
        return card
    }

    private func everyCard() -> [(String, BoardCard)] {
        var out: [(String, BoardCard)] = []
        let changes: [(String, (inout BoardCard) -> Void)] = [
            ("plain", { _ in }),
            ("planned", { $0.planPath = "/p/plan.md" }),
            ("scout", { $0.kind = "scout" }),
            ("report", { $0.kind = "scout"; $0.reportPath = "/p/report.md" }),
            ("goal", { $0.kind = "goal" }),
            ("no tool", { $0.tool = "" }),
            ("live", { $0.linkState = "live"; $0.sessionId = "s"; $0.beingWorked = true }),
            ("ended", { $0.sessionId = "s"; $0.beingWorked = false }),
            ("dispatching", { $0.linkState = "dispatching" }),
            ("refining", { $0.refineState = "live"; $0.refineSessionId = "r" }),
            ("queued", { $0.queueState = "queued"; $0.queuePlace = 1 }),
            ("decision", { $0.decisionDue = true }),
            ("nothing to do", { $0.noWorkDue = true }),
            ("refused", { $0.dispatchError = "Could not start" }),
            ("merging", { $0.mergeState = "merging"; $0.worktreeBranch = "card/x" }),
            ("conflict", { $0.mergeState = "conflict"; $0.worktreeBranch = "card/x";
                           $0.mergeOffered = true }),
            ("offered", { $0.worktreeBranch = "card/x"; $0.reviewMergeOffered = true;
                          $0.mergeOffered = true }),
            ("reviewing", { $0.reviewRunning = true; $0.worktreeBranch = "card/x" }),
            ("batch", { $0.batch = BatchMark(rank: 1, size: 2, state: "waiting") }),
            ("held place", { $0.worktreeBranch = "card/x"; $0.reviewMergeOffered = true;
                             $0.mergeSpot = MergeSpot(state: "held", place: 2,
                                                      action: "next") }),
        ]
        for column in ["prep", "backlog", "in_progress", "done"] {
            for (name, change) in changes {
                out.append(("\(column) \(name)", card(column, change)))
            }
        }
        return out
    }

    private func ids(_ entries: [BoardCardMenu.Entry]) -> [String] {
        entries.flatMap { [$0.id] + ids($0.children) }
    }

    private func verb(_ id: CardVerb) -> String { "verb:\(id.rawValue)" }

    private func list(_ card: BoardCard, _ chrome: BoardChrome,
                      column: [BoardCardMenu.Place] = []) -> [BoardCardMenu.Entry] {
        var facts = BoardCardMenu.Facts()
        facts.chrome = chrome
        facts.column = column
        return BoardCardMenu.rightClick(card: card, facts: facts,
                                        main: CardMainVerb.of(card, board: chrome))
    }

    func testEveryCardHasAListThatOpensAndEndsOnRemove() {
        for chrome in [chrome(), chrome(dispatch: false), chrome(ownTerminal: true)] {
            for (name, card) in everyCard() {
                let entries = list(card, chrome)
                XCTAssertEqual(entries.first?.id, "open", name)
                XCTAssertEqual(entries.last?.id, verb(.remove), name)
                XCTAssertTrue(entries.last?.danger ?? false, name)
                let all = ids(entries)
                XCTAssertEqual(all.count, Set(all).count, "an entry twice: \(name) \(all)")
                XCTAssertTrue(entries.allSatisfy { $0.key == nil }, name)
            }
        }
    }

    func testTheMainVerbStandsSecondAndTheRestOfTheListHasNoCopy() {
        let chrome = chrome()
        for (name, card) in everyCard() {
            guard let main = CardMainVerb.of(card, board: chrome) else { continue }
            let word = verb(CardMainVerb.word(main))
            var facts = BoardCardMenu.Facts()
            facts.chrome = chrome
            let plain = ids(BoardCardMenu.entries(card: card, facts: facts))
            if main == .delete {
                XCTAssertEqual(plain.last, word, name)
                continue
            }
            XCTAssertEqual(list(card, chrome)[1].id, word, name)
            XCTAssertFalse(plain.contains(word), name)
        }
    }

    /// Nothing is offered that its own gate refuses.
    func testNothingOfferedThatItsGateRefuses() {
        let chrome = chrome()
        for (name, card) in everyCard() {
            let offers = CardOffers(card: card, board: chrome)
            let all = Set(ids(list(card, chrome)))
            for (offered, one) in [
                (offers.start, CardVerb.start), (offers.startHere, .startHere),
                (offers.refine, .refine), (offers.done, .done),
                (offers.reviewMerge, .reviewMerge), (offers.merge, .merge),
                (offers.fix, .fix), (offers.reviewRun, .reviewRun),
                (offers.reviewed, .markRead), (offers.promote, .promote),
            ] where !offered {
                XCTAssertFalse(all.contains(verb(one)), "\(name): \(one.rawValue)")
            }
        }
    }

    /// A card a Lead holds in the merge line offers no Review & merge on the
    /// board, and keeps it in the list of its own window.
    func testTheWindowKeepsReviewAndMergeForACardInLine() {
        let held = card("done") {
            $0.worktreeBranch = "card/x"
            $0.reviewMergeOffered = true
            $0.mergeSpot = MergeSpot(state: "held", place: 2, action: "next")
        }
        var facts = BoardCardMenu.Facts()
        facts.chrome = chrome()
        XCTAssertFalse(ids(BoardCardMenu.entries(card: held, facts: facts))
            .contains(verb(.reviewMerge)))
        facts.inWindow = true
        XCTAssertTrue(ids(BoardCardMenu.entries(card: held, facts: facts))
            .contains(verb(.reviewMerge)))
    }

    func testAHeldVerbIsNotOfferedAgain() {
        let chrome = chrome()
        let card = card("backlog") { $0.planPath = "/p/plan.md" }
        var facts = BoardCardMenu.Facts()
        facts.chrome = chrome
        facts.held = .start
        let entries = BoardCardMenu.rightClick(card: card, facts: facts, main: .start)
        XCTAssertFalse(ids(entries).contains(verb(.start)))
    }

    func testAPressOnItsWayIsNotOfferedAgain() {
        let chrome = chrome()
        let card = card("backlog") { $0.planPath = "/p/plan.md" }
        var facts = BoardCardMenu.Facts()
        facts.chrome = chrome
        facts.starting = true
        let all = ids(BoardCardMenu.rightClick(card: card, facts: facts, main: .start))
        XCTAssertFalse(all.contains(verb(.start)))
        XCTAssertFalse(all.contains("stage:in_progress"))
        facts.starting = false
        facts.verbPressed = true
        XCTAssertFalse(ids(BoardCardMenu.rightClick(card: card, facts: facts, main: nil))
            .contains("stage:done"))
    }

    func testABatchMarkedCardOffersLeaveBatchAndNoStart() {
        let card = card("backlog") {
            $0.planPath = "/p/plan.md"; $0.batch = BatchMark(rank: 1, size: 2, state: "waiting")
        }
        let all = ids(list(card, chrome()))
        XCTAssertTrue(all.contains("leaveBatch"))
        XCTAssertFalse(all.contains(verb(.start)))
    }

    func testMoveToAStageFollowsTheColumnAndTheCardsState() {
        let chrome = chrome()
        XCTAssertTrue(ids(list(card("prep"), chrome)).contains("stage:backlog"))
        XCTAssertTrue(ids(list(card("backlog"), chrome)).contains("stage:prep"))
        XCTAssertTrue(ids(list(card("backlog"), chrome)).contains("stage:done"))
        XCTAssertTrue(ids(list(card("backlog"), chrome)).contains("stage:in_progress"))
        XCTAssertFalse(ids(list(card("backlog") { $0.tool = "" }, chrome))
            .contains("stage:in_progress"), "a drop with no assistant is refused")
        XCTAssertFalse(ids(list(card("backlog") { $0.queueState = "queued" }, chrome))
            .contains("moveTo"))
        XCTAssertTrue(ids(list(card("done"), chrome)).contains("reopen"))
        XCTAssertFalse(ids(list(card("done"), chrome)).contains("moveTo"))
        XCTAssertTrue(ids(list(card("in_progress"), chrome)).contains("back"))
    }

    func testMoveUpAndDownStayWithinOneImportance() {
        let column = [BoardCardMenu.Place(id: "top", priority: "2"),
                      BoardCardMenu.Place(id: "a", priority: ""),
                      BoardCardMenu.Place(id: "b", priority: ""),
                      BoardCardMenu.Place(id: "c", priority: "")]
        XCTAssertNil(BoardCardMenu.slot(moving: "a", up: true, in: column))
        XCTAssertEqual(BoardCardMenu.slot(moving: "a", up: false, in: column), "c")
        XCTAssertEqual(BoardCardMenu.slot(moving: "b", up: false, in: column), "")
        XCTAssertEqual(BoardCardMenu.slot(moving: "c", up: true, in: column), "b")
        XCTAssertNil(BoardCardMenu.slot(moving: "c", up: false, in: column))
        XCTAssertNil(BoardCardMenu.slot(moving: "top", up: false, in: column))
    }

    func testTheButtonOfACardBeingWorkedOnIsNeverDone() {
        for worked: Bool? in [true, nil] {
            let card = card("in_progress") {
                $0.linkState = "live"; $0.sessionId = "s"; $0.beingWorked = worked
            }
            XCTAssertNil(CardMainVerb.of(card, board: chrome()))
        }
        // A card somebody holds in line offers Do next, or nothing.
        var held = card("done") {
            $0.worktreeBranch = "card/x"; $0.reviewMergeOffered = true
            $0.mergeSpot = MergeSpot(state: "held", place: 2, action: "next")
        }
        XCTAssertEqual(CardMainVerb.of(held, board: chrome()), .mergeNext)
        held.mergeSpot?.action = ""
        XCTAssertNil(CardMainVerb.of(held, board: chrome()))
    }
}
