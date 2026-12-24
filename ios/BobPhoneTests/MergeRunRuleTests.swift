import XCTest
@testable import BobPhone

/// What a merge of several cards has come to.
final class MergeRunRuleTests: XCTestCase {
    func testTheStoredIdsSurviveAndADamagedValueReadsAsNoRun() {
        XCTAssertEqual(MergeRunRule.decode(MergeRunRule.encode(["a1", "b2"])), ["a1", "b2"])
        XCTAssertEqual(MergeRunRule.decode("{\"x\":1}, ,\n"), [])
        XCTAssertEqual(MergeRunRule.decode(""), [])
    }

    func testEachCardsOutcomeAndTheHeadline() {
        XCTAssertEqual(MergeRunRule.outcome(MergeRunRule.Card(merged: true)), .merged)
        XCTAssertEqual(MergeRunRule.outcome(MergeRunRule.Card(present: false)), .merged)
        XCTAssertEqual(MergeRunRule.outcome(MergeRunRule.Card(needsYou: true)), .needsYou)
        XCTAssertEqual(MergeRunRule.outcome(MergeRunRule.Card(note: "no")), .needsYou)
        XCTAssertEqual(MergeRunRule.outcome(MergeRunRule.Card()), .working)
        XCTAssertEqual(MergeRunRule.headline([.merged, .merged]), "2 merged")
        XCTAssertEqual(MergeRunRule.headline([.merged, .merged, .merged, .needsYou]),
                       "3 merged, 1 needs you")
        XCTAssertEqual(MergeRunRule.headline([.merged, .working]), "1 merged, 1 still going")
    }

    func testACardNotHeldYetIsStillAtWorkAndRefusalsAreKept() {
        XCTAssertEqual(MergeRunRule.outcome(MergeRunRule.Card(present: false,
                                                              archiveReady: false)),
                       .working)
        XCTAssertEqual(MergeRunRule.decodeNotes(MergeRunRule.encodeNotes(["a1": "No."])),
                       ["a1": "No."])
        XCTAssertEqual(MergeRunRule.decodeNotes("nonsense"), [:])
    }

    @MainActor
    func testAGiveUpOnARunCardIsSavedWithNoScreenUp() {
        let store = UserDefaults.standard
        let before = (store.string(forKey: MergeRunRule.key),
                      store.string(forKey: MergeRunRule.notesKey))
        defer {
            store.set(before.0, forKey: MergeRunRule.key)
            store.set(before.1, forKey: MergeRunRule.notesKey)
        }
        store.set(MergeRunRule.encode(["a1"]), forKey: MergeRunRule.key)
        store.removeObject(forKey: MergeRunRule.notesKey)
        let client = PhoneClient()
        let press = client.receipts.enqueue(
            action: PhoneActions.boardReviewMerge, scope: "a1", fields: ["card_id": "a1"],
            effect: .none, pairingToken: "", authorised: false)
        defer { client.receipts.remove(press.id) }
        client.receipts.gaveUp(press.id, why: ReceiptLedger.tooOldLine)
        XCTAssertEqual(MergeRunRule.decodeNotes(
            store.string(forKey: MergeRunRule.notesKey) ?? ""),
                       ["a1": ReceiptLedger.tooOldLine])
    }

    /// A queued merge is accepted and nothing moves until its turn: the
    /// phone's own line about that is not kept as the Mac's refusal.
    @MainActor
    func testAStuckMergePressOnARunCardSavesNoNote() {
        let store = UserDefaults.standard
        let before = (store.string(forKey: MergeRunRule.key),
                      store.string(forKey: MergeRunRule.notesKey))
        defer {
            store.set(before.0, forKey: MergeRunRule.key)
            store.set(before.1, forKey: MergeRunRule.notesKey)
        }
        store.set(MergeRunRule.encode(["a1"]), forKey: MergeRunRule.key)
        store.removeObject(forKey: MergeRunRule.notesKey)
        let client = PhoneClient()
        let press = client.receipts.enqueue(
            action: PhoneActions.boardReviewMerge, scope: "a1", fields: ["card_id": "a1"],
            effect: .none, pairingToken: "", authorised: false)
        defer { client.receipts.remove(press.id) }
        client.receipts.gaveUp(press.id, why: ReceiptLedger.stuckLine)
        XCTAssertNil(store.string(forKey: MergeRunRule.notesKey))
        XCTAssertNil(client.mergeRefusal(for: "a1"))
        XCTAssertFalse(client.mergeInPlay("a1"))
    }

    func testAnIdleCardNeedsYouAndAnEarlierRunIsCarried() {
        XCTAssertEqual(MergeRunRule.outcome(MergeRunRule.Card(idle: true)), .needsYou)
        XCTAssertNil(MergeRunRule.keeping("", run: "a1", card: "b2", why: "No."))
        XCTAssertEqual(MergeRunRule.carried(["a1", "b2", "c3"], unmerged: ["a1", "c3"],
                                            new: ["c3", "d4"]),
                       ["c3", "d4", "a1"])
    }

    func testACardTriedAgainKeepsNoOldRefusal() {
        XCTAssertEqual(MergeRunRule.without(["a1": "No.", "b2": "Busy."], ["a1"]),
                       ["b2": "Busy."])
        XCTAssertTrue(MergeRunRule.underWay(.fixing))
        XCTAssertFalse(MergeRunRule.underWay(.mergeStopped))
    }
}
