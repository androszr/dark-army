import AppKit
import XCTest
@testable import BobPanel

/// The composer that keeps up with the terminal (13 Dec 2026): `/` and `@`
/// triggers, what an insertion does to the draft, ↑ recall, the picture
/// tiles' token handling and Escape reaching the composer first.
final class CommCompletionTests: XCTestCase {
    func testSlashTriggersOnlyAtTheStartOfTheField() {
        XCTAssertEqual(CommComplete.trigger(in: "/co", caret: 3)?.kind, .slash)
        XCTAssertEqual(CommComplete.trigger(in: "/co", caret: 3)?.query, "co")
        XCTAssertNil(CommComplete.trigger(in: "run /co", caret: 7))
        XCTAssertNil(CommComplete.trigger(in: "/compact now", caret: 12),
                     "a second word is no command")
        XCTAssertEqual(CommComplete.trigger(in: "/", caret: 1)?.query, "")
    }

    func testAtTriggersAfterWhitespaceAndNotInsideAWord() {
        let t = CommComplete.trigger(in: "look at @src/ma", caret: 15)
        XCTAssertEqual(t?.kind, .file)
        XCTAssertEqual(t?.query, "src/ma")
        XCTAssertEqual(t?.range, NSRange(location: 8, length: 7))
        XCTAssertNotNil(CommComplete.trigger(in: "@x", caret: 2))
        XCTAssertNil(CommComplete.trigger(in: "mail me@x", caret: 9))
        XCTAssertNil(CommComplete.trigger(in: "@x ", caret: 3), "the word ended")
    }

    func testInsertionReplacesTheWordAndPutsTheCaretAfterIt() {
        let slash = CommComplete.trigger(in: "/co", caret: 3)!
        let done = CommComplete.applying(CommCompletionItem(name: "/compact", detail: ""),
                                         trigger: slash, to: "/co")
        XCTAssertEqual(done.text, "/compact ")
        XCTAssertEqual(done.caret, 9)
        let file = CommComplete.trigger(in: "see @sr and more", caret: 7)!
        let f = CommComplete.applying(CommCompletionItem(name: "src/app.py", detail: ""),
                                      trigger: file, to: "see @sr and more")
        XCTAssertEqual(f.text, "see @src/app.py  and more")
        // A folder keeps the walk going: no space after its slash.
        XCTAssertEqual(CommComplete.insertion(CommCompletionItem(name: "src/", detail: ""),
                                              kind: .file), "@src/")
    }

    func testTheSelectionWrapsBothWays() {
        XCTAssertEqual(CommComplete.moved(0, by: -1, count: 3), 2)
        XCTAssertEqual(CommComplete.moved(2, by: 1, count: 3), 0)
        XCTAssertEqual(CommComplete.moved(0, by: 1, count: 0), 0)
    }

    @MainActor
    func testUpRecallsTheLastMessageOnlyInAnEmptyFieldAndDownEmptiesIt() {
        CommRecall.reset()
        XCTAssertNil(CommRecall.step(.up, draft: "", session: "s"), "nothing sent yet")
        CommRecall.set("s", "check the build")
        XCTAssertEqual(CommRecall.step(.up, draft: "", session: "s"), "check the build")
        XCTAssertNil(CommRecall.step(.up, draft: "typing", session: "s"))
        XCTAssertEqual(CommRecall.step(.down, draft: "check the build", session: "s"), "")
        XCTAssertNil(CommRecall.step(.down, draft: "something else", session: "s"))
        XCTAssertNil(CommRecall.step(.up, draft: "", session: "other"), "per chat")
    }

    @MainActor
    func testPictureTokensComeOutOfTheDraftWithTheirSpace() {
        XCTAssertEqual(CommThumbs.numbers(in: "a [image-2] b [image-1] [image-2]"), [2, 1])
        XCTAssertEqual(CommThumbs.removing(1, from: "look [image-1] here"), "look here")
        XCTAssertEqual(CommThumbs.removing(1, from: "[image-1] here"), "here")
        XCTAssertEqual(CommThumbs.removing(1, from: "[image-1]"), "")
        XCTAssertEqual(CommThumbs.removing(1, from: "[image-12]"), "[image-12]",
                       "image-1 never eats image-12")
    }

    @MainActor
    func testAHeldPictureNamesItsFileAndEscapingIsUndone() {
        XCTAssertEqual(CommImageRefs.unescaped("/a/two\\ x.png"), "/a/two x.png")
        XCTAssertEqual(CommImageRefs.unescaped("'/a/it'\\''s.png'"), "/a/it's.png")
        XCTAssertEqual(CommImageRefs.unescaped("/plain.png"), "/plain.png")
    }

    func testEscapeReachesTheComposerBeforeTheLadder() {
        let field = CyberNSTextView(frame: .zero)
        XCTAssertFalse(field.onEscape(), "a field with no handler leaves Escape to the ladder")
        var took = 0
        field.onEscape = { took += 1; return true }
        XCTAssertTrue(field.onEscape())
        XCTAssertEqual(took, 1)
        // The monitor offers the key to the focused composer before the rung
        // table, and only a taken key stops there.
        let monitor = try? String(contentsOfFile: #filePath
            .replacingOccurrences(of: "Tests/BobPanelTests/CommCompletionTests.swift",
                                  with: "Sources/BobPanel/KeyMonitor.swift"), encoding: .utf8)
        let source = monitor ?? ""
        let ask = source.range(of: "as? CyberNSTextView")
        let rung = source.range(of: "switch RailLayout.escapeRung(")
        XCTAssertNotNil(ask)
        XCTAssertNotNil(rung)
        if let ask, let rung { XCTAssertLessThan(ask.lowerBound, rung.lowerBound) }
    }
}
