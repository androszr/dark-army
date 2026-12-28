import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The board's tile and line, pictured beside the signed-off drawings when
/// `DARK_ARMY_LOOK_OUT` is set (`DARK_ARMY_LOOK_DRAWINGS` names their
/// folder). Every card is made up and the client is never started.
@MainActor
final class BoardTilePicturesTests: XCTestCase {
    private struct Sample {
        var card: BoardCard
        var reading: CardStateReading
        var face = ""
        var epic = ""
    }

    private func sample(_ n: Int, _ column: String, _ title: String,
                        _ reading: CardStateReading, face: String = "",
                        epic: String = "",
                        _ change: (inout BoardCard) -> Void = { _ in }) -> Sample {
        let card = BoardTileTests.card("p\(n)", column) {
            $0.title = title
            $0.priority = n % 5 == 0 ? "" : "\(101 - n * 4)"
            $0.project = n % 2 == 0 ? "garden-planner" : "library-shelf"
            change(&$0)
        }
        return Sample(card: card, reading: reading, face: face, epic: epic)
    }

    private func said(_ kind: CardStateKind, _ short: String,
                      _ tone: CardStateTone = .plain, detail: String = "",
                      progress: Double? = nil, timeLeft: String = "") -> CardStateReading {
        BoardTileTests.reading(kind, tone: tone, short: short, detail: detail,
                               progress: progress, timeLeft: timeLeft)
    }

    /// Every state, waiting first.
    private func states() -> [Sample] {
        let planned: (inout BoardCard) -> Void = { $0.planPath = "/p/plan.md" }
        return [
            sample(1, "in_progress", "Sort the pretend library shelf",
                   said(.needsAnswer, "Waiting for your answer", .needsYou,
                        detail: "Waiting 12 minutes. The work is paused."),
                   face: "vex") { $0.decisionDue = true },
            sample(2, "backlog", "Rename the toy station signs",
                   said(.notStarted, "Not started", .needsYou,
                        detail: "The folder could not be prepared.")) {
                planned(&$0); $0.dispatchError = "The folder could not be prepared." },
            sample(3, "done", "Paint the model lighthouse",
                   said(.mergeStopped, "Merge stopped", .needsYou,
                        detail: "Its checks failed.")) {
                $0.mergeState = "checks_failed"; $0.worktreeBranch = "card/a"
                $0.mergeOffered = true },
            sample(4, "in_progress", "Count the demo marbles",
                   said(.building, "Building", progress: 0.6,
                        timeLeft: "About 6 minutes left"),
                   face: "vex", epic: "Marble season") {
                $0.linkState = "live"; $0.sessionId = "s"; $0.beingWorked = true },
            sample(5, "in_progress", "Fold the example paper boats",
                   said(.checking, "Checking the work"), face: "vex") {
                $0.linkState = "live"; $0.sessionId = "s"; $0.beingWorked = true },
            sample(6, "in_progress", "Water the imaginary ferns",
                   said(.stopped, "Stopped", .warning)) {
                $0.sessionId = "s"; $0.beingWorked = false },
            sample(7, "in_progress", "Label the make-believe jars",
                   said(.unattended, "Nobody on it")) { $0.beingWorked = false },
            sample(8, "done", "Dust the sample telescope",
                   said(.check, "Your check", .warning)),
            sample(9, "prep", "Sketch a pretend map", said(.idea, "Idea")),
            sample(10, "prep", "Plan the toy railway timetable",
                   said(.planning, "Planning"), face: "vex") {
                $0.refineState = "live"; $0.refineSessionId = "r" },
            sample(11, "prep", "Check for leftover crayons",
                   said(.nothingToDo, "Nothing to do", .warning,
                        detail: "It is already done.")) { $0.noWorkDue = true },
            sample(12, "backlog", "Order the model benches",
                   said(.planned, "Ready to start", .good), planned),
            sample(13, "backlog", "Glue the demo windmill",
                   said(.waitsForCard, "Waits"), planned),
            sample(14, "backlog", "Stack the example crates",
                   said(.inLine, "In line")) {
                planned(&$0); $0.queueState = "queued"; $0.queuePlace = 2 },
            sample(15, "backlog", "Wind the pretend clock",
                   said(.starting, "Starting"), face: "vex") {
                planned(&$0); $0.linkState = "dispatching" },
            sample(16, "done", "Trim the paper hedge",
                   said(.ready, "Ready to merge", .good)) {
                $0.worktreeBranch = "card/b"; $0.reviewMergeOffered = true },
            sample(17, "done", "Mend the toy fence",
                   said(.reviewing, "In review", timeLeft: "About 3 minutes left"),
                   face: "vex") { $0.reviewMergeRunning = true },
            sample(18, "done", "Carry the sample bricks", said(.merging, "Merging")) {
                $0.mergeState = "merging" },
            sample(19, "done", "Patch the demo sail", said(.fixing, "Fixing"),
                   face: "vex") { $0.mergeFixRunning = true },
            sample(20, "done", "Brush the model horse",
                   said(.merged, "Merged", .good), epic: "Stable days") {
                $0.mergeState = "merged" },
            sample(21, "done", "Light the pretend lantern", said(.live, "Live", .good)),
            sample(22, "done", "Read the made-up almanac",
                   said(.reportReady, "Report ready", .good)) {
                $0.kind = "scout"; $0.reportPath = "/p/report.md" },
            sample(23, "done", "Shelve the example atlas", said(.done, "Done", .good)),
        ]
    }

    private func facts(_ sample: Sample, press: LookPresses.Press? = nil) -> BoardTileFacts {
        let state = BoardState()
        state.projectFilter = []
        state.query = ""
        var facts = BoardTileFacts(card: sample.card, state: state,
                                   chrome: BoardTileTests.chrome(), press: press)
        facts.reading = sample.reading
        facts.faceSlug = sample.face
        facts.lookState = sample.reading.tone == .needsYou ? .needsYou : .working
        facts.epicName = sample.epic
        facts.canJump = !sample.face.isEmpty
        return facts
    }

    private func tile(_ sample: Sample, _ facts: BoardTileFacts,
                      face: BoardRowDensity.Face = .tile,
                      hover: Bool = false) -> BoardCardView {
        BoardCardView(client: DaemonClient(), state: BoardState(), facts: facts,
                      card: sample.card, chrome: BoardTileTests.chrome(), face: face,
                      drawsHover: hover)
    }

    private func grid(_ views: [AnyView], columns: Int,
                      width: CGFloat = PanelMetrics.boardTileMin) -> some View {
        let rows = stride(from: 0, to: views.count, by: columns).map {
            Array(views[$0..<min($0 + columns, views.count)])
        }
        return VStack(alignment: .leading, spacing: 12) {
            ForEach(rows.indices, id: \.self) { row in
                HStack(alignment: .top, spacing: 12) {
                    ForEach(rows[row].indices, id: \.self) { at in
                        rows[row][at].frame(width: width, alignment: .top)
                    }
                }
            }
        }
        .padding(16)
    }

    private struct Shot {
        let name: String
        let size: NSSize
        let drawing: String
        let view: AnyView
    }

    private func shots() -> [Shot] {
        let all = states()
        let tiles = all.map { AnyView(tile($0, facts($0))) }
        let verbs = [all[11], all[8], all[5], all[15], all[2], all[0]]
        let press = LookPresses.Press(id: "card:p12:start", words: "Starting", since: Date())
        var refusedFacts = facts(all[11])
        refusedFacts.refusal = "No places are free. It starts when one is."
        refusedFacts.offersRetry = true
        let question = BoardCardAsk(cardId: "p12", verb: .startUnplanned)
        let card = LookAskCard(ask: BoardCardActions(state: BoardState(),
                                                     client: DaemonClient())
            .lookAsk(question), close: {})
        return [
            Shot(name: "tiles", size: NSSize(width: 1320, height: 960),
                 drawing: "board-tile", view: AnyView(grid(tiles, columns: 3))),
            Shot(name: "verbs", size: NSSize(width: 1320, height: 280),
                 drawing: "board-tile-verbs",
                 view: AnyView(grid(verbs.map { AnyView(tile($0, facts($0))) }, columns: 3))),
            Shot(name: "hover", size: NSSize(width: 884, height: 180),
                 drawing: "board-tile",
                 view: AnyView(grid([all[0], all[3]].map {
                     AnyView(tile($0, facts($0), hover: true)) }, columns: 2))),
            Shot(name: "undo", size: NSSize(width: 884, height: 180),
                 drawing: "board-tile-confirm-undo",
                 view: AnyView(grid([AnyView(tile(all[11], facts(all[11], press: press))),
                                     AnyView(tile(all[11], facts(all[11])))], columns: 2))),
            Shot(name: "question", size: NSSize(width: 460, height: 340),
                 drawing: "board-tile-confirm-undo",
                 view: AnyView(VStack(alignment: .leading, spacing: 12) {
                     tile(all[11], facts(all[11])).frame(width: PanelMetrics.boardTileMin)
                     card.background(Look.raised)
                 }.padding(16))),
            Shot(name: "refused", size: NSSize(width: 452, height: 200),
                 drawing: "board-tile-confirm-undo",
                 view: AnyView(tile(all[11], refusedFacts)
                     .frame(width: PanelMetrics.boardTileMin).padding(16))),
        ]
    }

    /// The same cards under names too long for a tile, and long projects.
    private func longNamed(_ samples: [Sample]) -> [Sample] {
        samples.map { sample in
            var sample = sample
            sample.card.title += " and then check every made-up corner of it twice over"
            sample.card.project += "-for-the-imaginary-weekend-club"
            return sample
        }
    }

    private func column(_ all: [Sample]) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(all.indices, id: \.self) { at in
                self.tile(all[at], self.facts(all[at]), face: .line)
            }
        }
        .padding(16)
    }

    /// Twelve branches with no card, under ordinary card lines.
    private func branches() -> AnyView {
        let subjects = ["Count the demo marbles once", "Sort the pretend shelf by colour and then by the size of each made-up book",
                        "Mend the toy fence", ""]
        var project = DeployProject()
        project.project = "garden-planner"
        project.root = "/sample/garden"
        project.trunk = "main"
        project.mergeOffered = true
        project.branches = (1...12).map { n in
            var one = DeployBranch()
            one.name = n % 3 == 0 ? "direct/a-very-long-made-up-branch-name-\(n)" : "idea/sample-\(n)"
            one.sha = "abcdef0123\(n)"
            one.subject = subjects[n % 4]
            one.ahead = n
            return one
        }
        var run = DeployRun()
        run.id = "r"
        run.state = "reviewing"
        run.branch = "idea/sample-2"
        project.mergeRun = run
        let client = DaemonClient()
        client.snapshot.board.deploy.available = true
        client.snapshot.board.deploy.projects = [project]
        client.boardFeed.take(client.snapshot)
        let state = BoardState()
        state.projectFilter = []
        let asked = DeployBranchLine(branch: project.branches[0], offered: true, armed: true,
                                     sending: false, run: nil, runInk: Look.warning,
                                     notes: .constant(["k": "No places are free. It starts when one is."]), noteKey: "k",
                                     arm: {}, merge: {}, cancel: {})
        return AnyView(VStack(alignment: .leading, spacing: 0) {
            column(Array(states()[11...15]))
            DeployGroupView(client: client, feed: client.boardFeed, state: state)
            asked.padding(.horizontal, 12)
        }.fixedSize(horizontal: false, vertical: true))
    }

    /// The Ship panel: one project ready, one stopped by its check, one held,
    /// and what is live; or only what is live.
    private func ship(liveOnly: Bool = false) -> AnyView {
        func project(_ name: String, _ change: (inout DeployProject) -> Void) -> DeployProject {
            var one = DeployProject()
            one.project = name
            one.root = "/sample/" + name
            one.remote = "origin"
            one.branch = "main"
            one.visibility = "private"
            change(&one)
            return one
        }
        let ready = project("garden-planner") { one in
            one.visibility = "public"
            one.offered = true
            one.nextVersion = "1.4"
            one.changed = 2
            one.cards = ["Label the seed packets", "Water by the forecast"].map {
                var card = DeployCard()
                card.id = $0
                card.title = $0
                card.sha = "1a2b3c4d5e"
                return card
            }
        }
        let failed = project("toy-railway") { one in
            one.offered = true
            one.run.id = "r"
            one.run.state = "done"
            one.run.steps = ["push": "done", "ci": "failed"].map { id, status in
                var step = DeployStep()
                step.id = id
                step.status = status
                step.words = id == "ci" ? "one check of three" : ""
                step.url = id == "ci" ? "https://github.com/sample/toy-railway/actions/runs/1" : ""
                return step
            }
        }
        let held = project("sample-shop") { one in
            one.heldRun = "h"
            one.heldNote = "The last run's terminal is still open. Ending it frees Ship."
        }
        let client = DaemonClient()
        client.snapshot.board.deploy.available = true
        client.snapshot.board.deploy.projects = liveOnly ? [] : [ready, failed, held]
        client.snapshot.board.deploy.releases = [DeployRelease(
            project: "garden-planner", root: "/sample/garden-planner", version: "1.3",
            at: Date().timeIntervalSince1970 - 90_000, notes: ["The shelf remembers its order"])]
        client.snapshot.board.live.available = true
        client.snapshot.board.live.cards = [LiveCard(
            id: "l", title: "Sort the pretend shelf", project: "garden-planner",
            deployedAt: Date().timeIntervalSince1970 - 90_000)]
        client.boardFeed.take(client.snapshot)
        let state = BoardState()
        state.projectFilter = []
        return AnyView(ShipPanel(
            words: BoardShip.words(client.snapshot.board.deploy,
                                   live: client.snapshot.board.live, shows: { _ in true }),
            close: {}) {
                VStack(alignment: .leading, spacing: Look.Size.gap) {
                    DeployGroupView(client: client, feed: client.boardFeed, state: state)
                    LiveGroupView(client: client, feed: client.boardFeed, state: state)
                }
            })
    }

    /// The new-card window: the idea alone, or every field. No folder and no
    /// timer behind it, so nothing is written.
    private func newCard(open: Bool) -> AnyView {
        let client = DaemonClient()
        client.snapshot.board.available = true
        client.snapshot.board.dispatchEnabled = true
        client.snapshot.board.tools = ["claude", "codex"]
        client.snapshot.board.projects = [BoardProject(name: "garden-planner", root: "/sample")]
        client.boardFeed.take(client.snapshot)
        let state = BoardState()
        state.editor.draft.idea = "Label the seed packets with the month to plant them."
        state.editor.draft.project = "garden-planner"
        state.editor.draft.root = "/sample"
        state.editor.draft.tool = "claude"
        if open {
            state.editor.draft.title = "Label the seed packets"
            state.editor.draft.summary = "Every packet says when it goes into the ground."
            state.editor.draft.prompt = "Read the months from the list and print one label each."
            state.editor.draft.priority = "55"
        }
        state.editing = BoardState.newCard
        return AnyView(CardWindowRoot(client: client, state: state))
    }

    private func extras() -> [Shot] {
        let all = states()
        let lines = column(all)
        let largest = PanelScale.factor(PanelScale.steps.last?.percent ?? 100)
        let big = grid([all[0], all[3], all[11]].map { AnyView(tile($0, facts($0))) },
                       columns: 1)
            .scaleEffect(largest, anchor: .topLeading)
        return [
            Shot(name: "lines", size: NSSize(width: 1440, height: 900),
                 drawing: "board-line", view: AnyView(lines)),
            Shot(name: "lines-floor", size: NSSize(width: 960, height: 600),
                 drawing: "board-line--narrow", view: AnyView(lines)),
            Shot(name: "ship", size: NSSize(width: BoardShip.width, height: 1100),
                 drawing: "board-deploy", view: ship()),
            Shot(name: "ship-live-only", size: NSSize(width: BoardShip.width, height: 520),
                 drawing: "board-deploy--states", view: ship(liveOnly: true)),
            Shot(name: "new-card", size: NSSize(width: 1080, height: 760),
                 drawing: "board-composer", view: newCard(open: false)),
            Shot(name: "new-card-open", size: NSSize(width: 1080, height: 1100),
                 drawing: "board-composer--prepared", view: newCard(open: true)),
            Shot(name: "new-card-narrow", size: NSSize(width: 700, height: 760),
                 drawing: "board-composer", view: newCard(open: false)),
            Shot(name: "branches", size: NSSize(width: 1000, height: 780),
                 drawing: "board-line", view: branches()),
            Shot(name: "branches-narrow", size: NSSize(width: 420, height: 780),
                 drawing: "board-line--narrow", view: branches()),
            Shot(name: "lines-long", size: NSSize(width: 1100, height: 700),
                 drawing: "board-line", view: AnyView(column(longNamed(all)))),
            Shot(name: "lines-long-narrow", size: NSSize(width: 452, height: 700),
                 drawing: "board-line--narrow", view: AnyView(column(longNamed(all)))),
            Shot(name: "tiles-window", size: NSSize(width: 1440, height: 900),
                 drawing: "board-pane",
                 view: AnyView(grid(longNamed(all).map { AnyView(tile($0, facts($0))) },
                                    columns: 3))),
            Shot(name: "largest-text", size: NSSize(width: 800, height: 700),
                 drawing: "board-line--narrow", view: AnyView(big)),
            Shot(name: "silent", size: NSSize(width: 860, height: 220),
                 drawing: "board-line",
                 view: AnyView(grid([all[6], all[8], all[22]].map {
                     AnyView(tile($0, facts($0))) }, columns: 3,
                     width: 260))),
        ]
    }

    private func listed() -> String {
        ["prep", "backlog", "in_progress", "done"].map { column in
            let card = BoardTileTests.card("m", column)
            var facts = BoardCardMenu.Facts()
            facts.chrome = BoardTileTests.chrome()
            let entries = BoardCardMenu.rightClick(
                card: card, facts: facts,
                main: CardMainVerb.of(card, board: facts.chrome))
            let items = entries.map { entry in
                let inside = entry.children.map(\.title).joined(separator: ", ")
                return "<li>\(entry.title)\(inside.isEmpty ? "" : " (\(inside))")</li>"
            }.joined()
            return "<div><h3>\(column)</h3><ul>\(items)</ul></div>"
        }.joined()
    }

    func testRenderPicturesOnRequest() throws {
        let env = ProcessInfo.processInfo.environment
        guard let outPath = env["DARK_ARMY_LOOK_OUT"], !outPath.isEmpty else {
            throw XCTSkip("Set DARK_ARMY_LOOK_OUT to write the board tile pictures.")
        }
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let out = URL(fileURLWithPath: outPath, isDirectory: true)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        let drawings = env["DARK_ARMY_LOOK_DRAWINGS"].map { URL(fileURLWithPath: $0) }
        var rows: [String] = []

        func draw(_ shot: Shot, dark: Bool, solid: Bool) throws {
            let stem = "\(shot.name)--\(dark ? "dark" : "light")--\(solid ? "solid" : "glass")"
            var look = LookOptions()
            look.solidBars = solid
            let window = DemoWindow(size: shot.size,
                                    appearance: dark ? .darkAqua : .aqua) {
                shot.view
                    .frame(width: shot.size.width, height: shot.size.height,
                           alignment: .topLeading)
                    .background(Look.canvas)
                    .environment(\.lookOptions, look)
                    .environment(\.agentChatterRunning, false)
            }
            defer { window.close() }
            window.settle(0.4)
            try window.write(to: out.appendingPathComponent("\(stem).png"))
            let drawing = drawings.map {
                "<img src=\"\($0.appendingPathComponent("\(shot.drawing).webp").absoluteString)\">"
            } ?? "(no drawing folder given)"
            rows.append("<h2>\(stem)</h2><div class=row><div><img src=\"\(stem).png\"></div>"
                        + "<div>\(drawing)</div></div>")
        }

        for index in shots().indices {
            for dark in [true, false] {
                // Built afresh, so a held press's seconds are its first.
                for solid in [false, true] { try draw(shots()[index], dark: dark, solid: solid) }
            }
        }
        for shot in extras() {
            for solid in [false, true] { try draw(shot, dark: true, solid: solid) }
        }
        let menu = drawings.map {
            "<img src=\"\($0.appendingPathComponent("board-tile-context-menu.webp").absoluteString)\">"
        } ?? "(no drawing folder given)"
        let html = """
        <!doctype html><meta charset="utf-8"><title>Board tiles, step 4a</title>
        <style>body{font:13px -apple-system,sans-serif;background:#222;color:#eee;margin:20px}
        .row{display:flex;gap:16px;align-items:flex-start}.row>div{width:50%}
        img{width:100%;margin-bottom:8px}</style>
        <h1>Board tiles: built (left) beside the signed-off drawings (right)</h1>
        \(rows.joined(separator: "\n"))
        <h2>The right-click list</h2><div class=row><div class=row>\(listed())</div><div>\(menu)</div></div>
        """
        try html.write(to: out.appendingPathComponent("index.html"), atomically: true,
                       encoding: .utf8)
        let written = try FileManager.default.contentsOfDirectory(atPath: out.path)
            .filter { $0.hasSuffix(".png") }
        XCTAssertGreaterThanOrEqual(written.count, 34)
    }
}
