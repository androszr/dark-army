import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The card's window, pictured beside the signed-off drawings when
/// `DARK_ARMY_LOOK_OUT` is set (`DARK_ARMY_LOOK_DRAWINGS` names their
/// folder). Every card is made up and the client is never started.
@MainActor
final class CardWindowPicturesTests: XCTestCase {
    struct Shot {
        let name: String
        let size: NSSize
        let drawing: String
        var bothSchemes = false
        var prepare: @MainActor (Made) -> Void = { _ in }
        let card: BoardCard
    }

    /// One made-up card with everything its window reads.
    struct Made {
        let client: DaemonClient
        let state: BoardState
        let model: CardWindowModel
        let presses: LookPresses
        let card: BoardCard

        var view: CardWindowView {
            CardWindowView(client: client, state: state, card: card, model: model,
                           presses: presses, transport: { _ in ActionResult(ok: true, detail: "") })
        }
    }

    private var root = ""

    override func setUpWithError() throws {
        let folder = FileManager.default.temporaryDirectory
            .appendingPathComponent("card-window-pictures-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        root = folder.resolvingSymlinksInPath().path
        try """
        # Plan the toy railway timetable

        ## In plain words

        The little station gets a timetable that is easy to read.

        ## What this does

        - Every train stands on its own line.
        - A late train says how late it is.

        ## Technical detail

        One table, one row for each train.
        """.write(toFile: root + "/plan.md", atomically: true, encoding: .utf8)
    }

    override func tearDown() {
        try? FileManager.default.removeItem(atPath: root)
    }

    private func card(_ column: String, _ title: String,
                      _ change: (inout BoardCard) -> Void = { _ in }) -> BoardCard {
        BoardTileTests.card("p1", column) {
            $0.title = title
            $0.project = "garden-planner"
            $0.root = root
            $0.tool = "claude"
            $0.summary = "The little station gets a timetable that is easy to read."
            $0.prompt = "Draw one line for each train. Say how late a late train is."
            $0.planPath = column == "prep" ? "" : root + "/plan.md"
            change(&$0)
        }
    }

    private func make(_ card: BoardCard) -> Made {
        let client = DaemonClient()
        var board = Board()
        board.available = true
        board.dispatchEnabled = true
        board.tools = ["claude", "codex"]
        board.projects = [BoardProject(name: "garden-planner", root: root)]
        board.cards = [card]
        client.snapshot.board = board
        client.boardFeed.take(client.snapshot)
        let state = BoardState()
        state.openEditor(card, client: client)
        return Made(client: client, state: state,
                    model: state.cardModel ?? CardWindowModel(card: card),
                    presses: LookPresses(seconds: 60, count: { _ in }), card: card)
    }

    private let working: (inout BoardCard) -> Void = {
        $0.linkState = "live"
        $0.sessionId = "s"
        $0.beingWorked = true
    }

    private func rows() -> [Shot] {
        func row(_ name: String, _ card: BoardCard,
                 _ prepare: @escaping @MainActor (Made) -> Void = { _ in }) -> Shot {
            Shot(name: "row-" + name, size: NSSize(width: 1080, height: 110),
                 drawing: "board-card-merge", bothSchemes: true, prepare: prepare,
                 card: card)
        }
        let planned = card("backlog", "Plan the toy railway timetable")
        return [
            row("start", planned),
            row("answer", card("in_progress", "Sort the pretend library shelf") {
                self.working(&$0)
                $0.decisionDue = true
                $0.decisionQuestion = "Which shelf comes first?"
            }),
            row("done", card("in_progress", "Water the imaginary ferns") {
                $0.beingWorked = false }),
            row("review-merge", card("done", "Trim the paper hedge") {
                $0.worktreeBranch = "card/b"; $0.reviewMergeOffered = true }),
            row("queued", card("backlog", "Stack the example crates") {
                $0.queueState = "queued"; $0.queuePlace = 2 }),
            row("reviewing", card("done", "Mend the toy fence") {
                $0.reviewMergeRunning = true }),
            row("building", card("in_progress", "Count the demo marbles", working)),
            row("held", planned) {
                $0.view.actions.press(.start, $0.card, via: .cardWindow) },
            row("merged", card("done", "Brush the model horse") {
                $0.mergeState = "merged" }),
            row("refused", planned) {
                $0.state.refuse("p1", "No places are free. It starts when one is.",
                                press: .start)
                $0.state.retryOffers["p1"] = .init(verb: "board_dispatch", code: "busy") },
        ]
    }

    private func windows() -> [Shot] {
        let size = NSSize(width: 1080, height: 760)
        let building = card("in_progress", "Count the demo marbles", working)
        let planned = card("backlog", "Plan the toy railway timetable")
        return [
            Shot(name: "summary-building", size: size, drawing: "board-card-summary",
                 bothSchemes: true, card: building),
            Shot(name: "summary-decision", size: size, drawing: "board-card-decision",
                 card: card("in_progress", "Sort the pretend library shelf") {
                     self.working(&$0)
                     $0.decisionDue = true
                     $0.decisionQuestion = "Which shelf comes first, the tall one or the low one?"
                 }),
            Shot(name: "plan-approve", size: size, drawing: "board-card-plan", bothSchemes: true,
                 prepare: { $0.model.page = .tab(.plan) }, card: planned),
            Shot(name: "work", size: size, drawing: "board-card-work",
                 prepare: { $0.model.page = .tab(.work) }, card: building),
            Shot(name: "messages", size: size, drawing: "board-card-messages",
                 prepare: { $0.model.page = .messages }, card: building),
            Shot(name: "edit", size: size, drawing: "board-card-edit", bothSchemes: true,
                 prepare: { $0.model.page = .edit }, card: planned),
            Shot(name: "narrow-long-name",
                 size: NSSize(width: CardWindowMetrics.minWidth,
                              height: CardWindowMetrics.minHeight),
                 drawing: "board-card-window--states",
                 card: card("backlog", "Plan the toy railway timetable and then check every "
                            + "made-up corner of the station twice over")),
        ]
    }

    func testRenderPicturesOnRequest() throws {
        let env = ProcessInfo.processInfo.environment
        guard let outPath = env["DARK_ARMY_LOOK_OUT"], !outPath.isEmpty else {
            throw XCTSkip("Set DARK_ARMY_LOOK_OUT to write the card window's pictures.")
        }
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let out = URL(fileURLWithPath: outPath, isDirectory: true)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        let drawings = env["DARK_ARMY_LOOK_DRAWINGS"].map { URL(fileURLWithPath: $0) }
        var rows: [String] = []
        var written = 0

        func draw(_ shot: Shot, dark: Bool, solid: Bool) throws {
            let stem = "\(shot.name)--\(dark ? "dark" : "light")--\(solid ? "solid" : "glass")"
            var look = LookOptions()
            look.solidBars = solid
            let made = make(shot.card)
            shot.prepare(made)
            let window = DemoWindow(size: shot.size, appearance: dark ? .darkAqua : .aqua) {
                made.view
                    .frame(width: shot.size.width, height: shot.size.height,
                           alignment: .topLeading)
                    .clipped()
                    .background(Look.canvas)
                    .environment(\.lookOptions, look)
                    .environment(\.agentChatterRunning, false)
            }
            defer { window.close() }
            window.settle(0.5)
            try window.write(to: out.appendingPathComponent("\(stem).png"))
            written += 1
            let drawing = drawings.map {
                "<img src=\"\($0.appendingPathComponent("\(shot.drawing).webp").absoluteString)\">"
            } ?? "(no drawing folder given)"
            rows.append("<h2>\(stem)</h2><div class=row><div><img src=\"\(stem).png\"></div>"
                        + "<div>\(drawing)</div></div>")
        }

        for shot in self.rows() + windows() {
            for dark in shot.bothSchemes ? [true, false] : [true] {
                for solid in [false, true] { try draw(shot, dark: dark, solid: solid) }
            }
        }
        try """
        <!doctype html><meta charset="utf-8"><title>The card's window</title>
        <style>body{font:13px -apple-system,sans-serif;background:#222;color:#eee;margin:20px}
        .row{display:flex;gap:16px;align-items:flex-start}.row>div{width:50%}
        img{width:100%;margin-bottom:8px}</style>
        <h1>The card's window: built (left) beside the signed-off drawings (right)</h1>
        \(rows.joined(separator: "\n"))
        """.write(to: out.appendingPathComponent("index.html"), atomically: true,
                  encoding: .utf8)
        XCTAssertGreaterThanOrEqual(written, 60)
    }
}
