import XCTest
@testable import BobPanel

/// The decisions a card's plan recorded, on the on-open card read
/// (`plans/2026-12-06-decision-records-revisit-if.md`). The read is ragged on
/// purpose: an older daemon sends none, and one absent key must never blank
/// the card window.
final class CardDecisionsTests: XCTestCase {
    private func report(_ json: String) throws -> BoardReport {
        try JSONDecoder().decode(BoardReport.self, from: Data(json.utf8))
    }

    func testAnOlderDaemonSendsNoDecisionsAndTheReportStillDecodes() throws {
        let r = try report(#"{"available":true,"cards":[]}"#)
        XCTAssertTrue(r.available)
        XCTAssertNil(r.decisions)
    }

    func testAnEmptyListIsEmptyNotMissing() throws {
        XCTAssertEqual(try report(#"{"decisions":[]}"#).decisions?.count, 0)
    }

    func testARecordMissingEveryKeyDecodesToDefaults() throws {
        let r = try report(#"{"decisions":[{}]}"#)
        XCTAssertEqual(r.decisions?.count, 1)
        XCTAssertEqual(r.decisions?.first?.question, "")
        XCTAssertEqual(r.decisions?.first?.options, [])
        XCTAssertEqual(r.decisions?.first?.reopened, false)
    }

    func testAFullRecordReadsVerbatimAndNamesWhoAndWhen() throws {
        let r = try report("""
        {"decisions":[{"id":"d1","question":"Where do they live?",
         "options":["a table","a column"],"chosen":"a table",
         "decided_by":"person","why":"it has fields.",
         "decided_on":"2026-12-06","reopened":false},
         {"id":"d2","question":"Q","options":[],"chosen":"x",
          "decided_by":"assumed","why":"","decided_on":"","reopened":true}]}
        """)
        let first = try XCTUnwrap(r.decisions?.first)
        XCTAssertEqual(first.chosen, "a table")
        XCTAssertEqual(first.others, ["a column"])
        XCTAssertEqual(first.byLine, "you · 6 Dec 2026")
        let second = try XCTUnwrap(r.decisions?.last)
        XCTAssertEqual(second.byLine, "assumed")
        XCTAssertTrue(second.reopened)
    }
}
