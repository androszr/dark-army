import Combine
import XCTest
@testable import BobPanel

/// The drag hover, fanned out per row (14 Nov 2026): a hover step publishes
/// only the rows it concerns, an equal target publishes nothing, and the
/// moved `noteHover` / `takeDrop` rule gives `BoardDropTargetTests`' answers.
@MainActor
final class BoardDragStateTests: XCTestCase {
    private func watch(_ drag: BoardDragState) -> ([BoardColumn: Int], () -> [BoardColumn: Int]) {
        final class Counts { var n: [BoardColumn: Int] = [:] }
        let counts = Counts()
        var sinks: [AnyCancellable] = []
        for column in BoardColumn.allCases {
            counts.n[column] = 0
            sinks.append(drag.row(column).objectWillChange.sink { counts.n[column, default: 0] += 1 })
        }
        keep.append(contentsOf: sinks)
        return (counts.n, { counts.n })
    }
    private var keep: [AnyCancellable] = []

    func testAHoverStepPublishesOnlyItsRow() {
        let drag = BoardDragState()
        let (_, read) = watch(drag)

        drag.noteHover(.column(.inProgress), hovering: true)
        XCTAssertEqual(read()[.inProgress], 1)
        for c in [BoardColumn.prep, .backlog, .done] { XCTAssertEqual(read()[c], 0) }

        drag.noteHover(.gap(.backlog, beforeId: "x"), hovering: true)
        XCTAssertEqual(read()[.backlog], 1)
        XCTAssertEqual(read()[.inProgress], 2, "its target went nil")

        drag.noteHover(.gap(.backlog, beforeId: "x"), hovering: false)
        drag.noteHover(.card("a"), row: .backlog, hovering: true)
        XCTAssertEqual(read()[.backlog], 3)
        XCTAssertEqual(read()[.prep], 0)
        XCTAssertEqual(read()[.done], 0)

        drag.noteHover(.card("a"), row: .backlog, hovering: false)
        let before = read()
        drag.noteHover(.card("a"), hovering: true)
        for c in BoardColumn.allCases {
            XCTAssertEqual(read()[c]!, before[c]! + 1, "an untagged card fans to every row")
        }
    }

    func testAnEqualTargetDoesNotRepublish() {
        let drag = BoardDragState()
        let (_, read) = watch(drag)
        drag.noteHover(.column(.backlog), hovering: true)
        drag.noteHover(.column(.backlog), hovering: true)
        XCTAssertEqual(read()[.backlog], 1)
    }

    func testTheLatchAndTheResolutionAreUnchanged() {
        var drag = BoardDragState()
        // A late heading leave keeps the tiles' tint.
        drag.noteHover(.heading(.backlog), hovering: true)
        XCTAssertEqual(drag.dropTarget?.row, .backlog)
        drag.noteHover(.column(.backlog), hovering: true)
        drag.noteHover(.heading(.backlog), hovering: false)
        XCTAssertEqual(drag.dropTarget, .column(.backlog))

        // Tiles leaving after a heading enter keep the heading.
        drag = BoardDragState()
        drag.noteHover(.column(.done), hovering: true)
        drag.noteHover(.heading(.done), hovering: true)
        drag.noteHover(.column(.done), hovering: false)
        XCTAssertEqual(drag.dropTarget, .heading(.done))

        // A drop on the heading resolves to the heading.
        drag = BoardDragState()
        drag.noteHover(.heading(.inProgress), hovering: true)
        drag.noteHover(.heading(.inProgress), hovering: false)
        XCTAssertEqual(drag.takeDrop(fallback: .column(.inProgress)), .heading(.inProgress))

        // The latch survives the leave, is consumed once, and a leftover
        // column enter after the drop starts no second session.
        drag = BoardDragState()
        drag.noteHover(.card("a"), row: .backlog, hovering: true)
        drag.noteHover(.card("a"), row: .backlog, hovering: false)
        XCTAssertNil(drag.dropTarget)
        XCTAssertEqual(drag.takeDrop(fallback: .column(.backlog)), .card("a"))
        XCTAssertNil(drag.takeDrop(fallback: .column(.backlog)))
        drag.noteHover(.column(.backlog), hovering: true)
        XCTAssertNil(drag.dropTarget)
    }
}
