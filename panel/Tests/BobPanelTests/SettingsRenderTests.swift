import SwiftUI
import XCTest
@testable import BobPanel

/// The Settings window drawn with made-up data off every screen, at both
/// sizes; and, with `DARK_ARMY_LOOK_OUT` set, written out as pictures.
@MainActor
final class SettingsRenderTests: XCTestCase {

    private func client() throws -> DaemonClient {
        let client = DaemonClient()
        var raw = SettingsMenuModelTests.modelsRaw
        raw["launch_accounts_enabled"] = true
        raw["account_handoff_enabled"] = true
        raw["launch_accounts"] = [
            ["id": "work", "label": "Work account with a rather long name",
             "config_dir": "~/.claude-work-with-a-very-long-folder-name"],
        ]
        raw["lan_access"] = true
        raw["remote_access"] = true
        raw["relay_ws"] = true
        raw["magpie_installed"] = true
        raw["version"] = "1.0.0"
        raw["settings_restore"] = [
            "available": true, "readable": true, "same": false,
            "prev_keys": 41, "current_keys": 3, "stamp": "s1",
            "consent_back": ["analytics"], "note": "",
        ]
        var context = DaemonClient.PanelContext()
        context.settings = DaemonClient.Settings(raw, base: DaemonClient.Settings())
        context.canRebuild = true
        context.build = "built 5 Sep 14:02"
        context.deskToken = "demo"
        client.context = context
        var snapshot = Snapshot()
        var enrollment = SettingsInventories.enrolledOne()
        enrollment.enrolled.append(EnrolledProject(
            root: "/Users/me/a-project-with-a-very-long-folder-name",
            label: "a-project-with-a-very-long-name-indeed"))
        snapshot.enrollment = enrollment
        var devices = SettingsInventories.pairedEverything()
        devices.devices[0].name = "A phone with a long name somebody gave it"
        snapshot.devices = devices
        snapshot.security = SecuritySection(available: true, alerts: [AccessAlert(id: "a")])
        client.snapshot = snapshot
        return client
    }

    private struct Shot {
        let window: DemoWindow
        let state: SettingsWindowState
        let actions: SettingsActions
    }

    private func open(width: CGFloat = SettingsWindowMetrics.defaultWidth,
                      height: CGFloat = SettingsWindowMetrics.defaultHeight,
                      appearance: NSAppearance.Name = .darkAqua,
                      client: DaemonClient, solid: Bool = false,
                      question: SettingsRow.CustomAction? = nil,
                      prepare: (SettingsWindowState, SettingsActions) -> Void = { _, _ in }
    ) -> Shot {
        let state = SettingsWindowState()
        let actions = SettingsActions(client: client, state: state)
        prepare(state, actions)
        // A pop-up is its own window and no off-screen picture holds it, so
        // the question's card is drawn over the page.
        let ask = question.flatMap {
            SettingsAsks.ask(for: $0, rowId: SettingsMenuModel.killRowId,
                             facts: actions.facts())
        }
        let window = DemoWindow(size: NSSize(width: width, height: height),
                                appearance: appearance) {
            SettingsWindowRoot(client: client, state: state, actions: actions)
                .overlay {
                    if let ask {
                        LookAskCard(ask: LookAsk(id: ask.id, title: ask.title,
                                                 detail: ask.detail, act: ask.act,
                                                 keep: ask.keep, perform: {}),
                                    close: {})
                            .background(RoundedRectangle(
                                cornerRadius: Look.Radius.card).fill(Look.raised))
                    }
                }
                .environment(\.lookOptions, LookOptions(solidBars: solid))
        }
        window.settle(0.5)
        return Shot(window: window, state: state, actions: actions)
    }

    private func views(_ view: NSView) -> [NSView] {
        [view] + view.subviews.flatMap(views)
    }

    func testEverySectionFitsAtBothSizes() throws {
        let client = try client()
        for (width, height) in [
            (SettingsWindowMetrics.minWidth, SettingsWindowMetrics.minHeight),
            (SettingsWindowMetrics.defaultWidth, SettingsWindowMetrics.defaultHeight),
        ] {
            for section in SettingsSectionID.allCases {
                let shot = open(width: width, height: height, client: client) { state, _ in
                    state.section = section
                }
                defer { shot.window.close() }
                for view in views(shot.window.host) where !(view is NSClipView) {
                    let frame = view.convert(view.bounds, to: shot.window.host)
                    guard frame.width > 0, view.enclosingScrollView?.documentView !== view
                    else { continue }
                    XCTAssertLessThanOrEqual(frame.maxX, width + 1,
                                             "\(section) at \(width): \(type(of: view))")
                    XCTAssertGreaterThanOrEqual(frame.minX, -1,
                                                "\(section) at \(width): \(type(of: view))")
                }
            }
        }
    }

    func testTheWindowsOwnKeysReachTheirAction() throws {
        let client = try client()
        let shot = open(client: client)
        defer { shot.window.close() }
        func press(_ characters: String, code: UInt16, flags: NSEvent.ModifierFlags = []) {
            let event = NSEvent.keyEvent(
                with: .keyDown, location: .zero, modifierFlags: flags,
                timestamp: ProcessInfo.processInfo.systemUptime,
                windowNumber: shot.window.window.windowNumber, context: nil,
                characters: characters, charactersIgnoringModifiers: characters,
                isARepeat: false, keyCode: code)!
            _ = shot.window.window.performKeyEquivalent(with: event)
            shot.window.settle(0.2)
        }
        press("2", code: 19, flags: .command)
        XCTAssertEqual(shot.state.section, .board)
        let focus = shot.state.focusRequest
        press("f", code: 3, flags: .command)
        XCTAssertNotNil(shot.window.window.firstResponder)
        XCTAssertGreaterThanOrEqual(shot.state.focusRequest, focus)
        shot.state.query = "sound"
        shot.window.settle(0.3)
        press("\u{1b}", code: 53)
        XCTAssertEqual(shot.state.query, "")
    }

    /// The rows with a ring, read off the 3pt strip left of each row.
    private func ringed(_ window: DemoWindow) throws -> [SettingsSectionID] {
        let host = window.host
        let rep = try XCTUnwrap(host.bitmapImageRepForCachingDisplay(in: host.bounds))
        host.cacheDisplay(in: host.bounds, to: rep)
        let image = try XCTUnwrap(rep.converting(to: .sRGB, renderingIntent: .default))
        let scale = CGFloat(image.pixelsWide) / window.size.width
        let left: CGFloat = 8 + 8, top: CGFloat = 8 + 36   // the sidebar's own paddings
        return SettingsSectionID.allCases.enumerated().compactMap { index, section in
            let y = top + CGFloat(index) * (Look.Size.group + 2) + Look.Size.group / 2
            guard let c = image.colorAt(x: Int((left - 1.5) * scale), y: Int(y * scale))
            else { return nil }
            return c.greenComponent > c.redComponent + 0.12 ? section : nil
        }
    }

    func testTheSidebarRingsOnlyTheChosenRow() throws {
        let state = SettingsWindowState()
        let shot = DemoWindow(size: NSSize(width: 236, height: 460)) {
            SettingsSidebar(state: state, version: "1.0.0", security: SecuritySection(),
                            proposals: [])
                .environment(\.lookOptions, LookOptions(solidBars: true))
        }
        defer {
            shot.close()
            DemoWindow.stopAccessibility()
        }
        shot.window.makeKey()
        shot.settle(0.3)
        func key(_ characters: String, code: UInt16) {
            let event = NSEvent.keyEvent(
                with: .keyDown, location: .zero, modifierFlags: [],
                timestamp: ProcessInfo.processInfo.systemUptime,
                windowNumber: shot.window.windowNumber, context: nil,
                characters: characters, charactersIgnoringModifiers: characters,
                isARepeat: false, keyCode: code)!
            shot.window.sendEvent(event)
            shot.settle(0.2)
        }
        func check(_ section: SettingsSectionID, ring: Bool, _ step: String) throws {
            XCTAssertEqual(state.section, section, step)
            XCTAssertEqual(try ringed(shot), ring ? [section] : [], step)
        }
        shot.click(atTopLeft: NSPoint(x: 100, y: 138))
        shot.settle(0.2)
        try check(.accounts, ring: false, "a click")
        key("\u{F701}", code: 125)
        try check(.models, ring: true, "down")
        shot.click(atTopLeft: NSPoint(x: 100, y: 62))
        shot.settle(0.2)
        try check(.general, ring: false, "a click after a key")
        key("\u{F700}", code: 126)
        try check(.advanced, ring: true, "up wraps")
        shot.window.makeFirstResponder(nil)
        shot.settle(0.2)
        try check(.advanced, ring: false, "the keyboard elsewhere")
        shot.window.selectNextKeyView(nil)
        shot.settle(0.2)
        try check(.advanced, ring: true, "Tab back in")
        state.query = "sound"
        shot.settle(0.2)
        try check(.advanced, ring: true, "with a search")
        XCTAssertTrue(shot.labels().contains("Sections"))
    }

    private static func isWhole(_ file: URL) throws -> Bool {
        let image = try XCTUnwrap(NSBitmapImageRep(data: Data(contentsOf: file)))
        let right = image.pixelsWide - 60, foot = image.pixelsHigh - 60
        return [(60, 60), (right, 60), (60, foot), (right, foot),
                (image.pixelsWide / 2, foot)].allSatisfy { x, y in
            (image.colorAt(x: x, y: y)?.alphaComponent ?? 0) > 0.9
        }
    }

    func testWritesThePictures() throws {
        let environment = ProcessInfo.processInfo.environment
        guard let out = environment["DARK_ARMY_LOOK_OUT"], !out.isEmpty else {
            throw XCTSkip("DARK_ARMY_LOOK_OUT is unset")
        }
        NSApp.setActivationPolicy(.prohibited)
        let folder = URL(fileURLWithPath: out, isDirectory: true)
        try FileManager.default.createDirectory(at: folder,
                                                withIntermediateDirectories: true)
        let client = try client()
        var made: [(file: String, drawing: String)] = []

        func write(_ name: String, drawing: String = "",
                   appearance: NSAppearance.Name = .darkAqua, solid: Bool = false,
                   question: SettingsRow.CustomAction? = nil,
                   prepare: (SettingsWindowState, SettingsActions) -> Void,
                   after: (Shot) -> Void = { _ in }) throws {
            let shot = open(appearance: appearance, client: client, solid: solid,
                            question: question, prepare: prepare)
            defer { shot.window.close() }
            after(shot)
            shot.window.settle(0.4)
            let file = folder.appendingPathComponent(name + ".png")
            // The window server now and then hands back a shifted image; a
            // whole one is opaque at every corner.
            for _ in 0..<5 {
                try shot.window.write(to: file)
                if try Self.isWhole(file) { break }
                shot.window.settle(0.6)
            }
            XCTAssertTrue(try Self.isWhole(file), "\(name) is not the whole window")
            made.append((name + ".png", drawing))
        }

        let drawings: [SettingsSectionID: String] = [
            .general: "pages-settings-general", .board: "pages-settings-board",
            .accounts: "pages-settings-board--accounts", .models: "pages-settings-models",
            .projects: "pages-settings-projects", .devices: "pages-settings-devices",
            .security: "pages-settings-security", .advanced: "pages-settings-advanced",
        ]
        for section in SettingsSectionID.allCases {
            for (suffix, appearance): (String, NSAppearance.Name)
                in [("dark", .darkAqua), ("light", .aqua)] {
                try write("\(section.rawValue)-\(suffix)",
                          drawing: drawings[section].map {
                              suffix == "dark" ? $0 : $0 + "--light"
                          } ?? "",
                          appearance: appearance,
                          prepare: { state, _ in state.section = section })
            }
        }
        let solids = ["general-solid-dark": "pages-settings-general--solid",
                      "general-solid-light": "pages-settings-general--light-solid"]
        for section in [SettingsSectionID.general, .board] {
            for (suffix, appearance): (String, NSAppearance.Name)
                in [("dark", .darkAqua), ("light", .aqua)] {
                try write("\(section.rawValue)-solid-\(suffix)",
                          drawing: solids["\(section.rawValue)-solid-\(suffix)"] ?? "",
                          appearance: appearance,
                          solid: true,
                          prepare: { state, _ in state.section = section })
            }
        }
        var proposed = client.snapshot
        proposed.settingAsks.proposals = [
            SettingProposal(id: "p1", setting: "notification_sound", on: false,
                            sentence: "Turn the sound off? You mute this Mac most nights.",
                            rowId: "toggle:set_notification_sound",
                            action: "set_notification_sound"),
            SettingProposal(id: "p2", setting: "notification_banners", on: false,
                            sentence: "Turn banners off?",
                            rowId: "toggle:set_notification_banners",
                            action: "set_notification_banners"),
        ]
        let plain = client.snapshot
        for (suffix, appearance): (String, NSAppearance.Name)
            in [("", .darkAqua), ("-light", .aqua)] {
            let drawn = suffix.isEmpty ? "" : "--light"
            try write("search" + suffix,
                      drawing: "pages-settings-search-results" + drawn,
                      appearance: appearance,
                      prepare: { state, _ in state.query = "notif" })
            try write("search-nothing" + suffix, appearance: appearance,
                      prepare: { state, _ in state.query = "zzzz" })
            client.snapshot = proposed
            try write("proposal" + suffix,
                      drawing: "pages-settings-proposal-bar" + drawn,
                      appearance: appearance,
                      prepare: { state, _ in state.section = .general })
            client.snapshot = plain
            try write("question" + suffix, appearance: appearance, question: .killSwitch,
                      prepare: { state, _ in state.section = .thisMac })
            try write("undo" + suffix, appearance: appearance,
                      prepare: { state, _ in state.section = .general },
                      after: { shot in
                          shot.state.undo.offer(id: "x|change",
                                                words: "Banners turned off") {}
                      })
        }

        XCTAssertGreaterThanOrEqual(made.count, 32)
        let drawn = environment["DARK_ARMY_LOOK_DRAWINGS"] ?? ""
        var html = "<!doctype html><meta charset=utf-8><title>Settings</title>"
            + "<style>body{font:14px -apple-system;background:#222;color:#eee}"
            + "img{max-width:49%;vertical-align:top}</style>"
        for item in made {
            html += "<h3>\(item.file)</h3><img src=\"\(item.file)\">"
            if !drawn.isEmpty, !item.drawing.isEmpty {
                html += "<img src=\"file://\(drawn)/\(item.drawing).webp\">"
            }
        }
        try html.write(to: folder.appendingPathComponent("index.html"),
                       atomically: true, encoding: .utf8)
    }
}
