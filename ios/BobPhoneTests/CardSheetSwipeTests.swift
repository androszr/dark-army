import XCTest
@testable import BobPhone

/// The Board's stage order as a rule, and the router's `replaceTop` on a
/// card rung. The table also runs on the host under `swiftc`
/// (`host/tests/test_phone_card_sheet_swipe.py`).
@MainActor
final class CardSheetSwipeTests: XCTestCase {
    override func tearDown() {
        for id in ["card/zero", "card/one", "card/two"] { _ = PhonePlaceStore.shared.takeOrphanDraft(for: id) }
        super.tearDown()
    }

    private func card(_ id: String, project: String = "") -> BoardCard {
        var c = BoardCard()
        c.id = id
        c.title = "Card \(id)"
        c.project = project
        c.column = "in_progress"
        return c
    }

    func testOrderKeepsTheMacsOrderAndPutsTheWaitingFirst() {
        let cards = [card("b1", project: "b"), card("a2", project: "a"), card("u3"), card("b4", project: "b")]
        XCTAssertEqual(CardSheetSwipe.order(cards, waiting: [], id: \.id), ["b1", "a2", "u3", "b4"])
        XCTAssertEqual(CardSheetSwipe.order(cards, waiting: ["u3", "b4"], id: \.id),
                       ["u3", "b4", "b1", "a2"])
    }

    func testOrderDedupesAndEndsStop() {
        XCTAssertEqual(CardSheetSwipe.order([card("a1"), card("a1")], waiting: [], id: \.id), ["a1"])
        XCTAssertEqual(CardSheetSwipe.order([BoardCard](), waiting: [], id: \.id), [])
        let order = CardSheetSwipe.order([card("a2"), card("b1"), card("u3")], waiting: [], id: \.id)
        XCTAssertNil(AgentSheetSwipe.neighbour(of: "u3", in: order, .next))
        XCTAssertNil(AgentSheetSwipe.neighbour(of: "a2", in: order, .previous))
        XCTAssertEqual(AgentSheetSwipe.neighbour(of: "a2", in: order, .next), "b1")
    }

    func testReplaceTopSwapsTheCardWithoutClosing() {
        let router = PhoneSheetRouter()
        router.show(.card(card("one")))
        let before = router.topState?.id
        router.replaceTop(.card(card("two")))
        XCTAssertEqual(router.stack.count, 1)
        XCTAssertEqual(router.top?.id, "card/two")
        XCTAssertNotNil(router.presentation)
        XCTAssertNotEqual(router.topState?.id, before)
    }

    func testBackAfterASwipeReturnsToWhereTheCardWasOpenedFrom() {
        let router = PhoneSheetRouter()
        router.show(.card(card("zero")))
        router.show(.card(card("one")))
        router.replaceTop(.card(card("two")))
        router.back()
        XCTAssertEqual(router.top?.id, "card/zero")
    }

    func testReplaceTopOfTheEqualCardKeepsTheState() {
        let router = PhoneSheetRouter()
        router.show(.card(card("one")))
        let before = router.topState?.id
        router.replaceTop(.card(card("one")))
        XCTAssertEqual(router.topState?.id, before)
    }

    func testATypedMessageSurvivesSwipingAwayAndBack() {
        let router = PhoneSheetRouter()
        router.show(.card(card("one")))
        router.topState!.cardDraft(for: "one").messageText = "half"
        router.replaceTop(.card(card("two")))
        router.replaceTop(.card(card("one")))
        XCTAssertEqual(router.topState!.cardDraft(for: "one").messageText, "half")
    }
}
