import SwiftUI
import XCTest
@testable import BobPanel

/// The lines above the columns, what an empty board says and Ship's side.
@MainActor
final class BoardLinesTests: XCTestCase {
    private func goal(_ id: String, on: Bool = true, column: String = "in_progress") -> BoardCard {
        var card = BoardCard()
        card.id = id
        card.kind = "goal"
        card.goalOn = on
        card.project = "alpha"
        card.column = column
        return card
    }

    func testAGoalThatEndsLetsGoOfTheBoard() {
        let running = [goal("a"), goal("b")]
        XCTAssertEqual(BoardGoalRule.running(running + [goal("c", on: false)]) { _ in true }.map(\.id),
                       ["a", "b"])
        XCTAssertEqual(BoardGoalRule.ordered(running, first: "b").map(\.id), ["b", "a"])
        XCTAssertTrue(BoardGoalRule.ends("a", before: running, now: [goal("a", column: "done")]))
        XCTAssertFalse(BoardGoalRule.ends("a", before: running, now: running))
        XCTAssertFalse(BoardGoalRule.ends("", before: running, now: []))
        XCTAssertEqual(BoardGoalRule.stepWords(done: 2, total: 7), "step 3 of 7")
        XCTAssertEqual(BoardGoalRule.stepWords(done: 7, total: 7), "step 7 of 7")
        XCTAssertEqual(BoardGoalRule.stepWords(done: 0, total: 0), "no steps yet")
    }

    func testTheProjectLineReadsTheQueuesOwnFigures() {
        var board = Board()
        var figures = QueueLine(project: "alpha", queued: 3, queueLimit: 20, taken: 1, places: 4)
        figures.root = "/w/alpha"
        board.queueLines = [figures]
        let facts = BoardProjectFacts.read("alpha", board: board, report: { $0 },
                                           planned: { _ in true })
        XCTAssertEqual(facts.words, "1 working \u{00B7} 3 of 20 queued")
        XCTAssertEqual(facts.root, "/w/alpha")
        XCTAssertEqual(facts.planned, 0)
        XCTAssertEqual(facts.report, "/w/alpha")
        XCTAssertEqual(BoardProjectFacts.read("beta", board: board, report: { _ in "" },
                                              planned: { _ in true }).words, "")
    }

    func testShipLiesOverTheColumnsOnlyWhereTheyWouldNotFit() {
        XCTAssertFalse(BoardShip.over(1440))
        XCTAssertTrue(BoardShip.over(960))
        XCTAssertFalse(BoardShip.offered(deploy: DeployGroup(), live: LiveGroup()) { _ in true })
        XCTAssertEqual(BoardShip.words(1), "1 merged change, not yet out")
    }

    func testShipBesideTheBoardStaysInsideItsWindow() {
        for width in [960.0, 1100, 1440] {
            final class Box { var left = CGRect.zero; var right = CGRect.zero }
            let box = Box()
            let window = DemoWindow(size: NSSize(width: width, height: 700)) {
                ShipLayout {
                    Color.clear.onGeometryChange(for: CGRect.self) { $0.frame(in: .global) }
                        action: { box.left = $0 }
                    Color.clear.onGeometryChange(for: CGRect.self) { $0.frame(in: .global) }
                        action: { box.right = $0 }
                }
            }
            defer { window.close() }
            window.settle(0.2)
            XCTAssertLessThanOrEqual(box.right.maxX, width + 1)
            XCTAssertEqual(box.right.width, BoardShip.width, accuracy: 1)
            if !BoardShip.over(width) {
                XCTAssertLessThanOrEqual(box.left.maxX, box.right.minX + 1)
            }
        }
    }
}
