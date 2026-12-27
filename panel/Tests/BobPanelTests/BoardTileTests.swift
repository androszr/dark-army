import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The board's tile, drawn off screen: every state's words, three lines at
/// most, no Done on a card being worked on, and nothing wider than a narrow
/// board at the largest text size.
@MainActor
final class BoardTileTests: XCTestCase {
    override func tearDown() async throws { DemoWindow.stopAccessibility() }

    static func card(_ id: String = "t", _ column: String = "backlog",
                     _ change: (inout BoardCard) -> Void = { _ in }) -> BoardCard {
        var card = BoardCard()
        card.id = id
        card.column = column
        card.title = "Tidy the sample garden list"
        card.project = "alpha"
        card.tool = "claude"
        change(&card)
        return card
    }

    static func chrome() -> BoardChrome {
        var board = Board()
        board.dispatchEnabled = true
        board.tools = ["claude"]
        return BoardChrome(board)
    }

    static func reading(_ kind: CardStateKind, tone: CardStateTone = .plain,
                        short: String? = nil, detail: String = "",
                        progress: Double? = nil, timeLeft: String = "") -> CardStateReading {
        CardStateReading(kind: kind, headline: short ?? kind.rawValue,
                         short: short ?? "State \(kind.rawValue)", detail: detail,
                         tone: tone, progress: progress, timeLeft: timeLeft,
                         waitsOnPerson: tone == .needsYou)
    }

    private func facts(_ card: BoardCard, press: LookPresses.Press? = nil) -> BoardTileFacts {
        let state = BoardState()
        state.projectFilter = []
        state.query = ""
        return BoardTileFacts(card: card, state: state, chrome: Self.chrome(), press: press)
    }

    private func view(_ card: BoardCard, _ facts: BoardTileFacts,
                      face: BoardRowDensity.Face = .tile) -> BoardCardView {
        BoardCardView(client: DaemonClient(), state: BoardState(), facts: facts,
                      card: card, chrome: Self.chrome(), face: face)
    }

    private func height(_ view: BoardCardView, width: CGFloat) -> NSSize {
        _ = NSApplication.shared
        return NSHostingController(rootView: view.frame(width: width))
            .sizeThatFits(in: NSSize(width: width, height: 2_000))
    }

    func testEveryStateDrawsItsWords() {
        _ = NSApplication.shared
        for kind in CardStateKind.allCases {
            let card = Self.card()
            var facts = facts(card)
            facts.reading = Self.reading(kind)
            let window = DemoWindow(size: NSSize(width: 300, height: 180)) {
                self.view(card, facts).padding(12)
            }
            window.settle(0.1)
            let labels = window.labels()
            XCTAssertTrue(labels.contains(card.title), "\(kind): \(labels)")
            XCTAssertTrue(labels.contains("State \(kind.rawValue)"), "\(kind): \(labels)")
            window.close()
        }
    }

    func testATileIsAtMostThreeLinesHoweverMuchTheCardCarries() {
        let card = Self.card("t", "in_progress") {
            $0.title = String(repeating: "a long title word ", count: 8)
            $0.summary = String(repeating: "summary ", count: 60)
            $0.dependencyLine = "Waits for: another card"
            $0.goalLine = "A goal line"
            $0.worktreeNote = "A folder note"
        }
        var full = facts(card)
        full.reading = Self.reading(.needsAnswer, tone: .needsYou,
                                    detail: "Waiting 12 minutes. The work is paused.",
                                    progress: 0.5, timeLeft: "About 5 minutes left")
        // Coral line, two title lines, the bar and the state row.
        XCTAssertLessThan(height(view(card, full), width: 280).height, 150)
        var bare = facts(card)
        bare.reading = Self.reading(.idea)
        XCTAssertLessThan(height(view(card, bare), width: 280).height, 110)
    }

    func testNoButtonOnACardBeingWorkedOnAndNoneWhileAPressIsHeld() {
        let working = Self.card("t", "in_progress") {
            $0.linkState = "live"; $0.sessionId = "s"; $0.beingWorked = true
        }
        XCTAssertNil(facts(working).verb)
        let card = Self.card("t") { $0.planPath = "/p/plan.md" }
        XCTAssertEqual(facts(card).verb, .start)
        let press = LookPresses.Press(id: "card:t:start", words: "Starting", since: Date())
        let held = facts(card, press: press)
        XCTAssertNil(held.verb)
        XCTAssertEqual(held.held, press)
        let other = Self.card("u") { $0.planPath = "/p/plan.md" }
        XCTAssertEqual(facts(other, press: press), facts(other),
                       "one card's held press redraws that card alone")
    }

    func testNothingIsWiderThanANarrowBoardAtTheLargestText() {
        let largest = PanelScale.factor(PanelScale.steps.last?.percent ?? 100)
        let width = (420 / largest).rounded(.down) - 24
        let card = Self.card("t", "backlog") {
            $0.title = String(repeating: "Long ", count: 16)
            $0.project = "a-very-long-project-name-that-never-ends"
            $0.planPath = "/p/plan.md"
        }
        var one = facts(card)
        one.reading = Self.reading(.inLine, short: "Waits for a card with a long name",
                                   timeLeft: "About 45 minutes left")
        one.refusal = String(repeating: "a long refusal ", count: 8)
        one.offersRetry = true
        for face in [BoardRowDensity.Face.tile, .line] {
            let size = height(view(card, one, face: face), width: width)
            XCTAssertLessThanOrEqual(size.width, width + 0.5, "\(face)")
        }
    }

    func testTheBoardDrawsTheDemoDaysCards() throws {
        _ = NSApplication.shared
        let client = DaemonClient()
        client.snapshot = try madeUpSnapshot()
        let state = BoardState()
        state.projectFilter = []
        state.query = ""
        state.compactCards = false
        let window = DemoWindow(size: NSSize(width: 1100, height: 800)) {
            BoardView(client: client, state: state).background(Look.canvas)
        }
        window.settle(0.6)
        defer { window.close() }
        let labels = window.labels()
        let shown = client.snapshot.board.cards.filter { $0.column == "in_progress" }
        XCTAssertFalse(shown.isEmpty)
        for card in shown.prefix(2) {
            XCTAssertTrue(labels.contains(card.title), labels)
        }
    }
}
