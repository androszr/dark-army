import XCTest
@testable import BobPhone

/// Mission Control's terminals as pages on the Comm tab, as the phone runs
/// the rules. The same table runs on the host under `swiftc`
/// (`host/tests/test_phone_mission_pages.py`).
final class MissionPagesTests: XCTestCase {
    private typealias P = MissionPages.Parked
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
                       "Mission Control terminal main, 1 of 3")
        XCTAssertEqual(MissionPages.spoken(label: "#2",
                                           position: MissionPages.position(of: "a", extra: three)),
                       "Mission Control terminal #2, 2 of 3")
        XCTAssertEqual(MissionPages.spoken(label: "main",
                                           position: MissionPages.position(of: "", extra: [])),
                       "Mission Control terminal main")
        XCTAssertEqual(MissionPages.spoken(label: "main", position: nil),
                       "Mission Control terminal main")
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
        let promoted = MissionPages.arrive(kept: "", pending: "c", extra: ["a", "c"])
        XCTAssertEqual(promoted.shown, "c")
        XCTAssertEqual(promoted.pending, "")
        let waiting = MissionPages.arrive(kept: "a", pending: "c", extra: ["a"])
        XCTAssertEqual(waiting.shown, "a")
        XCTAssertEqual(waiting.pending, "c")
        let none = MissionPages.arrive(kept: "a", pending: "", extra: ["a"])
        XCTAssertEqual(none.shown, "a")
        XCTAssertEqual(none.pending, "")
        // The vanish rule is the caller's: kept is what shows.
        let vanished = MissionPages.arrive(kept: "", pending: "", extra: [])
        XCTAssertEqual(vanished.shown, "")
        XCTAssertEqual(vanished.pending, "")
    }

    func testSwapParksAndRestores() {
        let parked = MissionPages.swap(
            current: P(draft: "hello", staged: ["s1/p.jpg"], stagingId: "s1"),
            parked: [:], leaving: "", arriving: "a", fresh: "f1")
        XCTAssertEqual(parked.parked[""], P(draft: "hello", staged: ["s1/p.jpg"], stagingId: "s1"))
        XCTAssertEqual(parked.current, P(draft: "", staged: [], stagingId: "f1"))

        let kept = P(draft: "for b", staged: [], stagingId: "sb")
        let restored = MissionPages.swap(
            current: P(draft: "", staged: [], stagingId: "s0"),
            parked: ["b": kept], leaving: "", arriving: "b", fresh: "f1")
        XCTAssertEqual(restored.current, kept)
        XCTAssertNil(restored.parked["b"])
    }

    func testSwapHelloNeverCrosses() {
        let away = MissionPages.swap(
            current: P(draft: "hello", staged: [], stagingId: "s0"),
            parked: [:], leaving: "", arriving: "a", fresh: "f1")
        XCTAssertEqual(away.current.draft, "")
        let back = MissionPages.swap(current: away.current, parked: away.parked,
                                     leaving: "a", arriving: "", fresh: "f2")
        XCTAssertEqual(back.current.draft, "hello")
        XCTAssertEqual(back.current.stagingId, "s0")
        XCTAssertNil(back.parked["a"])
    }

    func testSwapEmptyParksNothing() {
        XCTAssertFalse(P(draft: "", staged: [], stagingId: "s0").holdsAnything)
        XCTAssertTrue(P(draft: "", staged: ["s0/p.jpg"], stagingId: "s0").holdsAnything)
        let r = MissionPages.swap(
            current: P(draft: "", staged: [], stagingId: "s0"),
            parked: ["": P(draft: "old", staged: [], stagingId: "s9")],
            leaving: "", arriving: "a", fresh: "f1")
        XCTAssertTrue(r.parked.isEmpty)
        let cur = P(draft: "keep", staged: [], stagingId: "s0")
        let same = MissionPages.swap(current: cur, parked: [:], leaving: "a",
                                     arriving: "a", fresh: "f1")
        XCTAssertEqual(same.current, cur)
        XCTAssertTrue(same.parked.isEmpty)
    }

    func testSwapSamePageChangesNothing() {
        let cur = P(draft: "keep", staged: [], stagingId: "s0")
        let r = MissionPages.swap(current: cur, parked: [:], leaving: "a",
                                  arriving: "a", fresh: "f1")
        XCTAssertEqual(r.current, cur)
        XCTAssertTrue(r.parked.isEmpty)
    }

    func testSwapUploadingEmptyPageGetsItsFolderBack() {
        let away = MissionPages.swap(
            current: P(draft: "", staged: [], stagingId: "s0"),
            parked: [:], leaving: "", arriving: "a", fresh: "f1", uploading: true)
        XCTAssertEqual(away.parked[""], P(draft: "", staged: [], stagingId: "s0"))
        XCTAssertEqual(away.current.stagingId, "f1")
        let back = MissionPages.swap(current: away.current, parked: away.parked,
                                     leaving: "a", arriving: "", fresh: "f2")
        XCTAssertEqual(back.current.stagingId, "s0")
        let idle = MissionPages.swap(
            current: P(draft: "", staged: [], stagingId: "s0"),
            parked: [:], leaving: "", arriving: "a", fresh: "f1", uploading: false)
        XCTAssertTrue(idle.parked.isEmpty)
    }

    func testPrune() {
        let parked = ["": P(draft: "m", staged: [], stagingId: "s0"),
                      "a": P(draft: "x", staged: [], stagingId: "s1"),
                      "b": P(draft: "y", staged: [], stagingId: "s2")]
        XCTAssertEqual(Set(MissionPages.prune(parked, extra: ["b"]).keys), ["", "b"])
        XCTAssertEqual(Set(MissionPages.prune(parked, extra: []).keys), [""])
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
