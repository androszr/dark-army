import XCTest
@testable import BobPanel

/// The Scouting page's presses, with an injected send and no client.
@MainActor
final class ScoutingPageTests: XCTestCase {
    /// One page, its open ideas `f/0`, `f/1`, ...
    static func list(_ open: [Int], planned: Int = 0, titles: [Int: String] = [:]) throws
        -> ScoutingList {
        try LibraryFixtures.decode([
            "available": true,
            "sources": open.isEmpty ? [] : [[
                "id": "2026-12-20-scouting-maps", "title": "How trail apps keep maps offline",
                "url": "https://example.net/maps", "host": "example.net",
                "fetched": "2026-12-20", "open": open.count, "planned": planned,
                "ideas": open.map { index in
                    ["key": "f/\(index)", "id": "\(index)", "rank": index + 1,
                     "priority": index == 0 ? "high" : "medium", "kind": "feature",
                     "effort": "S", "title": titles[index] ?? "Idea number \(index)",
                     "summary": "What the person sees.", "state": "open",
                     "touches": ["magpie"], "insights": ["One step"]] as [String: Any]
                }] as [String: Any]]])
    }

    private var undone: [UndoAction] = []

    private func state(_ open: [Int]) throws -> ScoutingPageState {
        let page = ScoutingPageState(presses: LookPresses(seconds: 60) { self.undone.append($0) })
        page.take(try Self.list(open))
        return page
    }

    private func reply(_ ok: Bool, detail: String = "") throws -> ScoutingReply {
        try LibraryFixtures.decode(["ok": ok, "detail": detail, "refine_ok": ok])
    }

    private func settle() async { await LibraryFixtures.drain() }

    func testAPasteFillsTheFieldOnlyWithAWebAddressAndNoCaretElsewhere() throws {
        let page = try state([0])
        XCTAssertTrue(page.paste(" https://example.com/a \n", caretElsewhere: false))
        XCTAssertEqual(page.link, "https://example.com/a")
        for (text, caret) in [("https://example.org", true), ("just words", false),
                              ("file:///etc/hosts", false), ("https://a.com and more", false)] {
            XCTAssertFalse(page.paste(text, caretElsewhere: caret), text)
        }
        XCTAssertEqual(page.link, "https://example.com/a")
    }

    func testUndoSendsNothingAndAnotherChoiceIsAnotherPress() throws {
        let page = try state([0, 1, 2])
        var sent = 0
        let answer = try reply(true)
        page.plan(["f/0", "f/1"]) { _ in sent += 1; return answer }
        XCTAssertTrue(page.holdsPlan)
        page.presses.undo()
        XCTAssertEqual(sent, 0)
        XCTAssertEqual(undone, [.planIdeas])
        XCTAssertNotEqual(ScoutingPageState.planID(["f/0", "f/1"]),
                          ScoutingPageState.planID(["f/0", "f/2"]))
        XCTAssertEqual(ScoutingPageState.planID(["f/1", "f/0"]),
                       ScoutingPageState.planID(["f/0", "f/1"]))
    }

    func testOnlyIdeasStillOpenAreSentAndTheListCountsThem() async throws {
        let page = try state([0, 1, 2])
        page.selection = ["f/0", "f/1", "f/2"]
        var sent: [String] = []
        let answer = try reply(true)
        page.plan(page.order) { keys in sent.append(keys); return answer }
        page.take(try Self.list([1, 2]))
        page.presses.flush()
        await settle()
        XCTAssertEqual(sent, ["f/1,f/2"])
        XCTAssertEqual(page.outcome, .sending(2), "not true yet")
        page.take(try Self.list([2]))
        XCTAssertEqual(page.outcome, .sending(2))
        page.take(try Self.list([]))
        XCTAssertEqual(page.outcome, .onBoard(2, note: ""))
        XCTAssertTrue(page.selection.isEmpty)
    }

    func testIdeasThatVanishedSendNothingAndSaySo() async throws {
        let page = try state([0])
        var sent = 0
        let answer = try reply(true)
        page.plan(["f/0"]) { _ in sent += 1; return answer }
        page.take(try Self.list([]))
        page.presses.flush()
        await settle()
        XCTAssertEqual(sent, 0)
        XCTAssertEqual(page.outcome, .refused(ScoutingWords.gone))
    }

    func testSixReadsWithoutAPlanSayNotConfirmed() async throws {
        let page = try state([0])
        let answer = try reply(true)
        page.plan(["f/0"]) { _ in answer }
        page.presses.flush()
        await settle()
        for _ in 0..<5 { page.take(try Self.list([0])) }
        XCTAssertEqual(page.outcome, .sending(1))
        page.take(nil)
        XCTAssertEqual(page.outcome, .notConfirmed)
        page.readAgain()
        page.take(try Self.list([]))
        XCTAssertEqual(page.outcome, .onBoard(1, note: ""))
    }

    func testARefusalKeepsTheTicks() async throws {
        let page = try state([0, 1])
        page.selection = ["f/0"]
        let answer = try reply(false, detail: "That idea is planned already.")
        page.plan(["f/0"]) { _ in answer }
        page.presses.flush()
        await settle()
        XCTAssertEqual(page.outcome, .refused("That idea is planned already."))
        XCTAssertEqual(page.selection, ["f/0"])
    }

    func testEightTicksCreateAndNineDoNot() throws {
        let page = try state(Array(0..<9))
        let actions = ScoutingActions(page: page, client: DaemonClient())
        XCTAssertNil(actions.createVerb)
        page.selection = Set(page.order.prefix(8))
        XCTAssertEqual(actions.createVerb?.title, "Create 8 plans")
        page.selection = Set(page.order)
        XCTAssertNil(actions.createVerb)
    }

    func testDeleteAsksOnceBeforeItSends() async throws {
        let page = try state([0, 1])
        page.selection = ["f/0", "f/1"]
        var sent: [String] = []
        let answer = try reply(true)
        page.askDelete(page.order, id: "x") { keys in sent.append(keys); return answer }
        XCTAssertEqual(page.ask?.title, "Delete 2 ideas?")
        XCTAssertEqual(page.ask?.keep, "Keep them")
        await settle()
        XCTAssertEqual(sent, [])
        page.ask?.perform()
        await settle()
        XCTAssertEqual(sent, ["f/0,f/1"])
        XCTAssertTrue(page.selection.isEmpty)
    }

    func testASearchNarrowsAndNeverUnticksAndEscapeClearsTheTicks() throws {
        let page = ScoutingPageState(presses: LookPresses(seconds: 60) { _ in })
        page.take(try Self.list([0, 1], titles: [0: "Retry with growing waits"]))
        page.selection = ["f/1"]
        page.search.text = "growing"
        let shown = ScoutingWords.narrowed(page.list.sources, query: page.search.text)
        XCTAssertEqual(shown.flatMap(\.ideas).map(\.key), ["f/0"])
        XCTAssertEqual(page.selection, ["f/1"])
        XCTAssertTrue(page.escape())
        XCTAssertFalse(page.escape(), "then Back")
    }

    func testAFailedReadKeepsTheIdeasAndItsReason() throws {
        let page = try state([0])
        var bad = ScoutingList()
        bad.detail = "The list could not be read."
        page.take(bad)
        XCTAssertEqual(page.fetched.value?.openKeys, ["f/0"])
        XCTAssertEqual(page.fetched.reason, "The list could not be read.")
        XCTAssertTrue(page.freshness.failed)
    }
}
