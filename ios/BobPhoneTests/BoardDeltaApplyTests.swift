import XCTest
@testable import BobPhone

/// A board that arrives as a per-card delta (`cards_delta`) is rebuilt from
/// the wire copy before anything reads it: the screen never holds a partial
/// list, a stale id takes the mismatch rule, and a delta is never a whole
/// picture for the floor or the held picture.
@MainActor
final class BoardDeltaApplyTests: XCTestCase {
    private func record() -> PairingRecord {
        PairingRecord(token: "board-delta-fixture", host: "10.0.0.2",
                      hosts: ["10.0.0.2"], port: 19875, deviceId: "dev",
                      relayKey: "", relayURL: "", sendCtr: 0, recvCtr: 0,
                      homeKey: "", homeSendCtr: 0, homeRecvCtr: 0)
    }

    private func card(_ id: String, _ title: String) -> String {
        #"{"id": "\#(id)", "title": "\#(title)", "column_name": "backlog"}"#
    }

    private func whole(_ digest: String, board: String, cards: [String]) -> Data {
        Data(#"""
        {"generated_at": 100, "state_digest": "\#(digest)",
         "section_digests": {"board": "\#(board)"},
         "board": {"available": true, "cards": [\#(cards.joined(separator: ","))]}}
        """#.utf8)
    }

    private func delta(_ digest: String, board: String, changed: [String],
                       order: [String]) -> Data {
        let ids = order.map { "\"\($0)\"" }.joined(separator: ",")
        return Data(#"""
        {"generated_at": 101, "state_digest": "\#(digest)",
         "section_digests": {"board": "\#(board)"},
         "board": {"available": true, "cards_delta": true,
                   "card_order": [\#(ids)],
                   "cards": [\#(changed.joined(separator: ","))]}}
        """#.utf8)
    }

    private func ids(_ client: PhoneClient) -> [String] { client.snapshot.board.cards.map(\.id) }

    func testADeltaIsMergedIntoTheDaemonsOrder() {
        let client = PhoneClient()
        _ = client.applyStateForTests(
            whole("d1", board: "B1", cards: [card("a", "old a"), card("b", "old b"), card("c", "old c")]),
            record: record(), route: .lan)
        let outcome = client.applyStateForTests(
            delta("d2", board: "B2", changed: [card("b", "new b")], order: ["c", "a", "b"]),
            record: record(), route: .lan)
        XCTAssertEqual(outcome, .applied)
        XCTAssertEqual(ids(client), ["c", "a", "b"])
        XCTAssertEqual(client.snapshot.board.cards.map(\.title), ["old c", "old a", "new b"])
        XCTAssertFalse(client.snapshot.board.cardsDelta, "no screen ever sees the marker")
        XCTAssertTrue(client.snapshot.board.cardOrder.isEmpty)
    }

    func testAQueuedPlaceThatChangesArrivesThroughADelta() {
        let queued = { (place: Int) in
            #"{"id": "a", "title": "a", "column_name": "backlog", "queue_state": "queued", "queue_place": \#(place), "queue_ready": true}"#
        }
        let client = PhoneClient()
        _ = client.applyStateForTests(
            whole("d1", board: "B1", cards: [queued(2)]), record: record(), route: .lan)
        let outcome = client.applyStateForTests(
            delta("d2", board: "B2", changed: [queued(1)], order: ["a"]),
            record: record(), route: .lan)
        XCTAssertEqual(outcome, .applied)
        XCTAssertEqual(client.snapshot.board.cards.first?.queuePlace, 1)
    }

    func testASecondDeltaMergesAgainstTheMergedBoard() {
        let client = PhoneClient()
        _ = client.applyStateForTests(
            whole("d1", board: "B1", cards: [card("a", "old a"), card("b", "old b")]),
            record: record(), route: .lan)
        _ = client.applyStateForTests(
            delta("d2", board: "B2", changed: [card("a", "new a")], order: ["a", "b"]),
            record: record(), route: .lan)
        // The wire copy was a whole board, so a card the first delta changed
        // is held by the second, which changes the other one.
        let outcome = client.applyStateForTests(
            delta("d3", board: "B3", changed: [card("b", "new b")], order: ["a", "b"]),
            record: record(), route: .lan)
        XCTAssertEqual(outcome, .applied)
        XCTAssertEqual(client.snapshot.board.cards.map(\.title), ["new a", "new b"])
    }

    func testAnIdThePhoneNeverHeldAppliesNothingAndDropsTheDigest() {
        let client = PhoneClient()
        _ = client.applyStateForTests(
            whole("d1", board: "B1", cards: [card("a", "old a")]),
            record: record(), route: .lan)
        XCTAssertNotNil(client.stateRequestBodyForTests()["digest"])
        XCTAssertEqual(client.stateRequestBodyForTests()["cards"] as? String, "delta")

        let outcome = client.applyStateForTests(
            delta("d2", board: "B2", changed: [], order: ["a", "never-held"]),
            record: record(), route: .lan)

        XCTAssertEqual(outcome, .unchanged)
        XCTAssertEqual(ids(client), ["a"], "nothing was applied")
        let next = client.stateRequestBodyForTests()
        XCTAssertNil(next["digest"], "the next request quotes no digest")
        XCTAssertNil(next["cards"], "and asks for no delta: a whole picture")
    }

    /// The away race: the request quoted board B1, a socket push then landed
    /// a whole B2, and the Mac's delta (relative to B1) arrives afterwards.
    /// Merged into B2 it would build a wrong board for every later delta.
    func testADeltaAnsweringAnOlderQuoteThanTheHeldBoardAppliesNothing() {
        let client = PhoneClient()
        _ = client.applyStateForTests(
            whole("d1", board: "B1", cards: [card("a", "old a"), card("b", "old b")]),
            record: record(), route: .relay)
        _ = client.applyStateForTests(   // the push, whole, a newer board
            whole("d2", board: "B2", cards: [card("a", "pushed a"), card("b", "old b"), card("c", "pushed c")]),
            record: record(), route: .relay)

        let outcome = client.applyStateForTests(
            delta("d3", board: "B3", changed: [card("b", "new b")], order: ["a", "b"]),
            record: record(), route: .relay, quotedBoard: "B1")

        XCTAssertEqual(outcome, .unchanged)
        XCTAssertEqual(ids(client), ["a", "b", "c"], "the pushed board stands untouched")
        XCTAssertNil(client.stateRequestBodyForTests()["digest"], "the next poll is whole")
    }


    func testADeltaWithNoWireCopyAppliesNothing() {
        let client = PhoneClient()
        let outcome = client.applyStateForTests(
            delta("d1", board: "B1", changed: [card("a", "a")], order: ["a"]),
            record: record(), route: .lan)
        XCTAssertEqual(outcome, .unchanged)
        XCTAssertTrue(client.snapshot.board.cards.isEmpty)
    }

    func testADeltaAnswerIsNotRememberedAsTheHeldPicture() {
        let client = PhoneClient()
        let rec = record()
        _ = client.applyStateForTests(
            whole("d1", board: "B1", cards: [card("a", "old a"), card("b", "old b")]),
            record: rec, route: .lan)
        let heldBefore = client.heldPicture.restore(for: rec.token)?.body
        _ = client.applyStateForTests(
            delta("d2", board: "B2", changed: [card("a", "new a")], order: ["a", "b"]),
            record: rec, route: .lan)
        // `remember`'s own write floor would also keep it; the pin on the
        // gate itself is `test_phone_section_delta.py`. What this asserts is
        // that the held body never becomes a partial board.
        if let body = client.heldPicture.restore(for: rec.token)?.body {
            XCTAssertFalse(String(decoding: body, as: UTF8.self).contains("cards_delta"))
        }
        XCTAssertEqual(client.heldPicture.restore(for: rec.token)?.body, heldBefore)
    }

    // MARK: - A board too big for one check-in (`ShortRow.swift`)

    private func board(_ json: String) throws -> Board {
        try JSONDecoder().decode(Board.self, from: Data(json.utf8))
    }

    func testCardsKeptBackAreCountedPerProjectAndNeverReadAsZero() throws {
        var held = try board(#"""
        {"available": true, "cards_withheld": 3, "counts": {"prep": 4, "done": 5},
         "cards_left_out": {"token": "t", "counts": {"p": {"prep": 2}, "q": {"prep": 1}}},
         "done_scopes": [{"root": "/p", "project": "p", "count": 5, "token": "x"}],
         "cards": [{"id": "a", "title": "a", "column_name": "prep", "project": "p"},
                   {"id": "d", "title": "d", "column_name": "done", "project": "p"}]}
        """#)
        XCTAssertEqual(held.missing(in: "prep", project: ""), .cards(3))
        XCTAssertEqual(held.missing(in: "prep", project: "q"), .cards(1))
        XCTAssertEqual(held.missing(in: "backlog", project: ""), .none)
        XCTAssertEqual(held.missingOpenProjects.sorted(), ["p", "p", "q"])
        XCTAssertTrue(held.isMissingCards)
        held.leftOutHere = ["p": ["prep": 2], "q": ["prep": 1]]
        XCTAssertEqual(held.missing(in: "prep", project: ""), .none)
    }

    func testALeftOutCardStandsWhereTheMacHasIt() throws {
        let held = try board(#"""
        {"available": true, "cards": [{"id": "a", "column_name": "prep"},
                                      {"id": "b", "column_name": "prep"}]}
        """#).cards
        let rows = try board(#"""
        {"available": true, "cards": [{"id": "x", "column_name": "prep"},
                                      {"id": "y", "column_name": "prep"},
                                      {"id": "z", "column_name": "prep"}]}
        """#).cards
        let all = CardsLeftOut.placed(rows, among: held, places: ["x": 0, "y": 1])
        XCTAssertEqual(all.map(\.id), ["x", "a", "y", "b", "z"])
    }

    func testDoneReadToItsEndNoLongerCountsAsArriving() throws {
        var held = try board(#"""
        {"available": true, "counts": {"done": 1200},
         "cards": [{"id": "d", "column_name": "done"}]}
        """#)
        XCTAssertTrue(held.isStillArriving)
        held.doneReadEnded = true
        XCTAssertFalse(held.isStillArriving)
        XCTAssertTrue(held.isMissingCards, "a missing card is still not a gone one")
        XCTAssertEqual(BoardStageRule.empty(.done, elsewhere: true, done: .onMac).title,
                       "Older finished cards are on your Mac.")
    }

    func testAnOlderMacsMissingCardsAreSaidWithoutAProjectsNumber() throws {
        let old = try board(#"""
        {"available": true, "cards_withheld": 9, "counts": {"prep": 9}, "cards": []}
        """#)
        XCTAssertEqual(old.missing(in: "prep", project: ""), .cards(9))
        XCTAssertEqual(old.missing(in: "prep", project: "p"), .unknown)
        XCTAssertEqual(ShortRow.number(0, .unknown), "0+")
        XCTAssertEqual(ShortRow.line("Prep", .cards(1)), "1 more Prep card is not here yet")
        XCTAssertEqual(ShortRow.line("Prep", .cards(112)),
                       "112 more Prep cards are not here yet")
        XCTAssertEqual(ShortRow.line("Prep", .none), "")
        XCTAssertEqual(BoardStageRule.empty(.prep, elsewhere: false, missing: .failed).action,
                       .retryMissing)
    }

    func testAShortRowKeepsItsOwnStateAndTakesTheTextItLacks() throws {
        let decode = { (json: String) in
            try JSONDecoder().decode(BoardCard.self, from: Data(json.utf8))
        }
        let row = try decode(#"{"id": "a", "title": "new", "prompt_truncated": true}"#)
        let full = try decode(#"""
        {"id": "a", "title": "old", "prompt": "words", "summary": "s",
         "run_active": false, "dependents_line": "2 cards wait on this"}
        """#)
        XCTAssertTrue(ShortRow.isShort(row))
        let done = ShortRow.completed(row, with: full)
        XCTAssertEqual(done.title, "new")
        XCTAssertEqual(done.prompt, "words")
        XCTAssertFalse(done.runActive)
        XCTAssertEqual(done.dependentsLine, "2 cards wait on this")
        XCTAssertFalse(ShortRow.isShort(full))
        XCTAssertEqual(ShortRow.completed(full, with: row).prompt, "words")
    }
}
