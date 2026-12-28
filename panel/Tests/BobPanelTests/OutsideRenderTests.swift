import SwiftUI
import XCTest
@testable import BobPanel

/// What the window says about the notifications outside it: the amber line and
/// the Settings rows. With `DARK_ARMY_LOOK_OUT` set they are written out, with
/// a page that sets them and the strip's own pictures
/// (`host/tests/test_strip_outside.py`) beside the drawings
/// (`DARK_ARMY_LOOK_DRAWINGS`). Made-up data; the client is never started.
@MainActor
final class OutsideRenderTests: XCTestCase {
    private struct Shot {
        let name: String
        let drawing: String
        let rep: NSBitmapImageRep
        let drawn: Bool
    }

    private func client() -> DaemonClient {
        let client = DaemonClient()
        client.context.settings = DaemonClient.Settings(
            ["notification_status": "denied", "notification_buttons": false,
             "notifications_paused_until": 1_800_000_000.0],
            base: DaemonClient.Settings())
        return client
    }

    private func line(width: CGFloat, dark: Bool, solid: Bool) throws -> Shot {
        let window = DemoWindow(size: NSSize(width: width, height: 80),
                                appearance: dark ? .darkAqua : .aqua) {
            WindowBanners(client: client())
                .environment(\.lookOptions, LookOptions(solidBars: solid))
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
                .background(Look.canvas)
        }
        defer { window.close() }
        let tone = "\(dark ? "dark" : "light")--\(solid ? "solid" : "glass")"
        return try shot("notifications-off--\(tone)", "shell-banners\(dark ? "" : "--light")", window)
    }

    private func rows(dark: Bool) throws -> Shot {
        let client = client()
        let state = SettingsWindowState()
        let actions = SettingsActions(client: client, state: state)
        state.section = .general
        let window = DemoWindow(size: NSSize(width: SettingsWindowMetrics.defaultWidth,
                                             height: SettingsWindowMetrics.defaultHeight),
                                appearance: dark ? .darkAqua : .aqua) {
            SettingsWindowRoot(client: client, state: state, actions: actions)
        }
        defer { window.close() }
        return try shot("settings-notifications--\(dark ? "dark" : "light")",
                        "pages-settings-general\(dark ? "" : "--light")", window)
    }

    /// The picture, taken again until something is drawn on it or the wait is
    /// over.
    private func shot(_ name: String, _ drawing: String, _ window: DemoWindow) throws -> Shot {
        PumpWait.turn()
        window.host.layoutSubtreeIfNeeded()
        var rep = try picture(window)
        var drawn = isDrawn(rep)
        for _ in 0..<50 where !drawn {
            PumpWait.turn(0.05)
            rep = try picture(window)
            drawn = isDrawn(rep)
        }
        return Shot(name: name, drawing: drawing, rep: rep, drawn: drawn)
    }

    private func picture(_ window: DemoWindow) throws -> NSBitmapImageRep {
        let rep = try XCTUnwrap(window.host.bitmapImageRepForCachingDisplay(in: window.host.bounds))
        window.host.cacheDisplay(in: window.host.bounds, to: rep)
        return rep
    }

    /// Something other than one flat colour stands on the picture.
    private func isDrawn(_ rep: NSBitmapImageRep) -> Bool {
        let first = rep.colorAt(x: 0, y: 0)
        return stride(from: 0, to: rep.pixelsWide, by: 7).contains { x in
            stride(from: 0, to: rep.pixelsHigh, by: 3).contains {
                rep.colorAt(x: x, y: $0) != first
            }
        }
    }

    private func shots() throws -> [Shot] {
        var out: [Shot] = []
        for dark in [true, false] {
            for solid in [false, true] {
                out.append(try line(width: WindowLayout.minWidth, dark: dark, solid: solid))
            }
            out.append(try rows(dark: dark))
        }
        return out
    }

    func testEachPieceDrawsInDarkAndLight() throws {
        let made = try shots()
        XCTAssertEqual(made.count, 6)
        for shot in made { XCTAssertTrue(shot.drawn, shot.name) }
    }

    /// At the narrowest page beside the sidebar and the Chief Agent's column
    /// the line keeps inside, growing down where its words need it.
    func testNoWordIsCutAtTheSmallestSize() throws {
        let banner = try XCTUnwrap(WindowBannerRules.all(WindowBanners(client: client()).facts)
            .first { $0.id == "notifications_off" })
        let narrow = WindowLayout.minWidth - WindowLayout.sidebarMax - WindowLayout.columnMin
        for text in [DynamicTypeSize.large, .xxxLarge] {
            let host = NSHostingController(
                rootView: LookBanner(tone: banner.tone, title: banner.title,
                                     detail: banner.detail,
                                     verb: LookVerb(id: "v", title: banner.buttons[0].title,
                                                    role: .plain) {})
                    .environment(\.dynamicTypeSize, text))
            let room = host.sizeThatFits(in: CGSize(width: 2_000, height: 2_000))
            let tight = host.sizeThatFits(in: CGSize(width: narrow, height: 2_000))
            XCTAssertLessThanOrEqual(tight.width, narrow + 0.5)
            XCTAssertGreaterThanOrEqual(tight.height, room.height - 0.5)
        }
    }

    func testRenderPicturesOnRequest() throws {
        let env = ProcessInfo.processInfo.environment
        guard let outPath = env["DARK_ARMY_LOOK_OUT"], !outPath.isEmpty else {
            throw XCTSkip("Set DARK_ARMY_LOOK_OUT to write the pictures from outside the window.")
        }
        let out = URL(fileURLWithPath: outPath, isDirectory: true)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        let drawings = env["DARK_ARMY_LOOK_DRAWINGS"].map { URL(fileURLWithPath: $0) }
        var list: [String] = []
        func add(_ name: String, _ drawing: String) {
            let beside = drawings.map {
                "<img src=\"\($0.appendingPathComponent("\(drawing).webp").absoluteString)\">"
            } ?? "(no drawing folder given)"
            list.append("<h2>\(name)</h2><div class=row><div><img src=\"\(name).png\"></div>"
                        + "<div>\(beside)</div></div>")
        }
        for shot in try shots() {
            let data = try XCTUnwrap(shot.rep.representation(using: .png, properties: [:]))
            try data.write(to: out.appendingPathComponent("\(shot.name).png"))
            add(shot.name, shot.drawing)
        }
        // The strip is the menu bar's: its pictures are written by its own test.
        let strips = try FileManager.default.contentsOfDirectory(atPath: out.path)
            .filter { $0.hasPrefix("strip-") && $0.hasSuffix(".png") }.sorted()
        for file in strips {
            let light = file.hasSuffix("--light.png")
            add(String(file.dropLast(4)), "shell-menubar-strip--states\(light ? "--light" : "")")
        }
        try """
        <!doctype html><meta charset="utf-8"><title>Outside the window</title>
        <style>body{font:13px -apple-system,sans-serif;background:#222;color:#eee;margin:20px}
        .row{display:flex;gap:16px;align-items:flex-start}.row>div{width:50%}
        img{max-width:100%;margin-bottom:8px}</style>
        <h1>Outside the window: built (left) beside the signed-off drawings (right)</h1>
        \(list.joined(separator: "\n"))
        <h2>The rows when the window cannot open, and the Dock's list</h2>
        <p>Drawn by macOS, see the hand check.</p>
        """.write(to: out.appendingPathComponent("index.html"), atomically: true, encoding: .utf8)
    }
}
