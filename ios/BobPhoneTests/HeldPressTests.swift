import XCTest
@testable import BobPhone

/// A held answer (`ChatHeldPress`): Face ID at the tap when away, declined holds
/// nothing, the ask read again after it, and two places never both answer.
@MainActor
final class HeldPressTests: XCTestCase {
    private var sent: [String] = []

    func testFaceIDIsAskedBeforeTheHoldAndDeclinedHoldsNothing() async {
        let presses = LookPresses()
        var asked = 0
        let refusal = await ChatHeldPress.press(
            id: "a", words: "Answering", away: true, presses: presses,
            authorise: { asked += 1; XCTAssertNil(presses.current); return false },
            send: { self.sent.append("a") })
        XCTAssertEqual(refusal, ReceiptLedger.faceNeededLine)
        XCTAssertEqual(asked, 1)
        XCTAssertNil(presses.current)
        presses.flush()
        XCTAssertEqual(sent, [])
    }

    func testPassedIsHeldAndSentOnceByTheFlush() async {
        let presses = LookPresses()
        var asked = 0
        let refusal = await ChatHeldPress.press(
            id: "a", words: "Answering", away: true, presses: presses,
            authorise: { asked += 1; return true },
            send: { self.sent.append("a") })
        XCTAssertEqual(refusal, "")
        XCTAssertEqual(presses.current?.id, "a")
        presses.flush()
        presses.flush()
        XCTAssertEqual(sent, ["a"])
        XCTAssertEqual(asked, 1)
    }

    func testAtHomeNothingIsAskedAndUndoSendsNothing() async {
        let presses = LookPresses()
        _ = await ChatHeldPress.press(id: "a", words: "Merging", away: false, presses: presses,
                                  authorise: { XCTFail("asked at home"); return false },
                                  send: { self.sent.append("a") })
        presses.undo()
        presses.flush()
        XCTAssertEqual(sent, [])
    }

    func testAnAskThatWentAwayIsNotHeld() async {
        let presses = LookPresses()
        let refusal = await ChatHeldPress.press(
            id: "a", words: "Answering", away: false, presses: presses,
            still: { false }, send: { self.sent.append("a") })
        XCTAssertFalse(refusal.isEmpty)
        XCTAssertNil(presses.current)
    }

    func testTwoMergesWithinTheHoldAreBothSent() async {
        let presses = LookPresses()
        for card in ["one", "two"] {
            _ = await ChatHeldPress.press(id: ChatHeldPress.mergeId(card: card), words: "Merging",
                                      away: false, presses: presses,
                                      send: { self.sent.append(card) })
        }
        presses.flush()
        XCTAssertEqual(sent, ["one", "two"])
    }

    func testTheChatAndTheCardScreenHoldOneMergeUnderOneId() {
        XCTAssertEqual(ChatHeldPress.mergeId(card: "one"), CardPress.id(.reviewMerge, card: "one"))
    }

    func testAPressAboutToExpireGoesAtOnce() async {
        let presses = LookPresses()
        _ = await ChatHeldPress.press(id: "a", words: "Answering", expiresIn: 1, away: false,
                                  presses: presses, send: { self.sent.append("a") })
        XCTAssertEqual(sent, ["a"])
        XCTAssertNil(presses.current)
    }

    func testTheChatCardAndTheQuestionsPageCannotBothAnswer() {
        XCTAssertTrue(ChiefQueueSend.inPlay(id: "q1", held: ChiefQueueSend.heldId("q1"),
                                            receipts: [], pictureStamp: 1))
        XCTAssertTrue(ChiefQueueSend.inPlay(id: "q1", groupKey: "g",
                                            held: ChiefQueueSend.heldGroupId("g"),
                                            receipts: [], pictureStamp: 1))
        XCTAssertFalse(ChiefQueueSend.inPlay(id: "q1", held: ChiefQueueSend.heldId("q2"),
                                             receipts: [], pictureStamp: 1))
    }
}
