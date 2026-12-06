import SwiftUI
import XCTest
@testable import BobPanel

/// The inbox's arithmetic half: the numbers the drawing is built from and
/// the one ink decision. Pure statics — no window, no snapshot.
final class InboxLayoutTests: XCTestCase {

    func testFaceIsTheSlotAndTheMinimumTitleHeight() {
        XCTAssertEqual(InboxLayout.face, 28)
    }

    func testEntryPaddingAndTextSpacing() {
        XCTAssertEqual(InboxLayout.entryVPad, 10)
        XCTAssertEqual(InboxLayout.textSpacing, 4)
    }

    /// The whole diagnosis in one line: an entry's own lines must sit closer
    /// together than two entries do.
    func testAnEntryIsTighterInsideThanBetween() {
        XCTAssertGreaterThan(InboxLayout.entryVPad, InboxLayout.textSpacing)
    }

    /// UI audit F4: the action chrome is the `meta` type role.
    func testActionChromeSize() {
        XCTAssertEqual(InboxLayout.actionSize, Theme.Text.meta.size)
    }

    /// UI audit Q1: `Dismiss all` is quiet at rest and a danger outline
    /// once armed (the wording changes too, so red is never the only clue).
    func testDismissAllIsQuietAtRestAndDangerWhenArmed() {
        XCTAssertEqual(InboxLayout.dismissAllVariant(armed: false), .quiet)
        XCTAssertEqual(InboxLayout.dismissAllVariant(armed: true), .danger)
    }

    /// UI audit Q1: the primary button is named by what the press lets
    /// the person do.
    func testThePrimaryVerbIsNamedByKind() {
        XCTAssertEqual(InboxLayout.verb(for: .question), "Answer")
        XCTAssertEqual(InboxLayout.verb(for: .permission), "Answer")
        XCTAssertEqual(InboxLayout.verb(for: .endedWork), "Review")
        XCTAssertEqual(InboxLayout.verb(for: .manualCheck), "Check")
        XCTAssertEqual(InboxLayout.verb(for: .waiting), "Open")
    }
}
