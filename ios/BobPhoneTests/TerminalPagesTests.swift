import XCTest
@testable import BobPhone

/// The full-screen raw terminal as pages, as the phone runs the rules. The
/// same table runs on the host under `swiftc`
/// (`host/tests/test_phone_terminal_pages.py`).
final class TerminalPagesTests: XCTestCase {
    private let three = ["a", "b", "c"]

    func testPosition() {
        XCTAssertEqual(TerminalPages.position(of: "b", in: three),
                       TerminalPages.Position(index: 2, count: 3))
        XCTAssertNil(TerminalPages.position(of: "zz", in: three))
    }

    func testDots() {
        XCTAssertFalse(TerminalPages.showsDots(count: 0))
        XCTAssertFalse(TerminalPages.showsDots(count: 1))
        XCTAssertTrue(TerminalPages.showsDots(count: 2))
        XCTAssertTrue(TerminalPages.showsDots(count: 5))
        XCTAssertFalse(TerminalPages.showsDots(count: 6))
    }

    func testCount() {
        XCTAssertFalse(TerminalPages.showsCount(count: 5))
        XCTAssertTrue(TerminalPages.showsCount(count: 6))
    }

    func testMark() {
        let eight = (1...8).map(String.init)
        XCTAssertEqual(TerminalPages.mark(TerminalPages.position(of: "3", in: eight), count: 8), "3 of 8")
        XCTAssertEqual(TerminalPages.mark(nil, count: 8), "8 open")
    }

    func testSpoken() {
        XCTAssertEqual(TerminalPages.spoken(title: "fix login",
                                            position: TerminalPages.position(of: "b", in: three)),
                       "terminal fix login, 2 of 3")
        XCTAssertEqual(TerminalPages.spoken(title: "fix login",
                                            position: TerminalPages.position(of: "a", in: ["a"])),
                       "terminal fix login")
        XCTAssertEqual(TerminalPages.spoken(title: "fix login", position: nil),
                       "terminal fix login")
    }

    func testNeighbour() {
        XCTAssertEqual(TerminalPages.neighbour(of: "a", in: three, forward: true), "b")
        XCTAssertNil(TerminalPages.neighbour(of: "a", in: three, forward: false))
        XCTAssertNil(TerminalPages.neighbour(of: "c", in: three, forward: true))
        XCTAssertEqual(TerminalPages.neighbour(of: "zz", in: three, forward: true), "a")
        XCTAssertNil(TerminalPages.neighbour(of: "zz", in: three, forward: false))
        XCTAssertNil(TerminalPages.neighbour(of: "a", in: [], forward: true))
        XCTAssertNil(TerminalPages.neighbour(of: "a", in: [], forward: false))
    }

    func testCover() {
        XCTAssertNil(TerminalPages.rungAfterCover(seed: "a", shown: "a"))
        XCTAssertEqual(TerminalPages.rungAfterCover(seed: "a", shown: "b"), "b")
    }
}
