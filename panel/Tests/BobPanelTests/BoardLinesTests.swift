import SwiftUI
import XCTest
@testable import BobPanel

/// The lines above the columns, what an empty board says and Ship's side.
@MainActor
final class BoardLinesTests: XCTestCase {
    private func goal(_ id: String, on: Bool = true, column: String = "in_progress") -> BoardCard {
        var card = BoardCard()
        card.id = id
        card.kind = "goal"
        card.goalOn = on
        card.project = "alpha"
        card.column = column
        return card
    }

    func testAGoalThatEndsLetsGoOfTheBoard() {
        let running = [goal("a"), goal("b")]
        XCTAssertEqual(BoardGoalRule.running(running + [goal("c", on: false)]) { _ in true }.map(\.id),
                       ["a", "b"])
        XCTAssertEqual(BoardGoalRule.ordered(running, first: "b").map(\.id), ["b", "a"])
        XCTAssertTrue(BoardGoalRule.ends("a", before: running, now: [goal("a", column: "done")]))
        XCTAssertFalse(BoardGoalRule.ends("a", before: running, now: running))
        XCTAssertFalse(BoardGoalRule.ends("", before: running, now: []))
        XCTAssertEqual(BoardGoalRule.stepWords(done: 2, total: 7), "step 3 of 7")
        XCTAssertEqual(BoardGoalRule.stepWords(done: 7, total: 7), "step 7 of 7")
        XCTAssertEqual(BoardGoalRule.stepWords(done: 0, total: 0), "no steps yet")
    }

    func testTheProjectLineReadsTheQueuesOwnFigures() {
        var board = Board()
        var figures = QueueLine(project: "alpha", queued: 3, queueLimit: 20, taken: 1, places: 4)
        figures.root = "/w/alpha"
        board.queueLines = [figures]
        let facts = BoardProjectFacts.read("alpha", board: board, report: { $0 },
                                           planned: { _ in true })
        XCTAssertEqual(facts.words, "1 working \u{00B7} 3 of 20 queued")
        var waiting = facts
        waiting.figures?.waiting = 5
        XCTAssertEqual(waiting.words, "1 working \u{00B7} 3 of 20 queued \u{00B7} 5 waiting")
        XCTAssertEqual(facts.root, "/w/alpha")
        XCTAssertEqual(facts.planned, 0)
        XCTAssertEqual(facts.report, "/w/alpha")
        XCTAssertEqual(BoardProjectFacts.read("beta", board: board, report: { _ in "" },
                                              planned: { _ in true }).words, "")
    }

    // MARK: - On the real board, off screen

    private static let project = "a-project-name-of-forty-letters-altogether"

    private func plain(_ id: String, _ column: String,
                       _ change: (inout BoardCard) -> Void = { _ in }) -> BoardCard {
        var card = BoardCard()
        card.id = id
        card.title = "Made-up \(id)"
        card.project = Self.project
        card.root = "/sample/one"
        card.column = column
        change(&card)
        return card
    }

    private func board(_ cards: [BoardCard]) -> Board {
        var board = Board()
        board.available = true
        board.dispatchEnabled = true
        board.queueColumnSupported = true
        board.cards = cards
        board.counts = Dictionary(grouping: cards, by: \.column).mapValues(\.count)
        board.parallelChoices = [1, 2, 3]
        var figures = QueueLine(project: Self.project, queued: 0, queueLimit: 20, taken: 0, places: 2)
        figures.root = "/sample/one"
        board.queueLines = [figures]
        board.doneClearToken = String(repeating: "a", count: 64)
        return board
    }

    private func mount(_ shown: Board, width: CGFloat = 1240, steers: Bool = true,
                       says: [String] = [], _ change: (BoardState) -> Void = { _ in })
    -> (window: DemoWindow, client: DaemonClient, state: BoardState) {
        DemoWindow.startAccessibility()
        let client = DaemonClient()
        client.snapshot.board = shown
        let state = BoardState()
        state.projectFilter = []
        state.query = ""
        change(state)
        let window = DemoWindow(size: NSSize(width: width, height: 800)) {
            BoardView(client: client, state: state,
                      onStartProject: steers ? { _ in } : nil,
                      onSetLimit: steers ? { _, _ in } : nil,
                      onSetIsolation: steers ? { _, _ in } : nil)
        }
        // With nothing named, the test waits for what it names itself.
        if says.isEmpty {
            window.comes { true }
        } else {
            window.rest { says.allSatisfy(window.says) }
        }
        return (window, client, state)
    }

    func testTheProjectLineDrawsOnlyTheControlsThatCanAct() {
        let cards = [plain("one", "backlog") { $0.planPath = "/p/plan.md"; $0.isolation = "on" }]
        let controls = ["Agents at once in \(Self.project)", "Separate folders", "Start the 1 planned card"]
        for steers in [true, false] {
            let (window, _, _) = mount(board(cards), steers: steers, says: ["Made-up one"]) {
                $0.projectFilter = [Self.project]
            }
            defer { window.close() }
            let labels = window.labels()
            for control in controls {
                XCTAssertEqual(labels.contains(control), steers, "\(control): \(labels)")
            }
        }
        // Not a repository and nothing planned: neither control is there.
        let (window, _, _) = mount(board([plain("one", "prep")]), says: [controls[0], "Made-up one"]) {
            $0.projectFilter = [Self.project]
        }
        defer { window.close() }
        let labels = window.labels()
        XCTAssertTrue(labels.contains(controls[0]), labels)
        XCTAssertFalse(labels.contains("Separate folders"))
        XCTAssertFalse(labels.contains("Start the "))
    }

    func testTwoGoalsOneInFullAndOneThatEndsLetsGo() {
        let first = plain("first", "in_progress") { $0.kind = "goal"; $0.goalOn = true }
        let second = plain("second", "in_progress") { $0.kind = "goal"; $0.goalOn = true }
        let (window, client, state) = mount(board([first, second, plain("other", "prep")]))
        defer { window.close() }
        // The client was never started, so its figures cannot be read.
        XCTAssertTrue(PumpWait.until {
            window.words().contains("Dark Army could not read this goal.")
        })
        XCTAssertTrue(window.labels().contains("Goal, Made-up first"))
        XCTAssertTrue(window.press { $0 == "Show Made-up second" })
        window.comes { window.says("Goal, Made-up second") }
        XCTAssertTrue(window.labels().contains("Goal, Made-up second"))
        state.setGoal("second")
        var ended = second
        ended.column = "done"
        client.snapshot.board = board([first, ended, plain("other", "prep")])
        XCTAssertTrue(PumpWait.until { state.goalFilter.isEmpty })
    }

    func testTheClearQuestionGoesWhenDoneChanges() {
        let done = board([plain("d", "done")])
        let (window, client, state) = mount(done)
        defer { window.close() }
        state.armClearDone(scope: BulkClearDoneScope(board: done), at: .foot)
        var now = done
        now.cards.append(plain("e", "done"))
        now.counts["done"] = 2
        now.doneClearToken = String(repeating: "b", count: 64)
        client.snapshot.board = now
        XCTAssertTrue(PumpWait.until { state.clearDoneGate == .idle })
        XCTAssertTrue(state.clearDoneRefusal.hasPrefix("Done changed while you were asked."))
    }

    func testWhatAnEmptyBoardAndAnEmptyColumnSay() {
        var none = board([])
        none.counts = ["prep": 0, "backlog": 0, "in_progress": 0, "done": 0]
        let one = board([plain("one", "prep")])
        let cases: [(Board, (BoardState) -> Void, [String], [String])] = [
            (none, { _ in }, ["No cards yet"], ["No ideas waiting"]),
            (one, { $0.query = "nothing says this" }, ["No cards match"], ["Nobody is working"]),
            (one, { $0.projectFilter = ["another"] }, ["Nothing here for this project"], []),
            (one, { _ in }, ["Nobody is working"], ["No cards yet"]),
            // Before the first answer nothing is called empty.
            (Board(), { _ in }, ["Reading the board"], ["No cards yet", "Nobody is working"]),
        ]
        for (shown, change, says, never) in cases {
            let (window, _, _) = mount(shown, says: says, change)
            defer { window.close() }
            let words = window.words() + window.labels()
            for text in says { XCTAssertTrue(words.contains(text), "\(text): \(words)") }
            for text in never { XCTAssertFalse(words.contains(text), "\(text): \(words)") }
        }
    }

    /// The branches no card owns are found from the board: a count while Done
    /// is closed, a line each while it is open, one question before a merge.
    func testBranchesWithNoCardStandAtTheEndOfDone() {
        var shown = board([plain("one", "prep")])
        var project = DeployProject()
        project.root = "/sample/one"
        project.project = Self.project
        project.mergeOffered = true
        project.branches = (1...2).map { n in
            var branch = DeployBranch()
            branch.name = "idea/sample-\(n)"
            branch.sha = "abcdef0\(n)"
            branch.subject = "Mend toy \(n)"
            branch.ahead = n
            return branch
        }
        project.branchesMore = 1
        shown.deploy.available = true
        shown.deploy.projects = [project]
        XCTAssertEqual(BoardShip.branches(shown.deploy) { _ in true }, 3)
        XCTAssertEqual(BoardShip.words(shown.deploy, live: shown.live) { _ in true },
                       "Nothing waiting to go out \u{00B7} 3 branches with no card")
        XCTAssertEqual(BoardShip.branches(shown.deploy) { _ in false }, 0)
        for lines in [false, true] {
            let (window, _, state) = mount(shown, width: 1440) { $0.compactCards = lines }
            defer { window.close() }
            if !state.rowFolded(.done) { state.toggleRowFold(.done) }
            window.comes { window.says("3 branches") }
            XCTAssertTrue(window.says("3 branches"))
            state.toggleRowFold(.done)
            window.comes { window.says("Mend toy 2") }
            let labels = window.labels()
            XCTAssertTrue(labels.contains("Mend toy 1") && labels.contains("Mend toy 2"), labels)
            XCTAssertFalse(labels.contains("Review, fix and merge?"), labels)
            XCTAssertTrue(window.press { $0 == "Review & merge, Mend toy 1" })
            window.comes { window.says("Review, fix and merge?, Mend toy 1") }
            XCTAssertTrue(window.says("Review, fix and merge?, Mend toy 1"))
            // Why a press was turned down outlives Ship; only its × ends it.
            state.shipNotes["/sample/one"] = "The branch could not be sent."
            let refused = { window.says("The branch could not be sent.") }
            state.shipOpen = true
            window.comes(refused)
            state.shipOpen = false
            window.comes { !refused() }
            state.shipOpen = true
            window.comes(refused)
            XCTAssertTrue(refused())
            XCTAssertTrue(window.press { $0 == "Put this away" })
            XCTAssertNil(state.shipNotes["/sample/one"])
        }
    }

    func testShipLiesOverTheColumnsOnlyWhereTheyWouldNotFit() {
        XCTAssertFalse(BoardShip.over(1440))
        XCTAssertTrue(BoardShip.over(960))
        XCTAssertFalse(BoardShip.offered(deploy: DeployGroup(), live: LiveGroup()) { _ in true })
        // Only a card is called merged; files and other commits are not.
        var project = DeployProject()
        project.project = Self.project
        project.changed = 4
        var group = DeployGroup()
        group.available = true
        var live = LiveGroup()
        live.available = true
        live.cards = [LiveCard(id: "l", title: "Made-up live", project: Self.project, deployedAt: 1)]
        func words(_ cards: Int, _ live: LiveGroup = LiveGroup()) -> String {
            project.cards = (0..<cards).map { _ in DeployCard() }
            group.projects = [project]
            return BoardShip.words(group, live: live) { _ in true }
        }
        XCTAssertEqual(words(0), "Other changes, not yet out")
        XCTAssertEqual(words(2), "2 merged, not yet out")
        project.changed = 0
        XCTAssertEqual(words(0, live), "Live this week")
        XCTAssertEqual(words(0), "Nothing waiting to go out")

        // Clearing the last row: its answer is read first, then Ship is
        // closed, so no Escape is lost and it does not open by itself.
        var shown = board([plain("one", "prep")])
        shown.live = live
        let (window, client, state) = mount(shown, width: 1440) { $0.shipOpen = true }
        defer { window.close() }
        state.shipNotes[ShipNote.live] = ""
        client.snapshot.board.live.cards = []
        window.rest { !window.says("Made-up live") }
        XCTAssertTrue(state.shipOpen, "the answer is on its way")
        state.shipNotes[ShipNote.live] = "1 card left Live."
        window.comes { window.says("1 card left Live.") }
        XCTAssertTrue(window.words().contains("1 card left Live."))
        XCTAssertTrue(window.press { $0 == "Put this away" })
        XCTAssertTrue(PumpWait.until { !state.shipOpen })
        client.snapshot.board.live.cards = live.cards
        window.rest()
        XCTAssertFalse(state.shipOpen)
        state.shipOpen = true
        window.comes { window.says("Made-up live") }
        client.snapshot.board.live.cards = []
        XCTAssertTrue(PumpWait.until { !state.shipOpen }, "nothing to say: closed at once")
        XCTAssertEqual(BoardDraftWords.heading(3), "3 drafts \u{2014} closed without saving")
    }

    func testShipBesideTheBoardStaysInsideItsWindow() {
        for width in [960.0, 1100, 1440] {
            final class Box { var left = CGRect.zero; var right = CGRect.zero }
            let box = Box()
            let window = DemoWindow(size: NSSize(width: width, height: 700)) {
                ShipLayout {
                    Color.clear.onGeometryChange(for: CGRect.self) { $0.frame(in: .global) }
                        action: { box.left = $0 }
                    Color.clear.onGeometryChange(for: CGRect.self) { $0.frame(in: .global) }
                        action: { box.right = $0 }
                }
            }
            defer { window.close() }
            PumpWait.quiet(host: window.host) { [box.left, box.right] }
            XCTAssertLessThanOrEqual(box.right.maxX, width + 1)
            XCTAssertEqual(box.right.width, BoardShip.width, accuracy: 1)
            if !BoardShip.over(width) {
                XCTAssertLessThanOrEqual(box.left.maxX, box.right.minX + 1)
            }
        }
    }
}
