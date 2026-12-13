import XCTest
@testable import BobPanel

/// `Board.pilotLine(goal:)` — the small line over a goal pilot's row in the
/// agents list, saying which of the goal's own cards is running or next, so
/// a person can see what the autopilot is working on from the list alone.
final class PilotLineTests: XCTestCase {
    private func card(_ id: String, _ title: String, column: String,
                      kind: String = "", goal: String = "") -> BoardCard {
        var c = BoardCard()
        c.id = id
        c.title = title
        c.column = column
        c.kind = kind
        c.goalId = goal
        return c
    }

    private func board(_ cards: [BoardCard]) -> Board {
        var b = Board()
        b.cards = cards
        return b
    }

    private let goal = { () -> BoardCard in
        var c = BoardCard()
        c.id = "G"
        c.title = "Goal: A sim-style layout editor"
        c.column = "in_progress"
        c.kind = "goal"
        return c
    }()

    func testRunningChildLeads() {
        let b = board([goal,
                       card("a", "Find stations by track", column: "done", goal: "G"),
                       card("b", "Let any joined-up track run", column: "in_progress", goal: "G"),
                       card("c", "Buffer stops", column: "backlog", goal: "G")])
        XCTAssertEqual(b.pilotLine(goal: goal),
                       "autopilot · running: Let any joined-up track run · 1 of 3 done")
    }

    func testNextChildWhenNothingRuns() {
        let b = board([goal,
                       card("a", "Find stations by track", column: "backlog", goal: "G"),
                       card("b", "Buffer stops", column: "backlog", goal: "G"),
                       card("x", "Someone else's card", column: "in_progress")])
        XCTAssertEqual(b.pilotLine(goal: goal),
                       "autopilot · next: Find stations by track · 0 of 2 done")
    }

    func testNoChildrenYetSaysPlanning() {
        XCTAssertEqual(board([goal]).pilotLine(goal: goal), "autopilot · planning")
    }

    func testSeveralRunningCountTheRest() {
        let b = board([goal,
                       card("a", "One", column: "in_progress", goal: "G"),
                       card("b", "Two", column: "in_progress", goal: "G")])
        XCTAssertEqual(b.pilotLine(goal: goal), "autopilot · running: One +1 · 0 of 2 done")
    }

    func testOrdinaryCardHasNoLine() {
        let plain = card("p", "Plain", column: "in_progress")
        XCTAssertEqual(board([plain]).pilotLine(goal: plain), "")
    }

    func testGoalIdDecodesAndIsTolerantWhenAbsent() throws {
        let with = try JSONDecoder().decode(BoardCard.self,
            from: Data(#"{"id":"a","title":"t","goal_id":"G"}"#.utf8))
        XCTAssertEqual(with.goalId, "G")
        let without = try JSONDecoder().decode(BoardCard.self,
            from: Data(#"{"id":"a","title":"t"}"#.utf8))
        XCTAssertEqual(without.goalId, "")
    }

    func testGoalOnAndGoalMergingDecodeAndAreFalseWhenAbsent() throws {
        let with = try JSONDecoder().decode(BoardCard.self,
            from: Data(#"{"id":"a","title":"t","goal_on":true,"goal_merging":true}"#.utf8))
        XCTAssertTrue(with.goalOn)
        XCTAssertTrue(with.goalMerging)
        let without = try JSONDecoder().decode(BoardCard.self,
            from: Data(#"{"id":"a","title":"t"}"#.utf8))
        XCTAssertFalse(without.goalOn)
        XCTAssertFalse(without.goalMerging)
    }

    func testRowPutsThePilotLineOnTopAndKeepsAHelperFirst() throws {
        let a = try JSONDecoder().decode(Agent.self, from: Data(#"{"session_id":"s1","name":"Pilot"}"#.utf8))
        let lines = ProcessRow.commandLines(for: a, cardLine: "Goal: X",
                                            pilotLine: "autopilot · next: Y")
        XCTAssertEqual(lines.top, "autopilot · next: Y")
        XCTAssertEqual(lines.title, "Goal: X")

        let busy = try JSONDecoder().decode(Agent.self, from: Data("""
        {"session_id":"s1","name":"Pilot","subagents":1,
         "subagent_rows":[{"agent_id":"h","subagent_type":"bc-planner"}]}
        """.utf8))
        XCTAssertEqual(ProcessRow.commandLines(for: busy, cardLine: "Goal: X",
                                               pilotLine: "autopilot · next: Y").top,
                       "bc-planner · autopilot · next: Y")
    }
}
