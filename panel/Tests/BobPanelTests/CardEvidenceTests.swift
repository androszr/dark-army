import XCTest
@testable import BobPanel

/// `CardEvidence` decodes through the tolerant helpers: an older daemon sends
/// none, and one absent key never blanks the sheet (`docs/agent-checks.md`).
final class CardEvidenceTests: XCTestCase {
    func testAReportWithoutEvidenceDecodesToNil() throws {
        let data = Data(#"{"available": true, "cards": []}"#.utf8)
        let report = try JSONDecoder().decode(BoardReport.self, from: data)
        XCTAssertNil(report.evidence)
    }

    func testEvidenceDecodesWithAbsentKeysAndListsOnlyPictures() throws {
        let data = Data("""
        {"available": true, "cards": [],
         "evidence": {"available": true, "text": "# t",
           "files": [{"name": "a.png", "path": "/p/a.png"},
                     {"name": "run.log", "path": "/p/run.log"},
                     {"name": "B.JPG", "path": "/p/B.JPG"}, {}]}}
        """.utf8)
        let evidence = try XCTUnwrap(
            JSONDecoder().decode(BoardReport.self, from: data).evidence)
        XCTAssertTrue(evidence.available)
        XCTAssertEqual(evidence.reason, "")
        XCTAssertEqual(evidence.files.count, 4)
        XCTAssertEqual(evidence.pictures.map(\.name), ["a.png", "B.JPG"])
    }

    func testAnUnavailableEvidenceStatesItsReason() throws {
        let data = Data(#"{"cards": [], "evidence": {"available": false, "reason": "this card has no evidence"}}"#.utf8)
        let evidence = try XCTUnwrap(
            JSONDecoder().decode(BoardReport.self, from: data).evidence)
        XCTAssertFalse(evidence.available)
        XCTAssertEqual(evidence.reason, "this card has no evidence")
    }
}
