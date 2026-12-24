import XCTest
@testable import BobPanel

final class WindowLinkTests: XCTestCase {
    private let then = Date(timeIntervalSince1970: 1_000_000)

    private func link(_ connected: Bool, heard: Date?, asked: Date?, after: TimeInterval) -> WindowLink {
        WindowLinkRule.link(connected: connected, heardAt: heard, askedAt: asked,
                            now: then.addingTimeInterval(after))
    }

    func testNothingHeardIsStillConnecting() {
        XCTAssertEqual(link(false, heard: nil, asked: nil, after: 60), .connecting)
    }

    func testAPictureIsOldOnlyAfterTwelveSecondsAndTwoSinceAsking() {
        XCTAssertEqual(link(false, heard: then, asked: nil, after: 11), .live)
        XCTAssertEqual(link(false, heard: then, asked: nil, after: 12), .silent(since: then))
        // Opened on an hour-old picture: two seconds of grace.
        let asked = then.addingTimeInterval(3_600)
        XCTAssertEqual(link(false, heard: then, asked: asked, after: 3_601), .live)
        XCTAssertEqual(link(false, heard: then, asked: asked, after: 3_602), .silent(since: then))
        XCTAssertEqual(link(true, heard: then, asked: nil, after: 600), .live)
    }

    func testTheLabelSaysAsOfWhenInsteadOfACount() {
        let kind = WindowToolbar.pill(link: .silent(since: then), needs: 3)
        guard case .notAnswering(let words) = kind else { return XCTFail("\(kind)") }
        XCTAssertTrue(words.hasPrefix("As of "))
    }
}
