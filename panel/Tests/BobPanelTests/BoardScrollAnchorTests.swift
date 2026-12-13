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
}
