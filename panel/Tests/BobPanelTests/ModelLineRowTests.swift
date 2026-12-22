import XCTest
@testable import BobPanel

/// The model a session was meant to run on, on its row. The three keys are
/// flat and decoded tolerantly (one absent key never blanks the panel) and
/// the line is the daemon's words, drawn verbatim.
final class ModelLineRowTests: XCTestCase {

    private func agent(_ json: String) throws -> Agent {
        try JSONDecoder().decode(Agent.self, from: Data(json.utf8))
    }

    func testAllThreePresentDecode() throws {
        let a = try agent("""
        {"session_id": "s1", "model_role": "main", "model_off_plan": true,
         "model_line": "Builder · planned Sonnet 5.6, running Sonnet 5.5 (fallback)"}
        """)
        XCTAssertEqual(a.modelRole, "main")
        XCTAssertTrue(a.modelOffPlan)
        XCTAssertEqual(a.modelLine,
                       "Builder · planned Sonnet 5.6, running Sonnet 5.5 (fallback)")
    }

    /// An older daemon, and every session Dark Army did not give a role.
    func testAllThreeAbsentDecodeToDefaults() throws {
        let a = try agent(#"{"session_id": "s1"}"#)
        XCTAssertEqual(a.modelRole, "")
        XCTAssertFalse(a.modelOffPlan)
        XCTAssertEqual(a.modelLine, "")
    }

    func testOnePresentDoesNotThrow() throws {
        let a = try agent(#"{"session_id": "s1", "model_line": "Builder · Sonnet 5.6 · medium"}"#)
        XCTAssertEqual(a.modelLine, "Builder · Sonnet 5.6 · medium")
        XCTAssertFalse(a.modelOffPlan)
    }

    func testTheSettingsWindowNamesTheNewRowsInPlainWords() {
        XCTAssertEqual(SettingsMenuModel.slotLabel("main"), "Builder session")
        XCTAssertEqual(SettingsMenuModel.slotLabel("chief"), "Chief Agent")
        XCTAssertEqual(SettingsMenuModel.slotLabel("lead"), "Lead Agents")
        XCTAssertEqual(SettingsMenuModel.slotLabel("refine"), "Planning session")
        XCTAssertEqual(SettingsMenuModel.slotLabel("review"), "Review session")
    }
}
