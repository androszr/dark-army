import XCTest
import AppKit
@testable import BobPanel

/// The Worktrees tab's pure halves: the page's decoders, the follow-up rule,
/// the project narrowing, the lines it draws, the reporting reply and the
/// tab strip's fit. Nothing here opens a window or a socket.
final class WorktreesPaneTests: XCTestCase {
    private let words: [(String, String)] = [
        ("no_card", "No card"), ("merging", "Merging…"),
        ("queued", "Waiting its turn to merge"), ("merged", "Merged"),
        ("gone", "Nothing left to merge"), ("conflict", "Conflict"),
        ("checks_failed", "Checks failed"), ("blocked", "Merge stopped"),
        ("working", "Work in progress"), ("unreadable", "Could not read"),
        ("waiting", "Finished — not ready to merge"),
        ("nothing", "Nothing to merge"), ("done", "Work done"),
    ]

    private func decode(_ json: String) throws -> WorktreesPage {
        try JSONDecoder().decode(WorktreesPage.self, from: Data(json.utf8))
    }

    private func row(_ status: String = "done", project: String = "proj",
                     branch: String = "card/x", ahead: Int = 0, behind: Int = -1,
                     uncommitted: Int = 0, folder: String = "",
                     word: String = "") -> WorktreeRow {
        var r = WorktreeRow()
        r.status = status
        r.project = project
        r.branch = branch
        r.ahead = ahead
        r.behind = behind
        r.uncommitted = uncommitted
        r.folder = folder
        r.word = word
        return r
    }

    func testAWorkedRowLeadsToItsAgentOnlyWhileTheFleetHasIt() {
        var r = row("working")
        r.cardId = "c1"
        var card = BoardCard()
        card.id = "c1"
        card.sessionId = "s1"
        XCTAssertEqual(WorktreesPane.agentSession(row: r, cards: [card],
                                                  fleet: ["s1"]), "s1")
        // The session left the fleet: nothing to show.
        XCTAssertNil(WorktreesPane.agentSession(row: r, cards: [card], fleet: []))
        // A card nobody started, and a folder with no card.
        card.sessionId = ""
        XCTAssertNil(WorktreesPane.agentSession(row: r, cards: [card], fleet: ["s1"]))
        XCTAssertNil(WorktreesPane.agentSession(row: row("no_card"), cards: [card],
                                                fleet: ["s1"]))
    }

    func testAPageWithEveryStatusDecodesWordsVerbatim() throws {
        var rows: [String] = []
        for (status, word) in words {
            let behind = status == "done" ? #","behind":2"# : ""
            rows.append(#"{"card_id":"c-\#(status)","title":"t","project":"proj","status":"\#(status)","word":"\#(word)","line":"line \#(status)","ahead":1\#(behind)}"#)
        }
        let page = try decode(#"{"available":true,"rows":[\#(rows.joined(separator: ","))]}"#)
        XCTAssertEqual(page.rows.count, 13)
        for (index, (status, word)) in words.enumerated() {
            XCTAssertEqual(page.rows[index].status, status)
            XCTAssertEqual(page.rows[index].word, word)
            XCTAssertEqual(page.rows[index].line, "line \(status)")
        }
        XCTAssertEqual(page.rows.first(where: { $0.status == "done" })?.behind, 2)
        XCTAssertEqual(page.rows.first(where: { $0.status == "merged" })?.behind, -1)
    }

    func testAbsentKeysAndABadRowNeverBlankThePage() throws {
        let empty = try decode("{}")
        XCTAssertFalse(empty.available)
        XCTAssertTrue(empty.rows.isEmpty)
        let page = try decode(#"{"available":true,"rows":[{"card_id":"a","ahead":"many"},{"card_id":"","project":"p","folder":".worktrees/x","status":"no_card"}]}"#)
        XCTAssertFalse(page.rows.isEmpty)
        let orphan = try XCTUnwrap(page.rows.first(where: { $0.cardId.isEmpty }))
        XCTAssertEqual(orphan.id, "folder:p:.worktrees/x:\(orphan.ordinal)")
    }

    func testFollowUpOnlyWhileAMergeMovesOnScreen() {
        XCTAssertTrue(WorktreesPane.followUpWanted(rows: [row("merging")], showing: true))
        XCTAssertTrue(WorktreesPane.followUpWanted(rows: [row("queued")], showing: true))
        XCTAssertFalse(WorktreesPane.followUpWanted(
            rows: [row("done"), row("merged"), row("working")], showing: true))
        XCTAssertFalse(WorktreesPane.followUpWanted(rows: [row("merging")], showing: false))
        XCTAssertFalse(WorktreesPane.followUpWanted(rows: [], showing: true))
    }

    func testShownFollowsTheBoardsPicker() {
        let rows = [row(project: "proj"), row(project: "other")]
        XCTAssertEqual(WorktreesPane.shown(rows: rows, showsProject: { _ in true }).count, 2)
        let one = WorktreesPane.shown(rows: rows, showsProject: { $0 == "proj" })
        XCTAssertEqual(one.map(\.project), ["proj"])
        XCTAssertEqual(WorktreesPane.projects(of: rows), ["proj", "other"])
    }

    func testTheDetailLineNamesAheadBehindAndUncommitted() {
        let line = WorktreesPane.detailLine(
            row: row(branch: "card/x", ahead: 3, behind: 1, uncommitted: 2),
            severalProjects: false)
        XCTAssertEqual(line, "card/x · 3 commits · 1 behind main · 2 not committed")
        XCTAssertEqual(WorktreesPane.detailLine(
            row: row(branch: "card/x", ahead: 1, behind: 0), severalProjects: false),
                       "card/x · 1 commit")
        XCTAssertEqual(WorktreesPane.detailLine(
            row: row("no_card", branch: "", folder: ".worktrees/stray"),
            severalProjects: false), ".worktrees/stray")
        XCTAssertTrue(WorktreesPane.detailLine(row: row(), severalProjects: true)
            .hasPrefix("proj · "))
    }

    func testTheTallyReadsThePagesOwnWords() {
        let rows = [row(word: "Work done"), row(word: "Work in progress"),
                    row(word: "Work done")]
        XCTAssertEqual(WorktreesRail.tally(rows: rows), "2 Work done · 1 Work in progress")
        XCTAssertEqual(WorktreesRail.tally(rows: []), "")
    }

    func testReportingResultKeepsTheSuccessReport() {
        func result(_ code: Int, _ body: String) -> ActionResult {
            DaemonClient.reportingResult(code: code, data: Data(body.utf8))
        }
        var r = result(200, #"{"ok":true,"detail":"Merging 2 cards…"}"#)
        XCTAssertTrue(r.ok)
        XCTAssertEqual(r.detail, "Merging 2 cards…")
        r = result(200, #"{"ok":true,"detail":"Deleted .worktrees/card-ab12cd34."}"#)
        XCTAssertTrue(r.ok)
        XCTAssertEqual(r.detail, "Deleted .worktrees/card-ab12cd34.")
        r = result(409, #"{"ok":false,"detail":"Not that one."}"#)
        XCTAssertFalse(r.ok)
        XCTAssertEqual(r.detail, "Not that one.")
        r = result(200, "")
        XCTAssertTrue(r.ok)
        XCTAssertEqual(r.detail, "")
        r = result(500, "")
        XCTAssertFalse(r.ok)
        XCTAssertEqual(r.detail, ActionResult.refusalText(detail: ""))
    }

    @MainActor
    func testHidingStopsTheFollowUpAndRereads() {
        let state = WorktreesState()
        state.setShowing(true)
        XCTAssertTrue(state.rereadAllowed)
        state.setShowing(false)
        XCTAssertFalse(state.rereadAllowed)
        XCTAssertFalse(state.followScheduled)
        state.setShowing(true)
        state.stop()
        XCTAssertFalse(state.rereadAllowed)
        XCTAssertFalse(state.followScheduled)
    }

    @MainActor
    func testAnArmedDeleteGoesWhenItsRowIsNoLongerShown() {
        let state = WorktreesState()
        var gone = row("merged"); gone.cardId = "a"; gone.removable = true
        var kept = row("merged"); kept.cardId = "b"; kept.removable = true
        state.removeArmed = gone.id
        state.settle(shown: [gone, kept])
        XCTAssertEqual(state.removeArmed, gone.id)
        state.settle(shown: [kept])
        XCTAssertNil(state.removeArmed)
    }

    @MainActor
    func testTheBatchReportEndsWithTheMerges() {
        let state = WorktreesState()
        state.report = "Merging 2 cards"
        state.reportIsBatch = true
        state.settle(shown: [row("done")])
        XCTAssertEqual(state.report, "Merging 2 cards")
        state.settle(shown: [row("merging")])
        XCTAssertEqual(state.report, "Merging 2 cards")
        state.settle(shown: [row("merged")])
        XCTAssertEqual(state.report, "")
        state.report = "Merging 1 card"
        state.stop()
        XCTAssertEqual(state.report, "")
    }

    @MainActor
    func testARereadSkippedWhileHiddenIsOwedOnShowing() {
        let state = WorktreesState()
        state.setShowing(true)
        XCTAssertFalse(state.setShowing(true))
        state.setShowing(false)
        state.reread(client: DaemonClient(), board: BoardState())
        XCTAssertTrue(state.setShowing(true))
        XCTAssertFalse(state.setShowing(true))
    }

    @MainActor
    func testAShortBatchThatFinishedBeforeAnyReadStillClears() {
        let state = WorktreesState()
        state.report = "Merging 1 card"
        state.reportIsBatch = true
        // A read that began before the report was set proves nothing.
        state.settle(shown: [row("done")], started: 0)
        XCTAssertEqual(state.report, "Merging 1 card")
        state.settle(shown: [row("done")], started: 1)
        XCTAssertEqual(state.report, "")
    }

    @MainActor
    func testABatchedRowStillMergeableKeepsTheReport() {
        let state = WorktreesState()
        state.report = "Merging 1 card"
        state.reportIsBatch = true
        var r = row("done")
        r.cardId = "card-1"
        r.mergeable = true
        state.batchIds = [r.id]
        // The daemon has not yet recorded the card as merging.
        state.settle(shown: [r], started: 1)
        XCTAssertEqual(state.report, "Merging 1 card")
        XCTAssertTrue(state.batchUnsettled(shown: [r]))
        // Once it reads merging and then merged, the report ends.
        var m = r
        m.status = "merging"
        state.settle(shown: [m], started: 2)
        XCTAssertEqual(state.report, "Merging 1 card")
        var d = r
        d.status = "merged"
        d.mergeable = false
        state.settle(shown: [d], started: 3)
        XCTAssertEqual(state.report, "")
    }

    @MainActor
    func testADeleteReplyOutlivesAnUnrelatedMerge() {
        let state = WorktreesState()
        state.report = "Deleted the folder"
        state.settle(shown: [row("merging")], started: 1)
        state.settle(shown: [row("merged")], started: 2)
        XCTAssertEqual(state.report, "Deleted the folder")
    }

    @MainActor
    func testAnArmedDeleteGoesWhenItsRowStopsBeingRemovable() {
        let state = WorktreesState()
        var r = row("merged"); r.cardId = "a"; r.removable = true
        state.removeArmed = r.id
        state.settle(shown: [r])
        XCTAssertEqual(state.removeArmed, r.id)
        r.removable = false
        state.settle(shown: [r])
        XCTAssertNil(state.removeArmed)
    }

    func testEveryTabLabelFitsItsShare() {
        let share = (PanelMetrics.width - 24) / CGFloat(PanelView.Tab.allCases.count)
        let font = NSFont.monospacedSystemFont(ofSize: 10, weight: .semibold)
        for tab in PanelView.Tab.allCases {
            let label = NSAttributedString(
                string: tab.rawValue.uppercased(),
                attributes: [.font: font, .kern: 0.8])
            var width = label.size().width
            if tab == .inbox {
                let badge = NSAttributedString(string: "99", attributes: [.font: font])
                width += 4 + badge.size().width
            }
            XCTAssertLessThanOrEqual(width, share, "\(tab.rawValue) does not fit")
        }
        XCTAssertEqual(PanelView.Tab.allCases.last, .worktrees)
    }
}
