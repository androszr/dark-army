import XCTest
@testable import BobPanel

/// The Dock badge's words and the stdin value it reads (`DockBadge`).
final class DockBadgeTests: XCTestCase {
    func testTheLabelClearsAtZeroAndCapsAboveNinetyNine() {
        XCTAssertNil(DockBadge.label(0))
        XCTAssertNil(DockBadge.label(-3))
        XCTAssertEqual(DockBadge.label(1), "1")
        XCTAssertEqual(DockBadge.label(99), "99")
        XCTAssertEqual(DockBadge.label(100), "99+")
    }

    func testOnlyANumberIsACount() {
        XCTAssertEqual(DockBadge.count(from: NSNumber(value: 4)), 4)
        XCTAssertEqual(DockBadge.count(from: 4.0), 4)
        XCTAssertEqual(DockBadge.count(from: 4), 4)
        XCTAssertNil(DockBadge.count(from: "4"))
        XCTAssertNil(DockBadge.count(from: nil))
        XCTAssertNil(DockBadge.count(from: NSNumber(value: true)))
    }

    func testAStdinLineDecodesToItsCount() throws {
        let data = Data(#"{"action":"badge","count":3}"#.utf8)
        let obj = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
        XCTAssertEqual(DockBadge.count(from: obj["count"]), 3)
        XCTAssertEqual(DockBadge.label(DockBadge.count(from: obj["count"]) ?? 0), "3")
    }
}
