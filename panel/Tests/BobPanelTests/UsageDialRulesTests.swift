import XCTest
@testable import BobPanel

/// How the right column folds usage windows into one dial per account
/// (`UsageDialRules`), over bars decoded through the panel's own `UsageBar`.
final class UsageDialRulesTests: XCTestCase {
    private func bars(_ json: String) throws -> [UsageBar] {
        try JSONDecoder().decode([UsageBar].self, from: Data(json.utf8))
    }

    private let now = Date(timeIntervalSince1970: 1_800_000_000)

    private func everyone() throws -> [UsageBar] {
        try bars("""
        [
          {"kind":"session","provider":"claude","account":"main","account_label":"Main","title":"Current session","percent":100,"stale":true},
          {"kind":"weekly_all","provider":"claude","account":"main","account_label":"Main","title":"Current week (all models)","percent":87},
          {"kind":"weekly_scoped","provider":"claude","account":"main","account_label":"Main","title":"Current week (Fable)","percent":0},
          {"kind":"codex_primary","provider":"codex","label":"5h","title":"Codex, 5h","percent":42},
          {"kind":"codex_secondary","provider":"codex","label":"7d","title":"Codex, 7d","percent":61},
          {"kind":"grok_weekly","provider":"grok","title":"Grok, this week","percent":23},
          {"kind":"session","provider":"claude","account":"318aee24","account_label":"bob","title":"Current session · bob","percent":30},
          {"kind":"weekly_all","provider":"claude","account":"318aee24","account_label":"bob","title":"Current week (all models) · bob","percent":14}
        ]
        """)
    }

    func testOneDialPerAccountWithTheOtherClaudeAccountBesideMain() throws {
        let dials = UsageDialRules.dials(try everyone())
        XCTAssertEqual(dials.map(\.name), ["Main", "bob", "Codex", "Grok"])
    }

    func testFiveHoursOutsideSevenDaysInsideFableMinor() throws {
        let main = UsageDialRules.dials(try everyone())[0]
        XCTAssertEqual(main.outer?.kind, "session")
        XCTAssertEqual(main.inner?.kind, "weekly_all")
        XCTAssertEqual(main.minor.map(\.kind), ["weekly_scoped"])
        // What the details row shows for the per-model week.
        XCTAssertEqual(UsageDialRules.longName(main.minor[0]), "Fable week")
        XCTAssertEqual(UsageChipText.figure(percent: main.minor[0].percent, stale: main.minor[0].stale), "0%")
    }

    func testCodexWindowsAreSlottedByTheirLabel() throws {
        let codex = UsageDialRules.dials(try everyone())[2]
        XCTAssertEqual(codex.outer?.shortLabel, "5h")
        XCTAssertEqual(codex.inner?.shortLabel, "7d")
        XCTAssertEqual(UsageDialRules.length(codex.outer!), 5 * 3600)
        XCTAssertEqual(UsageDialRules.length(codex.inner!), 7 * 86400)
    }

    func testGrokIsOneRing() throws {
        let grok = UsageDialRules.dials(try everyone())[3]
        XCTAssertEqual(grok.outer?.kind, "grok_weekly")
        XCTAssertNil(grok.inner)
        XCTAssertEqual(grok.rings.count, 1)
    }

    func testAProviderWithNoWindowGetsNoDial() throws {
        let onlyClaude = try bars("""
        [{"kind":"session","provider":"claude","title":"Current session","percent":18},
         {"kind":"weekly_all","provider":"claude","title":"Current week (all models)","percent":42}]
        """)
        let dials = UsageDialRules.dials(onlyClaude)
        XCTAssertEqual(dials.count, 1)
        XCTAssertEqual(dials[0].name, "Main")
    }

    func testTheCentreIsTheFullerLiveWindowAndAStaleOneNeverCounts() throws {
        let dials = UsageDialRules.dials(try everyone())
        // Main's 5h says 100% but has already reset: the centre is the 7d.
        XCTAssertEqual(UsageDialRules.centre(dials[0])?.kind, "weekly_all")
        XCTAssertEqual(UsageDialRules.subline(dials[0]), "5h –")
        XCTAssertEqual(UsageDialRules.centre(dials[1])?.kind, "session")
        XCTAssertEqual(UsageDialRules.subline(dials[1]), "7d 14%")
    }

    func testTiers() {
        XCTAssertEqual(UsageDialRules.tier(74.9), .calm)
        XCTAssertEqual(UsageDialRules.tier(75), .tight)
        XCTAssertEqual(UsageDialRules.tier(90), .critical)
        XCTAssertEqual(UsageDialRules.tier(nil), .unknown)
    }

    func testElapsedAndPace() throws {
        // A 5h window resetting in 1 h is 80% gone.
        var bar = try bars("""
        [{"kind":"session","provider":"claude","title":"Current session","percent":50}]
        """)[0]
        bar.resetsAt = now.timeIntervalSince1970 + 3600
        XCTAssertEqual(UsageDialRules.elapsed(bar, now: now)!, 0.8, accuracy: 0.0001)
        XCTAssertEqual(UsageDialRules.pace(bar, now: now), .behind)

        // 95% used with 20% of the window gone: ahead, and it runs out
        // before the reset.
        bar.percent = 95
        bar.resetsAt = now.timeIntervalSince1970 + 4 * 3600
        if case .ahead(let full)? = UsageDialRules.pace(bar, now: now) {
            XCTAssertNotNil(full)
        } else {
            XCTFail("expected ahead")
        }

        // Under 15% of the window gone is too early to call.
        bar.resetsAt = now.timeIntervalSince1970 + 4.5 * 3600
        XCTAssertEqual(UsageDialRules.pace(bar, now: now), .early)

        // A stale window has no clock.
        bar.stale = true
        XCTAssertNil(UsageDialRules.elapsed(bar, now: now))
        XCTAssertNil(UsageDialRules.pace(bar, now: now))
    }

    func testCountdownWords() {
        let t = now.timeIntervalSince1970
        XCTAssertEqual(UsageDialRules.countdown(to: t + 3 * 3600 + 50 * 60, now: now), "in 3 h 50 min")
        XCTAssertEqual(UsageDialRules.countdown(to: t + 86400 + 19 * 3600, now: now), "in 1 d 19 h")
        XCTAssertEqual(UsageDialRules.countdown(to: t + 12 * 60, now: now), "in 12 min")
        XCTAssertEqual(UsageDialRules.countdown(to: t - 5, now: now), "now")
    }

    func testAnUnknownWindowIsMinorNotARing() throws {
        let odd = try bars("""
        [{"kind":"session","provider":"claude","title":"Current session","percent":10},
         {"kind":"weekly_something","provider":"claude","title":"Something new","percent":5}]
        """)
        let dial = UsageDialRules.dials(odd)[0]
        XCTAssertEqual(dial.rings.count, 1)
        XCTAssertEqual(dial.minor.map(\.kind), ["weekly_something"])
    }

    // MARK: - the top bar's rings

    private var utc: Calendar {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = TimeZone(identifier: "UTC")!
        return c
    }

    func testAOneRingDialsResetLineNeverCarriesATimeOnAnotherDay() throws {
        // `now` is 2027-01-15 08:00 UTC.
        var grok = try bars("""
        [{"kind":"grok_weekly","provider":"grok","title":"Grok, this week","percent":23}]
        """)[0]
        grok.resetsAt = now.timeIntervalSince1970 + 3 * 3600
        var dial = UsageDialRules.dials([grok])[0]
        XCTAssertEqual(UsageDialRules.subline(dial, now: now, calendar: utc), "resets 11:00")
        grok.resetsAt = now.timeIntervalSince1970 + 86400
        dial = UsageDialRules.dials([grok])[0]
        XCTAssertEqual(UsageDialRules.subline(dial, now: now, calendar: utc), "resets 16 Jan")
        XCTAssertEqual(UsageDialRules.shortReset(at: Date(timeIntervalSince1970: grok.resetsAt!),
                                                 now: now, calendar: utc), "resets 16 Jan")
    }

    private func ring(_ kind: String, _ account: String, _ percent: Int?) -> String {
        let label = account == "main" ? "Main" : account
        let pct = percent.map { ",\"percent\":\($0)" } ?? ""
        let title = kind == "session" ? "Current session" : "Current week (all models)"
        return """
        {"kind":"\(kind)","provider":"claude","account":"\(account)","account_label":"\(label)","title":"\(title)"\(pct)}
        """
    }

    /// Main, bob, Codex's two windows and Grok's one: seven windows.
    private func sevenWindows(_ main5: Int? = 10, _ main7: Int? = 80) throws -> [UsageDialRules.WindowRing] {
        let json = [
            ring("session", "main", main5), ring("weekly_all", "main", main7),
            ring("session", "bob", 30), ring("weekly_all", "bob", 14),
            #"{"kind":"codex_primary","provider":"codex","label":"5h","title":"Codex, 5h","percent":42}"#,
            #"{"kind":"codex_secondary","provider":"codex","label":"7d","title":"Codex, 7d","percent":61}"#,
            #"{"kind":"grok_weekly","provider":"grok","title":"Grok, this week","percent":23}"#,
        ].joined(separator: ",")
        return UsageDialRules.windowRings(UsageDialRules.dials(try bars("[\(json)]")))
    }

    func testWindowRingsAreEachAccountsFiveHoursThenSevenDays() throws {
        let rings = try sevenWindows()
        XCTAssertEqual(rings.map { "\($0.dial.name) \(UsageDialRules.tag($0.bar))" },
                       ["Main 5h", "Main 7d", "bob 5h", "bob 7d", "Codex 5h", "Codex 7d", "Grok 7d"])
        XCTAssertEqual(Set(rings.map(\.id)).count, rings.count)
    }

    func testBusiestKeepsTheFullestInAccountOrder() throws {
        let rings = try sevenWindows()
        // Percentages in order: 10 80 30 14 42 61 23.
        let four = UsageDialRules.busiest(rings, room: 4)
        XCTAssertEqual(four.shown.map { $0.bar.percent }, [80, 30, 42, 61])
        XCTAssertEqual(four.more, 3)
        // A window with no live figure ranks last, even under a low one.
        let unknown = UsageDialRules.busiest(try sevenWindows(nil, 80), room: 6)
        XCTAssertEqual(unknown.shown.count, 6)
        XCTAssertFalse(unknown.shown.contains { $0.bar.percent == nil })
        XCTAssertEqual(unknown.more, 1)
        // Equal figures keep account order.
        let tied = try bars("""
        [\(ring("session", "main", 50)), \(ring("weekly_all", "main", 50)), \(ring("session", "bob", 50))]
        """)
        let tiedRings = UsageDialRules.windowRings(UsageDialRules.dials(tied))
        XCTAssertEqual(UsageDialRules.busiest(tiedRings, room: 2).shown.map(\.id),
                       tiedRings.prefix(2).map(\.id))
        // More room than rings: nothing hidden, never a negative count.
        XCTAssertEqual(UsageDialRules.busiest(tiedRings, room: 9).more, 0)
    }

    func testTopBarCandidatesAreAllThenFourThenTwoThenOneThenNone() throws {
        let six = Array(try sevenWindows().prefix(6))
        let candidates = UsageDialRules.topBarCandidates(six)
        XCTAssertEqual(candidates.map { $0.shown.count }, [6, 4, 2, 1, 0])
        XCTAssertEqual(candidates.map(\.more), [0, 2, 4, 5, 6])
        let three = UsageDialRules.topBarCandidates(Array(six.prefix(3)))
        XCTAssertEqual(three.map { $0.shown.count }, [3, 2, 1, 0])
        XCTAssertEqual(three.map(\.more), [0, 1, 2, 3])
        let four = UsageDialRules.topBarCandidates(Array(six.prefix(4)))
        XCTAssertEqual(four.map { $0.shown.count }, [4, 2, 1, 0])
        XCTAssertTrue(UsageDialRules.topBarCandidates([]).allSatisfy { $0.shown.isEmpty && $0.more == 0 })
    }
}
