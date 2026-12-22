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
}
