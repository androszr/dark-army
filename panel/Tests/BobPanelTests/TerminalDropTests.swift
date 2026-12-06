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

    // MARK: one naming rule: relative inside the session's folder

    func testAFileInsideTheFolderIsNamedRelative() {
        XCTAssertEqual(TerminalDrop.named("/p/src/a.swift", folder: "/p"), "src/a.swift")
        XCTAssertEqual(TerminalDrop.named("/p/src/a.swift", folder: "/p/"), "src/a.swift")
        XCTAssertEqual(TerminalDrop.text(
            paths: TerminalDrop.typedPaths(["/p/My File.md"], home: "/Users/me",
                                           stage: { _ in nil }, folder: "/p"),
            string: nil), "My\\ File.md ")
    }

    func testAFileOutsideTheFolderKeepsItsFullPath() {
        XCTAssertEqual(TerminalDrop.named("/elsewhere/a.swift", folder: "/p"),
                       "/elsewhere/a.swift")
        XCTAssertEqual(TerminalDrop.named("/p/../q/a.swift", folder: "/p"), "/p/../q/a.swift")
    }

    func testASiblingFolderSharingAPrefixIsOutside() {
        XCTAssertEqual(TerminalDrop.named("/a/project2/x", folder: "/a/proj"), "/a/project2/x")
    }

    func testAnImageKeepsItsFullPathInsideTheFolder() {
        for ext in ["png", "JPG", "jpeg", "gif", "webp"] {
            XCTAssertEqual(TerminalDrop.named("/p/shots/a.\(ext)", folder: "/p"),
                           "/p/shots/a.\(ext)")
        }
        XCTAssertEqual(TerminalDrop.named("/p/doc.pdf", folder: "/p"), "doc.pdf")
    }

    func testALeadingDashGetsDotSlash() {
        XCTAssertEqual(TerminalDrop.named("/p/-rf.txt", folder: "/p"), "./-rf.txt")
        XCTAssertEqual(TerminalDrop.named("/p/a/-b.txt", folder: "/p"), "a/-b.txt")
        XCTAssertEqual(TerminalDrop.named("/p/+cmd.txt", folder: "/p"), "./+cmd.txt")
        XCTAssertEqual(TerminalDrop.named("/p/a/+b.txt", folder: "/p"), "a/+b.txt")
    }

    func testNoFolderMeansFullPath() {
        XCTAssertEqual(TerminalDrop.named("/p/src/a.swift", folder: ""), "/p/src/a.swift")
        XCTAssertEqual(TerminalDrop.typedPaths(["/p/src/a.swift"], home: "/Users/me",
                                               stage: { _ in nil }),
                       ["/p/src/a.swift"])
    }

    func testTheFolderItselfKeepsItsFullPath() {
        XCTAssertEqual(TerminalDrop.named("/p", folder: "/p"), "/p")
        XCTAssertEqual(TerminalDrop.named("/p/", folder: "/p"), "/p/")
    }

    func testAStagedCopyKeepsItsFullPath() {
        let typed = TerminalDrop.typedPaths(
            ["/Users/me/Desktop/a.md"], home: "/Users/me",
            stage: { _ in "/tmp/x/a.md" }, folder: "/Users/me/Desktop")
        XCTAssertEqual(typed, ["/tmp/x/a.md"])
    }

    // MARK: a drop never presses Enter

    func testAnUnfencedLineBreakTypesNothing() {
        XCTAssertNil(TerminalDrop.bytes("a\nb ", bracketed: false))
        XCTAssertNil(TerminalDrop.bytes("a\rb ", bracketed: false))
        XCTAssertNil(TerminalDrop.bytes("ls\n", bracketed: false))
    }

    func testAnUnfencedControlCharacterTypesNothingButATabTypes() {
        XCTAssertNil(TerminalDrop.bytes("a\u{0f}b ", bracketed: false))
        XCTAssertNil(TerminalDrop.bytes("a\u{03}b ", bracketed: false))
        XCTAssertNil(TerminalDrop.bytes("a\u{7f}b ", bracketed: false))
        XCTAssertEqual(TerminalDrop.bytes("a\tb é ", bracketed: false),
                       Array("a\tb é ".utf8))
    }

    func testPictureDataIsWrittenAmongTheDropCopies() throws {
        let fm = FileManager.default
        let root = fm.temporaryDirectory.appendingPathComponent(
            "drops-\(UUID().uuidString)", isDirectory: true)
        defer { try? fm.removeItem(at: root) }
        let png = Data([0x89, 0x50, 0x4E, 0x47, 1, 2, 3])
        let path = try XCTUnwrap(TerminalDrop.stageImage(png, root: root))
        XCTAssertTrue(path.hasPrefix(root.path + "/") && path.hasSuffix(".png"), path)
        XCTAssertEqual(try Data(contentsOf: URL(fileURLWithPath: path)), png)
        let folder = (path as NSString).deletingLastPathComponent
        let mode = try fm.attributesOfItem(atPath: folder)[.posixPermissions] as? NSNumber
        XCTAssertEqual(mode?.intValue, 0o700)
        XCTAssertNil(TerminalDrop.stageImage(Data("no picture".utf8), root: root))
        // A later drop a day on sweeps it, as it sweeps a copied file.
        _ = TerminalDrop.stageImage(png, root: root,
                                    now: Date().addingTimeInterval(TerminalDrop.stageMaxAge + 60))
        XCTAssertFalse(fm.fileExists(atPath: path))
    }

    func testAFencedLineBreakIsTyped() {
        XCTAssertEqual(TerminalDrop.bytes("a\nb ", bracketed: true),
                       Array("\u{1b}[200~a\nb \u{1b}[201~".utf8))
    }

    func testAnEscapeIsNeverTyped() {
        XCTAssertNil(TerminalDrop.bytes("a\u{1b}[201~\rrm -rf x", bracketed: true))
        XCTAssertNil(TerminalDrop.bytes("a\u{1b}b", bracketed: false))
    }

    func testDroppedTextNeverEndsInEnter() throws {
        let cases: [[String]] = [["/a"], ["/a b", "/c"], ["/tmp/a\nb"], ["/x/é 🚂.png"]]
        for paths in cases {
            let text = try XCTUnwrap(TerminalDrop.text(paths: paths, string: nil))
            XCTAssertFalse(text.hasSuffix("\n") || text.hasSuffix("\r"), text)
            XCTAssertTrue(text.hasSuffix(" "), text)
            let bytes = try XCTUnwrap(TerminalDrop.bytes(text, bracketed: true))
            XCTAssertNotEqual(bytes.last, 0x0d)
            XCTAssertNotEqual(bytes.last, 0x0a)
        }
    }
}
