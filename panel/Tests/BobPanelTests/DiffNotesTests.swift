import XCTest
@testable import BobPanel

/// `DiffNotes`: the numbering of a unified diff, a line's anchor, the held
/// note's wire form and the button's words.
final class DiffNotesTests: XCTestCase {
    private let diff = """
    diff --git a/x.py b/x.py
    index 111..222 100644
    --- a/x.py
    +++ b/x.py
    @@ -1,3 +1,4 @@
     keep
    -gone
    +new one
    +new two
     tail
    @@ -10,2 +11,2 @@ def f():
     ctx
    -old
    +replaced
    \\ No newline at end of file
    """

    private func lines() -> [DiffNotes.Line] { DiffNotes.lines(diff) }

    func testNumbersAddedRemovedAndContextAcrossHunks() {
        let l = lines()
        let by = Dictionary(grouping: l, by: { String($0.text) })
        XCTAssertEqual(by[" keep"]?.first?.old, 1)
        XCTAssertEqual(by[" keep"]?.first?.new, 1)
        XCTAssertEqual(by["-gone"]?.first?.old, 2)
        XCTAssertNil(by["-gone"]?.first?.new)
        XCTAssertEqual(by["+new one"]?.first?.new, 2)
        XCTAssertNil(by["+new one"]?.first?.old)
        XCTAssertEqual(by["+new two"]?.first?.new, 3)
        XCTAssertEqual(by[" tail"]?.first?.old, 3)
        XCTAssertEqual(by[" tail"]?.first?.new, 4)
        XCTAssertEqual(by[" ctx"]?.first?.old, 10)
        XCTAssertEqual(by[" ctx"]?.first?.new, 11)
        XCTAssertEqual(by["-old"]?.first?.old, 11)
        XCTAssertEqual(by["+replaced"]?.first?.new, 12)
    }

    func testMetaHunkAndNoNewlineLinesCarryNoNumbers() {
        for line in lines() {
            let text = String(line.text)
            if text.hasPrefix("diff ") || text.hasPrefix("index ") || text.hasPrefix("---")
                || text.hasPrefix("+++") || text.hasPrefix("@@") || text.hasPrefix("\\") {
                XCTAssertNil(line.old, text)
                XCTAssertNil(line.new, text)
            }
        }
    }

    func testAContentLineThatLooksLikeAFileHeaderIsStillNumbered() {
        let text = "@@ -1,2 +1,1 @@\n--- note\n keep"
        let l = DiffNotes.lines(text)
        XCTAssertEqual(l[1].kind, .removed)
        XCTAssertEqual(l[1].old, 1)
        XCTAssertEqual(l[2].old, 2)
        XCTAssertEqual(l[2].new, 1)
    }

    func testAMalformedHeaderNumbersNothingUntilTheNextGoodOne() {
        let text = "@@ nonsense @@\n+lost\n keep\n@@ -5 +7 @@\n+found"
        let l = DiffNotes.lines(text)
        XCTAssertNil(l[1].new)
        XCTAssertNil(l[2].old)
        XCTAssertEqual(l[4].new, 7)
    }

    func testAnchorMapsAddedAndContextToNewRemovedToOldRestToNil() {
        let l = lines()
        let added = l.first { $0.text == "+new one" }!
        let removed = l.first { $0.text == "-gone" }!
        let context = l.first { $0.text == " keep" }!
        let hunk = l.first { $0.kind == .hunk }!
        let meta = l.first { $0.kind == .meta }!
        XCTAssertEqual(DiffNotes.anchor(added)?.side, "new")
        XCTAssertEqual(DiffNotes.anchor(added)?.number, 2)
        XCTAssertEqual(DiffNotes.anchor(removed)?.side, "old")
        XCTAssertEqual(DiffNotes.anchor(removed)?.number, 2)
        XCTAssertEqual(DiffNotes.anchor(context)?.side, "new")
        XCTAssertNil(DiffNotes.anchor(hunk))
        XCTAssertNil(DiffNotes.anchor(meta))
    }

    func testPayloadCarriesPathSideLineTextAndTip() {
        let note = DiffNotes.Note(path: "host/x.py", side: "new", line: 42,
                                  text: "rename this", tip: "abcdef1234")
        let out = DiffNotes.payload([note])
        XCTAssertEqual(out.count, 1)
        XCTAssertEqual(out[0]["path"] as? String, "host/x.py")
        XCTAssertEqual(out[0]["side"] as? String, "new")
        XCTAssertEqual(out[0]["line"] as? Int, 42)
        XCTAssertEqual(out[0]["text"] as? String, "rename this")
        XCTAssertEqual(out[0]["tip"] as? String, "abcdef1234")
    }

    func testButtonTitleSingularAndPlural() {
        XCTAssertEqual(DiffNotes.buttonTitle(count: 1), "SEND 1 NOTE")
        XCTAssertEqual(DiffNotes.buttonTitle(count: 3), "SEND 3 NOTES")
    }
}
