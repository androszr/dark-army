import XCTest
@testable import BobPanel

/// Start stays disabled from the press until the daemon has visibly taken
/// it: while the card is `dispatching`, and while its folder is prepared
/// (7 Dec 2026: Start re-enabled for the seconds the folder took, a badge
/// flashed, then the card jumped to In progress).
final class BoardStartHoldTests: XCTestCase {

    private func card(_ json: String) throws -> BoardCard {
        try JSONDecoder().decode(BoardCard.self, from: Data(json.utf8))
    }

    func testAPreparingNoteOutsideDoneIsAFolderBeingPrepared() throws {
        let preparing = try card(#"{"id":"a","column_name":"backlog","worktree_note":"Dark Army is preparing this card's own branch and folder."}"#)
        XCTAssertTrue(preparing.isPreparingFolder)
        let kept = try card(#"{"id":"a","column_name":"done","worktree_note":"Kept: unsaved work."}"#)
        XCTAssertFalse(kept.isPreparingFolder, "a Done card's note is a kept folder")
        let plain = try card(#"{"id":"a","column_name":"backlog"}"#)
        XCTAssertFalse(plain.isPreparingFolder)
    }

    @MainActor
    func testStartingIsHeldWhileTheFolderIsPrepared() throws {
        let state = BoardState()
        state.starting.insert("a")
        var board = Board()
        board.cards = [try card(#"{"id":"a","column_name":"backlog","worktree_note":"preparing"}"#)]
        state.reconcile(with: board)
        XCTAssertTrue(state.starting.contains("a"), "preparing is part of starting")

        board.cards = [try card(#"{"id":"a","column_name":"in_progress","link_state":"dispatching"}"#)]
        state.reconcile(with: board)
        XCTAssertTrue(state.starting.contains("a"), "dispatching still holds")

        board.cards = [try card(#"{"id":"a","column_name":"in_progress","link_state":"live"}"#)]
        state.reconcile(with: board)
        XCTAssertFalse(state.starting.contains("a"), "the session arrived")
    }
}
