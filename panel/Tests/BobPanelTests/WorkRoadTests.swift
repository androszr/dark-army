import XCTest
@testable import BobPanel

/// The road's client half: decoding, joining projects, ages and words. Which
/// stage is slow is the daemon's to say (`host/tests/test_work_road.py`).
final class WorkRoadTests: XCTestCase {
    private let now = 1_000_000.0

    private func section(_ json: String) throws -> WorkRoad.Section {
        try JSONDecoder().decode(WorkRoad.Section.self, from: Data(json.utf8))
    }

    func testAnOlderMacDrawsNoRoadAndABrokenKeyBlanksNothing() throws {
        XCTAssertNil(WorkRoad.joined(try section("{}"), selected: []))
        let road = try XCTUnwrap(WorkRoad.joined(
            section(#"{"available":true,"projects":[{"project":"a","prep":"x","merge":{"count":2}}]}"#),
            selected: []))
        XCTAssertEqual([road.prep, road.merge.count], [0, 2])
        XCTAssertNil(road.tests)
        XCTAssertFalse(WorkRoad.stages(road, now: now).contains { $0.stage == .tests })
    }

    func testSeveralProjectsAreAddedAndTheWorstIsNamed() throws {
        let both = try section("""
        {"available":true,"projects":[
         {"project":"a","slow":"building","title":"Building is full","line":"x","prep":1,
          "queue":{"count":2,"cards":[{"id":"new","since":900}]},"tests":{"ahead":3}},
         {"project":"b","slow":"merge","title":"Stuck","line":"y","prep":2,
          "queue":{"count":1,"cards":[{"id":"unknown"},{"id":"old","since":100}]},"tests":{"ahead":3}}]}
        """)
        let all = try XCTUnwrap(WorkRoad.joined(both, selected: []))
        XCTAssertEqual([all.prep, all.queue.count, all.tests?.ahead], [3, 3, 3])
        XCTAssertEqual(all.queue.cards.map(\.id), ["old", "new", "unknown"])
        XCTAssertEqual([all.slow, all.line], ["merge", "b: y"])
        XCTAssertEqual(WorkRoad.joined(both, selected: ["a"])?.slow, "building")
        XCTAssertEqual(WorkRoad.joined(both, selected: ["none"]), WorkRoad.Road())
    }

    func testAPileIsColouredByAgeAndCountsWhatItCannotDraw() throws {
        var road = WorkRoad.Road()
        road.slow = "merge"
        road.merge.count = 30
        road.merge.cards = [11.0, 5, 1].enumerated().map {
            WorkRoad.Row(id: "\($0)", title: "t", since: now - $1 * 3600)
        }
        let facts = try XCTUnwrap(WorkRoad.stages(road, now: now).first { $0.stage == .merge })
        XCTAssertEqual(facts.ages.prefix(3), [.old, .waiting, .fresh])
        XCTAssertEqual([facts.ages.count, facts.more], [WorkRoad.pileCap, 6])
        XCTAssertTrue(facts.slow)
        XCTAssertEqual(facts.note, "Oldest waits 11 h")
        XCTAssertTrue(facts.spoken.contains("the slowest stage now"))
    }

    func testAHeldQueueIsBrokenOffAndAFreePlaceIsDrawn() throws {
        var road = WorkRoad.Road()
        road.queue.count = 4
        road.queue.held = "Paused: six cards wait."
        road.building.count = 1
        road.building.limit = 3
        let stages = WorkRoad.stages(road, now: now)
        XCTAssertEqual(stages.first { $0.stage == .queue }?.stopped, true)
        XCTAssertEqual(stages.first { $0.stage == .building }?.free, 2)
        XCTAssertEqual(WorkRoad.detail(.queue, road: road), "Paused: six cards wait.")
    }

    // MARK: - Ready for deploy

    private func deploy(_ json: String) throws -> WorkRoad.Road {
        try XCTUnwrap(WorkRoad.joined(section(
            #"{"available":true,"projects":[{"project":"a","main":{"landed":3,"finished":1,"deploy":\#(json)}}]}"#),
            selected: []))
    }

    private func box(_ road: WorkRoad.Road) throws -> WorkRoad.Facts {
        try XCTUnwrap(WorkRoad.stages(road, now: now).last)
    }

    func testTheLastBoxIsReadyForDeployAndCountsItsCards() throws {
        XCTAssertEqual(WorkRoad.Stage.main.name, "Ready for deploy")
        XCTAssertEqual(WorkRoad.Stage.main.rawValue, "main")
        let road = try deploy("""
        {"known":true,"count":30,"other":2,"more":4,"cards":[
         {"id":"old","title":"t","since":\(now - 11 * 3600)},{"id":"new","title":"t","since":\(now - 60)}]}
        """)
        let facts = try box(road)
        XCTAssertEqual([facts.figure, facts.unit, facts.note], ["30+", "", "Oldest waits 11 h"])
        XCTAssertEqual([facts.ages.count, facts.more], [WorkRoad.pileCap, 6])
        XCTAssertEqual(facts.ages.first, .old)
        XCTAssertEqual(facts.rows.map(\.id), ["old", "new"])
        XCTAssertFalse(facts.warn || facts.slow)
        XCTAssertEqual(WorkRoad.detail(.main, road: road),
            "30 cards are on main and wait for the next deploy. 2 commits with no card go out too. "
            + "4 older commits were not looked at, so there may be more cards. "
            + "3 cards reached main and 1 was finished in the last 24 hours.")
    }

    func testNotKnownIsADashAndNeverAZero() throws {
        for (json, why) in [("{}", "Not known yet"),
                            (#"{"known":false,"note":"No remote set"}"#, "No remote set")] {
            let road = try deploy(json)
            let facts = try box(road)
            XCTAssertEqual([facts.figure, facts.note], ["—", why])
            XCTAssertEqual(facts.spoken, "Ready for deploy, not known, \(why)")
            XCTAssertTrue(facts.ages.isEmpty && facts.rows.isEmpty)
            XCTAssertTrue(WorkRoad.detail(.main, road: road)
                .hasPrefix("Dark Army cannot tell what waits here: \(why)."))
        }
        let older = try XCTUnwrap(WorkRoad.joined(section(
            #"{"available":true,"projects":[{"project":"a","main":{"landed":3}}]}"#), selected: []))
        XCTAssertEqual(try box(older).figure, "—", "a Mac that sends no reading")
    }

    func testEmptyRunningAndLooseCommitsSaySo() throws {
        XCTAssertEqual(try box(deploy(#"{"known":true}"#)).note, "No card waits")
        XCTAssertEqual(try box(deploy(#"{"known":true,"other":2}"#)).note,
                       "No card waits, 2 other commits do")
        let running = try deploy(#"{"known":true,"count":1,"running":true,"cards":[{"id":"a","since":9}]}"#)
        XCTAssertEqual([try box(running).figure, try box(running).note], ["1", "A deploy is running"])
        XCTAssertTrue(WorkRoad.detail(.main, road: running).hasPrefix(
            "1 card is on main and waits for the next deploy. A deploy is running."))
    }

    func testAProjectThatIsNotKnownIsNamedBesideTheOthers() throws {
        let road = try XCTUnwrap(WorkRoad.joined(section("""
        {"available":true,"projects":[
         {"project":"a","main":{"deploy":{"known":true,"count":2,"cards":[{"id":"x","since":900},{"id":"y"}]}}},
         {"project":"b","main":{"deploy":{"known":false,"note":"No remote set"}}},
         {"project":"c","main":{"deploy":{"known":true,"count":1,"cards":[{"id":"z","since":100}]}}}]}
        """), selected: []))
        XCTAssertEqual(try box(road).figure, "3")
        XCTAssertEqual(road.main.deploy.cards.map(\.id), ["z", "x", "y"])
        XCTAssertTrue(WorkRoad.detail(.main, road: road).contains("Not counted: b (No remote set)."))
    }

    func testAgesReadLikeAPersonSaysThem() {
        XCTAssertEqual([0, now - 20, now - 3599, now - 7200, now - 50 * 3600].map {
            WorkRoad.age(since: $0, now: now)
        }, ["", "1 min", "59 min", "2 h", "2 days"])
    }

    func testOnePausedProjectDoesNotPauseTheOthers() throws {
        let road = try XCTUnwrap(WorkRoad.joined(section("""
        {"available":true,"projects":[
         {"project":"a","queue":{"count":1,"held":"Paused: x."},"merge":{"count":2,"hours":40},"main":{"landed":1}},
         {"project":"b","queue":{"count":3,"ready":3},"merge":{"count":2,"hours":2},"main":{"landed":7}}]}
        """), selected: []))
        let queue = try XCTUnwrap(WorkRoad.stages(road, now: now).first { $0.stage == .queue })
        XCTAssertEqual(queue.note, "1 paused")
        XCTAssertFalse(queue.stopped)
        XCTAssertEqual(WorkRoad.detail(.queue, road: road), "a: Paused: x.")
        XCTAssertEqual(road.merge.hours, 12)
    }

    func testBuildingDrawsOnlyWhatTakesAPlaceAndCountsEveryFreeOne() throws {
        var road = WorkRoad.Road()
        road.building.count = 1
        road.building.limit = 11
        road.building.cards = [WorkRoad.Row(id: "a", title: "a"),
                               WorkRoad.Row(id: "b", title: "b", line: "Nobody is working on it now")]
        let build = try XCTUnwrap(WorkRoad.stages(road, now: now).first { $0.stage == .building })
        XCTAssertEqual([build.ages.count, build.free, build.rows.count], [1, WorkRoad.freeCap, 2])
        XCTAssertEqual(build.note, "10 free places")
    }
}
