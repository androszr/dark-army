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
        XCTAssertEqual(PhoneProcessRow.withWords("Bravo"), "with Bravo")
        XCTAssertEqual(PhoneProcessRow.withWords(""), "")
        XCTAssertEqual(PhoneProcessRow.workLine("Add a thing", withWho: "Bravo"),
                       "Bravo · Add a thing")
        XCTAssertEqual(PhoneProcessRow.workLine("—", withWho: ""), "—")
    }
}
