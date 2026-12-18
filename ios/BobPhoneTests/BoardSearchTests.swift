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

    // MARK: the line's NEEDS YOU and ATTENTION marks (`PhoneCardLine.marks`)

    private func lineCard(_ fields: [String: Any]) -> BoardCard {
        var json: [String: Any] = ["id": "c1", "column_name": "backlog"]
        for (key, value) in fields { json[key] = value }
        let data = try! JSONSerialization.data(withJSONObject: json)
        return try! JSONDecoder().decode(BoardCard.self, from: data)
    }


    func testNeedsYouLeadsTheInProgressMarks() {
        let working = lineCard(["link_state": "live", "column_name": "in_progress"])
        XCTAssertEqual(PhoneCardLine.marks(working, bucket: "waiting"), ["NEEDS YOU"])
        let check = lineCard(["link_state": "live", "column_name": "in_progress",
                              "manual_check_due": true])
        XCTAssertEqual(PhoneCardLine.marks(check, bucket: "waiting"),
                       ["MANUAL CHECK", "NEEDS YOU"])
        let done = lineCard(["column_name": "done", "link_state": "live",
                             "closed_by": "s1"])
        // The view hands a Done card an empty bucket (`sessionBucket`).
        XCTAssertEqual(PhoneCardLine.marks(done, bucket: ""), ["REVIEW"])
        // The change-risk word sits right after REVIEW, a label only.
        let risky = lineCard(["column_name": "done", "link_state": "live",
                              "closed_by": "s1", "change_risk": "sensitive"])
        XCTAssertEqual(PhoneCardLine.marks(risky, bucket: ""),
                       ["REVIEW", "SENSITIVE"])
        let unknown = lineCard(["column_name": "done", "link_state": "live",
                                "closed_by": "s1", "change_risk": "fourth"])
        XCTAssertEqual(PhoneCardLine.marks(unknown, bucket: ""), ["REVIEW"])
    }

    func testARunningGoalAndItsMergingCardReadAutopilot() {
        let goal = lineCard(["column_name": "in_progress", "link_state": "live",
                             "kind": "goal", "goal_on": true])
        XCTAssertEqual(PhoneCardLine.marks(goal, bucket: "sleeping"), ["AUTOPILOT"])
        XCTAssertEqual(PhoneCardLine.marks(goal, bucket: "running"), ["WORKING"])
        let merging = lineCard(["column_name": "done", "closed_by": "s1",
                                "goal_merging": true])
        XCTAssertEqual(PhoneCardLine.marks(merging, bucket: ""), ["AUTOPILOT"])
    }

    func testAttentionFollowsTheMacsBit() {
        let card = lineCard(["column_name": "in_progress",
                             "run_health": ["attention": true]])
        XCTAssertEqual(PhoneCardLine.marks(card, attention: true), ["ATTENTION"])
        XCTAssertEqual(PhoneCardLine.marks(card), [])
        XCTAssertEqual(PhoneCardLine.marks(card, bucket: "running", attention: true),
                       ["ATTENTION", "WORKING"])
    }
}

/// The Board tab scrolls without stalling: the state answer is read off the
/// main actor in one parse, and a poll that did not move a card redraws no
/// tile. See `StateFrame` (Models.swift), `BoardView.projectCards(in:)` and
/// `extension PhoneBoardCard: Equatable`.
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

    // MARK: a poll that moved no card redraws no tile

    func testAnAgentsOnlyPollLeavesEveryTileEqual() throws {
        let cards = (0..<180).map { card("c\($0)", column: $0 % 2 == 0 ? "backlog" : "prep") }
        let before = try JSONDecoder().decode(Snapshot.self, from: state(cards: cards))
        // The next poll: a fresh parse of the same board, one agent more.
        let after = try JSONDecoder().decode(Snapshot.self, from: state(
            cards: cards,
            agents: #"[{"session_id": "s1", "project": "dark-army"}]"#))
        XCTAssertEqual(before.board.cards, after.board.cards)
        for (old, new) in zip(before.board.cards, after.board.cards) {
            XCTAssertEqual(PhoneBoardCard(card: old), PhoneBoardCard(card: new))
        }
    }

    func testACarriedBoardIsTheSameBoard() throws {
        let held = try JSONDecoder().decode(Snapshot.self,
                                            from: state(cards: [card("a"), card("b")]))
        var delta = try JSONDecoder().decode(Snapshot.self, from: Data("""
        {"generated_at": 101, "state_digest": "d3", "sections_unchanged": ["board"]}
        """.utf8))
        XCTAssertTrue(delta.carry("board", from: held))
        XCTAssertEqual(delta.board.cards, held.board.cards)
    }

    func testEveryDrawnInputStillRedrawsItsTile() throws {
        let base = try JSONDecoder().decode(BoardCard.self, from: Data(card("a").utf8))
        let tile = PhoneBoardCard(card: base)
        var moved = base
        moved.title = "Renamed"
        XCTAssertNotEqual(tile, PhoneBoardCard(card: moved))
        moved = base
        moved.linkState = "dispatching"
        XCTAssertNotEqual(tile, PhoneBoardCard(card: moved))
        moved = base
        moved.revision += 1
        XCTAssertNotEqual(tile, PhoneBoardCard(card: moved))
        XCTAssertNotEqual(tile, PhoneBoardCard(card: base, notice: "gave up"))
        XCTAssertNotEqual(tile, PhoneBoardCard(card: base, leaving: true))
        XCTAssertNotEqual(tile, PhoneBoardCard(card: base, live: ["verifier"]))
        XCTAssertNotEqual(tile, PhoneBoardCard(card: base, tick: .open))
        XCTAssertNotEqual(tile, PhoneBoardCard(card: base, face: .line))
        XCTAssertNotEqual(PhoneBoardCard(card: base, face: .line),
                          PhoneBoardCard(card: base, face: .opened))
        XCTAssertEqual(tile, PhoneBoardCard(card: base))
    }

    // MARK: one line per card (`PhoneCardLine`)

    private func lineCard(_ fields: [String: Any]) -> BoardCard {
        var json: [String: Any] = ["id": "c1", "column_name": "backlog"]
        for (key, value) in fields { json[key] = value }
        let data = try! JSONSerialization.data(withJSONObject: json)
        return try! JSONDecoder().decode(BoardCard.self, from: data)
    }

    /// A line is a full-size touch target.
    func testALineIsAFullSizeTarget() {
        XCTAssertGreaterThanOrEqual(PhoneCardLine.minHeight, 44)
    }

    /// A line keeps room for its verb only where the card has one: an
    /// icon, or the word once it is armed or its press is out.
    func testALineKeepsRoomForItsVerb() {
        XCTAssertEqual(PhoneCardLine.verbSlot(primary: false, worded: false), 0)
        XCTAssertEqual(PhoneCardLine.verbSlot(primary: false, worded: true), 0)
        XCTAssertEqual(PhoneCardLine.verbSlot(primary: true, worded: false),
                       PhoneCardLine.verbIconWidth)
        XCTAssertEqual(PhoneCardLine.verbSlot(primary: true, worded: true),
                       PhoneCardLine.verbWordWidth)
        XCTAssertEqual(PhoneCardLine.armedLabel("START"), "START?")
        XCTAssertNotEqual(PhoneCardLine.verbIcon(.start), PhoneCardLine.verbIcon(.refine))
    }

    /// The opened card lists every verb the Board can send, then the way
    /// on to the card's screen — which is all In progress and Done offer.
    func testTheOpenedCardOffersEveryBoardVerbThenViewMore() {
        XCTAssertEqual(PhoneCardLine.actions(primary: .refine, canStart: true,
                                             deletes: true, selects: true),
                       [.refine, .start, .delete, .select, .more])
        XCTAssertEqual(PhoneCardLine.actions(primary: .refine, canStart: false,
                                             deletes: true, selects: false),
                       [.refine, .delete, .more])
        XCTAssertEqual(PhoneCardLine.actions(primary: .start, canStart: true,
                                             deletes: true, selects: false),
                       [.start, .delete, .more])
        XCTAssertEqual(PhoneCardLine.actions(primary: nil, canStart: false,
                                             deletes: false, selects: false),
                       [.more])
    }

    /// The opened card offers its assistant tiles while the assistant is
    /// still the person's to choose: no session, not starting, not Done.
    func testTheOpenedCardOffersTheAssistantUntilItRuns() {
        var card = BoardCard()
        card.column = "backlog"
        XCTAssertTrue(PhoneCardLine.retools(card))
        card.linkState = "dispatching"
        XCTAssertFalse(PhoneCardLine.retools(card))
        card.linkState = ""
        card.sessionId = "s1"
        XCTAssertFalse(PhoneCardLine.retools(card))
        card.sessionId = ""
        card.column = "done"
        XCTAssertFalse(PhoneCardLine.retools(card))
    }

    /// The marks, most pressing first, and none on a card with nothing to say.
    func testLineMarksAreOrderedByWhoseTurnItIs() {
        XCTAssertEqual(PhoneCardLine.marks(lineCard([:])), [])
        let busy = lineCard(["manual_check_due": true, "dispatch_error": "no",
                             "link_state": "dispatching", "refine_state": "live",
                             "queue_state": "queued", "dependency_line": "Waits on x",
                             "run_health": ["class": "worrying", "attention": true]])
        XCTAssertEqual(PhoneCardLine.marks(busy, leaving: true, noticed: true,
                                           attention: true),
                       ["DELETING", "MANUAL CHECK", "REFUSED", "ATTENTION", "STARTING",
                        "REFINING", "QUEUED", "WAITS"])
        XCTAssertEqual(PhoneCardLine.marks(busy, noticed: true, attention: true),
                       ["MANUAL CHECK", "REFUSED", "ATTENTION", "NOTICE", "STARTING",
                        "REFINING", "QUEUED", "WAITS"])
        XCTAssertEqual(PhoneCardLine.marks(lineCard(["link_state": "live",
                                                     "column_name": "in_progress"]),
                                           bucket: "running"),
                       ["WORKING"])
        // A live link with no fleet row is no mark: the Mac's rule.
        XCTAssertEqual(PhoneCardLine.marks(lineCard(["link_state": "live",
                                                     "column_name": "in_progress"])),
                       [])
        // A Done card asserts nothing outstanding but a review.
        let done = lineCard(["column_name": "done", "link_state": "live",
                             "closed_by": "s1"])
        XCTAssertEqual(PhoneCardLine.marks(done), ["REVIEW"])
    }

    // MARK: the one-pass partition (`BoardVisibleCards`)

    private func partition(_ query: String, project: String)
        -> BoardVisibleCards<String> {
        let cards = ["prep": ["alpha dark", "beta desk"], "backlog": ["gamma dark"],
                     "in_progress": [], "done": []]
        return BoardVisibleCards(
            columns: ["prep", "backlog", "in_progress", "done"],
            cards: { cards[$0] ?? [] },
            keepProject: { project.isEmpty || $0.hasSuffix(project) },
            keepSearch: { query.isEmpty || $0.contains(query) })
    }

    func testTheProjectThenTheSearchLeaveWhatBothKeep() {
        let p = partition("alpha", project: "dark")
        XCTAssertEqual(p.projectCards(in: "prep"), ["alpha dark"])
        XCTAssertEqual(p.visible(in: "prep"), ["alpha dark"])
        XCTAssertEqual(p.projectCards(in: "backlog"), ["gamma dark"])
        XCTAssertEqual(p.visible(in: "backlog"), [])
    }

    func testAColumnWithNothingIsEmptyAndNotMissing() {
        let p = partition("", project: "")
        XCTAssertEqual(p.visible(in: "done"), [])
        XCTAssertEqual(p.visible(in: "nowhere"), [])
        XCTAssertEqual(p.visible(in: "prep").count, 2)
    }

    func testAnyVisibleIsTrueOnlyWhenAColumnDrawsACard() {
        XCTAssertTrue(partition("", project: "").anyVisible)
        XCTAssertFalse(partition("zzqx", project: "").anyVisible)
        XCTAssertFalse(partition("", project: "nobody").anyVisible)
    }
}
