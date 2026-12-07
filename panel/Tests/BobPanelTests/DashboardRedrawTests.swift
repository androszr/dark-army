import XCTest
@testable import BobPanel

/// The dashboard's idle cost: its card-derived figures are worked out once
/// per change of their inputs (`DashboardCardCache`), giving the answers
/// the per-body code gave, and its age clocks wake only when their words
/// can change (`DashboardAgeClock`) without ever missing a change.
final class DashboardRedrawTests: XCTestCase {

    private func card(_ id: String, _ project: String, _ column: String,
                      session: String = "") -> BoardCard {
        var card = BoardCard()
        card.id = id
        card.project = project
        card.column = column
        card.sessionId = session
        return card
    }

    private func board() -> Board {
        var board = Board()
        board.cards = [card("1", "a", "prep"), card("2", "a", "done"),
                       card("3", "b", "done", session: "s3"), card("4", "b", "ready"),
                       card("5", "a", "in_progress", session: "s5")]
        board.live.offDone = ["2"]
        return board
    }

    /// The old `DashboardView.stages` getter, verbatim in its calls.
    private func direct(_ board: Board, scope: Set<String>, working: Int) -> [DashboardRules.Stage] {
        guard !scope.isEmpty else {
            return DashboardRules.stages(
                counts: board.counts.isEmpty
                    ? DashboardRules.columnCounts(board.cards.map(\.column)) : board.counts,
                openCounts: board.openCounts, working: working,
                deploy: board.deploy.projects.reduce(0) { $0 + $1.cards.count },
                live: board.live.cards.count, liveDone: board.live.doneRecorded)
        }
        let offDone = Set(board.live.offDone)
        return DashboardRules.stages(
            counts: DashboardRules.scopedCounts(
                cards: board.cards.filter { !offDone.contains($0.id) }, selected: scope),
            openCounts: nil, working: working,
            deploy: board.deploy.projects
                .filter { DashboardRules.inScope($0.project, selected: scope) }
                .reduce(0) { $0 + $1.cards.count },
            live: board.live.cards
                .filter { DashboardRules.inScope($0.project, selected: scope) }.count)
    }

    func testStagesMatchThePerBodyAnswerUnderAllAndAScope() {
        let cache = DashboardCardCache()
        var b = board()
        XCTAssertEqual(cache.stages(board: b, scope: [], working: 2, scopedWorking: 9),
                       direct(b, scope: [], working: 2))
        XCTAssertEqual(cache.stages(board: b, scope: ["a"], working: 2, scopedWorking: 1),
                       direct(b, scope: ["a"], working: 1))
        b.counts = ["prep": 7, "done": 3]
        XCTAssertEqual(cache.stages(board: b, scope: [], working: 0, scopedWorking: 0),
                       direct(b, scope: [], working: 0))
    }

    func testStagesAreBuiltOncePerChange() {
        let cache = DashboardCardCache()
        var b = board()
        _ = cache.stages(board: b, scope: ["a"], working: 1, scopedWorking: 1)
        _ = cache.stages(board: b, scope: ["a"], working: 1, scopedWorking: 1)
        XCTAssertEqual(cache.stageBuilds, 1, "unchanged inputs are a hit")
        _ = cache.stages(board: b, scope: ["b"], working: 1, scopedWorking: 1)
        XCTAssertEqual(cache.stageBuilds, 2, "a new scope is a miss")
        b.cards[0].column = "backlog"
        XCTAssertEqual(cache.stages(board: b, scope: ["b"], working: 1, scopedWorking: 1),
                       direct(b, scope: ["b"], working: 1))
        XCTAssertEqual(cache.stageBuilds, 3, "changed cards are a miss")
        _ = cache.stages(board: b, scope: ["b"], working: 1, scopedWorking: 2)
        XCTAssertEqual(cache.stageBuilds, 4, "a changed working count is a miss")
        let copy = b   // same storage: a hit
        _ = cache.stages(board: copy, scope: ["b"], working: 1, scopedWorking: 2)
        XCTAssertEqual(cache.stageBuilds, 4)
    }

    func testCardForSessionMatchesTheBoardAndBuildsOncePerCards() {
        let cache = DashboardCardCache()
        var b = board()
        for id in ["s3", "s5", "nope", ""] {
            XCTAssertEqual(cache.card(forSession: id, board: b)?.id, b.card(forSession: id)?.id)
        }
        XCTAssertEqual(cache.mapBuilds, 1)
        b.cards.append(card("6", "a", "in_progress", session: "s6"))
        XCTAssertEqual(cache.card(forSession: "s6", board: b)?.id, "6")
        XCTAssertEqual(cache.mapBuilds, 2)
    }

    /// Walk the clock's entries and check every whole second between two
    /// of them would have drawn the words drawn at the earlier one.
    private func assertNeverStale(since: Double, from start: Double, seconds: Int,
                                  file: StaticString = #filePath, line: UInt = #line) {
        let iter = DashboardAgeClock(since: since)
            .entries(from: Date(timeIntervalSince1970: start), mode: .normal)
        var ticks: [Double] = []
        while let next = iter.next()?.timeIntervalSince1970, next <= start + Double(seconds) {
            ticks.append(next)
        }
        XCTAssertEqual(ticks.first ?? 0, start, accuracy: 1e-6, file: file, line: line)
        for (a, b) in zip(ticks, ticks.dropFirst()) {
            XCTAssertGreaterThan(b, a, file: file, line: line)
            XCTAssertEqual(b, b.rounded(), "entries land on whole seconds", file: file, line: line)
            let shown = FleetAge.text(startedAt: since, now: a)
            var t = (a + 1e-9).rounded(.up)
            if t == a { t += 1 }
            while t < b {
                XCTAssertEqual(FleetAge.text(startedAt: since, now: t), shown,
                               "missed a change at \(t)", file: file, line: line)
                t += 1
            }
        }
    }

    func testAgeClockNeverMissesAChange() {
        assertNeverStale(since: 1_000_000.37, from: 1_000_000.5, seconds: 2 * 3600 + 300)
        assertNeverStale(since: 2_000_000, from: 2_000_000, seconds: 3700)
        assertNeverStale(since: 3_000_000.9, from: 3_000_000.1 + 3500, seconds: 600)
    }

    func testAgeClockTicksEverySecondUnderAMinuteAndRarelyAfter() {
        let since = 5_000_000.25
        let iter = DashboardAgeClock(since: since)
            .entries(from: Date(timeIntervalSince1970: since), mode: .normal)
        var ticks: [Double] = []
        while let next = iter.next()?.timeIntervalSince1970, next <= since + 3600 {
            ticks.append(next)
        }
        XCTAssertEqual(ticks.filter { $0 < since + 60 }.count, 61, "the first instant, then 60 whole seconds")
        // 59 minute edges in the rest of the hour, at most three ticks each.
        XCTAssertLessThanOrEqual(ticks.count, 61 + 59 * 3)
    }
}
