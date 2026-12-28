import XCTest
@testable import BobPanel

/// `DockToggle`: a click on the menu bar's strip hides a window that is in
/// front and shows any other. The Dock icon only ever shows
/// (`host/tests/test_strip_outside.py`).
final class DockToggleTests: XCTestCase {
    func testStripFrontsAWindowPeekingFromBehindAnotherApp() {
        // The bug: on screen but another app in front — the first click hid it.
        XCTAssertEqual(DockToggle.stripVerdict(seen: true, active: false,
                                               hidden: false), .show)
    }

    func testStripShowsAnOffScreenOrHiddenWindow() {
        XCTAssertEqual(DockToggle.stripVerdict(seen: false, active: true,
                                               hidden: false), .show)
        XCTAssertEqual(DockToggle.stripVerdict(seen: false, active: false,
                                               hidden: true), .show)
        XCTAssertEqual(DockToggle.stripVerdict(seen: true, active: true,
                                               hidden: true), .show)
    }

    func testStripHidesOnlyAWindowAlreadyInFront() {
        XCTAssertEqual(DockToggle.stripVerdict(seen: true, active: true,
                                               hidden: false), .hide)
    }
}
