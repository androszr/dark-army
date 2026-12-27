import XCTest
@testable import BobPanel

@MainActor
final class LibraryRulesTests: XCTestCase {
    private func list(_ index: PlanIndex, _ board: Board, scope: Set<String> = [],
                      query: String = "", source: LibrarySource = .plans,
                      expanded: Set<String> = []) -> LibraryPlanList {
        LibraryPlanList.make(index: index, board: board, scope: scope, query: query,
                             source: source, expanded: expanded)
    }

    func testEveryWaitingPlanStandsAboveEveryOther() throws {
        let (index, board) = try LibraryFixtures.mixed()
        let out = list(index, board)
        XCTAssertEqual(out.waiting.map(\.cardId), ["c1", "c2"])
        XCTAssertEqual(Array(out.order.prefix(2)).map(\.cardId), ["c1", "c2"])
        let others = out.groups.flatMap(\.rows)
        XCTAssertEqual(others.map(\.title), ["Already approved", "Newest of all"])
        XCTAssertFalse(others.contains { $0.cardId == "c1" || $0.cardId == "c2" })
    }

    func testOnlyThreeWaitHereAndTheSourceShowsAll() throws {
        let cards = (1...5).map {
            LibraryFixtures.card("c\($0)", title: "w\($0)", project: "magpie", root: "/w",
                                 plan: "/w/plans/\($0).md")
        }
        let board = try LibraryFixtures.board(cards)
        let index = try LibraryFixtures.index([])
        let here = list(index, board)
        XCTAssertEqual(here.waiting.count, 3)
        XCTAssertEqual(here.waitingTotal, 5)
        XCTAssertEqual(list(index, board, source: .approve).waiting.count, 5)
    }

    func testAGroupShowsEightUntilAsked() throws {
        let rows = (10...21).map {
            LibraryFixtures.row("/w/plans/2026-12-\($0).md", title: "p\($0)",
                                project: "magpie", day: "2026-12-\($0)")
        }
        let index = try LibraryFixtures.index(rows)
        let board = try LibraryFixtures.board([])
        XCTAssertEqual(list(index, board).groups[0].rows.count, 8)
        XCTAssertEqual(list(index, board).totals["magpie"], 12)
        XCTAssertEqual(list(index, board, expanded: ["magpie"]).groups[0].rows.count, 12)
    }

    func testTheSidebarsChoiceAndTheSearchNarrowBothParts() throws {
        let (index, board) = try LibraryFixtures.mixed()
        let scoped = list(index, board, scope: ["trailhead-api"])
        XCTAssertEqual(scoped.waiting.map(\.cardId), ["c2"])
        XCTAssertEqual(scoped.groups.map(\.project), ["trailhead-api"])
        XCTAssertEqual(list(index, board, query: "newest").order.map(\.title), ["Newest of all"])
        XCTAssertTrue(list(index, board, query: "zebra").isEmpty)
    }

    func testAMacThatTakesNoApprovalHasNoWaitingGroup() throws {
        let cards = [LibraryFixtures.card("c1", title: "w", project: "magpie", root: "/w",
                                          plan: "/w/plans/1.md")]
        let board = try LibraryFixtures.board(cards, approves: false)
        XCTAssertFalse(board.planApprovalSupported)
        XCTAssertTrue(list(try LibraryFixtures.index([]), board).waiting.isEmpty)
    }

    func testAnOlderDaemonsBoardReadsAsNoApproval() throws {
        let board: Board = try LibraryFixtures.decode(["available": true])
        XCTAssertFalse(board.planApprovalSupported)
    }

    func testAWaitingCardTheListDoesNotCarryIsStillThere() throws {
        let board = try LibraryFixtures.board([
            LibraryFixtures.card("c9", title: "Elsewhere", project: "not-enrolled",
                                 root: "/x", plan: "plans/2026-12-01-e.md")])
        let index = try LibraryFixtures.index([], truncated: true, omitted: 40)
        let out = list(index, board)
        XCTAssertEqual(out.waiting.map(\.path), ["/x/plans/2026-12-01-e.md"])
        XCTAssertEqual(out.waiting.map(\.day), ["2026-12-01"])
        XCTAssertEqual(index.truncatedLine, "40 older plans were left out of this list.")
    }

    func testWhatStopsAPlanFromWaiting() throws {
        let cases: [[String: Any]] = [
            ["session_id": "s"], ["queue_state": "queued"], ["start_when_planned": "1"],
            ["plan_approved": "h"], ["goal_mark": "goal"],
        ]
        for extra in cases {
            let board = try LibraryFixtures.board([
                LibraryFixtures.card("c", title: "t", project: "p", root: "/w",
                                     plan: "/w/a.md", extra: extra)])
            XCTAssertTrue(LibraryRules.waiting(in: board).isEmpty, "\(extra)")
        }
    }

    func testAReportIsTitledByItsAnswer() throws {
        XCTAssertEqual(LibraryRules.reportTitle(verdict: " The cache is cold. "),
                       "The cache is cold.")
        XCTAssertEqual(LibraryRules.reportTitle(verdict: ""), "No clear answer yet")
        XCTAssertTrue(LibraryRules.amber(verdict: "", recommendation: ""))
        XCTAssertTrue(LibraryRules.amber(verdict: "x", recommendation: "needs-decision"))
        XCTAssertFalse(LibraryRules.amber(verdict: "x", recommendation: "build"))
        XCTAssertEqual(LibraryRules.answerWord(recommendation: "more-scouting"),
                       "Needs more looking")
        XCTAssertEqual(LibraryRules.why("## What was found\n\nOne\ntwo.\n\nThree."), "One two.")
        XCTAssertEqual(LibraryRules.why("## Other\nx"), "")
    }

    func testTheReportListTitlesByTheAnswerAndTheQuestionUnderIt() throws {
        let page = ReportsPageState()
        page.index = try LibraryFixtures.reports([
            LibraryFixtures.report("/a", question: "Why slow?", verdict: "A cold cache."),
            LibraryFixtures.report("/b", question: "Which map?", verdict: "",
                                   recommendation: "needs-decision", project: "magpie", at: 2),
        ])
        let lines = page.lines(sortRaw: ScoutReportSort.newest.rawValue)
        XCTAssertEqual(lines.map(\.title), ["No clear answer yet", "A cold cache."])
        XCTAssertEqual(lines.map(\.subtitle), ["Which map?", "Why slow?"])
        XCTAssertEqual(lines.map(\.amber), [true, false])
        XCTAssertEqual(lines[0].answer, "Needs a decision")
        page.scope = ["magpie"]
        XCTAssertEqual(page.lines(sortRaw: "newest").map(\.id), ["/b"])
    }

    func testAPlanIsHashedWholeAndDrawnWithoutItsTitle() {
        let text = "# Title line\n\nBody.\n"
        let document = PlanDocument.make(path: "/w/a.md", text: text)
        XCTAssertEqual(document.title, "Title line")
        XCTAssertEqual(document.body, "\nBody.\n")
        XCTAssertEqual(document.digest, CardWindowView.digest(text))
    }

    func testAMissingOrTooLargePlanIsRefusedWithItsPath() throws {
        let folder = try LibraryFixtures.folder()
        defer { try? FileManager.default.removeItem(at: folder) }
        let gone = folder.appendingPathComponent("gone.md").path
        XCTAssertEqual(PlanDocument.load(path: gone, root: folder.path),
                       .refused("This plan is not there any more: \(gone)"))
        let big = folder.appendingPathComponent("big.md")
        try String(repeating: "a", count: BoardDocuments.maxBytes + 1)
            .write(to: big, atomically: true, encoding: .utf8)
        XCTAssertEqual(PlanDocument.load(path: big.path, root: folder.path),
                       .refused("This plan is too large to show here: \(big.path)"))
    }

    func testAnUnknownSavedSourceReadsAsPlans() {
        XCTAssertEqual(LibrarySource.named(nil), .plans)
        XCTAssertEqual(LibrarySource.named("pilot"), .plans)
        XCTAssertEqual(LibrarySource.named("reports"), .reports)
    }

    func testTheKeysStayWithATerminalAndWorkInTheLibraryAlone() {
        let keys: [(code: UInt16, character: String, option: Bool, shift: Bool)] = [
            (15, "r", false, true), (36, "\r", false, false), (8, "c", true, false)]
        for key in keys {
            func named(_ terminal: Bool) -> WindowCommand? {
                WindowCommands.command(keyCode: key.code, characters: key.character,
                                       command: true, option: key.option, control: false,
                                       shift: key.shift, terminal: terminal)
            }
            XCTAssertTrue(named(false).map(WindowCommands.pageKeys.contains) ?? false)
            XCTAssertNil(named(true))
        }
        var state = WindowCommandState(needs: 0, canBack: false, canForward: false,
                                       projects: [], canNewTerminal: false)
        XCTAssertFalse(state.enabled(.refresh))
        state.pageKeys = true
        XCTAssertTrue(state.enabled(.mainPress))
    }
}
