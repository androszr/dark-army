import XCTest
@testable import BobPhone

/// An older picture of the Mac never replaces a newer one, and a slow answer
/// is never read as a failed press.
@MainActor
final class PictureOrderTests: XCTestCase {
    private func record(_ token: String = "picture-order-fixture") -> PairingRecord {
        PairingRecord(token: token, host: "10.0.0.2",
                      hosts: ["10.0.0.2"], port: 19875, deviceId: "dev",
                      relayKey: "", relayURL: "", sendCtr: 0, recvCtr: 0,
                      homeKey: "", homeSendCtr: 0, homeRecvCtr: 0)
    }

    private func now() -> Double { Date().timeIntervalSince1970 }

    private func fresh() -> PhoneClient {
        let client = PhoneClient()
        client.receipts.forget()
        return client
    }

    /// A whole picture at `stamp`, listing question `q1` or not.
    private func picture(_ stamp: Double, listed: Bool,
                         digest: String? = nil) -> Data {
        let asks = listed ? #"[{"id": "q1", "question": "Push?"}]"# : "[]"
        let name = digest ?? "d\(Int(stamp))"
        return Data(#"{"generated_at": \#(stamp), "state_digest": "\#(name)", "mission": {"available": true, "chief_asks": \#(asks)}}"#.utf8)
    }

    @discardableResult
    private func apply(_ client: PhoneClient, _ body: Data,
                       asked: PictureOrder.Ask? = nil,
                       token: String = "picture-order-fixture")
        -> PhoneClient.StateOutcome {
        client.applyStateForTests(body, record: record(token), route: .relay,
                                  asked: asked)
    }

    private func ask(_ at: Double, _ stamp: Double) -> PictureOrder.Ask {
        .init(at: at, held: .init(token: "picture-order-fixture", stamp: stamp))
    }

    /// One queued answer the Mac accepted at `acceptedAt`.
    @discardableResult
    private func answered(_ client: PhoneClient, acceptedAt: Double) -> String {
        let receipt = client.receipts.enqueue(
            action: PhoneActions.chiefQueueAnswer,
            scope: ReceiptLedger.queueScope("q1"),
            fields: ["id": "q1", "option": "1"],
            effect: .queueItem(itemId: "q1", end: "answered", memberIds: []),
            pairingToken: "picture-order-fixture", authorised: false)
        client.receipts.accept(receipt.id, now: acceptedAt)
        return receipt.id
    }

    private func state(_ client: PhoneClient) -> ChiefQueueSend.State {
        ChiefQueueSend.state(itemId: "q1", receipts: client.receipts.receipts,
                             pictureStamp: client.snapshot.generatedAt)
    }

    private func listed(_ client: PhoneClient) -> Bool {
        client.snapshot.mission.chiefAsks.contains { $0.id == "q1" }
    }

    // MARK: a late older picture

    func testALateOlderPushAppliesNothingAndKeepsTheDigest() {
        let client = fresh()
        apply(client, picture(100, listed: true))
        answered(client, acceptedAt: now())
        apply(client, picture(110, listed: false))
        XCTAssertFalse(listed(client))

        let outcome = apply(client, picture(105, listed: true))

        XCTAssertEqual(outcome, .unchanged)
        XCTAssertEqual(client.snapshot.generatedAt, 110)
        XCTAssertFalse(listed(client))
        XCTAssertEqual(client.stateRequestBodyForTests()["digest"] as? String, "d110")
    }

    func testALateOlderCheckInAskedForBeforeTheNewerOneAppliesNothing() {
        let client = fresh()
        apply(client, picture(100, listed: true))
        let early = ask(now(), 100)
        apply(client, picture(110, listed: false))

        XCTAssertEqual(apply(client, picture(105, listed: true), asked: early),
                       .unchanged)
        XCTAssertFalse(listed(client))
    }

    func testALateDeltaDropsNoDigest() {
        let client = fresh()
        apply(client, picture(100, listed: true))
        let early = ask(now(), 100)
        apply(client, picture(110, listed: false))
        let delta = Data(#"{"generated_at": 105, "state_digest": "d105", "sections_unchanged": ["board"], "section_digests": {"board": "other"}}"#.utf8)

        XCTAssertEqual(apply(client, delta, asked: early), .unchanged)
        XCTAssertEqual(client.stateRequestBodyForTests()["digest"] as? String, "d110")
    }

    func testALateShortAnswerDropsNoDigest() {
        let client = fresh()
        apply(client, picture(100, listed: true))
        let early = ask(now(), 100)
        apply(client, picture(110, listed: false))
        let short = Data(#"{"unchanged": true, "state_digest": "d100", "generated_at": 105}"#.utf8)

        XCTAssertEqual(apply(client, short, asked: early), .unchanged)
        XCTAssertEqual(client.stateRequestBodyForTests()["digest"] as? String, "d110")
    }

    func testADismissedRowAndAMovedCardDoNotComeBack() {
        let client = fresh()
        let before = Data(#"{"generated_at": 100, "state_digest": "a", "agents": {"waiting": [{"session_id": "s1"}]}, "board": {"available": true, "cards": [{"id": "c", "title": "c", "column_name": "backlog"}]}}"#.utf8)
        let after = Data(#"{"generated_at": 110, "state_digest": "b", "agents": {"waiting": []}, "board": {"available": true, "cards": [{"id": "c", "title": "c", "column_name": "done"}]}}"#.utf8)
        apply(client, before)
        apply(client, after)
        apply(client, before)

        XCTAssertTrue(client.snapshot.agents.waiting.isEmpty)
        XCTAssertEqual(client.snapshot.board.cards.first?.column, "done")
    }

    // MARK: the Mac's clock

    func testAClockThatSteppedBackDoesNotFreezeThePhone() {
        let client = fresh()
        apply(client, picture(5000, listed: true))

        XCTAssertEqual(apply(client, picture(1400, listed: false),
                             asked: ask(now(), 5000)), .applied)
        XCTAssertEqual(client.snapshot.generatedAt, 1400)
        XCTAssertEqual(apply(client, picture(1401, listed: true)), .applied)
        XCTAssertTrue(listed(client))
    }

    func testAClockStepClearsTheAnsweredHold() {
        let client = fresh()
        apply(client, picture(5000, listed: true))
        answered(client, acceptedAt: now())
        apply(client, picture(5010, listed: false))

        apply(client, picture(1400, listed: true), asked: ask(now(), 5010))

        XCTAssertEqual(state(client), .idle)
    }

    func testEqualTimesNoTimeAndAnotherPairingAreNeverLate() {
        let client = fresh()
        apply(client, picture(100, listed: true))
        XCTAssertEqual(apply(client, picture(100, listed: false)), .applied)
        XCTAssertEqual(apply(client, picture(0, listed: true)), .applied)
        XCTAssertEqual(apply(client, picture(50, listed: true), token: "another"),
                       .applied)
    }

    func testAWarmRestartStillIgnoresAnOlderPicture() {
        let client = fresh()
        apply(client, picture(110, listed: false))
        client.stop()

        XCTAssertEqual(apply(client, picture(105, listed: true)), .unchanged)
        XCTAssertFalse(listed(client))
    }

    func testAMatchingUnchangedAnswerMovesTheTimeOn() {
        let client = fresh()
        apply(client, picture(100, listed: false))
        apply(client, Data(#"{"unchanged": true, "state_digest": "d100", "generated_at": 200}"#.utf8))

        XCTAssertEqual(apply(client, picture(150, listed: true)), .unchanged)
        XCTAssertFalse(listed(client))
    }

    // MARK: a slow relay

    func testAPictureAskedForBeforeTheAcceptanceNeverFailsThePress() {
        let client = fresh()
        apply(client, picture(100, listed: true))
        answered(client, acceptedAt: now() - 50)

        apply(client, picture(101, listed: true), asked: ask(now() - 60, 100))
        XCTAssertTrue(state(client).isSending)
        apply(client, picture(102, listed: true))
        XCTAssertTrue(state(client).isSending, "a push may confirm, never fail")

        apply(client, picture(103, listed: false), asked: ask(now() - 60, 102))
        XCTAssertEqual(client.receipts.receipts.first?.state, .done)
    }

    func testAPictureAskedForAfterTheAcceptanceFailsThePressWithAReason() {
        let client = fresh()
        apply(client, picture(100, listed: true))
        answered(client, acceptedAt: now() - 50)

        apply(client, picture(101, listed: true), asked: ask(now(), 100))

        XCTAssertEqual(state(client),
                       .failed(reason: ReceiptLedger.queueStillListedLine,
                               pick: .init(option: 1)))
    }

    // MARK: a cold start

    func testAnOlderPictureAfterTheConfirmationReadsAnswered() {
        let client = fresh()
        apply(client, picture(100, listed: true))
        answered(client, acceptedAt: now())
        apply(client, picture(110, listed: false))

        let restarted = PhoneClient()
        restarted.receipts.load()
        apply(restarted, picture(100, listed: true))

        XCTAssertEqual(state(restarted),
                       .sending(word: ChiefQueueSend.answeredLine,
                                pick: .init(option: 1)))
        apply(restarted, picture(120, listed: true))
        XCTAssertEqual(state(restarted), .idle, "really asked again")
    }
}
