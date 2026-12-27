import AppKit
import SwiftUI
import SwiftTerm
import XCTest
@testable import BobPanel

/// A real terminal view with fixed words, no connection and a still caret.
struct StillTerminal: NSViewRepresentable {
    let text: String
    var typing = false

    func makeNSView(context: Context) -> PaneTerminalView {
        let view = PaneTerminalView(frame: .zero)
        TerminalLook.apply(to: view)
        view.feed(text: (typing ? "\u{1b}[2 q" : "\u{1b}[?25l")
            + text.replacingOccurrences(of: "\n", with: "\r\n"))
        return view
    }

    func updateNSView(_ view: PaneTerminalView, context: Context) {}
}

/// What stands over the output and what does not move it. Sizes and words are
/// literals here on purpose.
@MainActor
final class TerminalFrameTests: XCTestCase {
    private var window: DemoWindow!

    override func setUp() async throws { _ = NSApplication.shared }

    override func tearDown() async throws {
        window?.close()
        window = nil
        DemoWindow.stopAccessibility()
    }

    private final class Uses: ObservableObject {
        @Published var count = 0
        @Published var caret = false
        @Published var ask: Ask?
    }

    private struct Host: View {
        @ObservedObject var uses: Uses
        var link: TerminalFrameFacts.Link = .live
        var onClose: (() -> Void)?
        var onReport: (() -> Void)?
        let presses: AskPresses

        var body: some View {
            TerminalFrameView(facts: TerminalFrameFacts(name: "Ledger", project: "trailhead-api",
                                                    link: link),
                          caret: uses.caret, uses: uses.count, ask: uses.ask,
                          onClose: onClose, onReport: onReport, presses: presses) {
                StillTerminal(text: "> Add a migration")
            }
        }
    }

    private func question(_ client: DaemonClient) throws -> Ask {
        var agent = Agent.stub(sessionId: "s1")
        agent.nickname = "Ledger"
        agent.ownTerminal = true
        agent.canType = true
        var asked = AgentQuestion()
        asked.text = "Which name stays?"
        asked.options = ["Keep the old one", "Take the new one"]
        asked.id = "q1"
        agent.questions = [asked]
        var snap = Snapshot()
        snap.generatedAt = 1
        snap.agents.waiting = [agent]
        client.apply(snap, normalized: "one", via: "test")
        return try XCTUnwrap(AskModel.ask(session: "s1", in: client.snapshot))
    }

    private func terminal() throws -> PaneTerminalView {
        func find(_ view: NSView) -> PaneTerminalView? {
            if let hit = view as? PaneTerminalView { return hit }
            for sub in view.subviews { if let hit = find(sub) { return hit } }
            return nil
        }
        return try XCTUnwrap(find(window.host))
    }

    private func top(_ view: NSView) -> CGFloat {
        let frame = view.convert(view.bounds, to: nil)
        return window.size.height - frame.maxY
    }

    private func mount(size: NSSize = NSSize(width: 960, height: 600), _ uses: Uses,
                       link: TerminalFrameFacts.Link = .live, onClose: (() -> Void)? = nil,
                       onReport: (() -> Void)? = nil) {
        window = DemoWindow(size: size) {
            Host(uses: uses, link: link, onClose: onClose, onReport: onReport,
                 presses: AskPresses.shared)
        }
        window.settle(0.6)
    }

    func testTheFirstLineSitsRightUnderTheTabs() throws {
        XCTAssertEqual(TerminalFrameView<EmptyView>.topInset, 64)
        let client = DaemonClient()
        let ask = try question(client)
        for asked in [ask, nil] {
            let uses = Uses()
            uses.ask = asked
            let entry = TerminalTabs.Entry(sessionId: "s1", project: "trailhead-api",
                                           cardTitle: "Closures", nickname: "Ledger",
                                           bucket: "waiting", startedAt: 1)
            window = DemoWindow(size: NSSize(width: 960, height: 600)) {
                TerminalsPane(
                    entries: [entry], session: .constant("s1"), showGit: .constant(false),
                    missionShown: false, tabDesk: TerminalTabDesk(),
                    tabItem: { TerminalTabItem(id: $0.sessionId, slug: "vex", face: .needsYou,
                                               mark: .waiting, label: "Ledger", who: "Ledger",
                                               spoken: "Ledger") },
                    arrival: .constant(nil), gitRoots: [:], client: client,
                    mission: { EmptyView() }) { _ in
                        Host(uses: uses, presses: AskPresses.shared)
                    }
            }
            window.settle(0.6)
            XCTAssertLessThanOrEqual(top(try terminal()), 64)
            window.close()
        }
    }

    func testTheQuestionMovesNothingAndStepsAsideForAPress() throws {
        let uses = Uses()
        mount(uses)
        let before = try terminal().frame.size
        uses.ask = try question(DaemonClient())
        window.settle(0.5)
        XCTAssertEqual(try terminal().frame.size, before)
        XCTAssertTrue(window.words().contains("Which name stays?"))
        // The pane taking the caret by itself folds nothing.
        uses.caret = true
        window.settle(0.3)
        XCTAssertTrue(window.words().contains("Which name stays?"))
        // A press or a typed key does.
        uses.count += 1
        window.settle(0.5)
        XCTAssertFalse(window.words().contains("Which name stays?"))
        XCTAssertEqual(try terminal().frame.size, before)
        XCTAssertTrue(window.press { $0.contains("Answer here") })
        window.settle(0.5)
        XCTAssertTrue(window.words().contains("Which name stays?"))
    }

    func testTheBarsSize() {
        XCTAssertEqual(TerminalAskBar.widest, 720)
        XCTAssertEqual(TerminalAskBar.side, 18)
        XCTAssertEqual(TerminalAskBar.foot, 12)
        // Its words, then at most 60 % of the terminal with its own edges.
        XCTAssertEqual(TerminalAskBar.height(measured: 90, room: 500), 90)
        XCTAssertEqual(TerminalAskBar.height(measured: 900, room: 500), 258)
    }

    func testAPressInTheTerminalIsAUse() throws {
        let view = PaneTerminalView(frame: NSRect(x: 0, y: 0, width: 200, height: 100))
        var uses = 0
        view.onPress = { uses += 1 }
        let press = try XCTUnwrap(NSEvent.mouseEvent(
            with: .leftMouseDown, location: .zero, modifierFlags: [], timestamp: 0,
            windowNumber: 0, context: nil, eventNumber: 0, clickCount: 1, pressure: 1))
        view.mouseDown(with: press)
        XCTAssertEqual(uses, 1)
    }

    func testTheEndedRowOffersWhatTheHostHas() throws {
        var closed = 0
        mount(Uses(), link: .ended, onClose: { closed += 1 })
        XCTAssertTrue(window.words().contains("Ended"))
        XCTAssertFalse(window.words().contains("Open the report"))
        XCTAssertTrue(window.press { $0.contains("Close terminal") })
        XCTAssertEqual(closed, 1)
        window.close()
        mount(Uses(), link: .live, onClose: {}, onReport: {})
        XCTAssertFalse(window.words().contains("Close terminal"), "only once it has ended")
        window.close()
        mount(Uses(), link: .ended, onClose: {}, onReport: {})
        XCTAssertTrue(window.words().contains("Open the report"))
    }

    func testWhatTheLineSays() {
        var facts = TerminalFrameFacts(name: "Ledger", project: "trailhead-api",
                                       card: "Closures", branch: "card/7c21", link: .live)
        XCTAssertEqual(facts.place, "trailhead-api \u{00B7} Closures \u{00B7} card/7c21")
        XCTAssertEqual(facts.said, "")
        facts.link = .reconnecting
        XCTAssertEqual(facts.said, "Reconnecting. The screen repaints when it is back.")
        facts.note = "That session is not hosted here."
        XCTAssertEqual(facts.said, "That session is not hosted here.", "the held refusal wins")
        XCTAssertEqual(TerminalFrameFacts.size(cols: 80, rows: 24, title: ""),
                       "80 \u{00D7} 24 \u{00B7} click to type")
    }

    // MARK: the pages

    private func page(_ project: String? = nil, session: String? = nil, git: Bool = false,
                      scope: Set<String> = [], roots: [String: String] = [:],
                      heard: Bool = true, windowed: Int = 0) -> TerminalsPage {
        TerminalsPage.of(shown: project, session: session, git: git, scope: scope,
                         roots: roots, heard: heard, windowed: windowed)
    }

    func testEachStateHasItsOwnPage() {
        XCTAssertEqual(page("magpie", session: "s1"), .terminal("s1"))
        XCTAssertEqual(page(heard: false), .connecting)
        XCTAssertEqual(page(), .empty(title: "No terminals open", detail: "Start a card, or open "
            + "a terminal in a project. It shows up here as a tab."))
        XCTAssertEqual(page(scope: ["trailhead-api"], roots: ["trailhead-api": "/t"]),
                       .empty(title: "No terminals open in trailhead-api",
                              detail: TerminalsPage.start))
        XCTAssertEqual(page(scope: ["trailhead-api"]), .folder("trailhead-api"))
        XCTAssertEqual(page(windowed: 1), .empty(
            title: "Every open terminal is in its own window",
            detail: "Close a window to bring its tab back here."))
    }

    func testGitFollowsTheShownTabThenTheSidebar() {
        let roots = ["magpie": "/m", "dark-army": "/d"]
        XCTAssertEqual(page("magpie", session: "s1", git: true, scope: ["dark-army"], roots: roots),
                       .git(project: "magpie", root: "/m"))
        XCTAssertEqual(page(git: true, scope: ["dark-army"], roots: roots),
                       .git(project: "dark-army", root: "/d"))
        XCTAssertEqual(page(git: true, roots: roots), .choose)
        XCTAssertEqual(page("cedar", session: "s1", git: true, roots: roots), .folder("cedar"))
    }

    func testAGitThatCouldNotBeReadSaysSo() {
        XCTAssertNil(ProjectGitPane.failure(nil, project: "magpie"), "still reading")
        var answer = ProjectGitPage()
        answer.reason = "Dark Army did not answer."
        let failed = ProjectGitPane.failure(answer, project: "magpie")
        XCTAssertEqual(failed?.title, "Could not read magpie's files")
        XCTAssertEqual(failed?.detail, "Dark Army did not answer.")
        answer.available = true
        XCTAssertNil(ProjectGitPane.failure(answer, project: "magpie"))
    }

    func testTheToolbarsLine() {
        func entry(_ id: String, _ bucket: String) -> TerminalTabs.Entry {
            TerminalTabs.Entry(sessionId: id, project: "magpie", cardTitle: "", nickname: id,
                               bucket: bucket, startedAt: 1)
        }
        let list = [entry("a", "waiting"), entry("b", "running"), entry("c", "waiting")]
        XCTAssertEqual(TerminalsPage.detail(list, windowed: 0, place: "All projects \u{00B7} live",
                                            heard: true),
                       "All projects \u{00B7} 3 open \u{00B7} 2 wait for you")
        XCTAssertEqual(TerminalsPage.detail([list[1]], windowed: 1, place: "magpie", heard: true),
                       "magpie \u{00B7} 1 open \u{00B7} 1 in a window of its own")
        XCTAssertEqual(TerminalsPage.detail([], windowed: 0, place: "All projects", heard: false),
                       "All projects")
    }
}
