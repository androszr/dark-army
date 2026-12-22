import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// A chat message is one run of selectable text (21 Dec 2026,
/// `plans/2026-12-21-chat-select-across-lines.md`): the builder's segments and
/// attributes, the text view's sizing and the dictation target.
@MainActor
final class ChatProseTests: XCTestCase {
    nonisolated static let reply = """
    ## The heading

    A paragraph with **bold words**, `code span`, [the site](https://example.com) \
    and [a file](file:///etc/hosts).

    - first bullet
      - nested bullet
    - third bullet

    > a quoted line

    | name | count |
    |---|---|
    | alpha | 10 |

    ```swift
    let answer = 42
    ```

    The last words.
    """

    private func text(_ source: String = reply, plain: Bool = false) throws
        -> (NSAttributedString, [ChatProse.Code]) {
        let segments = ChatProse.segments(source, base: 13, plain: plain)
        XCTAssertEqual(segments.count, 1)
        guard case .text(let text, let codes) = try XCTUnwrap(segments.first) else {
            XCTFail("expected one text segment")
            return (NSAttributedString(), [])
        }
        return (text, codes)
    }

    private func attributes(_ text: NSAttributedString, at word: String) throws
        -> [NSAttributedString.Key: Any] {
        let range = (text.string as NSString).range(of: word)
        XCTAssertNotEqual(range.location, NSNotFound, "\(word) is not in the text")
        return text.attributes(at: range.location, effectiveRange: nil)
    }

    func testOneRunHoldsEveryBlocksWordsInOrder() throws {
        let (text, _) = try text()
        var from = text.string.startIndex
        for word in ["The heading", "A paragraph", "first bullet", "nested bullet", "third bullet",
                     "a quoted line", "alpha", "let answer = 42", "The last words."] {
            let found = try XCTUnwrap(text.string.range(of: word, range: from..<text.string.endIndex),
                                      "\(word) is missing or out of order")
            from = found.upperBound
        }
    }

    func testAChartFenceSplitsTheRunIntoTextNativeText() {
        let source = "Before\n\n```chart\n| Team | Q1 |\n|---|---|\n| a | 10 |\n| b | 5 |\n```\n\nAfter"
        let segments = ChatProse.segments(source, base: 13, plain: false)
        XCTAssertEqual(segments.count, 3)
        guard segments.count == 3, case .text = segments[0], case .native = segments[1],
              case .text = segments[2] else {
            return XCTFail("expected text / native / text")
        }
    }

    func testABannerStaysAPictureBetweenTwoRuns() {
        let source = "Starting.\n\n```\n\(AgentBannerTests.auditor)\n```\n\nThen the rest."
        let segments = ChatProse.segments(source, base: 13, plain: false)
        XCTAssertEqual(segments.count, 3)
        guard segments.count == 3, case .wall = segments[1] else {
            return XCTFail("the banner should be a wall between two text runs")
        }
    }

    func testBoldBecomesABoldFont() throws {
        let (text, _) = try text()
        let font = try XCTUnwrap(try attributes(text, at: "bold words")[.font] as? NSFont)
        XCTAssertTrue(font.fontDescriptor.symbolicTraits.contains(.bold))
        let plain = try XCTUnwrap(try attributes(text, at: "A paragraph")[.font] as? NSFont)
        XCTAssertFalse(plain.fontDescriptor.symbolicTraits.contains(.bold))
    }

    func testACodeSpanIsMonospacedOnATintedGround() throws {
        let (text, _) = try text()
        let look = try attributes(text, at: "code span")
        let font = try XCTUnwrap(look[.font] as? NSFont)
        XCTAssertTrue(font.isFixedPitch)
        XCTAssertNotNil(look[.backgroundColor])
    }

    func testOnlyAWebLinkStaysALink() throws {
        let (text, _) = try text()
        let web = try attributes(text, at: "the site")[.link] as? URL
        XCTAssertEqual(web?.host, "example.com")
        XCTAssertNil(try attributes(text, at: "a file")[.link])
    }

    func testAHeadingIsLargerAndBolderThanAParagraph() throws {
        let (text, _) = try text()
        let heading = try XCTUnwrap(try attributes(text, at: "The heading")[.font] as? NSFont)
        let body = try XCTUnwrap(try attributes(text, at: "A paragraph")[.font] as? NSFont)
        XCTAssertGreaterThan(heading.pointSize, body.pointSize)
        XCTAssertTrue(heading.fontDescriptor.symbolicTraits.contains(.bold))
    }

    func testABulletHangsUnderItsMarker() throws {
        let (text, _) = try text()
        let nested = try XCTUnwrap(try attributes(text, at: "nested bullet")[.paragraphStyle]
                                   as? NSParagraphStyle)
        let top = try XCTUnwrap(try attributes(text, at: "first bullet")[.paragraphStyle]
                                as? NSParagraphStyle)
        XCTAssertGreaterThan(nested.firstLineHeadIndent, top.firstLineHeadIndent)
        XCTAssertGreaterThan(top.headIndent, top.firstLineHeadIndent)
    }

    func testTheFenceKeepsItsTextAndOneBox() throws {
        let (text, codes) = try text()
        XCTAssertEqual(codes.count, 1)
        XCTAssertEqual(codes.first?.text, "let answer = 42")
        XCTAssertEqual(codes.first?.lang, "swift")
        let style = try XCTUnwrap(try attributes(text, at: "let answer")[.paragraphStyle]
                                  as? NSParagraphStyle)
        XCTAssertTrue(style.textBlocks.contains { $0 === codes.first?.block })
        XCTAssertEqual(style.lineBreakMode, .byCharWrapping)
    }

    func testAPersonsWordsStayVerbatim() throws {
        let (text, codes) = try text("# not a heading\n- nor a **bullet**", plain: true)
        XCTAssertEqual(text.string, "# not a heading\n- nor a **bullet**")
        XCTAssertTrue(codes.isEmpty)
    }

    func testASelectionOverTheWholeRunCrossesTheFirstAndLastBlocks() throws {
        let (text, _) = try text()
        let view = ChatProseTextView(usingTextLayoutManager: false)
        view.textStorage?.setAttributedString(text)
        view.setSelectedRange(NSRange(location: 0, length: view.string.count))
        let held = view.attributedSubstring(forProposedRange: view.selectedRange(), actualRange: nil)
        XCTAssertTrue(held?.string.contains("The heading") == true)
        XCTAssertTrue(held?.string.contains("nested bullet") == true)
        XCTAssertTrue(held?.string.contains("The last words.") == true)
    }

    func testTheViewIsTallerWhenNarrowerAndLaysOutOncePerWidth() throws {
        let (text, codes) = try text()
        let run = ChatProseRun(key: "k", text: text, codes: codes, messageId: 0,
                               selection: CommTranscriptSelection())
        let view = ChatProseTextView(usingTextLayoutManager: false)
        view.textStorage?.setAttributedString(text)
        view.textContainerInset = .zero
        view.textContainer?.lineFragmentPadding = 0
        let coordinator = run.makeCoordinator()
        let narrow = coordinator.size(of: view, width: 300)
        let wide = coordinator.size(of: view, width: 600)
        XCTAssertGreaterThan(narrow.height, wide.height)
        #if DEBUG
        XCTAssertEqual(coordinator.layouts, 2)
        _ = coordinator.size(of: view, width: 300)
        XCTAssertEqual(coordinator.layouts, 2, "the same width is measured once")
        #endif
    }

    func testASettledMessageIsBuiltOnceAndNeverReparsed() {
        #if DEBUG
        let source = "Memo test \(UUID().uuidString)\n\n- one\n- two"
        _ = ChatProse.segments(source, base: 13, plain: false)
        let builds = ChatProse.builds, parses = Markdown.parses, inlines = Markdown.inlines
        _ = ChatProse.segments(source, base: 13, plain: false)
        XCTAssertEqual(ChatProse.builds, builds)
        XCTAssertEqual(Markdown.parses, parses)
        XCTAssertEqual(Markdown.inlines, inlines)
        #endif
    }

    func testTheTextViewIsReadOnlyAndSelectable() {
        let view = ChatProseTextView(usingTextLayoutManager: false)
        view.isEditable = false
        view.isSelectable = true
        XCTAssertNotNil(view.layoutManager, "TextKit 1: a text block's box needs a layout manager")
        XCTAssertFalse(view.isEditable)
    }

    func testDictationSkipsAReadOnlyMessageForTheEditableField() {
        let root = NSView()
        let message = NSTextView()
        message.isEditable = false
        let field = NSTextView()
        field.isEditable = true
        root.addSubview(message)
        root.addSubview(field)
        XCTAssertTrue(DictationFocus.promotionTarget(current: message, root: root) === field)
        XCTAssertTrue(DictationFocus.promotionTarget(current: field, root: root) === field)
        XCTAssertTrue(DictationFocus.promotionTarget(current: nil, root: root) === field)
        XCTAssertNil(DictationFocus.promotionTarget(current: message, root: NSView()))
    }
}
