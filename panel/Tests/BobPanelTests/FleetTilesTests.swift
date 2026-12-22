import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The fleet's tiles beside the Chief Agent (`FleetTiles.swift`,
/// `FleetTileView.swift`), on snapshot JSON decoded through the real models.
@MainActor
final class FleetTilesTests: XCTestCase {

    // MARK: fixtures

    private func snapshot(_ json: String) throws -> Snapshot {
        try JSONDecoder().decode(Snapshot.self, from: Data(json.utf8))
    }

    private func build(_ s: Snapshot, needsYou: Set<String> = []) -> [FleetTiles.Section] {
        FleetTiles.build(agents: s.agents, mission: s.mission, cards: s.board.cards,
                         sessionCards: s.board.cardsBySession(), needsYou: needsYou)
    }

    private func tiles(_ sections: [FleetTiles.Section]) -> [FleetTile] {
        sections.flatMap(\.tiles)
    }

    private func band(_ sections: [FleetTiles.Section], _ band: FleetTileBand) -> [FleetTile] {
        sections.first { $0.band == band }?.tiles ?? []
    }

    private func tile(_ sections: [FleetTiles.Section], _ id: String) throws -> FleetTile {
        try XCTUnwrap(tiles(sections).first { $0.id == id }, "no tile \(id)")
    }

    private static let mission = #"""
    "mission":{"session_id":"main-s","tabs":[
      {"id":"t1","session_id":"lead-s","alive":true},
      {"id":"c","session_id":"chief-s","chief":true,"alive":true},
      {"id":"s","session_id":"sup-s","support":true,"alive":true},
      {"id":"t2","session_id":"rowless-s","alive":true}]}
    """#

    private static let busy = #"""
    {\#(mission),
     "agents":{
      "running":[
        {"session_id":"main-s","nickname":"Ada","origin_by":"mission","subagents":2,
         "started_at":10,"own_terminal":true},
        {"session_id":"lead-s","nickname":"Bo","origin_by":"mission","started_at":11,
         "can_jump":true,"subagents":1},
        {"session_id":"card-s","nickname":"Cy","origin_by":"card-start","started_at":50,
         "origin_card":"x1","can_jump":true,"metrics":{"ctx_used_pct":40.4}},
        {"session_id":"review-s","nickname":"Di","origin_by":"card-review-merge",
         "started_at":40,"own_terminal":true},
        {"session_id":"old-lead-s","nickname":"Gone","origin_by":"mission","started_at":1},
        {"session_id":"chief-s","nickname":"Chief","origin_by":"mission","started_at":2}],
      "waiting":[{"session_id":"sup-s","nickname":"Ed","origin_by":"mission",
                  "started_at":12,"can_jump":true}],
      "sleeping":[
        {"session_id":"adhoc-s","nickname":"Fi","origin_by":"adhoc","idle_seconds":121,
         "started_at":20},
        {"session_id":"pilot-s","nickname":"Gu","goal_pilot":true,"idle_seconds":900,
         "started_at":30}],
      "finished":[
        {"session_id":"quiet-s","nickname":"Ha","alive":true,"idle_seconds":300,
         "finished_at":100,"started_at":15},
        {"session_id":"dead-s","nickname":"Io","alive":false,"finish_word":"done",
         "finished_at":200,"started_at":5,"own_terminal":true},
        {"session_id":"nostamp-s","nickname":"Jo","started_at":6},
        {"session_id":"lead-s","nickname":"Bo","alive":true}],
      "abandoned":[{"session_id":"stuck-s","nickname":"Kit"}]}}
    """#

    // MARK: who is in

    func testEveryLiveSessionHasExactlyOneTileWithAStateWord() throws {
        let sections = build(try snapshot(Self.busy))
        let ids = tiles(sections).map(\.sessionId).sorted()
        XCTAssertEqual(ids, ["adhoc-s", "card-s", "dead-s", "lead-s", "main-s", "nostamp-s",
                             "pilot-s", "quiet-s", "review-s", "rowless-s", "sup-s"])
        XCTAssertTrue(tiles(sections).allSatisfy { !$0.word.isEmpty })
        XCTAssertEqual(Set(tiles(sections).map(\.id)).count, ids.count)
        XCTAssertEqual(sections.map(\.band), [.leads, .cards, .others, .idle, .finished])
    }

    func testEachOriginLandsInItsBand() throws {
        let sections = build(try snapshot(Self.busy))
        XCTAssertEqual(band(sections, .leads).map(\.id), ["main-s", "lead-s", "rowless-s"])
        XCTAssertEqual(band(sections, .cards).map(\.id), ["pilot-s", "card-s"])
        XCTAssertEqual(band(sections, .others).map(\.id), ["sup-s", "review-s"])
        XCTAssertEqual(band(sections, .idle).map(\.id), ["quiet-s", "adhoc-s"])
        XCTAssertEqual(band(sections, .finished).map(\.id), ["dead-s", "nostamp-s"])
        XCTAssertEqual(FleetTileBand.allCases.filter(\.folds), [.idle, .finished])
        XCTAssertEqual(FleetTileBand.cards.title, "Working on cards")
    }

    func testAStateChangeKeepsTheBandAndTheSlotUntilTwoQuietMinutes() throws {
        func place(_ bucket: String, _ idle: Int) throws -> (FleetTileBand, Int) {
            let middle = #"{"session_id":"m","started_at":5,"idle_seconds":\#(idle)}"#
            var running = [#"{"session_id":"a","started_at":1}"#,
                           #"{"session_id":"z","started_at":9}"#]
            var other = ""
            if bucket == "running" { running.append(middle) }
            else { other = #","\#(bucket)":[\#(middle)]"# }
            let s = try snapshot(
                #"{"agents":{"running":[\#(running.joined(separator: ","))]\#(other)}}"#)
            let sections = build(s)
            let section = try XCTUnwrap(sections.first { $0.tiles.contains { $0.id == "m" } })
            return (section.band, try XCTUnwrap(section.tiles.firstIndex { $0.id == "m" }))
        }
        let running = try place("running", 0)
        XCTAssertEqual(running.0, .others)
        XCTAssertEqual(running.1, 1)
        let waiting = try place("waiting", 0)
        let sleeping = try place("sleeping", 60)
        XCTAssertEqual(waiting.0, .others)
        XCTAssertEqual(sleeping.0, .others)
        XCTAssertEqual(waiting.1, 1)
        XCTAssertEqual(sleeping.1, 1)
        XCTAssertEqual(try place("sleeping", 121).0, .idle)
    }

    func testAliveDecidesIdleOrRecentlyFinished() throws {
        let sections = build(try snapshot(Self.busy))
        let quiet = try tile(sections, "quiet-s")
        XCTAssertEqual(quiet.word, "slp")
        XCTAssertEqual(quiet.mark, .idle)
        XCTAssertNil(quiet.ctx)
        XCTAssertEqual(quiet.ageSince, 100)
        let dead = try tile(sections, "dead-s")
        XCTAssertNil(dead.mark)
        XCTAssertEqual(dead.word, "done")
        XCTAssertEqual(try tile(sections, "nostamp-s").band, .finished)
    }

    func testARestingRowThatNeedsYouStaysOutOfTheFolds() throws {
        let sections = build(try snapshot(Self.busy), needsYou: ["adhoc-s"])
        XCTAssertEqual(try tile(sections, "adhoc-s").band, .others)
        XCTAssertEqual(sections.first { $0.band == .others }?.needsYou, 1)
        XCTAssertEqual(sections.first { $0.band == .others }?.note, "1 needs you")
        XCTAssertEqual(FleetTiles.needsNote(2), "2 need you")
        XCTAssertNil(FleetTiles.needsNote(0))
    }

    func testALeadWithNoRowDrawsAQuietTileThatSaysStartingOnlyWhileItOpens() throws {
        let sections = build(try snapshot(Self.busy))
        let rowless = try tile(sections, "rowless-s")
        XCTAssertEqual(rowless.word, "slp")
        XCTAssertEqual(rowless.mark, .idle)
        XCTAssertNil(rowless.ageSince)
        XCTAssertFalse(rowless.canJump)
        XCTAssertEqual(rowless.restingSince, 0)
        XCTAssertEqual(FleetTiles.rowlessWords(openedAt: 0, asOf: 1000), "waiting for a message")
        XCTAssertEqual(FleetTiles.rowlessWords(openedAt: 1000, asOf: 1001), "starting")
    }

    func testARowWhoseIdleNumberIsItsAgeNeverRests() throws {
        let s = try snapshot(#"""
        {"agents":{"sleeping":[{"session_id":"bg","idle_seconds":900,"idle_is_age":true}],
                   "finished":[{"session_id":"fg","idle_seconds":900,"alive":true}]}}
        """#)
        let sections = build(s)
        let bg = try tile(sections, "bg")
        XCTAssertEqual(bg.band, .others)
        XCTAssertFalse(bg.help.contains("quiet"))
        let fg = try tile(sections, "fg")
        XCTAssertEqual(fg.band, .idle)
        XCTAssertTrue(fg.help.contains("quiet 15m"))
    }

    func testAnOpenedFoldOutlivesThePanel() {
        let was = ChiefTeamChoice.shared.openBands
        defer { ChiefTeamChoice.shared.openBands = was }
        ChiefTeamChoice.shared.openBands = [.idle]
        XCTAssertEqual(ChiefTeamChoice.shared.openBands, [.idle])
    }

    func testTheSpokenValueSaysWhenAndHowFull() throws {
        let sections = build(try snapshot(Self.busy))
        let card = FleetTiles.spokenValue(try tile(sections, "card-s"))
        XCTAssertTrue(card.hasPrefix("started "), card)
        XCTAssertTrue(card.hasSuffix("context 40 percent"), card)
        XCTAssertTrue(FleetTiles.spokenValue(try tile(sections, "dead-s"))
            .hasPrefix("finished "))
        XCTAssertTrue(FleetTiles.spokenValue(try tile(sections, "quiet-s"))
            .hasPrefix("quiet since "))
        XCTAssertEqual(FleetTiles.spokenValue(try tile(sections, "rowless-s")), "")
    }

    // MARK: gone cards

    private static let gone = #"""
    {"agents":{"running":[{"session_id":"live-s","started_at":1}],
               "finished":[{"session_id":"tomb-s","nickname":"Vera","alive":false,"started_at":2,
                            "own_terminal":false},
                           {"session_id":"quiet-s","alive":true,"idle_seconds":500,"started_at":3}]},
     "board":{"available":true,"cards":[
       {"id":"g1","title":"Fix login","column_name":"in_progress","needs_you":true,"session_id":"tomb-s"},
       {"id":"g2","title":"Lost","column_name":"in_progress","needs_you":true,"session_id":"nobody"},
       {"id":"p","title":"Prep","column_name":"prep","needs_you":true},
       {"id":"q","title":"Quiet","column_name":"in_progress","needs_you":true,"session_id":"quiet-s"}]}}
    """#

    func testAGoneCardIsOneAmberTileWithNoFinishedTwinAndNoCount() throws {
        let sections = build(try snapshot(Self.gone))
        let cards = band(sections, .cards)
        XCTAssertEqual(cards.filter(\.gone).map(\.id), ["card:g1", "card:g2"])
        XCTAssertEqual(cards.first { $0.id == "card:g1" }?.name, "Vera")
        XCTAssertEqual(cards.first { $0.id == "card:g2" }?.name, "no agent")
        XCTAssertEqual(cards.first { $0.id == "card:g1" }?.word, "gone")
        XCTAssertFalse(tiles(sections).contains { $0.id == "tomb-s" })
        XCTAssertFalse(tiles(sections).contains { $0.id == "card:p" || $0.id == "card:q" })
        XCTAssertEqual(sections.first { $0.band == .cards }?.needsYou, 0)
        XCTAssertFalse(cards.first { $0.id == "card:g2" }?.canJump ?? true)
    }

    // MARK: what a tile says

    func testLineThreeIsTheHandOffFirstThenForThenWordsThenHealth() throws {
        let json = #"""
        {"mission":{"session_id":"m","main_message_queue":{"headline":"1 hand-off waiting","items":[{"excerpt":"design it"}]},
                    "tabs":[{"id":"t1","session_id":"l","name":"Docs"}],
                    "chief_chain":{"cards":[{"card_id":"a","by":"lead","tab":"t1"},
                                            {"card_id":"b","by":"lead","tab":"gone"},
                                            {"card_id":"c","by":"chief"}]}},
         "agents":{"running":[
            {"session_id":"m","last_summary":"all done"},
            {"session_id":"sa","started_at":1},{"session_id":"sb","started_at":2},
            {"session_id":"sc","started_at":3},{"session_id":"sd","started_at":4},
            {"session_id":"w","started_at":5,"last_summary":"Which one?","origin_by":"review"}]},
         "board":{"available":true,"cards":[
            {"id":"a","title":"A","column_name":"in_progress","session_id":"sa"},
            {"id":"b","title":"B","column_name":"in_progress","session_id":"sb"},
            {"id":"c","title":"C","column_name":"in_progress","session_id":"sc",
             "run_health":{"class":"large","attention":true,"asks":3}},
            {"id":"d","title":"D","column_name":"in_progress","session_id":"sd",
             "run_health":{"class":"large","attention":false,"asks":3}}]}}
        """#
        let sections = build(try snapshot(json), needsYou: ["w"])
        XCTAssertEqual(try tile(sections, "m").detail,
                       "\u{29D7} 1 hand-off waiting \u{00B7} design it")
        XCTAssertTrue(try tile(sections, "m").handoff)
        XCTAssertEqual(try tile(sections, "sa").detail, "for Docs")
        XCTAssertEqual(try tile(sections, "sb").detail, "")
        XCTAssertEqual(try tile(sections, "sc").detail,
                       "for \(ChiefAgent.persona) \u{00B7} LARGE \u{00B7} asks 3")
        XCTAssertEqual(try tile(sections, "sd").detail, "")
        XCTAssertEqual(try tile(sections, "w").detail, "review \u{00B7} Which one?")
        XCTAssertEqual(try tile(sections, "sa").title, "A")
        XCTAssertTrue(try tile(sections, "sa").hasCard)
        XCTAssertFalse(try tile(sections, "w").hasCard)
    }

    func testAPermissionPromptOnARunningRowSaysRunWithTheNeedsYouEdge() throws {
        let s = try snapshot(#"{"agents":{"running":[{"session_id":"a"}]}}"#)
        let got = try tile(build(s, needsYou: ["a"]), "a")
        XCTAssertEqual(got.word, "run")
        XCTAssertEqual(got.mark, .working)
        XCTAssertTrue(got.needsYou)
    }

    // MARK: presses and arrows

    func testAPressGoesWhereTheTileSays() throws {
        let sections = build(try snapshot(Self.busy))
        func target(_ id: String) throws -> FleetTilePress {
            FleetTilePress.target(try tile(sections, id))
        }
        XCTAssertEqual(try target("main-s"), .missionTab(""))
        XCTAssertEqual(try target("lead-s"), .missionTab("t1"))
        XCTAssertEqual(try target("sup-s"), .missionTab("s"))
        XCTAssertEqual(try target("card-s"), .session("card-s"))
        let gone = build(try snapshot(Self.gone))
        XCTAssertEqual(FleetTilePress.target(try tile(gone, "card:g1")), .card("g1"))
        XCTAssertEqual(FleetTilePress.analytics(try tile(sections, "lead-s")), "lead_open")
        XCTAssertEqual(FleetTilePress.analytics(try tile(sections, "sup-s")), "support_open")
        XCTAssertEqual(FleetTilePress.analytics(try tile(sections, "card-s")), "agent_open")
        XCTAssertEqual(FleetTilePress.analytics(try tile(sections, "dead-s")), "finished_open")
        XCTAssertEqual(FleetTilePress.analytics(try tile(gone, "card:g1")), "card_window")
    }

    func testCanJumpFollowsIsJumpable() throws {
        let sections = build(try snapshot(Self.busy))
        for id in ["main-s", "lead-s", "card-s", "review-s", "sup-s", "dead-s"] {
            XCTAssertTrue(try tile(sections, id).canJump, id)
        }
        for id in ["adhoc-s", "pilot-s", "quiet-s", "nostamp-s", "rowless-s"] {
            XCTAssertFalse(try tile(sections, id).canJump, id)
        }
        let gone = build(try snapshot(Self.gone))
        XCTAssertFalse(try tile(gone, "card:g1").canJump)
        XCTAssertFalse(try tile(gone, "card:g2").canJump)
    }

    // MARK: redraws

    func testTilesStayEqualWhileOnlyUnseenFiguresMove() throws {
        func one(_ extra: String) throws -> FleetTile {
            let s = try snapshot(#"{"agents":{"sleeping":[{"session_id":"a",\#(extra)}]}}"#)
            return try tile(build(s), "a")
        }
        let base = try one(#""idle_seconds":61,"metrics":{"ctx_used_pct":40.1},"stats":{"output_tokens":1}"#)
        XCTAssertEqual(base, try one(
            #""idle_seconds":99,"metrics":{"ctx_used_pct":40.3},"stats":{"output_tokens":9000}"#))
        XCTAssertNotEqual(base, try one(#""idle_seconds":61,"metrics":{"ctx_used_pct":40.1},"can_jump":true"#))
        let s = try snapshot(#"{"agents":{"running":[{"session_id":"a","metrics":{"ctx_used_pct":40.1}}]}}"#)
        XCTAssertNotEqual(base, try tile(build(s), "a"))
    }

    func testAFoldedBandDrawsNoTiles() throws {
        let sections = build(try snapshot(Self.busy))
        let idle = try XCTUnwrap(sections.first { $0.band == .idle })
        XCTAssertTrue(FleetTiles.drawn(idle, open: []).isEmpty)
        XCTAssertEqual(FleetTiles.drawn(idle, open: [.idle]), idle.tiles)
        let leads = try XCTUnwrap(sections.first { $0.band == .leads })
        XCTAssertEqual(FleetTiles.drawn(leads, open: []), leads.tiles)
    }

    func testTheHostedPanelLaysOutNoWiderThanTheColumn() throws {
        _ = NSApplication.shared
        let client = DaemonClient()
        client.snapshot = try snapshot(Self.busy)
        for width in [360.0, 400.0, 640.0] {
            let panel = ChiefTeamPanel(
                client: client, needsYou: ["sup-s"],
                sessionCards: client.snapshot.board.cardsBySession(),
                onPress: { _ in }, onShowCard: { _ in }, onJump: { _ in },
                onRestartCard: { _ in }, onBringChatHere: {})
            let controller = NSHostingController(rootView: panel)
            let size = controller.sizeThatFits(in: CGSize(width: width, height: 900))
            XCTAssertLessThanOrEqual(size.width, width + 0.5, "at \(width)")
        }
    }
}
