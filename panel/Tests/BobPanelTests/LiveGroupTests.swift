import XCTest
@testable import BobPanel

/// The board's Live group (docs/deploy.md, *Live*): decoding `board.live`,
/// leaving its cards off Done's rows and its words.
@MainActor
final class LiveGroupTests: XCTestCase {
    private func board(_ json: String) throws -> Board {
        try JSONDecoder().decode(Board.self, from: Data(json.utf8))
    }

    func testDecodesAndToleratesAnOlderDaemon() throws {
        let b = try board("""
        {"counts": {"done": 9}, "live": {"available": true, "days": 7,
          "cards": [{"id": "a", "title": "A", "project": "p", "deployed_at": 5}],
          "off_done": ["a"], "done_recorded": 7}}
        """)
        XCTAssertEqual(b.live.cards.map(\.id), ["a"])
        XCTAssertEqual(b.live.offDone, ["a"])
        XCTAssertEqual(b.doneShownCount, 2)
        XCTAssertEqual(b.doneCount, 9, "Clear Done's scope stays the whole store")
        let old = try board(#"{"counts": {"done": 9}}"#)
        XCTAssertFalse(old.live.available)
        XCTAssertEqual(old.doneShownCount, 9)
    }

    func testLiveCardsAreLeftOffDonesRows() throws {
        let b = try board("""
        {"cards": [{"id": "a", "title": "A", "column_name": "done", "project": "p"},
                   {"id": "b", "title": "B", "column_name": "done", "project": "p"}],
         "live": {"available": true, "cards": [], "off_done": ["a"]}}
        """)
        let visible = BoardVisible.compute(board: b, state: BoardState())
        XCTAssertEqual(visible.cards(.done).map(\.id), ["b"])
    }

    func testWords() {
        XCTAssertEqual(LiveRules.age(0, now: 3_600), "today")
        XCTAssertEqual(LiveRules.age(0, now: 86_400 * 1.5), "1 day ago")
        XCTAssertEqual(LiveRules.age(0, now: 86_400 * 6), "6 days ago")
        XCTAssertEqual(LiveRules.clearLabel(count: 3, armed: false), "Clear all (3)")
        XCTAssertEqual(LiveRules.clearLabel(count: 3, armed: true), "Clear all 3 from Live?")
    }
}
