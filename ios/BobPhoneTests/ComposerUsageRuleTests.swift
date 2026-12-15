import XCTest
@testable import BobPhone

/// The composer's 7d / 5h picker, over synthetic bars decoded through
/// the app's own `UsageBar` decoder so `group` and the `provider` default
/// are the real ones. The host-suite pin is
/// `host/tests/test_phone_composer_usage.py`.
final class ComposerUsageRuleTests: XCTestCase {
    private func bars(_ json: String) throws -> [UsageBar] {
        try JSONDecoder().decode([UsageBar].self, from: Data(json.utf8))
    }

    func testClaudePicksWeeklyAllAndSessionNeverWeeklyScoped() throws {
        let decoded = try bars("""
        [
          {"kind":"weekly_scoped","provider":"claude","title":"Current week (Fable)","percent":61,"stale":false},
          {"kind":"session","group":"session","provider":"claude","percent":18,"stale":false},
          {"kind":"weekly_all","group":"weekly","provider":"claude","percent":42,"stale":false}
        ]
        """)
        let rows = ComposerUsageRule.rows(tools: ["claude"], bars: decoded)
        XCTAssertEqual(rows.count, 1)
        XCTAssertEqual(rows[0].figures.map(\.window), ["7d", "5h"])
        XCTAssertEqual(rows[0].figures[0].percent, 42.0)
        XCTAssertEqual(rows[0].figures[1].percent, 18.0)
        XCTAssertFalse(rows[0].figures[0].stale)
        XCTAssertFalse(rows[0].figures[1].stale)
    }

    func testCodexPicksWeeklyGroupWhicheverSlot() throws {
        let decoded = try bars("""
        [
          {"kind":"codex_primary","group":"weekly","provider":"codex","label":"7d","percent":9,"stale":false},
          {"kind":"codex_secondary","group":"session","provider":"codex","label":"5h","percent":73,"stale":false}
        ]
        """)
        let rows = ComposerUsageRule.rows(tools: ["codex"], bars: decoded)
        XCTAssertEqual(rows[0].figures.count, 1)
        XCTAssertEqual(rows[0].figures[0].window, "7d")
        XCTAssertEqual(rows[0].figures[0].percent, 9.0)
        XCTAssertNil(ComposerUsageRule.fiveHour(for: "codex", in: decoded))
    }

    func testCodexFallsBackToLabelEndingInDWhenGroupIsAbsent() throws {
        let decoded = try bars("""
        [
          {"kind":"codex_primary","provider":"codex","label":"5h","percent":73,"stale":false},
          {"kind":"codex_secondary","provider":"codex","label":"7d","percent":11,"stale":false}
        ]
        """)
        XCTAssertEqual(decoded[1].group, "")
        let figure = ComposerUsageRule.sevenDay(for: "codex", in: decoded)
        XCTAssertEqual(figure?.percent, 11.0)
        XCTAssertEqual(ComposerUsageRule.rows(tools: ["codex"], bars: decoded)[0].figures[0].percent, 11.0)
    }

    func testGrokPicksGrokWeeklyAndGetsNoFiveHour() throws {
        let decoded = try bars("""
        [{"kind":"grok_weekly","group":"weekly","provider":"grok","label":"7d","percent":12,"stale":false}]
        """)
        let rows = ComposerUsageRule.rows(tools: ["grok"], bars: decoded)
        XCTAssertEqual(rows[0].figures.count, 1)
        XCTAssertEqual(rows[0].figures[0].window, "7d")
        XCTAssertEqual(rows[0].figures[0].percent, 12.0)
        XCTAssertNil(ComposerUsageRule.fiveHour(for: "grok", in: decoded))
    }

    func testAStaleBarIsNilPercentAndStale() throws {
        let decoded = try bars("""
        [{"kind":"grok_weekly","group":"weekly","provider":"grok","percent":55,"stale":true}]
        """)
        let figure = ComposerUsageRule.figure(
            window: "7d", bar: ComposerUsageRule.sevenDay(for: "grok", in: decoded))
        XCTAssertNil(figure.percent)
        XCTAssertTrue(figure.stale)
    }

    func testABarWithNoPercentIsNil() throws {
        let decoded = try bars("""
        [{"kind":"weekly_all","group":"weekly","provider":"claude","stale":false}]
        """)
        let figure = ComposerUsageRule.figure(
            window: "7d", bar: ComposerUsageRule.sevenDay(for: "claude", in: decoded))
        XCTAssertNil(figure.percent)
        XCTAssertFalse(figure.stale)
    }

    func testEmptyBarsGiveARowPerToolWithNilFigures() {
        let rows = ComposerUsageRule.rows(tools: ["claude", "codex", "grok"], bars: [])
        XCTAssertEqual(rows.map(\.provider), ["claude", "codex", "grok"])
        XCTAssertEqual(rows[0].figures.map(\.window), ["7d", "5h"])
        XCTAssertEqual(rows[1].figures.map(\.window), ["7d"])
        XCTAssertEqual(rows[2].figures.map(\.window), ["7d"])
        XCTAssertTrue(rows.allSatisfy { $0.figures.allSatisfy { $0.percent == nil && !$0.stale } })
    }

    func testRowsFollowTheToolsOrder() throws {
        let decoded = try bars("""
        [
          {"kind":"grok_weekly","group":"weekly","provider":"grok","percent":1,"stale":false},
          {"kind":"weekly_all","group":"weekly","provider":"claude","percent":2,"stale":false},
          {"kind":"codex_primary","group":"weekly","provider":"codex","label":"7d","percent":3,"stale":false}
        ]
        """)
        let rows = ComposerUsageRule.rows(tools: ["codex", "grok", "claude"], bars: decoded)
        XCTAssertEqual(rows.map(\.provider), ["codex", "grok", "claude"])
        XCTAssertEqual(rows.map { $0.figures[0].percent }, [3.0, 1.0, 2.0])
    }

    func testAFourthToolWithNoBarGetsOneNilSevenDay() {
        let rows = ComposerUsageRule.rows(tools: ["other"], bars: [])
        XCTAssertEqual(rows.count, 1)
        XCTAssertEqual(rows[0].provider, "other")
        XCTAssertEqual(rows[0].figures.count, 1)
        XCTAssertEqual(rows[0].figures[0].window, "7d")
        XCTAssertNil(rows[0].figures[0].percent)
        XCTAssertNil(ComposerUsageRule.fiveHour(for: "other", in: []))
    }

    func testSpokenForFullClaudeGrokAndStale() throws {
        let decoded = try bars("""
        [
          {"kind":"session","group":"session","provider":"claude","percent":18,"stale":false},
          {"kind":"weekly_all","group":"weekly","provider":"claude","percent":42,"stale":false},
          {"kind":"grok_weekly","group":"weekly","provider":"grok","percent":55,"stale":true}
        ]
        """)
        let claude = ComposerUsageRule.rows(tools: ["claude"], bars: decoded)[0]
        XCTAssertEqual(ComposerUsageRule.spoken(row: claude, name: "Claude"),
                       "Claude, 7 day 42 percent, 5 hour 18 percent")
        let grok = ComposerUsageRule.rows(tools: ["grok"], bars: decoded)[0]
        XCTAssertEqual(ComposerUsageRule.spoken(row: grok, name: "Grok"),
                       "Grok, 7 day no reading")
        let stale = ComposerUsageRule.Row(
            provider: "grok",
            figures: [ComposerUsageRule.Figure(window: "7d", percent: nil, stale: true)])
        XCTAssertEqual(ComposerUsageRule.spoken(row: stale, name: "Grok"),
                       "Grok, 7 day no reading")
    }
}

/// The usage sheet's words (`UsageWords`): the pace sentence, the split into
/// the session card and Weekly limits, and the ring's headline window.
final class UsageSheetWordsTests: XCTestCase {
    private func bars(_ json: String) throws -> [UsageBar] {
        try JSONDecoder().decode([UsageBar].self, from: Data(json.utf8))
    }

    private let now = 1_800_000_000.0
    private let week = 7 * 86400.0

    func testOnTrackWhenUseTrailsTheWeek() throws {
        // Half the week gone, 28% used: projected 56%.
        let b = try bars("""
        [{"kind":"weekly_all","provider":"claude","percent":28,"stale":false,"resets_at":\(now + week / 2)}]
        """)
        XCTAssertTrue(UsageWords.pace(b, now: now)?.hasPrefix("On track.") == true)
    }

    func testAheadOfPaceWhenUseOutrunsTheWeek() throws {
        // A quarter of the week gone, 40% used: projected 160%.
        let b = try bars("""
        [{"kind":"weekly_all","provider":"claude","percent":40,"stale":false,"resets_at":\(now + week * 0.75)}]
        """)
        XCTAssertTrue(UsageWords.pace(b, now: now)?.hasPrefix("Ahead of pace.") == true)
    }

    func testNoPaceWithoutALiveReading() throws {
        let b = try bars("""
        [{"kind":"weekly_all","provider":"claude","percent":28,"stale":true,"resets_at":\(now + 3600)}]
        """)
        XCTAssertNil(UsageWords.pace(b, now: now))
    }

    func testSessionCardAndWeeklyLimitsSplit() throws {
        let b = try bars("""
        [
          {"kind":"session","provider":"claude","percent":2,"stale":false},
          {"kind":"weekly_all","provider":"claude","percent":28,"stale":false},
          {"kind":"weekly_scoped","provider":"claude","title":"Current week (Fable)","percent":32,"stale":false}
        ]
        """)
        let split = UsageWords.split(b)
        XCTAssertEqual(split.session.map(\.kind), ["session"])
        XCTAssertEqual(split.weekly.map { UsageWords.title($0) }, ["All models", "Fable only"])
        XCTAssertEqual(UsageWords.headline(b)?.kind, "session",
                       "nothing pressing: the five-hour window, never Fable")
        XCTAssertEqual(UsageWords.used(b[0]), "2% used")
    }

    func testTheRingTakesThePressingWindow() throws {
        func ring(_ session: Int, _ weekly: Int, fable: Int = 99) throws -> String? {
            UsageWords.headline(try bars("""
            [
              {"kind":"session","provider":"claude","percent":\(session),"stale":false},
              {"kind":"weekly_all","provider":"claude","percent":\(weekly),"stale":false},
              {"kind":"weekly_scoped","provider":"claude","title":"Current week (Fable)","percent":\(fable),"stale":false}
            ]
            """)).map { "\($0.kind):\(Int($0.percent ?? 0))" }
        }
        XCTAssertEqual(try ring(18, 30), "session:18")
        XCTAssertEqual(try ring(55, 79), "session:55")
        XCTAssertEqual(try ring(40, 85), "weekly_all:85")
        XCTAssertEqual(try ring(90, 85), "session:90")
        XCTAssertEqual(try ring(60, 82), "weekly_all:82")
    }

    /// A second Claude account's bars never stand in for Main's: not when
    /// they come first, and not when Main has no reading at all.
    func testOnlyMainsClaudeBarsArePicked() throws {
        let decoded = try bars("""
        [
          {"kind":"session","provider":"claude","account":"ab12","account_label":"Work","title":"Current session · Work","percent":91,"stale":false},
          {"kind":"weekly_all","provider":"claude","account":"ab12","account_label":"Work","title":"Current week (all models) · Work","percent":77,"stale":false},
          {"kind":"session","provider":"claude","account":"main","account_label":"Main","percent":18,"stale":false},
          {"kind":"weekly_all","provider":"claude","account":"main","account_label":"Main","percent":42,"stale":false}
        ]
        """)
        XCTAssertEqual(ComposerUsageRule.fiveHour(for: "claude", in: decoded)?.percent, 18.0)
        XCTAssertEqual(ComposerUsageRule.sevenDay(for: "claude", in: decoded)?.percent, 42.0)
        XCTAssertEqual(UsageWords.headline(decoded)?.percent, 18.0)
        let otherOnly = Array(decoded.prefix(2))
        XCTAssertNil(ComposerUsageRule.fiveHour(for: "claude", in: otherOnly))
        XCTAssertNil(ComposerUsageRule.sevenDay(for: "claude", in: otherOnly))
        XCTAssertEqual(UsageChipText.accountCaption("Work"), " · Work")
        XCTAssertEqual(UsageChipText.accountCaption(""), "")
    }

    /// Two Claude accounts, two rings: the second ring is the first other
    /// account's live five-hour bar; one account draws none.
    func testASecondAccountGetsItsOwnRing() throws {
        let two = try bars("""
        [
          {"kind":"session","provider":"claude","account":"main","account_label":"Main","percent":18,"stale":false},
          {"kind":"weekly_all","provider":"claude","account":"main","account_label":"Main","percent":42,"stale":false},
          {"kind":"weekly_all","provider":"claude","account":"ab12","account_label":"Work","title":"Current week (all models) · Work","percent":77,"stale":false},
          {"kind":"session","provider":"claude","account":"ab12","account_label":"Work","title":"Current session · Work","percent":61,"stale":false},
          {"kind":"session","provider":"claude","account":"cd34","account_label":"Side","title":"Current session · Side","percent":5,"stale":false}
        ]
        """)
        let ring = try XCTUnwrap(UsageWords.otherAccountRing(two))
        XCTAssertEqual(ring.account, "ab12")
        XCTAssertEqual(ring.percent, 61.0)
        XCTAssertEqual(UsageWords.headline(two)?.percent, 18.0, "the first ring stays Main's")
        XCTAssertEqual(UsageWords.spokenAccountRing(ring),
                       "Work current session, 61 percent used")
        XCTAssertNil(UsageWords.otherAccountRing(Array(two.prefix(2))))
        let stale = try bars("""
        [{"kind":"session","provider":"claude","account":"ab12","percent":61,"stale":true}]
        """)
        XCTAssertNil(UsageWords.otherAccountRing(stale))
    }

    /// The pace sentence reads Main's week: with Main's stale, another
    /// account's fresh week never speaks for it, unlabelled.
    func testThePaceNeverReadsAnotherAccountsWeek() throws {
        let now = 1_800_000_000.0
        let decoded = try bars("""
        [
          {"kind":"weekly_all","provider":"claude","account":"main","percent":42,"resets_at":\(now + 86400),"stale":true},
          {"kind":"weekly_all","provider":"claude","account":"ab12","account_label":"Work","title":"Current week (all models) · Work","percent":70,"resets_at":\(now + 86400),"stale":false}
        ]
        """)
        XCTAssertNil(UsageWords.pace(decoded, now: now))
        let mainFresh = try bars("""
        [
          {"kind":"weekly_all","provider":"claude","account":"ab12","account_label":"Work","percent":99,"resets_at":\(now + 86400),"stale":false},
          {"kind":"weekly_all","provider":"claude","account":"main","percent":10,"resets_at":\(now + 86400),"stale":false}
        ]
        """)
        XCTAssertEqual(UsageWords.pace(mainFresh, now: now),
                       "On track. You should reach tomorrow's reset with room to spare.")
    }
}
