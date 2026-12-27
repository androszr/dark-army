import AppKit
import Combine
import SwiftUI
import XCTest
@testable import BobPanel

/// The answer bars redraw only for their own agent
/// (`plans/2026-12-07-answer-bars-own-agent-only.md`).
///
/// The bars hold the client for presses only, read dictation and rebuild off
/// `client.answerBars`, and `StdoutPane` is `Equatable` on the plain inputs
/// the chat already uses. The hosts below re-derive an agent's inputs from the
/// client per frame the way `PanelView` does, in a real window, fed through
/// `apply`, with the per-frame prunes `PanelView` runs. Counts, never durations.
@MainActor
final class AnswerBarRedrawTests: XCTestCase {
    private let session = "s-bars"
    private let other = "s-other"
    private var window: NSWindow?
    private var frames = 0
    private var actions = RowActions()
    private var tornDown: [() -> Void] = []

    override func tearDown() async throws {
        window?.contentView = nil
        window?.orderOut(nil)
        window?.close()
        window = nil
        CommChatFeed.shared.forget(session)
        for undo in tornDown { undo() }
        tornDown = []
        try await super.tearDown()
    }

    // MARK: - The harness

    private struct DetailHost: View {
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

    private func barsRow(idle: Double = 5, duration: Double = 300,
                         rebuild: Bool = false, reply: Bool = false) -> Agent {
        var a = Agent.stub(sessionId: session)
        a.nickname = "bars"
        a.provider = "claude"
        a.ownTerminal = true
        a.canTerminalInput = true
        a.idleSeconds = idle
        a.stats.durationSeconds = duration
        a.rebuildOffered = rebuild
        a.channel = reply
        a.canType = reply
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

    private func prompt(_ request: String, tool: String = "Bash") -> PermissionPrompt {
        let json = """
            {"request_id": "\(request)", "session_id": "\(session)", "tool_name": "\(tool)",
             "description": "Run the tests", "input_preview": "swift test"}
            """
        return try! JSONDecoder().decode(PermissionPrompt.self, from: Data(json.utf8))
    }

    /// One frame through `apply`, then the prunes `PanelView` runs on it.
    private func feed(_ client: DaemonClient, tick: Int, ask: PermissionPrompt?,
                      rebuild: Bool = false, reply: Bool = false,
                      mission: MissionSection? = nil) {
        frames += 1
        var snap = Snapshot()
        snap.generatedAt = Double(frames)
        snap.agents.waiting = [barsRow(idle: Double(5 + tick), duration: Double(300 + tick),
                                       rebuild: rebuild, reply: reply)]
        snap.agents.running = [otherRow(tick: tick)]
        snap.permissions = ask.map { [$0] } ?? []
        if let mission { snap.mission = mission }
        client.apply(snap, normalized: "frame-\(frames)", via: "test")
        let needing = Set(snap.agents.waiting.map(\.id))
        let prompted = Set(snap.permissions.map(\.sessionId))
        let live = Set((snap.agents.waiting + snap.agents.running).map(\.id))
        actions.pruneSending(needing, prompted: prompted)
        actions.pruneStopping(live)
        actions.pruneWrapping(live)
        actions.pruneAnswered(Set(snap.permissions.map(\.requestId)))
    }

    private func show(_ view: some View) -> NSView {
        _ = NSApplication.shared
        let host = NSHostingView(rootView: view)
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1200, height: 800),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.orderFront(nil)
        self.window = window
        return host
    }

    private func hostedDetail(tab: DetailTab?, chat: Bool, ask: PermissionPrompt? = nil,
                              rebuild: Bool = false, reply: Bool = false)
        -> (DaemonClient, NSView) {
        let client = DaemonClient()
        client.context.settings.commChat = chat
        actions = RowActions()
        let memory = DetailMemory()
        if let tab { memory.setTab(tab, for: session) }
        feed(client, tick: 0, ask: ask ?? prompt("req-1"), rebuild: rebuild, reply: reply)
        let host = show(DetailHost(client: client, actions: actions, memory: memory,
                                   session: session))
        return (client, host)
    }

    private func counters() -> [Int] {
        #if DEBUG
        return [MissionChatPane.bodyEvaluations, StdoutPane.bodyEvaluations,
                ReplyBar.bodyEvaluations, RebuildBar.bodyEvaluations]
        #else
        return []
        #endif
    }

    private func zero() {
        #if DEBUG
        MissionChatPane.bodyEvaluations = 0
        StdoutPane.bodyEvaluations = 0
        ReplyBar.bodyEvaluations = 0
        RebuildBar.bodyEvaluations = 0
        #endif
    }

    private func drawn(_ host: NSView, _ what: String = "the answer bars never drew") {
        #if DEBUG
        XCTAssertTrue(PumpWait.until { host.layoutSubtreeIfNeeded(); return StdoutPane.bodyEvaluations > 0 },
                      what)
        #endif
        settle(host)
    }

    private func settle(_ host: NSView) {
        XCTAssertTrue(PumpWait.quiet(host: host, hold: 0.1) { self.counters() },
                      "the host never held still")
    }

    private func otherAgentFrames(_ client: DaemonClient, ask: PermissionPrompt?,
                                  rebuild: Bool = false, reply: Bool = false,
                                  mission: MissionSection? = nil) {
        // Every frame counts, the first included: the test process builds
        // SwiftUI's comparison plan at once (`QuietWindows.m`).
        for tick in 1...20 {
            feed(client, tick: tick, ask: ask, rebuild: rebuild, reply: reply, mission: mission)
            XCTAssertEqual(client.snapshot.generatedAt, Double(frames), "the frame landed")
            PumpWait.turn(0.01)
        }
    }

    // MARK: - The harness itself

    /// Fails by name when the setting in `QuietWindows.m` is not in force,
    /// instead of the tests below failing on a busy Mac.
    func testTheFirstFrameIsAlreadyCompared() {
        let model = TickingModel()
        ComparedPane.bodies = 0
        let host = show(ComparedHost(model: model, watched: WatchedByNobody()))
        host.layoutSubtreeIfNeeded()
        XCTAssertTrue(PumpWait.until { ComparedPane.bodies > 0 }, "the view never drew")
        ComparedPane.bodies = 0
        for tick in 1...5 {
            model.ticking = "\(tick)"
            PumpWait.turn(0.01)
            host.layoutSubtreeIfNeeded()
        }
        XCTAssertEqual(model.ticking, "5")
        XCTAssertEqual(ComparedPane.bodies, 0,
                       "SwiftUI compared this view late: AG_ASYNC_LAYOUTS is not in force "
                       + "(docs/machine-load.md)")
    }

    // MARK: - Frames about other agents

    func testOtherAgentsFramesRedrawNoBarsOnTheDetailsTab() throws {
        let (client, host) = hostedDetail(tab: nil, chat: false)
        drawn(host)
        zero()
        otherAgentFrames(client, ask: prompt("req-1"))
        settle(host)
        XCTAssertEqual(client.snapshot.agents.row(session: other)?.0.currentTool, "Bash 20")
        #if DEBUG
        print("ANSWER-BARS-REDRAW details: bars=\(StdoutPane.bodyEvaluations)")
        XCTAssertEqual(StdoutPane.bodyEvaluations, 0)
        #endif
    }

    func testOtherAgentsFramesRedrawNoBarsUnderTheRawTerminal() throws {
        let (client, host) = hostedDetail(tab: .terminal, chat: false)
        drawn(host)
        zero()
        otherAgentFrames(client, ask: prompt("req-1"))
        settle(host)
        #if DEBUG
        print("ANSWER-BARS-REDRAW raw terminal: bars=\(StdoutPane.bodyEvaluations)")
        XCTAssertEqual(StdoutPane.bodyEvaluations, 0)
        #endif
    }

    func testOtherAgentsFramesRedrawNoBarsInMissionControlsChat() throws {
        _ = NSApplication.shared
        let client = DaemonClient()
        client.context.settings.commChat = true
        actions = RowActions()
        let mission = MissionSection(available: true, alive: true, sessionId: session)
        let ask = prompt("req-1")
        feed(client, tick: 0, ask: ask, mission: mission)
        CommChatFeed.shared.adopt(turns: (0..<6).map { i in
            CommChat.Turn(seq: i, kind: i % 2 == 0 ? "user" : "agent", ts: Double(i),
                          text: "Turn \(i)")
        }, session: session)
        let actions = self.actions
        let host = show(MissionTerminalColumn(client: client, answers: { [unowned client] id in
            guard let (agent, bucket) = client.snapshot.agents.row(session: id),
                  let category = Category(rawValue: bucket) else { return nil }
            let waiting = client.snapshot.permissions.first {
                $0.sessionId == id && !actions.answered.contains($0.requestId)
            }
            return CommAnswers(agent: agent, category: category, card: nil,
                               prompt: waiting, actions: actions)
        }))
        drawn(host)
        zero()
        otherAgentFrames(client, ask: ask, mission: mission)
        settle(host)
        #if DEBUG
        print("ANSWER-BARS-REDRAW mission: chat=\(MissionChatPane.bodyEvaluations) "
              + "bars=\(StdoutPane.bodyEvaluations)")
        XCTAssertEqual(MissionChatPane.bodyEvaluations, 0)
        XCTAssertEqual(StdoutPane.bodyEvaluations, 0)
        #endif
    }

    // MARK: - This agent's own inputs and the two facts

    func testOwnAskChangeRedrawsTheDetailsBars() throws {
        let (client, host) = hostedDetail(tab: nil, chat: false)
        drawn(host)
        zero()
        feed(client, tick: 1, ask: prompt("req-2", tool: "Edit"))
        #if DEBUG
        XCTAssertTrue(PumpWait.until { StdoutPane.bodyEvaluations >= 1 },
                      "the changed ask never redrew the bars")
        #endif
        settle(host)
    }

    func testRebuildingRedrawsTheRebuildBar() throws {
        let (client, host) = hostedDetail(tab: nil, chat: false, rebuild: true)
        client.context.canRebuild = true
        drawn(host)
        #if DEBUG
        XCTAssertTrue(PumpWait.until { RebuildBar.bodyEvaluations >= 1 }, "no rebuild bar drew")
        #endif
        settle(host)
        zero()
        client.context.settings.rebuilding = true
        XCTAssertTrue(client.answerBars.facts.rebuilding)
        #if DEBUG
        XCTAssertTrue(PumpWait.until { RebuildBar.bodyEvaluations >= 1 },
                      "starting a rebuild never redrew the Rebuild bar")
        #endif
    }

    func testDictationRedrawsTheReplyBar() throws {
        var ask: PermissionPrompt?
        ask = nil
        let (client, host) = hostedDetail(tab: .terminal, chat: false, reply: true)
        // No ask: the reply bar is the one that draws.
        feed(client, tick: 1, ask: ask, reply: true)
        drawn(host)
        #if DEBUG
        XCTAssertTrue(PumpWait.until { ReplyBar.bodyEvaluations >= 1 }, "no reply bar drew")
        #endif
        settle(host)
        zero()
        client.context.settings.macwhisperInstalled = true
        client.context.settings.accessibilityTrusted = true
        client.context.settings.dictationShortcutLabel = "⌥D"
        XCTAssertTrue(client.answerBars.facts.dictation)
        #if DEBUG
        XCTAssertTrue(PumpWait.until { ReplyBar.bodyEvaluations >= 1 },
                      "turning dictation on never redrew the reply bar")
        #endif
    }

    func testAnUnrelatedContextChangeRedrawsNoBar() throws {
        let (client, host) = hostedDetail(tab: nil, chat: false, rebuild: true)
        client.context.canRebuild = true
        drawn(host)
        settle(host)
        zero()
        var sends = 0
        let sink = client.answerBars.objectWillChange.sink { sends += 1 }
        defer { sink.cancel() }
        client.context.grokPercent = 42
        PumpWait.turn(0.05)
        settle(host)
        XCTAssertEqual(sends, 0)
        #if DEBUG
        XCTAssertEqual(StdoutPane.bodyEvaluations, 0)
        XCTAssertEqual(ReplyBar.bodyEvaluations, 0)
        XCTAssertEqual(RebuildBar.bodyEvaluations, 0)
        #endif
    }

    // MARK: - A press still arrives

    private static let enhanced = NSAccessibility.Attribute(rawValue: "AXEnhancedUserInterface")

    private func elements(_ host: NSView) -> [AnyObject] {
        if NSApp.accessibilityAttributeValue(Self.enhanced) as? Bool != true {
            NSApp.accessibilitySetValue(true, forAttribute: Self.enhanced)
            tornDown.append { NSApp.accessibilitySetValue(false, forAttribute: Self.enhanced) }
            PumpWait.turn(0.5)
        }
        var queue: [AnyObject] = [host]
        var out: [AnyObject] = []
        while !queue.isEmpty, out.count < 20_000 {
            let element = queue.removeFirst()
            out.append(element)
            queue += (element.accessibilityChildren?() ?? nil ?? []).map { $0 as AnyObject }
        }
        return out
    }

    func testAPressStillReachesTheClient() throws {
        XCTAssertTrue(URLProtocol.registerClass(AnswerBarRequestSpy.self))
        tornDown.append { URLProtocol.unregisterClass(AnswerBarRequestSpy.self) }
        AnswerBarRequestSpy.reset()
        let (_, host) = hostedDetail(tab: nil, chat: false)
        drawn(host)
        var pressed = false
        PumpWait.until(timeout: 5) {
            for element in elements(host) {
                let label = [element.accessibilityLabel?() ?? nil, element.accessibilityTitle?() ?? nil]
                    .compactMap { $0 }.joined(separator: " ")
                if label == "Allow", element.accessibilityPerformPress?() == true {
                    pressed = true
                    break
                }
            }
            return pressed
        }
        XCTAssertTrue(pressed, "no Allow button to press")
        XCTAssertTrue(PumpWait.until { self.actions.answered.contains("req-1") },
                      "the press never reached RowActions")
        XCTAssertTrue(PumpWait.until { AnswerBarRequestSpy.seen.contains("POST /api/action") },
                      "\(AnswerBarRequestSpy.seen)")
    }

    // MARK: - Pure

    func testAQuietPruneSendsNoChange() {
        let quiet = RowActions()
        var sends = 0
        let sink = quiet.objectWillChange.sink { sends += 1 }
        defer { sink.cancel() }
        quiet.pruneSending([], prompted: [])
        quiet.pruneStopping([])
        quiet.pruneWrapping([])
        quiet.pruneAnswered([])
        XCTAssertEqual(sends, 0)
    }

    private func agent() -> Agent {
        var a = Agent.stub(sessionId: "s-bars")
        a.nickname = "bars"
        a.canType = true
        a.channel = true
        return a
    }

    private func pane(_ agent: Agent, client: DaemonClient, actions: RowActions,
                      prompt: PermissionPrompt? = nil, hidden: Bool = false,
                      chrome: Bool = true, above: Bool = false,
                      checkKey: String = "") -> StdoutPane {
        StdoutPane(agent: agent, category: .waiting, card: nil, prompt: prompt,
                   actions: actions, client: client, checkKey: checkKey,
                   messageHidden: hidden, chrome: chrome, barsAbove: above)
    }

    func testStdoutPaneKeyIgnoresClocksAndSeesLayout() {
        let client = DaemonClient()
        let rows = RowActions()
        let base = pane(agent(), client: client, actions: rows)
        var idle = agent(); idle.idleSeconds = 42
        var ran = agent(); ran.stats.durationSeconds = 900
        var metered = agent(); metered.metrics.costUsd = 1.25
        var trending = agent(); trending.trend.samples = 7
        for row in [idle, ran, metered, trending] {
            XCTAssertTrue(pane(row, client: client, actions: rows) == base)
        }
        let changed: [(String, StdoutPane)] = [
            ("messageHidden", pane(agent(), client: client, actions: rows, hidden: true)),
            ("chrome", pane(agent(), client: client, actions: rows, chrome: false)),
            ("barsAbove", pane(agent(), client: client, actions: rows, above: true)),
            ("checkKey", pane(agent(), client: client, actions: rows, checkKey: "c|p")),
            ("prompt", pane(agent(), client: client, actions: rows, prompt: prompt("req-1"))),
            ("client", pane(agent(), client: DaemonClient(), actions: rows)),
            ("actions", pane(agent(), client: client, actions: RowActions())),
        ]
        for (name, other) in changed { XCTAssertFalse(other == base, name) }
    }

    func testAnswerBarFactsFromContext() {
        var context = DaemonClient.PanelContext()
        context.canRebuild = true
        context.rebuildLabel = "Rebuild"
        context.rebuildOutcome = "failed"
        context.settings.rebuilding = true
        let facts = AnswerBarFacts(context)
        XCTAssertTrue(facts.canRebuild)
        XCTAssertEqual(facts.rebuildLabel, "Rebuild")
        XCTAssertEqual(facts.rebuildOutcome, "failed")
        XCTAssertTrue(facts.rebuilding)
        var tables: [DaemonClient.Settings] = [DaemonClient.Settings(), DaemonClient.Settings(),
                                               DaemonClient.Settings()]
        tables[1].macwhisperInstalled = true
        tables[2].macwhisperInstalled = true
        tables[2].accessibilityTrusted = true
        tables[2].dictationShortcutLabel = "⌥D"
        for settings in tables {
            var ctx = DaemonClient.PanelContext()
            ctx.settings = settings
            XCTAssertEqual(AnswerBarFacts(ctx).dictation, DictateButton.available(settings))
        }
    }
}

private final class TickingModel: ObservableObject {
    @Published var ticking = "0"
}

private final class WatchedByNobody: ObservableObject {}

/// Used by one test alone, so no earlier test has built its comparison plan.
private struct ComparedPane: View, Equatable {
    static var bodies = 0
    let ticking: String
    @ObservedObject var watched: WatchedByNobody
    let press: () -> Void

    static func == (lhs: ComparedPane, rhs: ComparedPane) -> Bool {
        lhs.watched === rhs.watched
    }

    var body: some View {
        Self.bodies += 1
        return Button("Press", action: press)
    }
}

private struct ComparedHost: View {
    @ObservedObject var model: TickingModel
    let watched: WatchedByNobody

    var body: some View {
        VStack {
            Text(model.ticking)
            ComparedPane(ticking: model.ticking, watched: watched, press: {}).equatable()
        }
    }
}

private final class AnswerBarRequestSpy: URLProtocol {
    private static let lock = NSLock()
    private static var requests: [String] = []
    static var seen: [String] { lock.lock(); defer { lock.unlock() }; return requests }
    static func reset() { lock.lock(); defer { lock.unlock() }; requests = [] }
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        Self.lock.lock()
        Self.requests.append((request.httpMethod ?? "GET") + " " + (request.url?.path ?? ""))
        Self.lock.unlock()
        // Nothing leaves the process.
        let response = HTTPURLResponse(url: request.url!, statusCode: 503,
                                       httpVersion: "HTTP/1.1", headerFields: [:])!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data("{}".utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() {}
}
