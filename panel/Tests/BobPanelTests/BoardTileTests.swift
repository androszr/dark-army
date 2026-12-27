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
                      face: BoardRowDensity.Face = .tile, hover: Bool = false) -> BoardCardView {
        BoardCardView(client: DaemonClient(), state: BoardState(), facts: facts,
                      card: card, chrome: Self.chrome(), face: face, drawsHover: hover)
    }

    private final class Frames { var values: [String: CGRect] = [:] }

    /// Where a one-line card draws its title and its state.
    private func line(_ card: BoardCard, _ facts: BoardTileFacts, width: CGFloat,
                      hover: Bool = false) throws
    -> (title: CGRect, state: CGRect, project: CGFloat, needs: CGFloat) {
        _ = NSApplication.shared
        let frames = Frames()
        let window = DemoWindow(size: NSSize(width: width, height: 60)) {
            self.view(card, facts, face: .line, hover: hover)
                .coordinateSpace(name: BoardView.scrollSpace)
                .environment(\.boardFrameReport) { key, frame in frames.values[key] = frame }
        }
        defer { window.close() }
        window.settle(0.05)
        return (try XCTUnwrap(frames.values["title:t"]), try XCTUnwrap(frames.values["state:t"]),
                frames.values["project:t"]?.width ?? 0, frames.values["needs:t"]?.width ?? 0)
    }

    private static let long = String(repeating: "Halve the made-up garden tests ", count: 8)

    /// No title is cut beside empty room, no state either, and a score costs
    /// neither of them a point. A text's whole width is its own in a very
    /// wide row.
    func testALineCutsNothingBesideEmptyRoom() throws {
        let samples: [(title: String, state: String)] = [
            (Self.long, "Waits"), ("Tidy up", "Waits for " + Self.long), (Self.long, Self.long)]
        for sample in samples {
            for project in [true, false] {
                var card = Self.card { $0.title = sample.title }
                var one = facts(card)
                one.reading = Self.reading(.waitsForCard, short: sample.state)
                one.showsProjectChip = project
                let whole = try line(card, one, width: 5000)
                for width in [CGFloat(420), 700, 1000, 1400] {
                    let at = "\(sample.state.prefix(9)) \(project) \(width)"
                    card.priority = ""
                    let drawn = try line(card, one, width: width)
                    card.priority = "100"
                    let scored = try line(card, one, width: width)
                    XCTAssertEqual(scored.title, drawn.title, at)
                    XCTAssertEqual(scored.state, drawn.state, at)
                    if project {
                        // The name whole, or the two letters alone.
                        XCTAssertEqual(drawn.project, width < 500 ? 22 : 130, accuracy: 0.5, at)
                    }
                    let end = width - 6 - BoardCardView.verbColumn - 8 - BoardCardView.hoverSlot - 8
                    if drawn.title.width < whole.title.width - 1 {
                        XCTAssertLessThanOrEqual(end - drawn.state.minX,
                                                 max(112, drawn.state.width + 24) + 0.5, at)
                    }
                    if drawn.state.width < whole.state.width - 1 {
                        let used = drawn.title.maxX + (project ? drawn.project + 8 : 0)
                        XCTAssertLessThanOrEqual(drawn.state.minX - used, 24, at)
                    }
                }
            }
        }
        // What a card needs is said whole after the hand, or the hand is alone.
        for title in [Self.long, "Tidy up"] {
            let card = Self.card { $0.title = title }
            var one = facts(card)
            one.reading = Self.reading(.needsAnswer, tone: .needsYou,
                                       short: "Waiting for your answer", detail: "Waiting 12 minutes.")
            let whole = try line(card, one, width: 5000).needs
            XCTAssertGreaterThan(whole, 100)
            for width in [CGFloat(420), 700, 1000, 1400] {
                let drawn = try line(card, one, width: width).needs
                XCTAssertTrue(drawn < 24 || abs(drawn - whole) < 0.5, "\(width): \(drawn)")
                if width == 420 { XCTAssertLessThan(drawn, 24) }
                if width == 1400 { XCTAssertEqual(drawn, whole, accuracy: 0.5) }
            }
        }
    }

    /// Short states start at one place down the list, the pointer moves
    /// nothing, and a held press's countdown is whole.
    func testShortStatesStandInOneColumnAndThePointerMovesNothing() throws {
        let card = Self.card { $0.title = Self.long; $0.priority = "97" }
        var one = facts(card)
        var starts: [CGFloat] = []
        for word in ["Waits", "Idea", "Ready to start", "Ready to merge", "Checking the work"] {
            one.reading = Self.reading(.idea, short: word)
            let still = try line(card, one, width: 1000)
            let under = try line(card, one, width: 1000, hover: true)
            XCTAssertEqual(still.title, under.title, word)
            XCTAssertEqual(still.state, under.state, word)
            starts.append(still.state.minX)
        }
        XCTAssertLessThanOrEqual(starts.max()! - starts.min()!, 0.5, "\(starts)")
        let press = LookPresses.Press(id: "card:t:start", words: "Starting",
                                      since: Date())
        let held = facts(card, press: press)
        let whole = try line(card, held, width: 5000).state.width
        for width in [CGFloat(216), 420, 700, 1000] {
            XCTAssertEqual(try line(card, held, width: width).state.width, whole, accuracy: 0.5)
        }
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

    /// A branch with no card is a card's line high, and its question, run and
    /// refusal are readable under it, in a narrow board too.
    func testABranchWithNoCardIsOneCardLine() {
        _ = NSApplication.shared
        var branch = DeployBranch()
        branch.name = "idea/a-made-up-branch"
        branch.subject = Self.long
        branch.ahead = 3
        branch.sha = "abcdef012345"
        func line(armed: Bool = false, run: String? = nil, refusal: String = "")
        -> DeployBranchLine {
            DeployBranchLine(branch: branch, offered: true, armed: armed, sending: false,
                             run: run, runInk: Look.warning,
                             notes: .constant(["k": refusal]), noteKey: "k",
                             arm: {}, merge: {}, cancel: {})
        }
        let card = Self.card { $0.title = Self.long }
        let plain = facts(card)
        for width in [CGFloat(216), 420, 1000] {
            let high = NSHostingController(rootView: line().frame(width: width))
                .sizeThatFits(in: NSSize(width: width, height: 500)).height
            XCTAssertEqual(high, height(view(card, plain, face: .line), width: width).height)
            let window = DemoWindow(size: NSSize(width: width, height: 200)) {
                line(armed: true, run: "Reviewing the branch…", refusal: "No places are free.")
            }
            defer { window.close() }
            window.settle(0.1)
            let labels = window.words()
            for words in ["abcdef0", "3 commits", "Review, fix and merge?", "Cancel",
                          "Reviewing the branch…", "No places are free."] {
                XCTAssertTrue(labels.contains(words), "\(width) \(words): \(labels)")
            }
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
