import XCTest
@testable import BobPanel

/// The field's window of whole lines, the iPhone's rule on the Mac's copy.
final class FieldLinesTests: XCTestCase {
    private let plain = (0..<10).map { FieldLines.Line(top: Double($0) * 17, height: 17) }

    func testTheControlsGoUnderFromTheSecondLine() {
        XCTAssertFalse(FieldLines.controlsUnder(linesAtOneRowWidth: 1, accessibility: false))
        XCTAssertTrue(FieldLines.controlsUnder(linesAtOneRowWidth: 2, accessibility: false))
        XCTAssertTrue(FieldLines.controlsUnder(linesAtOneRowWidth: 1, accessibility: true))
    }

    func testTheCaretsLineIsReachedByTheFewestLines() {
        XCTAssertEqual(FieldLines.window(lines: plain, limit: 4, caret: 9, offset: 0),
                       .init(offset: 102, height: 68, first: 6))
        XCTAssertEqual(FieldLines.window(lines: plain, limit: 4, caret: 5, offset: 102),
                       .init(offset: 85, height: 68, first: 5))
        XCTAssertEqual(FieldLines.window(lines: plain, limit: 4, caret: 7, offset: 102),
                       .init(offset: 102, height: 68, first: 6), "already in view: nothing moves")
    }

    func testAScrollRestsOnAWholeLineAndATallLineIsKept() {
        XCTAssertEqual(FieldLines.settled(lines: plain, limit: 4, offset: 40).offset, 34)
        var tall = plain
        tall[1].height = 25
        for i in 2..<10 { tall[i].top += 8 }
        XCTAssertEqual(FieldLines.window(lines: tall, limit: 3, caret: 0, offset: 0),
                       .init(offset: 0, height: 59, first: 0))
    }
}
