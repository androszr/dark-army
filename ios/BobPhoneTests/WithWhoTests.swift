import XCTest
@testable import BobPhone

/// `with_who` names who has a quiet agent's question. Absent or wrong-typed
/// decodes to empty.
final class WithWhoTests: XCTestCase {

    private func agent(_ json: String) throws -> Agent {
        try JSONDecoder().decode(Agent.self, from: Data(json.utf8))
    }

    func testPresentDecodesVerbatim() throws {
        XCTAssertEqual(try agent(#"{"session_id": "s", "with_who": "Bravo"}"#).withWho, "Bravo")
    }

    func testAbsentOrWronglyTypedDecodesEmpty() throws {
        XCTAssertEqual(try agent(#"{"session_id": "s"}"#).withWho, "")
        let wrong = try agent(#"{"session_id": "s", "with_who": 7, "your_turn": 7}"#)
        XCTAssertEqual(wrong.withWho, "")
        XCTAssertFalse(wrong.yourTurn)
        let turn = try agent(#"{"session_id": "s", "your_turn": true}"#)
        XCTAssertEqual(PhoneAgentFacts.head(agent: turn, category: .sleeping), "Your turn")
        XCTAssertEqual(PhoneAgentFacts.head(agent: wrong, category: .sleeping),
                       "Idle in the editor")
    }

    func testTheWords() {
        XCTAssertEqual(AgentsRules.withWords("Bravo"), "with Bravo")
        XCTAssertEqual(AgentsRules.withWords(""), "")
        XCTAssertEqual(AgentsRules.detail(ask: "", summary: "", card: "Add a thing",
                                          withWho: "Bravo", helpers: 0, marks: []),
                       "with Bravo · Add a thing")
    }
}
