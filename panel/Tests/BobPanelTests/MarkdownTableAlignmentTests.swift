import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// A table honours its alignment row, and an unmarked column of figures draws
/// on the right. The pure rules first, then the drawing.
final class MarkdownTableAlignmentTests: XCTestCase {

    func testTheAlignmentRowIsReadCellByCell() {
        XCTAssertEqual(Markdown.alignmentRow(["---", ":---", "---:", ":---:", " --: "]),
                       [nil, .leading, .trailing, .center, .trailing])
    }

    func testFiguresAreNumberLike() {
        for cell in ["42", "-3", "+7", "−2", "1,234", "1,234,567.89", "3.5", "$1.20", "€40",
                     "12%", "42 min", "42min", "1.2k", "850 tokens", "1h 42m", "3m 05s",
                     "250ms", "**$4.10**", "`17`"] {
            XCTAssertTrue(Markdown.isNumberLike(cell), cell)
        }
    }

    func testOtherThingsAreNotNumberLike() {
        for cell in ["", "—", "-", "0.9.0", "2026-12-20", "6a39fdb", "1,5", "12,34", "3–5",
                     "about 4", "4 things", "n/a", "$", "%"] {
            XCTAssertFalse(Markdown.isNumberLike(cell), cell)
        }
    }

    func testAnExplicitRowWins() {
        let text = "| a | b | c | d |\n|---|---:|:---:|:---|\n| x | y | z | w |"
        XCTAssertEqual(Markdown.tableAlignments(text), [.leading, .trailing, .center, .leading])
        let figures = "| a | b |\n|:---|---|\n| 1 | 2 |"
        XCTAssertEqual(Markdown.tableAlignments(figures), [.leading, .trailing])
    }

    func testAnUnmarkedColumnOfFiguresIsTrailingAndPlaceholdersAreIgnored() {
        let text = "| Name | Cost |\n|---|---|\n| a | $1.20 |\n| b | — |\n| c | $0.40 |"
        XCTAssertEqual(Markdown.tableAlignments(text), [.leading, .trailing])
    }

    func testColumnsThatAreNotFiguresStayLeading() {
        let dashes = "| a | b |\n|---|---|\n| x | — |\n| y |  |"
        XCTAssertEqual(Markdown.tableAlignments(dashes), [.leading, .leading])
        let oneWord = "| a | b |\n|---|---|\n| x | 1 |\n| y | many |"
        XCTAssertEqual(Markdown.tableAlignments(oneWord), [.leading, .leading])
    }

    func testTheHeaderIsNotTestedAndNoRowStillGetsTheDefault() {
        let text = "| Words | n |\n| a | 1 |\n| b | 2 |"
        XCTAssertEqual(Markdown.tableAlignments(text), [.leading, .trailing])
    }

    func testARaggedRowIsPaddedAndTheCountMatches() {
        let text = "| a | b | c |\n|---|---|---|\n| x | 1 |\n| y | 2 | 3 |"
        XCTAssertEqual(Markdown.tableAlignments(text).count, Markdown.tableRows(text).first?.count)
        XCTAssertEqual(Markdown.tableAlignments(""), [])
    }

    // MARK: drawing

    /// The rightmost x (points) with ink inside the bottom `band` points.
    private func rightmostInk(_ source: String, width: CGFloat, band: CGFloat,
                              fromBottom: CGFloat = 0) -> CGFloat {
        let view = MarkdownText(source: source, base: 12).frame(width: width)
        let host = NSHostingView(rootView: view)
        host.frame = NSRect(x: 0, y: 0, width: width, height: 10)
        host.layoutSubtreeIfNeeded()
        let height = host.fittingSize.height
        host.frame = NSRect(x: 0, y: 0, width: width, height: height)
        host.layoutSubtreeIfNeeded()
        guard let rep = host.bitmapImageRepForCachingDisplay(in: host.bounds) else { return 0 }
        host.cacheDisplay(in: host.bounds, to: rep)
        let scale = CGFloat(rep.pixelsWide) / width
        let bottom = rep.pixelsHigh - Int(fromBottom * scale)
        let top = max(0, bottom - Int(band * scale))
        var best = 0
        for y in top..<max(top, bottom) {
            for x in stride(from: rep.pixelsWide - 1, through: best, by: -1) {
                if let c = rep.colorAt(x: x, y: y), c.alphaComponent > 0.5 { best = max(best, x); break }
            }
        }
        return CGFloat(best) / scale
    }

    private func table(_ rule: String) -> String {
        "| Name | Cost of the whole run |\n\(rule)\n| alpha | $1 |"
    }

    func testATrailingMarkDrawsFurtherRightThanALeadingOne() {
        let right = rightmostInk(table("|---|---:|"), width: 400, band: 14)
        let left = rightmostInk(table("|---|:---|"), width: 400, band: 14)
        XCTAssertGreaterThanOrEqual(right - left, 30)
    }

    func testAnUnmarkedColumnOfFiguresDrawsOnTheRight() {
        let plain = rightmostInk(table("|---|---|"), width: 400, band: 14)
        let right = rightmostInk(table("|---|---:|"), width: 400, band: 14)
        XCTAssertEqual(plain, right, accuracy: 2)
    }

    func testAColumnOfWordsStaysOnTheLeft() {
        let src = "| Name | Note |\n\(""){RULE}\n| alpha | ok |"
        let plain = rightmostInk(src.replacingOccurrences(of: "{RULE}", with: "|---|---|"), width: 400, band: 14)
        let left = rightmostInk(src.replacingOccurrences(of: "{RULE}", with: "|---|:---|"), width: 400, band: 14)
        XCTAssertEqual(plain, left, accuracy: 2)
    }

    func testAWrappedTrailingCellKeepsItsSide() {
        let long = String(repeating: "words that wrap ", count: 8)
        let src = "| Note |\n|---:|\n| \(long) |"
        let last = rightmostInk(src, width: 200, band: 12)
        let before = rightmostInk(src, width: 200, band: 12, fromBottom: 16)
        XCTAssertEqual(last, before, accuracy: 2)
    }
}
