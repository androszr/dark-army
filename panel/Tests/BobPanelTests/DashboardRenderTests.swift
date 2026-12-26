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
            Shot(name: "list-open", size: NSSize(width: NeedsYouList.width, height: 462),
                 list: true),
        ]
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
        let written = try FileManager.default.contentsOfDirectory(atPath: out.path)
            .filter { $0.hasSuffix(".png") }
        XCTAssertGreaterThanOrEqual(written.count, 30)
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
