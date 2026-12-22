import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// A page an agent publishes opens only for its publisher; the saved copy in
/// `plans/` opens for everyone on this Mac, and the accounts' emails land on
/// the clipboard as one line (`docs/launch-accounts.md`, *A page opens for
/// every account*). Every address here is an `example.com` one.
@MainActor
final class PageCopiesTests: XCTestCase {

    private var root = ""

    private let link = "https://claude.ai/code/artifact/abcde12345"
    private let three = ["main": "one@example.com", "bob": "two@example.com",
                         "yahoo": "three@example.com"]

    override func setUpWithError() throws {
        let dir = FileManager.default.temporaryDirectory
            .appendingPathComponent("page-copies-\(UUID().uuidString)")
        try FileManager.default.createDirectory(
            at: dir.appendingPathComponent("plans"), withIntermediateDirectories: true)
        root = dir.path
    }

    override func tearDown() {
        try? FileManager.default.removeItem(atPath: root)
        super.tearDown()
    }

    // MARK: helpers

    @discardableResult
    private func write(_ name: String, _ body: String, in folder: String? = nil) throws -> String {
        let path = (folder ?? root + "/plans") + "/" + name
        try body.write(toFile: path, atomically: true, encoding: .utf8)
        return path
    }

    private func page(_ link: String) -> String {
        "<!doctype html>\n<!-- page: \(link) -->\n<html><body>page</body></html>\n"
    }

    private func scan(_ roots: [String]? = nil) -> [PageCopyRules.Copy] {
        PageCopies.scan(roots: roots ?? [root], heads: [:]).copies
    }

    private func copy(_ name: String, root: String = "/a", id: String? = nil,
                      at: TimeInterval = 0) -> PageCopyRules.Copy {
        PageCopyRules.Copy(root: root, name: name, path: root + "/plans/" + name,
                           pageId: id, modified: Date(timeIntervalSince1970: at))
    }

    // MARK: links

    func testLinksDropTrailingPunctuationAndRepeats() {
        let text = "See \(link); and (\(link)) again."
        XCTAssertEqual(PageCopyRules.links(in: text).map(\.url), [link])
        XCTAssertEqual(PageCopyRules.links(in: text).map(\.id), ["abcde12345"])
    }

    func testOnlyClaudeAiOverHttpsIsAPage() {
        XCTAssertEqual(PageCopyRules.links(in: "https://claude.ai.evil.example/artifact/abcde12345"), [])
        XCTAssertEqual(PageCopyRules.links(in: "http://claude.ai/artifact/abcde12345"), [])
        XCTAssertEqual(PageCopyRules.links(in: "https://claude.ai/artifact/abc"), [])
        XCTAssertEqual(PageCopyRules.links(in: "https://claude.ai/artifact/" + String(repeating: "a", count: 65)), [])
    }

    func testAFifthLinkIsDropped() {
        let text = (1...5).map { "https://claude.ai/artifact/page000\($0)" }.joined(separator: " ")
        XCTAssertEqual(PageCopyRules.links(in: text).map(\.id),
                       ["page0001", "page0002", "page0003", "page0004"])
    }

    func testTheHeaderLinesStopAtTheFirstSection() {
        let plan = "# T\n- **Design:** \(link)\n\n## What this does\nhttps://claude.ai/artifact/deep00001\n"
        XCTAssertEqual(PageCopyRules.links(in: PageCopyRules.headerLines(plan)).map(\.url), [link])
    }

    // MARK: matching

    func testTheCommentNamingTheLinkWins() {
        let found = PageCopyRules.links(in: link)[0]
        let copies = [copy("other.design.html", id: "zzzzz"), copy("mine.design.html", id: "abcde12345")]
        XCTAssertEqual(PageCopyRules.copy(for: found, text: link, among: copies, preferring: "/a")?.name,
                       "mine.design.html")
    }

    func testTwoCopiesNamingOnePagePreferTheCardsProjectThenTheNewest() {
        let found = PageCopyRules.links(in: link)[0]
        let copies = [copy("far.html", root: "/b", id: found.id, at: 50),
                      copy("old.html", root: "/a", id: found.id, at: 1),
                      copy("new.html", root: "/a", id: found.id, at: 9)]
        XCTAssertEqual(PageCopyRules.copy(for: found, text: link, among: copies, preferring: "/a")?.name,
                       "new.html")
        XCTAssertEqual(PageCopyRules.copy(for: found, text: link, among: copies, preferring: "")?.name,
                       "far.html")
    }

    func testOneNamedFileIsTheFallback() {
        let text = "\(link) (copy: plans/2026-12-22-x.design.html)"
        let found = PageCopyRules.links(in: text)[0]
        let copies = [copy("2026-12-22-x.design.html"), copy("unrelated.html")]
        XCTAssertEqual(PageCopyRules.copy(for: found, text: text, among: copies, preferring: "")?.name,
                       "2026-12-22-x.design.html")
    }

    func testANamedFileThatIsAnotherPagesCopyIsNotOffered() {
        let text = "\(link) replaces plans/old.design.html"
        let found = PageCopyRules.links(in: text)[0]
        XCTAssertNil(PageCopyRules.copy(for: found, text: text,
                                        among: [copy("old.design.html", id: "other00001")], preferring: "/a"))
    }

    func testABareNameInTwoOtherProjectsIsNotGuessed() {
        let text = "\(link) (copy: plans/x.html)"
        let found = PageCopyRules.links(in: text)[0]
        let copies = [copy("x.html", root: "/a", at: 1), copy("x.html", root: "/b", at: 9)]
        XCTAssertNil(PageCopyRules.copy(for: found, text: text, among: copies, preferring: "/c"))
        XCTAssertEqual(PageCopyRules.copy(for: found, text: text, among: copies, preferring: "/a")?.root, "/a")
    }

    func testTwoLinksAndOneNameGiveNoFallback() {
        let text = "\(link) https://claude.ai/artifact/second0001 plans/x.html"
        for found in PageCopyRules.links(in: text) {
            XCTAssertNil(PageCopyRules.copy(for: found, text: text, among: [copy("x.html")], preferring: ""))
        }
    }

    func testNoCopyIsNoButton() {
        let found = PageCopyRules.links(in: link)[0]
        XCTAssertNil(PageCopyRules.copy(for: found, text: link, among: [], preferring: ""))
        XCTAssertNil(PageCopyRules.copy(for: found, text: link, among: [copy("x.html")], preferring: ""))
    }

    // MARK: the scan

    func testTheScanReadsTheHeadOfEveryHtmlFile() throws {
        try write("a.design.html", page(link) + String(repeating: "x", count: 1_100_000))
        try write("notes.md", "not a page")
        try FileManager.default.createDirectory(atPath: root + "/plans/folder.html",
                                                withIntermediateDirectories: true)
        let found = scan()
        XCTAssertEqual(found.map(\.name), ["a.design.html"])
        XCTAssertEqual(found.first?.pageId, "abcde12345")
    }

    func testTheScanSkipsASymlinkedFile() throws {
        let outside = try write("outside.html", page(link), in: root)
        try FileManager.default.createSymbolicLink(atPath: root + "/plans/linked.html",
                                                   withDestinationPath: outside)
        XCTAssertEqual(scan(), [])
    }

    func testTheScanSkipsASymlinkedPlansFolderAndAMissingOne() throws {
        let other = root + "/other"
        try FileManager.default.createDirectory(atPath: other + "/real", withIntermediateDirectories: true)
        try write("x.html", page(link), in: other + "/real")
        try FileManager.default.createSymbolicLink(atPath: other + "/plans",
                                                   withDestinationPath: other + "/real")
        XCTAssertEqual(scan([other]), [])
        XCTAssertEqual(scan([root + "/nowhere"]), [])
    }

    // MARK: opening

    func testAPageLinkWithASavedCopyOpensTheLocalFileWithNoAccount() async throws {
        let path = try write("2026-12-22-x.design.html", page(link))
        let index = PageCopies(interval: 0)
        var opened: [URL] = []
        index.opener = { opened.append($0); return true }
        await index.refresh(roots: [root])
        let found = PageCopyRules.links(in: link)[0]
        let saved = try XCTUnwrap(PageCopyRules.copy(for: found, text: link,
                                                     among: index.copies, preferring: root))
        XCTAssertTrue(index.open(saved))
        XCTAssertEqual(opened.map(\.isFileURL), [true])
        XCTAssertEqual(opened.first?.resolvingSymlinksInPath().path,
                       URL(fileURLWithPath: path).resolvingSymlinksInPath().path)
    }

    func testARemovedOrSwappedCopyIsRefusedAtThePress() async throws {
        let gone = try write("gone.html", page(link))
        let swapped = try write("swapped.html", page("https://claude.ai/artifact/swapped001"))
        let index = PageCopies(interval: 0)
        var opened = 0
        index.opener = { _ in opened += 1; return true }
        await index.refresh(roots: [root])
        let copies = index.copies
        let outside = try write("secret.html", "<p>secret</p>", in: root)
        try FileManager.default.removeItem(atPath: gone)
        try FileManager.default.removeItem(atPath: swapped)
        try FileManager.default.createSymbolicLink(atPath: swapped, withDestinationPath: outside)
        for saved in copies { XCTAssertFalse(index.open(saved), saved.name) }
        XCTAssertEqual(copies.count, 2)
        XCTAssertEqual(opened, 0)
    }

    // MARK: emails

    func testThreeAccountsLandOnThePasteboardAsOneLine() {
        let board = NSPasteboard.withUniqueName()
        defer { board.releaseGlobally() }
        let words = PageCopies.copyEmails(three, order: ["main", "bob", "yahoo"], to: board)
        XCTAssertEqual(board.string(forType: .string),
                       "one@example.com, two@example.com, three@example.com")
        XCTAssertEqual(words, "Copied 3 emails. Paste them into Share on the page.")
        XCTAssertFalse(words.contains("@"))
    }

    func testMainIsFirstAndARepeatedAddressIsDropped() {
        let map = ["work": "Same@example.com", "main": "same@example.com", "b": "b@example.com"]
        XCTAssertEqual(PageCopyRules.emails(map, order: ["work", "b", "main"]),
                       "same@example.com, b@example.com")
    }

    func testOneAccountOffersNoEmailsButton() {
        XCTAssertFalse(PageCopyRules.offersEmails(["main": "one@example.com"]))
        XCTAssertFalse(PageCopyRules.offersEmails(["main": "a@example.com", "x": "A@example.com"]))
        XCTAssertFalse(PageCopyRules.offersEmails([:]))
        XCTAssertTrue(PageCopyRules.offersEmails(three))
    }

    func testAnAccountWithNoEmailIsSaidAsTwoOfThree() {
        let board = NSPasteboard.withUniqueName()
        defer { board.releaseGlobally() }
        let words = PageCopies.copyEmails(["main": "one@example.com", "bob": "two@example.com"],
                                          order: ["main", "bob", "yahoo"], to: board)
        XCTAssertEqual(words, "Copied 2 of 3 emails. Paste them into Share on the page.")
    }

    func testAPageIsCountedShownOncePerLaunch() {
        let index = PageCopies(interval: 0)
        XCTAssertTrue(index.firstShowing("abcde12345"))
        XCTAssertFalse(index.firstShowing("abcde12345"))
    }

    // MARK: the row

    private func height<V: View>(_ view: V) -> CGFloat {
        _ = NSApplication.shared
        let host = NSHostingView(rootView: view.frame(width: 400)
            .fixedSize(horizontal: false, vertical: true))
        host.layoutSubtreeIfNeeded()
        return host.fittingSize.height
    }

    private func client(_ emails: [String: String]) -> DaemonClient {
        let client = DaemonClient()
        var context = client.context
        context.accountEmails = emails
        client.context = context
        return client
    }

    func testNothingIsDrawnWithoutAPageLink() {
        let row = PageCopyRow(text: "plain words plans/x.html", root: root, place: .chat,
                              client: client(three), index: PageCopies(interval: 0))
        XCTAssertEqual(height(row), 0)
        let linked = PageCopyRow(text: link, root: root, place: .chat,
                                 client: client(three), index: PageCopies(interval: 0))
        XCTAssertGreaterThan(height(linked), 0)
    }

    /// The `CommMeasuredOnceTests` shape: the words are memoised, the row sits
    /// outside the memo, so a copy found late grows the bubble.
    func testAChatBubbleGrowsWhenTheRowArrivesLate() async throws {
        try write("late.design.html", page(link))
        let index = PageCopies(interval: 0)
        let one = client(["main": "one@example.com"])
        let bubble = VStack(alignment: .leading, spacing: 4) {
            Text(link).measuredOnce(link)
            PageCopyRow(text: link, root: root, place: .chat, client: one, index: index)
        }
        let before = height(bubble)
        await index.refresh(roots: [root])
        XCTAssertGreaterThan(height(bubble), before)
    }

    func testTheRowPrefersTheProjectTheSessionSitsIn() {
        XCTAssertEqual(PageCopyRules.projectRoot(for: "/a/b/.worktrees/c", among: ["/a", "/a/b"]), "/a/b")
        XCTAssertEqual(PageCopyRules.projectRoot(for: "/a/bc", among: ["/a/b"]), "")
    }
}
