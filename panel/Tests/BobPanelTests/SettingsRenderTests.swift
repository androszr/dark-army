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
        snapshot.security = SecuritySection(available: true, alerts: [
            AccessAlert(id: "a", ts: 1_800_000_000, door: "lan",
                        text: "5 refused tries in 10 minutes on Wi-Fi, from one device"),
        ])
        client.snapshot = snapshot
        return client
    }

    /// Made-up refused tries: no picture and no test reads the real list.
    private static let tries: AccessLogReport = {
        let rows = [
            #"{"id": "1", "ts": 1800000000, "kind": "refusal", "door": "lan", "device_id": "gone", "text": "Its key is no longer known here"}"#,
            #"{"id": "2", "ts": 1799999000, "kind": "refusal", "door": "pairing", "text": "Wrong pairing code"}"#,
            #"{"id": "3", "ts": 1799998000, "kind": "burst", "door": "lan", "text": "5 refused tries in 10 minutes on Wi-Fi"}"#,
            #"{"id": "4", "ts": 1799997000, "kind": "refusal", "door": "relay", "device_id": "abc", "text": "Its clock is too far from this Mac's"}"#,
        ]
        let json = #"{"available": true, "generated_at": 1800000100, "entries": ["#
            + rows.joined(separator: ",") + "]}"
        return (try? JSONDecoder().decode(AccessLogReport.self, from: Data(json.utf8)))
            ?? AccessLogReport()
    }()

    /// The pairing window in one of its five states, made of made-up values.
    private func pairing(_ state: String, client: DaemonClient,
                         appearance: NSAppearance.Name) -> DemoWindow {
        let model = PairingModel { _ in PairingResult(ok: false, detail: "") }
        let start = Date().timeIntervalSince1970
        var devices = client.snapshot.devices
        devices.pairingOpen = true
        model.open(PairingResult(ok: true, detail: "", code: "SAMPLE22", host: "192.0.2.5",
                                 hosts: ["192.0.2.5"], port: 19875, expiresAt: start + 102,
                                 homeKey: "sample code", allowTyped: state == "typed"),
                   devices: devices)
        switch state {
        case "paired":
            devices.devices.append(PairedDevice(id: "new", name: "iPhone 17 Pro"))
            model.look(devices)
        case "ran-out": model.look(devices, now: start + 102)
        case "stopped":
            devices.pairingOpen = false
            model.look(devices, now: start + 10)
            model.look(devices, now: start + 13)
        default: break
        }
        let window = DemoWindow(size: PairingView.size, appearance: appearance) {
            PairingView(client: client, model: model, onClose: {})
        }
        window.settle(0.5)
        return window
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
        actions.accessLog.fetch = { Self.tries }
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

    private func needsWindow(client: DaemonClient,
                             appearance: NSAppearance.Name) -> DemoWindow {
        let actions = SettingsActions(client: client, state: SettingsWindowState())
        SettingProposalNeeds.shared.actions = actions
        let needs = NeedsYou(items: Inbox.items(
            rows: [], prompts: [], cards: [],
            proposals: client.snapshot.settingAsks.proposals))
        let window = DemoWindow(size: NSSize(width: NeedsYouList.width, height: 380),
                                appearance: appearance) {
            NeedsYouList(needs: needs, agents: client.snapshot.agents, open: { _ in },
                         close: {}, snapshot: client.snapshot)
                .background(Look.bar)
        }
        // Apply looks its row up through the actions, which the shared part
        // only borrows.
        withExtendedLifetime(actions) { window.settle(0.5) }
        return window
    }

    /// The four sheets, one refused; no list of models; a failed rebuild.
    private func writeTheStates(
        client: DaemonClient,
        write: (String, String, NSAppearance.Name, SettingsSectionID, SettingsSheet?) throws -> Void
    ) throws {
        let kept = client.context
        defer { client.context = kept }
        let root = "/Users/me/proj"
        for (suffix, appearance): (String, NSAppearance.Name)
            in [("dark", .darkAqua), ("light", .aqua)] {
            let light = suffix == "light" ? "--light" : ""
            try write("sheet-account-\(suffix)", "", appearance, .accounts, .account)
            try write("sheet-deploy-\(suffix)", "pages-settings-alerts" + light, appearance,
                      .projects, .deployRemote(root: root, current: "two words"))
            try write("sheet-models-\(suffix)", "", appearance, .models,
                      .routerModels(current: "provider/model"))
            try write("sheet-key-\(suffix)", "", appearance, .models, .routerKey)
            client.context.rebuildOutcome = "failed"
            client.context.rebuildError = "The build stopped: no space left on the disk.\nmore"
            try write("rebuild-failed-\(suffix)", "pages-settings-advanced" + light, appearance,
                      .thisMac, nil)
            client.context.settings.agentModels = DaemonClient.AgentModels()
            try write("models-missing-\(suffix)", "", appearance, .models, nil)
            client.context = kept
        }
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
            for (section, page) in SettingsSectionID.allCases.map({ ($0, nil as String?) })
                + [(.projects, SettingsProjectsPage.page(root: "/Users/me/proj"))] {
                let shot = open(width: width, height: height, client: client) { state, _ in
                    state.section = section
                    state.page = page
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

    /// A client with every model role and several projects, so each page is as
    /// long as a real one.
    private func fullClient() throws -> DaemonClient {
        let client = try client()
        let slots = ["main", "chief", "lead", "refine", "review", "worker", "planner",
                     "implementer", "verifier", "bug-auditor", "integration-reviewer",
                     "security-reviewer", "card-preparer"]
        let offered = ["claude": ["opus", "sonnet"], "codex": ["gpt-6-sol", "gpt-6-luna"],
                       "grok": ["grok-4.6", "grok-4.5"]]
        var raw = SettingsMenuModelTests.modelsRaw
        raw["agent_model_slots"] = slots
        raw["agent_model_options"] = offered.mapValues { names in
            Dictionary(uniqueKeysWithValues: slots.map { ($0, names) })
        }
        raw["agent_models"] = offered.mapValues { names in
            Dictionary(uniqueKeysWithValues: slots.map { ($0, names[0]) })
        }
        raw["agent_pack"] = ["available": true,
                             "projects": [["root": "/Users/me/proj", "profile": "mac",
                                           "last_result": "ok"]]]
        client.context.settings = DaemonClient.Settings(raw, base: client.context.settings)
        for index in 1...4 {
            client.snapshot.enrollment.enrolled.append(
                EnrolledProject(root: "/Users/me/other-\(index)", label: "other-\(index)"))
        }
        return client
    }

    /// The longest stretch, in points, where one edge of the page's content is
    /// drawn on and the other is bare canvas.
    private func longestEmptySide(_ window: DemoWindow) throws -> CGFloat {
        let host = window.host
        let rep = try XCTUnwrap(host.bitmapImageRepForCachingDisplay(in: host.bounds))
        host.cacheDisplay(in: host.bounds, to: rep)
        let scale = CGFloat(rep.pixelsWide) / window.size.width
        let pad = SettingsWindowMetrics.pagePadding
        let left = SettingsWindowMetrics.sidebarWidth + pad + 8
        // A page taller than the window scrolls, and a Mac that always shows
        // its scroll bars keeps a strip for one: the content ends before it.
        let strip = views(host).compactMap { $0 as? NSScrollView }
            .filter { $0.convert($0.bounds, to: host).maxX >= window.size.width - 1 }
            .map { $0.frame.width - $0.contentView.frame.width }.max() ?? 0
        let right = window.size.width - strip - pad - 8
        func colour(_ x: CGFloat, _ y: Int) -> NSColor? { rep.colorAt(x: Int(x * scale), y: y) }
        func drawn(_ x: CGFloat, _ y: Int, bare: NSColor) -> Bool {
            guard let c = colour(x, y) else { return false }
            return abs(c.redComponent - bare.redComponent)
                + abs(c.greenComponent - bare.greenComponent)
                + abs(c.blueComponent - bare.blueComponent) > 0.02
        }
        var longest = 0, run = 0
        // Below the page's heading and search field.
        for y in Int(90 * scale)..<rep.pixelsHigh {
            guard let bare = colour(left - 20, y) else { continue }
            run = drawn(left, y, bare: bare) == drawn(right, y, bare: bare) ? 0 : run + 1
            longest = max(longest, run)
        }
        return CGFloat(longest) / scale
    }

    func testNoPageLeavesOneSideEmptyWhileItScrolls() throws {
        let client = try fullClient()
        let project = SettingsProjectsPage.page(root: "/Users/me/proj")
        let pages: [(String, (SettingsWindowState) -> Void)] =
            SettingsSectionID.allCases.map { section in
                (section.rawValue, { $0.section = section })
            } + [
                ("developer tools", {
                    $0.section = .advanced
                    $0.openBlocks = [SettingsHomes.developerFold]
                }),
                ("one project", {
                    $0.section = .projects
                    $0.page = project
                }),
            ]
        for width: CGFloat in [820, 960, 1600] {
            for (name, prepare) in pages {
                try autoreleasepool {
                    let shot = open(width: width, height: 2600, client: client, solid: true) {
                        state, _ in prepare(state)
                    }
                    defer { shot.window.close() }
                    XCTAssertLessThanOrEqual(try longestEmptySide(shot.window), 120,
                                             "\(name) at \(width)")
                }
            }
        }
    }

    /// From the last pop-up to the card's edge is at most a quarter of it.
    func testTheModelsTableReachesAcrossThePage() throws {
        let actions = SettingsActions(client: try fullClient(), state: SettingsWindowState())
        let rows = SettingsMenuModel.flattened(actions.rows())
        for id in [SettingsMenuModel.agentModelsRowId,
                   SettingsMenuModel.projectAgentModelsPrefix + "/Users/me/proj"] {
            guard case .submenu(_, let nested)? = rows.first(where: { $0.id == id })?.kind
            else { return XCTFail("no table \(id)") }
            let table = SettingsModelsTable.build(rows: nested)
            XCTAssertEqual(table.rows.count, 13)
            for window: CGFloat in [820, 960, 1600] {
                let width = SettingsWindowMetrics.pageContentWidth(windowWidth: window)
                let shot = DemoWindow(size: NSSize(width: width, height: 600)) {
                    SettingsModelsGrid(table: table, actions: actions, state: actions.state)
                }
                defer { shot.close() }
                shot.settle(0.3)
                let rep = try XCTUnwrap(shot.host.bitmapImageRepForCachingDisplay(
                    in: shot.host.bounds))
                shot.host.cacheDisplay(in: shot.host.bounds, to: rep)
                let scale = CGFloat(rep.pixelsWide) / width
                var reach: CGFloat = 0
                for y in stride(from: Int(50 * scale), to: Int(300 * scale), by: 2) {
                    guard let card = rep.colorAt(x: Int((width - 6) * scale), y: y)
                    else { continue }
                    for x in stride(from: Int((width - 12) * scale), to: Int(reach * scale),
                                    by: -1) {
                        guard let c = rep.colorAt(x: x, y: y),
                              abs(c.greenComponent - card.greenComponent) > 0.03
                        else { continue }
                        reach = CGFloat(x) / scale
                        break
                    }
                }
                XCTAssertLessThanOrEqual((width - reach) / width, 0.25, "\(id) at \(window)")
            }
        }
    }

    /// Drawn: the button that opened a sheet takes the keyboard back.
    func testAClosedSheetGivesTheKeyboardToItsRow() throws {
        let shot = open(client: try client()) { state, _ in state.section = .accounts }
        defer { shot.window.close() }
        shot.actions.handleCustom(.addAccount)
        shot.window.settle(0.3)
        XCTAssertNotNil(shot.state.sheet)
        let focus = shot.state.focusRequest
        shot.state.escape()
        shot.window.settle(0.3)
        XCTAssertNil(shot.state.returnRow)
        XCTAssertEqual(shot.state.focusRequest, focus)
    }

    func testAJumpIntoAProjectScrollsItsPage() throws {
        let shot = open(client: try fullClient()) { state, _ in state.section = .projects }
        defer { shot.window.close() }
        let root = "/Users/me/proj"
        let entry = SettingsEntry(row: SettingsRow(
            id: "custom:unenrol:\(root)", title: "Un-enrol",
            kind: .custom(.unenrol(root: root))))
        shot.state.jump(to: SettingsSearch.Hit(section: .projects, crumb: "Projects",
                                               entry: entry, projectRoot: root))
        shot.window.settle(0.6)
        let moved = views(shot.window.host).compactMap { $0 as? NSScrollView }
            .map(\.contentView.bounds.minY).max() ?? 0
        XCTAssertGreaterThan(moved, 100)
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
        NSApplication.shared.setActivationPolicy(.prohibited)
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
            .thisMac: "pages-settings-window",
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
        for (suffix, appearance): (String, NSAppearance.Name)
            in [("dark", .darkAqua), ("light", .aqua)] {
            try write("one-project-\(suffix)", appearance: appearance,
                      prepare: { state, _ in
                          state.section = .projects
                          state.page = SettingsProjectsPage.page(root: "/Users/me/proj")
                      })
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

        try writeTheStates(client: client, write: { name, drawing, appearance, section, sheet in
            try write(name, drawing: drawing, appearance: appearance,
                      prepare: { state, _ in state.section = section; state.sheet = sheet })
        })
        client.snapshot = proposed
        for (suffix, appearance): (String, NSAppearance.Name)
            in [("dark", .darkAqua), ("light", .aqua)] {
            let window = needsWindow(client: client, appearance: appearance)
            defer { window.close() }
            let name = "needs-proposal-\(suffix).png"
            try window.write(to: folder.appendingPathComponent(name))
            made.append((name, ""))
        }
        client.snapshot = plain

        for (suffix, appearance): (String, NSAppearance.Name)
            in [("dark", .darkAqua), ("light", .aqua)] {
            let light = suffix == "light" ? "--light" : ""
            for state in ["scan", "typed", "paired", "ran-out", "stopped"] {
                let window = pairing(state, client: client, appearance: appearance)
                defer { window.close() }
                let name = "pairing-\(state)-\(suffix).png"
                try window.write(to: folder.appendingPathComponent(name))
                made.append((name, "pages-pairing-window" + light))
            }
            try write("device-open-\(suffix)", drawing: "pages-settings-devices" + light,
                      appearance: appearance, prepare: { state, _ in
                          state.section = .devices
                          state.openBlocks = [SettingsDeviceRules.fold("abc"),
                                              SettingsDeviceRules.detailsFold("abc"),
                                              SettingsDeviceRules.awayFold]
                      })
            try write("devices-solid-\(suffix)", appearance: appearance, solid: true,
                      prepare: { state, _ in state.section = .devices })
            client.snapshot.devices.relayURL = "https://relay.example"
            client.snapshot.devices.relayHealth.stated = true
            client.snapshot.devices.relayHealth.state = "failing"
            client.snapshot.devices.relayHealth.status = 401
            try write("sheet-relay-\(suffix)", drawing: "pages-relay-sheet" + light,
                      appearance: appearance, prepare: { state, _ in
                          state.section = .devices
                          state.sheet = .relay(openLive: false)
                      })
            client.snapshot = plain
            client.snapshot.security = SecuritySection(available: true)
            try write("security-empty-\(suffix)", appearance: appearance,
                      prepare: { state, actions in
                          state.section = .security
                          actions.accessLog.fetch = {
                              var none = AccessLogReport()
                              none.available = true
                              return none
                          }
                      })
            client.snapshot = plain
        }

        XCTAssertGreaterThanOrEqual(made.count, 64)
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
