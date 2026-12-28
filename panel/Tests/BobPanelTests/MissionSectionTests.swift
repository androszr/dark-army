import XCTest
@testable import BobPanel

/// The `mission` section decodes tolerantly: absent is `available == false`,
/// a section with only `available` defaults the rest, and a stub row
/// carries nothing but its id.
final class MissionSectionTests: XCTestCase {
    func testAnAbsentSectionIsNotAvailableAndIsCarried() throws {
        let snap = try JSONDecoder().decode(
            Snapshot.self, from: Data(#"{"generated_at": 1}"#.utf8))
        XCTAssertFalse(snap.mission.available)
        XCTAssertFalse(snap.mission.alive)
        XCTAssertEqual(snap.mission.sessionId, "")
        XCTAssertTrue(snap.carried.contains(.mission))
    }

    func testASectionWithOnlyAvailableDefaultsTheRest() throws {
        let snap = try JSONDecoder().decode(Snapshot.self, from: Data(
            #"{"generated_at": 1, "mission": {"available": true}}"#.utf8))
        XCTAssertTrue(snap.mission.available)
        XCTAssertFalse(snap.mission.alive)
        XCTAssertFalse(snap.mission.exited)
        XCTAssertEqual(snap.mission.sessionId, "")
        XCTAssertEqual(snap.mission.root, "")
        XCTAssertEqual(snap.mission.openedAt, 0)
        XCTAssertFalse(snap.carried.contains(.mission))
    }

    func testAFullSectionDecodesEveryKey() throws {
        let section = try JSONDecoder().decode(MissionSection.self, from: Data(#"""
        {"available": true, "alive": true, "exited": false,
         "session_id": "s-1", "root": "/a/dark-army",
         "name": "Lead Agents", "opened_at": 12.5, "future": 1}
        """#.utf8))
        XCTAssertEqual(section, MissionSection(
            available: true, alive: true, exited: false, sessionId: "s-1",
            root: "/a/dark-army", name: "Lead Agents", openedAt: 12.5))
    }

    func testAStubAgentCarriesOnlyItsId() {
        let stub = Agent.stub(sessionId: "s-1")
        XCTAssertEqual(stub.sessionId, "s-1")
        XCTAssertEqual(stub.nickname, "")
        XCTAssertEqual(stub.lastText, "")
        XCTAssertFalse(stub.ownTerminal)
    }

    @MainActor
    func testTheStatusWordAndTheGates() async {
        XCTAssertEqual(CommRules.status(available: false, alive: false, exited: false,
                                        sessionId: "", rowState: ""), "older Mac")
        XCTAssertEqual(CommRules.status(available: true, alive: false, exited: false,
                                        sessionId: "", rowState: ""), "off")
        XCTAssertEqual(CommRules.status(available: true, alive: false, exited: true,
                                        sessionId: "s", rowState: ""), "ended")
        XCTAssertEqual(CommRules.status(available: true, alive: true, exited: false,
                                        sessionId: "", rowState: ""), "starting")
        XCTAssertEqual(CommRules.status(available: true, alive: true, exited: false,
                                        sessionId: "s", rowState: "running"), "thinking")
        XCTAssertEqual(CommRules.status(available: true, alive: true, exited: false,
                                        sessionId: "s", rowState: "sleeping"), "ready")
        XCTAssertTrue(CommRules.canAsk(status: "ready"))
        XCTAssertFalse(CommRules.canAsk(status: "starting"))
        XCTAssertTrue(CommRules.showsEnd(status: "starting"))
        XCTAssertFalse(CommRules.showsEnd(status: "off"))
        // Main's own chat alone offers End; it asks, and only the answer
        // sends, once however often it is pressed. A refusal is kept to draw.
        XCTAssertTrue(LeadEnding.offers(extra: nil, status: "thinking"))
        XCTAssertFalse(LeadEnding.offers(extra: nil, status: "ended"))
        XCTAssertFalse(LeadEnding.offers(extra: MissionTab(), status: "ready"))
        let ending = LeadEnding()
        var sent = 0
        let ask = ending.question {
            sent += 1
            await Task.yield()
            return ActionResult(ok: false, detail: "It is still running.")
        }
        await Task.yield()
        XCTAssertEqual(sent, 0, "asking, and Cancel, send nothing")
        XCTAssertEqual([ask.title, ask.act, ask.keep], ["End Lead Agents?", "End", "Cancel"])
        ask.perform()
        ask.perform()
        for _ in 0..<50 where ending.refusal.isEmpty { await Task.yield() }
        XCTAssertEqual(sent, 1)
        XCTAssertEqual(ending.refusal, "It is still running.")
        XCTAssertEqual(CommRules.line(from: "a\n\nb  c"), "a b c")
        XCTAssertEqual(CommRules.line(from: "   "), "")
        XCTAssertEqual(CommRules.line(from: String(repeating: "x", count: 2001)).count, 2000)
    }
}
