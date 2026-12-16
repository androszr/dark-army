import XCTest
@testable import BobPanel

/// What a refinement left on a Prep card that needs no work, as the panel
/// decodes it: every key tolerant, and Delete is offered on a Prep card only.
final class NoWorkMarkTests: XCTestCase {

    private func card(_ json: String) throws -> BoardCard {
        try JSONDecoder().decode(BoardCard.self, from: Data(json.utf8))
    }

    func testAbsentKeysDecodeToNoNote() throws {
        let row = try card(#"{"id":"a","title":"t"}"#)
        XCTAssertEqual(row.noWorkNote, "")
        XCTAssertFalse(row.noWorkDue)
    }

    func testANoteOnAPrepCardIsDueEvenFromADaemonThatSendsNoBit() throws {
        let row = try card(
            #"{"id":"a","title":"t","column_name":"prep","no_work_note":"fixed by abc"}"#)
        XCTAssertEqual(row.noWorkNote, "fixed by abc")
        XCTAssertTrue(row.noWorkDue)
    }

    func testTheDaemonsOwnBitWinsAndOtherColumnsOfferNothing() throws {
        let held = try card(
            #"{"id":"a","title":"t","column_name":"prep","no_work_note":"x","no_work_due":false}"#)
        XCTAssertFalse(held.noWorkDue)
        let moved = try card(
            #"{"id":"a","title":"t","column_name":"backlog","no_work_note":"x","no_work_due":true}"#)
        XCTAssertFalse(moved.noWorkDue)
    }

    func testTheInboxLineIsTheReasonAfterADash() {
        XCTAssertEqual(Inbox.nothingToDoDetail("already fixed"), "Nothing to do — already fixed")
    }
}
