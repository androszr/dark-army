import XCTest
@testable import BobPanel

/// The repair pass on the Comm composer (13 Dec 2026): the caret is asked
/// for, Escape stops a turn only for a person in the field, and the small
/// state fixes around the completion popover and the copy row.
final class CommFocusTests: XCTestCase {
    private let now = Date(timeIntervalSince1970: 1_800_000_000)

    func testTheCaretNeedsAFreshGestureTheKeyPanelAndNoOtherCaret() {
        let fresh = now.addingTimeInterval(-1)
        XCTAssertTrue(CommFocusRules.mayAutoFocus(armedAt: fresh, now: now,
                                                  panelIsKey: true, otherFieldHasCaret: false))
        XCTAssertFalse(CommFocusRules.mayAutoFocus(armedAt: nil, now: now,
                                                   panelIsKey: true, otherFieldHasCaret: false),
                       "a remount nobody asked for")
        XCTAssertFalse(CommFocusRules.mayAutoFocus(armedAt: now.addingTimeInterval(-60), now: now,
                                                   panelIsKey: true, otherFieldHasCaret: false),
                       "a stale gesture is no reason")
        XCTAssertFalse(CommFocusRules.mayAutoFocus(armedAt: fresh, now: now,
                                                   panelIsKey: false, otherFieldHasCaret: false),
                       "a hidden or unfocused panel")
        XCTAssertFalse(CommFocusRules.mayAutoFocus(armedAt: fresh, now: now,
                                                   panelIsKey: true, otherFieldHasCaret: true),
                       "never steal the reply strip's or the search's caret")
    }

    func testTheRetryWindowOutlastsTheMountWindow() {
        let armed = now.addingTimeInterval(-5)
        XCTAssertFalse(CommFocusRules.mayAutoFocus(armedAt: armed, now: now,
                                                   panelIsKey: true, otherFieldHasCaret: false))
        XCTAssertTrue(CommFocusRules.mayAutoFocus(armedAt: armed, now: now,
                                                  panelIsKey: true, otherFieldHasCaret: false,
                                                  window: CommFocusRules.retryWindow))
    }

    func testEscapeStopsOnlyForAPersonInTheField() {
        XCTAssertEqual(CommFocusRules.escape(stopShown: true, engaged: true), .stop)
        XCTAssertEqual(CommFocusRules.escape(stopShown: true, engaged: false), .blur,
                       "an auto-focused, untouched field never cancels the turn")
        XCTAssertEqual(CommFocusRules.escape(stopShown: false, engaged: false), .blur)
        XCTAssertEqual(CommFocusRules.escape(stopShown: false, engaged: true), .pass)
    }

    @MainActor
    func testANewWordShowsNoRowsOfTheOldOne() async {
        let model = CommCompletionModel()
        let rows = [CommCompletionItem(name: "/compact", detail: "")]
        model.update(text: "/co", caret: 3) { _, _ in rows }
        try? await Task.sleep(nanoseconds: 400_000_000)
        XCTAssertTrue(model.isOpen)
        model.move(1)
        // The word changes; the read for the new one is still 70 ms away.
        model.update(text: "/cos", caret: 4) { _, _ in
            try? await Task.sleep(nanoseconds: 2_000_000_000)
            return []
        }
        XCTAssertTrue(model.items.isEmpty, "Tab or Return must not insert a stale row")
        XCTAssertNil(model.chosen)
        XCTAssertEqual(model.selected, 0)
    }

    @MainActor
    func testEscapesHoldEndsWhenNoWordIsUnderTheCaret() async {
        let model = CommCompletionModel()
        let rows = [CommCompletionItem(name: "/compact", detail: "")]
        model.update(text: "/co", caret: 3) { _, _ in rows }
        try? await Task.sleep(nanoseconds: 400_000_000)
        model.dismiss()
        XCTAssertFalse(model.isOpen)
        // The caret leaves the word with the popover already shut…
        model.update(text: "hello", caret: 5) { _, _ in rows }
        // …and the same word typed again is offered again.
        model.update(text: "/co", caret: 3) { _, _ in rows }
        try? await Task.sleep(nanoseconds: 400_000_000)
        XCTAssertTrue(model.isOpen, "the old dismissal must not outlive the word")
    }

    @MainActor
    func testALateExitFromOneRowOfARunKeepsTheRunHovered() {
        let hover = CommHover()
        hover.set(7, row: 1, inside: true)
        hover.set(7, row: 2, inside: true)      // enter B …
        hover.set(7, row: 1, inside: false)     // … then A's exit arrives
        XCTAssertEqual(hover.run, 7)
        hover.set(7, row: 2, inside: false)
        XCTAssertNil(hover.run)
    }
}
