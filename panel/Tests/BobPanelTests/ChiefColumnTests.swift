import XCTest
@testable import BobPanel

/// The Chief column's own rules (`ChiefColumn.swift`): what it draws and when.
final class ChiefColumnTests: XCTestCase {
    func testNeedsYouIsAListOnlyWhileSomethingWaits() {
        XCTAssertFalse(ChiefColumnRules.listsNeeds(count: 0))
        XCTAssertTrue(ChiefColumnRules.listsNeeds(count: 1))
    }

    func testTheQueueIsASectionOnlyWhileItHoldsAQuestion() {
        XCTAssertFalse(ChiefColumnRules.showsAsks([], ownQuestion: false))
        XCTAssertTrue(ChiefColumnRules.showsAsks([], ownQuestion: true))
    }

    func testTheHeaderSaysWhatTheBannerSaid() {
        for mood in [ChiefBannerRules.Mood.needsYou, .browsing, .working, .coffee, .offDuty] {
            XCTAssertEqual(ChiefColumnRules.headline(mood), ChiefBannerRules.line(mood))
        }
    }

    func testFourRowsShowBeforeTheListScrolls() {
        // About four inbox entries (an entry is ~58pt) and a column that
        // leaves the chat the larger share of a 700pt window.
        XCTAssertGreaterThanOrEqual(ChiefColumnRules.needsMaxHeight, 4 * 52)
        XCTAssertLessThanOrEqual(ChiefColumnRules.needsMaxHeight, 260)
    }

    func testTheRailHasNoTabStripToCycle() {
        // The four old tabs stay as values the code reads; the strip is gone.
        XCTAssertEqual(PanelView.Tab.primary, [.inbox, .agents, .map, .chief])
        XCTAssertTrue(PanelView.Tab.agents.showsFleet)
    }

    func testThePaletteOffersTheNewViewsNotTheOldTabs() {
        let names = CommandPalette.views.map(\.name)
        XCTAssertTrue(names.contains("Dashboard"))
        XCTAssertTrue(names.contains("Chief"))
        for gone in ["Inbox", "Agents", "Map"] { XCTAssertFalse(names.contains(gone)) }
    }
}
