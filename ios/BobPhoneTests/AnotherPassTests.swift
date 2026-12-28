import XCTest
@testable import BobPhone

/// Reopen with what to change, the phone's half: what it decodes and what it
/// sends. The rules themselves are the Mac's, byte for byte.
final class AnotherPassTests: XCTestCase {
    func testACardWithoutTheKeyDecodesEmpty() throws {
        let bare = try JSONDecoder().decode(BoardCard.self, from: Data("{}".utf8))
        XCTAssertEqual(bare.changeRequest, "")
        let asked = try JSONDecoder().decode(
            BoardCard.self, from: Data(#"{"change_request":"Bigger"}"#.utf8))
        XCTAssertEqual(asked.changeRequest, "Bigger")
    }

    func testAnOlderMacDoesNotTakeTheWords() throws {
        let bare = try JSONDecoder().decode(Board.self, from: Data("{}".utf8))
        XCTAssertFalse(bare.changeRequestSupported)
        let new = try JSONDecoder().decode(
            Board.self, from: Data(#"{"change_request_supported":true}"#.utf8))
        XCTAssertTrue(new.changeRequestSupported)
    }

    func testADraftGivesWayToNewerStoredWords() {
        let draft = AnotherPass.Draft(text: "typed", over: "old")
        XCTAssertEqual(AnotherPass.prefill(draft: draft, stored: "old"), "typed")
        XCTAssertEqual(AnotherPass.prefill(draft: draft, stored: "newer"), "newer")
    }

    func testASkipSendsTheMoveAloneAndASentenceRidesIt() {
        XCTAssertEqual(AnotherPass.moveFields(to: "backlog", text: "", stored: ""),
                       ["column_name": "backlog"])
        XCTAssertEqual(AnotherPass.moveFields(to: "prep", text: "Bigger", stored: ""),
                       ["column_name": "prep", "change_request": "Bigger"])
        XCTAssertNil(AnotherPass.tooLong(String(repeating: "x", count: 3900)))
        XCTAssertEqual(AnotherPass.tooLong(String(repeating: "x", count: 3901)),
                       "1 character too long. The most is 3900.")
    }
}
