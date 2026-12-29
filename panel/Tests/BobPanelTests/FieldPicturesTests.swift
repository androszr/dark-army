import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The message field in each of its states, in a real chat, pictured when
/// `DARK_ARMY_LOOK_OUT` is set: 30 pictures and a page that puts each beside
/// its drawing (`DARK_ARMY_LOOK_DRAWINGS`). Every word is made up and the
/// client is never started.
@MainActor
final class FieldPicturesTests: XCTestCase {
    private struct Shot {
        var name: String
        var drawing: String
        var draft = ""
        var chief = true
        var large = false
        var pictures = 0
        var working = false
        var down = false
        var writes = true
        var solid = false
    }

    private static let long = Array(repeating:
        "When I write a long brief I want to read all of it back, fix a word in the middle "
        + "and still see what he last said.", count: 9).joined(separator: " ")

    private let shots: [Shot] = [
        .init(name: "field-empty", drawing: "agents-composer"),
        .init(name: "field-typing", drawing: "field2-mac-a-states", draft: "Go ahead with the first one"),
        .init(name: "field-long", drawing: "field2-mac-a-states", draft: long, solid: true),
        .init(name: "field-expanded", drawing: "field2-mac-a-states", draft: long, large: true,
              solid: true),
        .init(name: "field-pictures", drawing: "agents-composer",
              draft: "Both screens show the overlap", chief: false, pictures: 2),
        .init(name: "field-near-limit", drawing: "agents-composer",
              draft: String(repeating: "word ", count: 368), chief: false),
        .init(name: "field-over-limit", drawing: "agents-composer",
              draft: String(repeating: "word ", count: 428), chief: false),
        .init(name: "field-working", drawing: "agents-composer", chief: false, working: true),
        .init(name: "field-not-connected", drawing: "agents-composer", down: true),
        .init(name: "field-cannot", drawing: "agents-composer", chief: false, writes: false),
        .init(name: "phrases", drawing: "agents-completion", draft: "/", solid: true),
        .init(name: "phrases-none", drawing: "agents-completion", draft: "/deplo"),
    ]

    func testDrawTheField() throws {
        let environment = ProcessInfo.processInfo.environment
        guard let out = environment["DARK_ARMY_LOOK_OUT"] else {
            throw XCTSkip("set DARK_ARMY_LOOK_OUT to draw")
        }
        let folder = URL(fileURLWithPath: out)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let suite = "field-pictures-\(UUID().uuidString)"
        CommDrafts.defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        CommDrafts.reset()
        CommImageRefs.reset()
        defer {
            CommDrafts.defaults.removePersistentDomain(forName: suite)
            CommDrafts.defaults = .standard
            CommDrafts.reset()
            CommImageRefs.reset()
        }
        var rows: [String] = []
        for shot in shots {
            for look in ["dark", "light"] {
                for glass in shot.solid ? ["glass", "solid"] : ["glass"] {
                    let file = "\(shot.name)--\(look)--\(glass).png"
                    try draw(shot, look: look, solid: glass == "solid",
                             to: folder.appendingPathComponent(file), pictures: folder)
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

    private func draw(_ shot: Shot, look: String, solid: Bool, to url: URL, pictures: URL) throws {
        let session = "field-shot"
        var draft = shot.draft
        for _ in 0..<shot.pictures {
            let art = try XCTUnwrap(NSImage(systemSymbolName: "macwindow", accessibilityDescription: nil)?
                .tiffRepresentation)
            let file = try XCTUnwrap(CommDrop.writeImage(art))
            draft = CommImageRefs.token(for: file.path, scope: session) + " " + draft
        }
        CommDrafts.set(session, draft)
        CommChatFeed.shared.adopt(turns: [
            CommChat.Turn(seq: 0, kind: "user", ts: 1_766_800_000, text: "What is waiting on me?"),
            CommChat.Turn(seq: 1, kind: "agent", ts: 1_766_800_060,
                          text: "Three cards are planned and wait for a lead: two in "
                            + "pocket-weather and one in trailhead-api. Say Go and I hand the "
                            + "first one to an idle lead to plan."),
        ], session: session)
        CommChatFeed.shared.adoptLink(down: shot.down, session: session)
        defer {
            CommChatFeed.shared.forget(session)
            CommDrafts.set(session, "")
            CommImageRefs.forget(session)
        }
        var agent = Agent.stub(sessionId: session)
        agent.nickname = "Vex"
        agent.canTerminalInput = shot.writes
        let client = DaemonClient()
        var snap = Snapshot()
        snap.generatedAt = 1
        if shot.working { snap.agents.running = [agent] } else { snap.agents.sleeping = [agent] }
        client.apply(snap, normalized: "one", via: "test")
        let window = DemoWindow(size: NSSize(width: shot.chief ? 400 : 640, height: 720),
                                appearance: look == "light" ? .aqua : .darkAqua) {
            MissionChatPane(session: session, client: client, status: "ready",
                            name: shot.chief ? ChiefAgent.title : "Vex · Claude",
                            canSend: shot.chief ? nil : shot.writes, chips: false,
                            chief: shot.chief)
                .environment(\.lookOptions, LookOptions(solidBars: solid))
        }
        defer { window.window.close() }
        window.settle(0.5)
        func text(_ view: NSView) -> CyberNSTextView? {
            if let hit = view as? CyberNSTextView { return hit }
            for sub in view.subviews { if let hit = text(sub) { return hit } }
            return nil
        }
        let field = try XCTUnwrap(text(window.host))
        // The list and the large field need the caret; a window that is not
        // key draws none, so no picture catches it mid-blink.
        if !draft.isEmpty {
            window.window.makeFirstResponder(field)
            field.setSelectedRange(NSRange(location: (draft as NSString).length, length: 0))
        }
        window.settle(0.4)
        if shot.large {
            MessageFieldFocus.shared.expand()
            window.settle(0.4)
        }
        try window.write(to: url)
    }
}
