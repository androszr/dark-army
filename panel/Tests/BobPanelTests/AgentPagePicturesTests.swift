import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// An agent's page in each of its states, pictured when `DARK_ARMY_LOOK_OUT`
/// is set: 38 pictures and a page that puts each beside its drawing
/// (`DARK_ARMY_LOOK_DRAWINGS`). Every word is made up and the client is never
/// started. The live Terminal tab is left out: it would open a stream.
@MainActor
final class AgentPagePicturesTests: XCTestCase {
    private struct Shot {
        var name: String
        /// The drawing it stands beside, where that has another name.
        var drawing: String?
        var size = NSSize(width: 1_160, height: 860)
        var tab = DetailTab.summary
        var category = Category.running
        var agent: (inout Agent) -> Void = { _ in }
        var carded = true
        var estimated = true
        var permission = false
        var notice = ""
        var works = false
        /// The panel's own size setting (`PanelScale`).
        var scale: CGFloat = 1
        /// The row of name, state, tabs and buttons alone, in every form.
        var rows = false

        var beside: String { drawing ?? name }
    }

    private static let session = "cipher-1"
    private static let noon = 1_766_836_800.0

    private static func asking(_ count: Int) -> (inout Agent) -> Void {
        { agent in
            agent.idleSeconds = 240
            agent.questions = (0..<count).map { n in
                var question = AgentQuestion()
                question.id = "q-\(n)"
                question.text = n == 0 ? "Which weather service should the app use?"
                    : "How often should it ask for the forecast?"
                question.options = n == 0 ? ["Open-Meteo (Recommended)", "OpenWeather"]
                    : ["Every hour", "Every ten minutes"]
                question.details = n == 0 ? ["Free, and needs no key.", "Needs a key."] : ["", ""]
                return question
            }
        }
    }

    private static let narrow = NSSize(width: 640, height: 860)

    private static let shots: [Shot] = [
        .init(name: "agents-detail-header", size: NSSize(width: 1_160, height: 260)),
        .init(name: "agents-detail-tabs", size: NSSize(width: 1_160, height: 420), rows: true),
        .init(name: "agents-summary", works: true),
        .init(name: "agents-summary--narrow", size: narrow, works: true),
        .init(name: "agents-progress-band", agent: {
            $0.subagents = 2
            $0.currentTool = "Bash"
        }),
        .init(name: "agents-last-message", category: .waiting, agent: {
            $0.lastSummary = "The two services give the same forecast for the next three days.\n\n"
                + "- **Open-Meteo** is free and needs no key.\n- **OpenWeather** stops after a "
                + "thousand calls.\n\nI took the first one, and `useOldForecast` brings the old one back."
        }),
        .init(name: "agents-collaboration", works: true),
        .init(name: "agents-card-tab", tab: .card),
        .init(name: "agents-card-tab--narrow", size: narrow, tab: .card),
        .init(name: "agents-needs-you-band", category: .waiting, agent: asking(1)),
        .init(name: "agents-question-options", category: .waiting, agent: asking(2)),
        .init(name: "agents-permission-bar", category: .waiting, permission: true),
        .init(name: "agents-ask-dock", tab: .chat, category: .waiting, agent: asking(1)),
        .init(name: "beside-board", drawing: "agents-summary--narrow",
              size: NSSize(width: 520, height: 860), category: .waiting, agent: asking(1)),
        .init(name: "summary-failed", drawing: "agents-summary", category: .waiting,
              notice: "The turn failed: the model did not answer three times in a row."),
        .init(name: "summary-finished", drawing: "agents-summary", category: .finished, agent: {
            $0.tabGone = true
            $0.ownTerminal = false
            $0.canTerminalInput = false
            $0.canStop = false
            $0.lastReport = "The widget reads Open-Meteo. All 212 tests passed."
        }, estimated: false),
        .init(name: "chat-elsewhere", drawing: "agents-chat", tab: .chat, category: .waiting, agent: {
            $0.ownTerminal = false
            $0.canTerminalInput = false
            $0.canType = false
            $0.terminalApp = true
            $0.canJump = true
        }),
        .init(name: "largest-text", drawing: "agents-summary", category: .waiting, agent: asking(1),
              scale: PanelScale.factor(PanelScale.steps.last!.percent)),
        .init(name: "long-title", drawing: "agents-detail-header",
              size: NSSize(width: 760, height: 420), agent: {
            $0.nickname = "Cipher of the very long northern forecast team"
        }),
    ]

    func testDrawThePages() throws {
        let environment = ProcessInfo.processInfo.environment
        guard let out = environment["DARK_ARMY_LOOK_OUT"] else {
            throw XCTSkip("set DARK_ARMY_LOOK_OUT to draw")
        }
        let folder = URL(fileURLWithPath: out)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        CommChatFeed.shared.adopt(turns: [
            CommChat.Turn(seq: 0, kind: "user", ts: Self.noon, text: "Compare the two services."),
            CommChat.Turn(seq: 1, kind: "agent", ts: Self.noon + 60,
                          text: "The two services give the same forecast. One needs no key."),
        ], session: Self.session)
        defer { CommChatFeed.shared.forget(Self.session) }
        var pictures: [String] = []
        for shot in Self.shots {
            for look in ["dark", "light"] {
                let file = "\(shot.name)--\(look)--glass.png"
                try draw(shot, look: look, to: folder.appendingPathComponent(file))
                let drawing = shot.beside + (look == "light" ? "--light" : "") + ".webp"
                let beside = environment["DARK_ARMY_LOOK_DRAWINGS"].map { "\($0)/\(drawing)" } ?? drawing
                pictures.append("<h2>\(file)</h2><img src=\"\(file)\"><img src=\"\(beside)\">")
            }
        }
        XCTAssertEqual(pictures.count, 38)
        try ("<!doctype html><meta charset=\"utf-8\"><style>img{max-width:48%;vertical-align:top}"
             + "</style>" + pictures.joined(separator: "\n"))
            .write(to: folder.appendingPathComponent("index.html"), atomically: true, encoding: .utf8)
    }

    private func draw(_ shot: Shot, look: String, to url: URL) throws {
        var agent = Agent.stub(sessionId: Self.session)
        agent.nickname = "Cipher"
        agent.project = "pocket-weather"
        agent.provider = "claude"
        agent.canType = true
        agent.canTerminalInput = true
        agent.ownTerminal = true
        agent.canStop = true
        agent.branch = "card/weather-widget"
        agent.idleSeconds = 60
        agent.startedAt = Date().timeIntervalSince1970 - 1_500
        agent.lastSummary = "The two services give the same forecast. One needs no key."
        agent.stats = try JSONDecoder().decode(Stats.self, from: Data("""
            {"model": "opus", "output_tokens": 48200, "total_tool_calls": 37, "files_touched": 6}
            """.utf8))
        agent.metrics = try JSONDecoder().decode(Metrics.self, from: Data("""
            {"cost_usd": 3.42, "ctx_used_pct": 44, "lines_added": 212, "lines_removed": 38}
            """.utf8))
        shot.agent(&agent)

        var card = BoardTileTests.card("weather-widget", "in_progress") {
            $0.title = shot.name == "long-title"
                ? "Show the forecast for the next three days on the home page, with the wind and the rain"
                : "Weather widget"
            $0.project = "pocket-weather"
            $0.summary = "Show the forecast on the home page."
            $0.sessionId = Self.session
        }
        card.planPath = "/plans/weather-widget.md"
        if shot.estimated {
            card.runEstimate = RunEstimate.Estimate(progress: 0.62, expectedSeconds: 2_400,
                                                    remainingSeconds: 900, basis: 9, similar: 4)
        }

        let client = DaemonClient()
        var snap = Snapshot()
        snap.generatedAt = 1
        switch shot.category {
        case .running: snap.agents.running = [agent]
        case .finished: snap.agents.finished = [agent]
        default: snap.agents.waiting = [agent]
        }
        var prompt: PermissionPrompt?
        if shot.permission {
            prompt = try JSONDecoder().decode(PermissionPrompt.self, from: Data("""
                {"request_id": "p1", "session_id": "\(Self.session)", "tool_name": "Bash",
                 "description": "Run the tests", "input_preview": "swift test --filter Forecast"}
                """.utf8))
            snap.permissions = [prompt!]
        }
        if shot.works { snap.collaboration = try Self.together() }
        client.apply(snap, normalized: "one", via: "test")
        let notice = shot.notice.isEmpty ? nil : try JSONDecoder().decode(
            BobPanel.Notification.self, from: Data("""
                {"session_id": "\(Self.session)", "message": "\(shot.notice)", "hook": "StopFailure",
                 "error_kind": "overloaded"}
                """.utf8))

        let memory = DetailMemory()
        memory.setTab(shot.tab, for: agent.sessionId)
        let window = DemoWindow(size: shot.size,
                                appearance: look == "light" ? .aqua : .darkAqua) {
            Group {
                if shot.rows {
                    Self.rows(agent, card: card)
                } else {
                    AgentDetailPane(agent: agent, category: shot.category, card: notice,
                                    prompt: prompt, actions: RowActions(), client: client,
                                    memory: memory, onShowCard: {}, boardCard: card)
                }
            }
            .frame(width: shot.size.width / shot.scale, height: shot.size.height / shot.scale)
            .scaleEffect(shot.scale, anchor: .topLeading)
            .frame(width: shot.size.width, height: shot.size.height, alignment: .topLeading)
        }
        defer { window.window.close() }
        window.settle(0.6)
        try window.write(to: url)
    }

    /// The row on top of a page for each set of tabs an agent can have.
    private static func rows(_ agent: Agent, card: BoardCard) -> some View {
        var elsewhere = agent
        elsewhere.ownTerminal = false
        elsewhere.canTerminalInput = false
        elsewhere.canJump = true
        elsewhere.terminalApp = true
        var unread = elsewhere
        unread.provider = "grok"
        func row(_ agent: Agent, _ category: BobPanel.Category, _ card: BoardCard?,
                 _ tab: DetailTab) -> AgentPaneRow {
            AgentPaneRow(agent: agent, category: category, card: card, estimate: card?.runEstimate,
                         ticking: false, titled: true, backTitle: "Agents", tab: .constant(tab),
                         onShowCard: card == nil ? nil : {})
        }
        return VStack(spacing: 14) {
            row(agent, .running, card, .summary)
            row(agent, .waiting, nil, .terminal)
            row(elsewhere, .waiting, card, .card)
            row(unread, .sleeping, nil, .summary)
        }
        .background(Theme.bg)
    }

    private static func together() throws -> Collaboration {
        func node(_ id: String, _ label: String, kind: String = "session",
                  owner: String) -> String {
            """
            {"id": "\(id)", "kind": "\(kind)", "provider": "claude", "session_id": "\(owner)",
             "owner_session_id": "\(owner)", "helper_id": "\(kind == "helper" ? id : "")",
             "label": "\(label)", "resolution": "resolved", "presence": "present", "lifecycle": "live"}
            """
        }
        return try JSONDecoder().decode(Collaboration.self, from: Data("""
            {"version": 1, "available": true, "partial": false,
             "nodes": [\(node("n1", "Cipher", owner: session)), \(node("n2", "Vex", owner: "vex-1")),
                       \(node("h1", "Forge", kind: "helper", owner: session))],
             "edges": [{"id": "e1", "kind": "parent", "source": "n1", "target": "h1"},
                       {"id": "e2", "kind": "message", "source": "n1", "target": "n2", "count": 3}]}
            """.utf8))
    }
}
