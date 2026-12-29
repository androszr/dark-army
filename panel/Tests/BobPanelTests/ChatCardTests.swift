import XCTest
@testable import BobPanel

/// A chat card's buttons are the queue item's options, and a press waits with
/// Undo before anything is sent (`ChatAnswerHold`).
@MainActor
final class ChatCardTests: XCTestCase {
    private var sends: [String] = []
    private var live = ["a"]

    private func press(_ holds: ChatAnswerHold, key: String = "k", refusal: String = "") {
        holds.press(key, itemId: "a", option: 2, label: "Push",
                    live: { self.live },
                    send: { id, option in
                        self.sends.append("\(id):\(option)")
                        return refusal
                    })
    }

    private func wait(_ seconds: Double = 0.4) async {
        try? await Task.sleep(nanoseconds: UInt64(seconds * 1_000_000_000))
    }

    /// Waits for the hold to get there, however slow the machine; the
    /// assertion after it says what is wrong when it never does.
    private func until(_ reached: () -> Bool) async {
        for _ in 0..<500 where !reached() { await wait(0.02) }
    }

    func testAPressSendsNothingBeforeTheHoldEnds() async {
        let holds = ChatAnswerHold(delay: 0.2)
        press(holds)
        XCTAssertTrue(sends.isEmpty)
        await until { if case .sent = holds.state("k") { return true } else { return false } }
        XCTAssertEqual(sends, ["a:2"])
        guard case .sent = holds.state("k") else { return XCTFail("not sent") }
    }

    func testUndoSendsNothing() async {
        let holds = ChatAnswerHold(delay: 0.2)
        press(holds)
        holds.undo("k")
        await wait()
        XCTAssertTrue(sends.isEmpty)
        XCTAssertNil(holds.state("k"))
    }

    func testAnItemThatIsGoneSendsNothing() async {
        let holds = ChatAnswerHold(delay: 0.1)
        press(holds)
        live = []
        await until { holds.state("k") == nil }
        XCTAssertTrue(sends.isEmpty)
        XCTAssertNil(holds.state("k"))
    }

    func testARefusalIsShown() async {
        let holds = ChatAnswerHold(delay: 0.05)
        press(holds, refusal: "that question is no longer waiting")
        let refused = CommChat.AnswerHold.State.refused("that question is no longer waiting")
        await until { holds.state("k") == refused }
        XCTAssertEqual(holds.state("k"), .refused("that question is no longer waiting"))
    }

    func testTheButtonsAreTheQueueItemsOptions() throws {
        let ask = try JSONDecoder().decode(ChiefAsk.self, from: Data("""
            {"id": "a", "who": "Lead Agents (Alpha)", "question": "What next?",
             "options": [{"label": "Push", "detail": "push main"}]}
            """.utf8))
        let entries = ChatCardEnv.entries([ask])
        let found = CommChat.queueMatch(question: "What next?", who: "Lead Agents (Alpha)", prefix: false,
                                        among: entries)
        XCTAssertEqual(found?.options,
                       [CommChat.ShapeOption(label: "Push", detail: "push main")])

        // A briefing's question that calls nobody still gets the box while
        // the Chief Agent has it, and once it is in the queue.
        var row = CommChat.ShapeRow()
        row.mark = "\u{2753}"
        row.who = "Lead Agents (Alpha)"
        row.ask = "What next?"
        XCTAssertTrue(CommChat.quietAsk(row, among: [], held: entries))
        XCTAssertTrue(CommChat.quietAsk(row, among: entries, held: []))
        XCTAssertFalse(CommChat.quietAsk(row, among: [], held: []))
        XCTAssertEqual(CommChat.cardHeader([row]).needs, "")
        row.needs = true
        XCTAssertFalse(CommChat.quietAsk(row, among: entries, held: []))
    }

    func testAPageTurnCarriesItsShape() throws {
        let page = CommChatPage(json: ["turns": [
            ["seq": 1, "kind": "agent", "text": "q",
             "shape": ["kind": "question", "question": "q"]],
            ["seq": 2, "kind": "agent", "text": "q", "shape": ["kind": "poster"]],
        ]])
        XCTAssertEqual(page.turns[0].shape?.kind, .question)
        XCTAssertNil(page.turns[1].shape)
    }

    func testTheLetGoLineIsAQuietUpdate() {
        var row = CommChat.ShapeRow()
        row.mark = "\u{21E0}"
        row.needs = false
        XCTAssertEqual(CommChat.markTag(row.mark), "")
        XCTAssertEqual(CommChat.markSymbol(row.mark), "tray.and.arrow.up")
        XCTAssertEqual(CommChat.updateLine([row]), "1 Lead full")
        XCTAssertEqual(CommChat.cardHeader([row]).needs, "")
    }
}
