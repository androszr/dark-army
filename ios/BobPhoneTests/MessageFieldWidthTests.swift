import UIKit
import XCTest
@testable import BobPhone

/// How many letters fit on a line of the message field.
@MainActor
final class MessageFieldWidthTests: XCTestCase {
    private let message = String(
        repeating: "Please look again at the trail search and tell me what is left to do. ",
        count: 4)

    private func mean(_ counts: [Int]) -> Double {
        guard !counts.isEmpty else { return 0 }
        return Double(counts.reduce(0, +)) / Double(counts.count)
    }

    func testALineHoldsAboutFortyLetters() throws {
        for (width, least) in [(CGFloat(402), 40.0), (393, 40), (375, 36)] {
            for focused in [false, true] {
                let field = try MessageFieldHarness(width: width)
                defer { field.close() }
                field.drafts.setText(message, for: ChatDrafts.chiefKey)
                field.box.focused = focused
                field.settle(1.0) {
                    field.textView.map { mean(field.fullLines($0)) >= least } == true
                }
                let view = try XCTUnwrap(field.textView)
                let lines = field.fullLines(view)
                XCTAssertFalse(lines.isEmpty, "the message did not wrap")
                XCTAssertGreaterThanOrEqual(mean(lines), least,
                    "\(width) pt, keyboard \(focused): \(mean(lines))")
            }
        }
    }

    func testAtTheLargestSizeTheWordsTakeTheShellsWidth() throws {
        let field = try MessageFieldHarness(width: 393, size: .accessibilityExtraExtraExtraLarge)
        defer { field.close() }
        field.drafts.setText(message, for: ChatDrafts.chiefKey)
        field.settle(1.0) { (field.textView?.bounds.width ?? 0) > 300 }
        let view = try XCTUnwrap(field.textView)
        XCTAssertGreaterThan(view.bounds.width, 300)
        XCTAssertGreaterThanOrEqual(MessageField.plusSide, 44)
        XCTAssertGreaterThanOrEqual(MessageField.roundSide, 44)
    }

    func testAtTheLargestSizeThePlaceholderIsNotCut() throws {
        let field = try MessageFieldHarness(width: 393, size: .accessibilityExtraExtraExtraLarge)
        defer { field.close() }
        field.settle(1.0) {
            guard let view = field.textView?.superview as? CyberFieldView else { return false }
            let wanted = view.placeholder.sizeThatFits(
                CGSize(width: view.bounds.width, height: .greatestFiniteMagnitude)).height
            return view.bounds.width > 300
                && view.bounds.height + 1 >= min(wanted, 4 * view.placeholder.font.lineHeight)
        }
        let view = try XCTUnwrap(field.textView?.superview as? CyberFieldView)
        let wanted = view.placeholder.sizeThatFits(
            CGSize(width: view.bounds.width, height: .greatestFiniteMagnitude)).height
        XCTAssertGreaterThanOrEqual(view.bounds.height + 1,
                                    min(wanted, 4 * view.placeholder.font.lineHeight))
    }

    /// The pull's strip is padding only, so no button under it loses height.
    func testThePullEdgeStaysInThePaddingAboveTheButtons() {
        XCTAssertLessThanOrEqual(MessageField.pullEdge,
                                 MessageField.shellOuter + MessageField.shellInset)
        XCTAssertGreaterThanOrEqual(min(MessageField.plusSide, MessageField.roundSide), 44)
    }
}
