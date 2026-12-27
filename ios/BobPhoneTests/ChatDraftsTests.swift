import XCTest
@testable import BobPhone

/// What is written and not yet sent (`ChatDrafts`), over a temporary folder.
@MainActor
final class ChatDraftsTests: XCTestCase {
    private var folder = FileManager.default.temporaryDirectory

    override func setUp() async throws {
        try await super.setUp()
        folder = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString, isDirectory: true)
    }

    override func tearDown() async throws {
        try? FileManager.default.removeItem(at: folder)
        try await super.tearDown()
    }

    private func store(_ token: String = "one") -> ChatDrafts {
        let drafts = ChatDrafts(directory: folder)
        drafts.open(pairingToken: token)
        return drafts
    }

    private var file: URL { folder.appendingPathComponent("chat-drafts.json") }

    func testWordsAndPicturesSurviveARelaunch() {
        let drafts = store()
        drafts.setText("half a sentence", for: ChatDrafts.chiefKey)
        let picture = ChatDrafts.Picture(path: "s/p.jpg", name: "p.jpg")
        drafts.add(picture, to: ChatDrafts.chiefKey)
        drafts.flushNow()
        let again = store()
        XCTAssertEqual(again.text(ChatDrafts.chiefKey), "half a sentence")
        XCTAssertEqual(again.draft(ChatDrafts.chiefKey).paths, ["s/p.jpg"])
    }

    func testUnsentWordsStayOutOfTheBackup() throws {
        let drafts = store()
        for words in ["first", "second"] {
            drafts.setText(words, for: ChatDrafts.chiefKey)
            drafts.flushNow()
            let values = try URL(fileURLWithPath: file.path)
                .resourceValues(forKeys: [.isExcludedFromBackupKey])
            XCTAssertEqual(values.isExcludedFromBackup, true, words)
        }
    }

    func testASentMessageIsOffTheDiskAtOnce() {
        let first = store()
        first.setText("queued words", for: "chief")
        first.flushNow()
        first.sent("chief", text: "queued words", paths: [])
        XCTAssertEqual(store().text("chief"), "", "a kill now must not bring them back")
    }

    func testAnotherPairingDropsThem() {
        let drafts = store()
        drafts.setText("mine", for: ChatDrafts.chiefKey)
        drafts.flushNow()
        XCTAssertEqual(store("two").text(ChatDrafts.chiefKey), "")
    }

    func testAFileWithMissingAndUnknownKeysOpens() throws {
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let json = """
        {"pairing":"\(ChatDrafts.digest("one"))","new":1,
         "drafts":{"chief":{"text":"old","saved":\(Date().timeIntervalSince1970),"later":true}}}
        """
        try Data(json.utf8).write(to: file)
        XCTAssertEqual(store().text(ChatDrafts.chiefKey), "old")
    }

    func testAPictureStillGoingLandsOnItsOwnPage() {
        let drafts = store()
        let picture = ChatDrafts.Picture(data: Data([1]), name: "p.jpg")
        drafts.add(picture, to: ChatDrafts.leadKey(""))
        drafts.setText("elsewhere", for: ChatDrafts.leadKey("a"))
        drafts.finished(picture.id, on: ChatDrafts.leadKey(""), path: "s/p.jpg")
        XCTAssertEqual(drafts.draft(ChatDrafts.leadKey("")).paths, ["s/p.jpg"])
        XCTAssertTrue(drafts.draft(ChatDrafts.leadKey("a")).paths.isEmpty)
    }

    func testOnlyAFreshPictureDropsAVanishedPage() {
        let drafts = store()
        drafts.setText("x", for: ChatDrafts.leadKey("a"))
        drafts.setText("m", for: ChatDrafts.leadKey(""))
        drafts.prune(keeping: [], fresh: false)
        XCTAssertEqual(drafts.text(ChatDrafts.leadKey("a")), "x")
        drafts.prune(keeping: [], fresh: true)
        XCTAssertEqual(drafts.text(ChatDrafts.leadKey("a")), "")
        XCTAssertEqual(drafts.text(ChatDrafts.leadKey("")), "m")
    }

    func testAStandingAgentsWordsOutliveItsTabAndTheOldPagesMoveOver() {
        let drafts = store()
        drafts.setText("for the delivery", for: ChatDrafts.deliveryKey)
        drafts.setText("old words", for: ChatDrafts.leadKey("t9"))
        drafts.add(ChatDrafts.Picture(path: "s/p.jpg", name: "p.jpg"), to: ChatDrafts.leadKey("t9"))
        drafts.move(from: ChatDrafts.leadKey("t9"), to: ChatDrafts.scoutKey)
        drafts.move(from: ChatDrafts.leadKey("t9"), to: ChatDrafts.scoutKey)
        drafts.prune(keeping: [], fresh: true)
        XCTAssertEqual(drafts.text(ChatDrafts.deliveryKey), "for the delivery")
        XCTAssertEqual(drafts.text(ChatDrafts.leadKey("t9")), "")
        let again = store()
        XCTAssertEqual(again.text(ChatDrafts.scoutKey), "old words")
        XCTAssertEqual(again.draft(ChatDrafts.scoutKey).paths, ["s/p.jpg"])
        again.setText("more", for: ChatDrafts.leadKey("t9"))
        again.move(from: ChatDrafts.leadKey("t9"), to: ChatDrafts.scoutKey)
        XCTAssertEqual(again.text(ChatDrafts.scoutKey), "old words\nmore", "nothing is lost")
    }

    func testEditJoinsTheWordsAndKeepsWhatWasThere() {
        let drafts = store()
        drafts.setText("already", for: ChatDrafts.chiefKey)
        drafts.restore(text: "returned", paths: ["s/a.jpg"], reason: "why", to: ChatDrafts.chiefKey)
        XCTAssertEqual(drafts.text(ChatDrafts.chiefKey), "already\nreturned")
        XCTAssertEqual(drafts.draft(ChatDrafts.chiefKey).paths, ["s/a.jpg"])
        drafts.setText("already\nreturned!", for: ChatDrafts.chiefKey)
        XCTAssertEqual(drafts.draft(ChatDrafts.chiefKey).reason, "")
    }
}
