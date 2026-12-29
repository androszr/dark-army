import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// Pictures of the agent's short sheet beside its drawings
/// (`tools/phone_look_pictures.py --test AgentSheetPicturesTests`), skipped
/// unless `DARK_ARMY_LOOK_OUT` is set. The client is never started and has no
/// channel to the Mac; every name and line is invented.
@MainActor
final class AgentSheetPicturesTests: XCTestCase {

    private enum Kind: Equatable {
        case question, questionHeld, permission, working, details, chat
        case questionPart, questionOwn, questionLong, waiting, resting
        case chatQuestion, chatFailed, chatStarted
        case terminal, terminalAsk, terminalLost, terminalEnded
        case newTerminal, newTerminalHeld, olderMac, away

        var screen: AgentScreen {
            switch self {
            case .details: return .details
            case .chat, .chatQuestion, .chatFailed, .chatStarted, .olderMac: return .conversation
            case .terminal, .terminalAsk, .terminalLost, .terminalEnded: return .terminal
            default: return .main
            }
        }
        var onTerminal: Bool { screen == .terminal }
        var asks: Bool {
            [.question, .questionHeld, .questionPart, .questionOwn, .questionLong,
             .chatQuestion, .terminalAsk, .away].contains(self)
        }
    }

    private static let shots: [(String, Kind)] = [
        ("question", .question), ("question-held", .questionHeld),
        ("permission", .permission), ("working", .working), ("details", .details),
        ("chat", .chat), ("question-part", .questionPart), ("question-own", .questionOwn),
        ("question-long", .questionLong), ("waiting", .waiting), ("resting", .resting),
        ("chat-question", .chatQuestion), ("chat-failed", .chatFailed),
        ("terminal", .terminal), ("terminal-ask", .terminalAsk),
        ("terminal-lost", .terminalLost), ("terminal-ended", .terminalEnded),
        ("new-terminal", .newTerminal), ("new-terminal-held", .newTerminalHeld),
        ("older-mac", .olderMac), ("away", .away), ("chat-started", .chatStarted),
    ]
    // `away` is the question away from home: the sheet draws the same there
    // (Face ID is asked at the press), and the index says so.
    private static let repeated: Set<String> = [
        "question", "question-held", "permission", "working", "details", "chat", "chat-started",
    ]

    func testRenderTheAgentSheet() throws {
        let env = ProcessInfo.processInfo.environment
        guard let outPath = env["DARK_ARMY_LOOK_OUT"], !outPath.isEmpty else {
            throw XCTSkip("Set DARK_ARMY_LOOK_OUT to draw the agent sheet.")
        }
        let variant = env["DARK_ARMY_LOOK_VARIANT"] ?? "glass"
        let out = URL(fileURLWithPath: outPath, isDirectory: true)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        UIView.setAnimationsEnabled(false)
        defer { UIView.setAnimationsEnabled(true) }

        for light in [false, true] {
            for (name, kind) in Self.shots
            where variant == "glass" || Self.repeated.contains(name) {
                let file = "\(name)--\(light ? "light" : "dark")--\(variant).png"
                try render(kind, light: light, solid: variant == "solid",
                           contrast: variant == "contrast",
                           largest: variant == "text",
                           to: out.appendingPathComponent(file))
            }
        }
    }

    // MARK: - the invented Mac

    private static func decode<T: Decodable>(_ type: T.Type, _ object: Any) throws -> T {
        try JSONDecoder().decode(T.self, from: JSONSerialization.data(withJSONObject: object))
    }

    private static func questions(_ kind: Kind) -> [[String: Any]] {
        func ask(_ text: String, _ options: [String]) -> [String: Any] {
            ["id": "q1", "text": text, "options": options]
        }
        let plain = ask("The forecast source changed its format. Which way do we go?",
                        ["Read both formats (Recommended)", "Move to the new one",
                         "Keep the old one for now"])
        if kind == .questionPart {
            return [plain, ask("Which days should it show?", ["Three", "Five"]),
                    ask("Keep the old reader?", ["Yes", "No"])]
        }
        if kind == .questionLong {
            let long = "Read both formats for one release, warn where the old one still "
                + "arrives, and take the old reader out in the release after that one"
            return [ask("The forecast source changed its format, and two screens and the "
                        + "widget still read the old one. Which way do we go?",
                        ["\(long).", "Move everything to the new one now, in one change, and "
                         + "accept that an older phone shows no forecast until it updates.",
                         "Keep the old one for now."])]
        }
        return [plain]
    }

    private static func frame(_ kind: Kind) throws -> Snapshot {
        let now = Date().timeIntervalSince1970
        var row: [String: Any] = [
            "session_id": "s-cipher", "nickname": "Cipher", "project": "pocket-weather",
            "provider": "claude", "model": "claude-sonnet-5-6", "branch": "offline-forecast",
            "cwd": "/sample/weather", "can_type": true, "own_terminal": true,
            "can_close": true, "can_hide": true,
            "started_at": now - 1500, "stats": ["duration_seconds": 1500], "quiet_since": now - 250, "context_pct": 34,
            "cost_usd": 1.2, "replyable": true, "channel": true,
            "last_summary": "The offline picture is drawn and checked. "
                + "Say if the grey cloud should stay.",
        ]
        if kind.asks {
            let list = questions(kind)
            row["question"] = list[0]
            row["questions"] = list
        }
        var bucket = "waiting"
        if kind == .chatStarted {
            row["origin_by"] = "card-start"
            row["origin_card"] = "c1"
        }
        if kind == .working || kind == .details || kind == .chat || kind == .chatStarted {
            bucket = "running"
            row["subagents"] = 2
            row["running_tool"] = "Bash"
        }
        if kind == .resting {
            bucket = "finished"
            row["finished_at"] = now - 600
            row["finish_word"] = "done"
            row["can_dismiss"] = true
        }
        var object: [String: Any] = [
            "generated_at": now,
            "agents": [bucket: [row]],
            "board": [
                "available": true,
                "terminal_supported": true, "terminal_stream_supported": true,
                "conversation_supported": kind != .olderMac,
                "tools": ["claude", "codex"], "installed_tools": ["claude", "codex"],
                "cards": [[
                    "id": "c1", "title": "Draw the forecast offline",
                    "session_id": "s-cipher", "column_name": "in_progress",
                    "project": "pocket-weather", "link_state": "live",
                    "summary": "Keep the last forecast on the phone and show when it was read.",
                ]],
            ],
            "enrollment": ["enrolled": [
                ["root": "/sample/weather", "label": "pocket-weather"],
                ["root": "/sample/trail", "label": "trailhead-api"],
            ]],
        ]
        if kind == .permission {
            object["permissions"] = [[
                "request_id": "r1", "session_id": "s-cipher", "tool_name": "Bash",
                "description": "Rebuild the forecast cache",
                "input_preview": "rm -rf build/cache && make forecast",
            ]]
        }
        return try decode(Snapshot.self, object)
    }

    private static func turns(_ kind: Kind) -> [ConversationTurn] {
        let now = Date().timeIntervalSince1970
        var out = [
            ConversationTurn(seq: 0, kind: "user", ts: now - 900,
                             text: "Draw the forecast when there is no signal."),
            ConversationTurn(seq: 1, kind: "agent", ts: now - 800,
                             text: "I will keep the last forecast on the phone and draw it "
                                 + "with the time it was read."),
            ConversationTurn(seq: 2, kind: "user", ts: now - 700, text: "Good. Do that."),
        ]
        if kind != .chatQuestion {
            out.append(ConversationTurn(seq: 3, kind: "agent", ts: now - 300,
                text: "The offline picture is drawn. Two checks are left:\n\n"
                    + "- the widget\n- an empty cache"))
        }
        return out
    }

    // MARK: - one picture

    private struct Host<Content: View>: View {
        @ObservedObject var router: PhoneSheetRouter
        let content: () -> Content

        var body: some View {
            Theme.bg.ignoresSafeArea()
                .sheet(item: Binding(get: { router.presentation },
                                     set: { if $0 == nil { router.close() } })) { _ in
                    content()
                        .environmentObject(router)
                }
        }
    }

    private func render(_ kind: Kind, light: Bool, solid: Bool, contrast: Bool,
                        largest: Bool, to url: URL) throws {
        let client = PhoneClient()
        client.receipts.forget()
        client.answerDrafts.prune(keeping: [])
        client.standForTests(record: try JSONDecoder().decode(PairingRecord.self, from: Data(
            #"{"token":"t","host":"127.0.0.1","port":1,"deviceId":"d"}"#.utf8)),
            away: kind.onTerminal || kind == .away)
        client.snapshot = try Self.frame(kind)
        client.status = .live
        client.clock.lastHeard = Date()
        if kind == .away {
            AwayState.shared.via = .relay
            AwayState.shared.leaseExpiresAt = Date().timeIntervalSince1970 + 3600
        }
        if kind == .chat || kind == .chatQuestion {
            let turns = Self.turns(kind)
            client.conversationCache.apply(
                ConversationPage(available: true, provider: "claude", key: "1", reset: true,
                                 turns: turns, nextSeq: turns.count, total: turns.count),
                session: "s-cipher")
        }
        if kind == .chatStarted {
            client.conversationCache.apply(
                ConversationPage(available: true, provider: "claude", key: "1", reset: true,
                                 turns: [ConversationTurn(seq: 0, kind: "tool",
                                                          ts: Date().timeIntervalSince1970 - 20,
                                                          text: "", tool: "Bash",
                                                          brief: "List project files")],
                                 nextSeq: 1, total: 1),
                session: "s-cipher")
        }
        if kind == .chatFailed {
            client.status = .unreachable
            client.lastError = "Your Mac did not answer."
        }
        defer {
            AwayState.shared.via = .lan
            AwayState.shared.leaseExpiresAt = 0
            AskPress.shared.undoAnswer(session: "s-cipher", question: "q1")
            LookPresses.shared.undo()
            client.receipts.forget()
            client.watchTerminal(nil)
        }

        let router = PhoneSheetRouter()
        let choice = PhoneProjectChoice()
        let outbox = OutboxStore()
        let isNew = kind == .newTerminal || kind == .newTerminalHeld
        let host = Host(router: router) {
            Group {
                if isNew {
                    NewTerminalSheet(client: client, sheets: router,
                                     activeProject: "pocket-weather", open: { _ in })
                        .lookSheet()
                        .presentationDetents([.medium, .large])
                } else {
                    PhoneSheetFrame(client: client, outbox: outbox)
                        .environmentObject(choice)
                }
            }
            // A window made by a test says the app is in the background,
            // which parks the terminal's feed.
            .environment(\.scenePhase, .active)
            .environment(\.lookOptions, LookOptions(solidBars: solid))
            .environment(\.signalGlassAllowed, !solid)
        }
        let window = try show(host, scheme: light ? .light : .dark, contrast: contrast,
                              largest: largest)
        defer {
            router.close()
            wait(0.6)
            close(window)
        }
        wait(0.4)
        let agent = try XCTUnwrap(client.agent(session: "s-cipher"))
        let category: BobPhone.Category = kind == .resting ? .finished
            : (kind == .working || kind == .details || kind == .chat || kind == .chatStarted)
            ? .running : .waiting
        router.show(.agent(agent, category))
        // Before the screen arrives: the page it opens on.
        router.topState?.opensFromMemory = false
        router.topState?.agentScreen = kind.screen
        let key = AnswerDrafts.key(sessionId: "s-cipher", questionId: "q1")
        if kind == .questionOwn { client.answerDrafts.setWriting(key, true) }
        wait(DecryptMotion.screenDuration + DecryptMotion.finalHold + 2.0)
        if kind == .questionPart {
            client.answerDrafts.pick(key, question: 0, option: 0, multi: false)
            client.answerDrafts.setStep(key, 1)
            wait(1.0)
        }
        if kind == .questionHeld {
            let question = try XCTUnwrap(AskPress.question(session: "s-cipher",
                                                          snapshot: client.snapshot))
            Task { @MainActor in
                await AskPress.shared.answer(session: "s-cipher", question: question,
                                             index: 0, client: client)
            }
            wait(1.0)
        }
        if kind == .newTerminalHeld {
            LookPresses.shared.press(id: NewTerminalSheet.pressId,
                                     words: "Starting a terminal") {}
            wait(1.0)
        }
        if kind == .terminal || kind == .terminalAsk || kind == .terminalEnded {
            var frame = TerminalBytesFrame()
            frame.available = true
            frame.painted = true
            frame.bytesRead = 1
            frame.cols = 44
            frame.rows = 30
            frame.data = Data(("$ make forecast\r\n"
                + "reading the last forecast\r\n"
                + "drawing 5 days\r\n"
                + "\u{1b}[32m12 checks passed\u{1b}[0m\r\n$ ").utf8).base64EncodedString()
            frame.exited = kind == .terminalEnded
            client.onTerminalBytes?(frame)
            wait(1.5)
        }
        if kind == .terminalLost {
            for _ in 0..<8 {
                client.onTerminalTrouble?("Your Mac did not answer.")
                wait(0.2)
            }
            wait(1.0)
        }
        try XCTUnwrap(picture(window).pngData()).write(to: url)
    }

    // MARK: - the window

    private func show(_ view: some View, scheme: UIUserInterfaceStyle,
                      contrast: Bool, largest: Bool) throws -> UIWindow {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.windowLevel = .alert + 1
        window.overrideUserInterfaceStyle = scheme
        // Set here as well as on the phone: `simctl ui` is not answered by
        // every simulator.
        if contrast { window.traitOverrides.accessibilityContrast = .high }
        if largest {
            window.traitOverrides.preferredContentSizeCategory = .accessibilityExtraExtraExtraLarge
        }
        window.rootViewController = UIHostingController(rootView: AnyView(view))
        window.makeKeyAndVisible()
        return window
    }

    private func close(_ window: UIWindow) {
        (window.rootViewController as? UIHostingController<AnyView>)?.rootView = AnyView(EmptyView())
        wait(0.3)
        window.rootViewController?.dismiss(animated: false)
        window.rootViewController = nil
        window.isHidden = true
        wait(0.3)
    }

    private func wait(_ seconds: TimeInterval) {
        RunLoop.main.run(until: Date().addingTimeInterval(seconds))
    }

    private func picture(_ window: UIWindow) -> UIImage {
        UIGraphicsImageRenderer(bounds: window.bounds).image { _ in
            window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
        }
    }
}
