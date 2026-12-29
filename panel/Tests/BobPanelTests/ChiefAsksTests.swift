import XCTest
@testable import BobPanel

final class ChiefAsksTests: XCTestCase {
    private func section(_ json: String) throws -> MissionSection {
        try JSONDecoder().decode(MissionSection.self, from: Data(json.utf8))
    }

    func testAnAbsentKeyIsAnEmptyQueue() throws {
        let none = try section(#"{"available": true}"#)
        XCTAssertEqual(none.chiefAsks, [])
        XCTAssertEqual(none.chiefHeld, ChiefHeld())
        XCTAssertEqual(ChiefHeldRules.line(waiting: 0, settled: 0), "")
    }

    func testTheQueueDecodesAndAMalformedEntryIsSkipped() throws {
        let s = try section(#"""
            {"available": true, "chief_asks": [
              {"id": "a1", "who": "Lead Agents (main tab)", "question": "Ship it?",
               "options": [{"label": "Yes", "detail": "now"}, {"detail": "no label"}, 7],
               "at": 5.0},
              {"id": "", "question": "no id"},
              "garbage",
              {"id": "b2", "who": "Support Agents", "question": "Which?"}],
             "chief_held": {
              "waiting": [{"id": "h1", "who": "Lead Agents", "question": "Which folder?",
                           "at": 1.0, "until": 2.0}, {"id": ""}, 7],
              "settled": [{"who": "Lead Agents", "question": "Which?", "answer": "Docs"},
                          "garbage"]}}
            """#)
        XCTAssertEqual(s.chiefHeld.waiting.map(\.id), ["h1"])
        XCTAssertEqual(s.chiefHeld.settled.map(\.answer), ["Docs"])
        XCTAssertEqual(ChiefHeldRules.line(waiting: 1, settled: 1),
                       "1 question is with the Chief Agent")
        XCTAssertEqual(ChiefHeldRules.line(waiting: 2, settled: 0),
                       "2 questions are with the Chief Agent")
        XCTAssertEqual(ChiefHeldRules.line(waiting: 0, settled: 3),
                       "The Chief Agent settled 3 today")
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

    func testTheQueueKeysDecodeAndAbsentKeysGiveDefaults() throws {
        let s = try section(#"""
            {"available": true, "chief_asks": [
              {"id": "a1", "who": "Chief Agent", "question": "What next?",
               "lane": "next", "source": "chief", "group": "chief",
               "group_label": "Chief Agent", "group_bulk": false,
               "expires_at": 99.5, "card_id": ""},
              {"id": "c1", "who": "Card", "question": "Ship it?",
               "source": "card", "card_id": "card-9", "group_bulk": true},
              {"id": "b2", "who": "Lead", "question": "Which?"}]}
            """#)
        XCTAssertEqual(s.chiefAsks.map(\.lane), ["next", "blocking", "blocking"])
        XCTAssertEqual(s.chiefAsks.map(\.source), ["chief", "card", "delegate"])
        XCTAssertEqual(s.chiefAsks[0].groupLabel, "Chief Agent")
        XCTAssertEqual(s.chiefAsks[0].expiresAt, 99.5)
        XCTAssertEqual(s.chiefAsks[1].cardId, "card-9")
        XCTAssertTrue(s.chiefAsks[1].groupBulk)
        XCTAssertEqual(s.chiefAsks[2].group, "")
        XCTAssertFalse(s.chiefAsks[2].groupBulk)
        XCTAssertEqual(s.chiefAsks[2].expiresAt, 0)
    }

    func testSnoozeAndPartKeysDecodeAbsentKeysDefaultAndABadPartIsSkipped() throws {
        let s = try section(#"""
            {"available": true,
             "chief_queue_snooze_choices": [
               {"key": "hour", "label": "For an hour"}, {"key": "", "label": "x"},
               {"key": "morning", "label": "Until tomorrow morning"}, 7],
             "chief_asks": [
              {"id": "m1", "who": "Chief Agent", "question": "Part one?",
               "snoozed_until": 1234.5, "questions": [
                 {"question": "Part one?", "header": "Scope",
                  "options": [{"label": "A"}, {"label": "B", "detail": "d"}]},
                 {"question": "", "header": "Bad", "options": [{"label": "A"}]},
                 {"question": "No options?", "header": "Bad2", "options": []},
                 "junk",
                 {"question": "Part two?", "header": "Where",
                  "options": [{"label": "X"}, {"label": "Y"}]}]},
              {"id": "b2", "who": "Lead", "question": "Which?"}]}
            """#)
        XCTAssertEqual(s.chiefQueueSnoozeChoices.map(\.key), ["hour", "morning"])
        XCTAssertEqual(s.chiefAsks[0].snoozedUntil, 1234.5)
        XCTAssertEqual(s.chiefAsks[0].questions.map(\.header), ["Scope", "Where"])
        XCTAssertEqual(s.chiefAsks[0].questions[0].options[1].detail, "d")
        XCTAssertEqual(s.chiefAsks[1].questions, [])
        XCTAssertEqual(s.chiefAsks[1].snoozedUntil, 0)
        XCTAssertEqual(try section(#"{"available": true}"#).chiefQueueSnoozeChoices, [])
    }

    func testTheWordsTypedForTheChief() {
        let ask = ChiefAsk(id: "a1", who: "Lead Agents (main tab)", question: "Ship it?")
        XCTAssertEqual(ChiefAsks.answer(ask, "Yes"),
                       "Answer to Lead Agents (main tab)'s question \"Ship it?\": Yes")
        XCTAssertEqual(PanelView.Tab.primary.last, .chief)
    }

    /// The quiet line about held questions opens in place, and Show it to me
    /// now asks for that question and says why where it was refused.
    @MainActor
    func testTheHeldLineOpensAndShowsAQuestionNow() throws {
        let held = try section(#"""
            {"available": true, "chief_held": {
              "waiting": [{"id": "h1", "who": "Lead Agents", "question": "Which folder?"}],
              "settled": [{"who": "Support", "question": "Which name?", "answer": "Docs"}]}}
            """#).chiefHeld
        var asked: [String] = []
        let window = DemoWindow(size: NSSize(width: 360, height: 500)) {
            ChiefHeldLine(held: held, onShowNow: { asked.append($0); return "No longer open" })
        }
        XCTAssertTrue(window.comes { window.says("1 question is with the Chief Agent") })
        XCTAssertFalse(window.says("Which folder?"))
        XCTAssertTrue(window.press { $0.contains("1 question is with the Chief Agent") })
        XCTAssertTrue(window.comes { window.says("Which folder?") })
        XCTAssertTrue(window.says("Settled today"))
        XCTAssertTrue(window.says("He answered: Docs"))
        XCTAssertTrue(window.press { $0.hasPrefix("Show it to me now") })
        XCTAssertTrue(window.comes { window.says("No longer open") })
        XCTAssertEqual(asked, ["h1"])
        window.close()
        DemoWindow.stopAccessibility()
    }
}
