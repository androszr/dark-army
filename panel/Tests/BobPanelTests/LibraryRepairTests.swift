import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// Escape, re-reading, narrowing, empty projects, the unchecked mark, the
/// covered ⌘↩ and the plan count, on made-up data. No client is started.
@MainActor
final class LibraryRepairTests: XCTestCase {
    private typealias F = LibraryFixtures

    private var originalRoot: URL!
    private var tempRoot: URL!
    private var window: DemoWindow!

    override func setUp() async throws {
        _ = NSApplication.shared
        originalRoot = PanelPlacement.root
        tempRoot = try F.folder()
        PanelPlacement.root = tempRoot
    }

    override func tearDown() async throws {
        window?.close()
        window = nil
        DemoWindow.stopAccessibility()
        PanelPlacement.root = originalRoot
        try? FileManager.default.removeItem(at: tempRoot)
    }

    private func state(_ source: LibrarySource = .plans) -> LibraryState {
        LibraryState(source: source, presses: F.presses())
    }

    // MARK: Escape, one intent for each press

    private func mount(_ place: WindowPlace, board: BoardState,
                       library: LibraryState) throws -> KeyRouter {
        let client = try crowdedClient()
        let keys = KeyRouter()
        let nav = WindowNav()
        nav.go(place)
        window = DemoWindow(size: NSSize(width: 1_280, height: 800)) {
            PanelView(client: client, keys: keys, board: board, nav: nav,
                      library: library)
        }
        window.settle(0.4)
        return keys
    }

    private func escape(_ keys: KeyRouter) {
        keys.escapeText()
        window.settle(0.3)
    }

    func testEscapeEndsTypingThenClearsTheLibrarySearch() throws {
        let library = state()
        let keys = try mount(.library, board: BoardState(), library: library)
        library.search.text = "zebra"
        keys.editing = true
        window.settle(0.3)

        escape(keys)
        XCTAssertFalse(keys.editing)
        XCTAssertEqual(library.query, "zebra")
        XCTAssertTrue(keys.filterActive)

        escape(keys)
        XCTAssertEqual(library.query, "")
        XCTAssertFalse(keys.filterActive)
        XCTAssertEqual(RailLayout.escapeRung(editing: keys.editing,
                                             filterActive: keys.filterActive), .back)
    }

    func testEscapeEndsTypingThenClearsTheBoardSearch() throws {
        let board = BoardState()
        let keys = try mount(.board, board: board, library: state())
        board.query = "zebra"
        keys.editing = true

        escape(keys)
        XCTAssertFalse(keys.editing)
        XCTAssertEqual(board.query, "zebra")

        escape(keys)
        XCTAssertEqual(board.query, "")
    }

    // MARK: reading again

    func testARewrittenPlanIsReadAgainAndAGoneOneKeepsItsText() async throws {
        let file = tempRoot.appendingPathComponent("a.md")
        try "# One\n\nFirst.\n".write(to: file, atomically: true, encoding: .utf8)
        let state = state()
        let row: PlanRow = try F.decode(F.row(file.path, title: "One", project: "magpie",
                                              day: "2026-12-20", root: tempRoot.path))
        state.choose(plan: row)
        await state.loadPlanDocument()
        let first = try XCTUnwrap(state.planDocument.value)

        try "# One\n\nSecond.\n".write(to: file, atomically: true, encoding: .utf8)
        state.refresh()
        XCTAssertEqual(state.planDocument.value, first)
        await state.loadPlanDocument()
        let second = try XCTUnwrap(state.planDocument.value)
        XCTAssertNotEqual(second.digest, first.digest)
        XCTAssertTrue(second.body.contains("Second."))

        try FileManager.default.removeItem(at: file)
        await state.loadPlanDocument()
        XCTAssertEqual(state.planDocument.value, second)
    }

    func testARefusedApprovalReadsThePlanAgain() async throws {
        let state = state()
        let board = try F.board([F.card("c1", title: "Ship it", project: "magpie",
                                        root: "/w", plan: "/w/a.md")])
        let card = try XCTUnwrap(board.cards.first)
        state.approve(card: card, digest: "abc", board: { board }, send: { _, _, _ in
            ActionResult(ok: false, detail: "The plan changed.")
        })
        state.presses.flush()
        await F.drain()
        XCTAssertEqual(state.reload, 1)
    }

    func testTheChosenRowFollowsTheListAndAClick() throws {
        let state = state()
        let bare: PlanRow = try F.decode(F.row("/w/a.md", title: "A", project: "magpie",
                                               day: "2026-12-20"))
        var carded = bare
        carded.cardId = "c1"
        let board = try F.board([F.card("c1", title: "A", project: "magpie", root: "/w",
                                        plan: "/w/a.md")])
        state.choose(plan: bare)
        state.keep(carded, board: board)
        XCTAssertEqual(state.chosenPlan?.cardId, "c1")

        state.choose(plan: bare)
        state.choose(plan: carded)
        XCTAssertEqual(state.chosenPlan?.cardId, "c1")
    }

    func testASharedPlanKeepsTheCardItWasOpenedFor() throws {
        let state = state()
        var held: PlanRow = try F.decode(F.row("/w/a.md", title: "A", project: "magpie",
                                               day: "2026-12-20", card: "c1"))
        let board = try F.board([
            F.card("c1", title: "A", project: "magpie", root: "/w", plan: "/w/a.md",
                   extra: ["plan_approved": "abc"]),
            F.card("c2", title: "B", project: "magpie", root: "/w", plan: "/w/a.md",
                   column: "done"),
        ])
        XCTAssertEqual(board.cards.map { "\($0.id) \($0.column) \(LibraryRules.waits($0))" },
                       ["c1 backlog false", "c2 done false"])
        state.choose(plan: held)
        XCTAssertEqual(state.chosenPlan?.cardId, "c1")
        held.cardId = "c2"
        state.keep(held, board: board)
        XCTAssertEqual(state.chosenPlan?.cardId, "c1")
    }

    // MARK: the page

    private final class Scope: ObservableObject {
        @Published var projects: Set<String> = []
    }

    private struct Page: View {
        @ObservedObject var scope: Scope
        let state: LibraryState
        let client: DaemonClient

        var body: some View {
            LibraryView(state: state, client: client, scope: scope.projects, reads: false)
        }
    }

    private func page(_ state: LibraryState, client: DaemonClient) -> Scope {
        let scope = Scope()
        window = DemoWindow(size: NSSize(width: 1_200, height: 800)) {
            Page(scope: scope, state: state, client: client)
        }
        window.settle(0.6)
        return scope
    }

    private func narrow(_ scope: Scope, to projects: Set<String>) {
        scope.projects = projects
        window.settle(0.6)
    }

    func testNarrowingChoosesTheFirstRowAgainAndAnEmptyProjectSaysSo() async throws {
        let (index, board) = try F.mixed()
        let client = DaemonClient()
        client.snapshot.board = board
        let state = state()
        await state.loadPlans { index }
        state.choose(plan: index.rows[1])
        let scope = page(state, client: client)

        narrow(scope, to: ["magpie"])
        XCTAssertEqual(state.chosenPlan?.project, "magpie")

        narrow(scope, to: ["nobody"])
        XCTAssertNil(state.chosenPlan)
        XCTAssertTrue(window.labels().contains("No plans yet"), "\(window.labels())")
    }

    func testAProjectWithoutReportsSaysSoAndAFailedCheckShows() async throws {
        var row = F.report("/w/r.md", question: "Why?", verdict: "Cold cache.")
        row["checked"] = false
        let index = try F.reports([row])
        let state = state(.reports)
        await state.loadReports { index }
        let scope = page(state, client: DaemonClient())
        XCTAssertTrue(state.reports.lines(sortRaw: "").first?.unchecked == true)
        XCTAssertTrue(window.labels().contains("shape check"), "\(window.labels())")

        narrow(scope, to: ["nobody"])
        XCTAssertTrue(window.labels().contains("Nothing written down yet"),
                      "\(window.labels())")
    }

    func testTwoCardsOnOnePlanCountOnce() throws {
        let board = try F.board([
            F.card("c1", title: "A", project: "magpie", root: "/w", plan: "/w/a.md"),
            F.card("c2", title: "B", project: "magpie", root: "/w", plan: "/w/a.md"),
        ])
        XCTAssertEqual(LibraryRules.waitingRows([], board: board, truncated: true).count, 1)
    }

    func testACoveredPageKeepsItsButtonFromTheKey() {
        var commands = WindowCommandState(pageKeys: true)
        XCTAssertTrue(commands.enabled(.mainPress))
        commands.pageCovered = true
        XCTAssertFalse(commands.enabled(.mainPress))
        XCTAssertTrue(commands.enabled(.refresh))
    }
}
