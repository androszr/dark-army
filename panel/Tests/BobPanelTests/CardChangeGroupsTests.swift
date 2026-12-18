import XCTest
@testable import BobPanel

/// The Done card's CHANGES list, split into tests and everything else.
///
/// The daemon orders the listing tests first and states `is_test` on every
/// row; `CardChangeGroups` only splits what it was handed, keeps each row's
/// listing index (the diff fetch is by that index) and owns the words.
final class CardChangeGroupsTests: XCTestCase {

    private func file(_ path: String, test: Bool) throws -> CardChangeFile {
        let json = "{\"path\":\"\(path)\",\"added\":1,\"removed\":0,\"binary\":false,\"is_test\":\(test)}"
        return try JSONDecoder().decode(CardChangeFile.self, from: Data(json.utf8))
    }

    func testAMixedListSplitsAndKeepsListingIndices() throws {
        let files = [try file("tests/test_a.py", test: true),
                     try file("tests/test_b.py", test: true),
                     try file("src/a.py", test: false),
                     try file("src/b.py", test: false)]
        let groups = CardChangeGroups.split(files)
        XCTAssertEqual(groups.tests.map { $0.index }, [0, 1])
        XCTAssertEqual(groups.tests.map { $0.file.path }, ["tests/test_a.py", "tests/test_b.py"])
        XCTAssertEqual(groups.rest.map { $0.index }, [2, 3])
        XCTAssertEqual(groups.rest.map { $0.file.path }, ["src/a.py", "src/b.py"])
    }

    func testAnAllTestsListLeavesTheRestEmpty() throws {
        let groups = CardChangeGroups.split([try file("tests/test_a.py", test: true)])
        XCTAssertEqual(groups.tests.count, 1)
        XCTAssertTrue(groups.rest.isEmpty)
    }

    func testANoTestsListLeavesTheTestsEmpty() throws {
        let groups = CardChangeGroups.split([try file("a.txt", test: false),
                                             try file("b.txt", test: false)])
        XCTAssertTrue(groups.tests.isEmpty)
        XCTAssertEqual(groups.rest.map { $0.index }, [0, 1])
    }

    func testAnEmptyListSplitsToNothing() {
        let groups = CardChangeGroups.split([])
        XCTAssertTrue(groups.tests.isEmpty)
        XCTAssertTrue(groups.rest.isEmpty)
    }

    func testAnUnorderedListStillKeepsEachRowsOwnIndex() throws {
        let files = [try file("src/a.py", test: false),
                     try file("tests/test_a.py", test: true)]
        let groups = CardChangeGroups.split(files)
        XCTAssertEqual(groups.tests.map { $0.index }, [1])
        XCTAssertEqual(groups.rest.map { $0.index }, [0])
    }

    func testTheThreeStrings() {
        XCTAssertEqual(CardChangeGroups.testsTitle(3), "TESTS ADDED OR CHANGED · 3")
        XCTAssertEqual(CardChangeGroups.restTitle(12), "EVERYTHING ELSE · 12")
        XCTAssertEqual(CardChangeGroups.noTestsLine, "No tests changed on this branch.")
    }

    func testAMissingIsTestKeyDecodesAsNotATest() throws {
        let json = "{\"path\":\"a.txt\",\"added\":1,\"removed\":0,\"binary\":false}"
        let decoded = try JSONDecoder().decode(CardChangeFile.self, from: Data(json.utf8))
        XCTAssertFalse(decoded.isTest)
    }
}
