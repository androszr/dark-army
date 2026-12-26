import XCTest
@testable import BobPhone

/// Which line stands at the top of the message field, and when the buttons go
/// under the words (`FieldLines`).
final class FieldLinesTests: XCTestCase {
    private func lines(_ n: Int) -> [FieldLines.Line] {
        (0..<n).map { FieldLines.Line(top: Double($0) * 22, height: 22) }
    }

    func testTheCaretsLineIsAlwaysWholeAndTheTopLineNeverCut() {
        let many = lines(20)
        for limit in 1...20 {
            for caret in 0..<20 {
                for offset in [0.0, 11, 130, 264, 900] {
                    let got = FieldLines.window(lines: many, limit: limit,
                                                caret: caret, offset: offset)
                    XCTAssertEqual(got.offset, many[got.first].top)
                    XCTAssertGreaterThanOrEqual(many[caret].top, got.offset)
                    XCTAssertLessThanOrEqual(many[caret].top + 22, got.offset + got.height)
                }
            }
        }
    }

    func testItMovesNoFurtherThanNeeded() {
        let many = lines(20)
        XCTAssertEqual(FieldLines.window(lines: many, limit: 8, caret: 19, offset: 0).first, 12)
        XCTAssertEqual(FieldLines.window(lines: many, limit: 8, caret: 15, offset: 264).first, 12)
        XCTAssertEqual(FieldLines.window(lines: many, limit: 8, caret: 11, offset: 264).first, 11)
        XCTAssertEqual(FieldLines.window(lines: many, limit: 8, caret: 0, offset: 264).offset, 0)
        let one = FieldLines.window(lines: lines(1), limit: 8, caret: 0, offset: 264)
        XCTAssertEqual(one.offset, 0)
        XCTAssertEqual(one.height, 22)
        XCTAssertEqual(FieldLines.settled(lines: many, limit: 8, offset: 34).offset, 44)
    }

    func testATallEmojiLineKeepsAWholeLineAtTheTop() {
        var tall = lines(10)
        tall[9].height = 30
        let got = FieldLines.window(lines: tall, limit: 4, caret: 9, offset: 0)
        XCTAssertEqual(got.offset, tall[6].top)
        XCTAssertEqual(got.offset + got.height, tall[9].top + 30)
    }

    func testTheShapeIsAskedAtOneWidthSoNothingFlips() {
        for length in 1...120 {
            let oneRow = (length + 25) / 26
            let first = FieldLines.controlsUnder(linesAtOneRowWidth: oneRow, accessibility: false)
            XCTAssertEqual(first, FieldLines.controlsUnder(linesAtOneRowWidth: oneRow,
                                                           accessibility: false))
            XCTAssertEqual(first, oneRow > 1)
        }
        XCTAssertTrue(FieldLines.controlsUnder(linesAtOneRowWidth: 1, accessibility: true))
    }
}
