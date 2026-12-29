import SwiftUI
import XCTest
@testable import BobPhone

/// The Scout Agent's and the Delivery Agent's own pages (`StandingAgent`).
final class StandingAgentTests: XCTestCase {
    private func snapshot(_ tabs: String, writable: Bool = true) throws -> Snapshot {
        try JSONDecoder().decode(Snapshot.self, from: Data("""
        {"generated_at": 1, "mission": {"available": true, "alive": true,
         "session_id": "main", "scout_line": "2 ideas today",
         "agents_writable": \(writable), "tabs": [\(tabs)]}}
        """.utf8))
    }

    private let both = #"{"id":"s1","alive":true,"scout":true,"session_id":"a"},"#
        + #"{"id":"d1","alive":true,"delivery":true,"session_id":"b"},"#
        + #"{"id":"t2","alive":true,"session_id":"c"}"#

    func testBothRowsStandLastAndNoTabIsListedTwice() throws {
        let rows = FleetView.roster(snapshot: try snapshot(both), asking: [])[.leads]
        XCTAssertEqual(rows?.map(\.key),
                       ["lead:", "lead:t2", "lead:scout-agent", "lead:delivery-lead"])
        let closed = FleetView.roster(snapshot: try snapshot(""), asking: [])[.leads]
        XCTAssertEqual(closed?.map(\.key), ["lead:", "lead:scout-agent", "lead:delivery-lead"])
        let asks = FleetView.roster(snapshot: try snapshot(both), asking: ["a"])
        XCTAssertEqual(asks[.waiting]?.map(\.leadTab), ["scout-agent"])
    }

    func testAnOlderMacKeepsTheScoutAmongTheLeads() throws {
        let old = try snapshot(both, writable: false)
        XCTAssertEqual(FleetView.roster(snapshot: old, asking: [])[.leads]?.map(\.key),
                       ["lead:", "lead:s1", "lead:t2", "lead:delivery-lead"])
        XCTAssertNil(StandingAgent.scout.tab(in: old.mission))
        XCTAssertFalse(try JSONDecoder().decode(MissionSection.self, from: Data("{}".utf8))
            .agentsWritable)
    }

    func testEachPageFollowsItsOwnTabAndPostsItsOwnVerb() throws {
        let now = try snapshot(both)
        XCTAssertEqual(StandingAgent.scout.tab(in: now.mission)?.id, "s1")
        XCTAssertEqual(StandingAgent.delivery.tab(in: now.mission)?.id, "d1")
        XCTAssertEqual(StandingAgent.scout.openAction, "scout_open")
        XCTAssertEqual(StandingAgent.delivery.openAction, "delivery_open")
        XCTAssertEqual(StandingAgent.scout.line(now), "2 ideas today")
        XCTAssertEqual(StandingAgent.scout.line(try JSONDecoder().decode(
            Snapshot.self, from: Data(#"{"generated_at":1}"#.utf8))), StandingAgent.scoutLine)
        XCTAssertEqual(PhoneScreen.sheetAgentSide.rawValue, AgentSideSheet.screen)
    }

    @MainActor
    func testACardOpenedInTheSheetGoesToTheAppsOwnTrail() {
        let router = PhoneSheetRouter()
        var handed = 0
        router.handOff = { _ in handed += 1 }
        router.show(.catchUp())
        XCTAssertEqual(handed, 1)
        XCTAssertNil(router.top)
        // The page behind reads the router as a plain value: a press that
        // opens a sheet does not redraw the chat.
        let page = Mirror(reflecting: CommView(client: PhoneClient(), selected: false))
        XCTAssertTrue(page.children.contains { $0.label == "_sheets" })
        XCTAssertFalse(page.children.contains { $0.value is EnvironmentObject<PhoneSheetRouter> })
    }
}
