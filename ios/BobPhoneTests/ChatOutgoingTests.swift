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

    func testASilentDoorThatThenAnswersGetsTheMessageExactlyOnce() async throws {
        let client = stand()
        defer { finish(client) }
        XCTAssertTrue(send("once", client).ok)
        try await Task.sleep(nanoseconds: 1_000_000_000)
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
