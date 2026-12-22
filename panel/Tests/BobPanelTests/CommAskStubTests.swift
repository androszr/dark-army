import XCTest
@testable import BobPanel

/// The chat keeps the words written before a question (21 Dec 2026).
final class CommAskStubTests: XCTestCase {
    private let q = "Commit is e8751a1 on main. What next?"

    private func bubble(_ id: Int, _ role: CommChat.Role, _ text: String) -> CommChat.Bubble {
        CommChat.Bubble(id: id, role: role, text: text, ts: 0, lastSeq: id)
    }

    func testTheQuestionsOwnTurnStubs() {
        XCTAssertNotNil(CommAskStub.line("**Next** · \(q)\n- A\n- B", open: [q]))
    }

    func testAStatusThatQuotesTheQuestionDrawsInFull() {
        let status = "### Briefing\n| a | b |\n|---|---|\n| 1 | 2 |\n\(q)"
        XCTAssertNil(CommAskStub.line(status, open: [q]))
    }

    func testAQuestionWithAShortFirstLineStillStubs() {
        let ask = "Why?\nBecause the merge left two cards waiting."
        XCTAssertNotNil(CommAskStub.line("**Next** · \(ask)", open: [ask]))
    }

    func testAnEarlierQuestionIsNotWordsForTheNewOne() {
        let other = "Should Alpha start the layout survey now?"
        XCTAssertEqual(CommAskStub.lead([bubble(1, .person, "go"),
                                         bubble(2, .agent, "**Next** · \(other)"),
                                         bubble(3, .agent, "**Next** · \(q)")],
                                        open: [other, q]), "none")
    }

    func testLeadSaysWhatCameWithTheQuestion() {
        let ask = "**Next** · \(q)"
        XCTAssertEqual(CommAskStub.lead([bubble(1, .person, "go"), bubble(2, .agent, "Status"),
                                         bubble(3, .agent, ask)], open: [q]), "text")
        XCTAssertEqual(CommAskStub.lead([bubble(1, .person, "go"),
                                         bubble(2, .agent, CommAskStub.thinkingLead + "\n\nwhy"),
                                         bubble(3, .agent, ask)], open: [q]), "thinking")
        XCTAssertEqual(CommAskStub.lead([bubble(1, .person, "go"), bubble(2, .agent, ask)],
                                        open: [q]), "none")
    }

    func testStatusQuestionThenReplyKeepEveryBubbleInOrder() {
        let table = "| a | b |\n|---|---|\n| 1 | 2 |"
        let turns = [
            CommChat.Turn(seq: 1, kind: "user", ts: 1, text: "status"),
            CommChat.Turn(seq: 2, kind: "agent", ts: 2, text: table),
            CommChat.Turn(seq: 3, kind: "agent", ts: 2, text: "**Next** · \(q)"),
            CommChat.Turn(seq: 4, kind: "tool", ts: 2, text: "", tool: "AskUserQuestion"),
            CommChat.Turn(seq: 5, kind: "agent", ts: 3, text: "Okay"),
        ]
        let agents = CommChat.chatBubbles(turns).filter { $0.role == .agent }.map(\.text)
        XCTAssertEqual(agents, [table, "**Next** · \(q)", "Okay"])
    }

    func testTheThinkingLabelMatchesTheDaemons() throws {
        // Tests/BobPanelTests/<file> → the repository root, whatever folder runs the tests.
        let url = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("host/dark_army_daemon/conversation.py")
        let py = try String(contentsOf: url, encoding: .utf8)
        XCTAssertTrue(py.contains("THINKING_LEAD = \"\(CommAskStub.thinkingLead)\""))
    }
}
