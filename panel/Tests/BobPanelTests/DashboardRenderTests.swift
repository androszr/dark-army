import SwiftUI
import XCTest
@testable import BobPanel

/// Pictures of the band beside the signed-off drawings. Drawn only when asked
/// (`DARK_ARMY_LOOK_OUT`), on an invented day, with a client that is never
/// started.
@MainActor
final class DashboardRenderTests: XCTestCase {
    private struct Shot {
        let name: String
        var drawing = ""
        var size = NSSize(width: 1210, height: 900)
        var items: [InboxItem] = [AskFixtures.question, AskFixtures.permission,
                                  AskFixtures.check]
        var edit: (inout [String: Any]) -> Void = { _ in }
        var solid = false
        var large = false
        var scope: Set<String> = []
        var silent = false
        var loading = false
        var list = false
        /// The Map box alone with this stage pressed open.
        var stage: WorkRoad.Stage?
        /// The box on its second view, the org chart.
        var team = false
        /// The window's Undo toast over the page: its one glass part.
        var toast = false
        /// Presses made before the picture, on the held sender.
        var act: (AskPresses, Snapshot) -> Void = { _, _ in }
        var refuse = false
    }

    private func pictures() throws -> [Shot] {
        let long = try XCTUnwrap(AskFixtures.file()["long_name"] as? String)
        let command = try XCTUnwrap(AskFixtures.file()["long_command"] as? String)
        let permission: (inout [String: Any]) -> Void = { picture in
            var list = picture["permissions"] as? [[String: Any]] ?? []
            list[0]["description"] = command
            picture["permissions"] = list
        }
        let quiet: (inout [String: Any]) -> Void = { picture in
            picture["permissions"] = [[String: Any]]()
            AskFixtures.editAgent(&picture, "cipher-1") { $0["question"] = nil }
        }
        let several = [AskFixtures.question, AskFixtures.permission, AskFixtures.check,
                       AskFixtures.item(.endedWork, "Read what Relay left", card: "c-check",
                                        project: "inkwell", since: 400),
                       AskFixtures.item(.decision, "Pick the empty state", card: "c-retry",
                                        project: "magpie", since: 500),
                       AskFixtures.item(.startAsked, "Start the map fix", card: "c-retry",
                                        project: "magpie", since: 600)]
        let first: (AskPresses, Snapshot) -> Void = { presses, picture in
            presses.answer(AskModel.asks([AskFixtures.question], in: picture)[0],
                           option: 0, from: .band, byKey: true)
        }
        return [
            Shot(name: "band", drawing: "shell-dashboard"),
            Shot(name: "band-narrow", drawing: "shell-dashboard--narrow",
                 size: NSSize(width: 960, height: 600)),
            Shot(name: "band-solid", drawing: "shell-dashboard--solid", solid: true,
                 toast: true, act: { presses, picture in
                     // Answered from the list: the question still leads, open.
                     presses.permit(AskModel.asks([AskFixtures.permission], in: picture)[0],
                                    allow: true, from: .list, byKey: false)
                 }),
            Shot(name: "band-permission", items: [AskFixtures.permission], edit: permission),
            Shot(name: "band-held", act: first),
            Shot(name: "band-refused", act: first, refuse: true),
            Shot(name: "band-several", items: several),
            Shot(name: "band-read-only", items: [AskFixtures.question],
                 edit: { AskFixtures.editAgent(&$0, "cipher-1") { $0["can_type"] = false } }),
            Shot(name: "band-quiet", items: [], edit: quiet),
            Shot(name: "band-quiet-no-estimate", items: [], edit: { picture in
                quiet(&picture)
                picture["board"] = ["cards": [[String: Any]]()]
            }),
            Shot(name: "band-elsewhere", scope: ["pocket-weather"]),
            Shot(name: "band-silent", silent: true),
            Shot(name: "band-loading", items: [], loading: true),
            Shot(name: "band-long-names", edit: { picture in
                AskFixtures.editAgent(&picture, "cipher-1") {
                    $0["project"] = long
                    $0["card_title"] = long
                }
                permission(&picture)
            }, large: true),
            Shot(name: "road", size: NSSize(width: 1210, height: 1500), items: [],
                 edit: { picture in quiet(&picture); Self.road(&picture) }),
            Shot(name: "road-stage", size: NSSize(width: 1180, height: 860), items: [],
                 edit: { Self.road(&$0) }, stage: .merge),
            Shot(name: "road-deploy", size: NSSize(width: 1180, height: 860), items: [],
                 edit: { picture in
                     Self.road(&picture)
                     var road = picture["work_road"] as? [String: Any] ?? [:]
                     road["projects"] = (road["projects"] as? [Any] ?? []) + [[
                         "project": "inkwell",
                         "main": ["deploy": ["known": false, "note": "No remote set"]],
                     ] as [String: Any]]
                     picture["work_road"] = road
                 }, stage: .main),
            Shot(name: "road-team", size: NSSize(width: 1180, height: 1100), items: [],
                 edit: { picture in
                     Self.road(&picture)
                     let stations = ["you", "tools", "files", "shell", "skills", "web", "helpers"]
                     let sessions = ["cipher-1", "ledger-1", "vex-1", "relay-1"].map { id in
                         (id, ["calls": [["station": "files", "tool": "Read", "seq": 1]],
                               "station_counts": ["files": 3], "errors": 0] as [String: Any])
                     }
                     picture["fleet_activity"] = [
                         "version": 1, "available": true,
                         "stations": stations.map { ["id": $0, "title": $0] },
                         "sessions": Dictionary(uniqueKeysWithValues: sessions)] as [String: Any]
                 }, stage: .merge, team: true),
            Shot(name: "road-asks", size: NSSize(width: 1210, height: 1700),
                 edit: { Self.road(&$0) }),
            Shot(name: "road-narrow", size: NSSize(width: 760, height: 2000), items: [],
                 edit: { picture in quiet(&picture); Self.road(&picture) }),
            Shot(name: "road-flowing", size: NSSize(width: 1210, height: 1100), items: [],
                 edit: { picture in quiet(&picture); Self.road(&picture, slow: false) }),
            Shot(name: "list-open", size: NSSize(width: NeedsYouList.width, height: 462),
                 list: true),
        ]
    }

    /// A busy day on the road: a pile at Review & merge that holds the queue.
    static func road(_ picture: inout [String: Any], slow: Bool = true) {
        let now = Date().timeIntervalSince1970
        func rows(_ hours: [Double], _ line: String, first: String = "x") -> [[String: Any]] {
            hours.enumerated().map { at, h in
                ["id": at == 0 ? first : "\(first)-\(at)", "since": now - h * 3600, "line": line,
                 "title": ["Passkeys on the sign-in page", "Failed links get a Retry button",
                           "Weather widget for the Home Screen, with a forecast for the week"][at % 3]]
            }
        }
        picture["work_road"] = ["available": true, "projects": [[
            "project": "magpie", "slow": slow ? "merge" : "",
            "title": slow ? "Stuck at Review & merge" : "Work is flowing",
            "line": slow ? "13 finished cards wait to reach main. Until some land, no queued card "
                + "starts by itself." : "Nothing is piling up.",
            "prep": 273,
            "queue": ["count": slow ? 18 : 1, "ready": 1,
                      "held": slow ? "Paused: 6 finished cards are waiting to merge." : "",
                      "cards": rows(slow ? [30, 30, 30, 20, 15, 11, 11, 11, 10, 9, 9, 6, 4, 2] : [1],
                                    "Ready to start", first: "q")],
            "building": ["count": 2, "limit": 3, "cards": rows([20, 2], "", first: "c-retry")],
            "tests": ["ahead": slow ? 7 : 0, "running": true, "slow": slow,
                      "line": slow ? "A run usually waits 17 min" : "Runs start at once"],
            "merge": ["count": slow ? 13 : 1, "hours": 16,
                      "cards": rows(slow ? [14, 11, 8, 6, 5, 5, 4, 4, 3, 2, 2, 1, 0.1] : [1],
                                    "Waits for \u{201C}Join finished cards\u{201D}: both change the "
                                        + "same part of the code.", first: "c-check")],
            "main": ["landed": 19, "finished": 29, "cards": rows([1, 2], "", first: "m"),
                     "deploy": ["known": true, "count": 26, "other": 9,
                                "cards": rows((0..<26).map { 15 - Double($0) * 0.55 }, "",
                                              first: "o")]],
        ] as [String: Any]]]
    }

    func testRenderPicturesOnRequest() throws {
        let env = ProcessInfo.processInfo.environment
        guard let outPath = env["DARK_ARMY_LOOK_OUT"], !outPath.isEmpty else {
            throw XCTSkip("Set DARK_ARMY_LOOK_OUT to write the Dashboard pictures.")
        }
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let out = URL(fileURLWithPath: outPath, isDirectory: true)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        let drawings = env["DARK_ARMY_LOOK_DRAWINGS"].map { URL(fileURLWithPath: $0) }
        var rows: [String] = []
        for shot in try pictures() {
            for dark in [true, false] {
                let stem = "\(shot.name)--\(dark ? "dark" : "light")"
                try draw(shot, dark: dark, to: out.appendingPathComponent("\(stem).png"))
                var beside = ""
                if !shot.drawing.isEmpty, let drawings {
                    // The light copy's mark goes before "solid".
                    let sheet = dark ? shot.drawing : shot.drawing.hasSuffix("--solid")
                        ? shot.drawing.replacingOccurrences(of: "--solid", with: "--light-solid")
                        : "\(shot.drawing)--light"
                    beside = "<img src=\"\(drawings.appendingPathComponent("\(sheet).webp").absoluteString)\">"
                }
                rows.append("<h2>\(stem)</h2><div class=row><div><img src=\"\(stem).png\"></div>"
                            + "<div>\(beside)</div></div>")
            }
        }
        let html = """
        <!doctype html><meta charset="utf-8"><title>Dashboard, step 3a</title>
        <style>body{font:13px -apple-system,sans-serif;background:#222;color:#eee;margin:20px}
        .row{display:flex;gap:16px;align-items:flex-start}.row>div{width:50%}
        img{width:100%;margin-bottom:8px}</style>
        <h1>The band: built (left) beside the signed-off drawing (right)</h1>
        <p>Below the band the page is today's.</p>
        \(rows.joined(separator: "\n"))
        """
        try html.write(to: out.appendingPathComponent("index.html"), atomically: true,
                       encoding: .utf8)
        try drawFlow(to: out)
        let written = try FileManager.default.contentsOfDirectory(atPath: out.path)
            .filter { $0.hasSuffix(".png") }
        XCTAssertGreaterThanOrEqual(written.count, 30)
    }

    /// Thirty lanes in both looks, and `flow-opening.txt`: milliseconds from
    /// handing the answer to a new window to the end of its first layout.
    private func drawFlow(to out: URL) throws {
        let now = Date().timeIntervalSince1970
        let steps = CardFlow.columnIds
        let states = ["moving", "waiting", "slow", "stopped", "merged"]
        let faces = ["vex", "cipher", "relay", "nyx", ""]
        let lanes: [[String: Any]] = (0..<30).map { index in
            ["id": "c\(index)", "title": "Card \(index): keep the list in step",
             "project": "inkwell", "column": steps[index % steps.count],
             "state": states[index % states.count], "since": now - Double(index) * 420,
             "known": index % 3 != 0, "half": 2160, "slow_at": 4000,
             "doing": "Building", "face": faces[index % faces.count],
             "line": index % 5 == 3 ? "Its changes clash with main" : "",
             "past": [["column": "start", "seconds": 720]], "skipped": ["check"]]
        }
        let columns: [[String: Any]] = steps.map {
            ["id": $0, "name": $0.capitalized, "short": $0.capitalized, "half": 900]
        }
        let data = try JSONSerialization.data(withJSONObject: [
            "available": true, "columns": columns, "lanes": lanes,
            "say": ["tone": "stopped", "line": "6 stopped, 6 slower than usual, 18 in the normal range"],
            "waiting": ["count": 7, "more": 4, "oldest": now - 5000,
                        "line": "4 more waiting to start"],
            "since_start": ["since": now - 30_000, "merged": 3, "stopped": 1]])
        let answer = try JSONDecoder().decode(CardFlow.Answer.self, from: data)
        for dark in [true, false] {
            let began = Date()
            let window = DemoWindow(size: NSSize(width: 1000, height: 1800),
                                    appearance: dark ? .darkAqua : .aqua) {
                CardFlowBoard(answer: answer, now: now, press: { _ in })
                    .padding(16)
                    .frame(width: 1000, height: 1800, alignment: .top)
                    .background(Look.card)
            }
            defer { window.window.close() }
            window.window.contentView?.layoutSubtreeIfNeeded()
            if dark {
                try String(format: "%.0f\n", Date().timeIntervalSince(began) * 1000).write(
                    to: out.appendingPathComponent("flow-opening.txt"),
                    atomically: true, encoding: .utf8)
            }
            window.settle(0.6)
            try window.write(to: out.appendingPathComponent(
                "flow-30--\(dark ? "dark" : "light").png"))
        }
    }

    private func draw(_ shot: Shot, dark: Bool, to url: URL) throws {
        let picture = try AskFixtures.snapshot { frame in
            shot.edit(&frame)
            if shot.loading { frame["generated_at"] = 0 }
        }
        // Ages a person would see, not the fixture's small stamps.
        let now = Date().timeIntervalSince1970
        let items = shot.items.map { item -> InboxItem in
            var item = item
            // The older stamp stays the older ask.
            if item.since > 0 { item.since = now - (700 - item.since) }
            return item
        }
        let client = DaemonClient()
        client.snapshot = picture
        client.connected = true
        if shot.silent {
            client.connected = false
            client.refreshLink(now: Date().addingTimeInterval(60))
        } else {
            client.refreshLink()
        }
        let refuse = shot.refuse
        let presses = AskPresses(
            seconds: refuse ? 0.1 : 5,
            send: { _ in ActionResult(ok: false, detail: "The terminal is busy. Nothing was typed.") },
            snapshot: { picture }, track: { _, _ in }, countUndo: { _ in })
        shot.act(presses, picture)
        if refuse { PumpWait.until { presses.held.isEmpty } }
        var options = LookOptions()
        options.solidBars = shot.solid
        let live = picture.agents.waiting.map { SectionRow(agent: $0, category: .waiting) }
            + picture.agents.running.map { SectionRow(agent: $0, category: .running) }
        let window = DemoWindow(size: shot.size,
                                appearance: dark ? .darkAqua : .aqua) {
            let scale = shot.large
                ? PanelScale.factor(PanelScale.steps.map(\.percent).max() ?? 100) : 1
            Group {
                if shot.list {
                    NeedsYouList(needs: NeedsYou(items: items), agents: picture.agents,
                                 open: { _ in }, close: {}, snapshot: picture,
                                 presses: presses)
                        .background(Look.canvas)
                } else if let stage = shot.stage {
                    DashboardRoadBox(
                        road: WorkRoad.joined(picture.workRoad, selected: []) ?? WorkRoad.Road(),
                        expanded: false, side: .constant(shot.team ? .team : .work), chosen: .constant(stage),
                        face: { $0.id == "c-check" ? ("vex", .working) : nil },
                        verbs: { _ in [
                            LookVerb(id: "a", title: "Review & merge all 6", role: .main) {},
                            LookVerb(id: "b", title: "Open the board", role: .plain) {}] },
                        rowVerb: { row in row.id.hasSuffix("-2") ? LookVerb(
                            id: row.id, title: "Review & merge", role: .outlined) {} : nil },
                        open: { _ in }, count: { _, _ in }, onExpand: {},
                        team: AnyView(FleetMapPane(
                            agents: live, activity: picture.fleetActivity, board: picture.board,
                            mission: picture.mission, scope: [], visible: true,
                            reduceMotion: true, selected: nil, onSelect: { _ in }, compact: true)
                            .environment(\.fleetRailWidth, 924)
                            .frame(minWidth: 0, maxWidth: .infinity, alignment: .top)))
                        .padding(16)
                        .frame(maxHeight: .infinity, alignment: .top)
                        .background(Look.canvas)
                } else {
                    DashboardView(client: client, inbox: items, live: live,
                                  onOpenItem: { _ in }, onOpenAgent: { _ in },
                                  onBoard: {}, onInbox: {}, onTerminals: {},
                                  onPage: { _ in }, scope: shot.scope,
                                  projectNames: ["pocket-weather", "trailhead-api",
                                                 "inkwell", "magpie"],
                                  band: AskBandState(), presses: presses)
                        .overlay(alignment: .bottom) {
                            if shot.toast {
                                WindowToast(presses: LookPresses(), asks: presses)
                            }
                        }
                }
            }
            .environment(\.lookOptions, options)
            .frame(width: shot.size.width / scale, height: shot.size.height / scale,
                   alignment: .top)
            .scaleEffect(scale, anchor: .topLeading)
            .frame(width: shot.size.width, height: shot.size.height, alignment: .topLeading)
        }
        defer { window.window.close() }
        window.settle(0.6)
        try window.write(to: url)
    }
}
