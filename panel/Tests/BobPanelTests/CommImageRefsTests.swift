import XCTest
@testable import BobPanel

/// A picture dropped on a chat reads `[image-N]` in the draft and goes out
/// as its path on send; files that are not pictures keep their path.
final class CommImageRefsTests: XCTestCase {
    @MainActor
    private func withSuite(_ body: () async throws -> Void) async throws {
        let suite = "comm-image-refs-\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        CommDrafts.defaults = defaults
        CommImageRefs.reset()
        defer { CommDrafts.defaults = .standard; CommImageRefs.reset() }
        try await body()
    }

    @MainActor
    func testTokensCountPerChatExpandOnSendAndRestartAfterForget() async throws {
        try await withSuite {
            XCTAssertEqual(CommImageRefs.token(for: "/a/one.png", scope: "s1"), "[image-1]")
            XCTAssertEqual(CommImageRefs.token(for: "/a/two\\ x.png", scope: "s1"), "[image-2]")
            XCTAssertEqual(CommImageRefs.token(for: "/b/other.png", scope: "s2"), "[image-1]",
                           "each chat counts its own")
            XCTAssertEqual(CommImageRefs.expand("see [image-1] and [image-2]", scope: "s1"),
                           "see /a/one.png and /a/two\\ x.png")
            XCTAssertEqual(CommImageRefs.expand("[image-1]", scope: "s2"), "/b/other.png")
            XCTAssertEqual(CommImageRefs.expand("[image-9] stays", scope: "s1"), "[image-9] stays")
            CommImageRefs.reset()  // a relaunch reads the defaults again
            XCTAssertEqual(CommImageRefs.expand("[image-1]", scope: "s1"), "/a/one.png")
            CommImageRefs.forget("s1")
            XCTAssertEqual(CommImageRefs.expand("[image-1]", scope: "s1"), "[image-1]")
            XCTAssertEqual(CommImageRefs.token(for: "/c.png", scope: "s1"), "[image-1]")
        }
    }

    @MainActor
    func testTwoDigitTokensAreNotEatenByOneDigitOnes() async throws {
        try await withSuite {
            for i in 1...12 { _ = CommImageRefs.token(for: "/p\(i).png", scope: "s") }
            XCTAssertEqual(CommImageRefs.expand("[image-12] [image-1]", scope: "s"),
                           "/p12.png /p1.png")
        }
    }

    @MainActor
    func testADroppedPictureIsATokenAndAFileStaysAPath() async throws {
        try await withSuite {
            let root = FileManager.default.temporaryDirectory
                .appendingPathComponent("comm-ref-\(UUID().uuidString)", isDirectory: true)
            let src = FileManager.default.temporaryDirectory
                .appendingPathComponent("comm-ref-src-\(UUID().uuidString)", isDirectory: true)
            try FileManager.default.createDirectory(at: src, withIntermediateDirectories: true)
            defer {
                try? FileManager.default.removeItem(at: root)
                try? FileManager.default.removeItem(at: src)
            }
            let shot = src.appendingPathComponent("shot.png")
            try Data([0x89, 0x50, 0x4E, 0x47, 1, 2, 3]).write(to: shot)
            let notes = src.appendingPathComponent("notes.md")
            try Data("# notes".utf8).write(to: notes)
            let text = await CommDrop.paths(for: [shot, notes], root: root, scope: "chat")
            XCTAssertEqual(text, "[image-1] \(notes.path)")
            let sent = CommImageRefs.expand(text, scope: "chat")
            XCTAssertTrue(sent.hasPrefix(root.standardizedFileURL.resolvingSymlinksInPath().path),
                          "the token goes out as the copied picture's path: \(sent)")
        }
    }

    @MainActor
    func testAPathNeverSticksToTheWordsBesideIt() async throws {
        try await withSuite {
            _ = CommImageRefs.token(for: "/a/one.png", scope: "s")
            _ = CommImageRefs.token(for: "/a/two.png", scope: "s")
            XCTAssertEqual(CommImageRefs.expand("[image-1]when", scope: "s"), "/a/one.png when")
            XCTAssertEqual(CommImageRefs.expand("see[image-1]", scope: "s"), "see /a/one.png")
            XCTAssertEqual(CommImageRefs.expand("[image-1][image-2]", scope: "s"),
                           "/a/one.png /a/two.png")
            XCTAssertEqual(CommImageRefs.expand("see [image-1] now", scope: "s"),
                           "see /a/one.png now")
            XCTAssertEqual(CommImageRefs.expand("[image-1]\n[image-2]", scope: "s"),
                           "/a/one.png\n/a/two.png")
            // The space counts against the limit like any other character.
            let long = String(repeating: "x", count: CommRules.maxChars - 10) + "[image-1]"
            XCTAssertTrue(CommRules.isOverCap(CommImageRefs.expand(long, scope: "s")))
        }
    }
}
