import XCTest
@testable import BobPhone

/// Which plans wait, how they group, what a report is called and how long it
/// takes to read.
final class LibraryRulesTests: XCTestCase {
    private func card(_ id: String, _ change: (inout BoardCard) -> Void = { _ in }) -> BoardCard {
        var c = BoardCard()
        c.id = id
        c.column = "backlog"
        c.planPath = "/r/plans/\(id).md"
        change(&c)
        return c
    }

    private func row(_ path: String, _ project: String, day: String = "",
                     card: String = "") -> PlanRow {
        var row = PlanRow()
        row.path = path
        row.project = project
        row.day = day
        row.cardId = card
        return row
    }

    private func board(_ cards: [BoardCard], supported: Bool = true) -> Board {
        var board = Board()
        board.cards = cards
        board.planApprovalSupported = supported
        return board
    }

    func testEachConditionAloneStopsAPlanWaiting() throws {
        XCTAssertTrue(LibraryRules.waits(card("a")))
        let unmet = try JSONDecoder().decode(BoardCard.self, from: Data(
            #"{"id":"a","column_name":"backlog","plan_path":"/p","dependencies":[{"id":"b","met":false}]}"#.utf8))
        XCTAssertFalse(LibraryRules.waits(card("a") { $0.dependencies = unmet.dependencies }))
        let changes: [(inout BoardCard) -> Void] = [
            { $0.column = "prep" }, { $0.planPath = "" }, { $0.planApproved = "x" },
            { $0.sessionId = "s" }, { $0.queueState = "queued" },
            { $0.startWhenPlanned = true }, { $0.goalMark = "AUTO" },
        ]
        for (at, change) in changes.enumerated() {
            XCTAssertFalse(LibraryRules.waits(card("a", change)), "change \(at)")
        }
    }

    func testAnOlderMacHasNothingWaiting() {
        XCTAssertTrue(LibraryRules.waiting(in: board([card("a")], supported: false)).isEmpty)
    }

    func testWaitingKeepsTheBoardsOrderAndNeverListsAPlanTwice() {
        let cards = [card("z"), card("a"), card("b") { $0.column = "done" }]
        let rows = [row("/a", "one", day: "2026-12-01", card: "a"),
                    row("/b", "one", day: "2026-12-03", card: "b"),
                    row("/z", "two", day: "2026-11-01", card: "z"),
                    row("/x", "one", day: "2026-12-02"),
                    row("/x", "one", day: "2026-12-02")]
        let waiting = LibraryRules.waitingRows(rows, board: board(cards))
        XCTAssertEqual(waiting.map(\.path), ["/z", "/a"])
        let groups = LibraryRules.groups(rows, excluding: waiting, chosen: "")
        XCTAssertEqual(groups.map(\.project), ["one"])
        XCTAssertEqual(groups[0].rows.map(\.path), ["/b", "/x"])
    }

    func testTheChosenProjectComesFirstThenTheNewestPlan() {
        let rows = [row("/1", "old", day: "2026-01-01"), row("/2", "new", day: "2026-12-01"),
                    row("/3", "chosen", day: "2025-01-01")]
        XCTAssertEqual(LibraryRules.groups(rows, excluding: [], chosen: "chosen")
            .map(\.project), ["chosen", "new", "old"])
    }

    func testReportTitleAndAmber() {
        XCTAssertEqual(LibraryRules.reportTitle(verdict: "  "), LibraryRules.noAnswer)
        XCTAssertEqual(LibraryRules.reportTitle(verdict: "Build it"), "Build it")
        XCTAssertTrue(LibraryRules.amber(verdict: "", recommendation: "build"))
        XCTAssertTrue(LibraryRules.amber(verdict: "v", recommendation: "needs-decision"))
        XCTAssertTrue(LibraryRules.amber(verdict: "v", recommendation: "more-scouting"))
        XCTAssertFalse(LibraryRules.amber(verdict: "v", recommendation: "build"))
        XCTAssertFalse(LibraryRules.amber(verdict: "v", recommendation: "do-not-build"))
    }

    func testDayWords() throws {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC")!
        let now = try XCTUnwrap(calendar.date(from: DateComponents(year: 2026, month: 12, day: 23, hour: 12)))
        func words(_ day: String) -> String {
            LibraryRules.dayWords(day, now: now, calendar: calendar)
        }
        XCTAssertEqual(words("2026-12-23"), "today")
        XCTAssertEqual(words("2026-12-22"), "yesterday")
        XCTAssertEqual(words("2026-12-17"), "Thursday")
        XCTAssertEqual(words("2026-12-15"), "last week")
        XCTAssertEqual(words("2025-12-15"), "15 Dec 2025")
        XCTAssertEqual(words(""), "")
    }

    func testReadingMinutes() {
        XCTAssertEqual([0, 1, 200, 201].map { LibraryRules.readingMinutes(words: $0) },
                       [1, 1, 1, 2])
    }

    func testWhyIsTheFirstParagraphUnderWhatWasFound() {
        let body = "## Question\nq\n\n## What was found\n\nfirst line\nsame paragraph\n\nsecond\n## Evidence\nx"
        XCTAssertEqual(LibraryRules.why(body), "first line same paragraph")
        XCTAssertEqual(LibraryRules.why("## Evidence\nx"), "")
    }
}
