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
}
