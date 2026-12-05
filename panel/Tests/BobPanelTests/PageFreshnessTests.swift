import XCTest
@testable import BobPanel

final class PageFreshnessTests: XCTestCase {
    private let now = Date(timeIntervalSince1970: 1_000_000)

    func testLoadingWinsOverAnAge() {
        XCTAssertEqual(PageFreshness.words(readAt: now, loading: true, now: now), "reading…")
    }

    func testNoReadYetSaysNothing() {
        XCTAssertEqual(PageFreshness.words(readAt: nil, loading: false, now: now), "")
    }

    func testTheAgeLadder() {
        func at(_ s: TimeInterval) -> String {
            PageFreshness.words(readAt: now.addingTimeInterval(-s), loading: false, now: now)
        }
        XCTAssertEqual(at(2), "read just now")
        XCTAssertEqual(at(12), "read 12s ago")
        XCTAssertEqual(at(125), "read 2 min ago")
        XCTAssertEqual(at(7300), "read 2 h ago")
        // A clock that stepped backwards never says a negative age.
        XCTAssertEqual(at(-30), "read just now")
    }
}
