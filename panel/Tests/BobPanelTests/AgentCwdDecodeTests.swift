import XCTest
@testable import BobPanel

/// `cwd` is the session's working folder as the daemon's stub carries it.
/// The panel reads it verbatim to name a dropped file relative to it, and
/// decides nothing else from it. An older daemon (or a stub row) sends no
/// key, and Swift's synthesized `Decodable` would throw on that — so the
/// tolerant default is the point.
final class AgentCwdDecodeTests: XCTestCase {

    private func agent(_ json: String) throws -> Agent {
        try JSONDecoder().decode(Agent.self, from: Data(json.utf8))
    }

    func testAbsentDecodesAsEmptyAndDoesNotThrow() throws {
        let a = try agent(#"{"session_id": "s1", "project": "app"}"#)
        XCTAssertEqual(a.cwd, "")
        XCTAssertEqual(a.project, "app")
        XCTAssertEqual(Agent.stub(sessionId: "s2").cwd, "")
    }

    func testPresentDecodesVerbatim() throws {
        XCTAssertEqual(try agent(#"{"session_id": "s1", "cwd": "/Users/me/Code/app"}"#).cwd,
                       "/Users/me/Code/app")
        XCTAssertEqual(
            try agent(#"{"session_id": "s1", "cwd": "/r/.worktrees/card-ab12cd34/"}"#).cwd,
            "/r/.worktrees/card-ab12cd34/")
    }

    func testAWrongTypeDecodesAsEmptyAndKeepsTheRow() throws {
        let a = try agent(#"{"session_id": "s1", "cwd": 7, "name": "x"}"#)
        XCTAssertEqual(a.cwd, "")
        XCTAssertEqual(a.name, "x")
    }
}
