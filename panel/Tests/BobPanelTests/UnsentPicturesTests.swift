import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// Messages not sent, the one microphone and the closed Lead page, pictured
/// when `DARK_ARMY_LOOK_OUT` is set: 14 pictures and a page that puts each
/// beside its drawing (`DARK_ARMY_LOOK_DRAWINGS`). Every word is made up, no
/// microphone is opened and the client is never started.
@MainActor
final class UnsentPicturesTests: XCTestCase {
    private static let shots: [(name: String, drawing: String)] = [
        ("not-sent", "agents-message-queue"), ("field-listening", "agents-composer"),
        ("field-mic-off", "agents-composer"), ("lead-off", "agents-lead-closed"),
        ("lead-starting", "agents-lead-closed"), ("lead-too-old", "agents-lead-closed"),
        ("lead-refused", "agents-lead-closed"),
    ]
    private static let session = "mira-1"

    func testDrawTheUnsent() throws {
        let environment = ProcessInfo.processInfo.environment
        guard let out = environment["DARK_ARMY_LOOK_OUT"] else {
            throw XCTSkip("set DARK_ARMY_LOOK_OUT to draw")
        }
        let folder = URL(fileURLWithPath: out)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let suite = "unsent-pictures-\(UUID().uuidString)"
        CommDrafts.defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        CommDrafts.reset()
        CommImageRefs.reset()
        ChatUnsent.shared.reload()
        defer {
            CommDrafts.defaults.removePersistentDomain(forName: suite)
            CommDrafts.defaults = .standard
            CommDrafts.reset()
            CommImageRefs.reset()
            ChatUnsent.shared.reload()
        }
        var rows: [String] = []
        for shot in Self.shots {
            for look in ["dark", "light"] {
                let file = "\(shot.name)--\(look)--glass.png"
                try draw(shot.name, look: look, to: folder.appendingPathComponent(file))
                let drawing = shot.drawing + (look == "light" ? "--light" : "") + ".webp"
                let beside = environment["DARK_ARMY_LOOK_DRAWINGS"].map { "\($0)/\(drawing)" } ?? drawing
                rows.append("<h2>\(file)</h2><img src=\"\(file)\"><img src=\"\(beside)\">")
            }
        }
        XCTAssertEqual(rows.count, 14)
        try ("<!doctype html><meta charset=\"utf-8\"><style>img{max-width:48%;vertical-align:top}"
             + "</style>" + rows.joined(separator: "\n"))
            .write(to: folder.appendingPathComponent("index.html"), atomically: true, encoding: .utf8)
    }

    private func draw(_ name: String, look: String, to url: URL) throws {
        let session = Self.session
        let client = DaemonClient()
        defer {
            CommChatFeed.shared.forget(session)
            for record in ChatUnsent.shared.records(session) { ChatUnsent.shared.remove(record.id) }
            #if DEBUG
            MessageMicModel.listenerForTests = nil
            #endif
        }
        let page: ClosedChat?
        switch name {
        case "lead-off": page = .leadOff(refused: "")
        case "lead-refused": page = .leadOff(refused: "Dark Army is not allowed to start sessions.")
        case "lead-starting": page = .starting(name: CommChat.title, target: .lead(""))
        case "lead-too-old": page = .tooOld
        default: page = nil
        }
        if page == nil { try converse(client, unsent: name == "not-sent") }
        #if DEBUG
        let listener = MicListener()
        listener.transcript = "which cards are waiting on me today"
        listener.refusal = name == "field-mic-off" ? .consent : nil
        MessageMicModel.listenerForTests = { listener }
        #endif
        let window = DemoWindow(size: NSSize(width: 720, height: 620),
                                appearance: look == "light" ? .aqua : .darkAqua) {
            if let page {
                ClosedChatPage(page: page, client: client, open: {})
            } else {
                MissionChatPane(session: session, client: client, status: "ready",
                                name: "Mira · Claude", canSend: true, chips: false)
            }
        }
        defer { window.window.close() }
        window.settle(0.5)
        if name.hasPrefix("field-") {
            func probe(_ view: NSView) -> HoldProbeView? {
                if let hit = view as? HoldProbeView { return hit }
                for sub in view.subviews { if let hit = probe(sub) { return hit } }
                return nil
            }
            try XCTUnwrap(probe(window.host)).onDown?()
            window.settle(0.4)
        }
        try window.write(to: url)
        TalkMic.cancelHold?()
        // The words that stood there before the hold are kept again.
        window.settle(0.2)
    }

    private func converse(_ client: DaemonClient, unsent: Bool) throws {
        let session = Self.session
        CommChatFeed.shared.adopt(turns: [
            CommChat.Turn(seq: 0, kind: "user", ts: 1_766_800_000, text: "How is trailhead-api?"),
            CommChat.Turn(seq: 1, kind: "agent", ts: 1_766_800_060,
                          text: "The map tiles load. Vex checks the offline part now."),
        ], session: session)
        var agent = Agent.stub(sessionId: session)
        agent.nickname = "Mira"
        agent.canTerminalInput = true
        if unsent {
            let refused = ChatUnsent.Record(text: "Keep the old wording for one release")
            ChatUnsent.shared.add(refused, chat: session)
            ChatUnsent.shared.refuse(refused.id, reason: "That agent's tab is gone.", cause: .refused)
            ChatUnsent.shared.add(ChatUnsent.Record(text: "Then tell Cipher about pocket-weather",
                                                    state: .waiting), chat: session)
            agent.messageQueue = try JSONDecoder().decode(MessageQueue.self, from: Data("""
                {"headline": "1 message waits", "items": [{"group": "waiting", "label": "you",
                 "status": "goes in when it stops", "excerpt": "Also check the wind"}]}
                """.utf8))
        }
        var snap = Snapshot()
        snap.generatedAt = 1
        snap.agents.waiting = [agent]
        client.apply(snap, normalized: "one", via: "test")
    }
}
