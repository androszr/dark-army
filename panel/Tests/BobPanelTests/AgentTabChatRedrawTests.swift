import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// A frame about another agent must not redraw the chat on an agent's
/// Chat tab (`plans/2026-12-06-chat-answer-bars-plain-inputs.md`).
///
/// `PanelView.agentDetail` re-creates `AgentDetailPane` on every applied
/// frame, and that pane re-creates `MissionChatPane`; the chat is skipped
/// only when what it is handed compares equal. The host below re-derives the
/// detail's inputs from the client per frame the way `PanelView` does, in a
/// real window, fed through `apply` (the stream's main-actor step), over a
/// journal handed straight to the feed (`CommChatFeed.adopt`). Counts, never
/// durations.
@MainActor
final class AgentTabChatRedrawTests: XCTestCase {
    private let session = "s-chat"
    private let other = "s-other"
    private var window: NSWindow?
    private var frames = 0
    /// The host's `RowActions`, so `feed` can run the prunes `PanelView` runs.
    private var actions = RowActions()

    override func tearDown() async throws {
        window?.contentView = nil
        window?.orderOut(nil)
        window?.close()
        window = nil
        CommChatFeed.shared.forget(session)
        try await super.tearDown()
    }

    // MARK: - The harness

    /// `PanelView.agentDetail`'s per-frame re-creation: the row, its bucket
    /// and its prompt read off the client's snapshot on every body.
    private struct AgentTabHost: View {
        @ObservedObject var client: DaemonClient
        let actions: RowActions
        let memory: DetailMemory
        let session: String

        var body: some View {
            let hit = client.snapshot.agents.row(session: session)
            let agent = hit?.0 ?? Agent.stub(sessionId: session)
            let category = hit.flatMap { Category(rawValue: $0.1) } ?? .waiting
            let prompt = client.snapshot.permissions.first { $0.sessionId == session }
            AgentDetailPane(agent: agent, category: category, card: nil, prompt: prompt,
                            actions: actions, client: client, memory: memory)
        }
    }

    private func chatRow(idle: Double, duration: Double) -> Agent {
        var a = Agent.stub(sessionId: session)
        a.nickname = "chat"
        a.provider = "claude"
        a.ownTerminal = true
        a.canTerminalInput = true
        a.idleSeconds = idle
        a.stats.durationSeconds = duration
        return a
    }

    private func otherRow(tick: Int) -> Agent {
        var a = Agent.stub(sessionId: other)
        a.nickname = "other"
        a.currentTool = "Bash \(tick)"
        a.idleSeconds = Double(tick)
        a.stats.durationSeconds = Double(100 + tick)
        return a
    }

    /// A permission ask on the wire's own shape, decoded as the stream does.
    private func prompt(_ request: String, tool: String) -> PermissionPrompt {
        let json = """
            {"request_id": "\(request)", "session_id": "\(session)", "tool_name": "\(tool)",
             "description": "Run the tests", "input_preview": "swift test"}
            """
        return try! JSONDecoder().decode(PermissionPrompt.self, from: Data(json.utf8))
    }

    /// One frame through `apply`: `s-chat` waiting on `ask`, re-sent with its
    /// clocks stepped as a fleet frame does, and `s-other` working.
    private func feed(_ client: DaemonClient, tick: Int,
                      ask: PermissionPrompt) {
        frames += 1
        var snap = Snapshot()
        snap.generatedAt = Double(frames)
        snap.agents.waiting = [chatRow(idle: Double(5 + tick), duration: Double(300 + tick))]
        snap.agents.running = [otherRow(tick: tick)]
        snap.permissions = [ask]
        client.apply(snap, normalized: "frame-\(frames)", via: "test")
        // `PanelView`'s `.onChange(of: snapshot.generatedAt)` prunes on every
        // frame; each assigns its published set only on a real drop, so a
        // frame that prunes nothing must publish nothing.
        let rows = snap.agents.waiting + snap.agents.running
        let needing = Set(snap.agents.waiting.map(\.id))
        let prompted = Set(snap.permissions.map(\.sessionId))
        let live = Set(rows.map(\.id))
        actions.pruneSending(needing, prompted: prompted)
        actions.pruneStopping(live)
        actions.pruneWrapping(live)
    }

    private func turns() -> [CommChat.Turn] {
        (0..<12).map { i in
            CommChat.Turn(seq: i, kind: i % 2 == 0 ? "user" : "agent", ts: Double(i),
                          text: i % 2 == 0 ? "Question \(i)?" : "An **answer**, number \(i).")
        }
    }

    private func hostedAgentTab() -> (DaemonClient, NSView) {
        _ = NSApplication.shared
        let client = DaemonClient()
        let memory = DetailMemory()
        memory.setTab(.chat, for: session)
        feed(client, tick: 0, ask: prompt("req-1", tool: "Bash"))
        CommChatFeed.shared.adopt(turns: turns(), session: session)
        actions = RowActions()
        let host = NSHostingView(rootView: AgentTabHost(client: client, actions: actions,
                                                        memory: memory, session: session))
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1200, height: 800),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.orderFront(nil)
        self.window = window
        return (client, host)
    }

    private final class Chosen: ObservableObject { @Published var session = "" }

    private struct ChoosingHost: View {
        @ObservedObject var chosen: Chosen
        let client: DaemonClient
        let actions: RowActions
        let memory: DetailMemory
        var body: some View {
            AgentTabHost(client: client, actions: actions, memory: memory, session: chosen.session)
        }
    }

    private func field(in view: NSView) -> CyberFieldNSView? {
        if let hit = view as? CyberFieldNSView { return hit }
        for sub in view.subviews { if let hit = field(in: sub) { return hit } }
        return nil
    }

    /// Choosing another agent with the chat open: each keeps its own words.
    func testAnotherAgentsChatHasItsOwnDraft() throws {
        _ = NSApplication.shared
        let suite = "agent-drafts-\(UUID().uuidString)"
        CommDrafts.defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        CommDrafts.reset()
        defer {
            CommDrafts.defaults.removePersistentDomain(forName: suite)
            CommDrafts.defaults = .standard
            CommDrafts.reset()
        }
        CommDrafts.set(session, "for the first")
        CommDrafts.set(other, "for the second")
        let client = DaemonClient()
        let memory = DetailMemory()
        for id in [session, other] {
            memory.setTab(.chat, for: id)
            CommChatFeed.shared.adopt(turns: turns(), session: id)
        }
        defer { CommChatFeed.shared.forget(other) }
        var snap = Snapshot()
        snap.generatedAt = 1
        var second = Agent.stub(sessionId: other)
        second.provider = "claude"
        second.ownTerminal = true
        second.canTerminalInput = true
        snap.agents.waiting = [chatRow(idle: 5, duration: 5), second]
        client.apply(snap, normalized: "choose", via: "test")
        let chosen = Chosen()
        chosen.session = session
        let host = NSHostingView(rootView: ChoosingHost(chosen: chosen, client: client,
                                                        actions: actions, memory: memory))
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1200, height: 800),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.orderFront(nil)
        self.window = window
        XCTAssertTrue(PumpWait.until { self.field(in: host)?.textView.string == "for the first" })
        chosen.session = other
        XCTAssertTrue(PumpWait.until { self.field(in: host)?.textView.string == "for the second" },
                      "the first agent's words stood in the second's field")
        XCTAssertEqual(CommDrafts.text(session), "for the first")
        XCTAssertEqual(CommDrafts.text(other), "for the second")
    }

    /// The two counters the tests read, as one value to hold still.
    private func counters() -> [Int] {
        #if DEBUG
        return [MissionChatPane.bodyEvaluations, AgentVerbBars.bodyEvaluations]
        #else
        return []
        #endif
    }

    /// Wait until the tab is drawn: the answer bars have drawn and the
    /// counters hold still.
    private func drawn(_ host: NSView) {
        #if DEBUG
        XCTAssertTrue(PumpWait.until { host.layoutSubtreeIfNeeded(); return AgentVerbBars.bodyEvaluations > 0 },
                      "the answer bars never drew")
        #endif
        settle(host)
    }

    /// Wait until the counters hold still.
    private func settle(_ host: NSView, hold: TimeInterval = 0.1,
                        _ what: String = "the agent tab never held still") {
        XCTAssertTrue(PumpWait.quiet(host: host, hold: hold) { self.counters() }, what)
    }

    private func zero() {
        #if DEBUG
        MissionChatPane.bodyEvaluations = 0
        AgentVerbBars.bodyEvaluations = 0
        #endif
    }

    private func reading(_ name: String) -> String {
        #if DEBUG
        let line = "\(name): chat=\(MissionChatPane.bodyEvaluations) "
            + "bars=\(AgentVerbBars.bodyEvaluations)"
        print("AGENT-TAB-REDRAW \(line)")
        return line
        #else
        return name
        #endif
    }

    // MARK: - Frames about other agents

    /// Twenty frames that change only another agent — and re-send this one
    /// with its idle and run clocks stepped — redraw the chat zero times.
    /// The answer bars hold the client for presses only and `AgentVerbBars` is
    /// `Equatable` (`plans/2026-12-07-answer-bars-own-agent-only.md`), so
    /// their count is zero too.
    func testOtherAgentsFramesRedrawNoChatOnTheAgentTab() throws {
        let (client, host) = hostedAgentTab()
        drawn(host)
        #if DEBUG
        XCTAssertGreaterThan(AgentVerbBars.bodyEvaluations, 0, "the answer bars are drawn")
        #endif
        zero()
        let ask = prompt("req-1", tool: "Bash")
        for tick in 1...20 {
            feed(client, tick: tick, ask: ask)
            XCTAssertEqual(client.snapshot.generatedAt, Double(frames), "the frame landed")
            PumpWait.turn(0.01)
        }
        settle(host)
        XCTAssertEqual(client.snapshot.agents.row(session: other)?.0.currentTool, "Bash 20",
                       "the frames landed")
        let line = reading("other agents")
        #if DEBUG
        XCTAssertEqual(MissionChatPane.bodyEvaluations, 0, line)
        XCTAssertEqual(AgentVerbBars.bodyEvaluations, 0, line)
        #endif
    }

    // MARK: - This agent's own ask

    /// A frame that changes this agent's own permission ask redraws the chat
    /// and its bars, so the card never shows an old ask.
    func testOwnAskChangeStillRedrawsTheChat() throws {
        let (client, host) = hostedAgentTab()
        drawn(host)
        zero()
        feed(client, tick: 1, ask: prompt("req-2", tool: "Edit"))
        #if DEBUG
        // The witness first: this agent's own ask redraws the chat and bars.
        XCTAssertTrue(PumpWait.until { MissionChatPane.bodyEvaluations >= 1
                                        && AgentVerbBars.bodyEvaluations >= 1 },
                      "the changed ask never redrew the chat")
        #endif
        settle(host)
        let line = reading("own ask")
        #if DEBUG
        XCTAssertGreaterThanOrEqual(MissionChatPane.bodyEvaluations, 1, line)
        XCTAssertGreaterThanOrEqual(AgentVerbBars.bodyEvaluations, 1, line)
        #endif
    }
}

/// The chat's key on its answer bars (`CommAnswers ==`): the clocks every
/// fleet frame re-sends are the same answers; anything a bar draws is not.
/// Pure values, no window.
extension AgentTabChatRedrawTests {
    private static let keyActions = RowActions()

    private func agent() -> Agent {
        var a = Agent.stub(sessionId: "s-chat")
        a.nickname = "chat"
        a.canType = true
        a.channel = true
        a.question.text = "Which way?"
        a.question.options = ["Left", "Right"]
        return a
    }

    private func decode<T: Decodable>(_ type: T.Type, _ json: String) throws -> T {
        try JSONDecoder().decode(type, from: Data(json.utf8))
    }

    private func ask(_ request: String) throws -> PermissionPrompt {
        try decode(PermissionPrompt.self,
                   #"{"request_id": "\#(request)", "session_id": "s-chat", "tool_name": "Bash"}"#)
    }

    private func card(_ message: String) throws -> BobPanel.Notification {
        try decode(BobPanel.Notification.self,
                   #"{"session_id": "s-chat", "message": "\#(message)", "hook": "Stop"}"#)
    }

    private func answers(_ agent: Agent, category: BobPanel.Category = .waiting,
                         card: BobPanel.Notification? = nil, prompt: PermissionPrompt? = nil,
                         flagged: Bool = false, checkKey: String = "") -> CommAnswers {
        CommAnswers(agent: agent, category: category, card: card, prompt: prompt,
                    actions: Self.keyActions, uncheckedFlagged: flagged, checkKey: checkKey)
    }

    func testCommAnswersIgnoreTheTickingClocks() {
        let base = answers(agent())
        var idle = agent(); idle.idleSeconds = 42
        var ran = agent(); ran.stats.durationSeconds = 900
        var metered = agent(); metered.metrics.costUsd = 1.25
        var trending = agent(); trending.trend.samples = 7
        for (name, row) in [("idleSeconds", idle), ("stats.durationSeconds", ran),
                            ("metrics", metered), ("trend", trending)] {
            XCTAssertEqual(answers(row), base, name)
        }
        // The closures are not in the key.
        var other = base
        other.onReplyFocus = { _ in }
        other.onOpenCheck = {}
        XCTAssertEqual(other, base)
    }

    func testCommAnswersSeeWhatABarDraws() throws {
        let base = answers(agent())
        var asked = agent(); asked.question.text = "Which other way?"
        var listed = agent(); listed.questions = [AgentQuestion(), AgentQuestion()]
        var typed = agent(); typed.canType = false
        var hidden = agent(); hidden.canHide = true
        let cases: [(String, CommAnswers)] = [
            ("question", answers(asked)),
            ("questionList", answers(listed)),
            ("canType", answers(typed)),
            ("canHide", answers(hidden)),
            ("prompt", answers(agent(), prompt: try ask("req-1"))),
            ("category", answers(agent(), category: .sleeping)),
            ("card", answers(agent(), card: try card("Stopped"))),
            ("uncheckedFlagged", answers(agent(), flagged: true)),
            ("checkKey", answers(agent(), checkKey: "card-1|manual-check/a/check.md")),
        ]
        for (name, changed) in cases {
            XCTAssertNotEqual(changed, base, name)
        }
        // A different ask, and a different card message, are different too.
        XCTAssertNotEqual(answers(agent(), prompt: try ask("req-1")),
                          answers(agent(), prompt: try ask("req-2")))
        XCTAssertNotEqual(answers(agent(), card: try card("Stopped")),
                          answers(agent(), card: try card("Rate limited")))
        XCTAssertEqual(answers(agent(), card: try card("Stopped")),
                       answers(agent(), card: try card("Stopped")))
        // Another `RowActions` is another set of presses.
        XCTAssertNotEqual(CommAnswers(agent: agent(), category: .waiting, card: nil,
                                      prompt: nil, actions: RowActions()), base)
    }
}
