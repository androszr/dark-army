import XCTest
@testable import BobPanel

/// Every row Settings had before the nine sections has exactly one home in
/// them. The list is `SettingsRowsFixture`, written off the old window.
final class SettingsHomesTests: XCTestCase {

    private func placed(_ tree: [SettingsRow]) -> [String] {
        SettingsHomes.pages(tree).flatMap { $0.groups.flatMap { $0.entries.map(\.id) } }
    }

    func testEveryRowOfEveryInventoryHasExactlyOneHome() {
        for (name, tree) in SettingsInventories.all() {
            let expected = SettingsMenuModel.structureIds(tree)
                .filter { !$0.hasPrefix("divider:") }
            let landed = placed(tree)
            XCTAssertEqual(landed.sorted(), expected.sorted(), name)
            XCTAssertEqual(Set(landed).count, landed.count, "\(name): a row landed twice")
        }
    }

    func testEveryRowOfTheOldWindowIsStillPlaced() {
        let now = Dictionary(uniqueKeysWithValues: SettingsInventories.all())
        XCTAssertFalse(SettingsRowsFixture.all.isEmpty)
        for (name, rows) in SettingsRowsFixture.all {
            let landed = Set(placed(now[name] ?? []))
            for row in rows {
                XCTAssertTrue(landed.contains(row.id), "\(name): \(row.id) has no home")
            }
        }
    }

    func testNoHomeIsEmptyWithEveryRowAtOnce() {
        let tree = SettingsInventories.everything()
        let pages = SettingsHomes.pages(tree)
        XCTAssertEqual(pages.map(\.id), SettingsSectionID.allCases)
        let drawn = pages.flatMap { page in page.groups.map { "\(page.title)/\($0.title)" } }
        XCTAssertEqual(drawn, [
            "General/Look", "General/Notifications", "General/Chats and terminals",
            "General/Voice", "General/Privacy",
            "Board/Starting", "Board/While agents work", "Board/Finishing",
            "Board/How the board looks",
            "Accounts/Which account", "Accounts/Your accounts",
            "Models/", "Models/Local models", "Models/Model router",
            "Projects/",
            "Devices/Paired", "Devices/On this Wi-Fi", "Devices/Away from home",
            "Security/Refused tries",
            "This Mac/Dark Army on this Mac", "This Mac/Night maintenance", "This Mac/Stop",
            "Advanced/Repairs", "Advanced/Temporary folders", "Advanced/Pilot lessons",
            "Advanced/Developer tools",
        ])
    }

    func testTheNineSectionsInOrder() {
        XCTAssertEqual(SettingsSectionID.allCases.map(\.title),
                       ["General", "Board", "Accounts", "Models", "Projects", "Devices",
                        "Security", "This Mac", "Advanced"])
        XCTAssertEqual(SettingsSectionID.allCases.map(\.keyDigit), Array(1...9))
    }

    func testAnOldSectionWordStillLandsSomewhere() {
        XCTAssertEqual(SettingsHomes.landing("sessions"), .board)
        XCTAssertEqual(SettingsHomes.landing("pilotLessons"), .advanced)
        XCTAssertEqual(SettingsHomes.landingPage("pilotLessons"),
                       SettingsHomes.pilotLessonsRowId)
        XCTAssertNil(SettingsHomes.landingPage("sessions"))
        XCTAssertEqual(SettingsHomes.landing("thisMac"), .thisMac)
        XCTAssertNil(SettingsHomes.landing("footer"))
    }

    func testStopRestartAndRebuildSitOnThisMac() {
        let page = SettingsHomes.pages(SettingsInventories.everything())
            .first { $0.id == .thisMac }!
        let ids = page.groups.flatMap { $0.entries.map(\.id) }
        for id in [SettingsMenuModel.killRowId, "send:restart", "send:quit_app",
                   "send:rebuild", "toggle:set_chief_rebuilds"] {
            XCTAssertTrue(ids.contains(id), id)
        }
    }

    /// Rows are looked up, not compared with every pattern (the inventory is
    /// placed on every snapshot), and the answer is still the longest match.
    func testALookedUpHomeIsTheLongestPatternInTheTable() {
        func scanned(_ id: String) -> SettingsHome? {
            var best: (home: SettingsHome, length: Int)?
            for home in SettingsHomes.table {
                for pattern in home.patterns
                where SettingsHomes.matches(pattern, id) && pattern.count > (best?.length ?? 0) {
                    best = (home, pattern.count)
                }
            }
            return best?.home
        }
        let patterns = SettingsHomes.table.flatMap(\.patterns)
        XCTAssertEqual(Set(patterns).count, patterns.count, "a pattern with two homes")
        let ids = SettingsInventories.all().flatMap { SettingsMenuModel.structureIds($0.1) }
            + patterns + ["info:account:a:b:c", "submenu:project:", "nothing", ":", ""]
        for id in ids where !id.hasPrefix("submenu:project:") {
            XCTAssertEqual(SettingsHomes.home(rowId: id), scanned(id), id)
        }
    }

    func testAProjectsOwnModelRowsStayWithTheProject() {
        XCTAssertEqual(SettingsHomes.home(
            rowId: "submenu:agent-models:/x",
            parents: ["submenu:projects", "submenu:project:/x"])?.section, .projects)
        XCTAssertNil(SettingsHomes.home(rowId: "toggle:set_nothing_like_it"))
    }
}
