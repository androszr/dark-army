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

    func testTheTwoWindowsHoldTheirOwnPanelAndTheOthersTheChiefs() {
        XCTAssertEqual(AgentSide(.scout)?.title, "Scouting")
        XCTAssertEqual(AgentSide(.delivery)?.title, "How the work flows")
        for place in WindowPlace.allCases where place != .scout && place != .delivery {
            XCTAssertNil(AgentSide(place), place.rawValue)
            XCTAssertEqual(AgentSide.title(at: place), "Chief Agent column")
        }
        XCTAssertEqual(FleetRailLayout.tooltip(hidden: true, at: .scout), "Show Scouting — ⌥⌘0")
        XCTAssertEqual(FleetRailLayout.tooltip(hidden: false, at: .delivery),
                       "Hide How the work flows — ⌥⌘0")
        XCTAssertEqual(FleetRailLayout.tooltip(hidden: false, at: .board),
                       "Hide the Chief Agent column — ⌥⌘0")
    }

    @MainActor
    func testAPressThatNamesScoutingOpensThePanelAndNeverClosesIt() {
        let nav = WindowNav()
        nav.column = ChiefColumnState()
        nav.go(.scout)
        XCTAssertFalse(nav.column.shown(.scout, overlay: true))
        nav.openColumn(overlay: true)
        nav.openColumn(overlay: true)
        XCTAssertTrue(nav.column.shown(.scout, overlay: true))
        XCTAssertEqual(nav.column.written, [], "a floating panel leaves the choice alone")
    }

    func testScoutingIsTheScreenOnlyWhileItIsShown() {
        func screen(_ shown: Bool) -> PanelScreen {
            PanelUsageRules.screen(dashboardOpen: false, pane: .terminals, detailTab: .details,
                                   terminalsMission: true, terminalsGit: false, scout: shown)
        }
        XCTAssertEqual(screen(true), .scouting)
        XCTAssertEqual(screen(false), .comm)
    }

    func testComingToTheScoutAgentIsOneVisit() {
        XCTAssertTrue(AgentSide.visits(.scout, from: .chief))
        XCTAssertTrue(AgentSide.visits(.scout, from: .delivery))
        XCTAssertFalse(AgentSide.visits(.scout, from: .scout))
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
