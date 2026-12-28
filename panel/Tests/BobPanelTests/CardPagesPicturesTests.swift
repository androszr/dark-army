import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The insides of a card's three pages, pictured beside the signed-off
/// drawings when `DARK_ARMY_LOOK_OUT` is set (`DARK_ARMY_LOOK_DRAWINGS` names
/// their folder). Every card is made up and the client is never started.
@MainActor
final class CardPagesPicturesTests: XCTestCase {
    private struct Shot {
        let name: String
        let size: NSSize
        let drawing: String
        var window = false
        let view: AnyView
    }

    private var root = ""

    override func setUpWithError() throws {
        let folder = FileManager.default.temporaryDirectory
            .appendingPathComponent("card-pages-pictures-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        root = folder.resolvingSymlinksInPath().path
        try """
        # Plan the toy railway timetable

        - **Stages:** Draw | Check | Print

        ## In plain words

        The little station gets a timetable that is easy to read.

        ## What this does

        - Every train stands on its own line.
        - A late train says how late it is.

        ## Technical detail

        ## Files to change

        | File | Change |
        |---|---|
        | `station/timetable.txt` | One row for each train |
        """.write(toFile: root + "/plan.md", atomically: true, encoding: .utf8)
    }

    override func tearDown() { try? FileManager.default.removeItem(atPath: root) }

    private func card(_ column: String, _ title: String,
                      _ change: (inout BoardCard) -> Void = { _ in }) -> BoardCard {
        BoardTileTests.card("p1", column) {
            $0.title = title
            $0.project = "garden-planner"
            $0.root = root
            $0.summary = "The little station gets a timetable that is easy to read."
            $0.prompt = "Draw one line for each train."
            $0.planPath = column == "prep" ? "" : root + "/plan.md"
            change(&$0)
        }
    }

    private func window(_ card: BoardCard, _ snapshot: Snapshot = Snapshot(),
                        text: DynamicTypeSize = .large,
                        _ prepare: (DaemonClient, CardWindowModel) -> Void = { _, _ in })
        -> AnyView {
        let client = DaemonClient()
        client.snapshot = snapshot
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
        let model = state.cardModel(card.id) ?? CardWindowModel(card: card)
        prepare(client, model)
        return AnyView(CardWindowView(client: client, state: state, card: card, model: model,
                                      presses: LookPresses(seconds: 60, count: { _ in }),
                                      transport: { _ in ActionResult(ok: true, detail: "") })
            .environment(\.dynamicTypeSize, text))
    }

    private let working: (inout BoardCard) -> Void = {
        $0.linkState = "live"
        $0.sessionId = "s"
        $0.beingWorked = true
    }

    private func timeline() throws -> CardTimelineReport {
        try AskFixtures.decode([
            "available": true, "generated_at": 7_200,
            "steps": [["key": "created", "label": "Added", "at": 0],
                      ["key": "started", "label": "Started", "at": 3_600]],
        ] as [String: Any], as: CardTimelineReport.self)
    }

    private func outcome(_ revision: Int) throws -> OutcomeReport {
        try AskFixtures.decode([
            "available": true, "card_id": "p1",
            "card": ["card_id": "p1", "revision": revision, "objective": [
                "beneficiary": "The station master",
                "success_criterion": "Every train can be read from the bench"]],
            "events": [["id": 1, "ts": 3_600, "kind": "submitted",
                        "evidence": "All 12 trains were read out from the bench."]],
        ] as [String: Any], as: OutcomeReport.self)
    }

    private func outcomeView(_ report: OutcomeReport, held: Int, note: String) -> AnyView {
        let made = card("done", "Plan the toy railway timetable") { $0.outcomeRevision = held }
        let model = CardWindowModel(card: made)
        model.editor.draft.outcomeRevision = held
        model.editor.draft.outcome = report.card?.objective ?? OutcomeObjective()
        model.editor.draft.outcomeAsLoaded = model.editor.draft.outcome
        model.editor.draft.outcomeLoaded = true
        model.outcomeNote = note
        return page(CardPart("Is this what you wanted?") {
            OutcomeEditor(client: DaemonClient(), state: BoardState(), model: model, card: made,
                          part: .reading, shown: report)
        })
    }

    private func page(_ view: some View) -> AnyView { AnyView(view.padding(20)) }

    private func road(_ card: BoardCard, wide: Bool) throws -> AnyView {
        let steps = CardJourney.steps(card: card, report: try timeline())
        return page(CardStatePanel(BoardTileTests.reading(.building, detail: "Counting trains.",
                                                          progress: 0.4,
                                                          timeLeft: "about 6 minutes left")) {
            CardRoad(stops: CardRoad.stops(steps, marks: []), wide: wide,
                     spoken: CardJourney.spoken(steps))
        })
    }

    private func check(failing: Bool) -> AnyView {
        let text = "# Read the timetable from the bench\n\n1. Sit on the bench.\n"
            + "2. Read the third line out loud."
        return page(CardCheckBlock(title: CardWindowView.checkName(text), detail: "2 steps",
                                   steps: CardCheckRule.steps(text), ticked: .constant([1]),
                                   note: .constant(""), open: {}, failing: failing,
                                   failed: { _ in }, passed: {}))
    }

    private func notes() -> AnyView {
        let diff = "@@ -1,2 +1,3 @@\n The first train\n-leaves late\n+leaves at nine\n+and waits"
        let held = DiffNotes.Note(path: "station/timetable.txt", side: "new", line: 2,
                                  text: "Say which morning.", tip: "t")
        return page(CardWorkFiles(
            files: [CardWorkFile(id: 0, path: "station/tests/read.txt", counts: "+4 \u{2212}0",
                                 isTest: true),
                    CardWorkFile(id: 1, path: held.path, counts: "+2 \u{2212}1", tag: "changed")],
            chosen: 1, wide: true, tests: true, more: "", pick: { _ in }) {
                ChangeDiffNotesView(path: held.path, tip: "t", lines: DiffNotes.lines(diff),
                                    notes: .constant([held]),
                                    at: .constant(NoteSpot(path: held.path, side: "new", line: 3)),
                                    words: "For how long?", write: { _ in })
            })
    }

    private func shots() throws -> [Shot] {
        let wide = NSSize(width: 1080, height: 760), part = NSSize(width: 860, height: 420)
        let building = card("in_progress", "Count the demo marbles", working)
        let long = card("backlog", "Plan the toy railway timetable and then check every "
                        + "made-up corner of the station twice over")
        let report = try outcome(3)
        let times = try timeline()
        return [
            Shot(name: "summary-building", size: wide, drawing: "board-card-summary",
                 view: window(building) { client, _ in
                     client.cardHold.timeline.store(times, for: "p1") }),
            Shot(name: "question", size: wide, drawing: "board-card-decision",
                 view: window(card("in_progress", "Pick the pretend forecast") {
                     self.working(&$0); $0.sessionId = "cipher-1"
                 }, try AskFixtures.snapshot())),
            Shot(name: "parked-question", size: wide, drawing: "board-card-decision",
                 view: window(card("backlog", "Sort the pretend library shelf") {
                     $0.decisionDue = true
                     $0.decisionQuestion = "Which shelf comes first, the tall one or the low one?"
                 })),
            Shot(name: "check", size: part, drawing: "board-card-evidence",
                 view: check(failing: false)),
            Shot(name: "check-failed", size: part, drawing: "board-card-evidence",
                 view: check(failing: true)),
            Shot(name: "road-across", size: part, drawing: "board-card-journey",
                 view: try road(building, wide: true)),
            Shot(name: "road-down", size: NSSize(width: 520, height: 520),
                 drawing: "board-card-journey", view: try road(building, wide: false)),
            Shot(name: "road-turned", size: part, drawing: "board-card-journey",
                 view: try road(card("done", "Mend the toy fence") {
                     $0.manualSteps = "1. Read it out loud."; $0.manualCheckDue = true }, wide: true)),
            Shot(name: "outcome", size: part, drawing: "board-card-outcome",
                 view: outcomeView(report, held: 3, note: "")),
            Shot(name: "outcome-changed", size: part, drawing: "board-card-outcome",
                 view: outcomeView(report, held: 2, note: "The third line is hard to read.")),
            Shot(name: "goal", size: wide, drawing: "board-card-summary",
                 view: window(card("in_progress", "Open the toy station") {
                     $0.kind = "goal"; self.working(&$0) })),
            Shot(name: "work-notes", size: NSSize(width: 960, height: 520),
                 drawing: "board-card-work", view: notes()),
            Shot(name: "work-empty", size: wide, drawing: "board-card-window--states",
                 view: window(card("backlog", "Plan the toy railway timetable")) { _, model in
                     model.page = .tab(.work) }),
            Shot(name: "plan", size: wide, drawing: "board-card-plan",
                 view: window(building) { _, model in model.page = .tab(.plan) }),
            Shot(name: "plan-missing", size: wide, drawing: "board-card-window--states",
                 view: window(card("backlog", "Plan the toy railway timetable") {
                     $0.planPath = self.root + "/gone.md"
                 }) { _, model in model.page = .tab(.plan) }),
            Shot(name: "window-summary-narrow",
                 size: NSSize(width: CardWindowMetrics.minWidth, height: 760),
                 drawing: "board-card-window--narrow", window: true,
                 view: window(long, text: .accessibility2)),
            Shot(name: "window-summary", size: wide, drawing: "board-card-summary", window: true,
                 view: window(building)),
            Shot(name: "window-work", size: wide, drawing: "board-card-work", window: true,
                 view: window(building) { client, model in
                     client.cardHold.timeline.store(times, for: "p1")
                     model.page = .tab(.work)
                     model.workPart = .timeline }),
        ]
    }

    func testRenderPicturesOnRequest() throws {
        let env = ProcessInfo.processInfo.environment
        guard let outPath = env["DARK_ARMY_LOOK_OUT"], !outPath.isEmpty else {
            throw XCTSkip("Set DARK_ARMY_LOOK_OUT to write the pages' pictures.")
        }
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let out = URL(fileURLWithPath: outPath, isDirectory: true)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        let drawings = env["DARK_ARMY_LOOK_DRAWINGS"].map { URL(fileURLWithPath: $0) }
        var rows: [String] = []
        for shot in try shots() {
            for dark in shot.window ? [true] : [true, false] {
                for solid in [false, true] {
                    let stem = "\(shot.name)--\(dark ? "dark" : "light")--"
                        + (solid ? "solid" : "glass")
                    var look = LookOptions()
                    look.solidBars = solid
                    let window = DemoWindow(size: shot.size,
                                            appearance: dark ? .darkAqua : .aqua) {
                        shot.view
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
                    let drawing = drawings.map {
                        let file = $0.appendingPathComponent("\(shot.drawing).webp")
                        return "<img src=\"\(file.absoluteString)\">"
                    } ?? "(no drawing folder given)"
                    rows.append("<h2>\(stem)</h2><div class=row><div><img src=\"\(stem).png\">"
                                + "</div><div>\(drawing)</div></div>")
                }
            }
        }
        try """
        <!doctype html><meta charset="utf-8"><title>A card's three pages</title>
        <style>body{font:13px -apple-system,sans-serif;background:#222;color:#eee;margin:20px}
        .row{display:flex;gap:16px;align-items:flex-start}.row>div{width:50%}
        img{width:100%;margin-bottom:8px}</style>
        <h1>A card's three pages: built (left) beside the signed-off drawings (right)</h1>
        \(rows.joined(separator: "\n"))
        """.write(to: out.appendingPathComponent("index.html"), atomically: true, encoding: .utf8)
        XCTAssertGreaterThanOrEqual(rows.count, 60)
    }
}
