import XCTest
@testable import BobPanel

final class ScoutPlaceTests: XCTestCase {
    private var mission: MissionSection {
        var out = MissionSection()
        out.sessionId = "main"
        out.tabs = [MissionTab(id: "t1", sessionId: "lead", alive: true),
                    MissionTab(id: "t2", sessionId: "sc", alive: true, scout: true)]
        return out
    }

    func testHisTabIsNeverALeads() {
        XCTAssertEqual(ProjectRailRules.scoutTab(in: mission)?.id, "t2")
        XCTAssertTrue(ProjectRailRules.isScout("t2", mission: mission))
        XCTAssertFalse(ProjectRailRules.isScout("t1", mission: mission))
        XCTAssertEqual(ProjectRailRules.stripIds(selected: "", mission: mission), ["", "t1"])
        XCTAssertEqual(ProjectRailRules.stripIds(selected: "t2", mission: mission), ["t2"])
        XCTAssertEqual(ChiefTeamRules.leads(mission: mission).map(\.sessionId), ["main", "lead"])
        XCTAssertEqual(FleetMap.role(sessionId: "sc", originBy: "mission", mission: mission),
                       .agent)
    }

    func testArrivingTurnsToHisTabAndLeavingTurnsBack() {
        XCTAssertEqual(PanelView.missionTab(at: .scout, chosen: "t1", lastLead: "t1",
                                            mission: mission), "t2")
        XCTAssertNil(PanelView.missionTab(at: .scout, chosen: "t2", lastLead: "",
                                          mission: mission))
        XCTAssertEqual(PanelView.missionTab(at: .leads, chosen: "t2", lastLead: "t1",
                                            mission: mission), "t1")
    }

    func testTheListAndTheChatStandTogetherOnlyWhenBothFit() {
        XCTAssertFalse(ScoutLayout.bothFit(ScoutLayout.chatMin + ScoutLayout.ideasMin))
        for width in stride(from: CGFloat(841), through: 2_400, by: 97) {
            XCTAssertTrue(ScoutLayout.bothFit(width))
            XCTAssertGreaterThanOrEqual(ScoutLayout.ideas(width), ScoutLayout.ideasMin)
            XCTAssertGreaterThanOrEqual(width - 1 - ScoutLayout.ideas(width), ScoutLayout.chatMin)
        }
    }

    func testAnOlderMacsListStillDecodes() throws {
        let old = try JSONDecoder().decode(ScoutingList.self, from: Data(#"{"available":true}"#.utf8))
        XCTAssertFalse(old.scout.supported)
        let new = try JSONDecoder().decode(ScoutingList.self, from: Data(
            #"{"available":true,"scout":{"supported":true,"on":true,"hour":8,"line":"x","sources":[{"id":"a"}]}}"#.utf8))
        XCTAssertTrue(new.scout.on)
        XCTAssertFalse(new.scout.orders)
        XCTAssertEqual(new.scout.hour, 8)
        XCTAssertEqual(new.scout.sources.map(\.id), ["a"])
    }
}
