import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The Chief Agent's column, pictured beside the signed-off drawings when
/// `DARK_ARMY_LOOK_OUT` is set (`DARK_ARMY_LOOK_DRAWINGS` names their
/// folder). Every question is made up and the client is never started.
@MainActor
final class ChiefColumnRenderTests: XCTestCase {
    private struct Shot {
        let name: String
        var width: CGFloat = 340
        var text = DynamicTypeSize.large
        var drawing = "shell-question-queue"
        let asks: [ChiefAsk]
        /// The session that is his while he asks.
        var asking = ""
        var offDuty = false
        var tiles = false
        var side = ChiefSide.queue
        /// Presses made before the picture is taken.
        var press: @MainActor (AskPresses, Snapshot) -> Void = { _, _ in }
    }

    private func ask(_ id: String, _ who: String, _ question: String, lane: String = "blocking",
                     bulk: Bool = false) -> ChiefAsk {
        ChiefAsk(id: id, who: who, question: question, about: "The toy station is half built.",
                 options: [.init(label: "Paint it green", detail: "The paint is on the bench."),
                           .init(label: "Leave it as it is", detail: "Nothing changes.")],
                 at: Date().timeIntervalSince1970 - 300, lane: lane, group: who, groupLabel: who,
                 groupBulk: bulk, expiresAt: lane == "next" ? Date().timeIntervalSince1970 + 7_200 : 0)
    }

    private func shots() -> [Shot] {
        let blocking = ask("a", "Vex", "Which colour does the station get?")
        let risky = ask("r", "Forge", "Buy the pretend timetable board?", lane: "risky")
        let first = ask("n1", "Hex", "Oil the toy crane?", lane: "next", bulk: true)
        let second = ask("n2", "Hex", "Count the marbles again?", lane: "next", bulk: true)
        var asleep = ask("s", "Relay", "Rename the little train?")
        asleep.snoozedUntil = Date().timeIntervalSince1970 + 3_600
        var parts = ask("p", "Vex", "Two things about the bench")
        parts.questions = ["Which side?", "Which wood?"].map {
            ChiefAskPart(question: $0, header: "Bench", options: parts.options)
        }
        let column = "shell-chief-column"
        return [
            Shot(name: "chief-column", drawing: column, asks: [blocking, risky], asking: "cipher-1",
                 side: .chat),
            Shot(name: "chief-column-permission", drawing: column, asks: [blocking],
                 asking: "ledger-1"),
            Shot(name: "question-queue", asks: [blocking, risky, first, second, asleep]),
            Shot(name: "queue-side", drawing: column, asks: [first, second], side: .queue),
            Shot(name: "queue-zero", asks: [], side: .queue),
            Shot(name: "queue-snoozed", asks: [asleep], side: .queue),
            Shot(name: "queue-held", asks: [blocking]) { presses, _ in
                presses.answer(ChiefQueueRules.card(blocking, now: Date()), option: 0,
                               from: .queue, byKey: false) },
            Shot(name: "queue-group", asks: [first, second]) { presses, _ in
                presses.answerAll([first, second], group: "Hex", from: .queue) },
            Shot(name: "queue-parts", asks: [parts]),
            Shot(name: "queue-refused", asks: [risky]) { presses, _ in
                presses.answer(ChiefQueueRules.card(risky, now: Date()), option: 0,
                               from: .queue, byKey: false) },
            Shot(name: "column-empty", asks: []),
            Shot(name: "column-off-duty", drawing: column, asks: [], offDuty: true),
            Shot(name: "column-own-page", drawing: column, asks: [blocking], tiles: true),
            Shot(name: "column-largest", width: 300, text: .accessibility2,
                 asks: [blocking, risky, first, second]),
        ]
    }

    private func view(_ shot: Shot) throws -> some View {
        let client = DaemonClient()
        client.context.settings.commChat = true
        var picture = try AskFixtures.snapshot()
        picture.generatedAt += 1
        // The fixture has no mission section; left marked as carried, `apply`
        // would put the client's empty one over this one.
        picture.carried.remove(.mission)
        picture.mission.available = true
        picture.mission.tabs = shot.offDuty ? [] : [
            MissionTab(id: "chief", sessionId: shot.asking.isEmpty ? "chief-1" : shot.asking,
                       alive: true, chief: true)]
        picture.mission.chiefAsks = shot.asks
        picture.mission.chiefQueueSnoozeChoices = [.init(key: "hour", label: "For an hour")]
        client.apply(picture, normalized: "column-\(shot.name)", via: "test")
        MissionTabChoice.shared.chiefSide = shot.side
        let presses = AskPresses(
            seconds: 60,
            send: { _ in ActionResult(ok: false, detail: "Forge has already gone home.") },
            snapshot: { picture }, track: { _, _ in }, countUndo: { _ in })
        shot.press(presses, picture)
        return ChiefColumn(
            client: client, missionShown: shot.tiles,
            hasOwnQuestion: ChiefOwnQuestionRules.row(in: picture) != nil, onOpenChief: {},
            onTerminal: shot.offDuty ? nil : {},
            asks: {
                ChiefQueueList(asks: shot.asks,
                               snoozeChoices: picture.mission.chiefQueueSnoozeChoices,
                               onSnooze: { _, _ in "" }, onDismiss: { _ in "" },
                               onChat: { _ in }, presses: presses)
            },
            chat: { Color.clear },
            agents: { width, _ in
                AgentsColumn(client: client, board: BoardState(), needs: NeedsYou(items: []),
                             sessionCards: [:], width: width, onOpen: { _ in },
                             onShowCard: { _ in }, onJump: { _ in },
                             state: AgentsColumnState(), presses: LookPresses())
            })
            .environment(\.dynamicTypeSize, shot.text)
    }

    func testRenderPicturesOnRequest() throws {
        let env = ProcessInfo.processInfo.environment
        guard let outPath = env["DARK_ARMY_LOOK_OUT"], !outPath.isEmpty else {
            throw XCTSkip("Set DARK_ARMY_LOOK_OUT to write the column's pictures.")
        }
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let out = URL(fileURLWithPath: outPath, isDirectory: true)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        let drawings = env["DARK_ARMY_LOOK_DRAWINGS"].map { URL(fileURLWithPath: $0) }
        MissionTabChoice.shared.selected = "chief"
        defer {
            MissionTabChoice.shared.selected = ""
            MissionTabChoice.shared.chiefSide = .chat
        }
        var rows: [String] = []
        for shot in shots() {
            let size = NSSize(width: shot.width, height: 900)
            for dark in [true, false] {
                let stem = "\(shot.name)--\(dark ? "dark" : "light")"
                let column = try view(shot)
                let window = DemoWindow(size: size, appearance: dark ? .darkAqua : .aqua) {
                    column.frame(width: size.width, height: size.height)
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
        <!doctype html><meta charset="utf-8"><title>The Chief Agent's column</title>
        <style>body{font:13px -apple-system,sans-serif;background:#222;color:#eee;margin:20px}
        .row{display:flex;gap:16px;align-items:flex-start}.row>div{width:50%}
        img{max-width:100%;margin-bottom:8px}</style>
        <h1>The Chief Agent's column: built (left) beside the signed-off drawings (right)</h1>
        \(rows.joined(separator: "\n"))
        """.write(to: out.appendingPathComponent("index.html"), atomically: true, encoding: .utf8)
        XCTAssertGreaterThanOrEqual(rows.count, 24)
    }
}
