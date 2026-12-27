import XCTest
@testable import BobPhone

/// One queued question's send state, read off the press records
/// (`ChiefQueueSend`): every record state, the pick read back, and a group.
final class ChiefQueueSendTests: XCTestCase {

    private func record(_ scope: String, _ state: Receipt.State,
                        fields: [String: String] = [:],
                        action: String = PhoneActions.chiefQueueAnswer,
                        effect: ReceiptEffect = .none,
                        error: String = "", at: Double = 1) -> Receipt {
        var r = Receipt(id: UUID().uuidString, action: action, scope: scope,
                        fields: fields, effect: effect, pairingToken: "p")
        r.state = state
        r.lastError = error
        r.createdAt = at
        return r
    }

    private let one = ReceiptLedger.queueScope("a")

    func testEveryRecordStateBecomesAnItemState() {
        let words: [Receipt.State: String] = [
            .queued: ReceiptLedger.queuedLine, .sending: ReceiptLedger.sendingLine,
            .sent: ReceiptLedger.unansweredLine, .accepted: ChiefQueueSend.waitingLine,
        ]
        for (state, word) in words {
            let got = ChiefQueueSend.state(
                itemId: "a", receipts: [record(one, state, fields: ["option": "2"])])
            XCTAssertEqual(got, .sending(word: word, pick: .init(option: 2)))
            XCTAssertTrue(got.isSending)
        }
        for state in [Receipt.State.refused, .stuck] {
            XCTAssertEqual(
                ChiefQueueSend.state(
                    itemId: "a",
                    receipts: [record(one, state, fields: ["option": "1"],
                                      error: "no terminal")]),
                .failed(reason: "no terminal", pick: .init(option: 1)))
        }
        XCTAssertEqual(
            ChiefQueueSend.state(itemId: "a", receipts: [record(one, .done)]), .idle)
        XCTAssertEqual(ChiefQueueSend.state(itemId: "a", receipts: []), .idle)
    }

    func testAPhoneAuthoredFailureIsShown() {
        let got = ChiefQueueSend.state(
            itemId: "a",
            receipts: [record(one, .stuck, error: ReceiptLedger.tooOldLine)])
        XCTAssertEqual(got, .failed(reason: ReceiptLedger.tooOldLine, pick: .init()))
    }

    func testTheNewestRecordWins() {
        let got = ChiefQueueSend.state(itemId: "a", receipts: [
            record(one, .stuck, error: "old", at: 1),
            record(one, .done, at: 2)])
        XCTAssertEqual(got, .idle)
    }

    func testThePickComesBackForTypedWordsAndSeveralParts() {
        XCTAssertEqual(
            ChiefQueueSend.pick(of: record(one, .stuck, fields: ["text": "my words"])),
            .init(text: "my words"))
        XCTAssertEqual(
            ChiefQueueSend.pick(of: record(one, .stuck,
                                           fields: ["option_1": "2", "text_3": "x"])).parts,
            [.init(option: 2), .init(), .init(text: "x")])
        XCTAssertEqual(
            ChiefQueueSend.pick(of: record(one, .stuck, fields: ["choice": "hour"],
                                           action: PhoneActions.chiefQueueSnooze)),
            .init())
    }

    func testAMemberOfASendingGroupIsSending() {
        let group = record(ReceiptLedger.queueGroupScope("G"), .queued,
                           fields: ["group": "G"],
                           effect: .queueItem(itemId: "", end: "answered",
                                              memberIds: ["a", "b"]))
        XCTAssertTrue(ChiefQueueSend.state(itemId: "a", receipts: [group]).isSending)
        XCTAssertTrue(ChiefQueueSend.state(groupKey: "G", receipts: [group]).isSending)
        XCTAssertEqual(ChiefQueueSend.state(itemId: "c", receipts: [group]), .idle)
    }

    func testAnotherItemsRecordChangesNothing() {
        let other = record(ReceiptLedger.queueScope("b"), .stuck, error: "no")
        XCTAssertEqual(ChiefQueueSend.state(itemId: "a", receipts: [other]), .idle)
    }

    func testAMemberStillListedAfterAFailedGroupShowsWhyAndIsLive() {
        let group = record(ReceiptLedger.queueGroupScope("G"), .stuck,
                           fields: ["group": "G"],
                           effect: .queueItem(itemId: "", end: "answered",
                                              memberIds: ["a", "b"]),
                           error: "no terminal")
        XCTAssertEqual(ChiefQueueSend.state(itemId: "a", receipts: [group]),
                       .failed(reason: "no terminal", pick: .init(option: 1)))
    }

    // MARK: a confirmed answer

    private func closed(_ stamp: Double, scope: String? = nil,
                        action: String = PhoneActions.chiefQueueAnswer,
                        effect: ReceiptEffect = .none) -> Receipt {
        var r = record(scope ?? one, .done, fields: ["option": "2"],
                       action: action, effect: effect)
        r.landedStamp = stamp
        return r
    }

    func testAnAcceptedAnswerWaitsForTheMac() {
        XCTAssertEqual(ChiefQueueSend.waitingLine,
                       "sent \u{2014} waiting for the Mac to confirm")
    }

    func testAConfirmedAnswerHoldsOnAnOlderPictureOnly() {
        let done = [closed(100)]
        XCTAssertEqual(
            ChiefQueueSend.state(itemId: "a", receipts: done, pictureStamp: 90),
            .sending(word: "answered", pick: .init(option: 2)))
        for stamp in [100.0, 110.0] {
            XCTAssertEqual(
                ChiefQueueSend.state(itemId: "a", receipts: done,
                                     pictureStamp: stamp), .idle)
        }
    }

    func testASnoozeNeverHolds() {
        let done = [closed(100, action: PhoneActions.chiefQueueSnooze)]
        XCTAssertEqual(
            ChiefQueueSend.state(itemId: "a", receipts: done, pictureStamp: 90),
            .idle)
    }

    func testAConfirmedGroupCoversItsMembers() {
        let done = [closed(100, scope: ReceiptLedger.queueGroupScope("G"),
                           effect: .queueItem(itemId: "", end: "answered",
                                              memberIds: ["a"]))]
        XCTAssertTrue(ChiefQueueSend.state(itemId: "a", receipts: done,
                                           pictureStamp: 90).isSending)
        XCTAssertTrue(ChiefQueueSend.state(groupKey: "G", receipts: done,
                                           pictureStamp: 90).isSending)
    }

    // MARK: the Chat card's held refusal

    private func shows(_ receipts: [Receipt], id: String? = "a",
                       stamp: Double = 110) -> Bool {
        ChiefQueueSend.showsHeldRefusal(itemId: id, receipts: receipts,
                                        pictureStamp: stamp)
    }

    func testALostReplysWordsGoOnceTheAnswerIsConfirmed() {
        XCTAssertFalse(shows([record(one, .sent)]))
        XCTAssertFalse(shows([closed(100)], id: nil), "no longer listed")
        XCTAssertFalse(shows([closed(100)], stamp: 90))
        XCTAssertFalse(shows([closed(100)]), "asked again, not refused")
    }

    func testTheMacsRefusalStaysVisible() {
        XCTAssertTrue(shows([record(one, .stuck, error: "no terminal")]))
        XCTAssertTrue(shows([record(one, .refused, error: "no terminal")]))
        XCTAssertTrue(shows([]), "a press that left no record")
    }

    func testARecordWithoutAStampHoldsNothing() {
        XCTAssertEqual(
            ChiefQueueSend.state(itemId: "a", receipts: [closed(0)],
                                 pictureStamp: 90), .idle)
    }
}
