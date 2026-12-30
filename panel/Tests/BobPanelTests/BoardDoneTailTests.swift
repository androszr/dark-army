import XCTest
@testable import BobPanel

final class BoardDoneTailTests: XCTestCase {
    func testOnlyACardNobodyHasToLookAtIsFinishedWith() {
        for kind in CardStateKind.allCases {
            let expected = [.merged, .live, .done].contains(kind)
            XCTAssertEqual(BoardDoneTail.finishedWith(kind, waits: false, unread: false),
                           expected, "\(kind)")
            XCTAssertFalse(BoardDoneTail.finishedWith(kind, waits: true, unread: false))
        }
        XCTAssertFalse(BoardDoneTail.finishedWith(.done, waits: false, unread: true))
        XCTAssertTrue(BoardDoneTail.finishedWith(.merged, waits: false, unread: true))
    }

    func testTodayIsTheMacsOwnDayAndNoTimeIsOlder() {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "Europe/Warsaw")!
        let now = Date(timeIntervalSince1970: 1_798_300_000)
        let midnight = calendar.startOfDay(for: now).timeIntervalSince1970
        let cards: [BoardDoneTail.Card] = [
            .init(id: "none", finishedAt: nil), .init(id: "top", finishedAt: midnight + 9),
            .init(id: "before", finishedAt: midnight - 1), .init(id: "first", finishedAt: midnight),
            .init(id: "last", finishedAt: midnight + 60),
        ]
        let tail = BoardDoneTail.split(cards, finished: ["none", "before", "first", "last"],
                                       now: now, calendar: calendar)
        XCTAssertEqual(tail, BoardDoneTail(top: ["top"], today: ["last", "first"],
                                           older: ["before", "none"]))
        XCTAssertEqual(tail.drawn(todayOpen: false, olderOpen: false), [])
        XCTAssertEqual(tail.drawn(todayOpen: true, olderOpen: true),
                       ["last", "first", "before", "none"])
        // Under another order each list keeps the order it is given in.
        let kept = BoardDoneTail.split(cards, finished: ["none", "before", "first", "last"],
                                       now: now, calendar: calendar, keepsOrder: true)
        XCTAssertEqual(kept, BoardDoneTail(top: ["top"], today: ["first", "last"],
                                           older: ["none", "before"]))
        XCTAssertEqual(BoardDoneTail.split([], finished: [], now: now), BoardDoneTail())
    }
}
