import XCTest
@testable import BobPanel

/// `BoardPick`: the chosen card, the picked ones and where the arrows go.
final class BoardPickTests: XCTestCase {
    private let columns = [
        BoardPick.Column(id: "in_progress", cards: ["a", "b", "c"]),
        BoardPick.Column(id: "queue", cards: []),
        BoardPick.Column(id: "backlog", cards: ["d", "e"]),
    ]

    private func moved(_ from: String?, _ way: BoardPick.Way, _ shape: BoardPick.Shape = .columns,
                       waiting: Set<String> = [], frames: [String: CGRect] = [:]) -> String? {
        var pick = BoardPick()
        pick.choose(from)
        return pick.moved(way, in: columns, shape: shape, waiting: waiting, frames: frames)
    }

    func testTheFirstArrowTakesTheWaitingCardElseTheFirst() {
        XCTAssertEqual(moved(nil, .down, waiting: ["c"]), "c")
        XCTAssertEqual(moved(nil, .left), "a")
        XCTAssertEqual(moved("gone", .up), "a")
    }

    func testArrowsWalkColumnsPastAnEmptyOneAndStopAtTheEdges() {
        XCTAssertEqual(moved("a", .down), "b")
        XCTAssertNil(moved("a", .up))
        XCTAssertNil(moved("a", .left))
        XCTAssertEqual(moved("c", .right), "e", "the last card where the row is shorter")
        let frames = ["b": CGRect(x: 0, y: 100, width: 10, height: 20),
                      "d": CGRect(x: 20, y: 0, width: 10, height: 20),
                      "e": CGRect(x: 20, y: 90, width: 10, height: 40)]
        XCTAssertEqual(moved("b", .right, frames: frames), "e", "the nearest height")
    }

    func testOneStageIsTwoCardsWideAndLinesAreOneList() {
        let frames = ["a": CGRect(x: 0, y: 0, width: 10, height: 20),
                      "b": CGRect(x: 20, y: 0, width: 10, height: 30),
                      "c": CGRect(x: 0, y: 40, width: 10, height: 20)]
        XCTAssertEqual(moved("a", .right, .stage, frames: frames), "b")
        XCTAssertEqual(moved("b", .down, .stage, frames: frames), "c")
        XCTAssertNil(moved("c", .right, .stage, frames: frames))
        XCTAssertEqual(moved("c", .down, .lines), "d")
        XCTAssertEqual(moved("e", .left, .lines), "a")
    }

    func testARunTakesWhatStandsBetweenAndACardThatLeftGoes() {
        var pick = BoardPick()
        pick.toggle("a")
        pick.run(to: "c", in: ["a", "b", "c"])
        XCTAssertEqual(pick.ticked, ["a", "b", "c"])
        XCTAssertEqual(pick.hidden(visible: ["a"]), 2)
        XCTAssertEqual(pick.acting(visible: ["a", "b"], fits: { $0 != "a" }), ["b"])
        pick.choose("b")
        pick.keep(["a", "c"])
        XCTAssertNil(pick.chosen, "no neighbour takes its place")
        XCTAssertEqual(pick.ticked, ["a", "c"])
        pick.clearTicks()
        XCTAssertFalse(pick.several)
    }
}
