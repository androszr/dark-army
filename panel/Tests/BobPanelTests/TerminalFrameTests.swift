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

    @MainActor
    private final class Uses: ObservableObject {
        @Published var count = 0
        @Published var caret = false
        @Published var ask: Ask?
        let handle = TerminalHandle()
    }

    /// What a terminal was sent, in place of the stream.
    private final class Sent: NSObject, TerminalViewDelegate {
        var bytes: [UInt8] = []
        func send(source: TerminalView, data: ArraySlice<UInt8>) { bytes += data }
        func sizeChanged(source: TerminalView, newCols: Int, newRows: Int) {}
        func setTerminalTitle(source: TerminalView, title: String) {}
        func hostCurrentDirectoryUpdate(source: TerminalView, directory: String?) {}
        func scrolled(source: TerminalView, position: Double) {}
        func requestOpenLink(source: TerminalView, link: String, params: [String: String]) {}
        func bell(source: TerminalView) {}
        func clipboardCopy(source: TerminalView, content: Data) {}
        func clipboardRead(source: TerminalView) -> Data? { nil }
        func iTermContent(source: TerminalView, content: ArraySlice<UInt8>) {}
        func rangeChanged(source: TerminalView, startY: Int, endY: Int) {}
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
                          onCaret: { uses.handle.take() }, onLetGo: { uses.handle.letGo() },
                          onBack: { uses.handle.back() }, nowhere: { uses.handle.nowhere },
                          onNobody: { uses.handle.nobody($0) },
                          onHold: { uses.handle.hold($0) },
                          onClose: onClose, onReport: onReport, presses: presses) {
                StillTerminal(text: "> Add a migration")
            }
        }
    }

    private func question(_ client: DaemonClient, id: String = "q1") throws -> Ask {
        var agent = Agent.stub(sessionId: "s1")
        agent.nickname = "Ledger"
        agent.ownTerminal = true
        agent.canType = true
        var asked = AgentQuestion()
        asked.text = "Which name stays?"
        asked.options = ["Keep the old one", "Take the new one"]
        asked.id = id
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

    // MARK: whose key it is

    private func press(_ characters: String, code: UInt16) throws -> NSEvent {
        try XCTUnwrap(NSEvent.keyEvent(
            with: .keyDown, location: .zero, modifierFlags: [],
            timestamp: ProcessInfo.processInfo.systemUptime,
            windowNumber: window.window.windowNumber, context: nil, characters: characters,
            charactersIgnoringModifiers: characters, isARepeat: false, keyCode: code))
    }

    /// The question arrives over a terminal that is typed into: it takes no
    /// key, and no key typed there answers it, not even its own.
    func testAKeyForTheTerminalNeverAnswersTheQuestion() throws {
        let uses = Uses()
        mount(uses)
        let view = try terminal()
        let sent = Sent()
        view.terminalDelegate = sent
        uses.handle.view = view
        XCTAssertTrue(window.window.makeFirstResponder(view))
        uses.caret = true
        let ask = try question(DaemonClient())
        uses.ask = ask
        window.settle(0.8)
        XCTAssertTrue(window.words().contains("Which name stays?"))
        XCTAssertTrue(window.window.firstResponder === view, "the bar takes nothing by itself")
        for (characters, code) in [("1", 18), ("o", 31), ("\r", 36), ("\u{1b}", 53)] {
            let event = try press(characters, code: UInt16(code))
            XCTAssertFalse(window.window.performKeyEquivalent(with: event), characters)
            window.window.sendEvent(event)
        }
        window.settle(0.3)
        XCTAssertEqual(sent.bytes, [0x31, 0x6f, 0x0d, 0x1b])
        XCTAssertTrue(AskPresses.shared.state(of: ask) == .open)
        XCTAssertTrue(window.window.firstResponder === view)
    }

    /// Without the caret in the terminal it still takes nothing by itself.
    func testTheQuestionWaitsToBeGivenTheKeyboard() throws {
        let uses = Uses()
        mount(uses)
        window.window.makeFirstResponder(nil)
        let before = window.window.firstResponder
        uses.ask = try question(DaemonClient())
        window.settle(0.8)
        XCTAssertTrue(window.window.firstResponder === before)
    }

    /// Asked for by a press, the terminal lets go at once: what is typed next
    /// is the question's and none of it reaches the agent.
    func testAKeyForTheQuestionNeverReachesTheTerminal() throws {
        let uses = Uses()
        mount(uses)
        let view = try terminal()
        let sent = Sent()
        view.terminalDelegate = sent
        uses.handle.view = view
        window.window.makeFirstResponder(view)
        uses.caret = true
        uses.ask = try question(DaemonClient())
        window.settle(0.4)
        uses.count += 1
        window.settle(0.4)
        XCTAssertTrue(window.press { $0.contains("Answer here") })
        XCTAssertFalse(window.window.firstResponder === view, "before the caret is read again")
        window.settle(0.4)
        window.window.sendEvent(try press("1", code: 18))
        XCTAssertEqual(sent.bytes, [])
    }

    /// Answered elsewhere while it had the keyboard: the terminal has it back,
    /// so no typed letter becomes a key of the window. Had the person gone to
    /// another field, that keeps it. A question that follows waits for its
    /// own press.
    func testTheTerminalHasTheKeysBackWhenTheQuestionGoes() throws {
        for (elsewhere, another) in [(false, false), (true, false), (false, true)] {
            let uses = Uses()
            mount(uses)
            let view = try terminal()
            uses.handle.view = view
            window.window.makeFirstResponder(view)
            uses.caret = true
            uses.ask = try question(DaemonClient())
            window.settle(0.4)
            uses.count += 1
            window.settle(0.4)
            XCTAssertTrue(window.press { $0.contains("Answer here") })
            window.settle(0.4)
            uses.caret = false
            window.settle(0.3)
            XCTAssertTrue(view.askHolds)
            let other = NSTextView(frame: NSRect(x: 0, y: 0, width: 50, height: 20))
            if elsewhere {
                window.host.addSubview(other)
                XCTAssertTrue(window.window.makeFirstResponder(other))
                window.settle(0.3)
            }
            uses.ask = another ? try question(DaemonClient(), id: "q2") : nil
            window.settle(0.3)
            XCTAssertFalse(view.askHolds)
            XCTAssertTrue(window.window.firstResponder === (elsewhere ? other : view))
            XCTAssertFalse(TerminalFocus.meantForQuestion(keyCode: 1, in: window.window))
            TerminalFocus.quiet(false)
            window.close()
        }
    }

    /// A question that never had the keyboard gives the terminal nothing.
    func testAQuestionWithoutTheKeysGivesNoneBack() throws {
        let uses = Uses()
        mount(uses)
        uses.handle.view = try terminal()
        window.window.makeFirstResponder(nil)
        uses.ask = try question(DaemonClient())
        window.settle(0.4)
        uses.ask = nil
        window.settle(0.3)
        XCTAssertFalse(window.window.firstResponder === uses.handle.view)
    }

    /// A key meant for the question that just left reaches nobody.
    func testTheTerminalIsQuietForHalfASecond() {
        defer { TerminalFocus.quiet(false) }
        let now = Date()
        func kept(_ after: Double, isRepeat: Bool = false, command: Bool = false) -> Bool {
            TerminalFocus.stillHandedOver(keyCode: 18, isRepeat: isRepeat, command: command,
                                          now: now.addingTimeInterval(after))
        }
        TerminalFocus.quiet(now: now)
        XCTAssertTrue(kept(0.1))
        XCTAssertFalse(kept(0.2, command: true), "the window's own keys go on")
        XCTAssertTrue(kept(0.49))
        XCTAssertTrue(kept(0.9, isRepeat: true), "the same key, still down")
        XCTAssertFalse(kept(0.9))
        TerminalFocus.quiet(now: now)
        TerminalFocus.quiet(false)
        XCTAssertFalse(kept(0.1), "a press on the terminal ends it")
        // Until the terminal has the caret, a letter is no key of the window's.
        let ours = NSWindow(), other = NSWindow()
        TerminalFocus.nobody(true, in: ours)
        XCTAssertTrue(TerminalFocus.meantForQuestion(keyCode: 1, in: ours))
        XCTAssertFalse(TerminalFocus.meantForQuestion(keyCode: 126, in: ours), "the arrows walk")
        XCTAssertFalse(TerminalFocus.meantForQuestion(keyCode: 1, in: other))
        TerminalFocus.nobody(false, in: ours)
        XCTAssertFalse(TerminalFocus.meantForQuestion(keyCode: 1, in: ours))
    }

    func testThePaneClaimsNoCaretFromTheQuestion() {
        func claims(_ held: Bool) -> Bool {
            TerminalKeys.claimsCaret(paneAttached: true, windowIsKey: true,
                                     currentIsTerminal: false, currentIsEditable: false,
                                     askHolds: held)
        }
        XCTAssertTrue(claims(false))
        XCTAssertFalse(claims(true), "a window coming back leaves the question its keys")
        let view = PaneTerminalView(frame: .zero)
        let handle = TerminalHandle()
        handle.view = view
        handle.hold(true)
        XCTAssertTrue(view.askHolds)
        handle.hold(false)
        XCTAssertFalse(view.askHolds)
    }

    /// Escape gave the caret back and is still down: it is not the agent's.
    func testAHeldKeyIsNotHandedOnToTheAgent() throws {
        mount(Uses())
        TerminalFocus.handOver(try press("\u{1b}", code: 53))
        XCTAssertTrue(TerminalFocus.stillHandedOver(keyCode: 53, isRepeat: true))
        XCTAssertTrue(TerminalFocus.stillHandedOver(keyCode: 53, isRepeat: true))
        XCTAssertFalse(TerminalFocus.stillHandedOver(keyCode: 53, isRepeat: false), "a new press")
        XCTAssertFalse(TerminalFocus.stillHandedOver(keyCode: 53, isRepeat: true))
        TerminalFocus.handOver(nil)
        XCTAssertFalse(TerminalFocus.stillHandedOver(keyCode: 53, isRepeat: true))
    }

    // MARK: the margin

    /// At every width and height the frame costs no column and no row, and
    /// always stands off the edges.
    func testTheMarginCostsNoColumnAndNoRow() {
        let cell = TerminalLook.cell(scale: 2)
        for width in stride(from: CGFloat(480), through: 2000, by: 0.5) {
            let side = TerminalMargin.side(width: width, cell: cell.width)
            let framed = width - 2 * side
            let left = framed - TerminalMargin.padInside(width: framed, cell: cell.width)
            XCTAssertGreaterThanOrEqual(side, 2)
            XCTAssertLessThanOrEqual(side, 6)
            XCTAssertEqual(Int((left - TerminalMargin.scroller) / cell.width),
                           Int((width - 4 - TerminalMargin.scroller) / cell.width), "\(width)")
        }
        for height in stride(from: CGFloat(320), through: 1400, by: 0.5) {
            let foot = TerminalMargin.bottom(height: height, line: 26, cell: cell.height)
            XCTAssertGreaterThanOrEqual(foot, 2)
            XCTAssertEqual(Int((height - 28 - foot) / cell.height),
                           Int((height - 30) / cell.height), "\(height)")
        }
    }

    func testTheRealTerminalHasThoseColumnsAndRows() throws {
        for size in [NSSize(width: 960, height: 600), NSSize(width: 1163, height: 777)] {
            mount(size: size, Uses())
            let view = try terminal()
            let cell = TerminalLook.cell(scale: window.window.backingScaleFactor)
            XCTAssertEqual(view.getTerminal().cols,
                           Int((size.width - 4 - TerminalMargin.scroller) / cell.width))
            XCTAssertEqual(view.getTerminal().rows, Int((size.height - 30) / cell.height))
            window.close()
        }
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

        // What could be read has its line numbers, and a removed line that
        // starts with dashes is a line, not a heading.
        let rows = ProjectGitDiffRows.rows("""
            --- a/seeds.sql
            +++ b/seeds.sql
            @@ -4,3 +9,3 @@ shelf
             one
            --- old note
            +new note
             three
            """ + "\n")
        XCTAssertEqual(rows.map(\.kind), [.meta, .meta, .hunk, .plain, .removed, .added, .plain])
        XCTAssertEqual(rows.map(\.old), [nil, nil, nil, 4, 5, nil, 6])
        XCTAssertEqual(rows.map(\.new), [nil, nil, nil, 9, nil, 10, 11])
        XCTAssertEqual(rows[4].text, "-- old note")
        let fresh = ProjectGitDiffRows.rows("new file, 2 lines\n+++i\n+two")
        XCTAssertEqual(fresh.map(\.kind), [.meta, .added, .added])
        XCTAssertEqual(fresh.map(\.new), [nil, 1, 2])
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
