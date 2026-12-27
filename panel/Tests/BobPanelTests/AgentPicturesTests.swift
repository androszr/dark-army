import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The list beside the Chief Agent, pictured beside the signed-off drawings
/// when `DARK_ARMY_LOOK_OUT` is set (`DARK_ARMY_LOOK_DRAWINGS` names their
/// folder). Every agent is made up and the client is never started.
@MainActor
final class AgentPicturesTests: XCTestCase {
    private struct Shot {
        let name: String
        var size = NSSize(width: 560, height: 900)
        var drawing = "agents-fleet-tiles"
        var text = DynamicTypeSize.large
        var overlay = false
        /// Two projects, `toys` and `trains`.
        var project = ""
        var link = Link.live
        var restart = false
        var refused = false
        var edit: (inout Snapshot) -> Void = { _ in }

        enum Link { case live, connecting, silent }
    }

    private let now = Date().timeIntervalSince1970

    private func agent(_ id: String, _ name: String, _ work: String, project: String,
                       minutes: Double, percent: Double, idle: Double = 0,
                       _ edit: (inout Agent) -> Void = { _ in }) -> Agent {
        var agent = Agent.stub(sessionId: id)
        agent.nickname = name
        agent.name = work
        agent.project = project
        agent.startedAt = now - minutes * 60
        agent.metrics.ctxUsedPct = percent
        agent.idleSeconds = idle
        agent.canJump = true
        edit(&agent)
        return agent
    }

    private func card(_ id: String, _ title: String, _ project: String, session: String,
                      lead: String = "") -> BoardCard {
        var card = BoardCard()
        card.id = id
        card.title = title
        card.project = project
        card.sessionId = session
        card.column = "in_progress"
        card.leadLabel = lead
        return card
    }

    private func picture() -> Snapshot {
        var s = Snapshot()
        s.generatedAt = now
        s.agentsStamp = now
        s.mission = MissionSection(available: true, alive: true, sessionId: "alpha")
        s.mission.tabs = [MissionTab(id: "t1", sessionId: "bravo", alive: true)]
        s.agents.running = [
            agent("alpha", "Alpha", "Reviewing two cards", project: "", minutes: 90, percent: 38),
            agent("vex", "Vex", "Failed links get a Retry button", project: "toys",
                  minutes: 21, percent: 61),
            agent("hex", "Hex", "A wider box for the marbles", project: "trains",
                  minutes: 8, percent: 72),
        ]
        s.agents.waiting = [
            agent("cipher", "Cipher", "A window for the toy weather", project: "toys",
                  minutes: 46, percent: 46, idle: 240) {
                $0.lastSummary = "Which pretend forecast shall it read?"
            },
            agent("ledger", "Ledger", "Sort the train tickets", project: "trains",
                  minutes: 30, percent: 93, idle: 120) { $0.waitingReason = "failure" },
        ]
        s.agents.sleeping = [
            agent("bravo", "Bravo", "Waiting for the next card", project: "", minutes: 80,
                  percent: 22, idle: 60),
            agent("relay", "Relay", "Read the station sign", project: "toys", minutes: 200,
                  percent: 10, idle: 900),
        ]
        s.agents.finished = [agent("forge", "Forge", "Paint the crane", project: "trains",
                                   minutes: 55, percent: 40) { $0.alive = false }]
        var gone = card("g", "Paint the crane", "trains", session: "forge", lead: "Bravo")
        gone.needsYou = true
        s.board.cards = [
            card("v", "Failed links get a Retry button", "toys", session: "vex", lead: "Alpha"),
            card("h", "A wider box for the marbles", "trains", session: "hex", lead: "Alpha"),
            gone]
        s.board.projects = (try? JSONDecoder().decode([BoardProject].self, from: Data(
            #"[{"name":"toys","root":"/toys"},{"name":"trains","root":"/trains"}]"#.utf8))) ?? []
        return s
    }

    private func shots() -> [Shot] {
        let long = "Lokomotivführerstandsmitfahrtbescheinigung for every corner of the station"
        return [
            Shot(name: "tiles"),
            Shot(name: "tiles-filter", project: "toys"),
            Shot(name: "tiles-long-names", size: NSSize(width: 340, height: 900)) {
                $0.agents.running[1].nickname = "Lokomotivführerin"
                $0.board.cards[0].title = long
                $0.agents.waiting[0].lastSummary = long
            },
            Shot(name: "tiles-largest-text", size: NSSize(width: 300, height: 900),
                 text: .accessibility2),
            Shot(name: "tiles-restart-held", drawing: "agents-fleet-tiles--empty", restart: true),
            Shot(name: "tiles-refused", refused: true),
            Shot(name: "rows-narrow", size: NSSize(width: 340, height: 600),
                 drawing: "agents-fleet-tiles--narrow", overlay: true),
            Shot(name: "empty", drawing: "agents-fleet-tiles--empty") {
                $0 = Snapshot()
                $0.generatedAt = 2
            },
            Shot(name: "connecting", drawing: "agents-fleet-tiles--empty", link: .connecting),
            Shot(name: "silent", link: .silent),
            Shot(name: "state-marks", size: NSSize(width: 340, height: 900),
                 drawing: "agents-state-mark"),
        ]
    }

    private func view(_ shot: Shot) -> some View {
        let client = DaemonClient()
        var picture = picture()
        shot.edit(&picture)
        if shot.link != .connecting {
            client.connected = true
            client.snapshot = picture
        }
        if shot.link == .silent {
            client.connected = false
            client.refreshLink(now: Date().addingTimeInterval(3_600))
        }
        let state = AgentsColumnState(), board = BoardState()
        state.project = shot.project
        let presses = LookPresses(seconds: 60) { _ in }
        let waiting = (picture.agents.waiting).map(\.sessionId)
        let list = AgentsColumn(
            client: client, board: board, needs: AgentFixtures.needs(waiting),
            sessionCards: picture.board.cardsBySession(), width: shot.size.width,
            overlay: shot.overlay, onOpen: { _ in }, onShowCard: { _ in }, onJump: { _ in },
            onNewTerminal: {}, state: state, presses: presses)
        let gone = AgentOrder.groups(snapshot: picture,
                                     sessionCards: picture.board.cardsBySession(),
                                     needs: NeedsYou(items: []))
            .flatMap(\.tiles).first(where: \.gone)
        if shot.restart, let gone { list.restart(gone) }
        if shot.refused {
            state.restarted = ["g"]
            board.refusals["g"] = "Every place for an agent is taken."
        }
        return VStack(spacing: 0) {
            list
            Spacer(minLength: 0)
        }
        .overlay(alignment: .bottom) {
            if let press = presses.current {
                LookUndoToast(press: press, seconds: 60, bindsKey: false) {}.padding(16)
            }
        }
        .environment(\.dynamicTypeSize, shot.text)
    }

    func testRenderPicturesOnRequest() throws {
        let env = ProcessInfo.processInfo.environment
        guard let outPath = env["DARK_ARMY_LOOK_OUT"], !outPath.isEmpty else {
            throw XCTSkip("Set DARK_ARMY_LOOK_OUT to write the list's pictures.")
        }
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let was = PanelPlacement.agentsLook()
        PanelPlacement.saveAgentsLook(.tiles)
        defer { PanelPlacement.saveAgentsLook(was) }
        let out = URL(fileURLWithPath: outPath, isDirectory: true)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        let drawings = env["DARK_ARMY_LOOK_DRAWINGS"].map { URL(fileURLWithPath: $0) }
        var rows: [String] = []
        for shot in shots() {
            for dark in [true, false] {
                let stem = "\(shot.name)--\(dark ? "dark" : "light")"
                let list = view(shot)
                let window = DemoWindow(size: shot.size, appearance: dark ? .darkAqua : .aqua) {
                    list.frame(width: shot.size.width, height: shot.size.height, alignment: .top)
                        .background(Look.canvas)
                        .environment(\.agentChatterRunning, false)
                }
                defer { window.close() }
                window.settle(0.5)
                try window.write(to: out.appendingPathComponent("\(stem).png"))
                let drawing = drawings.map {
                    let file = $0.appendingPathComponent("\(shot.drawing).webp")
                    return "<img src=\"\(file.absoluteString)\">"
                } ?? "(no drawing folder given)"
                rows.append("<h2>\(stem)</h2><div class=row><div><img src=\"\(stem).png\">"
                            + "</div><div>\(drawing)</div></div>")
            }
        }
        try """
        <!doctype html><meta charset="utf-8"><title>The list beside the Chief Agent</title>
        <style>body{font:13px -apple-system,sans-serif;background:#222;color:#eee;margin:20px}
        .row{display:flex;gap:16px;align-items:flex-start}.row>div{width:50%}
        img{max-width:100%;margin-bottom:8px}</style>
        <h1>The list beside the Chief Agent: built (left) beside the signed-off drawings (right)</h1>
        \(rows.joined(separator: "\n"))
        """.write(to: out.appendingPathComponent("index.html"), atomically: true, encoding: .utf8)
        XCTAssertGreaterThanOrEqual(rows.count, 22)
    }
}
