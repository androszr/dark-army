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
        XCTAssertEqual(try agent(#"{"session_id": "s", "with_who": 7}"#).withWho, "")
    }

    func testTheWords() {
        XCTAssertEqual(AgentsRules.withWords("Bravo"), "with Bravo")
        XCTAssertEqual(AgentsRules.withWords(""), "")
        XCTAssertEqual(AgentsRules.detail(ask: "", summary: "", card: "Add a thing",
                                          withWho: "Bravo", helpers: 0, marks: []),
                       "with Bravo · Add a thing")
    }
}
