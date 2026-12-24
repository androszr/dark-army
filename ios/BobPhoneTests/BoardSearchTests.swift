import XCTest
@testable import BobPhone

/// The Board tab's grep rule: title, summary, project.
final class BoardSearchTests: XCTestCase {
    func testTitleSummaryAndProjectEachMatch() {
        XCTAssertTrue(BoardSearch.matches(query: "refine", title: "Refine the board",
                                          summary: "", project: ""))
        XCTAssertTrue(BoardSearch.matches(query: "one-line", title: "",
                                          summary: "a one-line summary", project: ""))
        XCTAssertTrue(BoardSearch.matches(query: "dark-army", title: "",
                                          summary: "", project: "dark-army"))
        XCTAssertFalse(BoardSearch.matches(query: "refine", title: "other",
                                           summary: "elsewhere", project: "desk"))
    }

    func testMatchingIgnoresCaseAndDiacritics() {
        XCTAssertTrue(BoardSearch.matches(query: "zOsIa", title: "Zosia's card",
                                          summary: "", project: ""))
        XCTAssertTrue(BoardSearch.matches(query: "cafe", title: "café",
                                          summary: "", project: ""))
    }

    func testWhitespaceAroundTheQueryIsTrimmed() {
        XCTAssertTrue(BoardSearch.matches(query: "  vex ", title: "Vex",
                                          summary: "", project: ""))
        XCTAssertEqual(BoardSearch.needle("  vex "), "vex")
    }

    func testAnEmptyOrBlankQueryMatchesEverythingAndIsNotASearch() {
        XCTAssertTrue(BoardSearch.matches(query: "", title: "anything",
                                          summary: "x", project: "y"))
        XCTAssertTrue(BoardSearch.matches(query: "   ", title: "anything",
                                          summary: "x", project: "y"))
        XCTAssertFalse(BoardSearch.isSearching(""))
        XCTAssertFalse(BoardSearch.isSearching("   "))
        XCTAssertTrue(BoardSearch.isSearching("vex"))
    }

    func testNoFieldCarryingTheWordsIsNoMatch() {
        XCTAssertFalse(BoardSearch.matches(query: "zzqx", title: "title",
                                           summary: "summary", project: "project"))
    }

    func testTheNoMatchLineQuotesTheTrimmedQuery() {
        XCTAssertEqual(BoardSearch.noMatchLine(query: "  zzqx  "),
                       "“zzqx” is not in a title, a summary or a project.")
    }

    func testThePlaceholderNamesTheThreeFields() {
        XCTAssertEqual(BoardSearch.placeholder, "grep title, summary, project…")
        XCTAssertTrue(BoardSearch.placeholder.contains("title"))
        XCTAssertTrue(BoardSearch.placeholder.contains("summary"))
        XCTAssertTrue(BoardSearch.placeholder.contains("project"))
    }
}

/// The Board tab scrolls without stalling: the state answer is read off the
/// main actor in one parse. See `StateFrame` (Models.swift).
final class BoardScrollTests: XCTestCase {
    private func card(_ id: String, column: String = "backlog",
                      extra: String = "") -> String {
        """
        {"id":"\(id)","title":"Card \(id)","summary":"what \(id) is for",
         "project":"dark-army","column":"\(column)","revision":3,
         "prompt":"\(String(repeating: "p", count: 300))"\(extra)}
        """
    }

    private func state(cards: [String], agents: String = "[]",
                       extra: String = "") -> Data {
        Data("""
        {"generated_at": 100, "state_digest": "d1",
         "agents": {"running": \(agents)},
         "board": {"available": true, "cards": [\(cards.joined(separator: ","))]},
         "usage": {"limits": {"bars": []}}\(extra)}
        """.utf8)
    }

    // MARK: StateFrame reads what applyState and takeUsage read

    func testAWholeAnswerDecodesThePictureTheAnswerAndTheUsageInOneFrame() throws {
        let body = state(cards: (0..<5).map { card("c\($0)") })
        let frame = StateFrame.decode(body)
        let direct = try JSONDecoder().decode(Snapshot.self, from: body)
        XCTAssertFalse(frame.answer.unchanged)
        XCTAssertEqual(frame.answer.stateDigest, "d1")
        let picture = try XCTUnwrap(frame.snapshot)
        XCTAssertEqual(picture.board.cards, direct.board.cards)
        XCTAssertEqual(picture.board.cards.count, 5)
        XCTAssertEqual(picture.generatedAt, 100)
        XCTAssertNotNil(frame.usage?.usage)
    }

    func testAnUnchangedAnswerNeverBecomesAPicture() {
        // `Snapshot` decodes anything: read as one, this body is a blank
        // board. The frame keeps `applyState`'s order and skips it.
        let frame = StateFrame.decode(Data(#"{"unchanged": true, "state_digest": "d1"}"#.utf8))
        XCTAssertTrue(frame.answer.unchanged)
        XCTAssertEqual(frame.answer.stateDigest, "d1")
        XCTAssertNil(frame.snapshot)
        XCTAssertNil(frame.usage?.usage)
    }

    func testAnUnreadableBodyIsNoPictureAndNoAnswer() {
        let frame = StateFrame.decode(Data("not json".utf8))
        XCTAssertNil(frame.snapshot)
        XCTAssertFalse(frame.answer.unchanged)
        XCTAssertNil(frame.usage)
    }

    func testTheSectionDeltaMarkersSurviveTheOneParse() {
        let frame = StateFrame.decode(Data("""
        {"generated_at": 5, "state_digest": "d2",
         "sections_unchanged": ["board"], "section_digests": {"board": "b1"}}
        """.utf8))
        XCTAssertEqual(frame.answer.sectionsUnchanged, ["board"])
        XCTAssertEqual(frame.answer.sectionDigests, ["board": "b1"])
        XCTAssertNotNil(frame.snapshot)
    }

    func testTheFrameIsReadOffTheMainThread() async {
        let body = state(cards: [card("a")])
        let onMain = await Task.detached { () -> Bool in
            _ = StateFrame.decode(body)
            return Thread.isMainThread
        }.value
        XCTAssertFalse(onMain)
        let frame = await StateFrame.offMain(body)
        XCTAssertEqual(frame.snapshot?.board.cards.map(\.id), ["a"])
    }

    // MARK: the one-pass partition (`BoardVisibleCards`)

    private func partition(project: String) -> BoardVisibleCards<String> {
        let cards = ["prep": ["alpha dark", "beta desk"], "backlog": ["gamma dark"],
                     "in_progress": [], "done": []]
        return BoardVisibleCards(
            columns: ["prep", "backlog", "in_progress", "done"],
            cards: { cards[$0] ?? [] },
            keepProject: { project.isEmpty || $0.hasSuffix(project) })
    }

    func testTheProjectRuleLeavesWhatItKeeps() {
        let table = ["prep": ["alpha dark", "beta desk"], "backlog": ["gamma dark"]]
        let p = BoardVisibleCards<String>(
            columns: ["prep", "backlog", "done"],
            cards: { table[$0] ?? [] },
            keepProject: { $0.hasSuffix("dark") })
        XCTAssertEqual(p.visible(in: "prep"), ["alpha dark"])
        XCTAssertEqual(p.visible(in: "backlog"), ["gamma dark"])
    }

    func testAColumnWithNothingIsEmptyAndNotMissing() {
        let p = partition(project: "")
        XCTAssertEqual(p.visible(in: "done"), [])
        XCTAssertEqual(p.visible(in: "nowhere"), [])
        XCTAssertEqual(p.visible(in: "prep").count, 2)
    }

    func testAnyVisibleIsTrueOnlyWhenAColumnDrawsACard() {
        XCTAssertTrue(partition(project: "").anyVisible)
        XCTAssertFalse(partition(project: "nobody").anyVisible)
    }
}
