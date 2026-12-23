import XCTest
@testable import BobPhone

/// The top bar's one label: one state at a time, in one fixed order.
final class PillRuleTests: XCTestCase {
    private func state(silent: Bool = false, pictured: Bool = true, needs: Int = 0,
                       unsent: Int = 0, away: Bool = false) -> PillRule.State {
        PillRule.state(silent: silent, pictured: pictured, asOf: 100, needsYou: needs,
                       unsent: unsent, away: away)
    }

    func testEachStateAlone() {
        XCTAssertEqual(state(), .clear)
        XCTAssertEqual(state(silent: true), .notAnswering(asOf: 100))
        XCTAssertEqual(state(needs: 3), .needsYou(3))
        XCTAssertEqual(state(unsent: 2), .notSent(2))
        XCTAssertEqual(state(away: true), .away)
    }

    func testEveryPairKeepsTheOrder() {
        XCTAssertEqual(state(silent: true, needs: 3), .notAnswering(asOf: 100))
        XCTAssertEqual(state(silent: true, unsent: 2), .notAnswering(asOf: 100))
        XCTAssertEqual(state(silent: true, away: true), .notAnswering(asOf: 100))
        XCTAssertEqual(state(needs: 3, unsent: 2), .needsYou(3))
        XCTAssertEqual(state(needs: 3, away: true), .needsYou(3))
        XCTAssertEqual(state(unsent: 2, away: true), .notSent(2))
    }

    func testBeforeTheFirstPictureItIsConnectingNeverSilent() {
        XCTAssertEqual(state(silent: true, pictured: false), .connecting)
        XCTAssertEqual(state(silent: false, pictured: false, needs: 2), .connecting)
    }

    func testAnOrdinaryPressDoesNotFlashTheLabel() {
        let now = 1000.0
        let fresh = PillRule.Unsent(since: now - 14)
        let slow = PillRule.Unsent(since: now - 16)
        let refused = PillRule.Unsent(refused: true, since: now)
        let card = PillRule.Unsent(waitingCard: true, since: now)
        XCTAssertEqual(PillRule.unsentCount([fresh], now: now), 0)
        XCTAssertEqual(PillRule.unsentCount([slow], now: now), 1)
        XCTAssertEqual(PillRule.unsentCount([refused, card, fresh], now: now), 2)
        XCTAssertEqual(PillRule.unsentGrace, 15)
    }

    func testSilenceUsesTodaysThresholds() {
        let now = Date()
        for (away, limit) in [(false, 12.0), (true, 60.0)] {
            XCTAssertEqual(LinkStanding.quietAfter(away: away), limit)
            XCTAssertEqual(LinkStanding.at(now, status: .live,
                lastHeard: now.addingTimeInterval(-(limit - 1)), away: away), .fine)
            XCTAssertNotEqual(LinkStanding.at(now, status: .live,
                lastHeard: now.addingTimeInterval(-(limit + 1)), away: away), .fine)
        }
    }

    func testTheAgeIsSaidInWords() {
        XCTAssertEqual(PillRule.ageWords(asOf: 1000, now: 1040), "As of 40 sec ago")
        XCTAssertEqual(PillRule.ageWords(asOf: 1000, now: 1000 + 12 * 60), "As of 12 min ago")
        XCTAssertEqual(PillRule.ageWords(asOf: 1000, now: 1000 + 3 * 3600), "As of 3 h ago")
        XCTAssertEqual(PillRule.ageWords(asOf: 1000, now: 1000 + 2 * 86400), "As of 2 d ago")
        XCTAssertEqual(PillRule.ageWords(asOf: 0, now: 1000), "Not answering")
    }

    func testALostPairingComesBeforeConnecting() {
        XCTAssertEqual(PillRule.state(silent: true, pictured: false, asOf: 0, needsYou: 0,
                                      unsent: 0, away: false, unpaired: true), .unpaired)
    }

    /// The sheet stays open while its last press goes out.
    func testAnEmptiedListPromisesNothing() {
        XCTAssertEqual(PillRule.unsentTitle(waiting: 0, stopped: 0), "Nothing left to send")
        XCTAssertEqual(PillRule.unsentSentence(waiting: 0, stopped: 0), "")
    }

    func testTheNotSentWordsFollowTheState() {
        let waiting = PillRule.unsentSentence(waiting: 2, stopped: 0)
        XCTAssertTrue(waiting.contains("go out by themselves"))
        let stopped = PillRule.unsentSentence(waiting: 0, stopped: 2)
        XCTAssertEqual(stopped, "2 presses will not be sent again by themselves.")
        XCTAssertEqual(PillRule.unsentTitle(waiting: 0, stopped: 1), "1 press needs a look")
        XCTAssertEqual(PillRule.unsentTitle(waiting: 2, stopped: 0), "2 presses not sent yet")
        let mixed = PillRule.unsentSentence(waiting: 1, stopped: 1)
        XCTAssertTrue(mixed.hasPrefix("1 press goes out by itself"))
        XCTAssertTrue(mixed.hasSuffix("1 press will not be sent again by itself."))
    }
}
