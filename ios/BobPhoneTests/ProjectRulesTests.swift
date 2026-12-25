import XCTest
@testable import BobPhone

/// The project page's rows and the words of Results.
final class ProjectRulesTests: XCTestCase {
    func testARowAMacDoesNotServeIsAbsent() {
        XCTAssertEqual(ProjectRules.rows(ProjectMarkers()), [])
        var all = ProjectMarkers(git: true, plans: true, reports: true, notes: true,
                                 outcomes: true, workFolders: 2)
        XCTAssertEqual(ProjectRules.rows(all), ProjectRow.allCases)
        all.plans = false
        XCTAssertTrue(ProjectRules.rows(all).contains(.plans))
        all.workFolders = 0
        XCTAssertFalse(ProjectRules.rows(all).contains(.workFolders))
    }

    func testOneFailedReadBesideFourGoodOnes() {
        let facts: [ProjectRow: ProjectFact] = [.changes: .count(3), .plans: .count(4),
                                                .notes: .failed, .results: .count(2),
                                                .workFolders: .count(1)]
        XCTAssertEqual(ProjectRow.allCases.map { ProjectRules.detail($0, facts[$0]!) },
                       ["3 files", "4", "Did not load", "2 finished", "1 folder"])
        XCTAssertEqual(ProjectRules.detail(.notes, .loading), "")
    }

    func testResultsNeverCallAnUnjudgedCardUnwanted() {
        let none = ResultsWords.make(accepted: 0, submitted: 225, reworked: 5)
        XCTAssertEqual(none.lines, ["225 finished", "None marked yet"])
        XCTAssertNil(none.fraction)
        XCTAssertEqual(none.again, "5 needed another try")
        let some = ResultsWords.make(accepted: 10, submitted: 11, reworked: 0)
        XCTAssertEqual(some.lines, ["10 of 11", "were what you wanted"])
        XCTAssertEqual(some.fraction ?? 0, 10.0 / 11.0, accuracy: 0.001)
        XCTAssertEqual(some.again, "")
        let above = ResultsWords.make(accepted: 12, submitted: 11, reworked: 0)
        XCTAssertEqual(above.lines, ["12 were what you wanted.", "11 were handed in."])
        XCTAssertNil(above.fraction)
    }

    func testACutListsCountSaysSo() {
        XCTAssertEqual(ProjectRules.detail(.plans, .atLeast(3)), "At least 3")
    }
}
