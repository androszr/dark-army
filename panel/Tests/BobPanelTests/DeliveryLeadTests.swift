import XCTest
@testable import BobPanel

/// The Delivery Agent on the Mac (`docs/delivery-lead.md`): its own place and
/// strip, never counted as a Lead, and a section that decodes tolerantly.
final class DeliveryLeadTests: XCTestCase {
    private var mission: MissionSection {
        var section = MissionSection(sessionId: "mc")
        section.tabs = [MissionTab(id: "t1", sessionId: "lead", alive: true),
                        MissionTab(id: "t2", sessionId: "bob", alive: true, chief: true),
                        MissionTab(id: "t3", sessionId: "del", alive: true, delivery: true)]
        return section
    }

    func testTheSectionDecodesEmptyFullAndAbsent() throws {
        XCTAssertEqual(try JSONDecoder().decode(FactorySection.self, from: Data("{}".utf8)),
                       FactorySection())
        let full = try JSONDecoder().decode(FactorySection.self, from: Data("""
        {"available": true, "open": true, "landing": false,
         "stations": [{"id": "tests", "label": "Tests", "line": "24 min wait",
                       "count": 3, "available": true, "worst": true}, {}],
         "fixes": [{"id": "fix-1", "title": "Shorter queue", "station": "tests",
                    "line": "on main"}]}
        """.utf8))
        XCTAssertTrue(full.available)
        XCTAssertEqual(full.stations.map(\.worst), [true, false])
        XCTAssertEqual(full.fixes.first?.title, "Shorter queue")
        let snap = try JSONDecoder().decode(Snapshot.self, from: Data("{}".utf8))
        XCTAssertTrue(snap.carried.contains(.factory))
        var held = Snapshot()
        held.factory = full
        var next = snap
        DaemonClient.copy(.factory, from: held, into: &next)
        XCTAssertEqual(next.factory, full)
    }

    func testAnOlderMacsTabIsNotTheDeliveryLeads() throws {
        let old = try JSONDecoder().decode(MissionTab.self, from: Data(
            #"{"id":"t9","session_id":"s","alive":true}"#.utf8))
        XCTAssertFalse(old.delivery)
        let new = try JSONDecoder().decode(MissionTab.self, from: Data(
            #"{"id":"t9","session_id":"s","alive":true,"delivery":true}"#.utf8))
        XCTAssertTrue(new.delivery)
    }

    func testItCountsOnItsOwnRowAndKeepsItsOwnStrip() throws {
        let rows = try ["mc", "lead", "bob", "del", "work"].map { id in
            try JSONDecoder().decode(Agent.self, from: Data(
                #"{"session_id":"\#(id)","project":"dark-army"}"#.utf8))
        }
        let split = ProjectRailRules.split(rows, mission: mission)
        XCTAssertEqual(split.delivery, 1)
        XCTAssertEqual(split.chief, 1)
        XCTAssertEqual(split.mission, 2)
        XCTAssertEqual(split.projects, ["dark-army"])
        XCTAssertEqual(ProjectRailRules.deliveryTab(in: mission)?.id, "t3")
        XCTAssertEqual(ProjectRailRules.stripIds(selected: "t3", mission: mission), ["t3"])
        XCTAssertEqual(ProjectRailRules.stripIds(selected: "t1", mission: mission), ["", "t1"])
    }

    @MainActor
    func testItsPlaceShowsItsTabAndLeadsNeverDo() {
        XCTAssertEqual(PanelView.missionTab(at: .delivery, chosen: "t1", lastLead: "",
                                            mission: mission), "t3")
        XCTAssertNil(PanelView.missionTab(at: .delivery, chosen: "t3", lastLead: "",
                                          mission: mission))
        XCTAssertEqual(PanelView.missionTab(at: .leads, chosen: "t3", lastLead: "t1",
                                            mission: mission), "t1")
        // It is never listed as a Lead.
        XCTAssertEqual(LeadTabs.leads(mission: mission).map(\.tabId), ["main", "t1"])
        XCTAssertEqual(FleetMap.role(sessionId: "del", originBy: "mission", mission: mission),
                       .delivery)
    }

    func testItsSwitchIsOffUntilTheDaemonSaysOtherwise() {
        XCTAssertFalse(DaemonClient.Settings().factoryFixes)
        XCTAssertFalse(DaemonClient.Settings().deployRepairs)
    }
}
