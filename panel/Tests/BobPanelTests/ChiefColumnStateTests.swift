import XCTest
@testable import BobPanel

final class ChiefColumnStateTests: XCTestCase {
    func testTheColumnStandsOnTheDashboardUntilAPersonSaysOtherwise() {
        let state = ChiefColumnState.stored(saved: nil, oldHidden: false)
        XCTAssertTrue(state.isOpen(.dashboard))
        for place in WindowPlace.views where place != .dashboard {
            XCTAssertFalse(state.isOpen(place), place.rawValue)
        }
    }

    func testAHiddenRailIsAFlipOnTheDashboard() {
        XCTAssertFalse(ChiefColumnState.stored(saved: nil, oldHidden: true).isOpen(.dashboard))
    }

    func testAnEmptyListOutranksTheOldKey() {
        XCTAssertTrue(ChiefColumnState.stored(saved: [String](), oldHidden: true).isOpen(.dashboard))
    }

    func testEachPlaceKeepsItsOwnChoice() {
        var state = ChiefColumnState()
        state.toggle(.board, overlay: false)
        XCTAssertTrue(state.isOpen(.board))
        XCTAssertTrue(state.isOpen(.dashboard))
        XCTAssertEqual(state.written, ["board"])
        XCTAssertEqual(ChiefColumnState.stored(saved: state.written, oldHidden: false), state)
    }

    func testTheFloatingColumnStartsClosedAndIsNeverWritten() {
        var state = ChiefColumnState()
        XCTAssertFalse(state.shown(.dashboard, overlay: true))
        state.toggle(.dashboard, overlay: true)
        XCTAssertTrue(state.shown(.dashboard, overlay: true))
        XCTAssertEqual(state.written, [])
    }
}
