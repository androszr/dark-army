import XCTest
@testable import BobPhone

/// The connection words of Your Mac and of its Menu row (`YourMacRules`).
final class YourMacRulesTests: XCTestCase {
    private let now = 1_000_000.0

    private func detail(silent: Bool = false, unpaired: Bool = false,
                        heard: Double? = nil, facts: String = "",
                        lease: Bool = false) -> String {
        YourMacRules.detail(silent: silent, unpaired: unpaired, lastHeard: heard,
                            now: now, facts: facts, leaseAhead: lease)
    }

    private func row(silent: Bool = false, unpaired: Bool = false, away: Bool = false,
                     asOf: Double = 1_000_000, rebuilding: Bool = false) -> String {
        YourMacRules.row(silent: silent, unpaired: unpaired, away: away,
                         asOf: asOf, now: now, rebuilding: rebuilding)
    }

    func testNearAndAway() {
        XCTAssertEqual(YourMacRules.title(silent: false, away: false, unpaired: false),
                       "Connected")
        XCTAssertEqual(YourMacRules.title(silent: false, away: true, unpaired: false),
                       "Away, connected")
        XCTAssertEqual(detail(facts: "Plugged in · 23% busy", lease: true),
                       "Plugged in · 23% busy · away access on")
        XCTAssertEqual(detail(facts: "", lease: false), "")
        XCTAssertEqual(row(), "Connected")
        XCTAssertEqual(row(away: true), "Away, connected")
    }

    /// Quiet and lost are both "not answering"; the state is said once.
    func testNotAnsweringSaysTheStateOnce() {
        let title = YourMacRules.title(silent: true, away: false, unpaired: false)
        let under = detail(silent: true, heard: now - 720, facts: "Plugged in", lease: true)
        XCTAssertEqual(title, "Not answering")
        XCTAssertEqual(under, "Last heard 12 min ago")
        XCTAssertFalse(under.contains("Not answering"))
        XCTAssertEqual(row(silent: true, asOf: now - 720, rebuilding: true),
                       "As of 12 min ago")
    }

    func testAges() {
        XCTAssertEqual(detail(silent: true, heard: now - 12), "Last heard 12 sec ago")
        XCTAssertEqual(detail(silent: true, heard: now - 7_200), "Last heard 2 h ago")
        XCTAssertEqual(detail(silent: true, heard: now - 200_000), "Last heard 2 d ago")
    }

    func testUnpairedAndNeverHeard() {
        XCTAssertEqual(detail(silent: true), "Not heard from yet")
        XCTAssertEqual(detail(silent: true, unpaired: true), "This phone is not paired")
        XCTAssertEqual(row(silent: true, unpaired: true), "Not paired")
        XCTAssertEqual(row(silent: true, asOf: 0), "Not answering")
    }

    func testRebuildingShowsOnlyWhileAnswering() {
        XCTAssertEqual(row(rebuilding: true), "Rebuilding")
    }
}
