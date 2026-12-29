import XCTest
@testable import BobPanel

/// The Checks window's rules, its kept words, and an answer from the press to
/// the file, against made-up answers and a clock of its own.
@MainActor
final class ChecksRulesTests: XCTestCase {
    private var reports: [ManualChecksReport?] = []
    private var asked: [(root: String, query: String)] = []
    private var sent: [String] = []
    private var reply = ActionResult(ok: true, detail: "recorded passed")

    override func setUp() async throws {
        reports = []
        asked = []
        sent = []
        reply = ActionResult(ok: true, detail: "recorded passed")
    }

    static func entry(_ path: String, status: String = "open",
                      created: String = "2026-12-22T09:00:00Z", card: String = "",
                      malformed: Bool = false) -> ManualCheckEntry {
        var entry = ManualCheckEntry()
        entry.path = path
        entry.check = "Check \(path)"
        entry.card = card
        entry.cardId = card.isEmpty ? "" : "c-\(path)"
        entry.project = "trailhead"
        entry.status = status
        entry.created = created
        entry.malformed = malformed
        entry.problem = malformed ? "no Steps section" : ""
        entry.stepsPreview = "1. Open it.\n2. Look."
        return entry
    }

    static func report(_ entries: [ManualCheckEntry], truncated: Bool = false) -> ManualChecksReport {
        var report = ManualChecksReport()
        report.supported = true
        report.available = true
        report.checks = entries
        report.truncated = truncated
        return report
    }

    /// The last answer stays the answer.
    private func made(seconds: Double = 60) -> (ManualChecksWindowState, LookPresses) {
        let presses = LookPresses(seconds: seconds, count: { _ in })
        let calls = ChecksCalls(
            list: { [unowned self] root, query in
                asked.append((root, query))
                return reports.count > 1 ? reports.removeFirst() : reports.first ?? nil
            },
            text: { path in
                var document = ManualCheckDocument()
                document.available = true
                document.path = path
                document.text = "# T\n\n## Steps\n1. Open it.\n2. Look.\n"
                return document
            },
            record: { [unowned self] path, status, note in
                sent.append("\(path) \(status) \(note)")
                return reply
            },
            settled: {})
        return (ManualChecksWindowState(calls: calls, presses: presses), presses)
    }

    private func settle(_ state: ManualChecksWindowState) async {
        for _ in 0..<200 where !state.recording.isEmpty || LastSends.count > 0 {
            try? await Task.sleep(nanoseconds: 5_000_000)
        }
    }

    private let mixed = [
        ChecksRulesTests.entry("a", created: "2026-12-20T09:00:00Z"),
        ChecksRulesTests.entry("b", created: "2026-12-22T09:00:00Z"),
        ChecksRulesTests.entry("p", status: "passed"),
        ChecksRulesTests.entry("f", status: "failed"),
        ChecksRulesTests.entry("u", status: "unchecked"),
        ChecksRulesTests.entry("m", malformed: true),
    ]

    // MARK: - The list

    func testEachFilterHasItsGroups() {
        func shown(_ filter: ChecksRules.Filter) -> [String] {
            ChecksRules.groups(mixed, filter: filter).map {
                "\($0.head): " + $0.entries.map(\.path).joined(separator: ",")
            }
        }
        XCTAssertEqual(ChecksRules.openCount(mixed), 2)
        XCTAssertEqual(shown(.open), ["Open · 2: b,a", "Cannot be used · 1: m"])
        XCTAssertEqual(shown(.passed), ["Done · 1: p"])
        XCTAssertEqual(shown(.failed), ["Done · 1: f"])
        XCTAssertEqual(shown(.all), ["Open · 2: b,a", "Cannot be used · 1: m",
                                     "Done · 2: p,f", "Not checked · 1: u"])
        XCTAssertEqual(ChecksRules.under(mixed[5], allProjects: true), "no Steps section")
        // A status a newer Mac writes is listed, never dropped.
        XCTAssertEqual(ChecksRules.groups([Self.entry("n", status: "later")], filter: .all)
            .first?.entries.count, 1)
    }

    func testAnEmptyListSaysWhichEmptyItIs() {
        let done = [mixed[2], mixed[3]]
        XCTAssertEqual(ChecksRules.empty([], filter: .open, query: ""), .nothing(earlier: 0))
        XCTAssertEqual(ChecksRules.empty(done, filter: .open, query: " "), .nothing(earlier: 2))
        XCTAssertEqual(ChecksRules.empty([mixed[2]], filter: .failed, query: ""), .noneOf(.failed))
        XCTAssertEqual(ChecksRules.empty([], filter: .all, query: "banner"), .noMatch("banner"))
        XCTAssertNil(ChecksRules.empty(mixed, filter: .open, query: ""))
    }

    func testAgesReadAsWords() throws {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = try XCTUnwrap(TimeZone(identifier: "UTC"))
        let now = Date(timeIntervalSince1970: ManualCheckRules.moment("2026-12-22T10:30:00Z"))
        func ago(_ stamp: String) -> String { ChecksRules.ago(stamp, now: now, calendar: calendar) }
        XCTAssertEqual(ago("2026-12-22T10:29:50Z"), "now")
        XCTAssertEqual(ago("2026-12-22T10:10:00Z"), "20 min")
        XCTAssertEqual(ago("2026-12-22T07:00:00Z"), "3 h")
        XCTAssertEqual(ago("2026-12-21T23:00:00Z"), "yesterday")
        XCTAssertEqual(ago("2026-12-18T09:00:00Z"), "Fri")
        XCTAssertEqual(ago("2026-11-02T09:00:00Z"), "2 Nov")
        XCTAssertEqual(ago("soon"), "")
        var done = Self.entry("p", status: "passed")
        done.checkedAt = "2026-12-21T09:00:00Z"
        XCTAssertEqual(ChecksRules.age(done, now: now, calendar: calendar), "passed yesterday")
    }

    // MARK: - Opening

    func testACheckAskedForByItsPathIsShownWhateverWasNarrowed() async {
        let (state, _) = made()
        reports = [Self.report(mixed)]
        for filter in ChecksRules.Filter.allCases {
            state.query = "zebra"
            state.filter = filter
            state.root = "/other"
            state.open(root: "/other", path: "p")
            await state.load()
            XCTAssertEqual(state.query, "")
            XCTAssertEqual(state.root, "")
            XCTAssertEqual(state.entry?.path, "p")
            XCTAssertTrue(ChecksRules.groups(state.entries, filter: state.filter)
                .contains { $0.entries.contains { $0.path == "p" } })
        }
        XCTAssertTrue(asked.allSatisfy { $0.root.isEmpty && $0.query.isEmpty })
    }

    func testAPathThatIsGoneSaysSoAndAnOrdinaryOpeningTakesTheFirst() async {
        let (state, _) = made()
        reports = [Self.report(mixed)]
        state.open(root: "", path: "gone")
        await state.load()
        XCTAssertTrue(state.isGone)
        XCTAssertNil(state.entry)
        state.open(root: "/a", path: "")
        await state.load()
        XCTAssertFalse(state.isGone)
        XCTAssertEqual(state.filter, .open)
        XCTAssertEqual(state.selected, "b")
        XCTAssertEqual(asked.last?.root, "/a")
        // A shortened list cannot tell.
        reports = [Self.report(mixed, truncated: true)]
        state.open(root: "", path: "gone")
        await state.load()
        XCTAssertFalse(state.isGone)
    }

    func testAFailedReadSaysWhyAndTriesAgain() async {
        let (state, _) = made()
        var closed = ManualChecksReport()
        closed.reason = "The folder is locked."
        reports = [nil, closed, Self.report(mixed)]
        await state.load()
        XCTAssertEqual(state.problem, ManualCheckRules.fetchFailedLine)
        await state.retry()
        XCTAssertEqual(state.problem, "The folder is locked.")
        await state.retry()
        XCTAssertEqual(state.problem, "")
        XCTAssertEqual(state.entries.count, 6)
    }

    // MARK: - Kept words

    func testWordsAndTicksStayWithTheirCheckAndLeaveWhenItIsRecorded() async {
        let (state, presses) = made()
        reports = [Self.report(mixed)]
        await state.load()
        state.setNote("b", "it blinked")
        state.setTicked("b", [0])
        state.choose("a")
        XCTAssertEqual(state.note("a"), "")
        state.setNote("a", String(repeating: "x", count: 900))
        XCTAssertEqual(state.note("a").count, ManualCheckRules.noteLimit)
        state.open(root: "", path: "")
        await state.load()
        XCTAssertEqual(state.note("b"), "it blinked")
        XCTAssertEqual(state.ticked("b"), [0])
        state.answer(Self.entry("b"), status: "failed")
        presses.flush()
        await settle(state)
        XCTAssertEqual(sent, ["b failed it blinked"])
        XCTAssertEqual(state.note("b"), "")
        XCTAssertEqual(state.ticked("b"), [])
        XCTAssertEqual(state.said["b"]?.words, ManualCheckRules.recordedLine)
        XCTAssertFalse(state.note("a").isEmpty)
    }

    // MARK: - Answering

    func testAnAnswerWaitsAndUndoSendsNothing() async {
        let (state, presses) = made()
        reports = [Self.report(mixed)]
        state.setNote("b", "words")
        state.answer(Self.entry("b"), status: "passed")
        XCTAssertTrue(state.isHeld("b"))
        XCTAssertNil(state.said["b"], "nothing is called recorded while it waits")
        presses.undo()
        await settle(state)
        XCTAssertEqual(sent, [])
        XCTAssertEqual(state.note("b"), "words")
    }

    func testTheOtherAnswerTakesTheHeldOnesPlace() async {
        let (state, presses) = made()
        reports = [Self.report(mixed)]
        state.answer(Self.entry("b"), status: "passed")
        state.answer(Self.entry("b"), status: "failed")
        presses.flush()
        await settle(state)
        XCTAssertEqual(sent, ["b failed "])
        // An answer to another check sends the first at once.
        state.answer(Self.entry("a"), status: "passed")
        state.answer(Self.entry("b"), status: "passed")
        await settle(state)
        XCTAssertEqual(sent, ["b failed ", "a passed "])
        presses.discard()
    }

    /// Hiding the panel and quitting both flush the shared press.
    func testAFlushInsideTheWaitSendsOnceAndAQuitWaitsForIt() async {
        let (state, presses) = made()
        reports = [Self.report(mixed)]
        state.answer(Self.entry("b"), status: "passed")
        presses.flush()
        XCTAssertEqual(LastSends.count, 1, "a quit sees it on the wire")
        presses.flush()
        await settle(state)
        XCTAssertEqual(sent, ["b passed "])
    }

    func testACheckAnsweredElsewhereMeanwhileSendsNothing() async {
        let (state, presses) = made()
        var passed = Self.entry("b", status: "passed")
        passed.outcome = "fine on the phone"
        reports = [Self.report([passed])]
        state.answer(Self.entry("b"), status: "failed")
        presses.flush()
        await settle(state)
        XCTAssertEqual(sent, [])
        XCTAssertEqual(state.said["b"]?.refused, true)
        XCTAssertTrue(state.said["b"]?.words.contains("Passed — fine on the phone") == true)
    }

    func testARefusalStandsOnTheCheckAndTheWordsStay() async {
        let (state, presses) = made()
        reports = [Self.report(mixed)]
        reply = ActionResult(ok: false, detail: "that file moved")
        state.setNote("b", "words")
        state.answer(Self.entry("b"), status: "passed")
        presses.flush()
        await settle(state)
        XCTAssertEqual(state.said["b"], .init(words: "that file moved", refused: true))
        XCTAssertEqual(state.note("b"), "words")
        // Only an open check in shape takes an answer.
        state.answer(Self.entry("p", status: "passed"), status: "failed")
        state.answer(Self.entry("m", malformed: true), status: "passed")
        XCTAssertNil(presses.current)
    }

    func testEscapeClearsTheSearchThenCloses() {
        let (state, _) = made()
        var closes = 0
        state.searching = true
        state.query = "map"
        state.escape { closes += 1 }
        XCTAssertEqual(state.query, "")
        XCTAssertEqual(closes, 0)
        state.escape { closes += 1 }
        state.escape { closes += 1 }
        XCTAssertEqual(closes, 2)
    }
}
