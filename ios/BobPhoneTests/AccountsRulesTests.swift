import XCTest
@testable import BobPhone

/// The Accounts page's pure rules (`AccountsRules.swift`): when the Menu tile
/// is lit, which limits are offered (the Mac's own lists, never a hard-coded
/// set) and the badge's tone.
final class AccountsRulesTests: XCTestCase {

    private func section(_ json: String) throws -> AccountsSection {
        try JSONDecoder().decode(AccountsSection.self, from: Data(json.utf8))
    }

    private let on = """
    {"available": true, "enabled": true, "choice": "auto",
     "five_hour_percent": 90, "seven_day_percent": 97,
     "five_hour_choices": [80, 85, 90], "seven_day_choices": [95, 97],
     "handoff_enabled": false,
     "accounts": [
       {"id": "main", "label": "Main", "main": true, "ready": true,
        "badge": "ready", "state_word": "Ready",
        "reading_line": "5h 82% · 7d 41%", "sessions_line": "3 sessions"},
       {"id": "ab12", "label": "Work", "ready": true, "badge": "near",
        "state_word": "Near its limit"}]}
    """

    func testTheTileIsLitOnlyWhenOnAndMoreThanMain() throws {
        XCTAssertTrue(AccountsScreen.published(try section(on)))
        XCTAssertFalse(AccountsScreen.published(AccountsSection()))
        XCTAssertFalse(AccountsScreen.published(
            try section(#"{"available": true, "enabled": false, "accounts": [{"id": "main"}, {"id": "ab12"}]}"#)))
        XCTAssertFalse(AccountsScreen.published(
            try section(#"{"available": true, "enabled": true, "accounts": [{"id": "main"}]}"#)))
    }

    func testTheChipsFollowTheMacsLists() throws {
        let s = try section(on)
        XCTAssertEqual(AccountsScreen.fiveHourChips(s), [80, 85, 90])
        XCTAssertEqual(AccountsScreen.sevenDayChips(s), [95, 97])
        XCTAssertEqual(AccountsScreen.fiveHourChips(AccountsSection()), [])
    }

    func testTheBadgeMapAndAnUnknownBadgeIsQuiet() {
        XCTAssertEqual(AccountsScreen.tone(for: "ready"), .accent)
        XCTAssertEqual(AccountsScreen.tone(for: "near"), .attention)
        XCTAssertEqual(AccountsScreen.tone(for: "handing_off"), .attention)
        XCTAssertEqual(AccountsScreen.tone(for: "waiting"), .muted)
        XCTAssertEqual(AccountsScreen.tone(for: "not_ready"), .muted)
        XCTAssertEqual(AccountsScreen.tone(for: "from-the-future"), .muted)
    }

    func testTheChoiceRowsNameAccountsAndNeverAFolder() throws {
        let rows = AccountsScreen.choiceRows(try section(on))
        XCTAssertEqual(rows.map { $0.id }, ["auto", "main", "ab12"])
        XCTAssertEqual(rows.last?.title, "Work")
    }

    func testOneAccountIsListedAndNoneIsNot() throws {
        XCTAssertTrue(AccountsScreen.listed(
            try section(#"{"available": true, "enabled": true, "accounts": [{"id": "main"}]}"#)))
        XCTAssertFalse(AccountsScreen.listed(AccountsSection()))
        XCTAssertFalse(AccountsScreen.listed(
            try section(#"{"available": true, "enabled": true, "accounts": []}"#)))
    }

    func testNoReadingIsNoBar() throws {
        let tiles = try section(on).accounts
        XCTAssertNil(AccountsScreen.share(tiles[0]))
        var read = tiles[0]
        read.fiveHourPct = 34
        XCTAssertEqual(AccountsScreen.share(read) ?? 0, 0.34, accuracy: 0.001)
        read.fiveHourPct = 120
        XCTAssertEqual(AccountsScreen.share(read), 1.0)
    }

    @MainActor
    func testAMacsRefusalShowsAndTheNextPressClearsIt() {
        let client = PhoneClient()
        let key = PhoneClient.accountsChoiceKey
        client.notePipeline(key, "Not now")
        XCTAssertEqual(AccountsScreen.notice(queue: nil, local: client.pipelineNotices[key]),
                       "Not now")
        XCTAssertEqual(AccountsScreen.notice(queue: "Refused", local: "Not now"), "Refused")
        client.beginSettlingPreference(key, want: "main")
        XCTAssertNil(AccountsScreen.notice(queue: nil, local: client.pipelineNotices[key]))
    }
}
