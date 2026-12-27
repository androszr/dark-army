import SwiftUI
import XCTest
@testable import BobPanel

/// `with_who` names who has a quiet agent's question. Absent or wrong-typed
/// decodes to empty, so an older daemon never blanks the panel.
final class WithWhoTests: XCTestCase {

    private func agent(_ json: String) throws -> Agent {
        try JSONDecoder().decode(Agent.self, from: Data(json.utf8))
    }

    func testPresentDecodesVerbatim() throws {
        XCTAssertEqual(try agent(#"{"session_id": "s", "with_who": "Bravo"}"#).withWho, "Bravo")
    }

    func testAbsentOrWronglyTypedDecodesEmptyAndKeepsTheRow() throws {
        XCTAssertEqual(try agent(#"{"session_id": "s"}"#).withWho, "")
        let a = try agent(#"{"session_id": "s", "project": "app", "with_who": 7}"#)
        XCTAssertEqual(a.withWho, "")
        XCTAssertEqual(a.project, "app")
    }

    func testTheWords() throws {
        XCTAssertEqual(ProcessRow.withWords("Bravo"), "with Bravo")
        XCTAssertEqual(ProcessRow.withWords(""), "")
        for (json, words) in [(#""your_turn": true"#, "your turn"), (#""your_turn": 7"#, ""),
                              (#""project": "app""#, ""),
                              (#""your_turn": true, "with_who": "Bravo""#, "with Bravo")] {
            XCTAssertEqual(ProcessRow.quietWords(try agent("{\"session_id\": \"s\", \(json)}")),
                           words)
        }
        XCTAssertEqual(NeedsYouBand<EmptyView>.kind(permission: false, choices: false), "STOPPED")
    }

    func testTheWorkLineStartsWithTheName() throws {
        let a = try agent(#"{"session_id": "s", "card_title": "Add a thing", "with_who": "Bravo"}"#)
        XCTAssertEqual(ProcessRow.commandLines(for: a).top, "Bravo")
    }
}
