import XCTest
@testable import BobPanel

final class BoardScrollAnchorTests: XCTestCase {
    func testAnArmedHeadingIsShiftedBackToWhereItWasPressed() {
        var clock = Date(timeIntervalSince1970: 0)
        let anchor = BoardScrollAnchor(now: { clock })
        // Before the press: only remembered, no shift.
        XCTAssertNil(anchor.report("e1", CGRect(x: 0, y: 220, width: 100, height: 30)))
        anchor.arm("e1", y: 220)
        XCTAssertTrue(anchor.isPending)
        // Another heading reporting moves nothing.
        XCTAssertNil(anchor.report("e2", CGRect(x: 0, y: 40, width: 100, height: 30)))
        // The rebuilt stack put e1 900pt lower: scroll down by 680.
        XCTAssertEqual(anchor.report("e1", CGRect(x: 0, y: 900, width: 100, height: 30)), 680)
        XCTAssertTrue(anchor.landed)
        // After the settle window the reader's own scroll is never fought.
        clock = clock.addingTimeInterval(BoardScrollAnchor.settle + 0.1)
        XCTAssertFalse(anchor.isPending)
        XCTAssertNil(anchor.report("e1", CGRect(x: 0, y: 500, width: 100, height: 30)))
    }

    func testRowAndScrollKeysAreDistinctFromEpicIds() {
        XCTAssertEqual(BoardScrollAnchor.rowKey(.backlog), "row:\(BoardColumn.backlog.rawValue)")
        XCTAssertEqual(BoardScrollAnchor.scrollId("e1"), "anchor:e1")
    }

    func testAnEpicsHeadingInEachRowIsItsOwnAnchor() {
        let backlog = BoardScrollAnchor.epicKey("e1", row: .backlog)
        let prep = BoardScrollAnchor.epicKey("e1", row: .prep)
        XCTAssertNotEqual(backlog, prep)
        XCTAssertNotEqual(backlog, "e1")
        XCTAssertNotEqual(backlog, BoardScrollAnchor.rowKey(.backlog))
        // The pressed Backlog copy is corrected; the Prep copy of the same
        // epic reporting later never steers the board.
        let anchor = BoardScrollAnchor(now: { Date(timeIntervalSince1970: 0) })
        anchor.arm(backlog, y: 300)
        XCTAssertNil(anchor.report(prep, CGRect(x: 0, y: 40, width: 100, height: 30)))
        XCTAssertEqual(anchor.report(backlog, CGRect(x: 0, y: 500, width: 100, height: 30)), 200)
    }

    func testThePinnedRowIsTheLastHeadingAboveTheTopWhoseRowStillShows() {
        func r(_ y: CGFloat) -> CGRect { CGRect(x: 0, y: y, width: 100, height: 40) }
        // At the top: nothing pins.
        XCTAssertNil(BoardScrollAnchor.pinned(tops: [r(0), r(300), r(900), r(1500)], end: 2000))
        // Scrolled into Backlog: Backlog pins, not pushed.
        let backlog = BoardScrollAnchor.pinned(tops: [r(-900), r(-200), r(600), r(1200)], end: 1800)
        XCTAssertEqual(backlog?.index, 1)
        XCTAssertEqual(backlog?.offset, 0)
        // In progress's heading climbing into Backlog's pinned copy pushes it up.
        let pushed = BoardScrollAnchor.pinned(tops: [r(-900), r(-200), r(25), r(800)], end: 1400)
        XCTAssertEqual(pushed?.index, 1)
        XCTAssertEqual(pushed?.offset, -15)
        // Past the last row: nothing pins.
        XCTAssertNil(BoardScrollAnchor.pinned(tops: [r(-3000), r(-2000), r(-1000), r(-500)], end: -10))
    }

    func testTileFlowMatchesTheAdaptiveGridsColumns() {
        let flow = TileFlow(minimum: 420, maximum: 600, hSpacing: 12, vSpacing: 8)
        XCTAssertEqual(flow.columns(for: 900).count, 2)
        XCTAssertEqual(flow.columns(for: 900).width, 444)
        XCTAssertEqual(flow.columns(for: 500).count, 1)
        XCTAssertEqual(flow.columns(for: 500).width, 500)
        XCTAssertEqual(flow.columns(for: 800).width, 600)
        XCTAssertEqual(flow.columns(for: 300).count, 1)
        // An ideal-size pass may propose an infinite width: never a trap.
        XCTAssertEqual(flow.columns(for: .infinity).count, 1)
    }
}
