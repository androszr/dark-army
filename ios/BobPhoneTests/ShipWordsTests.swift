import XCTest
@testable import BobPhone

/// The Ship page's words.
final class ShipWordsTests: XCTestCase {
    private var project: DeployProject {
        var p = DeployProject()
        p.project = "inkwell"
        p.remote = "origin"
        p.branch = "main"
        p.visibility = "public"
        return p
    }

    func testOneChangeAndNoNextVersion() {
        var p = project
        p.changed = 1
        XCTAssertEqual(ShipWords.changes(p, since: ""), "1 change")
        XCTAssertEqual(ShipWords.button(p), "Ship\u{2026}")
        XCTAssertEqual(ShipWords.question(p).title, "Ship inkwell?")
        XCTAssertTrue(ShipWords.question(p).detail.contains("public"))
        XCTAssertTrue(ShipWords.question(p).detail.hasSuffix("1 change goes out."))
    }

    func testManyChangesAndANextVersion() {
        var p = project
        p.more = 3
        p.nextVersion = "1.5"
        XCTAssertEqual(ShipWords.changes(p, since: "1.4"), "3 changes since version 1.4")
        XCTAssertEqual(ShipWords.button(p), "Ship version 1.5\u{2026}")
        XCTAssertEqual(ShipWords.question(p).title, "Ship version 1.5 of inkwell?")
        XCTAssertEqual(ShipWords.rowDetail(merged: 4, other: true, live: true), "4 merged, not yet out")
        XCTAssertEqual(ShipWords.rowDetail(merged: 0, other: false, live: true),
                       "Live this week")
        XCTAssertEqual(ShipWords.rowDetail(merged: 0, other: false, live: false),
                       "Nothing waiting to go out")
    }

    func testOnlyTheFirstShippableProjectIsFilled() {
        XCTAssertTrue(ShipWords.filled("a", offered: ["a", "b"]))
        XCTAssertFalse(ShipWords.filled("b", offered: ["a", "b"]))
    }
}
