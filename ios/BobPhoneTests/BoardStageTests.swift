import XCTest
@testable import BobPhone

/// The Board's stage rules (`BoardStageRule`), the table
/// `host/tests/test_phone_board_stages.py` runs under `swiftc`.
final class BoardStageTests: XCTestCase {
    private func member(_ id: String, _ epic: String = "") -> BoardEpics.Member {
        BoardEpics.Member(id: id, epic: epic, rank: 0)
    }

    func testTheBoardOpensOnActive() {
        XCTAssertEqual(BoardStage.launch, .active)
        XCTAssertEqual(BoardStage.active.column, "in_progress")
        XCTAssertEqual(BoardStage.shown(queue: false), [.prep, .backlog, .active, .done])
    }

    func testWaitingCardsComeFirstAndBothHalvesKeepTheirOrder() {
        XCTAssertEqual(BoardStageRule.order(["a", "b", "c", "d"], waiting: ["c", "b"]),
                       ["b", "c", "a", "d"])
        XCTAssertEqual(BoardStageRule.order(["c", "a"], waiting: []), ["c", "a"])
    }

    func testAnEpicsWaitingCardIsListedAndStillCounted() {
        let cards = [member("a"), member("e1", "E"), member("e2", "E"), member("u", "gone")]
        let sections = BoardStageRule.sections(.backlog, cards: cards, waiting: ["e2"],
                                               epics: ["E"])
        XCTAssertEqual(sections.waiting, ["e2"])
        XCTAssertEqual(sections.groups, [BoardStageRule.Group(epic: "E", ids: ["e1", "e2"])])
        XCTAssertEqual(sections.rest, ["a", "u"])
    }

    func testAWorkingCardNeverOffersMarkAsDone() {
        for working: Bool? in [true, false, nil] {
            var facts = BoardStageRule.Facts()
            facts.working = working
            XCTAssertEqual(BoardStageRule.next(.active, facts),
                           working == false ? .done : nil, "\(String(describing: working))")
            XCTAssertTrue(BoardStageRule.rest(.active, facts).isEmpty)
            facts.answer = true
            XCTAssertEqual(BoardStageRule.next(.active, facts), .answer)
        }
    }

    func testALeavingCardOffersNothing() {
        for stage in BoardStage.allCases {
            var facts = BoardStageRule.Facts()
            facts.leaving = true
            facts.primary = .start
            facts.canRemove = true
            facts.merged = true
            XCTAssertNil(BoardStageRule.next(stage, facts))
            XCTAssertTrue(BoardStageRule.rest(stage, facts).isEmpty)
        }
    }

    func testAnEmptyStageHasOneThingToDoAndALoadingDoneNeverSaysEmpty() {
        XCTAssertEqual(BoardStageRule.empty(.prep, elsewhere: false).action, .newIdea)
        XCTAssertEqual(BoardStageRule.empty(.backlog, elsewhere: false).action, .open(.prep))
        XCTAssertEqual(BoardStageRule.empty(.done, elsewhere: true, done: .loading).action,
                       .none)
        XCTAssertEqual(BoardStageRule.empty(.active, elsewhere: true).action, .allProjects)
    }

    func testAMenuIsOnlyWhereItHasAnEntry() {
        let facts = BoardStageRule.MenuFacts()
        for stage in BoardStage.allCases {
            XCTAssertTrue(BoardStageRule.menu(stage, facts).isEmpty)
        }
    }

    func testAnOlderMacsCounterAnEpicsOrderAndAHeldLine() {
        var facts = BoardStageRule.MenuFacts()
        facts.parallel = [BoardStageRule.Parallel(root: "/r/a", name: "inkwell",
                                                  fewer: nil, more: 2)]
        XCTAssertEqual(BoardStageRule.menu(.active, facts),
                       [.parallel(root: "/r/a", name: "inkwell", to: 2)])
        XCTAssertEqual(BoardStageRule.epicOrder([
            (id: "i", column: "prep", rank: 0), (id: "d", column: "done", rank: 0),
            (id: "b", column: "backlog", rank: 1),
        ]), ["d", "b", "i"])
        XCTAssertEqual(BoardStageRule.heldLine("Merging", seconds: 4),
                       "Merging starts in 4 seconds")
    }

    func testAHeldLayoutMovesNothing() {
        let was = BoardStageRule.Sections(waiting: ["w"], groups: [], rest: ["a", "b"])
        let now = BoardStageRule.Sections(waiting: ["b"], groups: [], rest: ["n", "w", "a"])
        XCTAssertEqual(BoardStageRule.steady(now, held: was),
                       BoardStageRule.Sections(waiting: ["w"], groups: [],
                                               rest: ["a", "b", "n"]))
        XCTAssertEqual(BoardStageRule.steady(now, held: nil), now)
    }
}
