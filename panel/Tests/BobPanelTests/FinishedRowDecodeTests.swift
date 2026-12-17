import XCTest
@testable import BobPanel

/// `can_dismiss` and `finished_at` ride a finished row. An older daemon sends
/// neither, and every live row has no `finished_at`, so a plain `decode`
/// would throw and blank the panel: the tolerant default is the point.
final class FinishedRowDecodeTests: XCTestCase {

    private func agent(_ json: String) throws -> Agent {
        try JSONDecoder().decode(Agent.self, from: Data(json.utf8))
    }

    func testPresentDecodesVerbatim() throws {
        let a = try agent(#"{"session_id": "s1", "can_dismiss": true, "finished_at": 13480.5}"#)
        XCTAssertTrue(a.canDismiss)
        XCTAssertEqual(a.finishedAt, 13_480.5)
    }

    func testAbsentDecodesAsTheDefaultsWithoutThrowing() throws {
        let a = try agent(#"{"session_id": "s1", "project": "app"}"#)
        XCTAssertFalse(a.canDismiss)
        XCTAssertEqual(a.finishedAt, 0)
        XCTAssertEqual(a.project, "app")
    }

    func testWronglyTypedDecodesAsTheDefaultsAndKeepsTheRow() throws {
        let a = try agent(#"{"session_id": "s1", "project": "app", "can_dismiss": "yes", "finished_at": "soon"}"#)
        XCTAssertFalse(a.canDismiss)
        XCTAssertEqual(a.finishedAt, 0)
        XCTAssertEqual(a.project, "app")
    }
}
