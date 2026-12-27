import XCTest
@testable import BobPhone

/// Every outside entrance opens its page (`PhoneLanding`, the one table).
final class PhoneLandingTests: XCTestCase {
    private typealias Spot = PhoneLanding.Spot
    private let sections = Set(MenuSection.allCases.map(\.rawValue))

    private func link(_ word: String) -> Spot? { PhoneLanding.link(word, sections: sections) }

    private func place(_ tab: String, _ section: String = "", _ push: String = "",
                       _ host: String = "") -> Spot {
        PhoneLanding.place(tab: tab, section: section, push: push, menuHost: host,
                           sections: sections)
    }

    func testEachWordLandsOnItsPage() {
        for word in ["dashboard", "needs", "review"] {
            XCTAssertEqual(link(word), Spot(tab: "dashboard"), word)
        }
        XCTAssertEqual(link("chief"), Spot(tab: "chief"))
        XCTAssertEqual(link("board"), Spot(tab: "board"))
        XCTAssertEqual(link("search"), Spot(tab: "search"))
        XCTAssertEqual(link("worktrees"), Spot(tab: "board"))
        XCTAssertEqual(link("compose"), Spot(tab: "board", composer: true))
        XCTAssertEqual(link("fleet"), Spot(tab: "fleet"))
        XCTAssertEqual(link("usage"), Spot(tab: "dashboard", usage: true))
        XCTAssertEqual(link("menu"), Spot(tab: "dashboard", menu: true))
        XCTAssertEqual(link("comm"), Spot(tab: "fleet", agents: "comm"))
        XCTAssertEqual(link("catchup"), Spot(tab: "fleet", agents: "catchup"))
        XCTAssertNil(link("nonsense"))
        XCTAssertNil(link(""))
    }

    /// A word with no row fails: every tab, section and push route has one.
    func testEveryKnownWordHasARow() {
        for tab in PhoneTab.allCases { XCTAssertNotNil(link(tab.rawValue), tab.rawValue) }
        for section in MenuSection.allCases {
            let spot = link(section.rawValue)
            XCTAssertNotNil(spot, section.rawValue)
            if section == .comm {
                // The leads left the Menu for Agents.
                XCTAssertEqual(spot, Spot(tab: "fleet", agents: "comm"))
            } else if section == .terminals {
                XCTAssertEqual(spot, Spot(tab: "fleet", agents: "terminals"))
            } else if section != .fleet && section != .usage && section != .scouting
                && PhoneLanding.moved(section.rawValue) == nil {
                XCTAssertEqual(spot, Spot(tab: nil, menu: true, section: section.rawValue))
            }
        }
        for word in PushRoute.words { XCTAssertNotNil(link(word), word) }
    }

    /// Every old Menu tile and its home. A `MenuSection` this table does not
    /// name fails, so a word without a home cannot ship.
    func testEveryOldTileHasAHome() {
        let mac: (String) -> Spot = { Spot(tab: nil, menu: true, section: "yourMac", part: $0) }
        let page: (String) -> Spot = { Spot(tab: nil, menu: true, section: $0) }
        let homes: [MenuSection: Spot] = [
            .accounts: mac(""), .rebuild: mac(""),
            .maintenance: mac("maintenance"), .flags: mac("advanced"),
            .history: page("history"), .magpie: page("magpie"), .checks: page("checks"),
            .plans: page("plans"), .autopilot: page("autopilot"), .files: page("files"),
            .scouting: Spot(tab: nil, menu: true, section: "plans", part: "reports"),
            .designSystem: page("designSystem"),
            .fleet: Spot(tab: "fleet"), .usage: Spot(tab: "dashboard", usage: true),
            .terminals: Spot(tab: "fleet", agents: "terminals"), .map: page("map"),
            .comm: Spot(tab: "fleet", agents: "comm"),
            .yourMac: page("yourMac"),
        ]
        for section in MenuSection.allCases {
            XCTAssertEqual(link(section.rawValue), homes[section], section.rawValue)
        }
    }

    /// A place saved by an older build with one of the four old pages.
    func testAnOldSavedPageLandsOnYourMac() {
        for (old, part) in [("accounts", ""), ("rebuild", ""),
                            ("maintenance", "maintenance"), ("flags", "advanced")] {
            XCTAssertEqual(place("menu", old, "", "board"),
                           Spot(tab: "board", menu: true, section: "yourMac", part: part), old)
        }
    }

    /// An older build does not know `yourMac`: it opens the Menu.
    func testAnOlderBuildOpensTheMenuForYourMac() {
        let older = sections.subtracting(["yourMac"])
        XCTAssertEqual(PhoneLanding.place(tab: "menu", section: "yourMac", push: "",
                                          menuHost: "board", sections: older),
                       Spot(tab: "board", menu: true))
    }

    /// The buzz "Scout report ready" opens the reports, in the Library.
    func testTheScoutingLinkOpensTheReports() {
        XCTAssertEqual(link("scouting"),
                       Spot(tab: nil, menu: true, section: "plans", part: "reports"))
    }

    /// The links the widgets, controls and Lock Screen card build, each with
    /// its `from=` tag.
    func testEveryOutsideLinkHasARow() throws {
        let links: [URL] = [
            FleetLinks.chiefTalkURL, FleetLinks.chiefTalkWidgetURL, FleetLinks.chiefQueueURL,
            FleetLinks.needsYouURL, FleetLinks.newCardURL, FleetLinks.boardURL,
            FleetLinks.fleetURL,
            try XCTUnwrap(FleetLinks.agent("s-1", from: .liveActivity)),
            try XCTUnwrap(FleetLinks.review("r-1", from: .widget)),
        ]
        for url in links {
            XCTAssertNotNil(link(url.host ?? ""), url.absoluteString)
        }
    }

    func testTheSavedPlace() {
        XCTAssertEqual(place("menu", "plans", "", "board"),
                       Spot(tab: "board", menu: true, section: "plans"))
        XCTAssertEqual(place("menu", "plans"),
                       Spot(tab: "dashboard", menu: true, section: "plans"))
        XCTAssertEqual(place("menu"), Spot(tab: "dashboard", menu: true))
        XCTAssertEqual(place("menu", "fleet", "", "board"), Spot(tab: "fleet"))
        XCTAssertEqual(place("menu", "usage"), Spot(tab: "dashboard", menu: true))
        XCTAssertEqual(place("comm"), Spot(tab: "fleet", agents: "comm"))
        XCTAssertEqual(place("fleet", "comm"), Spot(tab: "fleet", agents: "comm"))
        XCTAssertEqual(place("menu", "comm", "", "board"), Spot(tab: "fleet", agents: "comm"))
        XCTAssertEqual(link("terminals"), Spot(tab: "fleet", agents: "terminals"))
        XCTAssertEqual(place("menu", "terminals", "", "board"),
                       Spot(tab: "fleet", agents: "terminals"))
        XCTAssertEqual(place("terminals"), Spot(tab: "fleet", agents: "terminals"))
        XCTAssertEqual(place("fleet", "unknown"), Spot(tab: "fleet"))
        XCTAssertEqual(place("fleet", "catchup"), Spot(tab: "fleet", agents: "catchup"))
        for tab in ["dashboard", "chief", "board", "fleet", "search"] {
            XCTAssertEqual(place(tab), Spot(tab: tab), tab)
        }
        XCTAssertEqual(place("needs"), Spot(tab: "dashboard"))
        XCTAssertEqual(place("worktrees"), Spot(tab: "board"))
        XCTAssertEqual(place(""), Spot(tab: PhoneTab.launch.rawValue))
        XCTAssertEqual(place("nonsense"), Spot(tab: PhoneTab.launch.rawValue))
    }

    func testAnOldProfilePushOpensSettingsInTheMenu() {
        XCTAssertEqual(place("board", "", "profile"),
                       Spot(tab: "board", menu: true, settings: true))
        XCTAssertEqual(place("menu", "", "profile", "chief"),
                       Spot(tab: "chief", menu: true, settings: true))
        XCTAssertEqual(place("menu", "", "profile"),
                       Spot(tab: "dashboard", menu: true, settings: true))
    }

    /// A build before this one saved the Catch up list as a sheet.
    func testTheOldSavedCatchUpSheetOpensThePage() {
        XCTAssertTrue(PhoneLanding.isCatchUpSheet(kind: "catchUp", key: "all"))
        XCTAssertFalse(PhoneLanding.isCatchUpSheet(kind: "catchUp", key: "r1"))
        XCTAssertFalse(PhoneLanding.isCatchUpSheet(kind: "card", key: "all"))
    }

    /// A draft must be stamped with a tab that has a root, or it never reopens.
    func testAComposerDraftAlwaysFindsARoot() {
        for tab in ["dashboard", "chief", "board", "fleet"] {
            XCTAssertEqual(PhoneLanding.composerTab(tab), tab)
        }
        for tab in ["menu", "comm", "search", "plans", "", "nonsense"] {
            XCTAssertEqual(PhoneLanding.composerTab(tab), "dashboard", tab)
        }
    }
}
