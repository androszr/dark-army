import XCTest
@testable import BobPanel

/// The three pane rules `Markdown.swift` states, pinned: only web links are
/// live, a single newline is not a line break, and a list item's
/// hanging indent is folded back into the item.
final class MarkdownContractTests: XCTestCase {

    /// A web link stays live (it opens in the default browser); any other
    /// scheme — a capability an agent-written document could aim — is
    /// stripped to its label.
    func testOnlyWebLinksStayLive() {
        let web = Markdown.inline("see [the plan](https://example.com/x)")
        XCTAssertEqual(String(web.characters), "see the plan")
        XCTAssertEqual(web.runs.compactMap(\.link), [URL(string: "https://example.com/x")!])

        let local = Markdown.inline("see [the key](file:///etc/passwd) and [app](x-app://do)")
        XCTAssertEqual(String(local.characters), "see the key and app")
        for run in local.runs {
            XCTAssertNil(run.link, "no non-web .link may survive the strip")
        }
    }

    /// A bare address in prose becomes a live link; one inside a code span
    /// stays text.
    func testBareWebAddressesAreLinked() {
        let bare = Markdown.inline("page: https://claude.ai/artifact/3XqJ8 done")
        XCTAssertEqual(String(bare.characters), "page: https://claude.ai/artifact/3XqJ8 done")
        XCTAssertEqual(bare.runs.compactMap(\.link), [URL(string: "https://claude.ai/artifact/3XqJ8")!])

        let quoted = Markdown.inline("run `curl https://example.com/x`")
        XCTAssertTrue(quoted.runs.allSatisfy { $0.link == nil })

        let file = Markdown.inline("open file:///etc/passwd")
        XCTAssertTrue(file.runs.allSatisfy { $0.link == nil })
    }

    /// Two source lines with no blank line between them are one paragraph —
    /// a single newline is not a line break.
    func testASingleNewlineIsNotALineBreak() {
        let blocks = Markdown.blocks("one line\nand its continuation")
        XCTAssertEqual(blocks.count, 1)
        guard case .paragraph = blocks[0].kind else {
            return XCTFail("expected a paragraph, got \(blocks[0].kind)")
        }
        XCTAssertEqual(blocks[0].text, "one line and its continuation")
        // A blank line, by contrast, does split.
        XCTAssertEqual(Markdown.blocks("one\n\ntwo").count, 2)
    }

    /// A plain line indented under an open list item is the second half of
    /// the sentence the marker started, not a new block.
    func testAHangingIndentIsFoldedBackIntoTheItem() {
        let blocks = Markdown.blocks("- first half of the item\n  and the rest of it")
        XCTAssertEqual(blocks.count, 1)
        guard case .bullet(let depth, let marker) = blocks[0].kind else {
            return XCTFail("expected a bullet, got \(blocks[0].kind)")
        }
        XCTAssertEqual(depth, 0)
        XCTAssertEqual(marker, "•")
        XCTAssertEqual(blocks[0].text, "first half of the item and the rest of it")
    }

    /// A `|` table is cells, not pipes: the alignment row goes, every cell is
    /// trimmed, and a ragged row is padded to the widest so a grid can draw it.
    func testATableIsSplitIntoCellsWithoutItsAlignmentRow() {
        let blocks = Markdown.blocks("| Commit | TestFlight |\n|---|:---:|\n| `6a39fdb` | success |\n| short |")
        XCTAssertEqual(blocks.count, 1)
        guard case .table = blocks[0].kind else {
            return XCTFail("expected a table, got \(blocks[0].kind)")
        }
        XCTAssertEqual(Markdown.tableRows(blocks[0].text), [
            ["Commit", "TestFlight"],
            ["`6a39fdb`", "success"],
            ["short", ""],
        ])
        // A cell is inline Markdown: the backticks are syntax, not ink.
        XCTAssertEqual(String(Markdown.inline("`6a39fdb`").characters), "6a39fdb")
    }

    /// A code span gets a ground, so it still reads as code inside a pane
    /// that is monospaced already.
    func testACodeSpanIsTinted() {
        let inline = Markdown.inline("run `HEAD` now")
        let tinted = inline.runs.filter { $0.backgroundColor != nil }
        XCTAssertEqual(tinted.count, 1)
        XCTAssertEqual(String(inline[tinted[0].range].characters), "HEAD")
    }

    /// An ASCII CRT is `|` ink, not a table: the bezel, the stand and any
    /// interior pipes stay in one preformatted block. Wrapping those lines
    /// as cells is what made the phone drawings stop looking like screens.
    func testACrtBannerIsPreformattedNotATable() {
        let source = """
          .---------------------------------------------------.
          |  [fsociety // finance-demo]        [_][=][X]      |
          |  > ./ship.sh --target=finance-demo | no float     |
          '----------------------------------------------------'
                                |||
                       --------_|_--------
        """
        let blocks = Markdown.blocks(source)
        XCTAssertEqual(blocks.count, 1, "the drawing is one block, not a table plus leftover lines")
        guard case .code = blocks[0].kind else {
            return XCTFail("expected preformatted, got \(blocks[0].kind)")
        }
        XCTAssertTrue(blocks[0].text.contains("|  [fsociety // finance-demo]"),
                      "the left bezel stays ink")
        XCTAssertTrue(blocks[0].text.contains("[_][=][X]      |"),
                      "the right bezel stays ink")
        XCTAssertTrue(blocks[0].text.contains("|  > ./ship.sh --target=finance-demo | no float     |"),
                      "an interior pipe is still the drawing, not a cell break")
        XCTAssertTrue(blocks[0].text.contains("|||"))
        XCTAssertTrue(blocks[0].text.contains("--------_|_--------"))
        XCTAssertFalse(blocks[0].text.contains("\n\n"),
                       "the stand is part of the same drawing, not a second block")
    }

    /// This repo's own banners use the two-pipe plinth `_________|_|_________`.
    func testTheUnderscorePlinthStaysOnTheDrawing() {
        let source = """
          .--------.
          |  hi    |
          '--------'
                            |||
                   _________|_|_________
        """
        let blocks = Markdown.blocks(source)
        XCTAssertEqual(blocks.count, 1)
        guard case .code = blocks[0].kind else {
            return XCTFail("expected preformatted, got \(blocks[0].kind)")
        }
        XCTAssertTrue(blocks[0].text.contains("|||"))
        XCTAssertTrue(blocks[0].text.contains("_________|_|_________"))
    }

    /// A heading, a CRT, and the caption under it are three blocks — the
    /// drawing must not swallow the prose around it.
    func testACrtBannerDoesNotSwallowTheCaption() {
        let source = """
        SHIP | Phase 0 | FINANCE-DEMO

          .--------.
          |  hi    |
          '--------'
                            |||
                       ----_|_----
        Agent /buildidea - Pipeline
        """
        let blocks = Markdown.blocks(source)
        XCTAssertEqual(blocks.count, 3)
        guard case .paragraph(let indent) = blocks[0].kind else {
            return XCTFail("expected the heading as a paragraph, got \(blocks[0].kind)")
        }
        XCTAssertEqual(indent, 0)
        XCTAssertEqual(blocks[0].text, "SHIP | Phase 0 | FINANCE-DEMO")
        guard case .code = blocks[1].kind else {
            return XCTFail("expected the drawing as preformatted, got \(blocks[1].kind)")
        }
        XCTAssertTrue(blocks[1].text.contains("|  hi    |"))
        XCTAssertTrue(blocks[1].text.contains("----_|_----"))
        guard case .paragraph = blocks[2].kind else {
            return XCTFail("expected the caption as a paragraph, got \(blocks[2].kind)")
        }
        XCTAssertEqual(blocks[2].text, "Agent /buildidea - Pipeline")
    }

    /// The re-parse gate: `MarkdownText` is equal exactly on its three
    /// inputs, which is what `.equatable()` at the call sites compares.
    func testMarkdownTextEquatableOnItsInputs() {
        XCTAssertEqual(MarkdownText(source: "a", base: 11, mono: true),
                       MarkdownText(source: "a", base: 11, mono: true))
        XCTAssertNotEqual(MarkdownText(source: "a", base: 11, mono: true),
                          MarkdownText(source: "b", base: 11, mono: true))
        XCTAssertNotEqual(MarkdownText(source: "a", base: 11, mono: true),
                          MarkdownText(source: "a", base: 12, mono: true))
        XCTAssertNotEqual(MarkdownText(source: "a", base: 11, mono: true),
                          MarkdownText(source: "a", base: 11, mono: false))
    }

    /// The memo: a second read of the same source parses nothing — neither
    /// the blocks nor any block's inline runs. A source never seen before
    /// parses once.
    func testASecondParseOfTheSameSourceIsAMemoHit() {
        let u = UUID().uuidString
        let source = "## memo \(u)\n\n- one **bold** item \(u)\n- see https://example.com/\(u)"
        #if DEBUG
        let parses = Markdown.parses
        let inlines = Markdown.inlines
        #endif
        let first = Markdown.blocks(source)
        _ = first.map { Markdown.inline($0.text) }
        #if DEBUG
        XCTAssertEqual(Markdown.parses, parses + 1, "a new source parses once")
        XCTAssertEqual(Markdown.inlines, inlines + first.count, "each new block's runs parse once")
        #endif
        let second = Markdown.blocks(source)
        _ = second.map { Markdown.inline($0.text) }
        #if DEBUG
        XCTAssertEqual(Markdown.parses, parses + 1, "the second read was parsed again")
        XCTAssertEqual(Markdown.inlines, inlines + first.count,
                       "the second read's inline runs were parsed again")
        #endif
    }

    /// The memo gives the same answer the parse gave: the same blocks, and
    /// the same runs — link, code tint and all.
    func testTheMemoReturnsTheSameBlocksAndRuns() {
        let source = "# Title \(UUID().uuidString)\n\nrun `HEAD` at [docs](https://example.com/d) "
            + "or https://example.com/bare\n\n| a | b |\n|---|---|\n| `x` | y |"
        func shape(_ blocks: [Markdown.Block]) -> [String] {
            blocks.map { "\($0.id)|\(String(describing: $0.kind))|\($0.text)" }
        }
        let first = Markdown.blocks(source)
        let again = Markdown.blocks(source)
        XCTAssertEqual(shape(first), shape(again))
        XCTAssertEqual(first.count, 3)
        for block in first {
            let a = Markdown.inline(block.text)
            let b = Markdown.inline(block.text)
            XCTAssertEqual(a, b, "the memo changed \(block.text)")
        }
        let prose = Markdown.inline("run `HEAD` at [docs](https://example.com/d) or https://example.com/bare")
        let links = prose.runs.compactMap(\.link).map(\.absoluteString)
        XCTAssertEqual(links, ["https://example.com/d", "https://example.com/bare"])
        XCTAssertTrue(prose.runs.contains { $0.backgroundColor != nil }, "the code span keeps its tint")
    }
}
