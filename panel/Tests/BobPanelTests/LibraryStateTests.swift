import XCTest
@testable import BobPanel

@MainActor
final class LibraryStateTests: XCTestCase {
    private var originalRoot: URL!
    private var tempRoot: URL!

    override func setUp() async throws {
        originalRoot = PanelPlacement.root
        tempRoot = try LibraryFixtures.folder()
        PanelPlacement.root = tempRoot
    }

    override func tearDown() async throws {
        PanelPlacement.root = originalRoot
        try? FileManager.default.removeItem(at: tempRoot)
    }

    private final class Sent { var calls: [[String]] = [] }

    private func state(_ source: LibrarySource = .plans) -> LibraryState {
        LibraryState(source: source, presses: LibraryFixtures.presses())
    }

    private func waiting(_ extra: [String: Any] = [:], plan: String = "/w/a.md") throws -> Board {
        try LibraryFixtures.board([
            LibraryFixtures.card("c1", title: "Ship it", project: "magpie", root: "/w",
                                 plan: plan, extra: extra)])
    }

    private func approve(_ state: LibraryState, then later: Board, sent: Sent,
                         reply: ActionResult = ActionResult(ok: true, detail: "")) async throws {
        let card = try XCTUnwrap(try waiting().cards.first)
        state.approve(card: card, digest: "abc", board: { later }, send: { id, path, digest in
            sent.calls.append([id, path, digest])
            return reply
        })
        state.presses.flush()
        await LibraryFixtures.drain()
    }

    func testApproveIsHeldThenSentWithThePathAndTheHash() async throws {
        let state = state()
        let sent = Sent()
        let card = try XCTUnwrap(try waiting().cards.first)
        state.approve(card: card, digest: "abc", board: { [board = try waiting()] in board },
                      send: { id, path, digest in
            sent.calls.append([id, path, digest])
            return ActionResult(ok: true, detail: "")
        })
        XCTAssertEqual(state.presses.current?.id, "card:c1:approve")
        XCTAssertEqual(sent.calls, [])
        state.presses.flush()
        await LibraryFixtures.drain()
        XCTAssertEqual(sent.calls, [["c1", "/w/a.md", "abc"]])
        XCTAssertTrue(state.isApproved(card, digest: "abc"))
        XCTAssertFalse(state.isApproved(card, digest: "other"))
        XCTAssertEqual(state.reload, 1)
    }

    func testAPlanThatNoLongerWaitsSendsNothing() async throws {
        let state = state()
        let sent = Sent()
        try await approve(state, then: try waiting(["session_id": "s"]), sent: sent)
        XCTAssertEqual(sent.calls, [])
        XCTAssertEqual(state.refusals["card:c1:approve"], LibraryState.follows)
    }

    func testAnotherPlanOnTheCardSendsNothing() async throws {
        let state = state()
        let sent = Sent()
        try await approve(state, then: try waiting(plan: "/w/b.md"), sent: sent)
        XCTAssertEqual(sent.calls, [])
        XCTAssertEqual(state.refusals["card:c1:approve"], LibraryState.changed)
    }

    func testARefusalKeepsTheDaemonsWords() async throws {
        let state = state()
        try await approve(state, then: try waiting(), sent: Sent(),
                          reply: ActionResult(ok: false, detail: "The plan changed."))
        XCTAssertEqual(state.refusals["card:c1:approve"], "The plan changed.")
    }

    func testAFollowUpIsFiledOnceAndAllAtOnce() async throws {
        let state = state(.reports)
        let body = try LibraryFixtures.reportBody("/r", verdict: "v", follow: ["One", "Two"])
        var made: [String] = []
        let create: LibraryState.CreateCard = { title, _, project, root, token in
            XCTAssertEqual(project, "trailhead-api")
            XCTAssertEqual(root, "/w")
            XCTAssertFalse(token.isEmpty)
            made.append(title)
            return ActionResult(ok: true, detail: "")
        }
        state.file(["One"], body: body, row: nil, create: create)
        XCTAssertTrue(made.isEmpty)
        state.presses.flush()
        await LibraryFixtures.drain()
        XCTAssertEqual(state.unfiled(body), ["Two"])
        state.file(state.unfiled(body), body: body, row: nil, create: create)
        state.presses.flush()
        await LibraryFixtures.drain()
        XCTAssertEqual(made.count, 2)
        XCTAssertTrue(state.unfiled(body).isEmpty)
    }

    func testPressingTheSameFollowUpAgainFilesNothingTwice() async throws {
        let state = state(.reports)
        let body = try LibraryFixtures.reportBody("/r", verdict: "v", follow: ["One"])
        var tokens: [String] = []
        let create: LibraryState.CreateCard = { _, _, _, _, token in
            tokens.append(token)
            return ActionResult(ok: false, detail: "The board is closed.")
        }
        state.file(["One"], body: body, row: nil, create: create)
        state.file(["One"], body: body, row: nil, create: create)
        state.presses.flush()
        await LibraryFixtures.drain()
        XCTAssertEqual(tokens.count, 1)
        XCTAssertEqual(state.refusals[LibraryState.followKey("/r", "One")],
                       "The board is closed.")
        // A second try carries the same token.
        state.file(["One"], body: body, row: nil, create: create)
        state.presses.flush()
        await LibraryFixtures.drain()
        XCTAssertEqual(Set(tokens).count, 1)
    }

    func testTheSourceIsRemembered() {
        state().show(.reports)
        XCTAssertEqual(PanelPlacement.librarySource(), "reports")
        XCTAssertEqual(LibraryState(presses: LibraryFixtures.presses()).source, .reports)
    }

    func testAChoiceSurvivesARefreshAndAProjectChoiceLetsItGo() async throws {
        let state = state()
        let (index, board) = try LibraryFixtures.mixed()
        state.choose(plan: index.rows[1])
        await state.loadPlans { index }
        state.refresh()
        XCTAssertEqual(state.chosenPlan?.path, index.rows[1].path)
        state.narrow(to: ["magpie"])
        XCTAssertNil(state.chosenPlan)
        XCTAssertFalse(board.cards.isEmpty)
    }

    func testArrowsWalkTheDrawnOrder() throws {
        let state = state()
        let (index, board) = try LibraryFixtures.mixed()
        let order = LibraryPlanList.make(index: index, board: board, scope: [], query: "",
                                         source: .plans, expanded: []).order
        state.walk(step: 1, plans: order, reports: [])
        XCTAssertEqual(state.chosenPlan?.path, order[0].path)
        state.walk(step: 1, plans: order, reports: [])
        XCTAssertEqual(state.chosenPlan?.path, order[1].path)
        state.show(.reports)
        state.walk(step: -1, plans: order, reports: ["/a", "/b"])
        XCTAssertEqual(state.chosenReport, "/b")
    }

    func testAFailedReadKeepsTheListAndSaysSo() async throws {
        let state = state()
        let (index, _) = try LibraryFixtures.mixed()
        await state.loadPlans { index }
        XCTAssertFalse(state.freshness.failed)
        await state.loadPlans { nil }
        XCTAssertEqual(state.plans.value, index)
        XCTAssertTrue(state.freshness.failed)
        XCTAssertNotNil(state.freshness.readAt)
    }

    func testTypingFiltersTheReportsToo() {
        let state = state(.reports)
        state.search.text = "zebra"
        XCTAssertEqual(state.reports.search, "zebra")
        XCTAssertEqual(state.bodyKey, "zebra")
    }

    func testUndoSendsNothing() async throws {
        let state = state()
        let sent = Sent()
        let card = try XCTUnwrap(try waiting().cards.first)
        state.approve(card: card, digest: "abc", board: { [board = try waiting()] in board },
                      send: { id, _, _ in
            sent.calls.append([id])
            return ActionResult(ok: true, detail: "")
        })
        state.presses.undo()
        state.presses.flush()
        await LibraryFixtures.drain()
        XCTAssertTrue(sent.calls.isEmpty)
        XCTAssertFalse(state.isApproved(card, digest: "abc"))
    }

    func testAReportTheReaderLeftIsDropped() async throws {
        let state = state(.reports)
        let late = try LibraryFixtures.reportBody("/a", verdict: "late", follow: [])
        state.choose(report: "/a")
        await state.loadReport { _ in
            state.choose(report: "/b")
            return late
        }
        XCTAssertNil(state.report.value)
        XCTAssertEqual(state.chosenReport, "/b")
    }

    func testANewOrderKeepsTheChoice() throws {
        let state = state(.reports)
        state.choose(report: "/a")
        state.walk(step: 1, plans: [], reports: ["/b", "/a", "/c"])
        XCTAssertEqual(state.chosenReport, "/c")
    }

    func testAShortNeedleAsksNothing() async {
        let state = state(.reports)
        state.search.text = "z"
        var asked = 0
        await state.loadHits { _ in asked += 1; return nil }
        XCTAssertEqual(asked, 0)
    }

    // MARK: notes and rules

    private let note = NoteID(root: "/w", key: "users")

    private func knowledge() async -> LibraryState {
        let state = state(.knowledge)
        await state.loadNotes(["/w"]) {
            LibraryFixtures.notes($0, [("purpose", "Rain."), ("users", "Walkers.")])
        }
        return state
    }

    func testAProjectNamedFromElsewhereStandsInTheSearchFieldAlone() {
        let state = state(.plans)
        state.open(.rules, project: LibraryProject(root: "/w", name: "magpie"), via: "settings")
        XCTAssertEqual(state.source, .rules)
        XCTAssertEqual(state.chosenRules, "/w")
        XCTAssertEqual(state.search.tokens.map(\.words), ["magpie"])
        XCTAssertEqual(LibraryActions(state: state, client: DaemonClient())
            .narrowed(["pocket-weather"]), ["magpie"])
        state.clearSearch()
        XCTAssertNil(state.project)
    }

    func testANotePressIsHeldAndUndoSendsNothing() async {
        let state = await knowledge()
        var sent: [String] = []
        let send: LibraryState.SendNote = { sent.append($0.key); return ActionResult(ok: true, detail: "") }
        state.press(.confirm, note: note, title: "users", send: send)
        state.presses.undo()
        await LibraryFixtures.drain()
        XCTAssertEqual(sent, [])
        state.press(.confirm, note: note, title: "users", send: send)
        // Archiving is another press: the first goes at once.
        state.press(.archive, note: note, title: "users", send: send)
        await LibraryFixtures.drain()
        XCTAssertEqual(sent, ["users"])
        XCTAssertEqual(state.kept[note], .confirm, "said only after the reply")
        state.presses.undo()
    }

    func testAPressForANoteThatIsGoneSendsNothingAndSaysSo() async {
        let state = await knowledge()
        var sent = 0
        state.press(.archive, note: note, title: "users") { _ in
            sent += 1
            return ActionResult(ok: true, detail: "")
        }
        await state.loadNotes(["/w"]) { LibraryFixtures.notes($0, [("purpose", "Rain.")]) }
        state.presses.flush()
        await LibraryFixtures.drain()
        XCTAssertEqual(sent, 0)
        XCTAssertEqual(state.refusals[note.id], LibraryState.noteGone)
    }

    func testARefusedSaveKeepsEveryWordAndEscapeKeepsTheDraft() async {
        let state = await knowledge()
        state.edit(note)
        state.drafts[note]?.answer = "Hikers."
        state.save(note) { _, _ in ActionResult(ok: false, detail: "The store is busy.") }
        await LibraryFixtures.drain()
        XCTAssertEqual(state.drafts[note]?.answer, "Hikers.")
        XCTAssertEqual(state.editing, note)
        XCTAssertEqual(state.refusals[note.id], "The store is busy.")
        state.leaveEdit()
        XCTAssertNil(state.editing)
        XCTAssertEqual(state.drafts[note]?.answer, "Hikers.")
        state.edit(note)
        state.save(note) { _, _ in ActionResult(ok: true, detail: "") }
        await LibraryFixtures.drain()
        XCTAssertNil(state.drafts[note])
        XCTAssertNil(state.editing)
    }

    func testOneProjectsFailedReadKeepsTheOthers() async {
        let state = state(.knowledge)
        await state.loadNotes(["/a", "/b"]) { root in
            root == "/a" ? nil : LibraryFixtures.notes(root, [("purpose", "Rain.")])
        }
        XCTAssertEqual(state.notes["/a"]?.state,
                       .failed(reason: KnowledgeReport.fetchFailedLine))
        XCTAssertEqual(state.notes["/b"]?.value?.entries.count, 1)
        XCTAssertTrue(state.freshness.failed)
    }

    func testAskingForAChecksTwiceIsOneCard() async throws {
        let state = state(.rules)
        let project = LibraryProject(root: "/w", name: "magpie")
        await state.loadRules("/w") { LibraryFixtures.rules($0, words: 24) }
        let card = try XCTUnwrap(HardRulesAsk(state.rules["/w"]?.value ?? HardRulesReport(),
                                              project: project))
        XCTAssertEqual(card.title, "Add checks for 24 rules that are only in words")
        XCTAssertEqual(card.notes.components(separatedBy: "\n- ").count - 1, 20)
        XCTAssertTrue(card.notes.contains("4 more left out."))
        XCTAssertLessThan(card.notes.count, 8_000)
        var tokens: [String] = []
        for _ in 0..<2 {
            state.ask(project) { card, _ in
                tokens.append(card.token)
                return ActionResult(ok: true, detail: "")
            }
            state.presses.flush()
            await LibraryFixtures.drain()
        }
        XCTAssertEqual(Set(tokens), [card.token])
        XCTAssertTrue(state.asked.contains(card.token))
        let other = HardRulesAsk(try XCTUnwrap(LibraryFixtures.rules("/w", words: 23)),
                                 project: project)
        XCTAssertNotEqual(other?.token, card.token)
    }
}
