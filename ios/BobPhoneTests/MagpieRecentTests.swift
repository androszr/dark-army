import XCTest
@testable import BobPhone

/// Magpie's Recent list on the phone: the one merge of this phone's records
/// and the Mac's rows, and the phone's own copy of it. The "background"
/// cases are one per cause Recent emptied (`docs/phone-contract.md`, *Magpie*).
@MainActor
final class MagpieRecentTests: XCTestCase {
    private let now: Double = 2_000_000

    private func folder() -> URL {
        let dir = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString, isDirectory: true)
        try! FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir
    }

    private func record(_ sendId: String, _ url: String? = nil,
                        state: Receipt.State = .queued, error: String = "",
                        identified: Bool = true, at: Double? = nil) -> Receipt {
        var r = Receipt(id: "r-" + sendId, action: PhoneActions.magpieAdd,
                        scope: "magpie:" + sendId,
                        fields: ["send_id": sendId,
                                 "url": url ?? "https://x.example/" + sendId],
                        effect: identified ? .magpieSent(sendId: sendId) : .none,
                        pairingToken: "p")
        r.state = state
        r.lastError = error
        r.createdAt = at ?? now - 5
        return r
    }

    private func mac(_ sendId: String, state: String = "waiting",
                     url: String? = nil, title: String = "") -> MagpieSend {
        var s = MagpieSend()
        s.id = "s-" + sendId
        s.sendId = sendId
        s.url = url ?? "https://x.example/" + sendId
        s.state = state
        s.title = title
        return s
    }

    private func saved(_ id: String, state: String, fromMac: Bool = true,
                       url: String? = nil, at: Double? = nil) -> MagpieRecentRow {
        MagpieRecentRow(id: id, sendId: id, url: url ?? "https://x.example/" + id,
                        title: "", state: state, detail: "",
                        time: at ?? now - 5, fromMac: fromMac)
    }

    private func rows(_ records: [Receipt] = [], _ sends: [MagpieSend]? = [],
                      _ kept: [MagpieRecentRow] = [], live: Bool = true,
                      answeredAt: Double? = nil) -> [MagpieRecentRow] {
        MagpieRecent.rows(records: records, sends: sends, saved: kept, live: live,
                          answeredAt: answeredAt ?? self.now)
    }

    // --- the merge ---------------------------------------------------------

    func testARecordInPlayWithAnEmptySectionIsOneSendingRow() {
        let out = rows([record("a")], [])
        XCTAssertEqual(out.map(\.state), ["sending"])
        XCTAssertEqual(out.first?.url, "https://x.example/a")
    }

    func testTheMacsRowWinsAndOrderIsPendingFirst() {
        let out = rows([record("a", state: .sent, at: now - 30), record("b", at: now - 40)],
                       [mac("a", state: "filed", title: "A")])
        XCTAssertEqual(out.map(\.id), ["b", "a"])
        XCTAssertEqual(out.map(\.state), ["sending", "filed"])
        XCTAssertEqual(out.last?.title, "A")
    }

    func testEveryFailedStateSaysWhyAndOffersTryAgain() {
        let refused = rows([record("a", state: .stuck, error: "Magpie is switched off")], [])
        XCTAssertEqual(refused.first?.state, "failed")
        XCTAssertEqual(refused.first?.detail, "Magpie is switched off")
        XCTAssertTrue(MagpieRecent.canRetry(refused[0], in: refused))
        let phone = rows([record("a", state: .stuck, error: ReceiptLedger.tooOldLine)], [])
        XCTAssertEqual(phone.first?.detail, ReceiptLedger.tooOldLine)
        for state in ["failed", "refused"] {
            let out = rows([], [mac("a", state: state)])
            XCTAssertTrue(MagpieRecent.canRetry(out[0], in: out), state)
        }
        let filed = rows([], [mac("a", state: "filed")])
        XCTAssertFalse(MagpieRecent.canRetry(filed[0], in: filed))
    }

    func testTryAgainLeavesTheOldFailedRowWithoutAButton() {
        let out = rows([record("new", "https://x.example/same", at: now)],
                       [mac("old", state: "failed", url: "https://x.example/same")])
        XCTAssertEqual(out.map(\.id), ["new", "old"])
        XCTAssertFalse(MagpieRecent.canRetry(out[1], in: out))
    }

    func testTheSameLinkSentTwiceOnPurposeIsTwoRows() {
        let out = rows([], [mac("a", url: "https://x.example/same"),
                            mac("b", url: "https://x.example/same")])
        XCTAssertEqual(out.count, 2)
    }

    func testOnlyTheCapOfTwentyDropsARow() {
        let kept = (0..<25).map { saved("k\($0)", state: "filed", at: now - Double($0)) }
        let out = rows([], nil, kept)
        XCTAssertEqual(out.count, 20)
        XCTAssertEqual(out.first?.id, "k0")
        XCTAssertEqual(out.last?.id, "k19")
    }

    func testAReachedRecordStaysAsSentUntilTheMacsRowIsSaved() {
        XCTAssertEqual(rows([record("a", state: .done)], []).map(\.state), ["sent"])
        XCTAssertEqual(rows([record("a", state: .done)], [], [saved("a", state: "filed")])
                        .map(\.state), ["filed"])
    }

    /// An older Mac names no id: the sent line stands until the Mac's own row
    /// for that address, listed at or after the tap, takes its place.
    func testASendWithoutAnIdStaysSentUntilTheMacListsIt() {
        for state in [Receipt.State.accepted, .done] {
            let sent = record("a", state: state, identified: false)
            XCTAssertEqual(rows([sent], []).map(\.state), ["sent"])
            var older = mac("", url: "https://x.example/a")
            older.id = "s-old"
            older.at = ISO8601DateFormatter().string(
                from: Date(timeIntervalSince1970: now - 600))
            XCTAssertEqual(rows([sent], [older]).map(\.id), ["a", "s-old"])
            var own = older
            own.id = "s-new"
            own.at = ISO8601DateFormatter().string(
                from: Date(timeIntervalSince1970: now - 4))
            XCTAssertEqual(rows([sent], [own]).map(\.id), ["s-new"])
            // The saved copy of the sent line does not come back.
            XCTAssertEqual(rows([sent], [own], [saved("a", state: "sent", fromMac: false)])
                            .map(\.id), ["s-new"])
            // With no id there is nothing to prove it lost.
            XCTAssertEqual(rows([sent], [], answeredAt: now + 600).map(\.state), ["sent"])
        }
    }

    func testLostNeedsAnAnswerLongAfterTheSendWasAccepted() {
        var sent = record("a", state: .accepted, at: now - 500)
        sent.acceptedAt = now - 10
        XCTAssertEqual(rows([sent], []).map(\.state), ["sent"])
        XCTAssertEqual(rows([sent], [], answeredAt: now + 130).map(\.state), ["lost"])
        XCTAssertEqual(rows([], [], [saved("a", state: "waiting")], answeredAt: 0)
                        .map(\.state), ["waiting"])
    }

    /// The last answer is from before the send, and the clock has moved ten
    /// minutes on (a suspended app, a stopped client): still Sent, and the
    /// flush before the lock saves it so.
    func testAStalePictureNeverCallsAnAcceptedLinkLost() {
        let dir = folder()
        let client = client(dir)
        var clock = Date().timeIntervalSince1970 - 1
        client.magpieClock = { clock }
        _ = client.applyStateForTests(Data(#"""
        {"generated_at": 100, "magpie": {"supported": true, "enabled": true,
         "installed": true, "takes_send_id": true, "sends": []}}
        """#.utf8), record: pairing(), route: .lan)
        let press = client.receipts.enqueue(
            action: PhoneActions.magpieAdd, scope: "magpie:stale",
            fields: ["send_id": "stale", "url": "https://x.example/stale"],
            effect: .magpieSent(sendId: "stale"), pairingToken: pairing().token,
            authorised: false)
        client.receipts.accept(press.id)
        clock += 600
        client.flushMagpieRecent()
        XCTAssertEqual(client.magpieRecent.first { $0.id == "stale" }?.state, "sent")
        XCTAssertEqual(client.magpieStore.rows(for: pairing().token)
                        .first { $0.id == "stale" }?.state, "sent")
        client.receipts.remove(press.id)
    }

    /// Sent ten minutes ago, and the app suspended a second later: the last
    /// answer is that old, so it says nothing about the send.
    func testAnOldAnswerDoesNotAgeASendIntoLost() {
        let dir = folder()
        let client = client(dir)
        let sentAt = Date().timeIntervalSince1970 - 600
        client.magpieStore.save([saved("old", state: "sent", fromMac: false, at: sentAt)],
                                token: pairing().token)
        client.magpieClock = { sentAt + 1 }
        _ = client.applyStateForTests(Data(#"""
        {"generated_at": 100, "magpie": {"supported": true, "enabled": true,
         "installed": true, "takes_send_id": true, "sends": []}}
        """#.utf8), record: pairing(), route: .lan)
        client.flushMagpieRecent()
        XCTAssertEqual(client.magpieRecent.map(\.state), ["sent"])
        XCTAssertEqual(client.magpieStore.rows(for: pairing().token).map(\.state), ["sent"])
    }

    func testDiscardingAFailedPressTakesItsRowWithIt() {
        let dir = folder()
        let client = client(dir)
        client.keepMagpieRecent(token: pairing().token)
        let press = client.receipts.enqueue(
            action: PhoneActions.magpieAdd, scope: "magpie:gone",
            fields: ["send_id": "gone", "url": "https://x.example/gone"],
            effect: .magpieSent(sendId: "gone"), pairingToken: pairing().token,
            authorised: false)
        client.receipts.gaveUp(press.id)
        client.keepMagpieRecent(token: pairing().token)
        XCTAssertEqual(client.magpieRecent.first { $0.id == "gone" }?.state, "failed")
        client.discardPress(press.id)
        XCTAssertNil(client.magpieRecent.first { $0.id == "gone" })
        client.receipts.restore([press], pairingToken: pairing().token)
        client.receipts.gaveUp(press.id)
        client.keepMagpieRecent(token: pairing().token)
        XCTAssertEqual(client.magpieRecent.first { $0.id == "gone" }?.state, "failed")
        client.discardPress(press.id)
    }

    func testAnUnfinishedRowTheLiveListNoLongerHoldsSaysNoWord() {
        let old = [saved("a", state: "waiting", at: now - 200)]
        let out = rows([], [], old)
        XCTAssertEqual(out.first?.state, "lost")
        XCTAssertEqual(out.first?.detail, MagpieRecent.lostLine)
        XCTAssertTrue(MagpieRecent.canRetry(out[0], in: out))
        // Not before two minutes, not on a picture that is not live, not
        // while the section proves nothing, not while the press is in play.
        XCTAssertEqual(rows([], [], [saved("a", state: "waiting", at: now - 100)])
                        .first?.state, "waiting")
        XCTAssertEqual(rows([], [], old, live: false).first?.state, "waiting")
        XCTAssertEqual(rows([], nil, old).first?.state, "waiting")
        XCTAssertEqual(rows([record("a", at: now - 200)], [], old).first?.state, "waiting")
    }

    // --- the background, one test per cause --------------------------------

    private func client(_ dir: URL) -> PhoneClient {
        let client = PhoneClient()
        client.magpieStore = MagpieRecentStore(directory: dir)
        client.magpieStore.load()
        return client
    }

    private func pairing() -> PairingRecord {
        PairingRecord(token: "magpie-fixture", host: "10.0.0.2", hosts: ["10.0.0.2"],
                      port: 19875, deviceId: "dev", relayKey: "", relayURL: "",
                      sendCtr: 0, recvCtr: 0, homeKey: "", homeSendCtr: 0,
                      homeRecvCtr: 0)
    }

    /// (a) A row shown from a delta answer, then iOS closes the app.
    func testARowFromADeltaAnswerIsThereAfterTheAppWasClosed() {
        let dir = folder()
        let first = client(dir)
        _ = first.applyStateForTests(Data(#"""
        {"generated_at": 100, "state_digest": "d1", "section_digests": {"board": "B1"},
         "board": {"available": true, "cards": []}}
        """#.utf8), record: pairing(), route: .lan)
        _ = first.applyStateForTests(Data(#"""
        {"generated_at": 101, "state_digest": "d2", "section_digests": {"board": "B1"},
         "sections_unchanged": ["board"],
         "magpie": {"supported": true, "enabled": true, "installed": true,
                    "takes_send_id": true,
                    "sends": [{"id": "s-a", "send_id": "a", "url": "https://x.example/a",
                               "state": "queued"}]}}
        """#.utf8), record: pairing(), route: .lan)
        XCTAssertEqual(first.magpieRecent.map(\.state), ["queued"])

        let again = client(dir)
        again.keepMagpieRecent(token: pairing().token)
        XCTAssertEqual(again.magpieRecent.map(\.state), ["queued"])
        // The held picture from before the send lists nothing.
        XCTAssertEqual(MagpieRecent.rows(records: [], sends: [],
                                         saved: again.magpieStore.rows(for: pairing().token),
                                         live: false, answeredAt: now).count, 1)
    }

    /// (b) A send cut mid-flight, then a return.
    func testASendCutMidFlightIsOneRowAndTheNextLinkIsAccepted() {
        let cut = record("a", state: .sent, at: Date().timeIntervalSince1970)
        XCTAssertEqual(rows([cut], [], [saved("a", state: "sending", fromMac: false)]).count, 1)
        XCTAssertFalse(ReceiptLedger.duplicate(
            action: PhoneActions.magpieAdd, scope: "magpie:b",
            fields: ["send_id": "b", "url": "https://x.example/b"], in: [cut]))
        XCTAssertFalse(ReceiptLedger.neverReplays({ var r = cut; r.attempts = 1; return r }()))
        var snapshot = Snapshot()
        snapshot.magpie.supported = true
        snapshot.magpie.enabled = true
        // Listed: landed by id, never sent again. Not listed: sent once more.
        XCTAssertFalse(ReceiptLedger.evidenceBeforeSending(cut.effect, in: snapshot))
        snapshot.magpie.sends = [mac("a")]
        XCTAssertTrue(ReceiptLedger.evidenceBeforeSending(cut.effect, in: snapshot))
    }

    /// (c) An empty, a missing and a switched-off section leave every row.
    func testNoAnswerRemovesARow() {
        let kept = [saved("a", state: "filed"), saved("b", state: "failed")]
        for sends in [[MagpieSend](), nil] as [[MagpieSend]?] {
            XCTAssertEqual(rows([], sends, kept).map(\.id).sorted(), ["a", "b"])
        }
    }

    /// (d) A filed row stays filed over an older restored one.
    func testAFiledRowStaysFiledOverAnOlderRestoredPicture() {
        let out = rows([], [mac("a", state: "waiting")], [saved("a", state: "filed")],
                       live: false)
        XCTAssertEqual(out.map(\.state), ["filed"])
        XCTAssertEqual(rows([], [mac("a", state: "failed")], [saved("a", state: "filed")])
                        .map(\.state), ["failed"])
    }

    /// (e) Another pairing and an un-pair leave nothing.
    func testAnotherPairingAndAnUnpairLeaveNothing() {
        let dir = folder()
        let store = MagpieRecentStore(directory: dir)
        store.load()
        store.save([saved("a", state: "filed")], token: "one")
        XCTAssertEqual(store.rows(for: "two"), [])
        store.adopt("two")
        XCTAssertEqual(store.rows(for: "one"), [])
        store.save([saved("b", state: "filed")], token: "two")
        store.forget()
        let again = MagpieRecentStore(directory: dir)
        again.load()
        XCTAssertEqual(again.rows(for: "two"), [])
    }

    /// (f) A damaged file reads empty.
    func testADamagedFileReadsEmpty() {
        let dir = folder()
        try! Data("not json".utf8).write(
            to: dir.appendingPathComponent(MagpieRecentStore.fileName))
        let store = MagpieRecentStore(directory: dir)
        store.load()
        XCTAssertEqual(store.rows(for: "one"), [])
    }

    func testNothingIsWrittenBeforeTheFileWasRead() {
        let dir = folder()
        let store = MagpieRecentStore(directory: dir)
        store.save([saved("a", state: "filed")], token: "one")
        XCTAssertFalse(FileManager.default.fileExists(
            atPath: dir.appendingPathComponent(MagpieRecentStore.fileName).path))
    }
}
