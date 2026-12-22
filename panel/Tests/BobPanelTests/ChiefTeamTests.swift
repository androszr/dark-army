import XCTest
@testable import BobPanel

/// The Chief Agent's team in the right column (`ChiefTeam.swift`).
final class ChiefTeamTests: XCTestCase {
    private func card(_ id: String, column: String = "in_progress",
                      needsYou: Bool = false) throws -> BoardCard {
        try JSONDecoder().decode(BoardCard.self, from: Data(
            #"{"id":"\#(id)","title":"T \#(id)","column_name":"\#(column)","needs_you":\#(needsYou)}"#.utf8))
    }

    private func mission(_ json: String) throws -> MissionSection {
        try JSONDecoder().decode(MissionSection.self, from: Data(json.utf8))
    }

    func testTheSlotNeverMountsHisChatTwice() {
        for chief in [true, false] {
            for chat in [true, false] {
                for pinned in [true, false] {
                    let slot = ChiefPlacement.slot(middleShowsChief: chief, middleShowsChat: chat,
                                                   chatPinnedHere: pinned)
                    if chat { XCTAssertEqual(slot, .team, "chief \(chief) pinned \(pinned)") }
                    if !chief { XCTAssertEqual(slot, chat ? .team : .chat) }
                }
            }
        }
        XCTAssertEqual(ChiefPlacement.slot(middleShowsChief: true, middleShowsChat: false,
                                           chatPinnedHere: false), .team)
        XCTAssertEqual(ChiefPlacement.slot(middleShowsChief: true, middleShowsChat: false,
                                           chatPinnedHere: true), .chat)
        XCTAssertEqual(ChiefPlacement.slot(middleShowsChief: false, middleShowsChat: false,
                                           chatPinnedHere: false), .chat)
    }

    func testLeadsExcludeHisTabAndSupportAndKeepOrder() throws {
        let m = try mission(#"""
        {"session_id":"main-s","tabs":[
          {"id":"t1","session_id":"a"},
          {"id":"c","session_id":"chief-s","chief":true},
          {"id":"s","session_id":"sup","support":true},
          {"id":"t2","session_id":"b"},
          {"id":"t3","session_id":""}]}
        """#)
        XCTAssertEqual(ChiefTeamRules.leads(mission: m).map(\.tabId), ["main", "t1", "t2"])
    }

    func testWaitingLineIsNilWithNothingElseTheFirstWords() throws {
        XCTAssertNil(ChiefTeamRules.waitingLine(nil))
        let none = try JSONDecoder().decode(MessageQueue.self, from: Data(
            #"{"headline":"","items":[]}"#.utf8))
        XCTAssertNil(ChiefTeamRules.waitingLine(none))
        let q = try JSONDecoder().decode(MessageQueue.self, from: Data(
            #"{"headline":"1 hand-off waiting","items":[{"excerpt":"design it"},{"excerpt":"later"}]}"#.utf8))
        let line = try XCTUnwrap(ChiefTeamRules.waitingLine(q))
        XCTAssertEqual(line.headline, "1 hand-off waiting")
        XCTAssertEqual(line.excerpt, "design it")
    }

    func testTheTabsOwnQueueIsPreferredToTheRows() throws {
        let m = try mission(#"""
        {"session_id":"m","main_message_queue":{"headline":"main q","items":[{"excerpt":"x"}]},
         "tabs":[{"id":"t1","session_id":"a","message_queue":{"headline":"tab q","items":[{"excerpt":"y"}]}}]}
        """#)
        XCTAssertEqual(ChiefTeamRules.queue(tabId: "main", mission: m, agent: nil)?.headline, "main q")
        XCTAssertEqual(ChiefTeamRules.queue(tabId: "t1", mission: m, agent: nil)?.headline, "tab q")
    }

    func testUnderWayKeepsRunningChainCardsNewestFirstAndCapsAtFive() throws {
        var cards = [try card("done1", column: "done"), try card("other")]
        var chain: [ChiefChain.Card] = [ChiefChain.Card(cardId: "done1", by: "chief", at: 99)]
        for i in 0..<7 {
            cards.append(try card("c\(i)"))
            chain.append(ChiefChain.Card(cardId: "c\(i)", by: "lead", tab: "t1", at: Double(i)))
        }
        let got = ChiefTeamRules.underWay(chain: ChiefChain(cards: chain, landed: []), cards: cards)
        XCTAssertEqual(got.cards.map(\.id), ["c6", "c5", "c4", "c3", "c2"])
        XCTAssertEqual(got.more, 2)
    }

    func testRestartExactlyWhenItsAssistantHasGone() throws {
        XCTAssertEqual(ChiefTeamRules.verb(card: try card("a")), .open)
        XCTAssertEqual(ChiefTeamRules.verb(card: try card("a", needsYou: true)), .restart)
    }

    func testAnOpenTabReadsStartingOnlyWhileItOpens() {
        let opened = 1_000_000.0
        XCTAssertEqual(ChiefTeamRules.restingWords(openedAt: opened, asOf: opened + 1), "starting")
        XCTAssertEqual(ChiefTeamRules.restingWords(openedAt: opened, asOf: opened + 239), "starting")
        XCTAssertEqual(ChiefTeamRules.restingWords(openedAt: opened, asOf: opened + 240), "idle")
        XCTAssertEqual(ChiefTeamRules.restingWords(openedAt: opened, asOf: opened + 6 * 3600), "idle")
        XCTAssertEqual(ChiefTeamRules.restingWords(openedAt: 0, asOf: opened), "idle")
        XCTAssertEqual(ChiefTeamRules.launchWindowSeconds, 240)
    }

    func testHeadingsInterpolateThePersonaAndCount() {
        XCTAssertTrue(ChiefTeamRules.underWayHeading(count: 2)
            .contains("\(ChiefAgent.persona.uppercased())'S HAND-OFFS"))
        XCTAssertEqual(ChiefTeamRules.teamHeading(count: 4), "THE TEAM \u{00B7} 4 LEADS")
        XCTAssertEqual(ChiefTeamRules.teamHeading(count: 1), "THE TEAM \u{00B7} 1 LEAD")
        XCTAssertEqual(ChiefTeamRules.landedLine(.init(cardId: "c", title: "Design", nickname: "Cipher")),
                       "\u{2713} Cipher finished Design")
        XCTAssertEqual(ChiefTeamRules.landedLine(.init(cardId: "c", title: "Design")), "\u{2713} Design")
    }

    func testTheChainDecodesAbsentValidAndWithOneBadEntry() throws {
        XCTAssertEqual(try mission("{}").chiefChain, ChiefChain())
        let ok = try mission(#"""
        {"chief_chain":{"cards":[{"card_id":"c1","by":"lead","tab":"t1","at":5}],
                        "landed":[{"card_id":"c2","title":"D","nickname":"Cipher","at":9}]}}
        """#)
        XCTAssertEqual(ok.chiefChain.cards.first?.tab, "t1")
        XCTAssertEqual(ok.chiefChain.landed.first?.nickname, "Cipher")
        let ragged = try mission(#"""
        {"session_id":"m","chief_chain":{"cards":["junk",{"card_id":"c1"},{"by":"lead"},7],
                                         "landed":"nope"}}
        """#)
        XCTAssertEqual(ragged.chiefChain.cards.map(\.cardId), ["c1"])
        XCTAssertTrue(ragged.chiefChain.landed.isEmpty)
        XCTAssertEqual(ragged.sessionId, "m")
    }
}
