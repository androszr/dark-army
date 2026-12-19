import XCTest
@testable import BobPanel

/// A goal card's mission map (`GoalMap`, in `AutopilotModels.swift`, copied
/// to the phone): how the Autopilot page's cards sort into done, now, next,
/// ahead and held.
final class GoalMapTests: XCTestCase {
    private func row(_ id: String, number: Int, step: Int = 0, chip: String = "",
                     route: String = "", words: String = "") -> AutopilotCardRow {
        var r = AutopilotCardRow()
        r.cardId = id
        r.number = number
        r.step = step
        r.title = "T\(id)"
        r.chip = chip
        r.chipWords = chip
        r.routeState = route
        r.routeWords = words
        return r
    }

    func testARoutedGoalSortsByRouteStateAndDropsReplacedSteps() {
        let stops = GoalMap.stops([
            row("a", number: 1, step: 1, chip: "merged", route: "done"),
            row("b", number: 2, step: 2, chip: "building", route: "running", words: "Step 2 · running"),
            row("c", number: 3, step: 3, chip: "planned", route: "next"),
            row("d", number: 4, step: 4, chip: "planned", route: "waiting"),
            row("e", number: 5, chip: "replaced", route: "replaced"),
        ])
        XCTAssertEqual(stops.map(\.mark), [.done, .now, .next, .ahead])
        XCTAssertEqual(stops[1].words, "Step 2 · running")
        XCTAssertEqual(GoalMap.focus(stops)?.id, "b")
        XCTAssertEqual(GoalMap.place(stops), "Step 2 of 4")
        XCTAssertEqual(GoalMap.ahead(stops).map(\.id), ["c", "d"])
    }

    func testAnUnroutedGoalReadsChipsAndNamesItsFirstWaitingCardNext() {
        let stops = GoalMap.stops([
            row("a", number: 1, chip: "merged"),
            row("b", number: 2, chip: "planned"),
            row("c", number: 3, chip: "queued"),
        ])
        XCTAssertEqual(stops.map(\.mark), [.done, .next, .ahead])
        XCTAssertEqual(stops[1].words, "planned")
    }

    func testAHeldStepIsTheFocusWhenNothingRuns() {
        let stops = GoalMap.stops([
            row("a", number: 1, step: 1, chip: "merged", route: "done"),
            row("b", number: 2, step: 2, chip: "conflict", route: "held"),
            row("c", number: 3, step: 3, chip: "planned", route: "waiting"),
        ])
        XCTAssertEqual(GoalMap.focus(stops)?.id, "b")
        XCTAssertEqual(GoalMap.held(stops).count, 1)
    }

    func testTailAndHeadCountWhatTheyLeaveOut() {
        let stops = GoalMap.stops((1...7).map { row("s\($0)", number: $0, chip: "merged") })
        XCTAssertEqual(GoalMap.tail(stops, limit: 3).shown.map(\.id), ["s5", "s6", "s7"])
        XCTAssertEqual(GoalMap.tail(stops, limit: 3).hidden, 4)
        XCTAssertEqual(GoalMap.head(stops, limit: 10).hidden, 0)
    }

    func testTheStepNumberDecodesAndIsZeroWhenAbsent() throws {
        let rows = try JSONDecoder().decode([AutopilotCardRow].self,
                                            from: Data(#"[{"step": 4}, {}]"#.utf8))
        XCTAssertEqual(rows.map(\.step), [4, 0])
    }

    func testNoStopsHaveNoFocusAndNoPlace() {
        XCTAssertNil(GoalMap.focus([]))
        XCTAssertEqual(GoalMap.place([]), "")
    }
}
