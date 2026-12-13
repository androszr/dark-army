import XCTest
@testable import BobPanel

/// The `accounts` section decodes through the tolerant helpers: an older
/// daemon's absence, a ragged tile and an unknown badge never blank the
/// settings window.
final class AccountsModelsTests: XCTestCase {

    private func decode<T: Decodable>(_ type: T.Type, _ json: String) throws -> T {
        try JSONDecoder().decode(type, from: Data(json.utf8))
    }

    func testAnEmptySectionIsUnavailableAndDrawsNothing() throws {
        let section = try decode(AccountsSection.self, "{}")
        XCTAssertFalse(section.available)
        XCTAssertEqual(section.fiveHourPercent, 90)
        XCTAssertEqual(section.sevenDayPercent, 97)
        XCTAssertFalse(AccountTileRules.shown(section))
    }

    func testARaggedTileKeepsItsNeighboursAndMissingKeysDefault() throws {
        let section = try decode(AccountsSection.self, #"""
        {"available": true, "enabled": true,
         "accounts": [{"id": "main", "label": "Main", "badge": "ready"},
                      {"id": 5},
                      {"id": "ab12", "label": "Work", "badge": "warp"}]}
        """#)
        XCTAssertEqual(section.accounts.map(\.id), ["main", "", "ab12"])
        XCTAssertEqual(section.accounts.first?.stateWord, "")
        XCTAssertNil(section.accounts.first?.fiveHourPct)
        XCTAssertTrue(AccountTileRules.shown(section))
    }

    func testTheBadgeMapAndAnUnknownBadgeIsQuiet() {
        XCTAssertEqual(AccountTileRules.tone(for: "ready"), .accent)
        XCTAssertEqual(AccountTileRules.tone(for: "near"), .attention)
        XCTAssertEqual(AccountTileRules.tone(for: "handing_off"), .attention)
        XCTAssertEqual(AccountTileRules.tone(for: "waiting"), .muted)
        XCTAssertEqual(AccountTileRules.tone(for: "not_ready"), .muted)
        XCTAssertEqual(AccountTileRules.tone(for: "warp"), .muted)
    }

    func testABarTurnsAttentionTenUnderItsThresholdAndDangerAtIt() {
        XCTAssertEqual(AccountTileRules.barTone(pct: 60, threshold: 90), .accent)
        XCTAssertEqual(AccountTileRules.barTone(pct: 80, threshold: 90), .attention)
        XCTAssertEqual(AccountTileRules.barTone(pct: 90, threshold: 90), .danger)
        XCTAssertEqual(AccountTileRules.barTone(pct: nil, threshold: 90), .muted)
    }
}
