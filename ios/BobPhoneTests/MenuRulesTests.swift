import XCTest
@testable import BobPhone

/// The Menu's rows, their groups and their lines (`MenuRules`).
final class MenuRulesTests: XCTestCase {
    private let sections = Set(MenuSection.allCases.map(\.rawValue))
    private let utc = TimeZone(identifier: "UTC")!
    private let now = 1_800_000_000.0

    private func ids(_ facts: MenuRules.Facts, _ known: Set<String>? = nil) -> [[String]] {
        MenuRules.groups(facts, sections: known ?? sections, now: now, timeZone: utc)
            .map { $0.map(\.id) }
    }

    private func line(_ id: String, _ facts: MenuRules.Facts) -> String? {
        MenuRules.groups(facts, sections: sections, now: now, timeZone: utc)
            .flatMap { $0 }.first { $0.id == id }?.line
    }

    private func full() -> MenuRules.Facts {
        var f = MenuRules.Facts(macLine: "Connected")
        f.library = true
        f.goals = true
        f.checks = true
        f.magpie = true
        f.history = true
        f.ideas = true
        f.ideasLine = "Ideas from articles you shared"
        f.terminals = true
        f.map = true
        f.comm = true
        return f
    }

    func testTheOrderAndTheGroups() {
        XCTAssertEqual(ids(full()), [
            ["plans", "autopilot", "checks", "magpie"],
            ["history", "scouting", "terminals", "map"],
            ["yourMac", "settings"],
        ])
    }

    func testAMacWithNothingShowsOnlyYourMacAndSettings() {
        XCTAssertEqual(ids(MenuRules.Facts(macLine: "Connected")), [["yourMac", "settings"]])
    }

    func testEachRowHidesByItsOwnFact() {
        let changes: [(String, (inout MenuRules.Facts) -> Void)] = [
            ("plans", { $0.library = false }), ("autopilot", { $0.goals = false }),
            ("checks", { $0.checks = false }), ("magpie", { $0.magpie = false }),
            ("history", { $0.history = false }), ("scouting", { $0.ideas = false }),
            ("terminals", { $0.terminals = false }), ("map", { $0.map = false }),
            ("comm", { $0.comm = false }),
        ]
        for (id, change) in changes {
            var f = full()
            change(&f)
            XCTAssertFalse(ids(f).flatMap { $0 }.contains(id), id)
        }
    }

    func testTheLinesWithAndWithoutANumber() {
        var f = full()
        XCTAssertEqual(line("plans", f), "Plans, reports and notes")
        XCTAssertEqual(line("autopilot", f), "Long work, step by step")
        XCTAssertEqual(line("checks", f), "Things only you can check")
        XCTAssertEqual(line("magpie", f), "Send a link or ask")
        XCTAssertEqual(line("history", f), "What the work took")
        f.waitingPlans = 2
        f.runningGoals = 1
        f.openChecks = 2
        f.weekCards = 1
        f.lastLinkAt = now - 60
        XCTAssertEqual(line("plans", f), "2 plans wait for approval")
        XCTAssertEqual(line("autopilot", f), "1 running")
        XCTAssertEqual(line("checks", f), "2 open")
        XCTAssertEqual(line("history", f), "1 card this week")
        XCTAssertEqual(line("magpie", f), "Last link sent 07:59")
    }

    func testALinkSentOnAnEarlierDaySaysTheDay() {
        var f = full()
        f.lastLinkAt = now - 3 * 86_400
        XCTAssertEqual(line("magpie", f), "Last link sent 12 Jan")
    }

    /// Terminals, Map and Comm go by their landing alone. Comm has gone: its
    /// word opens the leads on Agents.
    func testARowGoesWhenItsWordStopsOpeningAMenuPage() {
        XCTAssertTrue(MenuRules.stillAPage("terminals", sections: sections))
        XCTAssertFalse(MenuRules.stillAPage("comm", sections: sections))
        XCTAssertFalse(MenuRules.stillAPage("fleet", sections: sections))
        XCTAssertFalse(MenuRules.stillAPage("usage", sections: sections))
        XCTAssertFalse(MenuRules.stillAPage("accounts", sections: sections))
        XCTAssertFalse(ids(full(), sections.subtracting(["map"])).flatMap { $0 }.contains("map"))
    }

    func testTheTitlesAreTheSectionsTitles() {
        let items = MenuRules.groups(full(), sections: sections, now: now, timeZone: utc)
            .flatMap { $0 }
        for item in items where item.id != "settings" {
            XCTAssertEqual(item.title, MenuSection(rawValue: item.id)?.title, item.id)
        }
    }
}
