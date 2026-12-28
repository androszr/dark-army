import XCTest
@testable import BobPhone

final class PhoneCardLayoutTests: XCTestCase {
    func testEverySectionTheMacDrawsHasAHomeOnThePhone() {
        for stage in CardSections.Stage.allCases {
            for section in CardSections.Section.allCases where section != .more {
                XCTAssertNotNil(PhoneCardLayout.home(of: section, stage: stage),
                                "\(section)")
            }
        }
    }

    func testACardThatAsksSomethingDrawsRowsInPlaceOfTabs() {
        XCTAssertFalse(PhoneCardLayout.showsTabs(.needsAnswer, tab: .summary))
        XCTAssertTrue(PhoneCardLayout.showsTabs(.needsAnswer, tab: .plan))
        XCTAssertTrue(PhoneCardLayout.showsTabs(.building, tab: .summary))
        // A finished card's page offers *Ask for a change*, except while the
        // Mac would refuse the move (merging) or the box is already open.
        for kind in CardStateKind.allCases {
            XCTAssertEqual(PhoneCardLayout.asksForChange(
                column: "done", supported: true, kind: kind, open: false),
                           kind != .merging, "\(kind)")
            XCTAssertFalse(PhoneCardLayout.asksForChange(
                column: "done", supported: false, kind: kind, open: false))
            XCTAssertFalse(PhoneCardLayout.asksForChange(
                column: "done", supported: true, kind: kind, open: true))
            XCTAssertFalse(PhoneCardLayout.asksForChange(
                column: "backlog", supported: true, kind: kind, open: false))
        }
    }

    func testAPriorityNobodyMovedKeepsItsNumber() {
        XCTAssertEqual(HowSoonRule.text(at: 55, current: "57"), "57")
        XCTAssertEqual(HowSoonRule.text(at: 72, current: "57"), "70")
        XCTAssertEqual(HowSoonRule.shown(""), "No opinion")
        XCTAssertEqual(HowSoonRule.words("0"), "Later")
        XCTAssertEqual(HowSoonRule.words("90"), "Now")
    }
}
