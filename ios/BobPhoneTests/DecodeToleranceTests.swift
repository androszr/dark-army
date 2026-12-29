import XCTest
@testable import BobPhone

/// A message from the Mac with a piece missing must never blank a surface.
///
/// CLAUDE.md's rule for both clients: Swift's synthesized `Decodable` throws
/// on a missing key *even when the property has a default*, so every model
/// here decodes through `KeyedDecodingContainer.value` / `.maybe`. A model
/// quietly reverting to the synthesized decoder throws on the first absent
/// key and blanks the phone, and a grep for `c.value(` cannot tell which keys
/// a body actually carries.
///
/// Seam: `JSONDecoder` over string literals.
@MainActor
final class DecodeToleranceTests: XCTestCase {

    /// A conversation turn's card shape: a missing, malformed or unknown one
    /// draws the plain turn and keeps the turn.
    func testATurnWithABadShapeIsStillATurn() throws {
        for shape in ["", #", "shape": 4"#, #", "shape": {"kind": "poster"}"#,
                      #", "shape": {"kind": "question", "options": 4}"#] {
            let turn = try decode(ConversationTurn.self,
                                  #"{"seq": 1, "kind": "agent", "text": "hi""# + shape + "}")
            XCTAssertEqual(turn.text, "hi")
            XCTAssertNil(turn.shape, shape)
        }
        let card = try decode(ConversationTurn.self,
                              #"{"seq": 1, "shape": {"kind": "question", "question": "q"}}"#)
        XCTAssertEqual(card.shape?.kind, .question)
        let kept = try decode(ConversationTurn.self,
                              String(data: JSONEncoder().encode(card), encoding: .utf8)!)
        XCTAssertEqual(kept.shape, card.shape)
    }

    private func decode<T: Decodable>(_ type: T.Type, _ json: String) throws -> T {
        try JSONDecoder().decode(type, from: Data(json.utf8))
    }

    // MARK: - the ordering rule

    func testNamesAndCardsDecodeAndTheirAbsenceIsEmpty() throws {
        let old = try decode(ConversationTurn.self,
                             #"{"seq": 1, "kind": "agent", "text": "Start 3c4112cd","#
                             + #""shape": {"kind": "report", "rows": [{"text": "a"}]}}"#)
        XCTAssertTrue(old.names.isEmpty)
        XCTAssertEqual(old.shape?.cards, [])
        XCTAssertEqual(old.shape?.rows.first?.cards, [])
        let new = try decode(ConversationTurn.self,
                             #"{"seq": 2, "kind": "agent", "text": "Start 3c4112cd","#
                             + #""names": [{"code": "3c4112cd", "kind": "card","#
                             + #""id": "full", "name": "Tiles"}],"#
                             + #""shape": {"kind": "report","#
                             + #""cards": [{"id": "full", "title": "Tiles"}],"#
                             + #""rows": [{"text": "a", "cards": [{"id": "full"}]}]}}"#)
        XCTAssertEqual(new.names, [CommChat.NameRef(code: "3c4112cd", kind: "card",
                                                    id: "full", name: "Tiles")])
        XCTAssertEqual(new.shape?.cards, [CommChat.ShapeCard(id: "full", title: "Tiles")])
        XCTAssertEqual(new.shape?.rows.first?.cards.map(\.id), ["full"])
    }

    /// The press the chat gets from a name: the drawn link, read back, opens
    /// that card, from the Mac when the board no longer holds it.
    @MainActor
    func testAPressOnACardsNameOpensTheCard() async throws {
        let card = try decode(BoardCard.self, #"{"id": "full", "title": "Tiles"}"#)
        let names = [CommChat.NameRef(code: "3c4112cd", kind: "card",
                                      id: "full", name: "Tiles")]
        let drawn = CommChat.linked("Start 3c4112cd now", names: names, titles: [:])
        XCTAssertEqual(String(drawn.characters), "Start Tiles now")
        let url = try XCTUnwrap(drawn.runs.compactMap(\.link).first)
        let id = try XCTUnwrap(CommChat.linkedCard(url))
        let router = PhoneSheetRouter()
        var asked: [String] = []
        let gone = await router.openCard(named: id, board: nil) { asked.append($0); return nil }
        XCTAssertFalse(gone)
        XCTAssertNil(router.top)
        // An older finished card the board does not hold: read from the Mac.
        let read = await router.openCard(named: id, board: nil) { asked.append($0); return card }
        XCTAssertTrue(read)
        XCTAssertEqual(router.top, .card(card))
        XCTAssertEqual(asked, [id, id])
        let held = await router.openCard(named: id, board: card) { asked.append($0); return nil }
        XCTAssertTrue(held)
        XCTAssertEqual(asked.count, 2)
    }

    func testUnchangedIsAStateAnswerAndWouldBeAnEmptySnapshot() throws {
        // `PhoneClient` decodes `StateAnswer` **before** `Snapshot`, and that
        // order is load-bearing rather than tidy: `Snapshot` decodes every key
        // tolerantly, so the very same bytes decode into a perfectly valid
        // *empty* picture — blank fleet, blank board, needs-you zero. Only the
        // ordering stops an unchanged reply blanking the screen, and ordering
        // is not something a grep can see.
        let body = #"{"unchanged": true, "state_digest": "abc"}"#

        let answer = try decode(StateAnswer.self, body)
        XCTAssertTrue(answer.unchanged)
        XCTAssertEqual(answer.stateDigest, "abc")

        let snapshot = try decode(Snapshot.self, body)
        XCTAssertEqual(snapshot.counts.working, 0)
        XCTAssertEqual(snapshot.counts.attention, 0)
        XCTAssertTrue(snapshot.agents.running.isEmpty)
        XCTAssertTrue(snapshot.agents.waiting.isEmpty)
        XCTAssertFalse(snapshot.board.available)
        XCTAssertEqual(snapshot.needsYouCount, 0)
    }

    // MARK: - the delta answer

    func testADeltaAnswerNamesItsKeptSectionsAndIsNotUnchanged() throws {
        // A delta answer leaves a section out **and names it**: the marker is
        // the present list, never the absence, because `Snapshot` would read
        // an absent board as an empty one.
        let board = String(repeating: "ab", count: 32)
        let agents = String(repeating: "cd", count: 32)
        let body = """
        {"agents": {"running": []}, "sections_unchanged": ["board"],
         "section_digests": {"board": "\(board)", "agents": "\(agents)"},
         "state_digest": "\(String(repeating: "ef", count: 32))"}
        """
        let answer = try decode(StateAnswer.self, body)
        XCTAssertFalse(answer.unchanged)
        XCTAssertEqual(answer.sectionsUnchanged, ["board"])
        XCTAssertEqual(answer.sectionDigests.count, 2)
        XCTAssertEqual(answer.sectionDigests["board"], board)
        XCTAssertEqual(answer.sectionDigests["agents"], agents)
    }

    func testAnAnswerWithoutTheDeltaKeysDecodesEmptyLists() throws {
        // An older Mac sends neither key: nothing is kept, nothing is quoted.
        let answer = try decode(
            StateAnswer.self,
            #"{"generated_at": 12, "agents": {}, "board": {}, "state_digest": "abc"}"#)
        XCTAssertFalse(answer.unchanged)
        XCTAssertEqual(answer.sectionsUnchanged, [])
        XCTAssertEqual(answer.sectionDigests, [:])
        // A wrongly shaped key decodes to the default rather than throwing.
        let odd = try decode(
            StateAnswer.self,
            #"{"sections_unchanged": "board", "section_digests": ["x"]}"#)
        XCTAssertEqual(odd.sectionsUnchanged, [])
        XCTAssertEqual(odd.sectionDigests, [:])
    }

    func testCarryMovesOneSectionAndRefusesANameItDoesNotKnow() throws {
        let held = try decode(Snapshot.self, """
        {"generated_at": 5, "counts": {"working": 2},
         "board": {"available": true, "cards": [
           {"id": "a", "root": "/p", "title": "A"},
           {"id": "b", "root": "/p", "title": "B"},
           {"id": "c", "root": "/p", "title": "C"}]}}
        """)
        XCTAssertEqual(held.board.cards.count, 3)

        var fresh = try decode(Snapshot.self,
                               #"{"generated_at": 9, "agents": {"running": []}}"#)
        XCTAssertTrue(fresh.board.cards.isEmpty)

        XCTAssertTrue(fresh.carry("board", from: held))
        XCTAssertEqual(fresh.board.cards.count, 3)
        XCTAssertTrue(fresh.board.available)
        // Only the named section moves: the counts stay the fresh answer's.
        XCTAssertEqual(fresh.counts.working, 0)
        XCTAssertEqual(fresh.generatedAt, 9)

        // A name the phone does not decode, and a name that is not a section,
        // carry nothing and change nothing.
        XCTAssertFalse(fresh.carry("signals", from: held))
        XCTAssertFalse(fresh.carry("state_digest", from: held))
        XCTAssertFalse(fresh.carry("generated_at", from: held))
        XCTAssertEqual(fresh.generatedAt, 9)
        XCTAssertEqual(fresh.counts.working, 0)

        // Every section the phone knows is one it can carry.
        for section in Snapshot.Section.allCases {
            var probe = Snapshot()
            XCTAssertTrue(probe.carry(section.rawValue, from: held), section.rawValue)
        }
    }

    func testAnOrdinaryAnswerIsNotUnchanged() throws {
        let answer = try decode(StateAnswer.self, #"{"generated_at": 12}"#)
        XCTAssertFalse(answer.unchanged)
        XCTAssertEqual(answer.stateDigest, "")
    }

    // MARK: - the snapshot

    func testAnEmptyObjectDecodesAsASnapshot() throws {
        let snapshot = try decode(Snapshot.self, "{}")
        XCTAssertEqual(snapshot.generatedAt, 0)
        XCTAssertEqual(snapshot.needsYouCount, 0)
        XCTAssertEqual(snapshot.stateDigest, "")
        XCTAssertFalse(snapshot.inbox.available)
        XCTAssertTrue(snapshot.inbox.acks.isEmpty)
        XCTAssertFalse(snapshot.security.available)
        XCTAssertTrue(snapshot.security.alerts.isEmpty)
        XCTAssertTrue(snapshot.decisionItems.isEmpty)
    }

    func testAnAbsentSecuritySectionListsNoAlertAndAPresentOneDoes() throws {
        let absent = try decode(Snapshot.self, #"{"board":{"cards":[]}}"#)
        XCTAssertFalse(absent.security.available)
        XCTAssertTrue(absent.decisionItems.isEmpty)
        XCTAssertFalse(absent.board.accessLogSupported)
        let present = try decode(Snapshot.self, """
        {"security":{"available":true,"alerts":[{"id":"b1","door":"lan",
         "door_word":"Wi-Fi","text":"5 refused","window_seconds":600}]},
         "board":{"access_log_supported":true}}
        """)
        XCTAssertTrue(present.security.available)
        XCTAssertEqual(present.security.alerts.map(\.id), ["b1"])
        XCTAssertEqual(present.security.alerts[0].windowSeconds, 600)
        XCTAssertEqual(present.security.alerts[0].doorText, "Wi-Fi")
        // A burst alert is the Profile screen's access log's, never a
        // Needs you entry (20 Sep 2026).
        XCTAssertTrue(present.decisionItems.isEmpty)
        // An older Mac sends no door word; the token stands in.
        let unworded = try decode(Snapshot.self, """
        {"security":{"available":true,"alerts":[{"id":"b2","door":"lan"}]}}
        """)
        XCTAssertEqual(unworded.security.alerts[0].doorText, "lan")
        XCTAssertEqual(present.needsYouCount, 0)
        XCTAssertTrue(present.board.accessLogSupported)
        // A wrong-typed section falls back rather than failing the frame.
        let wrong = try decode(Snapshot.self, #"{"security": 7}"#)
        XCTAssertFalse(wrong.security.available)
    }

    func testAbsentInboxLeavesNeedsYouCountUnchanged() throws {
        let body = """
        {"agents":{"waiting":[
          {"session_id":"q1","nickname":"Ask","project":"P",
           "questions":[{"text":"ok?"}]}
        ]}}
        """
        let snapshot = try decode(Snapshot.self, body)
        XCTAssertFalse(snapshot.inbox.available)
        XCTAssertTrue(snapshot.inbox.acks.isEmpty)
        XCTAssertEqual(snapshot.needsYouCount, 1)
    }

    func testWrongTypedSectionsFallBackToTheirDefaults() throws {
        // What `c.value` buys over `decodeIfPresent` alone: `decodeIfPresent`
        // throws on a present key of the wrong type, and one ragged section
        // would take the whole frame with it.
        let snapshot = try decode(
            Snapshot.self,
            #"{"counts": "nonsense", "agents": 7, "generated_at": 5}"#)
        XCTAssertEqual(snapshot.generatedAt, 5)
        XCTAssertEqual(snapshot.counts.working, 0)
        XCTAssertTrue(snapshot.agents.running.isEmpty)
    }

    // MARK: - a row

    func testAnAgentWithOnlyASessionIdDecodesWithEveryReachFalse() throws {
        let agent = try decode(Agent.self, #"{"session_id": "s"}"#)
        XCTAssertEqual(agent.sessionId, "s")
        XCTAssertFalse(agent.canClose)
        XCTAssertFalse(agent.canType)
        XCTAssertFalse(agent.canLowPriority)
    }

    func testAnAgentCarryingTheReachFlagsDecodesThemTrue() throws {
        let agent = try decode(
            Agent.self,
            #"{"session_id": "s", "can_close": true, "can_type": true, "can_low_priority": true}"#)
        XCTAssertTrue(agent.canClose)
        XCTAssertTrue(agent.canType)
        XCTAssertTrue(agent.canLowPriority)
    }

    func testTheGoalPilotFlagDecodesAndDefaultsFalse() throws {
        XCTAssertTrue(try decode(Agent.self, #"{"session_id": "s", "goal_pilot": true}"#).goalPilot)
        XCTAssertFalse(try decode(Agent.self, #"{"session_id": "s"}"#).goalPilot)
        let wrong = try decode(Agent.self, #"{"session_id": "s", "project": "app", "goal_pilot": "yes"}"#)
        XCTAssertFalse(wrong.goalPilot)
        XCTAssertEqual(wrong.project, "app")
    }

    func testTheFinishedRowKeysDecodeAndDefaultWithoutBlankingTheRow() throws {
        let present = try decode(
            Agent.self, #"{"session_id": "s", "can_dismiss": true, "finished_at": 13480.5}"#)
        XCTAssertTrue(present.canDismiss)
        XCTAssertEqual(present.finishedAt, 13_480.5)
        let absent = try decode(Agent.self, #"{"session_id": "s"}"#)
        XCTAssertFalse(absent.canDismiss)
        XCTAssertEqual(absent.finishedAt, 0)
        let wrong = try decode(
            Agent.self,
            #"{"session_id": "s", "project": "app", "can_dismiss": "yes", "finished_at": "soon"}"#)
        XCTAssertFalse(wrong.canDismiss)
        XCTAssertEqual(wrong.finishedAt, 0)
        XCTAssertEqual(wrong.project, "app")
    }

    /// A session in a plain Terminal window says so, rather than "runs in the
    /// editor" (there is no editor launcher any more); an older daemon that
    /// never sends the key keeps the old words.
    func testATerminalWindowSessionSaysItRunsInATerminalWindow() throws {
        let window = try decode(
            Agent.self, #"{"session_id": "s", "origin_by": "board", "terminal_app": true}"#)
        XCTAssertTrue(window.terminalApp)
        XCTAssertEqual(TerminalWhereabouts.of(originBy: window.originBy, hosted: window.ownTerminal,
                                              tabGone: window.tabGone,
                                              terminalApp: window.terminalApp), .window)
        let older = try decode(Agent.self, #"{"session_id": "s", "origin_by": "board"}"#)
        XCTAssertFalse(older.terminalApp)
        XCTAssertEqual(TerminalWhereabouts.of(originBy: older.originBy, hosted: older.ownTerminal,
                                              tabGone: older.tabGone,
                                              terminalApp: older.terminalApp), .editor)
    }

    // MARK: - the board

    func testAnEmptyBoardIsUnavailableRatherThanBroken() throws {
        let board = try decode(Board.self, "{}")
        XCTAssertFalse(board.available)
        XCTAssertTrue(board.cards.isEmpty)
    }

    /// An older Mac sends neither acknowledgement marker; both decode
    /// **false**, so Mark checked / Mark reviewed are drawn absent rather
    /// than present and 404ing inside the sealed reply.
    func testAnAbsentAckMarkerDecodesFalseAndAPresentOneTrue() throws {
        let older = try decode(Board.self, "{}")
        XCTAssertFalse(older.manualClearWritable)
        XCTAssertFalse(older.reviewWritable)
        let newer = try decode(
            Board.self, #"{"manual_clear_writable":true,"review_writable":true}"#)
        XCTAssertTrue(newer.manualClearWritable)
        XCTAssertTrue(newer.reviewWritable)
        let half = try decode(Board.self, #"{"review_writable":true}"#)
        XCTAssertFalse(half.manualClearWritable)
        XCTAssertTrue(half.reviewWritable)
    }

    func testACardWithOnlyAnIdTakesEveryDefault() throws {
        let card = try decode(BoardCard.self, #"{"id": "c"}"#)
        XCTAssertEqual(card.id, "c")
        XCTAssertEqual(card.revision, 0)
        XCTAssertEqual(card.priority, "")
        XCTAssertEqual(card.parallelLimit, 0)
        XCTAssertFalse(card.isQueued)
        XCTAssertFalse(card.isInFlight)
        XCTAssertFalse(card.isRefining)
        XCTAssertEqual(card.closedBy, "")
        XCTAssertNil(card.reviewedAt)
        XCTAssertFalse(card.awaitsReview)
    }

    func testACardDecodesItsAccountLineVerbatimAndAbsentIsEmpty() throws {
        let none = try decode(BoardCard.self, #"{"id":"c"}"#)
        XCTAssertEqual(none.accountLine, "")
        let present = try decode(
            BoardCard.self, #"{"id":"c","account_line":"Ran on account Work"}"#)
        XCTAssertEqual(present.accountLine, "Ran on account Work")
        let wrong = try decode(
            BoardCard.self, #"{"id":"c","title":"kept","account_line":7}"#)
        XCTAssertEqual(wrong.title, "kept")
        XCTAssertEqual(wrong.accountLine, "")
    }

    func testACardDecodesItsChangeRiskAndAbsentIsEmpty() throws {
        let none = try decode(BoardCard.self, #"{"id":"c"}"#)
        XCTAssertEqual(none.changeRisk, "")
        let present = try decode(
            BoardCard.self, #"{"id":"c","change_risk":"sensitive"}"#)
        XCTAssertEqual(present.changeRisk, "sensitive")
        let wrong = try decode(
            BoardCard.self, #"{"id":"c","title":"kept","change_risk":7}"#)
        XCTAssertEqual(wrong.title, "kept")
        XCTAssertEqual(wrong.changeRisk, "")
    }

    func testClosedByAndReviewedAtDecodeReviewState() throws {
        let missing = try decode(BoardCard.self, #"{"id":"c","closed_by":"cipher"}"#)
        XCTAssertEqual(missing.closedBy, "cipher")
        XCTAssertNil(missing.reviewedAt)
        XCTAssertTrue(missing.awaitsReview)

        let nullReview = try decode(
            BoardCard.self, #"{"id":"c","closed_by":"cipher","reviewed_at":null}"#)
        XCTAssertNil(nullReview.reviewedAt)
        XCTAssertTrue(nullReview.awaitsReview)

        let malformed = try decode(
            BoardCard.self, #"{"id":"c","closed_by":"cipher","reviewed_at":"nope"}"#)
        XCTAssertNil(malformed.reviewedAt)
        XCTAssertTrue(malformed.awaitsReview)

        let zero = try decode(
            BoardCard.self, #"{"id":"c","closed_by":"cipher","reviewed_at":0}"#)
        XCTAssertEqual(zero.reviewedAt, 0)
        XCTAssertFalse(zero.awaitsReview)

        let namedOnly = try decode(
            BoardCard.self, #"{"id":"c","closed_by_name":"Cipher"}"#)
        XCTAssertEqual(namedOnly.closedBy, "")
        XCTAssertFalse(namedOnly.awaitsReview)
    }

    // MARK: - everything else a surface reads

    func testAWorkRecordFromNothingSaysItsFilesAreUnavailable() throws {
        let record = try decode(WorkRecord.self, "{}")
        XCTAssertFalse(record.filesAvailable)
        XCTAssertEqual(record.filesTotal, 0)
    }

    func testTheProcedureLineAbsentDecodesToNothingAndPresentIsVerbatim() throws {
        XCTAssertEqual(try decode(WorkRecord.self, "{}").procedureWords, "")
        let r = try decode(WorkRecord.self, #"{"procedure_words":"Procedure: 3 of 3 kept"}"#)
        XCTAssertEqual(r.procedureWords, "Procedure: 3 of 3 kept")
    }

    // MARK: - run health

    /// A card carrying `run_health` decodes it; a card without decodes
    /// `nil` (no run, not a zero line); an older Mac's board decodes the
    /// marker false, so the card screen draws the line absent.
    func testRunHealthDecodesPresentAbsentAndTheOlderMarker() throws {
        let with = try decode(BoardCard.self, """
            {"id":"c","run_health":{"class":"large","basis":"project",
             "turns":84,"tokens_k":2100,"ctx_pct":65,"asks":3,"refusals":1,
             "attempts":2,"returns":1,"fix_rounds":2,"attention":false,
             "live":true}}
            """)
        let health = try XCTUnwrap(with.runHealth)
        XCTAssertEqual(health.sizeClass, "large")
        XCTAssertEqual(health.basis, "project")
        XCTAssertEqual(health.turns, 84)
        XCTAssertEqual(health.tokensK, 2100)
        XCTAssertEqual(health.ctxPct, 65)
        XCTAssertEqual(health.asks, 3)
        XCTAssertEqual(health.refusals, 1)
        XCTAssertEqual(health.attempts, 2)
        XCTAssertEqual(health.returns, 1)
        XCTAssertEqual(health.fixRounds, 2)
        XCTAssertFalse(health.attention)
        XCTAssertTrue(health.live)
        XCTAssertEqual(RunHealthLine.text(health),
                       "LARGE · 84t · 2.1M · ctx 65% · asks 3 · refusals 1 · attempt 2 · back 1 · fixes 2")

        XCTAssertNil(health.failedCalls)
        XCTAssertEqual(health.failedKind, "")

        let failed = try decode(BoardCard.self, """
            {"id":"c","run_health":{"class":"large","turns":84,
             "failed_calls":30,"failed_kind":"shell_exit"}}
            """)
        let struggled = try XCTUnwrap(failed.runHealth)
        XCTAssertEqual(struggled.failedCalls, 30)
        XCTAssertTrue(RunHealthLine.text(struggled).hasSuffix("failed 30, mostly failing commands"))
        let wrongTyped = try decode(BoardCard.self,
            #"{"id":"c","run_health":{"class":"large","failed_calls":"x"}}"#)
        XCTAssertNil(try XCTUnwrap(wrongTyped.runHealth).failedCalls)

        let without = try decode(BoardCard.self, #"{"id":"c"}"#)
        XCTAssertNil(without.runHealth)

        let partial = try decode(BoardCard.self, #"{"id":"c","run_health":{"class":""}}"#)
        let unsized = try XCTUnwrap(partial.runHealth)
        XCTAssertNil(unsized.turns)
        XCTAssertNil(unsized.fixRounds)
        XCTAssertEqual(RunHealthLine.text(unsized),
                       "UNSIZED · asks 0 · refusals 0 · attempt 0 · fixes –")

        let older = try decode(Board.self, "{}")
        XCTAssertFalse(older.runHealthSupported)
        let newer = try decode(Board.self, #"{"run_health_supported":true}"#)
        XCTAssertTrue(newer.runHealthSupported)
    }

    func testTheRemainingPublishedModelsAllSurviveAnEmptyObject() throws {
        XCTAssertNoThrow(try decode(UsageBar.self, "{}"))
        XCTAssertNoThrow(try decode(CardFull.self, "{}"))
        XCTAssertNoThrow(try decode(PhoneDevices.self, "{}"))
        XCTAssertNoThrow(try decode(LogPage.self, "{}"))
        XCTAssertNoThrow(try decode(Counts.self, "{}"))
        XCTAssertNoThrow(try decode(Agents.self, "{}"))
        XCTAssertNoThrow(try decode(WorkRecordFile.self, "{}"))
    }

    func testACardFullFromNothingIsUnavailableAndHoldsNoCard() throws {
        let full = try decode(CardFull.self, "{}")
        XCTAssertFalse(full.available)
        XCTAssertNil(full.card)
        XCTAssertFalse(full.plan.available)
    }

    // MARK: - this phone's own lease

    func testAnUnknownDeviceHasNoLease() throws {
        let devices = try decode(
            PhoneDevices.self,
            #"{"devices": [{"id": "abc", "lease_expires_at": 42}]}"#)
        XCTAssertEqual(devices.leaseExpiresAt(deviceId: "abc"), 42)
        XCTAssertEqual(devices.leaseExpiresAt(deviceId: "somebody-else"), 0)
    }
}

extension DecodeToleranceTests {
    func testCollaborationMissingNullRaggedAndUnknownVersion() throws {
        for raw in ["{}", #"{"collaboration":null}"#, #"{"collaboration":42}"#] {
            let snapshot = try JSONDecoder().decode(Snapshot.self, from: Data(raw.utf8))
            XCTAssertNil(snapshot.collaboration)
        }
        let future = try JSONDecoder().decode(Snapshot.self, from: Data("""
        {"collaboration":{"version":99,"available":true}}
        """.utf8))
        XCTAssertFalse(future.collaboration!.supported)
        let ragged = try JSONDecoder().decode(Snapshot.self, from: Data("""
        {"collaboration":{"version":1,"available":true,"partial":false,
          "nodes":[null,42,{"id":"valid","kind":"future"}],"edges":[]}}
        """.utf8))
        XCTAssertEqual(ragged.collaboration?.nodes.map(\.id), ["valid"])
        XCTAssertTrue(ragged.collaboration!.partial)
        XCTAssertFalse(ragged.collaboration!.nodes[0].known)
    }

    // MARK: - message_queue (the agent's waiting and not-delivered messages)

    func testAnAgentWithoutMessageQueueDecodesNil() throws {
        XCTAssertNil(try decode(Agent.self, #"{"session_id": "s1"}"#).messageQueue)
    }

    func testAnEmptyMessageQueueObjectGivesNoItems() throws {
        let a = try decode(Agent.self, #"{"session_id": "s1", "message_queue": {}}"#)
        XCTAssertEqual(a.messageQueue?.items.count, 0)
    }

    func testAWronglyTypedMessageQueueMemberFallsBackAndAnUnknownGroupIsNotUndelivered() throws {
        let a = try decode(Agent.self, #"{"session_id": "s1", "message_queue": {"items": [{"group": 5, "label": "x"}, {"group": "pigeon"}]}}"#)
        XCTAssertEqual(a.messageQueue?.items.count, 2)
        XCTAssertEqual(a.messageQueue?.items.first?.group, "")
        XCTAssertEqual(a.messageQueue?.items.first?.label, "x")
        XCTAssertEqual(a.messageQueue?.hasUndelivered, false)
    }

    func testAFullMessageQueueDecodesVerbatim() throws {
        let a = try decode(Agent.self, #"""
        {"session_id": "s1", "message_queue": {
          "headline": "1 not delivered",
          "items": [{"group": "undelivered", "label": "A message from the phone, 14:03",
                     "status": "not delivered", "excerpt": "test message", "why": "No."}],
          "more_line": "and 1 more"}}
        """#)
        let q = try XCTUnwrap(a.messageQueue)
        XCTAssertEqual(q.headline, "1 not delivered")
        XCTAssertEqual(q.items.first?.excerpt, "test message")
        XCTAssertEqual(q.items.first?.undelivered, true)
        XCTAssertEqual(q.moreLine, "and 1 more")
    }

    // MARK: - the parked one-way decision

    func testAbsentDecisionKeysDecodeToNoDecision() throws {
        let card = try decode(BoardCard.self, #"{"id": "a", "title": "t"}"#)
        XCTAssertEqual(card.decisionQuestion, "")
        XCTAssertEqual(card.decisionAnswer, "")
        XCTAssertFalse(card.decisionDue)
    }

    func testAQuestionWithNoAnswerIsDueAndAnAnsweredOneIsNot() throws {
        let due = try decode(
            BoardCard.self,
            #"{"id": "a", "title": "t", "decision_question": "Drop the column?"}"#)
        XCTAssertTrue(due.decisionDue)
        let answered = try decode(
            BoardCard.self,
            #"{"id": "a", "title": "t", "decision_question": "Drop it?", "decision_answer": "Yes"}"#)
        XCTAssertFalse(answered.decisionDue)
        let held = try decode(
            BoardCard.self,
            #"{"id": "a", "title": "t", "decision_question": "Drop it?", "decision_due": false}"#)
        XCTAssertFalse(held.decisionDue)

        // The choices: absent and damaged are none, never a lost card; a
        // press is built from the card its buttons were drawn from.
        XCTAssertNil(due.decisionChoices)
        let notAnObject = try decode(
            BoardCard.self,
            #"{"id": "a", "title": "kept", "decision_choices": 7}"#)
        XCTAssertNil(notAnObject.decisionChoices)
        XCTAssertEqual(notAnObject.title, "kept")
        let oneChoice = try decode(
            BoardCard.self,
            #"{"id": "a", "title": "t", "decision_choices": {"question": "q", "options": [{"label": "x", "answer": "x"}]}}"#)
        XCTAssertNil(oneChoice.decisionChoices)
        let full = try decode(
            BoardCard.self,
            #"{"id": "a", "title": "t", "decision_question": "Which? (1) a (2) b", "decision_choices": {"question": "Which?", "more": true, "risky": true, "options": [{"label": "Keep", "detail": "", "answer": "Keep"}, {"label": "Drop", "detail": "gone", "answer": "Drop it"}]}}"#)
        let choices = try XCTUnwrap(full.decisionChoices)
        XCTAssertEqual(choices.question, "Which?")
        XCTAssertTrue(choices.more)
        XCTAssertTrue(choices.risky)
        XCTAssertEqual(choices.options.map(\.label), ["Keep", "Drop"])
        XCTAssertEqual(
            PhoneCardAck.decisionAnswerFields(full, answer: choices.options[1].answer),
            ["card_id": "a", "answer": "Drop it",
             "expected_decision_question": "Which? (1) a (2) b"])
    }

    func testTheUndeliveredSentenceDecodesTolerantly() throws {
        let absent = try decode(BoardCard.self, #"{"id": "a", "title": "t"}"#)
        XCTAssertEqual(absent.decisionUndelivered, "")
        XCTAssertEqual(absent.decisionSendWord, "Send again")
        XCTAssertFalse(absent.answerUnsent)
        let unsent = try decode(
            BoardCard.self, #"{"id": "a", "title": "t", "answer_unsent": true}"#)
        XCTAssertTrue(unsent.answerUnsent)
        let now = try decode(
            BoardCard.self,
            #"{"id": "a", "title": "t", "decision_send_word": "Send now"}"#)
        XCTAssertEqual(now.decisionSendWord, "Send now")
        let empty = try decode(
            BoardCard.self,
            #"{"id": "a", "title": "t", "decision_undelivered": ""}"#)
        XCTAssertEqual(empty.decisionUndelivered, "")
        let present = try decode(
            BoardCard.self,
            #"{"id": "a", "title": "t", "decision_undelivered": "This answer did not reach the agent."}"#)
        XCTAssertEqual(present.decisionUndelivered,
                       "This answer did not reach the agent.")
    }

    /// Send again shows only with the Mac's sentence, on a Mac that takes the
    /// answer verb, and repeats the stored answer under the `resend` mark.
    func testSendAgainShowsOnlyWithASentenceAndEchoesTheStoredAnswer() throws {
        let takes = try decode(Board.self, #"{"decision_answer_writable": true}"#)
        let older = try decode(Board.self, #"{}"#)
        let quiet = try decode(
            BoardCard.self,
            #"{"id": "a", "title": "t", "decision_question": "Drop it?", "decision_answer": "Yes"}"#)
        let lost = try decode(
            BoardCard.self,
            #"{"id": "a", "title": "t", "decision_question": "Drop it?", "decision_answer": "Yes", "decision_undelivered": "This answer did not reach the agent."}"#)
        XCTAssertFalse(PhoneCardAck.showsDecisionResend(card: quiet, board: takes))
        XCTAssertFalse(PhoneCardAck.showsDecisionResend(card: lost, board: older))
        XCTAssertTrue(PhoneCardAck.showsDecisionResend(card: lost, board: takes))
        XCTAssertEqual(PhoneCardAck.decisionResendFields(lost),
                       ["card_id": "a", "answer": "Yes",
                        "expected_decision_question": "Drop it?",
                        "resend": "1"])
    }

    func testANoWorkNoteDecodesTolerantlyAndIsDueOnPrepOnly() throws {
        let absent = try decode(BoardCard.self, #"{"id": "a", "title": "t"}"#)
        XCTAssertEqual(absent.noWorkNote, "")
        XCTAssertFalse(absent.noWorkDue)
        let prep = try decode(
            BoardCard.self,
            #"{"id": "a", "title": "t", "column_name": "prep", "no_work_note": "fixed"}"#)
        XCTAssertTrue(prep.noWorkDue)
        let moved = try decode(
            BoardCard.self,
            #"{"id": "a", "title": "t", "column_name": "backlog", "no_work_note": "fixed"}"#)
        XCTAssertFalse(moved.noWorkDue)
        XCTAssertEqual(PhoneInbox.nothingToDoDetail("fixed"), "Nothing to do — fixed")
    }

    func testAnAbsentDecisionAnswerWritableDecodesFalse() throws {
        let board = try decode(Board.self, #"{}"#)
        XCTAssertFalse(board.decisionAnswerWritable)
        let newer = try decode(Board.self, #"{"decision_answer_writable": true}"#)
        XCTAssertTrue(newer.decisionAnswerWritable)
    }
}

// MARK: - worktree_prepare (the preparation step line and Retry)

extension DecodeToleranceTests {
    func testAbsentPrepareKeyDecodesToNothingToDraw() throws {
        XCTAssertNil(try decode(BoardCard.self, #"{"id":"a","title":"kept"}"#).worktreePrepare)
    }

    func testRunningPrepareDecodesVerbatim() throws {
        let card = try decode(BoardCard.self, #"""
            {"id":"a","title":"kept","worktree_prepare":{"state":"running",
             "step":2,"steps":3,"label":"copying files in",
             "line":"Preparing workspace \u2014 step 2 of 3: copying files in"}}
            """#)
        let prep = try XCTUnwrap(card.worktreePrepare)
        XCTAssertFalse(prep.failed)
        XCTAssertEqual(prep.step, 2)
        XCTAssertEqual(prep.line, "Preparing workspace \u{2014} step 2 of 3: copying files in")
        XCTAssertFalse(prep.retry)
    }

    func testFailedPrepareCarriesRetryAndTheTerminalChoice() throws {
        let card = try decode(BoardCard.self, #"""
            {"id":"a","title":"kept","dispatch_error":"the script failed",
             "worktree_prepare":{"state":"failed","step":3,"steps":3,
             "line":"Stopped at step 3 of 3: running the project's setup script",
             "retry":true,"own_terminal":true}}
            """#)
        let prep = try XCTUnwrap(card.worktreePrepare)
        XCTAssertTrue(prep.failed)
        XCTAssertTrue(prep.retry)
        XCTAssertTrue(prep.ownTerminal)
        XCTAssertEqual(card.dispatchError, "the script failed")
    }

    func testMalformedPrepareNeverBlanksTheCard() throws {
        for bad in ["[]", "3", "null", #"{"state":7,"step":"x","line":{},"retry":"yes"}"#] {
            let card = try decode(
                BoardCard.self,
                #"{"id":"a","title":"kept","worktree_prepare":"# + bad + "}")
            XCTAssertEqual(card.title, "kept")
            if let prep = card.worktreePrepare {
                XCTAssertEqual(prep.line, "")
                XCTAssertFalse(prep.retry)
            }
        }
    }

    func testPrepareStartInstantDecodes() throws {
        let card = try decode(BoardCard.self, #"""
            {"id":"a","title":"kept","worktree_prepare":{"state":"running",
             "step":3,"steps":3,"label":"running the project's setup script",
             "line":"Preparing workspace \u2014 step 3 of 3: running the project's setup script",
             "step_started_at":1700000000}}
            """#)
        let prep = try XCTUnwrap(card.worktreePrepare)
        XCTAssertEqual(prep.stepStartedAt, 1_700_000_000)
        XCTAssertEqual(prep.step, 3)
    }

    func testMalformedPrepareStartInstantKeepsTheLine() throws {
        for bad in [#""soon""#, "null", "[]", "{}"] {
            let card = try decode(
                BoardCard.self,
                #"{"id":"a","title":"kept","worktree_prepare":{"state":"running","step":3,"steps":3,"line":"the line","step_started_at":"# + bad + "}}")
            let prep = try XCTUnwrap(card.worktreePrepare)
            XCTAssertEqual(prep.stepStartedAt, 0)
            XCTAssertEqual(prep.line, "the line")
            XCTAssertEqual(prep.step, 3)
        }
        let absent = try decode(
            BoardCard.self,
            #"{"id":"a","worktree_prepare":{"state":"running","line":"the line"}}"#)
        XCTAssertEqual(try XCTUnwrap(absent.worktreePrepare).stepStartedAt, 0)
    }

    // MARK: - a goal card's readiness

    func testAGoalCardWithoutReadinessDecodesAsNil() throws {
        let card = try decode(BoardCard.self, #"{"id":"g","title":"Goal","kind":"goal"}"#)
        XCTAssertNil(card.readiness)
    }

    func testAGoalCardCarriesReadinessVerbatim() throws {
        let card = try decode(BoardCard.self, """
        {"id":"g","title":"Goal","kind":"goal","readiness":{"root":"/p","score":5,"total":7,
         "warn":true,"line":"READY 5 of 7 · missing: merge check, knowledge notes",
         "items":[{"key":"git","label":"Clean starting point","state":"pass"},
                  {"key":"merge_check","label":"Merge check","state":"missing",
                   "detail":"No merge check","fix":"Add the merge check"}]}}
        """)
        let ready = try XCTUnwrap(card.readiness)
        XCTAssertTrue(ready.warn)
        XCTAssertEqual(ready.line, "READY 5 of 7 · missing: merge check, knowledge notes")
        XCTAssertEqual(ready.items.map(\.stateWord), ["ready", "missing"])
        XCTAssertEqual(ready.items[1].fix, "Add the merge check")
    }

    func testARaggedReadinessItemNeverBlanksTheCard() throws {
        let card = try decode(BoardCard.self, """
        {"id":"g","title":"kept","readiness":{"line":"READY 1 of 7","items":[{}]}}
        """)
        XCTAssertEqual(card.title, "kept")
        XCTAssertEqual(card.readiness?.items.count, 1)
        XCTAssertEqual(card.readiness?.items.first?.label, "")
        XCTAssertEqual(card.readiness?.total, 0)
    }
    // MARK: - the accounts section

    func testASnapshotWithNoAccountsSectionDecodesAndLightsNothing() throws {
        let snapshot = try decode(Snapshot.self, #"{"counts": {}}"#)
        XCTAssertFalse(snapshot.accounts.available)
        XCTAssertTrue(snapshot.accounts.accounts.isEmpty)
        XCTAssertFalse(AccountsScreen.published(snapshot.accounts))
    }

    func testARaggedAccountsSectionDecodesWithoutBlankingTheSnapshot() throws {
        let body = #"""
        {"agents": {"running": []},
         "accounts": {"available": true, "enabled": true,
                      "five_hour_percent": "ninety",
                      "accounts": [{"id": "main", "label": "Main"},
                                   {"id": 7},
                                   {"id": "ab12", "label": "Work"}]}}
        """#
        let snapshot = try decode(Snapshot.self, body)
        XCTAssertTrue(snapshot.accounts.available)
        XCTAssertEqual(snapshot.accounts.fiveHourPercent, 90)
        XCTAssertEqual(snapshot.accounts.sevenDayPercent, 97)
        XCTAssertEqual(snapshot.accounts.accounts.first?.badge, "")
        XCTAssertTrue(snapshot.accounts.accounts.contains { $0.id == "ab12" })
    }

    // MARK: - the merge-conflict trip

    func testABoardWithoutTripsOrTheMarkerDecodesToNoneAndFalse() throws {
        let board = try decode(Board.self, "{}")
        XCTAssertTrue(board.mergeTrips.isEmpty)
        XCTAssertFalse(board.mergeTripResumeWritable)
        let junk = try decode(
            Board.self, #"{"merge_trips": "nope", "merge_trip_resume_writable": "yes"}"#)
        XCTAssertTrue(junk.mergeTrips.isEmpty)
        XCTAssertFalse(junk.mergeTripResumeWritable)
        let thin = try decode(Board.self, #"{"merge_trips": [{"root": "/p"}, {}]}"#)
        XCTAssertEqual(thin.mergeTrips.map(\.root), ["/p", ""])
        XCTAssertEqual(thin.mergeTrips[0].window, 5)
        XCTAssertTrue(thin.mergeTrips[0].cards.isEmpty)
    }

    // MARK: - agents at once

    func testTheParallelChoicesDecodeWithAFallback() throws {
        let listed = try decode(
            Board.self, #"{"parallel_choices": [1, 2, 3, 4, 6, 8]}"#)
        XCTAssertEqual(listed.parallelChoices, [1, 2, 3, 4, 6, 8])
        for json in ["{}", #"{"parallel_choices": []}"#,
                     #"{"parallel_choices": "nope"}"#] {
            let board = try decode(Board.self, json)
            XCTAssertEqual(board.parallelChoices, [1, 2, 3, 4], json)
        }
        let zeroed = try decode(Board.self, #"{"parallel_choices": [0, 2, 8]}"#)
        XCTAssertEqual(zeroed.parallelChoices, [2, 8])
    }

    // MARK: - the speed-up strip

    func testABoardWithoutASpeedUpOrTheMarkerDecodesToNoneAndFalse() throws {
        let board = try decode(Board.self, "{}")
        XCTAssertTrue(board.speedUp.isEmpty)
        XCTAssertFalse(board.speedUpStopWritable)
        let junk = try decode(
            Board.self, #"{"speed_up": "nope", "speed_up_stop_writable": "yes"}"#)
        XCTAssertTrue(junk.speedUp.isEmpty)
        XCTAssertFalse(junk.speedUpStopWritable)
    }

    func testASpeedUpEntryMissingKeysDecodesWithDefaults() throws {
        let board = try decode(
            Board.self, #"{"speed_up": [{"root": "/p", "line": "Sped up"}], "speed_up_stop_writable": true}"#)
        XCTAssertEqual(board.speedUp.map(\.root), ["/p"])
        XCTAssertEqual(board.speedUp[0].line, "Sped up")
        XCTAssertEqual(board.speedUp[0].running, 0)
        XCTAssertEqual(board.speedUp[0].planning, 0)
        XCTAssertEqual(board.speedUp[0].budget, "")
        XCTAssertTrue(board.speedUpStopWritable)
    }
}

// MARK: - the Switch to local model offer

extension DecodeToleranceTests {
    func testTheSwitchLocalOfferDecodesAndDefaultsToNothing() throws {
        let on = try JSONDecoder().decode(Agent.self, from: Data(
            #"{"session_id":"s1","can_switch_local":true,"switch_local_offer":"Or carry on now with the local model qwen3:8b."}"#.utf8))
        XCTAssertTrue(on.canSwitchLocal)
        XCTAssertTrue(on.switchLocalOffer.contains("qwen3:8b"))
        let off = try JSONDecoder().decode(Agent.self, from: Data(
            #"{"session_id":"s1"}"#.utf8))
        XCTAssertFalse(off.canSwitchLocal)
        XCTAssertEqual(off.switchLocalOffer, "")
    }
}

// MARK: - the model router

extension DecodeToleranceTests {
    func testTheRouterKeysDecodeAndDefaultToNothing() throws {
        let row = try JSONDecoder().decode(Agent.self, from: Data(
            #"{"session_id":"s1","router_model":"deepseek/deepseek-chat"}"#.utf8))
        XCTAssertEqual(row.routerModel, "deepseek/deepseek-chat")
        XCTAssertTrue(LocalMark.shown(row))
        XCTAssertEqual(LocalMark.word(row), "ROUTER")
        let plain = try JSONDecoder().decode(Agent.self, from: Data(
            #"{"session_id":"s1"}"#.utf8))
        XCTAssertEqual(plain.routerModel, "")
        XCTAssertFalse(LocalMark.shown(plain))
        let board = try JSONDecoder().decode(Board.self, from: Data(
            #"{"router_models":["router:a/b"],"router_note":"Not measured."}"#.utf8))
        XCTAssertEqual(board.routerModels, ["router:a/b"])
        XCTAssertEqual(board.routerNote, "Not measured.")
        XCTAssertEqual(Board.modelLabel("router:a/b"), "Router \u{00B7} a/b")
        let older = try JSONDecoder().decode(Board.self, from: Data("{}".utf8))
        XCTAssertEqual(older.routerModels, [])
        XCTAssertEqual(older.routerNote, "")
    }

    func testTheNewTerminalPressKeepsTheRouterPrefix() {
        let models = ["local:qwen3:8b", "router:a/b"]
        XCTAssertEqual(PhoneAdhocTerminal.model(tool: "claude", picked: "router:a/b",
                                                models: models), "router:a/b")
        XCTAssertEqual(PhoneAdhocTerminal.model(tool: "claude", picked: "local:qwen3:8b",
                                                models: models), "qwen3:8b")
        XCTAssertEqual(PhoneAdhocTerminal.note(picked: "router:a/b", localNote: "L",
                                               routerNote: "R"), "R")
    }

    // MARK: A goal's thread on the card screen

    func testACardReadWithoutAThreadHasNone() throws {
        let empty = try JSONDecoder().decode(CardFull.self, from: Data("{}".utf8))
        XCTAssertNil(empty.thread)
        let plain = try JSONDecoder().decode(
            CardFull.self, from: Data(#"{"available": true, "cards": []}"#.utf8))
        XCTAssertNil(plain.thread)
    }

    func testAPostMissingItsOptionalKeysStillDecodes() throws {
        let page = try JSONDecoder().decode(CardFull.self, from: Data("""
        {"available": true, "thread": {"available": true, "total": 1,
         "posts": [{"id": "m1", "author": "agent", "kind": "post",
                    "via": "goal_thread", "text": "look", "created_at": 3}]}}
        """.utf8))
        let post = try XCTUnwrap(page.thread?.posts.first)
        XCTAssertEqual(post.delivery, "")
        XCTAssertEqual(post.authorName, "")
        XCTAssertEqual(post.text, "look")
        XCTAssertEqual(page.thread?.more, false)
    }

    func testABoardCardWithoutAThreadCountReadsZero() throws {
        let card = try JSONDecoder().decode(BoardCard.self, from: Data("{}".utf8))
        XCTAssertEqual(card.threadCount, 0)
        let counted = try JSONDecoder().decode(
            BoardCard.self, from: Data(#"{"thread_count": 4}"#.utf8))
        XCTAssertEqual(counted.threadCount, 4)
    }

    func testThePhoneCopyOfTheGoalThreadRuleGivesThePanelsAnswers() {
        XCTAssertTrue(GoalThreadRule.isPost(via: "goal_thread", kind: "post"))
        XCTAssertFalse(GoalThreadRule.isPost(via: "goal_thread", kind: "note"))
        XCTAssertFalse(GoalThreadRule.isPost(via: "terminal", kind: "question"))
        XCTAssertEqual(GoalThreadRule.name(author: "user", authorName: ""), "You")
        XCTAssertEqual(GoalThreadRule.name(author: "agent", authorName: ""), "agent")
        XCTAssertEqual(GoalThreadRule.name(author: "agent", authorName: "Mira"), "Mira")
        XCTAssertEqual(GoalThreadRule.verb, "posted")
    }

    // MARK: - the model line

    func testTheModelLineKeysDecodeTolerantly() throws {
        let bare = try decode(Agent.self, #"{"session_id": "s"}"#)
        XCTAssertEqual(bare.modelLine, "")
        XCTAssertFalse(bare.modelOffPlan)
        XCTAssertEqual(bare.modelRole, "")
        let full = try decode(
            Agent.self,
            #"{"session_id": "s", "model_line": "Lead Agents · planned Opus 5.6, running Sonnet 5.6", "model_off_plan": true, "model_role": "lead"}"#)
        XCTAssertEqual(full.modelLine,
                       "Lead Agents · planned Opus 5.6, running Sonnet 5.6")
        XCTAssertTrue(full.modelOffPlan)
        XCTAssertEqual(full.modelRole, "lead")
        let one = try decode(Agent.self, #"{"session_id": "s", "model_role": "main"}"#)
        XCTAssertEqual(one.modelRole, "main")
        XCTAssertEqual(one.modelLine, "")
    }

    func testANicknameWearsTheFaceOfItsStem() {
        XCTAssertEqual(Cast.character(forNickname: "Cipher-ab12"), "cipher")
    }

    // MARK: - the person's question queue

    func testAnAbsentChiefQueueIsEmpty() throws {
        let section = try decode(MissionSection.self, #"{"available": true}"#)
        XCTAssertEqual(section.chiefAsks, [])
        XCTAssertEqual(section.chiefHeld, ChiefHeld())
    }

    func testTheChiefQueueDecodesAndAMalformedEntryIsSkipped() throws {
        let section = try decode(MissionSection.self, #"""
            {"available": true, "chief_asks": [
              {"id": "a1", "who": "Chief Agent", "question": "What next?",
               "options": [{"label": "Merge it", "detail": "reviewed"}, {"detail": "no label"}, 7],
               "lane": "next", "source": "chief", "group": "chief",
               "group_label": "Chief Agent", "expires_at": 99.5},
              {"id": "", "question": "no id"},
              "garbage",
              {"id": "b2", "who": "Lead Agents", "question": "Which?"}],
             "chief_held": {
              "waiting": [{"id": "h1", "who": "Lead Agents", "question": "Which folder?"},
                          {"id": ""}, 7],
              "settled": [{"question": "Which?", "answer": "Docs"}, "garbage"]}}
            """#)
        XCTAssertEqual(section.chiefHeld.waiting.map(\.id), ["h1"])
        XCTAssertEqual(section.chiefHeld.settled.map(\.answer), ["Docs"])
        XCTAssertEqual(section.chiefAsks.map(\.id), ["a1", "b2"])
        XCTAssertEqual(section.chiefAsks[0].options,
                       [ChiefQueueItem.Option(label: "Merge it", detail: "reviewed")])
        XCTAssertEqual(section.chiefAsks[0].lane, "next")
        XCTAssertEqual(section.chiefAsks[0].expiresAt, 99.5)
        XCTAssertEqual(section.chiefAsks[1].lane, "blocking")
        XCTAssertEqual(section.chiefAsks[1].source, "delegate")
        XCTAssertFalse(section.chiefAsks[1].groupBulk)
    }

    func testTheQueueNeverTakesTheLabelUnlessSomethingWaits() {
        XCTAssertFalse(PillRule.chief(.clear, questions: 0).questions)
        XCTAssertEqual(PillRule.chief(.clear, questions: 2).state, .needsYou(2))
        XCTAssertEqual(ChiefQueuePane.heldLine(waiting: 0, settled: 0), "")
        XCTAssertEqual(ChiefQueuePane.heldLine(waiting: 1, settled: 2),
                       "1 question is with the Chief Agent")
        XCTAssertEqual(ChiefQueuePane.heldLine(waiting: 2, settled: 0),
                       "2 questions are with the Chief Agent")
    }

    func testTheQueueSectionsFollowTheMacsOrder() {
        let items = [
            ChiefQueueItem(id: "b1", question: "q", group: "A", groupBulk: true),
            ChiefQueueItem(id: "b2", question: "q", group: "A", groupBulk: true),
            ChiefQueueItem(id: "n1", question: "q", lane: "next", source: "chief"),
        ]
        let sections = ChiefQueuePane.sections(items)
        XCTAssertEqual(sections.map(\.lane), ["blocking", "next"])
        XCTAssertTrue(sections[0].groups[0].bulk)
        XCTAssertEqual(sections[0].groups[0].items.map(\.id), ["b1", "b2"])
        XCTAssertFalse(sections[1].groups[0].bulk)
    }

    // MARK: - snooze and several-part items (21 Dec 2026)

    func testSnoozeKeysDecodeAbsentKeysDefaultAndABadPartIsSkipped() throws {
        let section = try decode(MissionSection.self, #"""
            {"available": true,
             "chief_queue_snooze_choices": [
               {"key": "hour", "label": "For an hour"}, {"key": "", "label": "x"}, 7,
               {"key": "morning", "label": "Until tomorrow morning"}],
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
        XCTAssertEqual(section.chiefQueueSnoozeChoices.map(\.key), ["hour", "morning"])
        XCTAssertEqual(section.chiefAsks[0].snoozedUntil, 1234.5)
        XCTAssertEqual(section.chiefAsks[0].questions.map(\.header), ["Scope", "Where"])
        XCTAssertEqual(section.chiefAsks[1].questions, [])
        XCTAssertEqual(section.chiefAsks[1].snoozedUntil, 0)
        let bare = try decode(MissionSection.self, #"{"available": true}"#)
        XCTAssertEqual(bare.chiefQueueSnoozeChoices, [])
    }

    /// The same table as the Mac's `ChiefQueueTests`.
    func testCountWordsTable() {
        let table: [(Int, Int, String)] = [
            (2, 0, "2 queued"), (2, 1, "2 queued \u{00B7} 1 snoozed"),
            (0, 1, "1 snoozed"), (0, 0, ""), (1, 3, "1 queued \u{00B7} 3 snoozed"),
        ]
        for (awake, snoozed, words) in table {
            XCTAssertEqual(ChiefQueuePane.countWords(awake: awake, snoozed: snoozed), words)
        }
    }

    /// The same table as the Mac's `ChiefQueueTests`.
    func testCanSendIsFalseUntilEveryPartHasAnAnswer() {
        typealias P = ChiefQueuePane.PartPick
        let parts = [2, 2, 3].enumerated().map { i, n in
            ChiefQueuePart(question: "Q\(i)?", header: "H\(i)",
                           options: (0..<n).map { .init(label: "o\($0)") })
        }
        let table: [([P], Bool)] = [
            ([P(option: 1), P(option: 2), P(option: 3)], true),
            ([P(option: 1), P(), P(option: 3)], false),
            ([P(option: 1), P(text: "mine"), P(option: 3)], true),
            ([P(option: 1), P(text: "   "), P(option: 3)], false),
            ([P(option: 3), P(option: 1), P(option: 1)], false),
            ([P(option: 1), P(option: 1)], false),
            ([], false),
        ]
        for (picks, expected) in table {
            XCTAssertEqual(ChiefQueuePane.canSend(parts: parts, picks: picks), expected)
        }
    }

    func testSnoozedItemsSitLastAndTheAwakeCountFeedsThePane() {
        let items = [
            ChiefQueueItem(id: "s", question: "q", snoozedUntil: 9),
            ChiefQueueItem(id: "a", question: "q"),
            ChiefQueueItem(id: "n", question: "q", lane: "next", source: "chief"),
        ]
        XCTAssertEqual(ChiefQueuePane.sections(items).map(\.lane),
                       ["blocking", "next", "snoozed"])
        XCTAssertEqual(ChiefQueuePane.awakeCount(items), 2)
        XCTAssertEqual(ChiefQueuePane.snoozedCount(items), 1)
        XCTAssertEqual(PillRule.chief(
            .clear, questions: ChiefQueuePane.awakeCount(items)).state, .needsYou(2))
        XCTAssertFalse(PillRule.chief(
            .clear, questions: ChiefQueuePane.awakeCount([items[0]])).questions)
        XCTAssertTrue(ChiefQueuePane.canSnooze(items[1]))
        XCTAssertFalse(ChiefQueuePane.canSnooze(items[2]))
        XCTAssertFalse(ChiefQueuePane.canSnooze(items[0]))
    }
}
