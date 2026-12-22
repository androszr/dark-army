import XCTest
@testable import BobPanel

final class ChiefQueueTests: XCTestCase {
    private func ask(_ id: String, lane: String = "blocking", group: String = "",
                     source: String = "delegate", bulk: Bool = false,
                     expires: Double = 0, at: Double = 0,
                     cardId: String = "") -> ChiefAsk {
        ChiefAsk(id: id, who: "Who \(id)", question: "Q \(id)?",
                 options: [.init(label: "Yes")], at: at, lane: lane,
                 source: source, group: group, groupLabel: group.uppercased(),
                 groupBulk: bulk, expiresAt: expires, cardId: cardId)
    }

    func testSectionsGroupByLaneThenGroupInWireOrder() {
        let asks = [
            ask("b1", group: "A", bulk: true), ask("b2", group: "A", bulk: true),
            ask("b3", group: "B"), ask("r1", lane: "risky", group: "R"),
            ask("n1", lane: "next", group: "chief", source: "chief"),
        ]
        let sections = ChiefQueueRules.sections(asks)
        XCTAssertEqual(sections.map(\.lane), ["blocking", "risky", "next"])
        XCTAssertEqual(sections[0].groups.map(\.key), ["A", "B"])
        XCTAssertEqual(sections[0].groups[0].asks.map(\.id), ["b1", "b2"])
        XCTAssertTrue(sections[0].groups[0].bulk)
        XCTAssertFalse(sections[0].groups[1].bulk)      // one item is no group
        XCTAssertEqual(sections[0].groups[0].label, "A")
        XCTAssertEqual(sections[2].title, ChiefQueueRules.nextTitle)
    }

    func testAnItemWithNoGroupStandsAlone() {
        let sections = ChiefQueueRules.sections([ask("x"), ask("y")])
        XCTAssertEqual(sections[0].groups.map(\.key), ["x", "y"])
    }

    func testLaneTitles() {
        XCTAssertEqual(ChiefQueueRules.laneTitle("blocking"),
                       "BLOCKING \u{00B7} an agent is waiting")
        XCTAssertEqual(ChiefQueueRules.laneTitle("risky"),
                       "RISKY \u{00B7} spends, deletes or publishes")
        XCTAssertEqual(ChiefQueueRules.laneTitle("next"),
                       "NEXT \u{00B7} the Chief Agent's suggestions")
        XCTAssertEqual(ChiefQueueRules.recommendedIndex, 0)
    }

    func testExpiresLineReadsHoursAndMinutes() {
        let now = Date(timeIntervalSince1970: 1_000_000)
        XCTAssertEqual(ChiefQueueRules.expiresLine(
            ask("n", expires: 1_000_000 + 3 * 3600), now: now), "expires in 3 h")
        XCTAssertEqual(ChiefQueueRules.expiresLine(
            ask("n", expires: 1_000_000 + 12 * 60), now: now), "expires in 12 min")
        XCTAssertEqual(ChiefQueueRules.expiresLine(ask("n"), now: now), "")
        XCTAssertEqual(ChiefQueueRules.expiresLine(
            ask("n", expires: 1_000_000 - 5), now: now), "expires soon")
        XCTAssertEqual(ChiefQueueRules.metaLine(
            ask("n", lane: "next", expires: 1_000_000 + 3 * 3600), now: now),
                       "Who n \u{00B7} expires in 3 h")
        XCTAssertEqual(ChiefQueueRules.metaLine(
            ask("b", at: 1_000_000 - 12 * 60), now: now), "Who b \u{00B7} 12 min")
    }

    func testTheTileBadgeSumsSessionsAndTheQueue() {
        XCTAssertEqual(ChiefQueueRules.tileBadge(sessionsWaiting: 2, queued: 3), 5)
        XCTAssertEqual(ChiefQueueRules.tileBadge(sessionsWaiting: 0, queued: 0), 0)
    }

    func testTheQueueIsUrgentOnlyForBlockingOrRisky() {
        XCTAssertTrue(ChiefQueueRules.queueIsUrgent([ask("a")]))
        XCTAssertTrue(ChiefQueueRules.queueIsUrgent([ask("a", lane: "risky")]))
        XCTAssertFalse(ChiefQueueRules.queueIsUrgent([ask("a", lane: "next")]))
        XCTAssertFalse(ChiefQueueRules.queueIsUrgent([]))
    }

    func testNeedsRowsDropsOnlyQueuedCardDecisions() {
        func item(_ wire: InboxWireKind, _ card: String) -> InboxItem {
            InboxItem(wire: wire, project: "p", title: "t", detail: "",
                      target: .card(card), cardId: card)
        }
        let rows = [item(.decision, "c1"), item(.decision, "c2"),
                    item(.waiting, "c1")]
        let asks = [ask("q1", source: "card", cardId: "c1"),
                    ask("q2", source: "delegate", cardId: "c2")]
        let kept = ChiefQueueRules.needsRows(rows, asks: asks)
        XCTAssertEqual(kept.map(\.cardId), ["c2", "c1"])
        XCTAssertEqual(kept.map(\.wire), [.decision, .waiting])
        XCTAssertEqual(ChiefQueueRules.needsRows(rows, asks: []).count, 3)
    }

    // MARK: snooze and several-part items (21 Dec 2026)

    private func asleep(_ id: String, until: Double = 5_000_000,
                        lane: String = "blocking") -> ChiefAsk {
        var a = ask(id, lane: lane)
        a.snoozedUntil = until
        return a
    }

    private func parts(_ counts: [Int]) -> [ChiefAskPart] {
        counts.enumerated().map { i, n in
            ChiefAskPart(question: "Q\(i)?", header: "H\(i)",
                         options: (0..<n).map { .init(label: "o\($0)") })
        }
    }

    func testSnoozedItemsSitInALastSectionInWireOrder() {
        let asks = [ask("a"), ask("n", lane: "next"), asleep("s1"),
                    asleep("s2", lane: "risky")]
        let sections = ChiefQueueRules.sections(asks)
        XCTAssertEqual(sections.map(\.lane), ["blocking", "next", "snoozed"])
        XCTAssertEqual(sections[2].groups.flatMap(\.asks).map(\.id), ["s1", "s2"])
        XCTAssertEqual(sections[2].title, ChiefQueueRules.snoozedTitle)
        XCTAssertEqual(sections[0].groups.flatMap(\.asks).map(\.id), ["a"])
        XCTAssertEqual(ChiefQueueRules.sections([asleep("only")]).map(\.lane), ["snoozed"])
    }

    func testAwakeAndSnoozedCounts() {
        let asks = [ask("a"), ask("b"), asleep("s")]
        XCTAssertEqual(ChiefQueueRules.awakeCount(asks), 2)
        XCTAssertEqual(ChiefQueueRules.snoozedCount(asks), 1)
        XCTAssertEqual(ChiefAsks.count(asks), 2)
        XCTAssertEqual(ChiefQueueRules.snoozedNote(asks), "1 snoozed")
        XCTAssertEqual(ChiefQueueRules.snoozedNote([ask("a")]), "")
        XCTAssertFalse(ChiefQueueRules.queueIsUrgent([asleep("s")]))
        XCTAssertTrue(ChiefQueueRules.queueIsUrgent([asleep("s"), ask("a")]))
    }

    /// The same table as the phone's `DecodeToleranceTests`.
    func testCountWordsTable() {
        let table: [(Int, Int, String)] = [
            (2, 0, "2 queued"), (2, 1, "2 queued \u{00B7} 1 snoozed"),
            (0, 1, "1 snoozed"), (0, 0, ""), (1, 3, "1 queued \u{00B7} 3 snoozed"),
        ]
        for (awake, snoozed, words) in table {
            XCTAssertEqual(ChiefQueueRules.countWords(awake: awake, snoozed: snoozed), words)
        }
    }

    func testCanSnoozeIsFalseForANextAndForASnoozedItem() {
        XCTAssertTrue(ChiefQueueRules.canSnooze(ask("a")))
        XCTAssertTrue(ChiefQueueRules.canSnooze(ask("a", lane: "risky")))
        XCTAssertFalse(ChiefQueueRules.canSnooze(ask("n", lane: "next")))
        XCTAssertFalse(ChiefQueueRules.canSnooze(asleep("s")))
    }

    /// The same table as the phone's `DecodeToleranceTests`.
    func testCanSendIsFalseUntilEveryPartHasAnAnswer() {
        typealias P = ChiefQueueRules.PartPick
        let three = parts([2, 2, 3])
        let table: [([P], Bool)] = [
            ([P(option: 1), P(option: 2), P(option: 3)], true),
            ([P(option: 1), P(), P(option: 3)], false),
            ([P(option: 1), P(text: "mine"), P(option: 3)], true),
            ([P(option: 1), P(text: "   "), P(option: 3)], false),
            ([P(option: 3), P(option: 1), P(option: 1)], false),    // out of range
            ([P(option: 1), P(option: 1)], false),                   // a part short
            ([], false),
        ]
        for (picks, expected) in table {
            XCTAssertEqual(ChiefQueueRules.canSend(parts: three, picks: picks), expected,
                           "\(picks)")
        }
        XCTAssertFalse(ChiefQueueRules.canSend(parts: [], picks: []))
    }

    func testTheBackAtLineOnlyFormatsTheDaemonsTime() {
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = TimeZone(identifier: "Europe/Warsaw")!
        let now = cal.date(from: DateComponents(year: 2026, month: 12, day: 21, hour: 14))!
        let tomorrow = cal.date(from: DateComponents(year: 2026, month: 12, day: 22, hour: 9))!
        let later = cal.date(from: DateComponents(year: 2026, month: 12, day: 21, hour: 15))!
        XCTAssertEqual(ChiefQueueRules.backAtLine(
            asleep("a", until: tomorrow.timeIntervalSince1970), now: now, calendar: cal),
            "back tomorrow at 09:00")
        XCTAssertEqual(ChiefQueueRules.backAtLine(
            asleep("a", until: later.timeIntervalSince1970), now: now, calendar: cal),
            "back at 15:00")
        XCTAssertEqual(ChiefQueueRules.backAtLine(ask("a"), now: now, calendar: cal), "")
    }

    func testTheBadgeTakesTheAwakeCount() {
        let asks = [ask("a"), asleep("s")]
        XCTAssertEqual(ChiefQueueRules.tileBadge(
            sessionsWaiting: 1, queued: ChiefQueueRules.awakeCount(asks)), 2)
    }
}
