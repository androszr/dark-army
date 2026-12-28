import XCTest
@testable import BobPanel

/// The agents beside the Chief Agent, as rules (`AgentOrder.swift`,
/// `LeadTabs.swift`), on snapshot JSON decoded through the real models.
@MainActor
final class AgentOrderTests: XCTestCase {
    private func snapshot(_ json: String) throws -> Snapshot {
        try JSONDecoder().decode(Snapshot.self, from: Data(json.utf8))
    }

    private func mission(_ json: String) throws -> MissionSection {
        try JSONDecoder().decode(MissionSection.self, from: Data(json.utf8))
    }

    private func build(_ s: Snapshot, waiting: [String] = []) -> [AgentOrder.Section] {
        AgentOrder.groups(snapshot: s, sessionCards: s.board.cardsBySession(),
                          needs: AgentFixtures.needs(waiting))
    }

    private func tiles(_ sections: [AgentOrder.Section]) -> [AgentTile] {
        sections.flatMap(\.tiles)
    }

    private func group(_ sections: [AgentOrder.Section], _ group: AgentGroup) -> [AgentTile] {
        sections.first { $0.group == group }?.tiles ?? []
    }

    private func tile(_ sections: [AgentOrder.Section], _ id: String) throws -> AgentTile {
        try XCTUnwrap(tiles(sections).first { $0.id == id }, "no agent \(id)")
    }

    private func order(_ sections: [AgentOrder.Section]) -> [String] {
        sections.map { "\($0.group.rawValue): " + $0.tiles.map(\.id).joined(separator: " ") }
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
         "started_at":60}],
      "finished":[
        {"session_id":"quiet-s","nickname":"Ha","alive":true,"idle_seconds":300,
         "finished_at":100,"started_at":15},
        {"session_id":"dead-s","nickname":"Io","alive":false,"finish_word":"done",
         "finished_at":200,"started_at":5,"own_terminal":true},
        {"session_id":"nostamp-s","nickname":"Jo","started_at":6},
        {"session_id":"lead-s","nickname":"Bo","alive":true}],
      "abandoned":[{"session_id":"stuck-s","nickname":"Kit"}]}}
    """#

    // MARK: the order

    /// An agent that waits is always first: one since yesterday and one that
    /// began a minute ago stand above every other group, a lead among them.
    func testAnAgentThatWaitsStandsAboveEveryOther() throws {
        var s = try snapshot(Self.busy)
        for (id, idle) in [("w-new", 60.0), ("w-old", 86_400), ("w-none", 0), ("w-also", 0)] {
            var agent = Agent.stub(sessionId: id)
            agent.startedAt = 9_999
            agent.idleSeconds = idle
            s.agents.waiting.append(agent)
        }
        let lead = try XCTUnwrap(s.agents.running.firstIndex { $0.sessionId == "lead-s" })
        s.agents.running[lead].idleSeconds = 600
        XCTAssertEqual(order(build(s, waiting: ["w-new", "w-old", "w-none", "w-also", "lead-s"])), [
            "needs_you: w-old lead-s w-new w-also w-none",
            "leads: main-s rowless-s",
            "cards: pilot-s card-s",
            "others: review-s sup-s",
            "idle: adhoc-s quiet-s",
            "finished: dead-s nostamp-s",
        ])
        let asking = try tile(build(s, waiting: ["lead-s"]), "lead-s")
        XCTAssertEqual(asking.mark, .waiting, "a running one that waits wears the mark")
        XCTAssertEqual(asking.word, AgentStateMark.waiting.word, "and its word")
        // Long at rest, asleep or finished and still there: never in a fold.
        let resting = build(try snapshot(Self.busy), waiting: ["adhoc-s", "quiet-s"])
        XCTAssertEqual(group(resting, .needsYou).map(\.id), ["quiet-s", "adhoc-s"])
        XCTAssertTrue(group(resting, .idle).isEmpty)
    }

    func testALeadIsWaitingOnlyWhenTheListSaysSo() throws {
        let s = try snapshot(Self.busy)
        // Newest start first: the pilot began last, though it is silent
        // longest and its name comes after the other's.
        XCTAssertEqual(order(build(s)), [
            "leads: main-s lead-s rowless-s", "cards: pilot-s card-s",
            "others: review-s sup-s", "idle: adhoc-s quiet-s", "finished: dead-s nostamp-s"])
        XCTAssertEqual(AgentOrder.live(build(s)), 9)
        XCTAssertEqual(AgentGroup.allCases.map(\.title), [
            "Needs you", "Leads", "Working on cards", "Reviews and others", "Idle",
            "Recently finished"])
        XCTAssertEqual(AgentGroup.allCases.filter(\.folds), [.idle, .finished])
    }

    func testEverySessionStandsOnceAndTheChiefNowhere() throws {
        let sections = build(try snapshot(Self.busy), waiting: ["sup-s", "chief-s", "dead-s"])
        XCTAssertEqual(tiles(sections).map(\.id).sorted(), [
            "adhoc-s", "card-s", "dead-s", "lead-s", "main-s", "nostamp-s", "pilot-s",
            "quiet-s", "review-s", "rowless-s", "sup-s"])
        XCTAssertTrue(tiles(sections).allSatisfy { !$0.word.isEmpty })
        // A finished one's hand-check is the Needs you list's, not an agent.
        XCTAssertEqual(group(sections, .needsYou).map(\.id), ["sup-s"])
        XCTAssertEqual(group(sections, .finished).map(\.id), ["dead-s", "nostamp-s"])
    }

    // MARK: what it asks

    func testAWaitingOneSaysItsQuestionOrWhatItWantsToDo() throws {
        let s = try AskFixtures.snapshot()
        let sections = build(s, waiting: ["cipher-1", "ledger-1"])
        let asks = Dictionary(uniqueKeysWithValues: group(sections, .needsYou)
            .map { ($0.id, $0.ask) })
        XCTAssertEqual(asks["cipher-1"], s.agents.row(session: "cipher-1")?.0.questionList[0].text)
        XCTAssertTrue(try XCTUnwrap(asks["ledger-1"]).hasPrefix("Wants to "))
        for (question, tool, words) in [
            ("Run this command?", "Bash", "Wants to run a command"),
            ("Change this file?", "Edit", "Wants to change a file"),
            ("Use this tool?", "WebFetch", "Wants to use WebFetch")] {
            var ask = try XCTUnwrap(AskModel.ask(session: "ledger-1", in: s))
            ask.permission?.question = question
            ask.tool = tool
            XCTAssertEqual(AgentOrder.askWords(ask), words)
        }
    }

    func testAFailedTurnStandsInNeedsYouWithItsOwnMark() throws {
        let s = try snapshot(#"""
        {"agents":{"waiting":[{"session_id":"f","waiting_reason":"failure"},
                              {"session_id":"t","last_summary":"Which\none?"}]}}
        """#)
        let sections = build(s, waiting: ["f", "t"])
        let failed = try tile(sections, "f")
        XCTAssertEqual([failed.mark, try tile(sections, "t").mark], [.failed, .waiting])
        XCTAssertEqual(failed.word, "failed")
        XCTAssertEqual(failed.ask, "Its last turn failed")
        XCTAssertEqual(try tile(sections, "t").ask, "Which one?")
    }

    // MARK: rest

    func testAliveDecidesIdleOrRecentlyFinished() throws {
        let sections = build(try snapshot(Self.busy))
        let quiet = try tile(sections, "quiet-s")
        XCTAssertEqual(quiet.word, "idle")
        XCTAssertNil(quiet.ctx)
        XCTAssertEqual(quiet.ageSince, 100)
        let dead = try tile(sections, "dead-s")
        XCTAssertNil(dead.mark)
        XCTAssertEqual(dead.word, "done")
    }

    func testALeadWithNoRowDrawsAQuietTileThatSaysStartingOnlyWhileItOpens() throws {
        let sections = build(try snapshot(Self.busy))
        let rowless = try tile(sections, "rowless-s")
        XCTAssertEqual(rowless.word, "idle")
        XCTAssertEqual(rowless.mark, .idle)
        XCTAssertNil(rowless.ageSince)
        XCTAssertFalse(rowless.canJump)
        XCTAssertEqual(rowless.restingSince, 0)
        XCTAssertEqual(AgentOrder.rowlessWords(openedAt: 0, asOf: 1000), "waiting for a message")
        XCTAssertEqual(AgentOrder.rowlessWords(openedAt: 1000, asOf: 1001), "starting")
    }

    func testARowWhoseIdleNumberIsItsAgeNeverRests() throws {
        let s = try snapshot(#"""
        {"agents":{"sleeping":[{"session_id":"bg","idle_seconds":900,"idle_is_age":true},
                               {"session_id":"nap","idle_seconds":60},
                               {"session_id":"long","idle_seconds":121}],
                   "finished":[{"session_id":"fg","idle_seconds":900,"alive":true}]}}
        """#)
        let sections = build(s)
        let bg = try tile(sections, "bg")
        XCTAssertEqual(bg.group, .others)
        XCTAssertFalse(bg.help.contains("quiet"))
        XCTAssertEqual(try tile(sections, "nap").group, .others, "asleep for a minute")
        XCTAssertEqual(try tile(sections, "long").group, .idle, "asleep for two")
        let fg = try tile(sections, "fg")
        XCTAssertEqual(fg.group, .idle)
        XCTAssertTrue(fg.help.contains("quiet 15m"))
    }

    func testTheSpokenValueSaysWhenAndHowFull() throws {
        let sections = build(try snapshot(Self.busy))
        let card = AgentOrder.spokenValue(try tile(sections, "card-s"))
        XCTAssertTrue(card.hasPrefix("started "), card)
        XCTAssertTrue(card.hasSuffix("context 40 percent"), card)
        XCTAssertTrue(AgentOrder.spokenValue(try tile(sections, "dead-s"))
            .hasPrefix("finished "))
        XCTAssertTrue(AgentOrder.spokenValue(try tile(sections, "quiet-s"))
            .hasPrefix("quiet since "))
        XCTAssertEqual(AgentOrder.spokenValue(try tile(sections, "rowless-s")), "")
    }

    // MARK: a card without its agent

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

    func testAGoneCardIsOneTileWithRestartAndNoFinishedTwin() throws {
        var s = try snapshot(Self.gone)
        var starting = s.board.cards[0]
        starting.id = "g3"
        starting.sessionId = ""
        starting.needsYou = false
        starting.linkState = "dispatching"
        s.board.cards.append(starting)
        let sections = build(s)
        let cards = group(sections, .cards)
        XCTAssertEqual(cards.map(\.id), ["card:g3", "card:g1", "card:g2"])
        XCTAssertEqual(cards.map(\.name), ["A new agent", "Vera", "No agent"])
        XCTAssertEqual(cards.map(\.word), ["starting", "gone", "gone"])
        XCTAssertEqual(cards.map(\.mark), [nil, .failed, .failed])
        XCTAssertEqual(cards.map(\.waits), [false, false, false], "a gone one never waits")
        XCTAssertEqual(cards[1].detail, "Terminal closed \u{00B7} card still in progress")
        XCTAssertEqual(cards.map { AgentVerb.offered($0) }, [[.open], [.open, .restart],
                                                            [.open, .restart]])
        XCTAssertFalse(tiles(sections).contains { ["tomb-s", "card:p", "card:q"].contains($0.id) })
        XCTAssertEqual(AgentPress.target(cards[1]), .card("g1"))
    }

    // MARK: what a tile says

    func testTheSmallLineIsTheHandOffFirstThenForThenKindThenHealth() throws {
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
        let sections = build(try snapshot(json), waiting: ["w"])
        XCTAssertEqual(try tile(sections, "m").detail,
                       "\u{29D7} 1 hand-off waiting \u{00B7} design it")
        XCTAssertTrue(try tile(sections, "m").handoff)
        XCTAssertEqual(try tile(sections, "sa").detail, "for Docs")
        XCTAssertEqual(try tile(sections, "sb").detail, "")
        XCTAssertEqual(try tile(sections, "sc").detail,
                       "for \(ChiefAgent.persona) \u{00B7} LARGE \u{00B7} asks 3")
        XCTAssertEqual(try tile(sections, "sd").detail, "")
        XCTAssertEqual(try tile(sections, "w").detail, "review")
        XCTAssertEqual(try tile(sections, "w").ask, "Which one?")
        XCTAssertEqual(try tile(sections, "sa").title, "A")
        XCTAssertEqual(AgentVerb.offered(try tile(sections, "sa")), [.open, .card])
    }

    func testALeadReadsItsNameAndItsProjects() throws {
        let s = try snapshot(#"""
        {"mission":{"session_id":"m","alive":true,"tabs":[]},
         "agents":{"running":[{"session_id":"m","nickname":"Alpha"}]},
         "board":{"available":true,"cards":[
           {"id":"a","title":"A","project":"toys","lead_label":"Alpha"},
           {"id":"b","title":"B","project":"trains","lead_label":"alpha"},
           {"id":"c","title":"C","project":"trains","lead_label":"Alpha"}]}}
        """#)
        let lead = try tile(build(s), "m")
        XCTAssertEqual(lead.name, "Alpha")
        XCTAssertEqual(lead.place, "trains + toys")
        XCTAssertEqual(lead.projects, ["trains", "toys"])
    }

    func testAPressGoesWhereTheTileSays() throws {
        let sections = build(try snapshot(Self.busy))
        func target(_ id: String) throws -> AgentPress {
            AgentPress.target(try tile(sections, id))
        }
        XCTAssertEqual(try target("main-s"), .missionTab(""))
        XCTAssertEqual(try target("lead-s"), .missionTab("t1"))
        XCTAssertEqual(try target("sup-s"), .missionTab("s"))
        XCTAssertEqual(try target("card-s"), .session("card-s"))
        let gone = build(try snapshot(Self.gone))
        // Jump: a terminal of Dark Army's own or one it can bring forward.
        XCTAssertTrue(try tile(sections, "main-s").canJump, "its own terminal alone")
        XCTAssertTrue(try tile(sections, "card-s").canJump, "an editor's terminal alone")
        XCTAssertFalse(try tile(sections, "adhoc-s").canJump, "no terminal")
        XCTAssertFalse(try tile(gone, "card:g1").canJump, "nobody is there")
        XCTAssertEqual(AgentPress.target(try tile(gone, "card:g1")), .card("g1"))
        XCTAssertEqual(AgentPress.analytics(try tile(sections, "lead-s")), "lead_open")
        XCTAssertEqual(AgentPress.analytics(try tile(sections, "sup-s")), "support_open")
        XCTAssertEqual(AgentPress.analytics(try tile(sections, "card-s")), "agent_open")
        XCTAssertEqual(AgentPress.analytics(try tile(sections, "dead-s")), "finished_open")
        XCTAssertEqual(AgentPress.analytics(try tile(gone, "card:g1")), "card_window")
    }

    func testTilesStayEqualWhileOnlyUnseenFiguresMove() throws {
        func one(_ extra: String) throws -> AgentTile {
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

    // MARK: one project

    func testTheFilterNamesWhoWaitsOutsideIt() {
        func one(_ id: String, _ project: String, waits: Bool = false) -> AgentTile {
            AgentTile(id: id, group: waits ? .needsYou : .cards, waits: waits,
                      projects: project.isEmpty ? [] : [project])
        }
        let all = [AgentOrder.Section(group: .needsYou, tiles: [
                       one("a", "toys", waits: true), one("b", "trains", waits: true),
                       one("c", "", waits: true), one("d", "trains", waits: true)]),
                   AgentOrder.Section(group: .cards, tiles: [one("e", "toys")])]
        XCTAssertEqual(AgentOrder.only("", of: all).sections, all)
        let toys = AgentOrder.only("toys", of: all)
        XCTAssertEqual(toys.sections.map { $0.tiles.map(\.id) }, [["a"], ["e"]])
        XCTAssertEqual(toys.waitOutside, 3)
        XCTAssertTrue(AgentOrder.only("boats", of: all).sections.isEmpty)
        XCTAssertEqual([0, 1, 3].map(AgentOrder.outsideWords),
                       ["", "1 more waits in other projects", "3 more wait in other projects"])
    }

    /// A held list keeps every place and still says what is true now.
    func testAHeldOrderTurnsATileCoralInItsPlace() {
        let calm = AgentTile(id: "b", group: .cards), first = AgentTile(id: "a", group: .cards)
        var hold = OrderHold<String>()
        hold.update(AgentOrder.order([.init(group: .cards, tiles: [first, calm])]))
        hold.hold(.pointer, true)
        let asks = AgentTile(id: "b", group: .needsYou, waits: true)
        let now = [AgentOrder.Section(group: .needsYou, tiles: [asks]),
                   AgentOrder.Section(group: .cards, tiles: [first])]
        hold.update(AgentOrder.order(now))
        XCTAssertEqual(AgentOrder.arranged(now, hold.drawn),
                       [.init(group: .cards, tiles: [first, asks])])
        hold.hold(.pointer, false)
        XCTAssertEqual(AgentOrder.arranged(now, hold.drawn), now)
        // In a closed fold only the one that began to wait is drawn.
        let idle = AgentOrder.Section(group: .idle, tiles: [first, asks])
        XCTAssertEqual(AgentOrder.drawn(idle, open: []), [asks])
        XCTAssertEqual(AgentOrder.drawn(idle, open: [.idle]), [first, asks])
    }

    // MARK: the Leads' tabs

    func testLeadsExcludeHisTabAndSupportAndKeepOrder() throws {
        let m = try mission(#"""
        {"session_id":"main-s","tabs":[
          {"id":"t1","session_id":"a"},
          {"id":"c","session_id":"chief-s","chief":true},
          {"id":"s","session_id":"sup","support":true},
          {"id":"t2","session_id":"b"},
          {"id":"t3","session_id":""}]}
        """#)
        XCTAssertEqual(LeadTabs.leads(mission: m).map(\.tabId), ["main", "t1", "t2"])
    }

    func testWaitingLineIsNilWithNothingElseTheFirstWords() throws {
        XCTAssertNil(LeadTabs.waitingLine(nil))
        let none = try JSONDecoder().decode(MessageQueue.self, from: Data(
            #"{"headline":"","items":[]}"#.utf8))
        XCTAssertNil(LeadTabs.waitingLine(none))
        let q = try JSONDecoder().decode(MessageQueue.self, from: Data(
            #"{"headline":"1 hand-off waiting","items":[{"excerpt":"design it"},{"excerpt":"later"}]}"#.utf8))
        let line = try XCTUnwrap(LeadTabs.waitingLine(q))
        XCTAssertEqual(line.headline, "1 hand-off waiting")
        XCTAssertEqual(line.excerpt, "design it")
    }

    func testTheTabsOwnQueueIsPreferredToTheRows() throws {
        let m = try mission(#"""
        {"session_id":"m","main_message_queue":{"headline":"main q","items":[{"excerpt":"x"}]},
         "tabs":[{"id":"t1","session_id":"a","message_queue":{"headline":"tab q","items":[{"excerpt":"y"}]}}]}
        """#)
        XCTAssertEqual(LeadTabs.queue(tabId: "main", mission: m, agent: nil)?.headline, "main q")
        XCTAssertEqual(LeadTabs.queue(tabId: "t1", mission: m, agent: nil)?.headline, "tab q")
    }

    func testAnOpenTabReadsStartingOnlyWhileItOpens() {
        let opened = 1_000_000.0
        XCTAssertEqual(LeadTabs.restingWords(openedAt: opened, asOf: opened + 1), "starting")
        XCTAssertEqual(LeadTabs.restingWords(openedAt: opened, asOf: opened + 239), "starting")
        XCTAssertEqual(LeadTabs.restingWords(openedAt: opened, asOf: opened + 240), "idle")
        XCTAssertEqual(LeadTabs.restingWords(openedAt: opened, asOf: opened + 6 * 3600), "idle")
        XCTAssertEqual(LeadTabs.restingWords(openedAt: 0, asOf: opened), "idle")
        XCTAssertEqual(LeadTabs.launchWindowSeconds, 240)
    }

    func testTheChainDecodesAbsentValidAndWithOneBadEntry() throws {
        XCTAssertEqual(try mission("{}").chiefChain, ChiefChain())
        let ok = try mission(#"""
        {"chief_chain":{"cards":[{"card_id":"c1","by":"lead","tab":"t1","at":5}]}}
        """#)
        XCTAssertEqual(ok.chiefChain.cards.first?.tab, "t1")
        let ragged = try mission(#"""
        {"session_id":"m","chief_chain":{"cards":["junk",{"card_id":"c1"},{"by":"lead"},7]}}
        """#)
        XCTAssertEqual(ragged.chiefChain.cards.map(\.cardId), ["c1"])
        XCTAssertEqual(ragged.sessionId, "m")
    }

    func testAnUnknownLandedKeyIsIgnored() throws {
        let m = try mission(#"""
        {"session_id":"m","chief_chain":{"cards":[{"card_id":"c1"}],
          "landed":[{"card_id":"c2","title":"D"}]}}
        """#)
        XCTAssertEqual(m.chiefChain.cards.map(\.cardId), ["c1"])
        XCTAssertEqual(m.sessionId, "m")
    }
}
