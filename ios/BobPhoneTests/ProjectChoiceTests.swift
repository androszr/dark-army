import XCTest
@testable import BobPhone

/// The phone's one project choice and the Comm tab's two views: the pure
/// rules `host/tests/test_phone_board_project_filter.py` and
/// `host/tests/test_comm_rules.py` also run under `swiftc`.
final class ProjectChoiceTests: XCTestCase {
    func testAPressIsChooseUnlessTheChosenOneIsPressedAgain() {
        XCTAssertEqual(ProjectChipFacts.press("", active: "jar"), .choose(""))
        XCTAssertEqual(ProjectChipFacts.press("fit-app", active: "jar"), .choose("fit-app"))
        XCTAssertEqual(ProjectChipFacts.press("jar", active: "jar"), .open("jar"))
    }

    func testResolveKeepsOfflineAndForgetsAGoneName() {
        typealias Rules = PhoneProjectChoice.Rules
        XCTAssertEqual(Rules.resolve(selected: "gone", names: [], heard: false), "gone")
        XCTAssertEqual(Rules.resolve(selected: "gone", names: ["a"], heard: true), "")
        XCTAssertEqual(Rules.resolve(selected: "a", names: ["a"], heard: true), "a")
        XCTAssertEqual(Rules.resolve(selected: "", names: ["a"], heard: true), "")
    }

    func testAPressedShowOrHideSettlesWhenTheBoardAgrees() {
        typealias Rules = PhoneProjectChoice.Rules
        XCTAssertFalse(Rules.settled(wantShown: true, listed: false))
        XCTAssertTrue(Rules.settled(wantShown: true, listed: true))
        XCTAssertFalse(Rules.settled(wantShown: false, listed: true))
        XCTAssertTrue(Rules.settled(wantShown: false, listed: false))
    }

    func testThePhoneAlwaysDrawsMissionControlAsAChat() {
        XCTAssertTrue(CommChat.showsChat(preference: false, phone: true))
        XCTAssertTrue(CommChat.showsChat(preference: false, phone: true, flipped: true))
        XCTAssertTrue(CommChat.showsChat(preference: true, phone: true, flipped: true))
    }

    func testCopyOnAnyReplyOfARunCopiesTheWholeRun() {
        func b(_ id: Int, _ role: CommChat.Role, _ text: String) -> CommChat.Bubble {
            CommChat.Bubble(id: id, role: role, text: text, ts: 0, lastSeq: id)
        }
        let run = [b(0, .person, "hi"), b(1, .agent, "one"), b(2, .agent, "two"),
                   b(3, .person, "ok"), b(4, .agent, "three")]
        XCTAssertEqual(CommChatView.runMarkdown(run, containing: 1), "one\n\ntwo")
        XCTAssertEqual(CommChatView.runMarkdown(run, containing: 2), "one\n\ntwo")
        XCTAssertEqual(CommChatView.runMarkdown(run, containing: 4), "three")
        XCTAssertEqual(CommChatView.runMarkdown(run, containing: 0), "hi")
    }

    func testTheDockAsksForABubbleWithoutBuildingThem() {
        XCTAssertTrue(CommChat.drawsBubble(kind: "user", text: "hi"))
        XCTAssertFalse(CommChat.drawsBubble(kind: "agent", text: "  "))
        XCTAssertFalse(CommChat.drawsBubble(kind: "tool", text: "x"))
    }

    func testTheChatFoldsToolRunsAndDropsResults() {
        let turns = [
            CommChat.Turn(seq: 0, kind: "user", ts: 1, text: "hi"),
            CommChat.Turn(seq: 1, kind: "tool", ts: 2, text: "", tool: "Read"),
            CommChat.Turn(seq: 2, kind: "result", ts: 2, text: "out"),
            CommChat.Turn(seq: 3, kind: "tool", ts: 3, text: "", tool: "Bash"),
            CommChat.Turn(seq: 4, kind: "agent", ts: 4, text: "done"),
        ]
        let bubbles = CommChat.bubbles(turns)
        XCTAssertEqual(bubbles.map(\.role), [.person, .steps, .agent])
        XCTAssertEqual(bubbles[1].tools, ["Read", "Bash"])
        XCTAssertEqual(CommChat.stepsLine(bubbles[1].tools), "⚙ 2 steps · Read, Bash")
    }

    func testAnAnswerArrivesWholeAndItsEdgeFades() {
        XCTAssertEqual(CommChat.fadeIn, 0.15, accuracy: 0.0001)
        XCTAssertEqual(CommChat.edgeOpacity(elapsed: 0), 1)
        XCTAssertEqual(CommChat.edgeOpacity(elapsed: CommChat.edgeHold + CommChat.edgeFade), 0)
        let late = CommChat.Bubble(id: 9, role: .agent, text: "x", ts: 0, lastSeq: 9)
        XCTAssertEqual(CommChat.edged([late], baseline: 3), 9)
        XCTAssertNil(CommChat.edged([late], baseline: 9))
    }

    func testALatePanePauseNeverWipesTheSinkAnotherPaneInstalled() {
        var sink = TerminalSinkOwnership()
        let a = UUID(), b = UUID()
        sink.claim(a)
        sink.claim(b)
        XCTAssertFalse(sink.release(a), "A paused late: B's sink survives")
        XCTAssertTrue(sink.holds(b))
        XCTAssertTrue(sink.release(b))
        XCTAssertNil(sink.owner)
        XCTAssertFalse(sink.release(b))
    }

    func testTheTabParsesComm() {
        XCTAssertEqual(PhoneTab(stored: "comm"), .comm)
        XCTAssertEqual(PhoneTab.allCases.count, 7)
        XCTAssertEqual(MenuSection(rawValue: "comm"), .comm)
    }

    @MainActor
    func testARefusalIsDrawnOnlyOnTheSurfaceThatRaisedItAndClearsOnATabChange() {
        let choice = PhoneProjectChoice(defaults: UserDefaults(suiteName: "ProjectChoiceTests")!)
        XCTAssertEqual(choice.refusal(on: "fleet"), "")
        choice.clearRefusal()
        XCTAssertEqual(choice.refusal(on: "board"), "")
    }

    @MainActor
    func testOpenSlotsAreOnePerTab() {
        let choice = PhoneProjectChoice(defaults: UserDefaults(suiteName: "ProjectChoiceTests")!)
        choice.handle(.open("a"), on: .fleet)
        choice.handle(.open("b"), on: .board)
        XCTAssertEqual(choice.binding(for: .fleet).wrappedValue, "a")
        XCTAssertEqual(choice.binding(for: .board).wrappedValue, "b")
        choice.binding(for: .fleet).wrappedValue = nil
        XCTAssertNil(choice.binding(for: .fleet).wrappedValue)
        XCTAssertEqual(choice.binding(for: .board).wrappedValue, "b")
    }
}
