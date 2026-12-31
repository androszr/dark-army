import XCTest
@testable import BobPanel

/// The Queue column's rule (`BoardQueueLine`): bottom is next, down is sooner.
final class BoardQueueLineTests: XCTestCase {
    private typealias Member = BoardQueueLine.Member

    private func line(_ count: Int) -> [Member] {
        (0..<count).map { Member(id: "c\($0 + 1)", place: $0 + 1, ready: true, scout: false) }
    }

    /// s1 scout, c2 and c3 code, c4 code, w5 waiting.
    private var mixed: [Member] {
        [Member(id: "s1", place: 1, ready: true, scout: true),
         Member(id: "c2", place: 2, ready: true, scout: false),
         Member(id: "c3", place: 3, ready: true, scout: false),
         Member(id: "c4", place: 4, ready: true, scout: false),
         Member(id: "w5", place: 5, ready: false, scout: false)]
    }

    func testDrawnPutsPlaceOneLastAndHoldsTheLaterOnesBack() {
        XCTAssertEqual(BoardQueueLine.drawn([], shown: false).ids, [])
        XCTAssertEqual(BoardQueueLine.drawn(line(3), shown: false).ids, ["c3", "c2", "c1"])
        XCTAssertEqual(BoardQueueLine.drawn(line(6), shown: false).held, 0)
        let seven = BoardQueueLine.drawn(line(7), shown: false)
        XCTAssertEqual(seven.ids, ["c6", "c5", "c4", "c3", "c2", "c1"])
        XCTAssertEqual(seven.held, 1)
        let twenty = BoardQueueLine.drawn(line(20), shown: false)
        XCTAssertEqual(twenty.ids.last, "c1")
        XCTAssertEqual(twenty.held, 14)
        XCTAssertEqual(BoardQueueLine.drawn(line(20), shown: true).ids.count, 20)
        XCTAssertEqual(BoardQueueLine.drawn(line(20), shown: true).held, 0)
    }

    func testSoonerNextAndLater() {
        let l = line(4)
        XCTAssertEqual(BoardQueueLine.sooner("c3", in: l), "c2")
        XCTAssertEqual(BoardQueueLine.next("c3", in: l), "c1")
        XCTAssertEqual(BoardQueueLine.later("c1", in: l), "c3")
        XCTAssertEqual(BoardQueueLine.later("c3", in: l), "")
        XCTAssertNil(BoardQueueLine.sooner("c1", in: l))
        XCTAssertNil(BoardQueueLine.next("c1", in: l))
        XCTAssertNil(BoardQueueLine.later("c4", in: l))
        XCTAssertNil(BoardQueueLine.sooner("gone", in: l))
    }

    func testTwoCards() {
        let l = line(2)
        XCTAssertEqual(BoardQueueLine.sooner("c2", in: l), "c1")
        XCTAssertEqual(BoardQueueLine.later("c1", in: l), "")
    }

    func testADropTakesTheTargetsNumber() {
        let l = line(4)
        XCTAssertEqual(BoardQueueLine.onto("c4", target: "c2", in: l), "c2")
        XCTAssertEqual(BoardQueueLine.onto("c1", target: "c3", in: l), "c4")
        XCTAssertEqual(BoardQueueLine.onto("c1", target: "c4", in: l), "")
        XCTAssertNil(BoardQueueLine.onto("c2", target: "c2", in: l))
    }

    func testScoutsTradeOnlyWithScoutsAndAWaitingCardNeverMoves() {
        XCTAssertNil(BoardQueueLine.sooner("c2", in: mixed))
        XCTAssertNil(BoardQueueLine.later("s1", in: mixed))
        XCTAssertNil(BoardQueueLine.onto("c3", target: "s1", in: mixed))
        XCTAssertNil(BoardQueueLine.sooner("w5", in: mixed))
        XCTAssertNil(BoardQueueLine.later("w5", in: mixed))
        XCTAssertNil(BoardQueueLine.next("w5", in: mixed))
        XCTAssertNil(BoardQueueLine.onto("c2", target: "w5", in: mixed))
        XCTAssertEqual(BoardQueueLine.later("c3", in: mixed), "")
        XCTAssertNil(BoardQueueLine.later("c4", in: mixed))
    }

    func testTheWords() {
        XCTAssertEqual(BoardQueueLine.placeWord(1, ready: true), "Next")
        XCTAssertEqual(BoardQueueLine.placeWord(1, ready: false), "1")
        XCTAssertEqual(BoardQueueLine.placeWord(3, ready: true), "3")
        XCTAssertEqual(BoardQueueLine.headline(queued: 8, limit: 20, taken: 4, places: 4),
                       "8 of 20 queued · 4 of 4 places taken")
        XCTAssertEqual(BoardQueueLine.headline(queued: 1, limit: 20, taken: 0, places: 1),
                       "1 of 20 queued · 0 of 1 place taken")
        XCTAssertEqual(BoardQueueLine.headline(queued: 3, limit: 20, taken: 4, places: 4,
                                               waiting: 5),
                       "3 of 20 queued · 5 waiting · 4 of 4 places taken")
        XCTAssertEqual(BoardQueueLine.waitingWords(0), "")
        XCTAssertEqual(BoardQueueLine.moreLine(14), "Show 14 more, later in line")
        XCTAssertEqual(BoardQueueLine.spoken(place: 1, ready: true, title: "T", wait: ""),
                       "Next, T")
        XCTAssertEqual(BoardQueueLine.spoken(place: 3, ready: false, title: "T",
                                             wait: "Waits for \"A\""),
                       "Place 3, T, waits for \"A\"")
    }
}
