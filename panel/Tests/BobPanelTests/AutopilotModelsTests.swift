import XCTest
@testable import BobPanel

/// The Autopilot page's shapes (`AutopilotModels.swift`, copied to the
/// phone): tolerant decoding — one absent key never blanks the page — the
/// tone table and the progress arithmetic.
final class AutopilotModelsTests: XCTestCase {
    private func decode<T: Decodable>(_ type: T.Type, _ json: String) throws -> T {
        try JSONDecoder().decode(type, from: Data(json.utf8))
    }

    func testEmptyObjectsDecode() throws {
        XCTAssertEqual(try decode(AutopilotList.self, "{}"), AutopilotList())
        XCTAssertEqual(try decode(AutopilotPage.self, "{}"), AutopilotPage())
        XCTAssertEqual(try decode(AutopilotDetail.self, "{}"), AutopilotDetail())
    }

    func testAListRowWithMissingKeysKeepsWhatItHas() throws {
        let list = try decode(AutopilotList.self, """
        {"supported": true, "available": true,
         "goals": [{"id": "g1", "title": "Goal: A", "done": 3},
                   {"id": "g2", "state": "running", "total": "x"}]}
        """)
        XCTAssertEqual(list.goals.count, 2)
        XCTAssertEqual(list.goals[0].done, 3)
        XCTAssertEqual(list.goals[0].total, 0)
        XCTAssertEqual(list.goals[1].state, "running")
        // A wrong-typed value falls back, never throws.
        XCTAssertEqual(list.goals[1].total, 0)
        XCTAssertEqual(list.goals[1].displayTitle, "A goal")
    }

    func testADetailDecodesEverySectionAndToleratesAbsentOnes() throws {
        let page = try decode(AutopilotPage.self, """
        {"supported": true, "available": true, "detail": {
          "header": {"id": "g1", "title": "T", "done": 2, "total": 4,
                     "state_words": "Running", "days_words": "3 days left"},
          "needs_you": [{"kind": "stop", "words": "w", "card_id": "k1", "verb": "open_card"},
                        {"kind": "paused", "words": "p", "card_id": "g1"}],
          "cards": [{"card_id": "k1", "number": 1, "title": "C", "chip": "merged",
                     "chip_words": "merged", "cost_words": "$1.50",
                     "minutes_words": "30 min working", "verdict": "SHIP"},
                    {"number": 2}],
          "trouble": [{"at": 5, "words": "x", "held_minutes": 50}, {"words": "y"}],
          "charter": {"outcomes": [{"words": "a", "met": true}, {"words": "b"}],
                      "next": ["n1"]}}}
        """)
        let d = page.detail
        XCTAssertEqual(d.header.done, 2)
        XCTAssertEqual(d.header.daysWords, "3 days left")
        XCTAssertEqual(d.needsYou.map(\.buttonTitle), ["Open card", "Open goal card"])
        XCTAssertEqual(d.cards[0].figures, "$1.50 · 30 min working")
        XCTAssertEqual(d.cards[1].figures, "")
        XCTAssertEqual(d.trouble[0].heldMinutes, 50)
        XCTAssertNil(d.trouble[1].heldMinutes)
        XCTAssertEqual(d.trouble[1].severity, "trouble")
        XCTAssertEqual(d.charter.outcomes.map(\.met), [true, nil])
        XCTAssertEqual(d.charter.next, ["n1"])
        // An absent charter or trouble leaves the rest alone.
        let bare = try decode(AutopilotDetail.self, #"{"cards": [{"title": "only"}]}"#)
        XCTAssertEqual(bare.cards.count, 1)
        XCTAssertEqual(bare.charter, AutopilotCharter())
    }

    func testUnavailablePageCarriesTheReason() throws {
        let page = try decode(AutopilotPage.self,
                              #"{"available": false, "reason": "no such goal"}"#)
        XCTAssertFalse(page.available)
        XCTAssertEqual(page.reason, "no such goal")
    }

    func testTones() {
        XCTAssertEqual(AutopilotTone.chip("merged"), .good)
        XCTAssertEqual(AutopilotTone.chip("building"), .active)
        XCTAssertEqual(AutopilotTone.chip("conflict"), .bad)
        XCTAssertEqual(AutopilotTone.chip("stalled"), .waiting)
        XCTAssertEqual(AutopilotTone.chip("something new"), .neutral)
        XCTAssertEqual(AutopilotTone.state("running"), .active)
        XCTAssertEqual(AutopilotTone.state("finished"), .good)
        XCTAssertEqual(AutopilotTone.need("stop"), .bad)
        XCTAssertEqual(AutopilotTone.need("permission"), .waiting)
    }

    func testProgress() {
        XCTAssertEqual(AutopilotProgress.fraction(done: 3, total: 4), 0.75)
        XCTAssertEqual(AutopilotProgress.fraction(done: 5, total: 4), 1)
        XCTAssertEqual(AutopilotProgress.fraction(done: 1, total: 0), 0)
        XCTAssertEqual(AutopilotProgress.words(done: 6, total: 11), "6 of 11 cards")
        XCTAssertEqual(AutopilotProgress.words(done: 0, total: 0), "no cards yet")
    }

    @MainActor
    func testTheChosenGoalSurvivesAListReadAndFallsBackToTheRunningOne() {
        func row(_ id: String, _ state: String) -> AutopilotGoalRow {
            var r = AutopilotGoalRow(); r.id = id; r.state = state; return r
        }
        let goals = [row("a", "finished"), row("b", "running"), row("c", "paused")]
        XCTAssertEqual(AutopilotPageState.choose(current: "c", in: goals), "c")
        XCTAssertEqual(AutopilotPageState.choose(current: "", in: goals), "b")
        XCTAssertEqual(AutopilotPageState.choose(current: "gone", in: goals), "b")
        XCTAssertEqual(AutopilotPageState.choose(current: "x", in: [row("z", "finished")]), "z")
        XCTAssertEqual(AutopilotPageState.choose(current: "x", in: []), "")
    }

    func testARoutedRowAndHeaderDecodeTheirRouteWords() throws {
        let page = try decode(AutopilotPage.self, """
        {"supported": true, "available": true, "detail": {
          "header": {"id": "g1", "route_words": "Route: 1 of 3 done · next: \\"B\\""},
          "cards": [{"card_id": "k1", "number": 1, "title": "A", "chip": "merged",
                     "route_state": "done", "route_words": "Step 1 · done"},
                    {"card_id": "k2", "number": 2, "title": "B", "chip": "planned",
                     "route_state": "held",
                     "route_words": "Step 2 · held by step 1 (stopped short)"}]}}
        """)
        XCTAssertEqual(page.detail.header.routeWords, "Route: 1 of 3 done · next: \"B\"")
        XCTAssertEqual(page.detail.cards[0].routeState, "done")
        XCTAssertEqual(page.detail.cards[1].routeWords, "Step 2 · held by step 1 (stopped short)")
    }

    func testAnOlderDaemonsPageHasNoRouteWords() throws {
        let page = try decode(AutopilotPage.self, """
        {"supported": true, "available": true, "detail": {
          "header": {"id": "g1", "title": "T"},
          "cards": [{"card_id": "k1", "number": 1, "title": "A", "chip": "merged"}]}}
        """)
        XCTAssertEqual(page.detail.header.routeWords, "")
        XCTAssertEqual(page.detail.cards[0].routeState, "")
        XCTAssertEqual(page.detail.cards[0].routeWords, "")
        // A wrong-typed key falls back too.
        let odd = try decode(AutopilotCardRow.self, #"{"route_words": 4, "route_state": null}"#)
        XCTAssertEqual(odd.routeWords, "")
        XCTAssertEqual(odd.routeState, "")
    }

    func testTheReplacedChipHasATone() {
        XCTAssertEqual(AutopilotTone.chip("replaced"), .neutral)
    }
}
