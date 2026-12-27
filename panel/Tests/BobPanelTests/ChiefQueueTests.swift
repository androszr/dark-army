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
        XCTAssertEqual(["blocking", "risky", "next", "snoozed"].map(ChiefQueueRules.laneTitle), [
            "Blocking \u{00B7} an agent is waiting", "Risky \u{00B7} spends, deletes or publishes",
            "Next \u{00B7} his suggestions", "Snoozed"])
        XCTAssertEqual(ChiefQueueRules.recommendedIndex, 0)
    }

    func testExpiresLineReadsHoursAndMinutes() {
        let now = Date(timeIntervalSince1970: 1_000_000)
        XCTAssertEqual(ChiefQueueRules.expiresLine(
            ask("n", expires: 1_000_000 + 3 * 3600), now: now), "lapses in 3 h")
        XCTAssertEqual(ChiefQueueRules.expiresLine(
            ask("n", expires: 1_000_000 + 12 * 60), now: now), "lapses in 12 min")
        XCTAssertEqual(ChiefQueueRules.expiresLine(ask("n"), now: now), "")
        XCTAssertEqual(ChiefQueueRules.expiresLine(
            ask("n", expires: 1_000_000 - 5), now: now), "lapses soon")
        XCTAssertEqual(ChiefQueueRules.card(
            ask("n", lane: "next", expires: 1_000_000 + 3 * 3600), now: now).place, "lapses in 3 h")
        let waiting = ChiefQueueRules.card(ask("b", at: 1_000_000 - 12 * 60), now: now)
        XCTAssertEqual(waiting.since, 1_000_000 - 12 * 60)
        XCTAssertEqual(waiting.place, "")
        XCTAssertEqual(ChiefQueueRules.card(ask("b", group: "a", expires: 1_000_000 + 20 * 60),
                                            now: now).place, "A \u{00B7} lapses in 20 min")
    }

    func testTheFoldedLine() {
        let next = ask("n", lane: "next")
        XCTAssertFalse(ChiefQueueRules.folds([], behindHis: true))
        XCTAssertTrue(ChiefQueueRules.folds([next], behindHis: false))
        XCTAssertFalse(ChiefQueueRules.folds([next, ask("a")], behindHis: false))
        XCTAssertFalse(ChiefQueueRules.folds([next, ask("a", lane: "risky")], behindHis: false))
        XCTAssertEqual(ChiefQueueRules.foldedWords([next], behindHis: false),
                       "1 question queued \u{00B7} not urgent")
        XCTAssertEqual(ChiefQueueRules.foldedWords([next, ask("m", lane: "next"), asleep("s")],
                                                   behindHis: false),
                       "2 questions queued \u{00B7} not urgent \u{00B7} 1 snoozed")
        XCTAssertEqual(ChiefQueueRules.foldedWords([asleep("s")], behindHis: true), "1 snoozed")
    }

    func testOnePressForSeveralStandsOnlyBesideAllOfThem() {
        let risky = [ask("r1", lane: "risky", group: "R", bulk: true),
                     ask("r2", lane: "risky", group: "R", bulk: true)]
        XCTAssertFalse(ChiefQueueRules.sections(risky)[0].groups[0].bulk)
        // The daemon answers a group in every lane it stands in.
        let split = [ask("b1", group: "A", bulk: true), ask("b2", group: "A", bulk: true),
                     ask("n1", lane: "next", group: "A", bulk: true),
                     ask("n2", lane: "next", group: "A", bulk: true)]
        XCTAssertEqual(ChiefQueueRules.sections(split).flatMap(\.groups).map(\.bulk), [false, false])
        XCTAssertEqual([2, 3].map(ChiefQueueRules.groupPress), ["Do both", "Do all 3"])
    }

    func testAnItemsMenuHoldsWhatItsCardDoesNotShow() {
        var linked = ask("l", cardId: "c1")
        XCTAssertEqual(ChiefQueueRules.menu(linked, cardIds: []).map(\.title),
                       ["Answer in his chat", "Copy the question", "Dismiss"])
        XCTAssertEqual(ChiefQueueRules.menu(linked, cardIds: ["c1"]).map(\.title),
                       ["Answer in his chat", "Copy the question", "Open the card", "Dismiss"])
        linked.link = "https://example.com/a"
        XCTAssertEqual(ChiefQueueRules.menu(linked, cardIds: ["c1"])[2].title,
                       "Open \u{00B7} example.com")
        XCTAssertEqual(ChiefQueueRules.copied(linked), "Q l?\n1. Yes")
    }

    func testAnItemWithNoChoicesIsAnsweredInWords() {
        let bare = ChiefAsk(id: "w", who: "Vex", question: "What name?")
        XCTAssertFalse(AskModel.ask(queue: bare).answerableHere)
        XCTAssertTrue(ChiefQueueRules.card(bare, now: Date()).answerableHere)
    }

    /// Nothing re-sorts under the pointer: an item keeps its place, a new one
    /// joins its lane's end and an answered one leaves at once.
    func testTheListKeepsItsOrderWhileHeld() {
        let before = [ask("a"), ask("b")]
        var held = OrderHold<String>()
        held.update(ChiefQueueRules.order(before))
        for reason in OrderHold<String>.Reason.allCases {
            held.hold(reason, true)
            let after = [ask("c"), ask("b"), ask("r", lane: "risky")]
            held.update(ChiefQueueRules.order(after))
            XCTAssertEqual(ChiefQueueRules.sections(after, order: held.drawn)
                .map { $0.groups.flatMap(\.asks).map(\.id) }, [["b", "c"], ["r"]])
            held.hold(reason, false)
            XCTAssertEqual(held.drawn, ChiefQueueRules.order(after))
            held.update(ChiefQueueRules.order(before))
        }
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
        XCTAssertTrue(ChiefQueueRules.heading(sections[2], now: Date()).hasPrefix("Snoozed \u{00B7} back "))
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
