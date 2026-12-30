import XCTest
@testable import BobPhone

/// The one Catch up list: merge, headings, filter, the button, the mark and a
/// past question's words (`CatchUpTimeline.swift`).
@MainActor
final class CatchUpTimelineTests: XCTestCase {

    private var calendar: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(secondsFromGMT: 0)!
        return calendar
    }

    /// 2026-12-27 00:00 UTC.
    private let midnight: Double = 1_798_329_600
    private func hour(_ h: Double) -> Double { midnight + h * 3600 }
    private func date(_ h: Double) -> Date { Date(timeIntervalSince1970: hour(h)) }

    private func line(_ id: String, _ kind: String, _ at: Double, session: String = "s1",
                      card: String = "", project: String = "app",
                      detail: [String: String] = [:]) throws -> LogEntry {
        try JSONDecoder().decode(LogEntry.self, from: JSONSerialization.data(withJSONObject: [
            "id": id, "ts": at, "kind": kind, "text": "line \(id)", "project": project,
            "session_id": session, "card_id": card, "detail": detail,
        ] as [String: Any]))
    }

    private func record(_ id: String, _ kind: String, _ at: Double, cursor: Int = 1,
                        session: String = "s1", card: String = "",
                        status: String = "answered_observed", root: String = "/a/app",
                        project: String = "app", outcome: String = "Yes") -> DecisionItem {
        var item = DecisionItem()
        item.id = id; item.kind = kind; item.openedAt = at; item.updatedAt = at
        item.cursor = cursor; item.sessionId = session; item.cardId = card
        item.status = status; item.root = root; item.project = project
        item.outcome = outcome; item.questionText = "asked \(id)"
        return item
    }

    private func rows(_ log: [LogEntry], _ items: [DecisionItem],
                      mark: CatchUpMark = CatchUpMark()) -> [CatchUpRow] {
        CatchUpTimeline.rows(log: log, decisions: items, mark: mark)
    }

    // MARK: - one list

    func testTheTwoListsMergeNewestFirst() throws {
        let merged = rows([try line("l1", "session_start", hour(8))],
                          [record("d1", "question", hour(9))])
        XCTAssertEqual(merged.map(\.id), ["d:d1", "l:l1"])
    }

    func testAFinishToldTwiceIsOneRow() throws {
        let merged = rows([try line("l1", "card_done", hour(8) + 60, card: "c1")],
                          [record("d1", "card_done", hour(8), card: "c1")])
        XCTAssertEqual(merged.count, 1)
        XCTAssertEqual(merged.first?.text, "line l1")
        XCTAssertEqual(merged.first?.recordId, "d1")
    }

    func testTwoEventsStayTwoWhenInDoubt() throws {
        // Three minutes apart, another kind, another card.
        for other in [try line("l1", "card_done", hour(8) + 180, card: "c1"),
                      try line("l1", "card_dispatched", hour(8), card: "c1"),
                      try line("l1", "card_done", hour(8), card: "c2")] {
            XCTAssertEqual(rows([other], [record("d1", "card_done", hour(8), card: "c1")]).count, 2,
                           other.kind)
        }
    }

    func testARecordJoinsOnlyTheNearestLine() throws {
        let merged = rows([try line("far", "card_done", hour(8) + 90, card: "c1"),
                           try line("near", "card_done", hour(8) + 5, card: "c1")],
                          [record("d1", "card_done", hour(8), card: "c1")])
        XCTAssertEqual(merged.count, 2)
        XCTAssertEqual(merged.first { $0.recordId == "d1" }?.lineId, "near")
    }

    func testStillOpenComesFirst() throws {
        let sections = CatchUpTimeline.sections(
            rows([try line("l1", "session_end", hour(9))],
                 [record("d1", "question", hour(-30), status: "open")]),
            now: date(10), calendar: calendar)
        XCTAssertEqual(sections.map(\.title), ["Still open", "Today"])
    }

    func testHeadingsAcrossMidnightAndNoon() {
        func heading(_ at: Double, _ now: Double) -> String {
            CatchUpTimeline.heading(hour(at), now: date(now), calendar: calendar)
        }
        XCTAssertEqual(heading(-1.5, 8), "Tonight")     // 22:30 yesterday
        XCTAssertEqual(heading(6, 8), "Tonight")
        XCTAssertEqual(heading(7.5, 8), "Today")
        XCTAssertEqual(heading(-3, 8), "Yesterday")     // 21:00
        XCTAssertEqual(heading(6, 13), "Today")         // after noon
        XCTAssertEqual(heading(-1.5, 13), "Yesterday")
        XCTAssertEqual(heading(22.5, 23), "Tonight")
        XCTAssertEqual(heading(-40, 8), "25 December")
    }

    func testAnUnknownKindIsAPlainDot() throws {
        let row = try XCTUnwrap(rows([try line("l1", "brand_new", hour(8))], []).first)
        XCTAssertEqual(row.kind, .other)
        XCTAssertEqual(row.kind.symbol, "circle.fill")
        XCTAssertEqual(row.kind.spoken, "")
    }

    func testEqualProjectNamesGainTheirFolder() {
        let projects = CatchUpTimeline.projects(
            rows([], [record("d1", "question", hour(8), root: "/one/app"),
                      record("d2", "question", hour(8), root: "/two/app")]))
        XCTAssertEqual(projects.map(\.title), ["app (one)", "app (two)"])
        let single = CatchUpTimeline.projects(rows([], [record("d1", "question", hour(8))]))
        XCTAssertEqual(single.map(\.title), ["app"])
    }

    func testSinceLastTimeKeepsTheDiaryAndTodayDoesNot() throws {
        let all = rows([try line("l1", "session_end", hour(-6))],
                       [record("d1", "question", hour(8))])
        func shown(_ window: CatchUpWindow) -> [String] {
            CatchUpTimeline.filtered(all, filter: CatchUpFilter(window: window), project: nil,
                                     now: date(10), calendar: calendar).map(\.id)
        }
        XCTAssertEqual(shown(.since), ["d:d1", "l:l1"])
        XCTAssertEqual(shown(.today), ["d:d1"])
        XCTAssertFalse(CatchUpFilter().isOn)
        XCTAssertTrue(CatchUpFilter(window: .all).isOn)
        XCTAssertTrue(CatchUpFilter(projectKey: "app").isOn)
    }

    // MARK: - new, and the words

    func testNewIsPastTheCursorOrAfterTheMarkTime() throws {
        let merged = rows([try line("old", "session_end", hour(1)),
                           try line("new", "session_end", hour(5))],
                          [record("seen", "question", hour(2), cursor: 4),
                           record("unseen", "question", hour(6), cursor: 9)],
                          mark: CatchUpMark(cursor: 4, at: hour(3)))
        XCTAssertEqual(Set(merged.filter(\.isNew).map(\.id)), ["l:new", "d:unseen"])
        XCTAssertEqual(CatchUpTimeline.newCount(merged), 2)
    }

    func testTheSinceLine() {
        XCTAssertEqual(CatchUpTimeline.since(CatchUpMark(cursor: 4, at: hour(-1.34)),
                                             now: date(8), calendar: calendar),
                       "Since yesterday 22:39")
        XCTAssertEqual(CatchUpTimeline.since(CatchUpMark(cursor: 4), now: date(8),
                                             calendar: calendar), "Since last time")
        XCTAssertEqual(CatchUpTimeline.since(CatchUpMark(cursor: 4, at: hour(-471.5)),
                                             now: date(8), calendar: calendar),
                       "Since 7 Dec 08:30")
        XCTAssertEqual(CatchUpTimeline.summary(count: 0, more: false, mark: CatchUpMark(),
                                               now: date(8), calendar: calendar),
                       "Nothing new")
        XCTAssertEqual(CatchUpTimeline.summary(count: 12, more: false,
                                               mark: CatchUpMark(cursor: 4, at: hour(-1)),
                                               now: date(8), calendar: calendar),
                       "12 new since yesterday 23:00")
    }

    // MARK: - the bar

    func testTheBarsFiveStates() {
        func bar(failed: Bool = false, filtered: Bool = false, newCount: Int = 2,
                 more: Bool = false, loadingRest: Bool = false) -> CatchUpBar {
            CatchUpBar.state(loaded: true, failed: failed, filtered: filtered,
                             newCount: newCount, hasMore: more, loadingRest: loadingRest)
        }
        XCTAssertEqual(bar(), .mark)
        XCTAssertEqual(bar(newCount: 0, more: true), .mark)
        XCTAssertEqual(bar(more: true, loadingRest: true), .loadingRest)
        XCTAssertEqual(bar(filtered: true), .showEverything)
        XCTAssertEqual(bar(newCount: 0), .caughtUp)
        XCTAssertEqual(bar(failed: true), .noAnswer)
        XCTAssertEqual(CatchUpBar.state(loaded: false, failed: false, filtered: false,
                                        newCount: 0, hasMore: false, loadingRest: false),
                       .waiting)
    }

    // MARK: - the mark

    private func page(_ ids: [String], next: Int?, upper: Int = 12) -> CatchUpPage {
        var page = CatchUpPage()
        page.available = true
        page.items = ids.enumerated().map { record($1, "question", hour(8), cursor: upper - $0) }
        page.nextCursor = next
        page.upperCursor = upper
        return page
    }

    func testAPressWithPagesLeftLoadsUpToTheOpeningCursor() async throws {
        var state = CatchUpState()
        state.append(page(["a"], next: 7))
        var asked: [String] = []
        let full = await CatchUpPaging.loadRest(state, base: "limit=100&cursor=3") { query in
            asked.append(query)
            return self.page(["b"], next: nil)
        }
        XCTAssertEqual(asked, ["limit=100&cursor=3&page_cursor=7&upper_cursor=12"])
        XCTAssertEqual(full?.checkpoint(project: "", timeFilter: "since"), 12)
    }

    func testAFailedPageMarksNothing() async {
        var state = CatchUpState()
        state.append(page(["a"], next: 7))
        let full = await CatchUpPaging.loadRest(state, base: "limit=100&cursor=3") { _ in nil }
        XCTAssertNil(full)
        // A page from another picture of the list moves nothing either.
        let other = await CatchUpPaging.loadRest(state, base: "limit=100&cursor=3") { _ in
            self.page(["b"], next: nil, upper: 30)
        }
        XCTAssertNil(other)
        XCTAssertNil(state.checkpoint(project: "", timeFilter: "since"))
    }

    private func marks() -> CatchUpMarks {
        let suite = "catch-up-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suite)!
        addTeardownBlock { defaults.removePersistentDomain(forName: suite) }
        return CatchUpMarks(defaults: defaults, generation: "g1")
    }

    func testTheMarkIsWrittenAfterTheHoldAndNothingUnseenIsMarked() async throws {
        let marks = marks()
        let presses = LookPresses(hold: VerdictHold(seconds: 0.05))
        var written = 0
        CatchUpPress.hold(presses: presses, marks: marks, cursor: 12, at: hour(8)) { written += 1 }
        XCTAssertEqual(marks.mark, CatchUpMark())
        try await Task.sleep(nanoseconds: 400_000_000)
        for _ in 0..<200 where written == 0 {
            try await Task.sleep(nanoseconds: 50_000_000)
        }
        XCTAssertEqual(written, 1)
        XCTAssertEqual(marks.mark, CatchUpMark(cursor: 12, at: hour(8)))
        XCTAssertEqual(marks.defaults.integer(forKey: "catchup.cursor.g1"), 12)
        // Something that arrived after the page opened stays new.
        let later = rows([try line("l1", "session_end", hour(8) + 1)],
                         [record("d1", "question", hour(9), cursor: 13)], mark: marks.mark)
        XCTAssertEqual(CatchUpTimeline.newCount(later), 2)
    }

    func testUndoWritesNothing() async throws {
        let marks = marks()
        let presses = LookPresses(hold: VerdictHold(seconds: 0.05))
        CatchUpPress.hold(presses: presses, marks: marks, cursor: 12, at: hour(8)) {}
        presses.undo()
        try await Task.sleep(nanoseconds: 300_000_000)
        XCTAssertEqual(marks.mark, CatchUpMark())
    }

    func testTheMarkIsNotOfferedOverAListFromAnotherWindowOrStillLoading() {
        XCTAssertTrue(CatchUpBar.covers(loaded: .since, reading: false))
        XCTAssertFalse(CatchUpBar.covers(loaded: .since, reading: true))
        XCTAssertFalse(CatchUpBar.covers(loaded: .today, reading: false))
        XCTAssertFalse(CatchUpBar.covers(loaded: nil, reading: false))
        XCTAssertEqual(CatchUpBar.state(loaded: true, failed: false, filtered: false,
                                        newCount: 3, hasMore: true, loadingRest: false,
                                        current: false), .waiting)
    }

    func testADiaryThatDidNotAnswerBlocksTheMarkAndKeepsItsLines() throws {
        let held = [try line("l1", "session_end", hour(8))]
        let read = CatchUpTimeline.diaryRead(answered: false, held: held)
        XCTAssertEqual(read.lines.map(\.id), ["l1"])
        XCTAssertTrue(read.failed)
        XCTAssertEqual(CatchUpBar.state(loaded: true, failed: false, filtered: false,
                                        newCount: 3, hasMore: false, loadingRest: false,
                                        partial: read.failed), .notLoaded)
        XCTAssertEqual(CatchUpTimeline.missingLine(diary: !read.failed, decisions: true),
                       "What happened in the last day did not load.")
    }

    func testTheMacsReasonStandsBesideTheMissingList() {
        XCTAssertEqual(CatchUpTimeline.missingLine(diary: true, decisions: false,
                                                   reason: "The history is busy."),
                       "Questions and answers did not load. The history is busy.")
    }

    func testASentAnswerIsNotStillOpen() {
        let sections = CatchUpTimeline.sections(
            rows([], [record("d1", "question", hour(9), status: "delivered_unconfirmed")]),
            now: date(10), calendar: calendar)
        XCTAssertEqual(sections.map(\.title), ["Today"])
        XCTAssertEqual(sections.first?.rows.first?.unresolved, false)
    }

    func testAnAnsweredPermissionIsToldOnce() throws {
        func merged(_ gap: Double) throws -> [CatchUpRow] {
            rows([try line("l1", "permission_resolved", hour(8) + gap,
                           detail: ["outcome": "allow"])],
                 [record("d1", "permission", hour(8), status: "delivered_unconfirmed",
                         outcome: "allow")])
        }
        let near = try merged(30)
        XCTAssertEqual(near.map(\.id), ["d:d1"])
        XCTAssertEqual(near.first?.lineId, "l1")
        XCTAssertEqual(near.first?.kind, .allowed)
        // Ten minutes apart is in doubt: two rows, and neither is an ask.
        XCTAssertEqual(try merged(600).map(\.kind), [.allowed, .allowed])
    }

    func testAnAnsweredQuestionIsReadAsItWasEvenWithItsCardOnTheBoard() throws {
        let client = PhoneClient()
        client.status = .live
        var snapshot = Snapshot()
        snapshot.board.cards = [try JSONDecoder().decode(
            BoardCard.self, from: Data(#"{"id": "c1", "title": "Tiles"}"#.utf8))]
        client.snapshot = snapshot
        func opensCard(_ status: String) -> Bool {
            let item = record("d1", "question", hour(8), card: "c1", status: status)
            if case .card = DecisionRoute.of(item, client: client) { return true }
            return false
        }
        XCTAssertTrue(opensCard("open"))
        XCTAssertFalse(opensCard("delivered_unconfirmed"))
        XCTAssertFalse(opensCard("answered_observed"))
    }

    func testBothListsFailingOverHeldLinesSaysSo() {
        XCTAssertEqual(CatchUpTimeline.missingLine(diary: false, decisions: false,
                                                   reason: "The history is busy."),
                       "Neither what happened in the last day nor questions and answers loaded. The history is busy.")
    }

    // MARK: - a past question

    func testACardEventIsNotDrawnAsAQuestion() {
        XCTAssertFalse(PastQuestion.wasAsked(kind: "card_done"))
        XCTAssertTrue(PastQuestion.wasAsked(kind: "permission"))
        XCTAssertTrue(PastQuestion.wasAsked(kind: "response_request"))
        XCTAssertEqual(PastQuestion.happened(kind: "card_done", status: "answered_observed",
                                             outcome: "", at: hour(8), now: date(10),
                                             calendar: calendar), "Card done, 08:00")
    }

    func testTheWordsForEveryStatus() {
        func words(_ status: String, kind: String = "question", outcome: String = "x") -> String {
            PastQuestion.statusWords(kind: kind, status: status, outcome: outcome)
        }
        XCTAssertEqual(words("answered_observed"), "Answered")
        XCTAssertEqual(words("delivered_unconfirmed"), "Answered")
        XCTAssertEqual(words("delivered_unconfirmed", kind: "permission", outcome: "allow"), "Allowed")
        XCTAssertEqual(words("delivered_unconfirmed", kind: "permission", outcome: "deny"), "Denied")
        XCTAssertEqual(words("open"), "Still open")
        XCTAssertEqual(words("superseded"), "A newer question replaced it")
        XCTAssertEqual(words("ended_unknown"), "Nobody saw how this ended")
        XCTAssertEqual(words("brand_new"), "Nobody saw how this ended")
        XCTAssertEqual(PastQuestion.sourceWords("agent declaration"), "The agent said so")
        XCTAssertEqual(PastQuestion.sourceWords("made up"), "")
    }

    func testTheAnswerInPlainWords() {
        let options = [["Forest", "Ink"]]
        func answer(_ status: String, _ outcome: String) -> String? {
            PastQuestion.answer(kind: "question", status: status, outcome: outcome,
                                options: options)
        }
        XCTAssertEqual(answer("delivered_unconfirmed", "Answer choices sent: [[0]]"), "Forest")
        XCTAssertEqual(answer("answered_observed",
                              "User has answered your questions: \"Which?\"=\"Ink\". You can continue."),
                       "Ink")
        XCTAssertEqual(answer("delivered_unconfirmed", "go with the first"), "go with the first")
        // Two questions, two choices: neither is listed as one not taken.
        XCTAssertEqual(PastQuestion.others([["Forest", "Ink"], ["Round", "Square"]],
                                           answer: "Forest, Round"), ["Ink", "Square"])
        XCTAssertEqual(PastQuestion.others(options, answer: nil), ["Forest", "Ink"])
        XCTAssertNil(answer("ended_unknown", "Outcome not observed."))
        XCTAssertNil(answer("superseded", "A different question replaced this one."))
    }

    func testChangeMyAnswerShowsOnlyForAnAgentThatCanBeWrittenTo() {
        func shows(_ kind: String = "question", _ status: String = "answered_observed",
                   present: Bool = true, writable: Bool = true) -> Bool {
            PastQuestion.canChange(kind: kind, status: status, present: present,
                                   writable: writable)
        }
        XCTAssertTrue(shows())
        XCTAssertFalse(shows(present: false))
        XCTAssertFalse(shows(writable: false))
        XCTAssertFalse(shows("permission"))
        XCTAssertFalse(shows("question", "open"))
        // An agent still here is not called gone.
        XCTAssertEqual(PastQuestion.cannotChange(present: false), PastQuestion.gone)
        XCTAssertFalse(PastQuestion.cannotChange(present: true).contains("gone"))
    }

    func testChangeMyAnswerLeavesAWrittenFieldAlone() throws {
        // The store the agent's chat field reads.
        let folder = FileManager.default.temporaryDirectory
            .appendingPathComponent("catch-up-" + UUID().uuidString)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }
        let drafts = ChatDrafts(directory: folder)
        drafts.open(pairingToken: "one")
        let key = ChatDrafts.agentKey("s1")
        PastQuestion.write(into: drafts, session: "s1", question: "Which colour?")
        XCTAssertEqual(drafts.text(key), "About your question \"Which colour?\": ")
        drafts.setText("my own words", for: key)
        PastQuestion.write(into: drafts, session: "s1", question: "Which colour?")
        XCTAssertEqual(drafts.text(key), "my own words")
    }
}
