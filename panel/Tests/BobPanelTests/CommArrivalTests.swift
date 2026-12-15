import XCTest
@testable import BobPanel

/// A reply arrives whole, the strip says when the Mac does not answer, and
/// a conversation already held draws with no veil (13 Dec 2026).
final class CommArrivalTests: XCTestCase {
    func testTheFadeIsShortAndTheEdgeHoldsTwoSecondsThenFades() {
        XCTAssertEqual(CommChat.fadeIn, 0.15, accuracy: 0.0001)
        XCTAssertEqual(CommChat.edgeWidth, 2)
        XCTAssertEqual(CommChat.edgeOpacity(elapsed: 0), 1)
        XCTAssertEqual(CommChat.edgeOpacity(elapsed: 1.99), 1)
        let fading = CommChat.edgeOpacity(elapsed: CommChat.edgeHold + CommChat.edgeFade / 2)
        XCTAssertEqual(fading, 0.5, accuracy: 0.0001)
        XCTAssertEqual(CommChat.edgeOpacity(elapsed: 2.5), 0)
        XCTAssertEqual(CommChat.edgeOpacity(elapsed: 600), 0)
    }

    func testOnlyTheNewestReplyThatArrivedWhileOpenWearsTheEdge() {
        let b = { (id: Int, role: CommChat.Role) in
            CommChat.Bubble(id: id, role: role, text: "x", ts: 0, lastSeq: id)
        }
        let rows = [b(1, .agent), b(6, .agent), b(7, .person)]
        XCTAssertEqual(CommChat.edged(rows, baseline: 3), 6)
        XCTAssertNil(CommChat.edged(rows, baseline: 6), "history is simply there")
        XCTAssertNil(CommChat.edged(rows, baseline: -1))
        XCTAssertNil(CommChat.edged([], baseline: 0))
    }

    func testTheChatReadsEverySecondForThirtySecondsAfterASendOrFocus() {
        XCTAssertEqual(CommChat.followPause(running: false, waiting: 0), 4)
        XCTAssertEqual(CommChat.followPause(running: false, waiting: 0, sinceActive: 29), 1)
        XCTAssertEqual(CommChat.followPause(running: false, waiting: 0, sinceActive: 31), 4)
        XCTAssertEqual(CommChat.followPause(running: true, waiting: 0, sinceActive: 400), 1)
    }

    func testTheLineNamesTheLastUpdateOnlyWhenThereWasOne() {
        XCTAssertEqual(CommChat.linkLostLine(lastGood: 0), "Dark Army is not answering")
        let line = CommChat.linkLostLine(lastGood: 1_800_000_000)
        XCTAssertTrue(line.hasPrefix("Dark Army is not answering · last update "))
        XCTAssertEqual(line.split(separator: " ").last?.count, 5, "HH:mm")
    }

    @MainActor
    func testAHeldConversationIsDrawableAtOnceWithNoVeil() {
        let feed = CommChatFeed()
        let turns = [CommChat.Turn(seq: 0, kind: "user", ts: 1, text: "hi"),
                     CommChat.Turn(seq: 1, kind: "agent", ts: 2, text: "hello")]
        feed.adopt(turns: turns, session: "warm")
        XCTAssertTrue(feed.log("warm").loaded, "warm: shown at the first frame")
        XCTAssertEqual(feed.bubbles("warm").count, 2)
        XCTAssertFalse(feed.log("warm").linkDown)
        XCTAssertFalse(feed.log("cold").loaded, "cold: one quiet loading row")
    }
}
