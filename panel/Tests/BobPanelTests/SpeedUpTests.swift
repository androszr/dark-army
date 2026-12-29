import XCTest
@testable import BobPanel

/// The speed-up strip on the top bar (`docs/speed-up.md`): the board decodes
/// the daemon's list tolerantly and the pill's shown/absent rule is one pure
/// function. The daemon composes the line; nothing here derives it.
final class SpeedUpTests: XCTestCase {
    private func board(_ json: String) throws -> Board {
        try JSONDecoder().decode(Board.self, from: Data(json.utf8))
    }

    func testAnAbsentKeyDecodesToNoSpeedUpAndNoStop() throws {
        let board = try board(#"{"available":true}"#)
        XCTAssertEqual(board.speedUp, [])
        XCTAssertFalse(board.speedUpStopWritable)
    }

    func testAPartialEntryDecodesWithDefaults() throws {
        let board = try board(#"""
        {"available":true,"speed_up_stop_writable":true,
         "speed_up":[{"root":"/p","line":"Sped up · 2 of 4 running · 1h00 left · budget Half"}]}
        """#)
        XCTAssertEqual(board.speedUp.count, 1)
        XCTAssertEqual(board.speedUp[0].root, "/p")
        XCTAssertEqual(board.speedUp[0].project, "")
        XCTAssertEqual(board.speedUp[0].running, 0)
        XCTAssertEqual(board.speedUp[0].limit, 0)
        XCTAssertEqual(board.speedUp[0].planning, 0)
        XCTAssertEqual(board.speedUp[0].endsAt, 0)
        XCTAssertEqual(board.speedUp[0].line,
                       "Sped up · 2 of 4 running · 1h00 left · budget Half")
        XCTAssertTrue(board.speedUpStopWritable)
    }

    func testAFullEntryKeepsEveryField() throws {
        let board = try board(#"""
        {"speed_up":[{"project":"alpha","root":"/p","running":4,"limit":6,
         "planning":1,"ends_at":1234.5,"budget":"half","line":"x"}]}
        """#)
        let sped = try XCTUnwrap(board.speedUp.first)
        XCTAssertEqual(sped.project, "alpha")
        XCTAssertEqual(sped.running, 4)
        XCTAssertEqual(sped.limit, 6)
        XCTAssertEqual(sped.planning, 1)
        XCTAssertEqual(sped.endsAt, 1234.5, accuracy: 0.001)
        XCTAssertEqual(sped.budget, "half")
    }

    func testThePillIsAbsentWithAnEmptyList() {
        XCTAssertNil(SpeedUpPillRules.shown([]))
        let sped = SpeedUp(project: "alpha", root: "/p", line: "Sped up")
        XCTAssertEqual(SpeedUpPillRules.shown([sped]), sped)
        // Stop stands in the window's line only where the daemon takes it.
        var facts = WindowBannerRules.Facts()
        facts.speedUpLine = sped.line
        facts.speedUpRoot = sped.root
        XCTAssertEqual(WindowBannerRules.all(facts).map(\.buttons), [[]], "no Stop to press")
        facts.speedUpStopWritable = true
        XCTAssertEqual(WindowBannerRules.all(facts).first?.buttons.map(\.action),
                       [.stopSpeedUp(root: "/p")])
    }
}
