import XCTest
@testable import BobPanel

/// A goal's thread rides the card's messages (`daemon_goal_thread.py`): a post
/// is `via == "goal_thread"` and carries the daemon's own `delivery` words.
final class GoalThreadMessageTests: XCTestCase {
    private func decode(_ json: String) throws -> CardMessage {
        try JSONDecoder().decode(CardMessage.self, from: Data(json.utf8))
    }

    func testAGoalPostDecodesItsDeliveryWords() throws {
        let msg = try decode("""
        {"id": "m1", "card_id": "g1", "author": "s-r", "author_name": "Trinity",
         "kind": "post", "via": "goal_thread", "text": "please look",
         "created_at": 12.5, "delivery": "Woke Neo (aaaa1111) · Told the pilot"}
        """)
        XCTAssertEqual(msg.via, "goal_thread")
        XCTAssertEqual(msg.kind, "post")
        XCTAssertEqual(msg.authorName, "Trinity")
        XCTAssertEqual(msg.delivery, "Woke Neo (aaaa1111) · Told the pilot")
    }

    func testAMessageWithoutDeliveryDecodesToEmpty() throws {
        let msg = try decode("""
        {"id": "m2", "card_id": "c1", "author": "user", "kind": "question",
         "via": "terminal", "text": "hi", "created_at": 1}
        """)
        XCTAssertEqual(msg.delivery, "")
        XCTAssertEqual(msg.via, "terminal")
    }

    func testAnOddDeliveryNeverBlanksTheRow() throws {
        let msg = try decode("""
        {"id": "m3", "author": "bob", "kind": "note", "via": "goal_thread",
         "text": "Woke X for Y's post", "delivery": 7}
        """)
        XCTAssertEqual(msg.delivery, "")
        XCTAssertEqual(msg.text, "Woke X for Y's post")
    }

    func testTheRuleNamesWhatIsAPostAndWhoWroteIt() {
        XCTAssertTrue(GoalThreadRule.isPost(via: "goal_thread", kind: "post"))
        XCTAssertFalse(GoalThreadRule.isPost(via: "goal_thread", kind: "note"))
        XCTAssertFalse(GoalThreadRule.isPost(via: "terminal", kind: "question"))
        XCTAssertEqual(GoalThreadRule.name(author: "user", authorName: ""), "You")
        XCTAssertEqual(GoalThreadRule.name(author: "s-1", authorName: ""), "s-1")
        XCTAssertEqual(GoalThreadRule.name(author: "s-1", authorName: "Trinity"),
                       "Trinity")
        XCTAssertEqual(GoalThreadRule.verb, "posted")
    }
}
