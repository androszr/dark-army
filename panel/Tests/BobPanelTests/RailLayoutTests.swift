import XCTest
@testable import BobPanel

/// The workspace's pane and Escape rules, tabled. Every function in
/// `RailLayout` is pure, so the decisions the view draws from are pinned
/// here rather than on a screen.
final class RailLayoutTests: XCTestCase {

    // MARK: leftPane

    func testAgentsTabWithSelectionIsDetail() {
        XCTAssertEqual(RailLayout.leftPane(tab: .agents, selected: "s1"),
                       .detail("s1"))
    }

    func testAgentsTabWithoutSelectionIsBoard() {
        XCTAssertEqual(RailLayout.leftPane(tab: .agents, selected: nil), .board)
    }

    func testInboxTabIsAlwaysBoard() {
        XCTAssertEqual(RailLayout.leftPane(tab: .inbox, selected: "s1"), .board)
        XCTAssertEqual(RailLayout.leftPane(tab: .inbox, selected: nil), .board)
    }

    func testAPageCoversTheBoardWithOrWithoutASelection() {
        let pages: [(PanelView.Tab, RailLayout.LeftPane)] = [
            (.history, .history), (.reports, .reports), (.autopilot, .autopilot),
        ]
        for (tab, pane) in pages {
            for selected in ["s1", nil] {
                XCTAssertEqual(RailLayout.leftPane(tab: tab, selected: selected), pane)
            }
        }
        XCTAssertTrue(PanelView.Tab.tucked.contains(.autopilot))
        XCTAssertFalse(PanelView.Tab.primary.contains(.autopilot))
    }

    // MARK: escapeRung

    /// The ladder, innermost first: end typing or clear a filter, the list,
    /// the floating column, the agent, the drill-in, then Back. Each rung
    /// wins with everything under it open, and answers with it all closed.
    func testEscapesLadderInOrder() {
        func rung(from open: Int, alone: Bool = false) -> RailLayout.EscapeRung {
            func on(_ step: Int) -> Bool { alone ? step == open : step >= open }
            return RailLayout.escapeRung(editing: on(0), filterActive: on(1), listOpen: on(2),
                                         columnOpen: on(3), detailOpen: on(4), drilledIn: on(5))
        }
        let ladder: [RailLayout.EscapeRung] = [.endEditing, .endEditing, .closeList, .closeColumn,
                                               .deselect, .popDrill, .back]
        XCTAssertEqual(ladder.indices.map { rung(from: $0) }, ladder)
        XCTAssertEqual(ladder.indices.map { rung(from: $0, alone: true) }, ladder)
    }

    func testEveryPlaceHasItsPane() {
        func pane(_ place: WindowPlace, _ agent: String? = nil) -> RailLayout.LeftPane {
            RailLayout.pane(for: WindowSpot(place, agent: agent))
        }
        XCTAssertEqual(pane(.dashboard), .board)
        XCTAssertEqual(pane(.board), .board)
        XCTAssertEqual(pane(.board, "s1"), .detail("s1"))
        XCTAssertEqual(pane(.terminals, "s1"), .terminals)
        XCTAssertEqual(pane(.chief), .terminals)
        XCTAssertEqual(pane(.leads), .terminals)
        XCTAssertEqual(pane(.support), .terminals)
        XCTAssertEqual(pane(.library, "s1"), .reports)
        XCTAssertEqual(pane(.autopilot), .autopilot)
        XCTAssertEqual(pane(.scout), .terminals)
        XCTAssertEqual(pane(.history), .history)
        XCTAssertEqual(pane(.testMachines), .testMachines)
        XCTAssertEqual(RailLayout.page(for: .library), .reports)
        XCTAssertNil(RailLayout.page(for: .board))
    }

    // MARK: selectionAfterTap

    func testTapOnSelectedRowUnselects() {
        XCTAssertNil(RailLayout.selectionAfterTap(selected: "s1", tapped: "s1"))
    }

    func testTapOnAnotherRowSelectsIt() {
        XCTAssertEqual(RailLayout.selectionAfterTap(selected: "s1", tapped: "s2"), "s2")
    }

    func testTapFromNothingSelects() {
        XCTAssertEqual(RailLayout.selectionAfterTap(selected: nil, tapped: "s2"), "s2")
    }

    // MARK: reaimAfterListChange

    func testPrunedSelectionReaims() {
        XCTAssertTrue(RailLayout.reaimAfterListChange(selected: "s1", listed: ["s2"]))
    }

    func testEmptySelectionDoesNotReaim() {
        XCTAssertFalse(RailLayout.reaimAfterListChange(selected: nil, listed: ["s2"]))
        XCTAssertFalse(RailLayout.reaimAfterListChange(selected: nil, listed: []))
    }

    func testListedSelectionStays() {
        XCTAssertFalse(RailLayout.reaimAfterListChange(selected: "s1", listed: ["s1", "s2"]))
    }

    // MARK: aimAfterSnapshot

    func testPendingOpenAimsOnceNothingIsSelected() {
        // The open aimed against a frozen snapshot and found nobody; the
        // first live one gets one more go.
        XCTAssertTrue(RailLayout.aimAfterSnapshot(pending: true, selected: nil,
                                                  revealedForCard: false))
    }

    func testNoPendingOpenNeverAims() {
        // An ordinary snapshot on an open panel must not reopen a closed
        // detail.
        XCTAssertFalse(RailLayout.aimAfterSnapshot(pending: false, selected: nil,
                                                   revealedForCard: false))
    }

    func testPendingOpenLeavesASelectionAlone() {
        // The stale aim, a banner's focus request or a click already chose.
        XCTAssertFalse(RailLayout.aimAfterSnapshot(pending: true, selected: "s1",
                                                   revealedForCard: false))
    }

    func testPendingOpenNeverCoversARevealedCard() {
        // The reverse jump and the `card ⌗` chip asked for the board.
        XCTAssertFalse(RailLayout.aimAfterSnapshot(pending: true, selected: nil,
                                                   revealedForCard: true))
        XCTAssertFalse(RailLayout.aimAfterSnapshot(pending: true, selected: "s1",
                                                   revealedForCard: true))
    }

    // MARK: splitHeights

    func testSplitAtDefaultFraction() {
        let h = RailLayout.splitHeights(total: 1000, fraction: 0.6, minEach: 120)
        XCTAssertEqual(h.top, 400)
        XCTAssertEqual(h.bottom, 600)
    }

    func testSplitBelowTwiceMinimumIsEven() {
        let h = RailLayout.splitHeights(total: 200, fraction: 0.8, minEach: 120)
        XCTAssertEqual(h.top, 100)
        XCTAssertEqual(h.bottom, 100)
    }

    func testSplitHoldsBothMinimums() {
        let low = RailLayout.splitHeights(total: 300, fraction: 0.1, minEach: 120)
        XCTAssertEqual(low.bottom, 120)
        let high = RailLayout.splitHeights(total: 300, fraction: 0.95, minEach: 120)
        XCTAssertEqual(high.top, 120)
    }

    func testSplitSumsToTotal() {
        for total: CGFloat in [0, 50, 239, 240, 241, 777, 1234] {
            for fraction: CGFloat in [0, 0.2, 0.6, 0.8, 1] {
                let h = RailLayout.splitHeights(total: total, fraction: fraction, minEach: 120)
                XCTAssertEqual(h.top + h.bottom, total, accuracy: 0.0001,
                               "total \(total) fraction \(fraction)")
                XCTAssertGreaterThanOrEqual(h.top, 0)
                XCTAssertGreaterThanOrEqual(h.bottom, 0)
            }
        }
    }

    // MARK: draggedFraction

    func testDragDownShrinksTerminal() {
        XCTAssertEqual(RailLayout.draggedFraction(start: 0.6, delta: 100, total: 1000),
                       0.5, accuracy: 0.0001)
    }

    func testDragUpGrowsTerminal() {
        XCTAssertEqual(RailLayout.draggedFraction(start: 0.6, delta: -100, total: 1000),
                       0.7, accuracy: 0.0001)
    }

    func testDragClampsBothEnds() {
        XCTAssertEqual(RailLayout.draggedFraction(start: 0.6, delta: 5000, total: 1000), 0.2)
        XCTAssertEqual(RailLayout.draggedFraction(start: 0.6, delta: -5000, total: 1000), 0.8)
    }

    func testDragIgnoresZeroTotal() {
        XCTAssertEqual(RailLayout.draggedFraction(start: 0.6, delta: 100, total: 0), 0.6)
        XCTAssertEqual(RailLayout.draggedFraction(start: 0.6, delta: 100, total: -5), 0.6)
    }

    // MARK: steppedFraction

    func testStepUpGrowsTerminalByOneStep() {
        XCTAssertEqual(RailLayout.steppedFraction(start: 0.6, up: true),
                       0.7, accuracy: 0.0001)
    }

    func testStepDownShrinksTerminalByOneStep() {
        XCTAssertEqual(RailLayout.steppedFraction(start: 0.6, up: false),
                       0.5, accuracy: 0.0001)
    }

    func testStepClampsBothEnds() {
        XCTAssertEqual(RailLayout.steppedFraction(start: 0.8, up: true), 0.8)
        XCTAssertEqual(RailLayout.steppedFraction(start: 0.75, up: true), 0.8)
        XCTAssertEqual(RailLayout.steppedFraction(start: 0.2, up: false), 0.2)
        XCTAssertEqual(RailLayout.steppedFraction(start: 0.25, up: false), 0.2)
    }

    func testTheBoardsEscapeRungsGoFieldLookSearchChoice() {
        XCTAssertTrue(RailLayout.boardOnShow(WindowSpot(.board)))
        XCTAssertFalse(RailLayout.boardOnShow(WindowSpot(.library)))
        func rung(_ editing: Bool, _ look: Bool, _ search: Bool, _ pick: Bool)
        -> RailLayout.EscapeRung {
            RailLayout.escapeRung(editing: editing, filterActive: false,
                                  boardLook: look, boardSearching: search, boardPicked: pick)
        }
        XCTAssertEqual(rung(true, true, true, true), .endEditing)
        XCTAssertEqual(rung(false, true, true, true), .closeLook)
        XCTAssertEqual(rung(false, false, true, true), .clearSearch)
        XCTAssertEqual(rung(false, false, false, true), .clearChoice)
        // Ship closes after the quick look, and once.
        func ship(look: Bool) -> RailLayout.EscapeRung {
            RailLayout.escapeRung(editing: false, filterActive: false, boardLook: look,
                                  boardShip: true, boardSearching: true)
        }
        XCTAssertEqual(ship(look: true), .closeLook)
        XCTAssertEqual(ship(look: false), .closeShip)
    }
}
