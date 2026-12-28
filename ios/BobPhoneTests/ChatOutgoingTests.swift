import XCTest
@testable import BobPhone

/// A message on its way and a message that did not go: one receipt record,
/// one bubble (`ChatOutgoing`), and nothing a person wrote is lost.
@MainActor
final class ChatOutgoingTests: XCTestCase {
    private typealias O = ChatOutgoing

    private func record(_ id: String, _ state: String, _ text: String = "hello",
                        error: String = "", at: Double = 1000) -> O.Record {
        O.Record(id: id, text: text, state: state, lastError: error, createdAt: at)
    }

    private func said(_ seq: Int, _ text: String, _ ts: Double) -> CommChat.Turn {
        CommChat.Turn(seq: seq, kind: "user", ts: ts, text: text)
    }

    private func draw(_ r: O.Record, turns: [CommChat.Turn] = [], silent: Bool = false,
                      now: Double = 1001) -> [O.Bubble] {
        O.bubbles(records: [r], turns: turns, macSilent: silent, now: now)
    }

    func testEveryRowOfTheBubbleTable() {
        XCTAssertEqual(draw(record("a", "queued")).first?.shape, .sending)
        XCTAssertEqual(draw(record("a", "queued"), silent: true).first?.shape, .waitsForMac)
        XCTAssertEqual(draw(record("a", "sending")).first?.shape, .sending)
        XCTAssertEqual(draw(record("a", "sent"), silent: true).first?.shape, .waitsForMac)
        XCTAssertEqual(draw(record("a", "accepted")).first?.shape, .sent)
        XCTAssertEqual(draw(record("a", "done"), now: 1181).first?.shape, .unseen)
        XCTAssertTrue(draw(record("a", "done"), now: 4601).isEmpty)
        XCTAssertTrue(draw(record("a", "done"), turns: [said(1, "hello", 1002)]).isEmpty)
        XCTAssertEqual(draw(record("a", "stuck", error: "no")).first?.shape, .notSent(reason: "no"))
    }

    func testARefusedMessageKeepsEveryWordHoweverOld() {
        let words = "line one\nline two with  two spaces"
        let got = draw(record("a", "refused", words, error: "no"), now: 9_000_000)
        XCTAssertEqual(got.first?.text, words)
    }

    func testTwoEqualMessagesNeedTwoTurns() {
        let got = O.bubbles(records: [record("a", "done"), record("b", "done", at: 1001)],
                            turns: [said(1, "hello", 1002)], macSilent: false, now: 1003)
        XCTAssertEqual(got.map(\.id), ["b"])
        // Recorded with its words in another order: no bubble at the foot, a
        // mark under the turn, only for a press the Mac took.
        let typed = "please look at the whole of the release notes, which I pressed"
        let damaged = "please look at the whole of the release noteshich I pressed, w"
        let turns = [said(4, damaged, 1002)]
        XCTAssertEqual(O.changed(records: [record("c", "done", typed)], turns: turns, now: 1003).map(\.seq), [4])
        XCTAssertTrue(O.changed(records: [record("c", "sending", typed)], turns: turns, now: 1003).isEmpty)
        // A resend on its way holds the button; a refused one frees it.
        do {
            let line = CommChat.resendLine(typed, limit: 2000)
            let waiting = O.changed(records: [record("c", "done", typed),
                                              record("d", "queued", line, at: 1003)],
                                    turns: turns, now: 1004)
            let refused = O.changed(records: [record("c", "done", typed),
                                              record("d", "refused", line, at: 1003)],
                                    turns: turns, now: 1004)
            // Taken, and the agent's turn runs on past an echo's lifetime.
            let long = O.changed(records: [record("c", "done", typed),
                                           record("d", "done", line, at: 1003)],
                                 turns: turns, now: 1603)
            XCTAssertEqual((waiting + refused + long).map(\.resending), [true, false, true])
        }
        XCTAssertTrue(O.bubbles(records: [record("c", "done", typed)], turns: turns,
                                macSilent: false, now: 1003).isEmpty)
        let resent = turns + [said(6, CommChat.resendLine(typed, limit: 2000), 1004)]
        XCTAssertTrue(O.changed(records: [record("c", "done", typed)], turns: resent, now: 1005).isEmpty)
    }

    // MARK: - the ledger itself

    private static let key = Data(repeating: 7, count: 32)

    /// The Mac's home door, silent until told to answer. It opens each
    /// sealed request and seals its reply, so the phone's whole send runs.
    private final class Door: URLProtocol {
        nonisolated(unsafe) static var answering = false
        nonisolated(unsafe) static var delivered: [String] = []
        nonisolated(unsafe) static var counter = 0
        static let host = "10.255.0.9"

        override class func canInit(with request: URLRequest) -> Bool {
            request.url?.host == host
        }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            let key = Data(repeating: 7, count: 32)
            guard Self.answering, let url = request.url,
                  let wire = String(data: Self.bytes(request), encoding: .utf8),
                  let frame = RelayTransport.open(key: key, direction: .phoneToMac, wire: wire,
                                                  lastCtr: 0, ns: .home).0,
                  let id = frame["id"] as? String,
                  let sent = frame["body"] as? [String: Any]
            else {
                client?.urlProtocol(self, didFailWithError: URLError(.timedOut))
                return
            }
            if let text = sent["text"] as? String { Self.delivered.append(text) }
            Self.counter += 1
            let reply = RelayTransport.seal(
                key: key, direction: .macToPhone, ctr: Self.counter, kind: "reply",
                body: ["re": id, "status": 200, "body": "{}"], ns: .home) ?? ""
            let response = HTTPURLResponse(url: url, statusCode: 200, httpVersion: nil,
                                           headerFields: nil)!
            client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(reply.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }

        private static func bytes(_ request: URLRequest) -> Data {
            if let body = request.httpBody { return body }
            guard let stream = request.httpBodyStream else { return Data() }
            stream.open()
            defer { stream.close() }
            var out = Data()
            var buffer = [UInt8](repeating: 0, count: 4096)
            while true {
                let read = stream.read(&buffer, maxLength: buffer.count)
                guard read > 0 else { break }
                out.append(buffer, count: read)
            }
            return out
        }
    }

    private var record: PairingRecord {
        PairingRecord(token: "outgoing-test", host: Door.host, port: 19875,
                      deviceId: "d", homeKey: Self.key.base64EncodedString())
    }

    private func stand() -> PhoneClient {
        Door.answering = false
        Door.delivered = []
        URLProtocol.registerClass(Door.self)
        let client = PhoneClient()
        client.receipts.receipts.forEach { client.receipts.remove($0.id) }
        client.standForTests(record: record)
        return client
    }

    private func finish(_ client: PhoneClient) {
        client.receipts.receipts.forEach { client.receipts.remove($0.id) }
        URLProtocol.unregisterClass(Door.self)
    }

    private func send(_ text: String, _ client: PhoneClient) -> PhoneActionResult {
        client.enqueueHeld(action: PhoneActions.terminalInput,
                           fields: ["session_id": "s", "text": text], scope: "s")
    }

    private func words(_ ledger: ReceiptLedger, _ id: String) -> String? {
        ledger.receipts.first { $0.id == id }?.fields["text"]
    }

    func testARefusedMessageSurvivesASecondSendALockAndARelaunch() throws {
        let client = stand()
        defer { finish(client) }
        XCTAssertTrue(send("keep me", client).ok)
        let id = try XCTUnwrap(client.receipts.receipts.first?.id)
        // Refused and read, which is what lets a record age out.
        client.receipts.refuse(id, detail: "a question is open", surfaced: true)
        XCTAssertTrue(send("another", client).ok)
        XCTAssertEqual(words(client.receipts, id), "keep me", "a second send")

        // A lock drops the screen; the ledger is rebuilt from its file.
        let locked = ReceiptLedger()
        locked.load()
        XCTAssertEqual(words(locked, id), "keep me", "a lock")

        // A day and more later, and a relaunch.
        let file = try FileManager.default.url(for: .applicationSupportDirectory,
                                               in: .userDomainMask, appropriateFor: nil,
                                               create: true)
            .appendingPathComponent("receipts.json")
        var rows = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: file))
                                 as? [[String: Any]])
        for index in rows.indices { rows[index]["createdAt"] = 1000.0 }
        try JSONSerialization.data(withJSONObject: rows).write(to: file)
        let relaunched = PhoneClient()
        relaunched.receipts.load()
        XCTAssertEqual(words(relaunched.receipts, id), "keep me", "a relaunch")
    }

    /// The sender's refusal (`surfaced: false`) closes the record `.stuck`.
    func testAQueuedMessageTheMacRefusedStaysInTheChatAfterTheSessionChanges() throws {
        let client = stand()
        defer { finish(client) }
        XCTAssertTrue(send("keep me", client).ok)
        let id = try XCTUnwrap(client.receipts.receipts.first?.id)
        client.receipts.refuse(id, detail: "a question is open")
        let refused = try XCTUnwrap(client.receipts.receipts.first)
        XCTAssertEqual(refused.state, .stuck)
        XCTAssertTrue(refused.holdsUnsentWords)
        XCTAssertTrue(ChatPageRules.showsMessage(
            sentTo: "s", session: "new", holdsWords: refused.holdsUnsentWords,
            home: ChatDrafts.chiefKey, page: ChatDrafts.chiefKey,
            pages: [ChatDrafts.chiefKey]))
        // Never sent again by itself, so Try again to the new session is the
        // only send of these words.
        XCTAssertNil(ReceiptLedger.nextSendable(
            in: client.receipts.receipts, pairingToken: refused.pairingToken,
            now: Date().timeIntervalSince1970 + 3600))

        // One the phone gave up on is still the only copy of the words.
        client.receipts.gaveUp(id)
        XCTAssertEqual(client.receipts.receipts.first?.holdsUnsentWords, true)

        // One the Mac accepted reached it, whatever never showed afterwards.
        var accepted = refused
        accepted.acceptedAt = 1
        XCTAssertFalse(accepted.holdsUnsentWords)
    }

    /// Words that reached the Chief with the reply lost, then he restarted.
    func testADeliveredMessageFromTheEarlierSessionIsNotOfferedAgain() {
        var r = record("a", "stuck", "keep me", error: ReceiptLedger.tooOldLine)
        r.attempts = 1
        r.earlierSession = "old"
        r.mayHaveArrived = true
        let heard = ["old": [said(1, "keep me", 1002)]]
        func drawn(_ elsewhere: [String: [CommChat.Turn]]) -> [O.Bubble] {
            O.bubbles(records: [r], turns: [], elsewhere: elsewhere, macSilent: false, now: 9000)
        }
        XCTAssertEqual(drawn(heard), [])
        // The old turns are gone, or do not show it: never a plain Not sent.
        XCTAssertEqual(drawn([:]).map(\.shape), [.mayHaveArrived])
        XCTAssertEqual(drawn(["old": [said(1, "other", 1002)]]).map(\.shape), [.mayHaveArrived])
        // A RETRY moves the record's time; the first send's time still counts.
        r.createdAt = 8000
        r.since = 1000
        XCTAssertEqual(drawn(heard), [])
        // Refused on its only send: it never arrived, whatever reads alike.
        r.mayHaveArrived = false
        r.lastError = "no terminal"
        XCTAssertEqual(drawn(heard).map(\.shape), [.notSent(reason: "no terminal")])
    }

    func testWhichRecordsMayHaveArrived() {
        let ledger = ReceiptLedger()
        ledger.receipts.forEach { ledger.remove($0.id) }
        defer { ledger.receipts.forEach { ledger.remove($0.id) } }
        let id = ledger.open(action: PhoneActions.terminalInput, scope: "s",
                             fields: ["session_id": "s", "text": "x"],
                             effect: .none, pairingToken: "p").id
        ledger.refuse(id, detail: "no terminal")
        XCTAssertEqual(ledger.receipts.first?.mayHaveArrived, false, "refused on its only send")
        ledger.noteAttempt(id)
        XCTAssertEqual(ledger.receipts.first?.mayHaveArrived, true, "a resend was refused")
        // A RETRY starts the count again and keeps what it knew.
        ledger.retry(id, now: 4_000_000_000)
        let again = ledger.receipts[0]
        XCTAssertEqual(again.attempts, 0)
        XCTAssertTrue(again.mayHaveArrived)
        XCTAssertGreaterThan(again.lostSince, 0)
        XCTAssertLessThan(again.lostSince, 4_000_000_000)
    }

    func testTryAgainTwiceForAChangedSessionSendsOneCopy() async throws {
        let client = stand()
        defer { finish(client) }
        XCTAssertTrue(send("once", client).ok)
        let id = try XCTUnwrap(client.receipts.receipts.first?.id)
        client.receipts.refuse(id, detail: "that session is gone")
        let fields = ["session_id": "new", "text": "once"]
        async let first = client.resendElsewhere(id, fields: fields, to: "new")
        async let second = client.resendElsewhere(id, fields: fields, to: "new")
        _ = await (first, second)
        XCTAssertEqual(client.receipts.receipts.map { $0.fields["session_id"] }, ["new"])
    }

    func testASilentDoorThatThenAnswersGetsTheMessageExactlyOnce() async throws {
        let client = stand()
        defer { finish(client) }
        XCTAssertTrue(send("once", client).ok)
        // The first try has met the silence: at most ten seconds on a busy Mac.
        let deadline = Date().addingTimeInterval(10)
        while client.receipts.receipts.first?.state != .sent || !client.macIsSilent,
              Date() < deadline {
            try await Task.sleep(nanoseconds: 50_000_000)
        }
        XCTAssertEqual(client.receipts.receipts.first?.state, .sent, "held, not refused")
        XCTAssertEqual(Door.delivered, [])
        XCTAssertTrue(client.macIsSilent)

        Door.answering = true
        // Past the first hold-off.
        try await Task.sleep(nanoseconds: UInt64((OutboxStore.backoffStart + 1) * 1e9))
        await client.flushReceipts()
        await client.flushReceipts()
        XCTAssertEqual(Door.delivered, ["once"])
        XCTAssertEqual(client.receipts.receipts.first?.state, .done)
    }

    func testEditSaysWhatCameBack() {
        XCTAssertEqual(O.returnedReason("your Mac was away.", pictures: 2),
                       "Not sent \u{2014} your Mac was away. Your words and both pictures are back in the field.")
    }
}
