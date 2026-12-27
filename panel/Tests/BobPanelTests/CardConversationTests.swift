import XCTest
@testable import BobPanel

/// The messages beside a card's page, and the form's two ways out of a save
/// the card's change turned away.
@MainActor
final class CardConversationTests: XCTestCase {
    private func desk(_ change: (inout BoardCard) -> Void = { _ in })
        -> (view: CardWindowView, model: CardWindowModel, state: BoardState) {
        var card = BoardCard()
        card.id = "c"
        card.title = "Card c"
        card.column = "backlog"
        card.root = "/alpha"
        card.tool = "claude"
        change(&card)
        let client = DaemonClient()
        client.snapshot.board.available = true
        client.snapshot.board.cards = [card]
        client.boardFeed.take(client.snapshot)
        let state = BoardState()
        state.openEditor(card, client: client)
        let model = state.cardModel("c")!
        return (CardWindowView(client: client, state: state, card: card, model: model), model, state)
    }

    func testWhereTheMessagesStandAndHowWide() {
        XCTAssertTrue(CardMessagesRule.beside(1000))
        XCTAssertFalse(CardMessagesRule.beside(999))
        XCTAssertEqual(CardMessagesRule.dragged(from: 320, by: 900), 280)
        XCTAssertEqual(CardMessagesRule.dragged(from: 320, by: -900), 480)
        XCTAssertEqual(CardMessagesRule.dragged(from: 320, by: -40), 360)
        for odd in [nil, "wide", 12, 4000, Double.nan] as [Any?] {
            XCTAssertEqual(CardMessagesRule.stored(odd), 320)
        }
        XCTAssertEqual(CardMessagesRule.stored(400.0), 400)
    }

    func testALineBreakBecomesASpace() {
        XCTAssertEqual(CardMessagesRule.oneLine(" one\n\n  two \r\nthree"), "one two three")
        XCTAssertEqual(CardMessagesRule.oneLine("\n \n"), "")
    }

    func testTheButtonFoldsTheColumnAndTheFormHidesIt() {
        let d = desk()
        XCTAssertTrue(d.view.messagesVisible, "beside the page at the size it opens at")
        d.view.toggleMessages()
        XCTAssertFalse(d.view.messagesVisible)
        d.view.toggleMessages()
        d.model.page = .edit
        XCTAssertFalse(d.view.messagesVisible)
    }

    func testTheDotStandsForWhatWasNotOnScreen() {
        let folded = desk { $0.threadCount = 2 }
        folded.model.messagesShown = false
        XCTAssertFalse(folded.view.messagesFresh, "what was there when it opened is not new")
        folded.model.messagesSeen = 1
        XCTAssertTrue(folded.view.messagesFresh)
        folded.view.toggleMessages()
        XCTAssertFalse(folded.view.messagesFresh)
        XCTAssertEqual(folded.model.messagesSeen, 2)
        let above = desk { $0.threadCount = 2 }
        above.view.reader.left()
        above.model.messagesSeen = 1
        XCTAssertTrue(above.view.messagesFresh, "further up, the newest is not on screen")
    }

    func testTheChangeListsOnlyTheFieldsThatDiffer() {
        let differs = CardWindowModel.differences(
            mine: ["title": "Mine", "summary": "Same", "prompt": "Do it"],
            theirs: ["title": "Theirs", "summary": "Same", "other": "x"])
        XCTAssertEqual(differs.map(\.name), ["Title"])
        XCTAssertEqual(differs.first?.mine, "Mine")
        XCTAssertEqual(differs.first?.theirs, "Theirs")
        let d = desk()
        d.model.changedAt = 4
        d.model.theirs = ["title": "Theirs"]
        d.model.showsChange = true
        d.model.changedAt = nil
        XCTAssertTrue(d.model.theirs.isEmpty)
        XCTAssertFalse(d.model.showsChange)
    }

    func testTheCardsItWaitsOnAreUnsavedUntilSave() {
        let d = desk()
        XCTAssertFalse(d.model.holdsUnsent)
        d.model.editor.draft.blockedBy = "other"
        XCTAssertEqual(d.model.editedFields(d.view.card), ["Waits on"])
        XCTAssertTrue(d.model.holdsUnsent)
        d.model.putBack(d.view.card)
        XCTAssertFalse(d.model.holdsUnsent)
    }
}
