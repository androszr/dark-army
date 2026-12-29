import XCTest
@testable import BobPanel

/// The row heading and the row's tiles are two views writing one shared
/// hover slot, and `noteHover` clears the slot on a leave only while it
/// still holds the leaver's own value. That test only works while every
/// view writes a *distinct* value — so the heading has its own case,
/// `.heading`, and both views read the row through `row` to draw one tint.
/// Pinned here because the failure was a drag from the pinned heading down
/// into the row's top padding: tiles-enter, then heading-leave, and the
/// leave wiped the tint the tiles had just set.
final class BoardDropTargetTests: XCTestCase {
    func testHeadingAndTilesAreDistinctValuesOfOneRow() {
        XCTAssertNotEqual(BoardDropTarget.heading(.backlog),
                          BoardDropTarget.column(.backlog))
        XCTAssertEqual(BoardDropTarget.heading(.backlog).row, .backlog)
        XCTAssertEqual(BoardDropTarget.column(.backlog).row, .backlog)
        XCTAssertNil(BoardDropTarget.gap(.backlog, beforeId: "").row)
        XCTAssertNil(BoardDropTarget.card("c1").row)
    }
}
