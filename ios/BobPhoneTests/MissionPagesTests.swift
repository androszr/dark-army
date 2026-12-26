import XCTest
@testable import BobPhone

/// Lead Agents' terminals as pages, as the phone runs the rules. Each page's
/// draft is `ChatDraftsTests`'. The same table runs on the host under `swiftc`
/// (`host/tests/test_phone_mission_pages.py`).
@MainActor
final class MissionPagesTests: XCTestCase {
    private let three = ["a", "b"]

    func testIds() {
        XCTAssertEqual(MissionPages.ids(extra: []), [""])
        XCTAssertEqual(MissionPages.ids(extra: ["a", "b"]), ["", "a", "b"])
        XCTAssertEqual(MissionPages.ids(extra: ["b", "a"]), ["", "b", "a"])
    }

    func testDots() {
        XCTAssertFalse(MissionPages.showsDots(extra: []))
        XCTAssertTrue(MissionPages.showsDots(extra: ["a"]))
    }

    func testPosition() {
        XCTAssertEqual(MissionPages.position(of: "", extra: three),
                       MissionPages.Position(index: 1, count: 3))
        XCTAssertEqual(MissionPages.position(of: "b", extra: three),
                       MissionPages.Position(index: 3, count: 3))
        XCTAssertNil(MissionPages.position(of: "zz", extra: three))
    }

    func testSpoken() {
        XCTAssertEqual(MissionPages.spoken(label: "main",
                                           position: MissionPages.position(of: "", extra: three)),
                       "Lead Agents terminal main, 1 of 3")
        XCTAssertEqual(MissionPages.spoken(label: "#2",
                                           position: MissionPages.position(of: "a", extra: three)),
                       "Lead Agents terminal #2, 2 of 3")
        XCTAssertEqual(MissionPages.spoken(label: "main",
                                           position: MissionPages.position(of: "", extra: [])),
                       "Lead Agents terminal main")
        XCTAssertEqual(MissionPages.spoken(label: "main", position: nil),
                       "Lead Agents terminal main")
    }

    func testNeighbour() {
        XCTAssertEqual(MissionPages.neighbour(of: "", extra: three, forward: true), "a")
        XCTAssertEqual(MissionPages.neighbour(of: "a", extra: three, forward: true), "b")
        XCTAssertEqual(MissionPages.neighbour(of: "b", extra: three, forward: false), "a")
        XCTAssertNil(MissionPages.neighbour(of: "", extra: three, forward: false))
        XCTAssertNil(MissionPages.neighbour(of: "b", extra: three, forward: true))
        XCTAssertNil(MissionPages.neighbour(of: "", extra: [], forward: true))
        XCTAssertNil(MissionPages.neighbour(of: "zz", extra: three, forward: true))
        XCTAssertNil(MissionPages.neighbour(of: "zz", extra: three, forward: false))
    }

    func testArrive() {
        let promoted = ChatDrafts.arrive(kept: "", pending: "c", extra: ["a", "c"])
        XCTAssertEqual(promoted.shown, "c")
        XCTAssertEqual(promoted.pending, "")
        let waiting = ChatDrafts.arrive(kept: "a", pending: "c", extra: ["a"])
        XCTAssertEqual(waiting.shown, "a")
        XCTAssertEqual(waiting.pending, "c")
        let none = ChatDrafts.arrive(kept: "a", pending: "", extra: ["a"])
        XCTAssertEqual(none.shown, "a")
        XCTAssertEqual(none.pending, "")
        // The vanish rule is the caller's: kept is what shows.
        let vanished = ChatDrafts.arrive(kept: "", pending: "", extra: [])
        XCTAssertEqual(vanished.shown, "")
        XCTAssertEqual(vanished.pending, "")
    }

    // MARK: - Comm's + asking Claude or Local (docs/local-model.md)

    private let offer = MissionLocalOffer(
        offered: true, model: "qwen3.8:27b", label: "Local \u{00B7} qwen3.8:27b",
        suggested: "qwen3.8:27b", caveat: "weaker")

    private func decode<T: Decodable>(_ type: T.Type, _ json: String) throws -> T {
        try JSONDecoder().decode(type, from: Data(json.utf8))
    }

    func testAsksOnlyWhenTheMacOffersAModel() {
        XCTAssertFalse(MissionLocalChoice.asks(MissionLocalOffer()))
        XCTAssertFalse(MissionLocalChoice.asks(MissionLocalOffer(offered: true)))
        XCTAssertTrue(MissionLocalChoice.asks(offer))
    }

    func testFields() {
        XCTAssertEqual(MissionLocalChoice.fields(local: false, offer: offer), [:])
        XCTAssertEqual(MissionLocalChoice.fields(local: true, offer: offer),
                       ["model": "qwen3.8:27b"])
    }

    func testIsLocalAndTolerantDecode() throws {
        let section = try decode(MissionSection.self, """
            {"available": true, "tabs": [
              {"id": "a", "local_model": "qwen3.8:27b"}, {"id": "b"}]}
            """)
        XCTAssertFalse(MissionLocalChoice.isLocal("", mission: section))
        XCTAssertTrue(MissionLocalChoice.isLocal("a", mission: section))
        XCTAssertFalse(MissionLocalChoice.isLocal("b", mission: section))
        XCTAssertEqual(section.localOffer, MissionLocalOffer())
        XCTAssertEqual(LocalMark.local, "LOCAL")
    }
}
