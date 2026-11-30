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

    func testOnlyGuardedHomeFoldersCountAsProtected() {
        let home = "/Users/me"
        XCTAssertTrue(TerminalDrop.isProtected("/Users/me/Desktop/shot.png", home: home))
        XCTAssertTrue(TerminalDrop.isProtected("/Users/me/Downloads/a/b.pdf", home: home + "/"))
        XCTAssertTrue(TerminalDrop.isProtected(
            "/Users/me/Library/Mobile Documents/x.txt", home: home))
        XCTAssertFalse(TerminalDrop.isProtected("/Users/me/Code/app/main.swift", home: home))
        XCTAssertFalse(TerminalDrop.isProtected("/Users/me/DesktopNotes/a.png", home: home))
        XCTAssertFalse(TerminalDrop.isProtected("/tmp/Desktop/a.png", home: home))
        XCTAssertFalse(TerminalDrop.isProtected("/Users/me/Desktop/a.png", home: ""))
    }

    func testAProtectedPathIsTypedAsItsCopyAndOthersStayPut() {
        let typed = TerminalDrop.typedPaths(
            ["/Users/me/Desktop/a b.png", "/Users/me/Code/x.swift", "/Users/me/Documents/no"],
            home: "/Users/me",
            stage: { $0.hasSuffix("no") ? nil : "/tmp/copy/" + ($0 as NSString).lastPathComponent })
        XCTAssertEqual(typed, ["/tmp/copy/a b.png", "/Users/me/Code/x.swift",
                               "/Users/me/Documents/no"])
    }

    func testAProjectFileUnderAGuardedFolderKeepsItsOwnPath() throws {
        let fm = FileManager.default
        let home = fm.temporaryDirectory.appendingPathComponent(UUID().uuidString).path
        defer { try? fm.removeItem(atPath: home) }
        let project = home + "/Documents/proj"
        try fm.createDirectory(atPath: project + "/.git", withIntermediateDirectories: true)
        try fm.createDirectory(atPath: project + "/src", withIntermediateDirectories: true)
        try fm.createDirectory(atPath: home + "/Desktop", withIntermediateDirectories: true)
        let inside = project + "/src/foo.swift"
        let loose = home + "/Desktop/shot.png"
        XCTAssertTrue(TerminalDrop.inProject(inside, home: home))
        XCTAssertFalse(TerminalDrop.inProject(loose, home: home))
        XCTAssertFalse(TerminalDrop.inProject("/elsewhere/.git/x", home: home))
        let typed = TerminalDrop.typedPaths(
            [inside, loose], home: home,
            inProject: { TerminalDrop.inProject($0, home: home) },
            stage: { "/tmp/copy/" + ($0 as NSString).lastPathComponent })
        XCTAssertEqual(typed, [inside, "/tmp/copy/shot.png"])
    }

    func testStageCopiesARegularFileAndRefusesAFolder() throws {
        let fm = FileManager.default
        let base = fm.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? fm.removeItem(at: base) }
        let source = base.appendingPathComponent("src", isDirectory: true)
        try fm.createDirectory(at: source, withIntermediateDirectories: true)
        let file = source.appendingPathComponent("Zrzut ekranu.png")
        try Data([1, 2, 3]).write(to: file)
        let root = base.appendingPathComponent("drops", isDirectory: true)

        let copy = try XCTUnwrap(TerminalDrop.stage(file.path, root: root))
        XCTAssertTrue(copy.hasPrefix(root.path + "/"))
        XCTAssertEqual((copy as NSString).lastPathComponent, "Zrzut ekranu.png")
        XCTAssertEqual(try Data(contentsOf: URL(fileURLWithPath: copy)), Data([1, 2, 3]))
        XCTAssertNil(TerminalDrop.stage(source.path, root: root))
        XCTAssertNil(TerminalDrop.stage(base.appendingPathComponent("gone").path, root: root))

        // A later drop a day on sweeps the old copy.
        _ = TerminalDrop.stage(file.path, root: root,
                               now: Date().addingTimeInterval(TerminalDrop.stageMaxAge + 60))
        XCTAssertFalse(fm.fileExists(atPath: copy))
    }

    func testBracketedPasteWrapsTheTextOnlyWhenAsked() {
        XCTAssertEqual(TerminalDrop.bytes("/a ", bracketed: false), Array("/a ".utf8))
        XCTAssertEqual(TerminalDrop.bytes("/a ", bracketed: true),
                       Array("\u{1b}[200~/a \u{1b}[201~".utf8))
    }
}
