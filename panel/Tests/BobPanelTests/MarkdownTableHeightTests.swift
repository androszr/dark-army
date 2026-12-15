import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// A table with one long, wrapping cell must report the height it draws.
/// The Comm chat showed the bug: a scored list's last column wrapped onto
/// twenty lines, `Grid` reported a row a few lines tall, and the rest painted
/// over the messages that followed.
final class MarkdownTableHeightTests: XCTestCase {

    private func height(_ source: String, width: CGFloat) -> CGFloat {
        let view = MarkdownText(source: source, base: 12).frame(width: width)
        let host = NSHostingView(rootView: view)
        host.frame = NSRect(x: 0, y: 0, width: width, height: 10)
        host.layoutSubtreeIfNeeded()
        return host.fittingSize.height
    }

    func testAWrappingCellMakesItsRowAsTallAsTheWrappedText() {
        let long = String(repeating: "a cell that keeps on going ", count: 30)
        let table = "| # | Idea | Note |\n|---|---|---|\n| 1 | Short | \(long) |"
        let paragraph = long
        let tableHeight = height(table, width: 360)
        // The note column is narrower than the pane, so its wrapped text is at
        // least as tall as the same words set as one paragraph across it.
        let paragraphHeight = height(paragraph, width: 360)
        XCTAssertGreaterThan(tableHeight, paragraphHeight,
                             "the table reports less height than its wrapped cell needs")
    }

    func testAShortTableKeepsItsNaturalColumns() {
        let table = "| a | b |\n|---|---|\n| 1 | 2 |"
        let tall = height(table, width: 600)
        XCTAssertLessThan(tall, 80, "a two-row table should stay two lines tall")
        XCTAssertGreaterThan(tall, 20)
    }
}
