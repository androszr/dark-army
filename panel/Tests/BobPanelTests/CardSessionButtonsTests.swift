import XCTest
@testable import BobPanel

/// A card's own way to the chat and the terminal of the agent on it.
@MainActor
final class CardSessionButtonsTests: XCTestCase {
    private func agent(_ id: String, own: Bool = false, jump: Bool = false) -> Agent {
        var row = Agent(stubSessionId: id)
        row.nickname = "Mira"
        row.ownTerminal = own
        row.canJump = jump
        return row
    }

    private func titles(_ row: Agent?) -> [String] {
        CardSessionLinks.links(for: row).map(\.title)
    }

    func testAHostedAgentHasBoth() {
        XCTAssertEqual(titles(agent("s", own: true)), ["Chat", "Terminal"])
    }

    func testAnAgentInAnEditorOpensItsPageAndItsTerminal() {
        XCTAssertEqual(titles(agent("s", jump: true)), ["Open agent", "Terminal"])
        XCTAssertEqual(titles(agent("s")), ["Open agent"])
    }

    func testACardWithoutAnAgentHasNeither() {
        XCTAssertEqual(titles(nil), [])
        XCTAssertEqual(titles(agent("")), [])
    }

    func testEachButtonNamesItsOwnView() {
        XCTAssertEqual(CardSessionLinks.wantsChat(CardSessionLinks.userInfo(.chat)), true)
        XCTAssertEqual(CardSessionLinks.wantsChat(CardSessionLinks.userInfo(.terminal)), false)
        XCTAssertNil(CardSessionLinks.wantsChat(["terminal": true]), "an older jump keeps the view")
        XCTAssertNil(CardSessionLinks.wantsChat(nil))
    }

    func testTheAskedViewIsShownWhateverTheSetting() {
        for preference in [true, false] {
            for chat in [true, false] {
                let memory = DetailMemory()
                memory.showTerminalTab(chat: chat, for: "s")
                let place = memory.place(for: "s")
                XCTAssertEqual(place.tab, .terminal)
                XCTAssertEqual(CommChat.showsChat(
                    preference: preference, phone: false,
                    flipped: place.flipped(preference: preference)), chat)
            }
        }
    }

    func testTheCardNamesItsOwnSession() {
        let client = DaemonClient()
        client.snapshot.agents.running = [agent("work", own: true), agent("plan", own: true),
                                          agent("quiet")]
        let actions = BoardCardActions(state: BoardState(), client: client)
        var card = BoardCard()
        card.id = "c"
        card.column = "in_progress"
        card.sessionId = "work"
        XCTAssertEqual(actions.sessionRow(card)?.sessionId, "work")
        card.sessionId = "quiet"
        XCTAssertEqual(actions.sessionRow(card)?.sessionId, "quiet")
        XCTAssertNil(actions.jumpRow(card))
        card.sessionId = "gone"
        XCTAssertNil(actions.sessionRow(card))
        card.refineSessionId = "plan"
        card.refineState = "live"
        XCTAssertEqual(actions.sessionRow(card)?.sessionId, card.isRefining ? "plan" : nil)
    }
}
