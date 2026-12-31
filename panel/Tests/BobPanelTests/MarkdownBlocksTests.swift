import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The three native blocks, grouped and drawn: a good block is `.native`, a
/// broken one, an unknown kind and an unclosed fence stay the code block they
/// always were, and each kind measures a real height at a phone and a Mac
/// width.
final class MarkdownBlocksTests: XCTestCase {

    private let chart = "```chart\n| Team | Q1 |\n|---|---|\n| a | 10 |\n| b | 5 |\n```"
    private let compare = "```compare\n| Option | Cost | Risk |\n|---|---|---|\n"
        + "| Alpha | low | a rather long note that wraps on a narrow screen |\n"
        + "| Beta | high | low |\n```"
    private let checklist = "```checklist\n- [ ] open it\n- [x] tick it\n3. numbered\n```"

    private func pieces(_ source: String) -> [MarkdownPiece] {
        MarkdownPiece.group(Markdown.blocks(source))
    }

    private func isNative(_ piece: MarkdownPiece) -> Bool {
        if case .native = piece { return true }
        return false
    }

    private func isCode(_ piece: MarkdownPiece) -> Bool {
        if case .block(let block) = piece, case .code = block.kind { return true }
        return false
    }

    func testAGoodBlockOfEachKindGroupsAsNative() {
        for source in [chart, compare, checklist] {
            let grouped = pieces(source)
            XCTAssertEqual(grouped.count, 1)
            XCTAssertTrue(isNative(grouped[0]), "not native: \(source)")
        }
    }

    func testABrokenBlockStaysAnOrdinaryCodeBlock() {
        let broken = "```chart\n| Team | Q1 |\n|---|---|\n| a | many |\n```"
        let grouped = pieces(broken)
        XCTAssertEqual(grouped.count, 1)
        XCTAssertTrue(isCode(grouped[0]))
        // A fence still being written is broken too.
        let unclosed = pieces("```checklist\n- [ ] still being written")
        XCTAssertEqual(unclosed.count, 1)
        XCTAssertTrue(isCode(unclosed[0]))
    }

    func testAnUnknownKindStaysAnOrdinaryCodeBlock() {
        let grouped = pieces("```choice\n- [ ] a\n- [ ] b\n```")
        XCTAssertEqual(grouped.count, 1)
        XCTAssertTrue(isCode(grouped[0]))
    }

    func testTheTextSwitchShowsTheFencedBodyVerbatim() {
        let grouped = pieces(chart)
        guard case .native(_, _, let source) = grouped[0] else {
            return XCTFail("not native")
        }
        XCTAssertEqual(source.text, "| Team | Q1 |\n|---|---|\n| a | 10 |\n| b | 5 |")
        XCTAssertEqual(source.lang, "chart")
    }

    func testABannerStillGroupsAsAWall() throws {
        let banner = "```\n\(AgentBannerTests.auditor)\n```"
        XCTAssertNotNil(AgentBanner.parse(AgentBannerTests.auditor))
        let grouped = pieces(banner)
        XCTAssertEqual(grouped.count, 1)
        guard case .wall(_, let banners) = grouped[0] else {
            return XCTFail("a banner no longer groups as a wall")
        }
        XCTAssertEqual(banners.count, 1)
    }

    func testProseAroundABlockIsKept() {
        let grouped = pieces("Before\n\n\(chart)\n\nAfter")
        XCTAssertEqual(grouped.count, 3)
        XCTAssertTrue(isNative(grouped[1]))
    }

    private func height(_ source: String, width: CGFloat) -> CGFloat {
        let view = MarkdownText(source: source, base: 12).frame(width: width)
        let host = NSHostingView(rootView: view)
        host.frame = NSRect(x: 0, y: 0, width: width, height: 10)
        host.layoutSubtreeIfNeeded()
        return host.fittingSize.height
    }

    func testEachKindMeasuresARealHeightAtPhoneAndMacWidth() {
        for source in [chart, compare, checklist] {
            for width in [320.0, 900.0] {
                let measured = height(source, width: width)
                XCTAssertTrue(measured.isFinite)
                XCTAssertGreaterThan(measured, 40, "\(source) at \(width)")
            }
        }
    }

    func testACompareReflowsRatherThanOverflowing() {
        XCTAssertGreaterThan(height(compare, width: 320), height(compare, width: 900))
    }
}
