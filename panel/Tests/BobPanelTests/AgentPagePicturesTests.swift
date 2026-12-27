import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// An agent's page on its tabs, pictured when `DARK_ARMY_LOOK_OUT` is set.
/// Every word is made up and the client is never started.
@MainActor
final class AgentPagePicturesTests: XCTestCase {
    func testDrawThePages() throws {
        guard let out = ProcessInfo.processInfo.environment["DARK_ARMY_LOOK_OUT"] else {
            throw XCTSkip("set DARK_ARMY_LOOK_OUT to draw")
        }
        let folder = URL(fileURLWithPath: out)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        var agent = Agent.stub(sessionId: "cipher-1")
        agent.nickname = "Cipher"
        agent.project = "pocket-weather"
        agent.provider = "claude"
        agent.canType = true
        agent.canTerminalInput = true
        agent.ownTerminal = true
        agent.canStop = true
        agent.idleSeconds = 240
        agent.branch = "card/forecast"
        agent.lastSummary = "The two services give the same forecast. One needs no key."
        var question = AgentQuestion()
        question.id = "q-1"
        question.text = "Which weather service should the app use?"
        question.options = ["Open-Meteo (Recommended)", "OpenWeather"]
        question.details = ["Free, and needs no key.", "Needs a key."]
        agent.questions = [question]
        var card = BoardTileTests.card("forecast", "in_progress") {
            $0.title = "Pick the forecast service"
            $0.project = "pocket-weather"
            $0.summary = "Choose where the forecast comes from."
            $0.sessionId = "cipher-1"
        }
        card.planPath = "/plans/forecast.md"
        CommChatFeed.shared.adopt(turns: [
            CommChat.Turn(seq: 0, kind: "user", ts: 1, text: "Compare the two services."),
            CommChat.Turn(seq: 1, kind: "agent", ts: 2, text: agent.lastSummary),
        ], session: agent.sessionId)
        defer { CommChatFeed.shared.forget(agent.sessionId) }
        let client = DaemonClient()
        var snap = Snapshot()
        snap.generatedAt = 1
        snap.agents.waiting = [agent]
        client.apply(snap, normalized: "one", via: "test")
        // Terminal is left out: it would open a stream.
        for (look, name) in [(NSAppearance.Name.darkAqua, "dark"), (.aqua, "light")] {
            for width in [1_160.0, 640.0] {
                for tab in [DetailTab.summary, .card, .chat] {
                    let memory = DetailMemory()
                    memory.setTab(tab, for: agent.sessionId)
                    let window = DemoWindow(size: NSSize(width: width, height: 860),
                                            appearance: look) {
                        AgentDetailPane(agent: agent, category: .waiting, card: nil, prompt: nil,
                                        actions: RowActions(), client: client, memory: memory,
                                        onShowCard: {}, boardCard: card)
                    }
                    window.settle(0.6)
                    try window.write(to: folder.appendingPathComponent(
                        "agent-\(tab.rawValue)-\(Int(width))-\(name).png"))
                    window.window.close()
                }
            }
        }
    }
}
