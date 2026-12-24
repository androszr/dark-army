import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// A plan or a report is one run of selectable text
/// (`plans/2026-12-21-doc-readers-select-across.md`): a selection crosses
/// paragraphs, headings, bullets, tables and code, and one Copy takes all of
/// it. The views are hosted in a window that is never ordered front, and Copy
/// writes to a private pasteboard, never the person's.
@MainActor
final class DocumentProseTests: XCTestCase {
    private var window: NSWindow?
    private var tracked: [(String, [String: Any])] = []
    private var pasteboard: NSPasteboard!
    private var keptPasteboard: NSPasteboard!
    private var keptTrack: ((String, [String: Any]) -> Void)!

    override func setUp() async throws {
        try await super.setUp()
        _ = NSApplication.shared
        keptPasteboard = ChatProseTextView.pasteboard
        keptTrack = DocumentProse.track
        pasteboard = NSPasteboard(name: .init("document-prose-\(UUID().uuidString)"))
        ChatProseTextView.pasteboard = pasteboard
        tracked = []
        DocumentProse.track = { [unowned self] event, props in self.tracked.append((event, props)) }
    }

    override func tearDown() async throws {
        window?.contentView = nil
        window?.close()
        window = nil
        ChatProseTextView.pasteboard = keptPasteboard
        DocumentProse.track = keptTrack
        pasteboard.releaseGlobally()
        try await super.tearDown()
    }

    private let plan = """
        Opening paragraph starts here and ends with alpha.

        ## The heading in the middle

        - first bullet
        - second bullet
        - third bullet

        | name | value |
        |------|-------|
        | cell | seven |

        ```
        swift test --filter DocumentProseTests
        ```

        Closing paragraph begins with omega and carries on.
        """

    // MARK: - The harness

    private func host<V: View>(_ root: V, width: CGFloat = 520) -> NSHostingView<V> {
        let host = NSHostingView(rootView: root)
        let made = NSWindow(contentRect: NSRect(x: 0, y: 0, width: width, height: 900),
                            styleMask: [.titled], backing: .buffered, defer: false)
        made.isReleasedWhenClosed = false
        made.contentView = host
        window = made
        return host
    }

    private func texts(in root: NSView) -> [ChatProseTextView] {
        var out: [ChatProseTextView] = []
        if let hit = root as? ChatProseTextView { out.append(hit) }
        root.subviews.forEach { out += texts(in: $0) }
        return out
    }

    private func drawn<V: View>(_ host: NSHostingView<V>, count: Int,
                                file: StaticString = #filePath,
                                line: UInt = #line) throws -> [ChatProseTextView] {
        XCTAssertTrue(PumpWait.until {
            host.layoutSubtreeIfNeeded()
            let views = self.texts(in: host)
            return views.count == count && views.allSatisfy { $0.frame.height > 10 }
        }, "the document never drew \(count) runs", file: file, line: line)
        return texts(in: host)
    }

    private func document(_ source: String, reader: DocumentProse.Reader = .plan) -> DocumentProseView {
        DocumentProseView(source: source, base: 13, reader: reader)
    }

    // MARK: - The rule

    func testAnEmptySelectionIsNotCounted() {
        XCTAssertNil(DocumentProse.copiedProps(reader: .plan, selected: ""))
        XCTAssertNil(DocumentProse.copiedProps(reader: .plan, selected: " \n\n "))
    }

    func testTheParagraphsAreTheNonEmptyLinesClamped() {
        let three = DocumentProse.copiedProps(reader: .reportsPane, selected: "a\n\nb\n  \nc\n")
        XCTAssertEqual(three?["paragraphs"] as? Int, 3)
        XCTAssertEqual(three?["reader"] as? String, "reports_pane")
        let many = DocumentProse.copiedProps(
            reader: .plan, selected: Array(repeating: "x", count: 900).joined(separator: "\n"))
        XCTAssertEqual(many?["paragraphs"] as? Int, 500)
    }

    func testTheReadersAreTheDaemonsList() {
        XCTAssertEqual(DocumentProse.Reader.allCases.map(\.rawValue),
                       ["plan", "card_report", "reports_pane", "card_check",
                        "checks_window", "card_reference", "card_work"])
    }

    // MARK: - A hosted document

    func testAPlanIsOneReadOnlyRun() throws {
        let views = try drawn(host(document(plan)), count: 1)
        XCTAssertFalse(views[0].isEditable)
        XCTAssertTrue(views[0].isSelectable)
        XCTAssertNil(views[0].selection)
    }

    func testADragFromTheFirstParagraphToTheLastCopiesEverythingBetween() throws {
        let view = try drawn(host(document(plan)), count: 1)[0]
        let text = view.string as NSString
        let from = text.range(of: "ends with").location
        let to = NSMaxRange(text.range(of: "begins with omega"))
        view.setSelectedRange(NSRange(location: from, length: to - from))
        view.copy(nil)
        let copied = try XCTUnwrap(pasteboard.string(forType: .string))
        for words in ["ends with alpha.", "The heading in the middle", "first bullet",
                      "second bullet", "third bullet", "cell", "seven",
                      "swift test --filter DocumentProseTests", "Closing paragraph begins"] {
            XCTAssertTrue(copied.contains(words), words)
        }
        XCTAssertFalse(copied.contains("Opening paragraph"))
        XCTAssertNotNil(pasteboard.data(forType: .rtf))
        XCTAssertEqual(tracked.count, 1)
        XCTAssertEqual(tracked.first?.0, "document_text_copied")
        XCTAssertEqual(tracked.first?.1["reader"] as? String, "plan")
        XCTAssertGreaterThanOrEqual(tracked.first?.1["paragraphs"] as? Int ?? 0, 6)
    }

    func testSelectAllTakesTheWholeDocument() throws {
        let view = try drawn(host(document(plan)), count: 1)[0]
        view.selectAll(nil)
        XCTAssertEqual(view.selectedRange(),
                       NSRange(location: 0, length: (view.string as NSString).length))
        view.copy(nil)
        let copied = try XCTUnwrap(pasteboard.string(forType: .string))
        XCTAssertTrue(copied.contains("Opening paragraph"))
        XCTAssertTrue(copied.contains("carries on."))
    }

    func testCopyWithNothingSelectedWritesAndCountsNothing() throws {
        let view = try drawn(host(document(plan)), count: 1)[0]
        view.copy(nil)
        XCTAssertNil(pasteboard.string(forType: .string))
        XCTAssertTrue(tracked.isEmpty)
    }

    func testInABoxTheDocumentKeepsItsFullHeightAndScrolls() throws {
        let long = Array(repeating: plan, count: 3).joined(separator: "\n\n")
        let boxed = ScrollView { self.document(long).padding(8) }.frame(height: 240)
        let view = try drawn(host(boxed), count: 1)[0]
        XCTAssertGreaterThan(view.frame.height, 240)
    }

    func testTwoWidthsLayOutToTwoHeights() throws {
        let words = String(repeating: "a sentence that has to wrap somewhere. ", count: 30)
        let narrow = try drawn(host(document(words), width: 300), count: 1)[0].frame
        window?.close()
        let wide = try drawn(host(document(words), width: 800), count: 1)[0].frame
        XCTAssertGreaterThan(wide.width, narrow.width)
        XCTAssertGreaterThan(narrow.height, wide.height)
    }

    func testAChartSplitsTheDocumentAroundItsPicture() throws {
        let source = """
            Before the chart, a paragraph long enough to be drawn.

            ```chart
            | Team | Runs |
            |---|---|
            | a | 3 |
            | b | 5 |
            ```

            After the chart, another paragraph.
            """
        let views = try drawn(host(document(source)), count: 2)
        XCTAssertTrue(views.contains { $0.string.contains("Before the chart") })
        XCTAssertTrue(views.contains { $0.string.contains("After the chart") })
    }

    /// The blocks a run's paragraphs sit in, each once, with where it is drawn.
    private func blocks(of view: ChatProseTextView) throws -> [(NSTextBlock, NSRect)] {
        let storage = try XCTUnwrap(view.textStorage)
        let layout = try XCTUnwrap(view.layoutManager)
        var found: [(NSTextBlock, NSRange)] = []
        storage.enumerateAttribute(.paragraphStyle,
                                   in: NSRange(location: 0, length: storage.length)) { value, range, _ in
            for block in (value as? NSParagraphStyle)?.textBlocks ?? [] {
                if let index = found.firstIndex(where: { $0.0 === block }) {
                    found[index].1 = NSUnionRange(found[index].1, range)
                } else {
                    found.append((block, range))
                }
            }
        }
        return found.map { block, range in
            let glyphs = layout.glyphRange(forCharacterRange: range, actualCharacterRange: nil)
            return (block, layout.boundsRect(for: block, glyphRange: glyphs))
        }
    }

    /// The code box, the quote bar, the rule and the line under a table's
    /// header are all drawn, inside the view, at a narrow width and a wide one.
    func testEveryBlockIsDrawnInsideTheView() throws {
        let source = """
            Before them all, a paragraph.

            > a quoted line that is long enough to wrap at the narrow width of this test

            ---

            | name | value |
            |------|-------|
            | cell | seven |

            ```swift
            let aLongLine = "a line of code long enough to wrap at the narrow width, surely"
            ```

            After them all, a paragraph.
            """
        for width in [CGFloat(220), 860] {
            let view = try drawn(host(document(source), width: width), count: 1)[0]
            view.layoutSubtreeIfNeeded()
            let found = try blocks(of: view)
            let plain = found.filter { !($0.0 is NSTextTableBlock) }
            XCTAssertEqual(plain.count, 3, "quote, rule and code")
            for (_, rect) in found {
                XCTAssertGreaterThan(rect.width, 0, "\(width)")
                XCTAssertGreaterThan(rect.height, 0, "\(width)")
                XCTAssertGreaterThanOrEqual(rect.minX, 0, "\(width)")
                XCTAssertLessThanOrEqual(rect.maxX, view.bounds.width + 0.5, "\(width)")
                XCTAssertLessThanOrEqual(rect.maxY, view.bounds.height + 0.5, "\(width)")
            }
            let header = found.compactMap { $0.0 as? NSTextTableBlock }.filter { $0.startingRow == 0 }
            XCTAssertEqual(header.count, 2)
            XCTAssertTrue(header.allSatisfy { $0.width(for: .border, edge: .maxY) == 1 })
            let glyph = try XCTUnwrap(view.subviews.compactMap { $0 as? NSButton }.first)
            XCTAssertTrue(view.bounds.contains(glyph.frame), "\(width): \(glyph.frame)")
            let box = try XCTUnwrap(plain.map(\.1).max { $0.minY < $1.minY })
            XCTAssertTrue(box.contains(glyph.frame), "\(width): \(glyph.frame) in \(box)")
            window?.close()
        }
    }

    /// A number column stays narrow and the long-text column gets the room, at
    /// a narrow width and a wide one, with no name broken in the middle.
    func testTableColumnsAreSizedToWhatIsInThem() throws {
        let source = """
            | # | Reader | Site | Base |
            |---|--------|------|------|
            | 1 | Card window Plan tab | BoardCardSheet.planSection, the plain half, which \
            flows in the scroll of the tab with no box around it at all | 13 |
            | 2 | Checks window | ManualChecksView, the document beside its list | 11 |
            """
        var siteWidths: [CGFloat] = []
        for width in [CGFloat(400), 900] {
            let view = try drawn(host(document(source), width: width), count: 1)[0]
            view.layoutSubtreeIfNeeded()
            let cells = try blocks(of: view).compactMap { block, rect in
                (block as? NSTextTableBlock).map { ($0, rect) }
            }
            let columns = cells.filter { $0.0.startingRow == 0 }
                .sorted { $0.0.startingColumn < $1.0.startingColumn }.map(\.1)
            XCTAssertEqual(columns.count, 4)
            XCTAssertLessThan(columns[0].width, 45, "\(width): \(columns)")
            XCTAssertLessThan(columns[3].width, 80, "\(width): \(columns)")
            XCTAssertGreaterThan(columns[2].width, columns[1].width, "\(width)")
            XCTAssertGreaterThan(columns[2].width, columns[0].width * 4, "\(width)")
            for (_, rect) in cells {
                XCTAssertGreaterThanOrEqual(rect.minX, 0, "\(width)")
                XCTAssertLessThanOrEqual(rect.maxX, view.bounds.width + 0.5, "\(width)")
            }
            let layout = try XCTUnwrap(view.layoutManager)
            let text = view.string as NSString
            for word in ["BoardCardSheet.planSection,", "ManualChecksView,", "Reader", "Base"] {
                let glyphs = layout.glyphRange(forCharacterRange: text.range(of: word),
                                               actualCharacterRange: nil)
                var lines = 0
                layout.enumerateLineFragments(forGlyphRange: glyphs) { _, _, _, _, _ in lines += 1 }
                XCTAssertEqual(lines, 1, "\(width): \(word)")
            }
            siteWidths.append(columns[2].width)
            window?.close()
        }
        XCTAssertGreaterThan(siteWidths[1], siteWidths[0])
    }

    func testARuleThatEndsTheDocumentIsDrawn() throws {
        let view = try drawn(host(document("Some words before the line.\n\n---")), count: 1)[0]
        view.layoutSubtreeIfNeeded()
        let found = try blocks(of: view)
        XCTAssertEqual(found.count, 1)
        let rect = try XCTUnwrap(found.first).1
        XCTAssertGreaterThan(rect.width, 0)
        XCTAssertGreaterThan(rect.height, 0)
        XCTAssertLessThanOrEqual(rect.maxY, view.bounds.height + 0.5)
    }

    /// A blank last cell still has its ground: a table that ends the document
    /// draws every cell it holds.
    func testABlankCellThatEndsTheDocumentIsDrawn() throws {
        let source = """
            Some words before the table.

            | name | note |
            |------|------|
            | cell |      |
            """
        let view = try drawn(host(document(source)), count: 1)[0]
        view.layoutSubtreeIfNeeded()
        let cells = try blocks(of: view).filter { $0.0 is NSTextTableBlock }
        XCTAssertEqual(cells.count, 4)
        for (_, rect) in cells {
            XCTAssertGreaterThan(rect.width, 0)
            XCTAssertGreaterThan(rect.height, 0)
            XCTAssertLessThanOrEqual(rect.maxY, view.bounds.height + 0.5)
        }
    }

    #if DEBUG
    /// A plan of 60 KB is parsed and styled once, not on every redraw.
    func testALongPlanStaysInTheMemo() {
        let long = Array(repeating: plan, count: 60_000 / plan.utf8.count + 1)
            .joined(separator: "\n\n") + "\n\nmemo-\(UUID().uuidString)"
        XCTAssertGreaterThan(long.utf8.count, 60_000)
        let before = ChatProse.builds
        for _ in 0..<5 { _ = ChatProse.segments(long, base: 13, plain: false) }
        XCTAssertEqual(ChatProse.builds - before, 1)
    }
    #endif
}
