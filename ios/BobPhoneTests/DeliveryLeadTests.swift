import XCTest
@testable import BobPhone

/// The Delivery Agent on the phone (`docs/delivery-lead.md`): its section
/// decodes tolerantly, is carried by a delta, and its row names the slowest
/// step.
final class DeliveryLeadTests: XCTestCase {
    private func section(_ json: String) throws -> FactorySection {
        try JSONDecoder().decode(FactorySection.self, from: Data(json.utf8))
    }

    func testTheSectionDecodesEmptyAndFull() throws {
        XCTAssertEqual(try section("{}"), FactorySection())
        let full = try section(#"{"available":true,"stations":[{"id":"tests","label":"Tests","line":"24 min wait","worst":true}],"fixes":[{"id":"fix-1","title":"Shorter queue","line":"on main"}]}"#)
        XCTAssertEqual(full.stations.first?.label, "Tests")
        XCTAssertEqual(DeliveryLead.detail(full), "Slowest: Tests. 24 min wait")
        XCTAssertEqual(DeliveryLead.detail(FactorySection()), DeliveryLead.rowLine)
        var held = Snapshot()
        held.factory = full
        var next = Snapshot()
        XCTAssertTrue(next.carry("factory", from: held))
        XCTAssertEqual(next.factory, full)
    }

    func testOnlyAMacThatSaysSoHasItsTab() throws {
        let old = try JSONDecoder().decode(MissionTab.self, from: Data(#"{"id":"t1"}"#.utf8))
        XCTAssertFalse(old.delivery)
        let new = try JSONDecoder().decode(MissionTab.self,
                                           from: Data(#"{"id":"t1","delivery":true}"#.utf8))
        XCTAssertTrue(new.delivery)
    }

    func testItsRowIsLastAmongTheLeadsAndWaitsWhenItAsks() throws {
        func roster(_ tabs: String, asking: Set<String> = []) throws
            -> [AgentsRules.Group: [AgentsRules.Member]] {
            FleetView.roster(snapshot: try JSONDecoder().decode(Snapshot.self, from: Data("""
            {"generated_at": 1, "mission": {"available": true, "alive": true,
             "session_id": "main", "tabs": [\(tabs)]}}
            """.utf8)), asking: asking)
        }
        let row = "lead:" + DeliveryLead.rowTab
        XCTAssertEqual(try roster("")[.leads]?.map(\.key), ["lead:", row])
        let open = #"{"id":"t9","alive":true,"delivery":true,"session_id":"d1"},"#
            + #"{"id":"t2","alive":true,"session_id":"s2"}"#
        XCTAssertEqual(try roster(open)[.leads]?.map(\.key), ["lead:", "lead:t2", row])
        let asks = try roster(open, asking: ["d1"])
        XCTAssertEqual(asks[.waiting]?.map(\.leadTab), [DeliveryLead.rowTab])
        XCTAssertEqual(asks[.leads]?.count, 2)
    }
}
