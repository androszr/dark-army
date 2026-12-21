import SwiftUI
import XCTest
@testable import BobPanel

/// The fleet map's rules, each a table. What the map draws is the daemon's
/// word (stations, calls, ends) and the table's own figures (bucket, CTX).
final class FleetMapRulesTests: XCTestCase {
    private func call(_ seq: Int, _ station: String, _ end: FleetCallEnd,
                      tool: String = "Read") -> FleetCall {
        FleetCall(seq: seq, station: station, tool: tool, end: end)
    }

    private func agent(_ id: String, origin: String = "") throws -> Agent {
        var a = try JSONDecoder().decode(
            Agent.self, from: Data(#"{"session_id":"\#(id)"}"#.utf8))
        a.originCard = origin
        return a
    }

    private func metrics(_ json: String) throws -> Metrics {
        try JSONDecoder().decode(Metrics.self, from: Data(json.utf8))
    }

    func testStationCountSumsAcrossAgents() {
        let calls = ["a": [call(1, "files", .running)],
                     "b": [call(2, "files", .running)]]
        XCTAssertEqual(FleetMap.stationCounts(calls: calls, in: ["a", "b"])["files"], 2)
    }

    func testOnlyRunningCallsCountAndOnlyTheTabsSessions() {
        let calls = ["a": [call(1, "files", .done), call(2, "shell", .running)],
                     "z": [call(3, "shell", .running)]]
        let counts = FleetMap.stationCounts(calls: calls, in: ["a"])
        XCTAssertEqual(counts["shell"], 1)
        XCTAssertNil(counts["files"])
    }

    func testWaitingAgentParksOnYouWithNoPulse() {
        XCTAssertTrue(FleetMap.waitingLine(category: .waiting))
        for other in [Category.running, .sleeping, .finished, .abandoned] {
            XCTAssertFalse(FleetMap.waitingLine(category: other))
        }
        let calls = [call(1, "you", .running)]
        XCTAssertTrue(FleetMap.pulsingCalls(category: .waiting, calls: calls).isEmpty)
        XCTAssertEqual(FleetMap.pulsingCalls(category: .running, calls: calls), calls)
    }

    func testCtxRingUsesTheRowsThresholds() throws {
        XCTAssertEqual(ProcessRow.ctxColor(try metrics(#"{"ctx_used_pct":74}"#)), Theme.dim)
        XCTAssertEqual(ProcessRow.ctxColor(try metrics(#"{"ctx_used_pct":75}"#)), Theme.attention)
        XCTAssertEqual(ProcessRow.ctxColor(try metrics(#"{"ctx_used_pct":84}"#)), Theme.attention)
        XCTAssertEqual(ProcessRow.ctxColor(try metrics(#"{"ctx_used_pct":85}"#)), Theme.danger)
        XCTAssertEqual(ProcessRow.ctxColor(
            try metrics(#"{"ctx_used_pct":10,"exceeds_200k":true}"#)), Theme.danger)
        XCTAssertEqual(ProcessRow.ctxColor(try metrics("{}")), Theme.faint)
    }

    func testColourSlotIsTheIndexInTheTabsOrderAndWraps() {
        let ids = (0..<10).map { "s\($0)" }
        XCTAssertEqual(FleetMap.colorIndex(sessionId: "s0", in: ids), 0)
        XCTAssertEqual(FleetMap.colorIndex(sessionId: "s3", in: ids), 3)
        XCTAssertEqual(FleetMap.colorIndex(sessionId: "s9", in: ids), 1)
        XCTAssertEqual(FleetMap.colorIndex(sessionId: "nobody", in: ids), 0)
    }

    func testFeedFoldsRepeatedFinishedCallsAtOneStation() {
        let calls = [call(1, "files", .done), call(2, "files", .done),
                     call(3, "files", .done), call(4, "shell", .done, tool: "Bash")]
        let rows = FleetMap.feedRows(sessions: ["a": calls], names: ["a": "Cipher"], in: ["a"])
        XCTAssertEqual(rows.map(\.station), ["shell", "files"])
        XCTAssertEqual(rows.map(\.extra), [0, 2])
        XCTAssertEqual(rows[1].name, "Cipher")
    }

    func testAnotherAgentsCallDoesNotBreakAFold() {
        let rows = FleetMap.feedRows(
            sessions: ["a": [call(1, "files", .done), call(3, "files", .done)],
                       "b": [call(2, "shell", .done, tool: "Bash")]],
            names: [:], in: ["a", "b"])
        XCTAssertEqual(rows.filter { $0.sessionId == "a" }.first?.extra, 1)
        XCTAssertEqual(rows.count, 2)
    }

    func testFeedMarksRunningDoneAndFailedWithThreeSymbols() {
        let rows = FleetMap.feedRows(
            sessions: ["a": [call(1, "files", .done), call(2, "shell", .failed),
                             call(3, "web", .running)]], names: [:], in: ["a"])
        XCTAssertEqual(rows.map(\.symbol), ["●", "✕", "·"])
        XCTAssertEqual(Set(rows.map(\.symbol)).count, 3)
    }

    func testFeedKeepsTheCurrentActionAndSixteenFinishedRows() {
        var calls = (1...40).map { call($0, $0 % 2 == 0 ? "files" : "shell", .done) }
        calls.append(call(41, "web", .running))
        let rows = FleetMap.feedRows(sessions: ["a": calls], names: [:], in: ["a"])
        XCTAssertEqual(rows.count, 17)
        XCTAssertEqual(rows.first?.end, .running)
    }

    func testPulseProgressIsAPureFunctionOfTheStamp() {
        XCTAssertEqual(FleetMap.pulseProgress(seenAt: 100, now: 100), 0)
        XCTAssertEqual(FleetMap.pulseProgress(seenAt: 100, now: 100.3), 0.5, accuracy: 1e-9)
        XCTAssertEqual(FleetMap.pulseProgress(seenAt: 100, now: 200), 1)
        XCTAssertEqual(FleetMap.pulseProgress(seenAt: 100, now: 50), 0)
        // Seen before the pane was watching: already landed.
        XCTAssertEqual(FleetMap.pulseProgress(seenAt: 0, now: 100), 1)
    }

    func testThicknessIsLogScaledAndClamped() {
        XCTAssertEqual(FleetMap.thickness(count: 0), 1)
        XCTAssertLessThan(FleetMap.thickness(count: 1), FleetMap.thickness(count: 10))
        XCTAssertLessThan(FleetMap.thickness(count: 10), FleetMap.thickness(count: 1000))
        XCTAssertEqual(FleetMap.thickness(count: 10_000_000), 4)
    }

    func testTurnEndedRingFiresOnlyWhenRunningStops() {
        XCTAssertTrue(FleetMap.turnEndedRing(previous: .running, current: .sleeping))
        XCTAssertTrue(FleetMap.turnEndedRing(previous: .running, current: .waiting))
        XCTAssertFalse(FleetMap.turnEndedRing(previous: .running, current: .running))
        XCTAssertFalse(FleetMap.turnEndedRing(previous: nil, current: .sleeping))
        XCTAssertFalse(FleetMap.turnEndedRing(previous: .sleeping, current: .running))
    }

    func testTheFeedIsScopedToTheSelectedTabsSessions() {
        // Project A's tab holds "a"; project B's "b" and a gone session "z"
        // have calls in the section but must not appear on A's feed.
        let sessions = ["a": [call(1, "files", .done)],
                        "b": [call(2, "shell", .running, tool: "Bash")],
                        "z": [call(3, "web", .done)]]
        let rows = FleetMap.feedRows(sessions: sessions, names: ["a": "Cipher"],
                                     in: ["a"])
        XCTAssertEqual(rows.map(\.sessionId), ["a"])
        let other = FleetMap.feedRows(sessions: sessions, names: ["b": "Vex"],
                                      in: ["b"])
        XCTAssertEqual(other.map(\.name), ["Vex"])
    }

    func testAFailureOutlivesTheCallWindow() {
        // Eight newer calls pushed the failed entry out of `calls`, but the
        // daemon still states it per station until the next prompt.
        let gone = FleetSessionActivity(calls: (10...17).map { call($0, "files", .done) },
                                        stationCounts: [:], errors: 1,
                                        errorsByStation: ["shell": 1])
        XCTAssertEqual(FleetMap.failedCounts(sessions: ["a": gone], in: ["a"]),
                       ["shell": 1])
        let cleared = FleetSessionActivity(calls: gone.calls, stationCounts: [:],
                                           errors: 0, errorsByStation: [:])
        XCTAssertTrue(FleetMap.failedCounts(sessions: ["a": cleared], in: ["a"]).isEmpty)
    }

    func testFailedCountsStandUntilTheErrorsClear() {
        let sessions = ["a": FleetSessionActivity(calls: [call(1, "shell", .failed)],
                                                  stationCounts: [:], errors: 1,
                                                  errorsByStation: ["shell": 1]),
                        "b": FleetSessionActivity(calls: [call(2, "web", .failed)],
                                                  stationCounts: [:], errors: 0,
                                                  errorsByStation: ["web": 1])]
        XCTAssertEqual(FleetMap.failedCounts(sessions: sessions, in: ["a", "b"]),
                       ["shell": 1])
    }

    // MARK: - The org chart

    private func mission(chief: String = "", support: String = "",
                         main: String = "", extra: [String] = []) -> MissionSection {
        var m = MissionSection(available: true, alive: true, sessionId: main)
        var tabs: [MissionTab] = []
        if !chief.isEmpty { tabs.append(MissionTab(id: "t-chief", sessionId: chief, alive: true, chief: true)) }
        if !support.isEmpty { tabs.append(MissionTab(id: "t-support", sessionId: support, alive: true, support: true)) }
        for (i, sid) in extra.enumerated() { tabs.append(MissionTab(id: "t\(i)", sessionId: sid, alive: true)) }
        m.tabs = tabs
        return m
    }

    func testRoleAgreesWithTheRailsSplit() throws {
        let m = mission(chief: "c", support: "s", main: "m", extra: ["x"])
        var stamped = try agent("o")
        stamped.originBy = "mission"
        var rows = [try agent("c"), try agent("s"), try agent("m"), try agent("x"),
                    stamped, try agent("p1"), try agent("p2")]
        rows[5].project = "alpha"
        rows[6].project = "beta"
        let roles = rows.map {
            FleetMap.role(sessionId: $0.sessionId, originBy: $0.originBy, mission: m)
        }
        XCTAssertEqual(roles, [.chief, .support, .lead, .lead, .lead, .agent, .agent])
        let split = ProjectRailRules.split(rows, mission: m)
        XCTAssertEqual(roles.filter { $0 == .chief }.count, split.chief)
        XCTAssertEqual(roles.filter { $0 == .support }.count, split.support)
        XCTAssertEqual(roles.filter { $0 == .lead }.count, split.mission)
        XCTAssertEqual(roles.filter { $0 == .agent }.count, split.projects.count)
    }

    /// One Lead per tab: a `/clear`ed predecessor still stamped `mission`
    /// draws nothing, and a session listed twice draws once.
    func testOneLeadPerTabAfterAClearAndNoSessionTwice() throws {
        let m = mission(chief: "c", main: "m", extra: ["x"])
        var old = try agent("m-before-clear")
        old.originBy = "mission"
        var oldChief = try agent("c-before-clear")
        oldChief.originBy = "mission"
        var main = try agent("m")
        main.originBy = "mission"
        var tab = try agent("x")
        tab.originBy = "mission"
        let card = try agent("p1")
        let rows = [card, main, old, tab, main, try agent("c"), oldChief]
        let drawn = FleetMap.mapRows(rows, sessionId: { $0.sessionId },
                                     originBy: { $0.originBy }, mission: m)
        XCTAssertEqual(drawn.map(\.sessionId), ["p1", "m", "x", "c"])
        let leads = drawn.filter {
            FleetMap.role(sessionId: $0.sessionId, originBy: $0.originBy, mission: m) == .lead
        }
        XCTAssertEqual(leads.map(\.sessionId), ["m", "x"])
        // An older Mac with no mission section draws every row, once.
        let none = FleetMap.mapRows(rows, sessionId: { $0.sessionId },
                                    originBy: { $0.originBy }, mission: MissionSection())
        XCTAssertEqual(none.map(\.sessionId),
                       ["p1", "m", "m-before-clear", "x", "c", "c-before-clear"])
    }

    func testGroupsByCardThenOriginWithNoCardLast() throws {
        var board = Board()
        board.available = true
        var card = BoardCard()
        card.id = "c1"
        card.title = "Fix login"
        card.column = "in_progress"
        card.sessionId = "a"
        board.cards = [card]
        let rows = [try agent("z"), try agent("a"), try agent("b", origin: "c1"),
                    try agent("c", origin: "other")]
        let groups = FleetMap.groups(rows: rows, board: board)
        XCTAssertEqual(groups.map(\.key), ["c1", "other", ""])
        XCTAssertEqual(groups[0].sessionIds, ["a", "b"])
        XCTAssertEqual(groups[0].title, "Fix login")
        XCTAssertEqual(groups[0].column, "in_progress")
        XCTAssertEqual(groups[1].sessionIds, ["c"])
        XCTAssertEqual(groups[1].title, "card other")
        XCTAssertEqual(groups[2].title, "no card")
        XCTAssertEqual(groups[2].sessionIds, ["z"])
    }

    func testTiersStackTopToBottom() {
        let l = FleetMap.layout(width: 336, leads: 2, groupSizes: [3, 2], stations: 6)
        XCTAssertLessThan(l.you.y, l.chief.y)
        for lead in l.leads { XCTAssertLessThan(l.chief.y, lead.y) }
        XCTAssertEqual(l.lanes.count, 4)
        for lane in l.lanes {
            for lead in l.leads { XCTAssertLessThan(lead.y, lane.minY) }
            for g in l.groups { XCTAssertLessThan(lane.maxY, g.rect.minY) }
        }
        for g in l.groups {
            for s in l.stations { XCTAssertLessThan(g.rect.maxY, s.y) }
        }
        XCTAssertEqual(l.stations.count, 6)
        XCTAssertLessThanOrEqual(l.stations.map(\.y).max() ?? 0, l.height)
    }

    func testTheChiefsNameClearsTheBusAndTheLeadRow() {
        let l = FleetMap.layout(width: 336, leads: 4, groupSizes: [], stations: 6)
        let chiefNameBottom = l.chief.y + FleetMap.chiefFace / 2 + 2 + FleetMap.labelBlock
        XCTAssertLessThan(l.you.y + FleetMap.youFace / 2, l.chief.y - FleetMap.chiefFace / 2)
        XCTAssertLessThan(chiefNameBottom, l.leadBus)
        for lead in l.leads {
            XCTAssertLessThan(l.leadBus, lead.y - l.leadPortrait / 2)
        }
        // No card agent running: the strip and the stations sit close.
        XCTAssertTrue(l.groups.isEmpty)
        XCTAssertLessThan((l.stations.first?.y ?? 0) - (l.lanes.last?.maxY ?? 0), 70)
    }

    func testAnMCPToolReadsWithoutItsServerPrefix() {
        XCTAssertEqual(FleetMap.shortTool("mcp__dark-army__dark_army_delegate"),
                       "dark_army_delegate")
        XCTAssertEqual(FleetMap.shortTool("Bash"), "Bash")
        XCTAssertEqual(FleetMap.shortTool("mcp__odd"), "mcp__odd")
    }

    func testTwentyAgentsWrapWithoutOverlap() {
        for width in [336.0, 616.0] {
            let l = FleetMap.layout(width: width, leads: 3,
                                    groupSizes: [5, 5, 4, 3, 2, 1], stations: 6)
            XCTAssertEqual(l.portrait, 26)
            let centers = l.groups.flatMap(\.centers)
            XCTAssertEqual(centers.count, 20)
            for c in centers {
                XCTAssertTrue(c.x >= 0 && c.x <= width && c.y >= 0 && c.y <= l.height)
            }
            for i in 0..<centers.count {
                for j in (i + 1)..<centers.count {
                    let d = hypot(centers[i].x - centers[j].x, centers[i].y - centers[j].y)
                    XCTAssertGreaterThanOrEqual(d, l.portrait, "\(i) \(j) at \(width)")
                }
            }
            XCTAssertGreaterThan(Set(l.groups.map { $0.rect.minY }).count, 1)
        }
    }

    func testStationsRowDropsYouInDaemonOrder() {
        let all = ["you", "tools", "files", "shell", "skills", "web", "helpers"]
            .map { FleetStation(id: $0, label: $0) }
        XCTAssertEqual(FleetMap.rowStations(all).map(\.id),
                       ["tools", "files", "shell", "skills", "web", "helpers"])
    }

    func testAnchorSendsAskCallsUpAndUnknownToTools() {
        let row = ["tools", "files"].map { FleetStation(id: $0, label: $0) }
        XCTAssertEqual(FleetMap.anchor(forStation: "you", in: row), .you)
        XCTAssertEqual(FleetMap.anchor(forStation: "files", in: row), .station("files"))
        XCTAssertEqual(FleetMap.anchor(forStation: "mystery", in: row), .station("tools"))
    }

    func testCardMovesAreColumnChangesOnly() {
        XCTAssertTrue(FleetMap.cardMoves(previous: [:], current: ["a": "backlog"]).isEmpty)
        let moves = FleetMap.cardMoves(
            previous: ["b": "backlog", "a": "backlog", "gone": "done", "same": "prep"],
            current: ["b": "in_progress", "a": "in_progress", "new": "prep", "same": "prep"])
        XCTAssertEqual(moves, [FleetCardMove(cardId: "a", from: "backlog", to: "in_progress"),
                               FleetCardMove(cardId: "b", from: "backlog", to: "in_progress")])
    }

    func testColumnsScopeToTheProject() {
        var a = BoardCard(); a.id = "a"; a.project = "alpha"; a.column = "backlog"
        var b = BoardCard(); b.id = "b"; b.project = "beta"; b.column = "done"
        XCTAssertEqual(FleetMap.columns(cards: [a, b], project: "alpha"), ["a": "backlog"])
        XCTAssertEqual(FleetMap.columns(cards: [a, b], project: nil).count, 2)
    }

    func testLaneCountsSumToTheScopedCards() {
        let counts = FleetMap.laneCounts(["a": "backlog", "b": "backlog", "c": "done", "d": "weird"])
        XCTAssertEqual(counts, ["prep": 0, "backlog": 2, "in_progress": 0, "done": 1])
    }

    func testMoveLinesNewestFirstCappedAtFourWithColumnWords() {
        let titled = (1...6).map {
            (FleetCardMove(cardId: "c\($0)", from: "backlog", to: "in_progress"), "Card \($0)")
        }
        let lines = FleetMap.moveLines(titled)
        XCTAssertEqual(lines.count, 4)
        XCTAssertEqual(lines[0], "⇄ Card 6  Backlog → In progress")
        XCTAssertEqual(lines[3], "⇄ Card 3  Backlog → In progress")
        let long = FleetMap.moveLines([(FleetCardMove(cardId: "x", from: "prep", to: "done"),
                                        String(repeating: "w", count: 40))])
        XCTAssertEqual(long[0], "⇄ " + String(repeating: "w", count: 28) + "  Prep → Done")
    }

    func testHandoffLitOnlyWhileTheDelegateIsLive() {
        XCTAssertTrue(FleetMap.handoffLit(target: "mission", category: .running))
        XCTAssertTrue(FleetMap.handoffLit(target: "support", category: .waiting))
        for c in [Category.sleeping, .finished, .abandoned] {
            XCTAssertFalse(FleetMap.handoffLit(target: "mission", category: c))
        }
        XCTAssertFalse(FleetMap.handoffLit(target: nil, category: .running))
    }

    func testPortraitSizeShrinksAtThirteen() {
        XCTAssertEqual(FleetMap.portraitSize(count: 3), 48)
        XCTAssertEqual(FleetMap.portraitSize(count: 12), 32)
        XCTAssertEqual(FleetMap.portraitSize(count: 13), 26)
        XCTAssertEqual(FleetMap.portraitSize(count: 20), 26)
    }
}
