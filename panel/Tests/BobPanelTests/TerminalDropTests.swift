import XCTest
@testable import BobPanel

/// A file dropped on the hosted terminal types its path, as Terminal.app does.
final class TerminalDropTests: XCTestCase {

    func testAPlainPathIsTypedWithATrailingSpace() {
        XCTAssertEqual(TerminalDrop.text(paths: ["/Users/me/a.png"], string: nil),
                       "/Users/me/a.png ")
    }

    func testSpacesAndShellCharactersAreBackslashEscaped() {
        XCTAssertEqual(TerminalDrop.escaped("/tmp/My File (1)&'x'.txt"),
                       "/tmp/My\\ File\\ \\(1\\)\\&\\'x\\'.txt")
        XCTAssertEqual(TerminalDrop.escaped("/a/$HOME*?;|<>\"`!#~="),
                       "/a/\\$HOME\\*\\?\\;\\|\\<\\>\\\"\\`\\!\\#\\~\\=")
    }

    func testLettersOutsideAsciiAreLeftAlone() {
        XCTAssertEqual(TerminalDrop.escaped("/tmp/zdjęcie é 🚂.png"),
                       "/tmp/zdjęcie\\ é\\ 🚂.png")
    }

    func testANewlineInANameIsSingleQuotedWhole() {
        XCTAssertEqual(TerminalDrop.escaped("/tmp/a\nb's"), "'/tmp/a\nb'\\''s'")
    }

    func testSeveralFilesAreSpaceSeparated() {
        XCTAssertEqual(TerminalDrop.text(paths: ["/a b", "/c"], string: "ignored"),
                       "/a\\ b /c ")
    }

    func testDroppedTextIsTypedAsItIs() {
        XCTAssertEqual(TerminalDrop.text(paths: [], string: "hello $x"), "hello $x")
        XCTAssertNil(TerminalDrop.text(paths: [], string: ""))
        XCTAssertNil(TerminalDrop.text(paths: [""], string: nil))
    }

    func testBracketedPasteWrapsTheTextOnlyWhenAsked() {
        XCTAssertEqual(TerminalDrop.bytes("/a ", bracketed: false), Array("/a ".utf8))
        XCTAssertEqual(TerminalDrop.bytes("/a ", bracketed: true),
                       Array("\u{1b}[200~/a \u{1b}[201~".utf8))
    }
}
