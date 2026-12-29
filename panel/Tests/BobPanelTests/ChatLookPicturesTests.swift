import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The chats in each of their states, pictured when `DARK_ARMY_LOOK_OUT` is
/// set: 54 pictures and a page that puts each beside its drawing
/// (`DARK_ARMY_LOOK_DRAWINGS`). Every word is made up and the client is never
/// started.
@MainActor
final class ChatLookPicturesTests: XCTestCase {
    private enum Who { case chief, lead, agent }

    private struct Shot {
        var name: String
        var drawing: String
        var who = Who.agent
        var width: CGFloat = 860
        var turns: [CommChat.Turn] = []
        var loaded = true
        var down = false
        var working = false
        var change: (inout Agent) -> Void = { _ in }
        var asks = ""
        var permission = false
        var scrolledUp = false
        var solid = false
        /// The status line drawn alone, once per state.
        var lines = false
        /// The card that started the run, as the board holds it.
        var card: (kind: String, origin: String)?
    }

    private static let session = "chat-look"
    private static let noon = 1_766_836_800.0

    private static func said(_ seq: Int, _ kind: String, _ text: String,
                             _ shape: [String: Any]? = nil) -> CommChat.Turn {
        CommChat.Turn(seq: seq, kind: kind, ts: noon + Double(seq) * 60, text: text,
                      shape: CommChat.shape(fromJSON: shape))
    }

    private static let talk = [
        said(0, "user", "Which forecast service is the better one for pocket-weather?"),
        said(1, "agent", "Both give the same numbers for the next three days.\n\n"
             + "- **Open-Meteo** is free and needs no key.\n- **OpenWeather** needs a key and "
             + "stops after a thousand calls.\n\nI would take the first one."),
        said(2, "user", "Take the first one. Keep the old one behind a switch."),
        said(3, "agent", "Done. The app reads Open-Meteo, and `useOldForecast` brings the old "
             + "service back."),
    ]

    private static let long = (0..<16).flatMap { n in
        [said(n * 2, "user", "And day \(n + 1)?"),
         said(n * 2 + 1, "agent", "Day \(n + 1) is dry in the morning, with rain from four in "
              + "the afternoon. The wind turns west and drops by the evening.")]
    }

    private static let ask = """
        {"id": "a1", "who": "Vex", "question": "Push trailhead-api now?",
         "about": "Two commits wait on main.", "at": 1766836800,
         "options": [{"label": "Push it (Recommended)", "detail": "Both checks passed."},
                     {"label": "Wait", "detail": "Mira still reads the second one."}]}
        """

    private static func question(_ count: Int) -> (inout Agent) -> Void {
        { agent in
            agent.canType = true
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

    private static let shots: [Shot] = [
        .init(name: "chat", drawing: "agents-chat", turns: talk, working: true, solid: true),
        .init(name: "chat-narrow", drawing: "agents-chat", width: 520, turns: talk),
        .init(name: "chief-column", drawing: "field2-mac-a-states", who: .chief, width: 400,
              turns: talk, solid: true),
        .init(name: "chief-column-wide", drawing: "jump-mac-wide", who: .chief, turns: talk),
        .init(name: "lead-chat", drawing: "agents-chat", who: .lead, turns: talk),
        .init(name: "empty-chief", drawing: "agents-chat-empty", who: .chief, width: 520),
        .init(name: "empty-lead", drawing: "agents-chat-empty", who: .lead, width: 520),
        .init(name: "empty-agent", drawing: "agents-chat-empty", width: 520),
        .init(name: "started-scout", drawing: "agents-chat-empty", width: 520,
              turns: [CommChat.Turn(seq: 0, kind: "tool", ts: Date().timeIntervalSince1970 - 20,
                                    text: "", tool: "Bash",
                                    brief: "List project files")],
              working: true, card: ("scout", "card-start")),
        .init(name: "build-opening", drawing: "agents-chat", turns: [
            said(0, "user", "Plan: /tmp/plan.md\n\nRead that plan first, then build it."),
            said(1, "agent", "I read the plan and started on the first step."),
        ], working: true, card: ("", "card-start")),
        .init(name: "loading", drawing: "agents-chat-loading", loaded: false),
        .init(name: "failed", drawing: "agents-chat-loading", loaded: false, down: true),
        .init(name: "link-lost", drawing: "agents-chat-link-lost", turns: talk, down: true),
        .init(name: "status-lines", drawing: "agents-chat-phase-pill", lines: true),
        .init(name: "cards-asks", drawing: "agents-chat-cards", who: .chief, turns: [
            said(0, "agent", "Vex asks", ["kind": "question", "who": "Vex",
                                           "question": "Push trailhead-api now?"]),
        ], asks: ask),
        .init(name: "cards-answers", drawing: "agents-chat-cards", who: .chief, turns: [
            said(0, "agent", "The forecast is in and both checks passed.",
                 ["kind": "report", "verdicts": ["SHIP"], "checks": ["All 212 tests passed"],
                  "cards": [["id": "forecast", "title": "Pick the forecast service"]],
                  "commits": [["hash": "3c4112cd", "state": "merged", "title": "Read Open-Meteo"]]]),
            said(1, "agent", "Built", ["kind": "milestone", "title": "Pick the forecast service",
                                       "step": "built"]),
        ]),
        .init(name: "work-in-hand", drawing: "agents-chat-cards", who: .chief, turns: [
            said(0, "agent", "Here is the board.",
                 ["kind": "work", "above": "Here is the board.",
                  "counts": ["needs": 1, "building": 2, "queued": 3]]),
        ]),
        .init(name: "pictures", drawing: "agents-sent-pictures", turns: talk),
        .init(name: "history", drawing: "agents-copy-history", turns: long),
        .init(name: "ask-question", drawing: "agents-ask-dock", turns: talk, change: question(1),
              solid: true),
        .init(name: "ask-parts", drawing: "agents-ask-dock", turns: talk, change: question(2)),
        .init(name: "ask-permission", drawing: "agents-ask-dock", turns: talk, permission: true),
        .init(name: "ask-elsewhere", drawing: "agents-ask-dock", turns: talk, change: {
            question(1)(&$0)
            $0.canType = false
        }),
        .init(name: "chat-scrolled-up", drawing: "jump-mac-chief", turns: long, scrolledUp: true),
    ]

    func testDrawTheChats() throws {
        let environment = ProcessInfo.processInfo.environment
        guard let out = environment["DARK_ARMY_LOOK_OUT"] else {
            throw XCTSkip("set DARK_ARMY_LOOK_OUT to draw")
        }
        let folder = URL(fileURLWithPath: out)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let suite = "chat-look-\(UUID().uuidString)"
        CommDrafts.defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        CommDrafts.reset()
        let saved = CardAttachments.dir
        let base = FileManager.default.temporaryDirectory
            .appendingPathComponent("chat-look-\(UUID().uuidString)", isDirectory: true)
            .resolvingSymlinksInPath()
        CardAttachments.dir = base.appendingPathComponent(".dark-army/attachments", isDirectory: true)
        defer {
            CardAttachments.dir = saved
            try? FileManager.default.removeItem(at: base)
            CommDrafts.defaults.removePersistentDomain(forName: suite)
            CommDrafts.defaults = .standard
            CommDrafts.reset()
        }
        var rows: [String] = []
        for var shot in Self.shots {
            if shot.name == "pictures" {
                shot.turns.append(Self.said(4, "user", try picture() + " This overlaps on my phone."))
            }
            for look in ["dark", "light"] {
                for glass in shot.solid ? ["glass", "solid"] : ["glass"] {
                    let file = "\(shot.name)--\(look)--\(glass).png"
                    try draw(shot, look: look, solid: glass == "solid",
                             to: folder.appendingPathComponent(file))
                    let drawing = shot.drawing + (look == "light" ? "--light" : "") + ".webp"
                    let beside = environment["DARK_ARMY_LOOK_DRAWINGS"].map { "\($0)/\(drawing)" } ?? drawing
                    rows.append("<h2>\(file)</h2><img src=\"\(file)\"><img src=\"\(beside)\">")
                }
            }
        }
        try ("<!doctype html><meta charset=\"utf-8\"><style>img{max-width:48%;vertical-align:top}"
             + "</style>" + rows.joined(separator: "\n"))
            .write(to: folder.appendingPathComponent("index.html"), atomically: true, encoding: .utf8)
    }

    /// A made-up screen, where the chat lets a sent picture be read from.
    private func picture() throws -> String {
        let folder = CardAttachments.dir.appendingPathComponent("0a1b2c3d-4e5f", isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let image = NSImage(size: NSSize(width: 300, height: 400), flipped: false) { rect in
            NSColor.systemTeal.setFill()
            rect.fill()
            NSColor.white.setFill()
            NSRect(x: 40, y: 220, width: 180, height: 90).fill()
            return true
        }
        let rep = try XCTUnwrap(image.tiffRepresentation.flatMap(NSBitmapImageRep.init(data:)))
        let url = folder.appendingPathComponent("shot.png")
        try XCTUnwrap(rep.representation(using: .png, properties: [:])).write(to: url)
        return url.path
    }

    private func draw(_ shot: Shot, look: String, solid: Bool, to url: URL) throws {
        let session = Self.session
        if shot.loaded { CommChatFeed.shared.adopt(turns: shot.turns, session: session) }
        CommChatFeed.shared.adoptLink(down: shot.down, session: session)
        ChatStackKind.lazyForTests = solid
        defer {
            CommChatFeed.shared.forget(session)
            ChatStackKind.lazyForTests = false
        }
        var agent = Agent.stub(sessionId: session)
        agent.nickname = "Vex"
        agent.canTerminalInput = true
        agent.startedAt = Self.noon - 600
        shot.change(&agent)
        let client = DaemonClient()
        var snap = Snapshot()
        snap.generatedAt = 1
        if shot.working { snap.agents.running = [agent] } else { snap.agents.waiting = [agent] }
        if !shot.asks.isEmpty {
            snap.mission.chiefAsks = [try JSONDecoder().decode(ChiefAsk.self,
                                                               from: Data(shot.asks.utf8))]
        }
        var prompt: PermissionPrompt?
        if shot.permission {
            prompt = try JSONDecoder().decode(PermissionPrompt.self, from: Data("""
                {"request_id": "p1", "session_id": "\(session)", "tool_name": "Bash",
                 "description": "Run the tests", "input_preview": "swift test"}
                """.utf8))
            snap.permissions = [prompt!]
        }
        if let started = shot.card {
            let card = try JSONDecoder().decode(BoardCard.self, from: Data("""
                {"id": "c1", "title": "Draw the forecast offline", "kind": "\(started.kind)",
                 "summary": "Keep the last forecast on the phone and show when it was read."}
                """.utf8))
            agent.originBy = started.origin
            agent.originCard = card.id
            snap.agents.running = [agent]
            snap.board.cards = [card]
        }
        client.apply(snap, normalized: "one", via: "test")
        let appearance: NSAppearance.Name = look == "light" ? .aqua : .darkAqua
        let window = DemoWindow(size: NSSize(width: shot.width, height: 760),
                                appearance: appearance) {
            Group {
                if shot.lines {
                    VStack(spacing: 0) {
                        ChatStatusLine(phase: .starting)
                        ChatStatusLine(phase: .working, steps: 12,
                                       since: Date().timeIntervalSince1970 - 102)
                        ChatStatusLine(phase: .needsYou)
                        ChatStatusLine(phase: .needsYou, permission: true)
                        ChatStatusLine(phase: .yourTurn, at: Self.noon)
                        ChatStatusLine(phase: .ended, at: Self.noon, clear: {}, name: "Vex")
                    }
                } else {
                    MissionChatPane(session: session, client: client,
                                    status: shot.working ? "running" : "ready",
                                    name: shot.who == .chief ? ChiefAgent.title
                                        : shot.who == .lead ? "Lead Agents (Alpha)" : "Vex · Claude",
                                    chips: shot.who == .lead, chief: shot.who == .chief,
                                    answers: CommAnswers(
                                        agent: agent, category: .waiting, card: nil,
                                        prompt: prompt, actions: RowActions()))
                }
            }
            .environment(\.lookOptions, LookOptions(solidBars: solid))
        }
        defer { window.window.close() }
        window.settle(0.8)
        if shot.scrolledUp {
            func deepest(_ view: NSView) -> NSScrollView? {
                ([view as? NSScrollView] + view.subviews.map(deepest)).compactMap { $0 }
                    .max { ($0.documentView?.frame.height ?? 0) < ($1.documentView?.frame.height ?? 0) }
            }
            let scroll = try XCTUnwrap(deepest(window.host))
            let cg = try XCTUnwrap(CGEvent(scrollWheelEvent2Source: nil, units: .pixel, wheelCount: 1,
                                           wheel1: 600, wheel2: 0, wheel3: 0))
            scroll.scrollWheel(with: try XCTUnwrap(NSEvent(cgEvent: cg)))
            window.settle(0.6)
        }
        try window.write(to: url)
    }
}
