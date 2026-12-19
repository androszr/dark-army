import XCTest
@testable import BobPanel

/// `NoWorkWrapUpSlot.noWorkCard` — the planning terminal of a Prep card its
/// refinement flagged as needing no work ends on Delete card & close
/// terminal; every other session keeps the plain close.
final class NoWorkWrapUpTests: XCTestCase {
    private func board(_ cards: [BoardCard]) -> Board {
        var b = Board()
        b.available = true
        b.cards = cards
        return b
    }

    private func refining(_ id: String, session: String, noWork: Bool) -> BoardCard {
        var c = BoardCard()
        c.id = id
        c.title = id
        c.column = "prep"
        c.refineSessionId = session
        c.refineState = "live"
        c.noWorkNote = noWork ? "duplicate of another card" : ""
        c.noWorkDue = noWork
        return c
    }

    func testFlaggedPlanningRunOffersDelete() {
        let b = board([refining("dup", session: "S", noWork: true)])
        XCTAssertEqual(NoWorkWrapUpSlot.noWorkCard(board: b, sessionId: "S")?.id, "dup")
    }

    func testOrdinaryPlanningRunKeepsThePlainClose() {
        let b = board([refining("plan", session: "S", noWork: false)])
        XCTAssertNil(NoWorkWrapUpSlot.noWorkCard(board: b, sessionId: "S"))
    }

    func testAnotherSessionNeverPicksTheCard() {
        let b = board([refining("dup", session: "S", noWork: true)])
        XCTAssertNil(NoWorkWrapUpSlot.noWorkCard(board: b, sessionId: "T"))
        XCTAssertNil(NoWorkWrapUpSlot.noWorkCard(board: b, sessionId: ""))
    }
}
