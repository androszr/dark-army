import XCTest
@testable import BobPanel

/// The Scouting page's shapes (`ScoutingModels.swift`, copied to the phone):
/// tolerant decoding — one absent key never blanks the page.
final class ScoutingModelsTests: XCTestCase {
    private func decode<T: Decodable>(_ type: T.Type, _ json: String) throws -> T {
        try JSONDecoder().decode(type, from: Data(json.utf8))
    }

    func testAnEmptyObjectDecodesToAnEmptyList() throws {
        let list = try decode(ScoutingList.self, "{}")
        XCTAssertEqual(list, ScoutingList())
        XCTAssertFalse(list.available)
        XCTAssertTrue(list.sources.isEmpty)
        XCTAssertTrue(list.openKeys.isEmpty)
    }

    func testAbsentAndUnknownKeysKeepWhatIsThere() throws {
        let list = try decode(ScoutingList.self, """
        {"available": true, "future": {"x": 1},
         "sources": [{"id": "2026-12-16-scouting-a", "title": "A page", "open": 1,
                      "ideas": [{"key": "f/a", "rank": 1, "priority": "high",
                                 "title": "Do it", "state": "open", "newer": true},
                                {"key": "f/b", "rank": "two", "state": "planned",
                                 "card_id": "c1", "card_line": "Do it — Backlog"}]}],
         "pending": [{"card_id": "p1", "line": "being read"}]}
        """)
        XCTAssertTrue(list.available)
        XCTAssertEqual(list.sources.count, 1)
        let ideas = list.sources[0].ideas
        XCTAssertEqual(ideas[0].summary, "")
        XCTAssertEqual(ideas[0].insights, [])
        // A wrong-typed value falls back, never throws.
        XCTAssertEqual(ideas[1].rank, 0)
        XCTAssertEqual(ideas[1].cardLine, "Do it — Backlog")
        XCTAssertEqual(list.openKeys, ["f/a"])
        XCTAssertEqual(list.pending.first?.line, "being read")
        XCTAssertEqual(list.pending.first?.title, "")
    }

    func testAnIdeaWithNoStateReadsAsOpen() throws {
        XCTAssertEqual(try decode(ScoutingIdea.self, "{}").state, "open")
    }

    func testAReplyDecodesWhateverTheVerbAnswered() throws {
        let plan = try decode(ScoutingReply.self,
            #"{"ok": true, "created": 2, "card_ids": ["a", "b"], "refine_ok": true}"#)
        XCTAssertTrue(plan.ok)
        XCTAssertEqual(plan.created, 2)
        XCTAssertTrue(plan.refineOk)
        let refused = try decode(ScoutingReply.self,
            #"{"ok": false, "detail": "pick at most 8 ideas at a time"}"#)
        XCTAssertFalse(refused.ok)
        XCTAssertEqual(refused.detail, "pick at most 8 ideas at a time")
        XCTAssertEqual(try decode(ScoutingReply.self, "{}"), ScoutingReply())
    }
}
