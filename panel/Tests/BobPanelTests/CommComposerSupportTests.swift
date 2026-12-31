import AppKit
import XCTest
@testable import BobPanel

/// The chat composer's support: drafts kept per session, dropped files as
/// escaped paths, the follow-the-bottom rule, the formatted reveal and the
/// working row's clock.
final class CommComposerSupportTests: XCTestCase {
    @MainActor
    func testDraftsAreKeptPerSessionAndSurviveARelaunch() throws {
        let suite = "comm-drafts-\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        CommDrafts.defaults = defaults
        CommDrafts.reset()
        defer { CommDrafts.defaults = .standard; CommDrafts.reset() }
        CommDrafts.set("a", "half a thought\nsecond line")
        CommDrafts.set("b", "other")
        XCTAssertEqual(CommDrafts.text("a"), "half a thought\nsecond line")
        CommDrafts.flush()  // the pause, or the panel's exit
        CommDrafts.reset()  // a relaunch reads the defaults again
        XCTAssertEqual(CommDrafts.text("a"), "half a thought\nsecond line")
        XCTAssertEqual(CommDrafts.text("b"), "other")
        CommDrafts.set("a", "  \n")
        XCTAssertEqual(CommDrafts.text("a"), "", "a blank draft is forgotten")
        XCTAssertEqual(CommDrafts.text(""), "")
        CommDrafts.append("r", "a message to edit")
        XCTAssertEqual(CommDrafts.text("r"), "a message to edit")
        CommDrafts.append("r", "another")
        XCTAssertEqual(CommDrafts.text("r"), "a message to edit\nanother")
        CommDrafts.restore("r", "a question to discuss")
        XCTAssertEqual(CommDrafts.text("r"), "a question to discuss\na message to edit\nanother")
        for i in 0..<(CommDrafts.limit + 5) { CommDrafts.set("s\(i)", "x") }
        CommDrafts.flush()
        CommDrafts.reset()
        XCTAssertEqual(CommDrafts.text("b"), "", "only the newest drafts are kept")
        XCTAssertEqual(CommDrafts.text("s\(CommDrafts.limit + 4)"), "x")
    }

    /// A burst of keystrokes reaches the disk once, after the pause; a
    /// message put back to edit is written at once.
    @MainActor
    func testADraftIsWrittenOncePerPauseAndAtOnceOnRestore() throws {
        let suite = "comm-drafts-\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        CommDrafts.defaults = defaults
        CommDrafts.reset()
        defer { CommDrafts.defaults = .standard; CommDrafts.reset() }
        #if DEBUG
        CommDrafts.writes = 0
        #endif
        var typed = ""
        for letter in "a quick burst" {
            typed.append(letter)
            CommDrafts.set("s", typed)
        }
        XCTAssertEqual(CommDrafts.text("s"), "a quick burst", "held at once")
        XCTAssertNil(defaults.data(forKey: CommDrafts.key), "nothing on disk before the pause")
        // The write lands after the pause: wait for it, not a padded guess,
        // then for the burst to be done writing (it is one write, not many).
        XCTAssertTrue(PumpWait.until(timeout: CommDrafts.persistDelay + 2) {
            defaults.data(forKey: CommDrafts.key) != nil
        }, "the burst never reached the disk")
        PumpWait.quiet(hold: 0.1) { defaults.data(forKey: CommDrafts.key) }
        #if DEBUG
        XCTAssertEqual(CommDrafts.writes, 1, "one write for the whole burst")
        #endif
        CommDrafts.reset()
        XCTAssertEqual(CommDrafts.text("s"), "a quick burst", "on disk after the pause")
        CommDrafts.flush()
        #if DEBUG
        XCTAssertEqual(CommDrafts.writes, 1, "a flush with nothing new writes nothing")
        #endif
        CommDrafts.append("r", "refused words")
        #if DEBUG
        XCTAssertEqual(CommDrafts.writes, 2, "words put back are written at once")
        #endif
        CommDrafts.reset()
        XCTAssertEqual(CommDrafts.text("r"), "refused words")
    }

    func testPathsAreEscapedAsTerminalEscapesADrag() {
        XCTAssertEqual(TerminalDrop.escaped("/Users/me/Screen Shot (2).png"),
                       "/Users/me/Screen\\ Shot\\ \\(2\\).png")
        XCTAssertEqual(CommDrop.appending("/a.png", to: ""), "/a.png")
        XCTAssertEqual(CommDrop.appending("/a.png", to: "look"), "look /a.png")
        XCTAssertEqual(CommDrop.appending("/a.png", to: "look\n"), "look\n/a.png")
    }

    func testAnImageIsCopiedIntoTheAttachmentsFolderAndOtherFilesGoByPath() async throws {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("comm-drop-\(UUID().uuidString)", isDirectory: true)
        let src = FileManager.default.temporaryDirectory
            .appendingPathComponent("comm-src-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: src, withIntermediateDirectories: true)
        defer {
            try? FileManager.default.removeItem(at: root)
            try? FileManager.default.removeItem(at: src)
        }
        let shot = src.appendingPathComponent("shot one.png")
        try Data([0x89, 0x50, 0x4E, 0x47, 1, 2, 3]).write(to: shot)
        let code = src.appendingPathComponent("main.swift")
        try Data("x".utf8).write(to: code)
        let text = await CommDrop.paths(for: [shot, code], root: root)
        let parts = text.components(separatedBy: " /")
        XCTAssertEqual(parts.count, 2, text)
        XCTAssertTrue(text.hasPrefix(root.standardizedFileURL.resolvingSymlinksInPath().path),
                      "the image is copied in: \(text)")
        XCTAssertTrue(text.hasSuffix(code.path), "other files go by their own path: \(text)")
    }

    func testOnlyPicturesAreCopiedIntoTheAttachmentsFolder() async throws {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("comm-drop-\(UUID().uuidString)", isDirectory: true)
        let src = FileManager.default.temporaryDirectory
            .appendingPathComponent("comm-src-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: src, withIntermediateDirectories: true)
        defer {
            try? FileManager.default.removeItem(at: root)
            try? FileManager.default.removeItem(at: src)
        }
        let shot = src.appendingPathComponent("shot.jpg")
        try Data([0xFF, 0xD8, 0xFF, 1, 2, 3]).write(to: shot)
        let notes = src.appendingPathComponent("notes.md")
        try Data("# notes".utf8).write(to: notes)
        let text = await CommDrop.paths(for: [shot, notes], root: root)
        let stored = root.standardizedFileURL.resolvingSymlinksInPath().path
        let parts = text.components(separatedBy: " ")
        XCTAssertEqual(parts.count, 2, text)
        XCTAssertTrue(parts[0].hasPrefix(stored), "the picture is copied in: \(text)")
        XCTAssertEqual(parts[1], notes.path, "a .md stays by its own path: \(text)")
        let copied = try FileManager.default.subpathsOfDirectory(atPath: root.path)
        XCTAssertFalse(copied.contains { $0.hasSuffix("notes.md") }, "\(copied)")
        XCTAssertEqual(CommDrop.pictureExtensions,
                       ["png", "jpg", "jpeg", "gif", "webp", "heic"])
    }

    func testAProjectFileIsNamedRelativeToTheSessionFolder() async throws {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("comm-drop-\(UUID().uuidString)", isDirectory: true)
        let project = FileManager.default.temporaryDirectory
            .appendingPathComponent("comm-proj-\(UUID().uuidString)", isDirectory: true)
        let srcDir = project.appendingPathComponent("src", isDirectory: true)
        try FileManager.default.createDirectory(at: srcDir, withIntermediateDirectories: true)
        defer {
            try? FileManager.default.removeItem(at: root)
            try? FileManager.default.removeItem(at: project)
        }
        let code = srcDir.appendingPathComponent("main file.swift")
        try Data("x".utf8).write(to: code)
        let plan = project.appendingPathComponent("plan.md")
        try Data("y".utf8).write(to: plan)
        let outside = FileManager.default.temporaryDirectory
            .appendingPathComponent("comm-out-\(UUID().uuidString).txt")
        try Data("z".utf8).write(to: outside)
        defer { try? FileManager.default.removeItem(at: outside) }
        let text = await CommDrop.paths(for: [code, plan, outside], root: root,
                                        folder: project.path)
        XCTAssertEqual(text, "src/main\\ file.swift plan.md " + TerminalDrop.escaped(outside.path))
        XCTAssertFalse(FileManager.default.fileExists(atPath: root.path),
                       "nothing but a picture is copied")
    }

    func testTheChatEscapesAsTheTerminalDoes() async throws {
        let dir = FileManager.default.temporaryDirectory
            .appendingPathComponent("comm-esc-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }
        let odd = dir.appendingPathComponent("a\nb's (1).txt")
        try Data("x".utf8).write(to: odd)
        let text = await CommDrop.paths(for: [odd], root: dir.appendingPathComponent("att"))
        XCTAssertEqual(text, TerminalDrop.escaped(odd.path))
        XCTAssertTrue(text.hasPrefix("'") && text.hasSuffix("'"),
                      "a newline in a name is single-quoted whole: \(text)")
        XCTAssertFalse(text.contains("\\\n"), "never backslash-newline")
    }

    func testADropLandsAtTheCaret() {
        XCTAssertEqual(CommDrop.inserting("/x", into: "ab", at: 1), "a /x b")
        XCTAssertEqual(CommDrop.inserting("/x", into: "ab", at: nil), "ab /x")
        XCTAssertEqual(CommDrop.inserting("/x", into: "ab", at: 99), "ab /x")
        XCTAssertEqual(CommDrop.inserting("/x", into: "ab", at: -4), "/x ab")
        XCTAssertEqual(CommDrop.inserting("/x", into: "", at: 0), "/x")
        XCTAssertEqual(CommDrop.inserting("/x", into: "look at  please", at: 8),
                       "look at /x please")
        // A UTF-16 offset, as the text view counts: after the emoji.
        XCTAssertEqual(CommDrop.inserting("/x", into: "🚂b", at: 2), "🚂 /x b")
    }

    func testSpacingMatchesTheField() {
        XCTAssertEqual(CommDrop.spaced("/x", before: nil, after: nil), "/x")
        XCTAssertEqual(CommDrop.spaced("/x", before: "a", after: "b"), " /x ")
        XCTAssertEqual(CommDrop.spaced("/x", before: " ", after: "\n"), "/x")
        XCTAssertEqual(CommDrop.spaced("/x", before: "\n", after: "b"), "/x ")
        XCTAssertEqual(CommDrop.spaced("/x", before: "a", after: " "), " /x")
    }

    func testAnImageWithNoFileIsWrittenAsAPNG() throws {
        let image = NSImage(size: NSSize(width: 4, height: 4))
        image.lockFocus(); NSColor.green.setFill(); NSRect(x: 0, y: 0, width: 4, height: 4).fill()
        image.unlockFocus()
        let tiff = try XCTUnwrap(image.tiffRepresentation)
        let url = try XCTUnwrap(CommDrop.writeImage(tiff))
        defer { try? FileManager.default.removeItem(at: url) }
        let data = try Data(contentsOf: url)
        XCTAssertTrue(data.starts(with: [0x89, 0x50, 0x4E, 0x47]))
        XCTAssertNil(CommDrop.writeImage(Data("not an image".utf8)))
    }

    func testTheChatFollowsGrowthOnlyWhileTheReaderIsAtTheBottom() {
        typealias F = CommFollowsBottom
        let rest = F.Spot(height: 1000, gap: 0)
        XCTAssertEqual(F.step(old: rest, new: .init(height: 1080, gap: 80), following: true), .follow)
        XCTAssertEqual(F.step(old: rest, new: .init(height: 1080, gap: 80), following: false), .stay)
        XCTAssertEqual(F.step(old: rest, new: .init(height: 1000, gap: 300), following: true),
                       .reader(atBottom: false), "scrolling up stops the following")
        XCTAssertEqual(F.step(old: .init(height: 1000, gap: 300), new: .init(height: 1000, gap: 10),
                              following: false), .reader(atBottom: true), "coming back resumes it")
        XCTAssertEqual(F.step(old: .init(height: 1080, gap: 80), new: .init(height: 1080, gap: 60),
                              following: true), .stay,
                       "the follow's own animation towards the end is not the reader leaving")
    }

    func testAScrollDuringGrowthIsTheReaderLeaving() {
        typealias F = CommFollowsBottom
        let rest = F.Spot(height: 1000, gap: 14, frame: 600)
        XCTAssertEqual(F.step(old: rest, new: .init(height: 1080, gap: 134, frame: 600),
                              following: true), .reader(atBottom: false),
                       "a larger gap than the growth explains")
        XCTAssertEqual(F.step(old: rest, new: .init(height: 1080, gap: 110, frame: 600),
                              following: true), .reader(atBottom: false),
                       "even a small scroll as the reply grows")
        XCTAssertEqual(F.step(old: rest, new: .init(height: 1000, gap: 40, frame: 574),
                              following: true), .follow, "a bar taking room above is followed")
        XCTAssertEqual(F.step(old: rest, new: .init(height: 970, gap: 14, frame: 600),
                              following: true), .follow, "content shrinking is followed")
    }

    func testTheWorkingRowsClockAndVerb() {
        XCTAssertEqual(CommWorkingRow.clock(9.7), "9 s")
        XCTAssertEqual(CommWorkingRow.clock(125), "2 min 5 s")
        XCTAssertEqual(CommWorkingRow.verb(at: 0), CommWorkingRow.verbs[0])
        XCTAssertNotEqual(CommWorkingRow.verb(at: 4.1), CommWorkingRow.verb(at: 0))
        XCTAssertEqual(CommWorkingRow.dots(at: 1.6), "...")
        // A start ahead of the timeline's date reads as the first moment.
        for t in [-0.6, -4.1, -90, -Double.infinity, .nan] {
            XCTAssertEqual(CommWorkingRow.verb(at: t), CommWorkingRow.verbs[0])
            XCTAssertEqual(CommWorkingRow.dots(at: t), "")
            XCTAssertEqual(CommWorkingRow.clock(t), "0 s")
        }
        // What the line says while the agent compacts, and for how long.
        XCTAssertEqual(CompactingRule.line(42.9), "Compacting its memory · 0:42")
        XCTAssertEqual(CompactingRule.line(83), "Compacting its memory · 1:23")
        XCTAssertNotEqual(CompactingRule.gap(at: 0, still: false),
                          CompactingRule.gap(at: 1.5, still: false))
        XCTAssertEqual(CompactingRule.gap(at: 1.5, still: true), CompactingRule.stillGap)
        XCTAssertEqual(CompactingRule.spoken(name: "Vex"), "Vex is compacting its memory")
        XCTAssertEqual(CompactingRule.elapsed(since: 100, now: 399), 299)
        XCTAssertNil(CompactingRule.elapsed(since: 100, now: 400))
        XCTAssertNil(CompactingRule.elapsed(since: 0, now: 400))
        XCTAssertEqual(CompactingRule.elapsed(since: 500, now: 400), 0)
    }
}
