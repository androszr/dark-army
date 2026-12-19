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

    @MainActor
    func testTheProjectRailChoiceScopesTheGoalsAndMovesTheChoice() {
        func row(_ id: String, _ project: String, _ state: String) -> AutopilotGoalRow {
            var r = AutopilotGoalRow(); r.id = id; r.project = project; r.state = state; return r
        }
        let goals = [row("m1", "magpie", "idle"), row("r1", "recap", "running"),
                     row("m2", "magpie", "running")]
        XCTAssertEqual(AutopilotPageState.inScope(goals, selected: []).map(\.id), ["m1", "r1", "m2"])
        XCTAssertEqual(AutopilotPageState.inScope(goals, selected: ["magpie"]).map(\.id), ["m1", "m2"])
        XCTAssertEqual(AutopilotPageState.inScope(goals, selected: ["other"]).map(\.id), [])

        let page = AutopilotPageState()
        var list = AutopilotList(); list.goals = goals
        page.apply(list: list)
        XCTAssertEqual(page.selected, "r1")
        page.setScope(["magpie"])
        XCTAssertEqual(page.selected, "m2", "the chosen goal left the scope: the scope's running goal")
        XCTAssertEqual(page.visibleGoals.map(\.id), ["m1", "m2"])
        page.selected = "m1"
        page.setScope(["magpie", "recap"])
        XCTAssertEqual(page.selected, "m1", "a goal still in scope stays chosen")
        page.setScope(["other"])
        XCTAssertEqual(page.selected, "")
        XCTAssertNil(page.selectedRow)
        page.setScope([])
        XCTAssertEqual(page.selected, "r1")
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

    // MARK: a standing loop's block (`docs/standing-loops.md`)

    func testALoopBlockDecodesItsReadingsAndRenewal() throws {
        let page = try decode(AutopilotPage.self, """
        {"supported": true, "available": true, "detail": {
          "header": {"id": "g1", "title": "Loop", "state": "lapsed",
                     "state_words": "Paused \u{2014} renew to resume"},
          "needs_you": [{"kind": "renew", "words": "This loop is paused", "card_id": "g1"}],
          "loop": {"number_words": "analytics events listed as live that sent nothing in 30 days",
                   "bound": 3, "unit_words": "silent events",
                   "latest_words": "5 on 17 Dec (over)", "in_line": false,
                   "readings": [{"day_words": "17 Dec", "value": 5, "in_line": false},
                                {"day_words": "16 Dec", "value": 2, "in_line": true}],
                   "open": 2, "cap": 2, "renews_words": "Week ends 22 Dec",
                   "lapsed": true, "renew_offered": true}}}
        """)
        let loop = page.detail.loop
        XCTAssertTrue(loop.isLoop)
        XCTAssertEqual(loop.bound, 3)
        XCTAssertEqual(loop.readings.map(\.value), [5, 2])
        XCTAssertEqual(loop.readings.map(\.inLine), [false, true])
        XCTAssertEqual(loop.open, 2)
        XCTAssertEqual(loop.cap, 2)
        XCTAssertEqual(loop.renewsWords, "Week ends 22 Dec")
        XCTAssertTrue(loop.lapsed)
        XCTAssertTrue(loop.renewOffered)
        XCTAssertEqual(page.detail.header.state, "lapsed")
        XCTAssertEqual(AutopilotTone.state("lapsed"), .waiting)
        XCTAssertEqual(page.detail.needsYou.first?.kind, "renew")
    }

    func testAPageWithoutALoopBlockHasAnEmptyLoop() throws {
        let plain = try decode(AutopilotPage.self, """
        {"supported": true, "available": true, "detail": {"header": {"id": "g1"}}}
        """)
        XCTAssertEqual(plain.detail.loop, AutopilotLoop())
        XCTAssertFalse(plain.detail.loop.isLoop)
        let empty = try decode(AutopilotDetail.self, #"{"loop": {}}"#)
        XCTAssertFalse(empty.loop.isLoop)
        let odd = try decode(AutopilotDetail.self, #"{"loop": "nope"}"#)
        XCTAssertFalse(odd.loop.isLoop)
        let row = try decode(AutopilotGoalRow.self, #"{"id": "g1"}"#)
        XCTAssertFalse(row.loop)
        let loopRow = try decode(AutopilotGoalRow.self, #"{"id": "g2", "loop": true}"#)
        XCTAssertTrue(loopRow.loop)
    }

    func testOneMalformedReadingDropsOnlyItself() throws {
        let loop = try decode(AutopilotLoop.self, """
        {"number_words": "n", "cap": 2, "bound": 3,
         "readings": [{"day_words": "17 Dec", "value": 5, "in_line": false},
                      {"day_words": "16 Dec"},
                      "not an object",
                      {"day_words": "15 Dec", "value": "many"},
                      {"day_words": "14 Dec", "value": 1, "in_line": true}]}
        """)
        XCTAssertEqual(loop.readings.map(\.dayWords), ["17 Dec", "14 Dec"])
        XCTAssertEqual(loop.cap, 2)
        XCTAssertTrue(loop.isLoop)
        // A wrong-typed list is no readings, and everything else survives.
        let odd = try decode(AutopilotLoop.self, #"{"readings": 4, "cap": 1}"#)
        XCTAssertEqual(odd.readings, [])
        XCTAssertEqual(odd.cap, 1)
    }
}
