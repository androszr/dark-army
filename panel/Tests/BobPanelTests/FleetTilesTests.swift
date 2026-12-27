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
        // A refused jump says why on its own tile and on no other.
        let shot = try snapshot(Self.busy)
        let refused = FleetTiles.build(
            agents: shot.agents, mission: shot.mission, cards: shot.board.cards,
            sessionCards: shot.board.cardsBySession(), needsYou: [],
            refusals: ["card-s": "no terminal to open"])
        XCTAssertEqual(tiles(refused).filter { !$0.refusal.isEmpty }.map(\.id), ["card-s"])
        let host = mount(FleetTileView(tile: try tile(refused, "card-s"), ticking: false),
                         height: tall)
        XCTAssertGreaterThan(try words("no terminal to open", in: host).frame.height, 0)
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

    // MARK: selectable words

    private var windows: [NSWindow] = []
    private var opened: [URL] = []
    private var presses = 0
    private var jumps = 0
    private var cardShows = 0
    private let keptOpen = ChatProseTextView.open
    private let keptWait = ChatProseTextView.clickWait

    override func setUp() async throws {
        try await super.setUp()
        _ = NSApplication.shared
        ChatProseTextView.open = { [unowned self] url in self.opened.append(url) }
        ChatProseTextView.clickWait = { 0.05 }
        ChatProseTextView.showsContextMenu = false
    }

    override func tearDown() async throws {
        for window in windows {
            window.contentView = nil
            window.orderOut(nil)
            window.close()
        }
        windows = []
        ChatProseTextView.open = keptOpen
        ChatProseTextView.clickWait = keptWait
        ChatProseTextView.showsContextMenu = true
        ColumnPress.drop()
        try await super.tearDown()
    }

    private let width: CGFloat = 400
    private let tall: CGFloat = 200
    private nonisolated static let job = "See claude.ai/artifact/abc today"

    private func worker(_ title: String = FleetTilesTests.job, sleeping: Bool = false) throws -> FleetTile {
        let s = try snapshot(#"""
        {"agents":{"\#(sleeping ? "sleeping" : "running")":[{"session_id":"a","nickname":"Ada","name":"\#(title)",
          "can_jump":true,"started_at":10,"idle_seconds":\#(sleeping ? 900 : 0)}]},
         "board":{"available":true,"cards":[{"id":"x","title":"\#(title)","column_name":"in_progress",
          "session_id":"a"}]}}
        """#)
        return try tile(build(s), "a")
    }

    private func mount<V: View>(_ view: V, height: CGFloat) -> NSHostingView<some View> {
        let host = NSHostingView(rootView: view
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top))
        host.sizingOptions = []
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: width, height: height),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.setContentSize(NSSize(width: width, height: height))
        window.orderFront(nil)
        windows.append(window)
        settle(host)
        return host
    }

    private func settle(_ host: NSView) {
        for _ in 0..<8 {
            host.layoutSubtreeIfNeeded()
            PumpWait.turn(0.02)
        }
        host.layoutSubtreeIfNeeded()
    }

    private func mountTile() throws -> (NSView, ChatProseTextView) {
        let view = FleetTileView(tile: try worker(), ticking: false,
                                 onPress: { [unowned self] in self.presses += 1 },
                                 onShowCard: { [unowned self] in self.cardShows += 1 },
                                 onJump: { [unowned self] in self.jumps += 1 })
        let host = mount(view, height: tall)
        return (host, try words(Self.job, in: host))
    }

    private func texts(in view: NSView) -> [ChatProseTextView] {
        var out: [ChatProseTextView] = []
        if let hit = view as? ChatProseTextView { out.append(hit) }
        for sub in view.subviews { out += texts(in: sub) }
        return out
    }

    private func words(_ string: String, in host: NSView) throws -> ChatProseTextView {
        try XCTUnwrap(texts(in: host).first { $0.string == string }, string)
    }

    private func event(_ type: NSEvent.EventType, _ window: NSWindow, _ point: NSPoint,
                       clicks: Int) -> NSEvent {
        NSEvent.mouseEvent(with: type, location: point, modifierFlags: [],
                           timestamp: ProcessInfo.processInfo.systemUptime,
                           windowNumber: window.windowNumber, context: nil,
                           eventNumber: 0, clickCount: clicks, pressure: 1)!
    }

    private func drain() {
        while NSApp.nextEvent(matching: [.leftMouseUp, .leftMouseDragged], until: Date(),
                              inMode: .default, dequeue: true) != nil {}
    }

    /// One press on a text view, through the view itself.
    private func press(_ view: ChatProseTextView, at point: NSPoint = NSPoint(x: 3, y: 6),
                       dragTo: NSPoint? = nil, clicks: Int = 1) {
        guard let window = view.window else { return XCTFail("no window") }
        let start = view.convert(point, to: nil)
        let end = view.convert(dragTo ?? point, to: nil)
        if dragTo != nil {
            NSApp.postEvent(event(.leftMouseDragged, window, end, clicks: clicks), atStart: false)
        }
        NSApp.postEvent(event(.leftMouseUp, window, end, clicks: clicks), atStart: false)
        view.mouseDown(with: event(.leftMouseDown, window, start, clicks: clicks))
        drain()
    }

    /// A real click through the window.
    private func click(_ host: NSView, at point: NSPoint, onWords: Bool = false) {
        guard let window = host.window else { return XCTFail("no window") }
        if onWords {
            NSApp.postEvent(event(.leftMouseUp, window, point, clicks: 1), atStart: false)
            window.sendEvent(event(.leftMouseDown, window, point, clicks: 1))
        } else {
            window.sendEvent(event(.leftMouseDown, window, point, clicks: 1))
            window.sendEvent(event(.leftMouseUp, window, point, clicks: 1))
        }
        PumpWait.turn(0.05)
        drain()
    }

    private func clickWords(_ view: ChatProseTextView, in host: NSView) {
        click(host, at: view.convert(NSPoint(x: 3, y: 6), to: nil), onWords: true)
    }

    /// The `↗` and `⌗` chips' centres: top trailing, inside the tile's padding.
    private var jumpPoint: NSPoint { NSPoint(x: width - 26, y: tall - 20) }
    private var cardPoint: NSPoint { NSPoint(x: width - 48, y: tall - 20) }

    private func wait() { PumpWait.turn(0.2) }

    private func endTheWait() {
        ColumnPress.settle([])
        PumpWait.turn(0.05)
    }

    func testAPlainClickOnTheJobOpensTheAgentOnce() throws {
        let (host, view) = try mountTile()
        clickWords(view, in: host)
        wait()
        XCTAssertEqual(presses, 1)
        wait()
        XCTAssertEqual(presses, 1)
    }

    func testAPlainClickBesideTheWordsOpensTheAgentOnce() throws {
        let (host, view) = try mountTile()
        let line = view.convert(view.bounds, to: nil)
        XCTAssertLessThan(line.maxX, width - 40, "the words are as wide as the tile")
        click(host, at: NSPoint(x: width - 30, y: line.midY))
        wait()
        XCTAssertEqual(presses, 1)
        // And on the portrait.
        click(host, at: NSPoint(x: 32, y: tall - 26))
        wait()
        XCTAssertEqual(presses, 2)
    }

    func testADragSelectsTheWordsAndOpensNothing() throws {
        let (_, view) = try mountTile()
        press(view, dragTo: NSPoint(x: 90, y: 6))
        wait()
        XCTAssertGreaterThan(view.selectedRange().length, 0, "the drag selected nothing")
        let board = NSPasteboard(name: NSPasteboard.Name("FleetTilesTests"))
        let types = view.writablePasteboardTypes
        board.declareTypes(types, owner: nil)
        XCTAssertTrue(view.writeSelection(to: board, types: types))
        XCTAssertFalse((board.string(forType: .string) ?? "").isEmpty)
        XCTAssertEqual(presses, 0)
    }

    func testADoubleClickOpensNothing() throws {
        holdPresses()
        let (_, view) = try mountTile()
        press(view)
        press(view, clicks: 2)
        endTheWait()
        XCTAssertEqual(presses, 0)
    }

    private func holdPresses() { ChatProseTextView.clickWait = { 600 } }

    func testAClickOnALinkOpensItAndNotTheAgent() throws {
        let (_, view) = try mountTile()
        let layout = try XCTUnwrap(view.layoutManager)
        let container = try XCTUnwrap(view.textContainer)
        let range = (view.string as NSString).range(of: "claude.ai/artifact/abc")
        let glyphs = layout.glyphRange(
            forCharacterRange: NSRange(location: range.location + 2, length: 1),
            actualCharacterRange: nil)
        let rect = layout.boundingRect(forGlyphRange: glyphs, in: container)
        press(view, at: NSPoint(x: rect.midX, y: rect.midY))
        wait()
        XCTAssertEqual(opened.map(\.absoluteString), ["https://claude.ai/artifact/abc"])
        XCTAssertEqual(presses, 0)
    }

    func testTheArrowOnlyJumpsAlsoRightAfterAPressOnTheWords() throws {
        holdPresses()
        let (host, view) = try mountTile()
        click(host, at: jumpPoint)
        XCTAssertEqual([presses, jumps, cardShows], [0, 1, 0])
        clickWords(view, in: host)
        click(host, at: jumpPoint)
        endTheWait()
        XCTAssertEqual([presses, jumps, cardShows], [0, 2, 0])
        clickWords(view, in: host)
        click(host, at: cardPoint)
        endTheWait()
        XCTAssertEqual([presses, jumps, cardShows], [0, 2, 1])
    }

    func testANewerPressDropsTheOneStillWaiting() throws {
        holdPresses()
        let client = DaemonClient()
        client.snapshot = try snapshot(#"""
        {"agents":{"running":[
          {"session_id":"a","nickname":"Ada","started_at":1},
          {"session_id":"b","nickname":"Bo","started_at":2}]}}
        """#)
        var pressed: [String] = []
        let panel = ChiefTeamPanel(client: client, needsYou: [], sessionCards: [:],
                                   onPress: { pressed.append($0.sessionId) },
                                   onShowCard: { _ in }, onJump: { _ in },
                                   onRestartCard: { _ in }, onBringChatHere: {})
        let host = mount(panel, height: 500)
        clickWords(try words("Ada", in: host), in: host)
        clickWords(try words("Bo", in: host), in: host)
        endTheWait()
        XCTAssertEqual(pressed, ["b"])
        // A redraw that skips the equal tiles still opens the right agent.
        pressed = []
        var next = client.snapshot
        next.generatedAt += 1
        client.snapshot = next
        settle(host)
        clickWords(try words("Ada", in: host), in: host)
        endTheWait()
        XCTAssertEqual(pressed, ["a"])
    }

    func testATilesHeightFollowsTheLineLimits() throws {
        func height(_ title: String, sleeping: Bool = false) throws -> CGFloat {
            let tile = try worker(title, sleeping: sleeping)
            let host = NSHostingView(rootView: FleetTileView(tile: tile, ticking: false)
                .frame(width: 360).fixedSize(horizontal: false, vertical: true))
            host.layoutSubtreeIfNeeded()
            return host.fittingSize.height
        }
        let one = try height("Short")
        let two = try height("A title long enough to need the second line of a narrow tile")
        let long = try height(String(repeating: "a very long title ", count: 20))
        XCTAssertGreaterThan(two, one + 8)
        XCTAssertEqual(long, two, accuracy: 1)
        XCTAssertEqual(try height(String(repeating: "a very long title ", count: 20), sleeping: true),
                       try height("Short", sleeping: true), accuracy: 1)
    }
}
