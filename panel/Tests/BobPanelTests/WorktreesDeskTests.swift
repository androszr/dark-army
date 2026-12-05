import XCTest
@testable import BobPanel

/// The Worktrees column's pure halves: the tally words as filters, the
/// project scope that follows the board without writing it, the cap line and
/// DELETE ALL's words (plans/2026-12-05-pages-usability.md, W1 to W6).
@MainActor
final class WorktreesDeskTests: XCTestCase {
    private func row(_ id: String, project: String, word: String,
                     status: String = "done") -> WorktreeRow {
        var r = WorktreeRow()
        r.cardId = id
        r.project = project
        r.word = word
        r.status = status
        return r
    }

    func testTheTallyCountsWordsInFirstSeenOrder() {
        let rows = [row("a", project: "p", word: "Work done"),
                    row("b", project: "p", word: "Conflict"),
                    row("c", project: "p", word: "Work done")]
        let items = WorktreesRail.tallyItems(rows: rows)
        XCTAssertEqual(items.map(\.word), ["Work done", "Conflict"])
        XCTAssertEqual(items.map(\.count), [2, 1])
        XCTAssertEqual(WorktreesRail.tally(rows: rows), "2 Work done · 1 Conflict")
        XCTAssertEqual(WorktreesRail.tally(rows: []), "")
    }

    func testTheSameWordAgainShowsEveryStatus() {
        XCTAssertEqual(WorktreesRail.toggledFilter(current: "", tapped: "Conflict"), "Conflict")
        XCTAssertEqual(WorktreesRail.toggledFilter(current: "Conflict", tapped: "Conflict"), "")
        XCTAssertEqual(WorktreesRail.toggledFilter(current: "Conflict", tapped: "Merged"), "Merged")
    }

    func testTheColumnsProjectChoiceDefaultsToTheBoardAndOverridesIt() {
        let state = WorktreesState()
        let board = BoardState()
        let rows = [row("a", project: "alpha", word: "x"),
                    row("b", project: "beta", word: "x")]
        // No choice: follows the board (no filter set: every project).
        XCTAssertEqual(state.inScope(rows: rows, board: board).count, 2)
        state.projectChoice = "beta"
        XCTAssertEqual(state.inScope(rows: rows, board: board).map(\.cardId), ["b"])
        state.projectChoice = ""
        XCTAssertEqual(state.inScope(rows: rows, board: board).count, 2)
        // The board's own filter is never written by the column.
        XCTAssertTrue(board.projectFilter.isEmpty)
        state.statusFilter = "nothing like it"
        XCTAssertTrue(state.visible(rows: rows, board: board).isEmpty)
    }

    func testTheProjectWordsSayWhoseChoiceItIs() {
        XCTAssertEqual(WorktreesRail.projectWords(choice: nil, board: "alpha"),
                       "alpha · the board's picker")
        XCTAssertEqual(WorktreesRail.projectWords(choice: nil, board: nil),
                       "every project · the board's picker")
        XCTAssertEqual(WorktreesRail.projectWords(choice: "", board: "alpha"), "every project")
        XCTAssertEqual(WorktreesRail.projectWords(choice: "beta", board: "alpha"), "beta")
    }

    func testTheCapAndDeleteAllWords() {
        let ids = (1...10).map { "c\($0)" }
        let all = WorktreeRows.tickAll(mergeable: ids)
        XCTAssertEqual(all.ids.count, 8)
        XCTAssertTrue(all.capped)
        XCTAssertNil(WorktreeRows.capLine(mergeable: 8))
        XCTAssertTrue(WorktreeRows.capLine(mergeable: 10)?.contains("8 of 10") ?? false)
        XCTAssertEqual(WorktreeRows.deleteAllVerb(count: 4, armed: false), "DELETE ALL 4")
        XCTAssertEqual(WorktreeRows.deleteAllVerb(count: 4, armed: true),
                       "Delete 4 leftover folders?")
        XCTAssertEqual(WorktreeRows.deleteAllReport(deleted: 2, total: 4, refusal: "In use"),
                       "Deleted 2 of 4, then stopped: In use")
    }

    func testReadAtIsRecordedWhereTheStateHoldsIt() {
        let state = WorktreesState()
        XCTAssertNil(state.readAt)
        XCTAssertEqual(PageFreshness.words(readAt: state.readAt, loading: false, now: Date()), "")
    }
}

final class RailBusyTests: XCTestCase {
    func testMergeWaitsForDeleteAll() {
        XCTAssertTrue(RailBusy.mergeEnabled(count: 1, tooMany: false, sending: false, deletingAll: false))
        XCTAssertFalse(RailBusy.mergeEnabled(count: 1, tooMany: false, sending: false, deletingAll: true))
    }

    func testDeleteAllWaitsForASingleDelete() {
        XCTAssertTrue(RailBusy.deleteAllEnabled(deletingAll: false, sending: false, removing: []))
        XCTAssertFalse(RailBusy.deleteAllEnabled(deletingAll: false, sending: false, removing: ["a"]))
        XCTAssertFalse(RailBusy.deleteAllEnabled(deletingAll: true, sending: false, removing: []))
    }
}
