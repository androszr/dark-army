import XCTest
@testable import BobPanel

/// Where a face on the Map sends a press (`FleetMapPress`): every Lead
/// Agents face, the main tab's included, opens its own tab; a card agent
/// is a plain row.
final class FleetMapPressTests: XCTestCase {
    private func mission(chief: String = "", support: String = "",
                         main: String = "", extra: [String] = []) -> MissionSection {
        var m = MissionSection(available: true, alive: true, sessionId: main)
        var tabs: [MissionTab] = []
        if !chief.isEmpty { tabs.append(MissionTab(id: "t-chief", sessionId: chief, alive: true, chief: true)) }
        if !support.isEmpty { tabs.append(MissionTab(id: "t-support", sessionId: support, alive: true, support: true)) }
        for (i, sid) in extra.enumerated() { tabs.append(MissionTab(id: "t\(i)", sessionId: sid, alive: true)) }
        m.tabs = tabs
        return m
    }

    private func target(_ sid: String, _ m: MissionSection,
                        origin: String = "mission") -> FleetMapPress.Target {
        FleetMapPress.target(sessionId: sid, originBy: origin, mission: m)
    }

    private var full: MissionSection {
        mission(chief: "c", support: "s", main: "m", extra: ["b", "ch", "d"])
    }

    func testMainLeadOpensTheMainTab() {
        XCTAssertEqual(target("m", full), .missionTab(""))
    }

    func testEachExtraLeadOpensItsOwnTab() {
        XCTAssertEqual(target("b", full), .missionTab("t0"))
        XCTAssertEqual(target("ch", full), .missionTab("t1"))
        XCTAssertEqual(target("d", full), .missionTab("t2"))
    }

    func testChiefAndSupportOpenTheirTabs() {
        XCTAssertEqual(target("c", full), .missionTab("t-chief"))
        XCTAssertEqual(target("s", full), .missionTab("t-support"))
    }

    func testMainLeadAfterAClearOpensTheMainTab() {
        let m = mission(chief: "c", support: "s", main: "m2", extra: ["b", "ch", "d"])
        XCTAssertEqual(target("m2", m), .missionTab(""))
        // The predecessor is not drawn, so no press can reach it.
        let rows = ["m", "m2"]
        let drawn = FleetMap.mapRows(rows, sessionId: { $0 }, originBy: { _ in "mission" }, mission: m)
        XCTAssertEqual(drawn, ["m2"])
    }

    func testExtraLeadAfterAClearOpensItsTab() {
        let m = mission(chief: "c", support: "s", main: "m", extra: ["b2", "ch", "d"])
        XCTAssertEqual(target("b2", m), .missionTab("t0"))
    }

    func testCardAgentIsARow() {
        XCTAssertEqual(target("p1", full, origin: "card-start"), .row)
    }

    func testOlderMacWithNoSectionSendsAStampedRowToMain() {
        XCTAssertEqual(target("x", MissionSection()), .missionTab(""))
        XCTAssertEqual(target("x", MissionSection(), origin: ""), .row)
    }

    /// A finished face is pressed like a busy one: `PanelView.isMission` asks
    /// this target, so every tier the Map now keeps must resolve to its tab.
    func testAFinishedLeadAndChiefResolveToTheirTabs() throws {
        let m = full
        let rows = ["m", "b", "c", "p1"]
        let drawn = FleetMap.mapRows(rows, sessionId: { $0 }, originBy: { _ in "mission" },
                                     category: { _ in BobPanel.Category.finished }, mission: m)
        XCTAssertEqual(drawn, ["m", "b", "c"])
        XCTAssertEqual(target("b", m), .missionTab("t0"))
        XCTAssertEqual(target("c", m), .missionTab("t-chief"))
        XCTAssertEqual(target("m", m), .missionTab(""))
        XCTAssertEqual(target("p1", m, origin: "card-start"), .row)
    }

    func testTabWord() {
        XCTAssertEqual(FleetMapPress.tabWord(.missionTab("")), "main")
        XCTAssertEqual(FleetMapPress.tabWord(.missionTab("t0")), "extra")
        XCTAssertEqual(FleetMapPress.tabWord(.row), "none")
    }
}
