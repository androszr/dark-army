import XCTest
@testable import BobPanel

final class LeadFactsTests: XCTestCase {
    private func snapshot(tabs: [[String: Any]] = [], mainName: String = "",
                          cards: [[String: Any]] = []) throws -> Snapshot {
        try AskFixtures.snapshot {
            $0["agents"] = ["running": [
                ["session_id": "m", "nickname": "Alpha"],
                ["session_id": "t2", "nickname": "Bravo"],
                ["session_id": "t3", "nickname": ""],
                ["session_id": "s", "nickname": "Vex"]]]
            $0["mission"] = ["available": true, "alive": true, "session_id": "m",
                             "main_name": mainName, "tabs": tabs]
            $0["board"] = ["cards": cards]
        }
    }

    private func tab(_ id: String, _ session: String, name: String = "",
                     alive: Bool = true, support: Bool = false) -> [String: Any] {
        ["id": id, "session_id": session, "name": name, "alive": alive, "support": support]
    }

    func testEachComparisonInTurnAndAnyCase() throws {
        let picture = try snapshot(tabs: [tab("2", "t2", name: "Release desk"),
                                          tab("3", "t3")], mainName: "Front")
        XCTAssertEqual(LeadFacts.leads(in: picture).map(\.tab), ["main", "2", "3"])
        XCTAssertEqual(LeadFacts.lead(for: "alpha", in: picture)?.tab, "main")
        XCTAssertEqual(LeadFacts.lead(for: "release DESK", in: picture)?.tab, "2")
        XCTAssertEqual(LeadFacts.lead(for: "Front", in: picture)?.tab, "main")
        XCTAssertEqual(LeadFacts.lead(for: "tab 3", in: picture)?.tab, "3")
        XCTAssertEqual(LeadFacts.lead(for: "Main tab", in: picture)?.tab, "main")
        XCTAssertNil(LeadFacts.lead(for: "", in: picture))
        XCTAssertNil(LeadFacts.lead(for: "Nobody", in: picture))
        XCTAssertEqual(LeadFacts.name(session: "t2", in: picture), "Bravo")
        XCTAssertEqual(LeadFacts.name(session: "s", in: picture), "")
    }

    func testTwoMatchesAClosedTabAndASupportTabNameNobody() throws {
        let twice = try snapshot(tabs: [tab("2", "t2", name: "Desk"),
                                        tab("3", "t3", name: "Desk")])
        XCTAssertNil(LeadFacts.lead(for: "Desk", in: twice))
        let closed = try snapshot(tabs: [tab("2", "t2", alive: false)])
        XCTAssertNil(LeadFacts.lead(for: "Bravo", in: closed))
        let support = try snapshot(tabs: [tab("2", "t2", support: true)])
        XCTAssertNil(LeadFacts.lead(for: "Bravo", in: support))
    }

    func testProjectsMostCardsFirstAndTheLine() throws {
        let cards: [[String: Any]] = ["pocket", "magpie", "magpie", "inkwell"]
            .enumerated().map {
                ["id": "c\($0.offset)", "project": $0.element, "lead_label": "Alpha"]
            }
        let picture = try snapshot(cards: cards)
        let lead = try XCTUnwrap(LeadFacts.leads(in: picture).first)
        XCTAssertEqual(LeadFacts.projects(of: lead, in: picture),
                       ["magpie", "inkwell", "pocket"])
        XCTAssertEqual(LeadFacts.projectsLine([]), "")
        XCTAssertEqual(LeadFacts.projectsLine(["a"]), "a")
        XCTAssertEqual(LeadFacts.projectsLine(["a", "b"]), "a + b")
        XCTAssertEqual(LeadFacts.projectsLine(["a", "b", "c"]), "3 projects")
    }
}
