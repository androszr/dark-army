import XCTest
@testable import BobPanel

/// How the usage chips tell two Claude accounts apart
/// (`UsageAccountRules`), over bars decoded through the panel's own
/// `UsageBar` decoder, in the daemon's order: Main's Claude bars, Codex,
/// Grok, then every other account's.
final class UsageAccountRulesTests: XCTestCase {
    private func bars(_ json: String) throws -> [UsageBar] {
        try JSONDecoder().decode([UsageBar].self, from: Data(json.utf8))
    }

    private func twoAccounts() throws -> [UsageBar] {
        try bars("""
        [
          {"kind":"session","provider":"claude","account":"main","account_label":"Main","title":"Current session","percent":18},
          {"kind":"weekly_all","provider":"claude","account":"main","account_label":"Main","title":"Current week (all models)","percent":42},
          {"kind":"codex_primary","provider":"codex","label":"5h","title":"Codex, 5h","percent":9},
          {"kind":"grok_weekly","provider":"grok","title":"Grok, this week","percent":55},
          {"kind":"session","provider":"claude","account":"ab12","account_label":"Work","title":"Current session · Work","percent":61},
          {"kind":"weekly_all","provider":"claude","account":"ab12","account_label":"Work","title":"Current week (all models) · Work","percent":7}
        ]
        """)
    }

    private func oneAccount() throws -> [UsageBar] {
        try bars("""
        [
          {"kind":"session","provider":"claude","title":"Current session","percent":18},
          {"kind":"weekly_all","provider":"claude","title":"Current week (all models)","percent":42},
          {"kind":"grok_weekly","provider":"grok","title":"Grok, this week","percent":55}
        ]
        """)
    }

    func testOtherAccountsSitRightAfterMainsClaudeBars() throws {
        let ordered = UsageAccountRules.ordered(try twoAccounts())
        XCTAssertEqual(ordered.map(\.title), [
            "Current session", "Current week (all models)",
            "Current session · Work", "Current week (all models) · Work",
            "Codex, 5h", "Grok, this week",
        ])
    }

    func testOneAccountComesBackUnchanged() throws {
        let one = try oneAccount()
        XCTAssertEqual(UsageAccountRules.ordered(one).map(\.id), one.map(\.id))
        XCTAssertFalse(UsageAccountRules.hasSeveralClaudeAccounts(one))
        XCTAssertEqual(UsageAccountRules.chipLabel(bar: one[0], base: "5h",
                                                   several: false), "5h")
    }

    func testRunKeysSplitClaudeByAccount() throws {
        let list = try twoAccounts()
        XCTAssertEqual(UsageAccountRules.runKey(list[0]), "claude:main")
        XCTAssertEqual(UsageAccountRules.runKey(list[4]), "claude:ab12")
        XCTAssertEqual(UsageAccountRules.runKey(list[2]), "codex")
        XCTAssertEqual(UsageAccountRules.runKey(list[3]), "grok")
        // An unlabelled bar is Main's run, as it always was.
        XCTAssertEqual(UsageAccountRules.runKey(try oneAccount()[0]), "claude:main")
    }

    func testEveryIdIsUniqueWithTwoSessionBars() throws {
        let ids = try twoAccounts().map(\.id)
        XCTAssertEqual(Set(ids).count, ids.count)
    }

    func testTheChipNamesTheAccountOnlyWithSeveral() throws {
        let list = try twoAccounts()
        XCTAssertTrue(UsageAccountRules.hasSeveralClaudeAccounts(list))
        XCTAssertEqual(UsageAccountRules.chipLabel(bar: list[4], base: "5h", several: true),
                       "Work · 5h")
        XCTAssertEqual(UsageAccountRules.chipLabel(bar: list[0], base: "5h", several: true),
                       "Main · 5h")
        XCTAssertEqual(UsageAccountRules.chipLabel(bar: list[3], base: "7d", several: true),
                       "7d")
        // Main's chip is named only beside another account; another
        // account's is always named (`testALoneOtherAccountIsStillNamed`).
        XCTAssertEqual(UsageAccountRules.chipLabel(bar: list[0], base: "5h", several: false),
                       "5h")
    }

    func testTheHoverNamesTheEmailElseTheName() {
        XCTAssertEqual(UsageAccountRules.hoverLine(label: "Work", email: "w@example.com"),
                       "Account: w@example.com")
        XCTAssertEqual(UsageAccountRules.hoverLine(label: "Work", email: ""),
                       "Account: Work")
        XCTAssertEqual(UsageAccountRules.hoverLine(label: "", email: ""), "")
    }

    func testTheCaptionMatchesThePhones() {
        XCTAssertEqual(UsageChipText.accountCaption("Work"), " · Work")
        XCTAssertEqual(UsageChipText.accountCaption(""), "")
    }

    /// Another account's bars with Main's absent (Main has no reading) still
    /// say whose they are: alone they would read as Main's.
    func testALoneOtherAccountIsStillNamed() throws {
        let alone = Array(try twoAccounts().suffix(2))
        XCTAssertFalse(UsageAccountRules.hasSeveralClaudeAccounts(alone))
        XCTAssertEqual(UsageAccountRules.chipLabel(bar: alone[0], base: "5h", several: false),
                       "Work · 5h")
        XCTAssertTrue(UsageAccountRules.namesAccount(alone[0], several: false))
        let main = try oneAccount()[0]
        XCTAssertFalse(UsageAccountRules.namesAccount(main, several: false))
        XCTAssertTrue(UsageAccountRules.namesAccount(main, several: true))
    }
}
