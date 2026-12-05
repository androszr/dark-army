import Combine
import XCTest
@testable import BobPanel

/// The card window's speed work (`plans/2026-12-05-panel-redraw-speed.md`,
/// items 2, 9 and 10): the held per-card answers, the narrow feed the sheet
/// observes, the timeline's shared formatter and the worktrees grouping.
@MainActor
final class CardWindowSpeedTests: XCTestCase {
    // MARK: item 9, the held answers

    func testAHeldMapAnswersWhatItStoredAndNothingElse() {
        var held = HeldMap<Int>(capacity: 3)
        XCTAssertNil(held.value(for: "a"))
        held.store(1, for: "a")
        XCTAssertEqual(held.value(for: "a"), 1)
        XCTAssertNil(held.value(for: "b"), "a key it never stored is a miss")
        held.store(2, for: "a")
        XCTAssertEqual(held.value(for: "a"), 2, "a newer answer replaces the old")
        XCTAssertEqual(held.order, ["a"])
    }

    func testAHeldMapDropsTheOldestPastItsCapacity() {
        var held = HeldMap<Int>(capacity: 2)
        held.store(1, for: "a")
        held.store(2, for: "b")
        held.store(1, for: "a")          // `a` is newest again
        held.store(3, for: "c")          // over capacity: `b` is oldest
        XCTAssertNil(held.value(for: "b"))
        XCTAssertEqual(held.value(for: "a"), 1)
        XCTAssertEqual(held.value(for: "c"), 3)
        XCTAssertEqual(held.order.count, 2)
    }

    // MARK: item 2, the sheet's feed

    private func agent(_ id: String) throws -> Agent {
        let json = #"{"session_id":"\#(id)","nickname":"n-\#(id)"}"#
        return try JSONDecoder().decode(Agent.self, from: Data(json.utf8))
    }

    private func snapshot(session: String, running: [Agent]) -> Snapshot {
        var snap = Snapshot()
        var card = BoardCard()
        card.id = "c1"
        card.sessionId = session
        snap.board.cards = [card]
        snap.agents.running = running
        return snap
    }

    func testTheFeedHoldsOnlyTheOpenCardsSessions() throws {
        let client = DaemonClient()
        let state = BoardState()
        client.snapshot = snapshot(session: "s1",
                                   running: [try agent("s1"), try agent("other")])
        let feed = CardSheetFeed(client: client, state: state)
        XCTAssertTrue(feed.rows.isEmpty, "no card open, nothing held")
        state.editing = "c1"
        XCTAssertEqual(Set(feed.rows.keys), ["s1"])
        XCTAssertEqual(feed.row(session: "s1")?.1, "running")
        XCTAssertNil(feed.row(session: "other"))
        state.editing = BoardState.newCard
        XCTAssertTrue(feed.rows.isEmpty)
    }

    func testAnUnrelatedFrameRepublishesNothingAndARelatedOneDoes() throws {
        let client = DaemonClient()
        let state = BoardState()
        state.editing = "c1"
        client.snapshot = snapshot(session: "s1", running: [try agent("s1")])
        let feed = CardSheetFeed(client: client, state: state)
        var publishes = 0
        let bag = feed.objectWillChange.sink { _ in publishes += 1 }
        defer { bag.cancel() }

        // Another session changes, the card's own does not: quiet.
        var other = try agent("other")
        other.nickname = "changed"
        client.snapshot = snapshot(session: "s1",
                                   running: [try agent("s1"), other])
        XCTAssertEqual(publishes, 0)

        // The card's own session changes: the sheet hears of it.
        var mine = try agent("s1")
        mine.nickname = "renamed"
        client.snapshot = snapshot(session: "s1", running: [mine])
        XCTAssertEqual(publishes, 1)
        XCTAssertEqual(feed.row(session: "s1")?.0.nickname, "renamed")
    }

    func testTheFeedFollowsDictationAndCollaboration() {
        let client = DaemonClient()
        let state = BoardState()
        let feed = CardSheetFeed(client: client, state: state)
        XCTAssertFalse(feed.dictation.available)
        client.context.settings.macwhisperInstalled = true
        client.context.settings.accessibilityTrusted = true
        client.context.settings.dictationShortcutLabel = "Right ⌘"
        XCTAssertTrue(feed.dictation.available)
        XCTAssertEqual(feed.dictation.shortcutLabel, "Right ⌘")
        XCTAssertFalse(feed.hasCollaboration)
    }

    // MARK: item 2, the shared timeline formatter

    func testTheTimelineMomentIsTheSameWordsAsBefore() {
        XCTAssertEqual(CardTimeline.when(nil), CardTimeline.notObserved)
        XCTAssertEqual(CardTimeline.when(0), CardTimeline.notObserved)
        let formatter = DateFormatter()
        formatter.setLocalizedDateFormatFromTemplate("d MMM HH:mm")
        let at = 1_780_000_000.0
        XCTAssertEqual(CardTimeline.when(at),
                       formatter.string(from: Date(timeIntervalSince1970: at)))
        XCTAssertEqual(CardTimeline.when(at), CardTimeline.when(at))
    }

    // MARK: item 10, the worktrees grouping

    func testWorktreesGroupByProjectInFirstSeenOrderAndKeepRowOrder() {
        func row(_ project: String, _ folder: String) -> WorktreeRow {
            var r = WorktreeRow()
            r.project = project
            r.folder = folder
            return r
        }
        let rows = [row("b", "1"), row("a", "2"), row("b", "3"), row("a", "4")]
        let groups = WorktreesPane.grouped(rows)
        XCTAssertEqual(groups.map(\.project), WorktreesPane.projects(of: rows))
        XCTAssertEqual(groups.map(\.project), ["b", "a"])
        XCTAssertEqual(groups[0].rows.map(\.folder), ["1", "3"])
        XCTAssertEqual(groups[1].rows.map(\.folder), ["2", "4"])
        XCTAssertTrue(WorktreesPane.grouped([]).isEmpty)
    }
}
