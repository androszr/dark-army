import XCTest
@testable import BobPhone

/// Who is open stays on the Map: the shared rule (`FleetMap`, byte-equal with
/// the panel's, the same table as `FleetMapRulesTests`) as the phone runs it,
/// and the phone's one call site, `FleetMapScreen.rows`.
@MainActor
final class FleetMapOpenTabsTests: XCTestCase {
    private struct OpenRow {
        var id: String
        var category: BobPhone.Category
        var origin = "mission"
    }

    private func open(_ json: String) throws -> MissionSection {
        try JSONDecoder().decode(MissionSection.self, from: Data(json.utf8))
    }

    /// The main tab `m`, the Chief `c`, an extra Lead `l`, a Support Agent `s`.
    private var everyTab: String {
        #"{"available":true,"alive":true,"session_id":"m","tabs":["#
            + #"{"id":"tc","session_id":"c","alive":true,"chief":true},"#
            + #"{"id":"tl","session_id":"l","alive":true},"#
            + #"{"id":"ts","session_id":"s","alive":true,"support":true}]}"#
    }

    private func drawn(_ rows: [OpenRow], _ mission: MissionSection) -> [String] {
        FleetMap.mapRows(rows, sessionId: { $0.id }, originBy: { $0.origin },
                         category: { $0.category }, mission: mission).map(\.id)
    }

    func testAChiefFinishedWithAnOpenTabIsDrawnAndTheTierIsNotEmpty() throws {
        let m = try open(everyTab)
        XCTAssertEqual(drawn([OpenRow(id: "c", category: .finished)], m), ["c"])
        XCTAssertEqual(FleetMap.emptyTierWords(.chief, mission: m), "chief agent · open")
    }

    func testFinishedLeadsAndSupportWithOpenTabsAreDrawn() throws {
        let m = try open(everyTab)
        let rows = ["m", "l", "s"].map { OpenRow(id: $0, category: .finished) }
        XCTAssertEqual(drawn(rows, m), ["m", "l", "s"])
        XCTAssertEqual(FleetMap.openTabs(.lead, mission: m), ["m", "l"])
        XCTAssertEqual(FleetMap.openTabs(.support, mission: m), ["s"])
        XCTAssertEqual(FleetMap.openTabs(.agent, mission: m), [])
    }

    func testAFinishedDeliveryLeadStaysAndIsNoLead() throws {
        let m = try open(#"{"available":true,"tabs":["#
            + #"{"id":"td","session_id":"d","alive":true,"delivery":true}]}"#)
        XCTAssertEqual(drawn([OpenRow(id: "d", category: .finished)], m), ["d"])
        XCTAssertEqual(FleetMap.openTabs(.delivery, mission: m), ["d"])
        XCTAssertEqual(FleetMap.openTabs(.lead, mission: m), [])
        XCTAssertEqual(FleetMap.emptyTierWords(.lead, mission: m), "lead agents · 1 open")
        let closed = try open(#"{"available":true,"tabs":["#
            + #"{"id":"td","session_id":"d","delivery":true}]}"#)
        XCTAssertEqual(drawn([OpenRow(id: "d", category: .finished)], closed), [])
        XCTAssertEqual(FleetMap.emptyTierWords(.lead, mission: closed), "lead agents · none open")
    }

    func testScoutsTabIsNoLead() throws {
        let m = try open(#"{"available":true,"tabs":["#
            + #"{"id":"tx","session_id":"x","alive":true,"scout":true}]}"#)
        XCTAssertEqual(FleetMap.openTabs(.lead, mission: m), [])
        XCTAssertEqual(FleetMap.emptyTierWords(.lead, mission: m), "lead agents · none open")
        XCTAssertEqual(drawn([OpenRow(id: "x", category: .finished)], m), [])
        XCTAssertEqual(drawn([OpenRow(id: "x", category: .running)], m), ["x"])
    }

    func testAClosedTabIsNotDrawnAndReadsNotOpen() throws {
        let gone = try open(#"{"available":true,"tabs":[]}"#)
        let dead = try open(#"{"available":true,"tabs":["#
            + #"{"id":"tc","session_id":"c","chief":true},{"id":"tl","session_id":"l"}]}"#)
        let exited = try open(#"{"available":true,"alive":true,"exited":true,"session_id":"m"}"#)
        for (m, sid) in [(gone, "c"), (gone, "l"), (dead, "c"), (dead, "l"), (exited, "m")] {
            XCTAssertEqual(drawn([OpenRow(id: sid, category: .finished)], m), [], sid)
            XCTAssertEqual(FleetMap.emptyTierWords(.chief, mission: m), "chief agent · not open")
            XCTAssertEqual(FleetMap.emptyTierWords(.lead, mission: m), "lead agents · none open")
        }
    }

    func testAnOpenTabWithNoRowReadsOpen() throws {
        let m = try open(#"{"available":true,"alive":true,"tabs":["#
            + #"{"id":"tc","alive":true,"chief":true},{"id":"ts","alive":true,"support":true}]}"#)
        XCTAssertEqual(FleetMap.emptyTierWords(.chief, mission: m), "chief agent · open")
        XCTAssertEqual(FleetMap.emptyTierWords(.lead, mission: m), "lead agents · 2 open")
    }

    func testPredecessorsCardAgentsAndAbandonedRowsStayOff() throws {
        let m = try open(everyTab)
        XCTAssertEqual(drawn([OpenRow(id: "c0", category: .finished),
                              OpenRow(id: "p", category: .finished, origin: "card-start"),
                              OpenRow(id: "c", category: .abandoned)], m), [])
    }

    func testLiveRowsAreWhatTheFourArgumentRuleKeeps() throws {
        let rows = [OpenRow(id: "c", category: .sleeping), OpenRow(id: "old", category: .running),
                    OpenRow(id: "p", category: .waiting, origin: "card-start")]
        for m in [try open(everyTab), MissionSection()] {
            let plain = FleetMap.mapRows(rows, sessionId: { $0.id }, originBy: { $0.origin },
                                         mission: m).map(\.id)
            XCTAssertEqual(drawn(rows, m), plain)
        }
        XCTAssertEqual(drawn([OpenRow(id: "c", category: .finished)], MissionSection()), [])
    }

    func testStateWordTierNoteAndLegend() {
        XCTAssertEqual(FleetMap.stateWord(category: .finished, errors: 0), "finished")
        XCTAssertEqual(FleetMap.stateWord(category: .sleeping, errors: 0), "asleep")
        XCTAssertEqual(FleetMap.stateWord(category: .finished, errors: 2), "failing")
        XCTAssertEqual(FleetMap.stateWord(category: .waiting, errors: 0), "waiting on you")
        XCTAssertEqual(FleetMap.tierNote(category: .finished, station: "Files"), "Files")
        XCTAssertEqual(FleetMap.tierNote(category: .finished, station: ""), "finished")
        XCTAssertEqual(FleetMap.tierNote(category: .sleeping, station: ""), "")
        XCTAssertEqual(FleetMap.legendStates.map(FleetMap.ringWord),
                       ["working", "waiting on you", "failing", "resting"])
    }

    func testTheScreenKeepsAFinishedChiefsRow() throws {
        let agents = try JSONDecoder().decode(Agents.self, from: Data(
            (#"{"finished":[{"session_id":"c","origin_by":"mission"},"#
             + #"{"session_id":"p"}]}"#).utf8))
        let rows = FleetMapScreen.rows(agents: agents, mission: try open(everyTab))
        XCTAssertEqual(rows.map(\.agent.sessionId), ["c"])
        XCTAssertEqual(rows.map(\.category), [.finished])
    }
}
