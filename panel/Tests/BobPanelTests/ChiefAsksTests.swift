import XCTest
@testable import BobPanel

final class ChiefAsksTests: XCTestCase {
    private func section(_ json: String) throws -> MissionSection {
        try JSONDecoder().decode(MissionSection.self, from: Data(json.utf8))
    }

    func testAnAbsentKeyIsAnEmptyQueue() throws {
        XCTAssertEqual(try section(#"{"available": true}"#).chiefAsks, [])
    }

    func testTheQueueDecodesAndAMalformedEntryIsSkipped() throws {
        let s = try section(#"""
            {"available": true, "chief_asks": [
              {"id": "a1", "who": "Lead Agents (main tab)", "question": "Ship it?",
               "options": [{"label": "Yes", "detail": "now"}, {"detail": "no label"}, 7],
               "at": 5.0},
              {"id": "", "question": "no id"},
              "garbage",
              {"id": "b2", "who": "Support Agents", "question": "Which?"}]}
            """#)
        XCTAssertEqual(s.chiefAsks.map(\.id), ["a1", "b2"])
        XCTAssertEqual(s.chiefAsks[0].options, [ChiefAsk.Option(label: "Yes", detail: "now")])
        XCTAssertEqual(s.chiefAsks[1].options, [])
    }

    func testWhatTheWorkWasAboutDecodesAndIsEmptyFromAnOlderDaemon() throws {
        let s = try section(#"""
            {"available": true, "chief_asks": [
              {"id": "a1", "who": "Lead Agents", "question": "Push?",
               "about": "Put an icon in the Chief Agent banner."},
              {"id": "b2", "who": "Lead Agents", "question": "Ship?"}]}
            """#)
        XCTAssertEqual(s.chiefAsks.map(\.about),
                       ["Put an icon in the Chief Agent banner.", ""])
    }

    func testTheWordsTypedForTheChief() {
        let ask = ChiefAsk(id: "a1", who: "Lead Agents (main tab)", question: "Ship it?")
        XCTAssertEqual(ChiefAsks.answer(ask, "Yes"),
                       "Answer to Lead Agents (main tab)'s question \"Ship it?\": Yes")
        XCTAssertEqual(PanelView.Tab.primary.last, .chief)
    }
}
