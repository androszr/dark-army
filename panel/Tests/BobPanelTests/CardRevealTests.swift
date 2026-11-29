import XCTest
@testable import BobPanel

/// `Board.card(forSession:)` — which card a session's readout links back to.
///
/// The rule is a two-rung ladder over the daemon's own bookkeeping: the card
/// the session is *executing* first, the Prep card it is *refining* second.
final class CardRevealTests: XCTestCase {
    private func card(id: String,
                      session: String = "",
                      refine: String = "",
                      title: String = "",
                      project: String = "dark-army") -> BoardCard {
        var c = BoardCard()
        c.id = id
        c.title = title.isEmpty ? id : title
        c.project = project
        c.sessionId = session
        c.refineSessionId = refine
        // A refine link is only a link while the refinement is running; the
        // field outlives it as an audit trail. Fixtures that mean "refining"
        // must say so, exactly as the daemon does.
        c.refineState = refine.isEmpty ? "" : "live"
        return c
    }

    private func board(_ cards: [BoardCard]) -> Board {
        var b = Board()
        b.available = true
        b.cards = cards
        return b
    }

    func testExecutingBindingOutranksRefining() {
        let b = board([
            card(id: "refining", refine: "S"),
            card(id: "executing", session: "S"),
        ])
        XCTAssertEqual(b.card(forSession: "S")?.id, "executing")
    }

    func testRefiningBindingResolvesWhenNothingIsExecuting() {
        let b = board([
            card(id: "other", session: "T"),
            card(id: "refining", refine: "S"),
        ])
        XCTAssertEqual(b.card(forSession: "S")?.id, "refining")
    }

    func testNoBindingResolvesToNothing() {
        let b = board([card(id: "a"), card(id: "b", session: "T")])
        XCTAssertNil(b.card(forSession: "S"))
    }

    func testEmptySessionIdNeverMatchesAnUnstartedCard() {
        let b = board([card(id: "unstarted"), card(id: "unrefined")])
        XCTAssertNil(b.card(forSession: ""))
    }

    func testSnapshotOrderBreaksATie() {
        let b = board([
            card(id: "first", session: "S"),
            card(id: "second", session: "S"),
        ])
        XCTAssertEqual(b.card(forSession: "S")?.id, "first")
    }

    /// The bug this gate exists for. `attach_plan` clears `refine_state` and
    /// leaves `refine_session_id` standing, so the session that wrote the plan
    /// still names a card that has since been dispatched to another agent.
    /// It must not claim it.
    func testAFinishedRefinementNoLongerClaimsTheCard() {
        var stale = card(id: "planned", session: "OTHER", refine: "S")
        stale.refineState = ""          // attach_plan cleared it; the id stayed.
        XCTAssertNil(board([stale]).card(forSession: "S"))
    }

    /// And the same card must still resolve for the agent actually on it.
    func testTheExecutingSessionStillResolvesAStalelyRefinedCard() {
        var stale = card(id: "planned", session: "OTHER", refine: "S")
        stale.refineState = ""
        XCTAssertEqual(board([stale]).card(forSession: "OTHER")?.id, "planned")
    }

    func testEmptyBoardResolvesToNothing() {
        XCTAssertNil(Board().card(forSession: "S"))
    }
}
