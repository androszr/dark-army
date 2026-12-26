import XCTest
@testable import BobPhone

/// The Delivery Lead on the phone (`docs/delivery-lead.md`): its section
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
}
