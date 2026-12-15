import XCTest
@testable import BobPanel

/// How a row sets its autopilot cards apart, tabled (`BoardAutopilot`).
final class BoardAutopilotTests: XCTestCase {

    private func m(_ id: String, kind: String = "", goal: String = "") -> BoardAutopilot.Member {
        BoardAutopilot.Member(id: id, kind: kind, goalId: goal)
    }

    func testARowWithNoAutopilotCardIsAllRest() {
        let s = BoardAutopilot.split([m("a"), m("b")])
        XCTAssertTrue(s.bands.isEmpty)
        XCTAssertEqual(s.rest, ["a", "b"])
    }

    func testPilotCardsGroupUnderTheirGoalInFirstSeenOrder() {
        let s = BoardAutopilot.split([
            m("a"), m("x1", goal: "g2"), m("y1", goal: "g1"), m("b"), m("x2", goal: "g2"),
        ])
        XCTAssertEqual(s.bands.map(\.goal), ["g2", "g1"])
        XCTAssertEqual(s.bands.map(\.ids), [["x1", "x2"], ["y1"]])
        XCTAssertEqual(s.rest, ["a", "b"])
    }

    func testTheGoalCardLeadsItsOwnBand() {
        let s = BoardAutopilot.split([m("c1", goal: "g"), m("g", kind: "goal"), m("c2", goal: "g")])
        XCTAssertEqual(s.bands.map(\.ids), [["g", "c1", "c2"]])
        XCTAssertEqual(s.rest, [])
    }

    func testABlankGoalIdIsAPersonsOwnCard() {
        XCTAssertEqual(BoardAutopilot.goal(of: m("a", goal: "  ")), "")
        XCTAssertEqual(BoardAutopilot.goal(of: m("g", kind: "goal")), "g")
    }

    func testFoldKeyIsPerGoalAndRowAndNeverLooksLikeAnEpic() {
        XCTAssertEqual(BoardAutopilot.foldKey(goal: "g", row: "done"), "auto:g:done")
        XCTAssertNotEqual(BoardAutopilot.foldKey(goal: "g", row: "done"),
                          BoardAutopilot.foldKey(goal: "g", row: "backlog"))
    }

    func testTitleNamesTheGoal() {
        XCTAssertEqual(BoardAutopilot.title(goalTitle: " Swift test diet "),
                       "Autopilot · Swift test diet")
        XCTAssertEqual(BoardAutopilot.title(goalTitle: ""), "Autopilot")
    }
}
