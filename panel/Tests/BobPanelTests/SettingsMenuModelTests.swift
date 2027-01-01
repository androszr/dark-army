import AppKit
import XCTest
@testable import BobPanel

final class SettingsMenuModelTests: XCTestCase {
    /// The typed-reply row's label, bound once so the inventory, the tick
    /// test and the tooltip test cannot drift from each other.


    private func rows(
        settings: DaemonClient.Settings = DaemonClient.Settings(),
        context: DaemonClient.PanelContext = DaemonClient.PanelContext(),
        enrollment: Enrollment = Enrollment(),
        devices: Devices = Devices(),
        recordingShortcut: Bool = false,
        agentModels: DaemonClient.AgentModels? = nil
    ) -> [SettingsRow] {
        SettingsMenuModel.rows(
            settings: settings, context: context, enrollment: enrollment,
            devices: devices, recordingShortcut: recordingShortcut,
            agentModels: agentModels)
    }

    /// A menu bar that sends the four Agent models keys: the resolved table,
    /// a one-project override map, the allowlist and the drawable slots —
    /// the shape `app.py`'s context push produces.
    static let modelsRaw: [String: Any] = [
        "agent_models": [
            "claude": ["main": "", "planner": "opus", "card-preparer": "haiku"],
            "codex": ["main": "gpt-6-sol", "planner": "gpt-6-astra", "card-preparer": "gpt-6-luna"],
            "grok": ["main": "grok-4.5", "planner": "grok-4.6", "card-preparer": "grok-4.5"],
        ],
        "agent_models_by_root": [
            "/Users/me/proj": ["claude": ["planner": "sonnet"]],
        ],
        "agent_model_options": [
            "claude": ["main": ["opus", "sonnet", "haiku"],
                       "planner": ["opus", "sonnet", "haiku"],
                       "integration-reviewer": ["opus", "sonnet", "haiku"],
                       "card-preparer": ["opus", "sonnet", "haiku"]],
            "codex": ["main": ["gpt-6-astra", "gpt-6-sol", "gpt-6-luna", "gpt-5.6-sol", "gpt-5.6-terra", "gpt-5.6-luna", "gpt-5.5"],
                      "planner": ["gpt-6-astra", "gpt-6-sol", "gpt-6-luna", "gpt-5.6-sol", "gpt-5.6-terra", "gpt-5.6-luna", "gpt-5.5"],
                      "integration-reviewer": ["gpt-6-astra", "gpt-6-sol", "gpt-6-luna", "gpt-5.6-sol", "gpt-5.6-terra", "gpt-5.6-luna", "gpt-5.5"],
                      "card-preparer": ["gpt-6-astra", "gpt-6-sol", "gpt-6-luna", "gpt-5.6-sol", "gpt-5.6-terra", "gpt-5.6-luna", "gpt-5.5"]],
            "grok": ["main": ["grok-4.6", "grok-4.5"],
                     "planner": ["grok-4.6", "grok-4.5"],
                     "integration-reviewer": ["grok-4.6", "grok-4.5"],
                     "card-preparer": ["grok-4.6", "grok-4.5"]],
        ],
        "agent_model_slots": ["main", "planner", "card-preparer"],
    ]

    private func modelSettings() -> DaemonClient.Settings {
        DaemonClient.Settings(Self.modelsRaw, base: DaemonClient.Settings())
    }

    private func picks(_ rows: [SettingsRow]) -> [SettingsRow] {
        rows.filter {
            if case .pick = $0.kind { return true }
            return false
        }
    }

    private func submenuRows(_ rows: [SettingsRow], id: String) -> [SettingsRow]? {
        for row in SettingsMenuModel.flattened(rows) where row.id == id {
            if case .submenu(_, let nested) = row.kind { return nested }
        }
        return nil
    }

    private func mapValue(_ row: SettingsRow) -> [String: String]? {
        if case .pick(_, let value, _) = row.kind, case .map(let record) = value {
            return record
        }
        return nil
    }

    private func isSelected(_ row: SettingsRow) -> Bool {
        if case .pick(_, _, let selected) = row.kind { return selected }
        return false
    }

    private func findToggle(_ rows: [SettingsRow], title: String) -> SettingsRow? {
        SettingsMenuModel.flattened(rows).first { row in
            row.title == title && {
                if case .toggle = row.kind { return true }
                return false
            }()
        }
    }

    private func toggleAction(_ row: SettingsRow) -> String? {
        if case .toggle(let action, _) = row.kind { return action }
        return nil
    }

    private func toggleIsOn(_ row: SettingsRow) -> Bool? {
        if case .toggle(_, let isOn) = row.kind { return isOn }
        return nil
    }

    // MARK: - Inventory

    func testTheRepoEconomySwitchesDefaultAsDecidedAndDecode() {
        let s = DaemonClient.Settings()
        XCTAssertTrue(s.repoFactsEnabled)
        XCTAssertTrue(s.stuckTurnEnabled)
        XCTAssertTrue(s.toolSuggestionsEnabled)
        XCTAssertFalse(s.stuckNudgeEnabled)
        let decoded = DaemonClient.Settings(
            ["stuck_nudge_enabled": true, "repo_facts_enabled": false],
            base: DaemonClient.Settings())
        XCTAssertTrue(decoded.stuckNudgeEnabled)
        XCTAssertFalse(decoded.repoFactsEnabled)
        let flat = SettingsMenuModel.flattened(rows(settings: s))
        for title in ["Learn working commands per project",
                      "Mark sessions stuck on the same failure",
                      "Suggest turning off unused tool servers",
                      "Nudge a stuck session (needs the session channel)"] {
            XCTAssertFalse(flat.first { $0.title == title }?.tooltip.isEmpty ?? true,
                           "\(title) must carry its help text")
        }
    }

    func testTheChiefsRebuildSwitchIsOnUnlessTheDaemonSaysOff() {
        XCTAssertTrue(DaemonClient.Settings().chiefRebuilds)
        let absent = DaemonClient.Settings([:], base: DaemonClient.Settings())
        XCTAssertTrue(absent.chiefRebuilds)
        let off = DaemonClient.Settings(["chief_rebuilds": false],
                                        base: DaemonClient.Settings())
        XCTAssertFalse(off.chiefRebuilds)
    }

    func testFastTrackIsOffUnlessTheDaemonSaysOn() {
        XCTAssertFalse(DaemonClient.Settings().fastTrack)
        let absent = DaemonClient.Settings([:], base: DaemonClient.Settings())
        XCTAssertFalse(absent.fastTrack)
        let on = DaemonClient.Settings(["fast_track": true],
                                       base: DaemonClient.Settings())
        XCTAssertTrue(on.fastTrack)
    }

    func testDefaultTopLevelInventory() {
        // A menu bar that sends the Agent models table: the full inventory.
        let labels = SettingsMenuModel.topLevelLabels(rows(settings: modelSettings()))
        XCTAssertEqual(labels, [
            SettingsMenuModel.killTitle,
            "—",
            "Notifications",
            "—",
            "Session channel (new sessions)",
            "Compact full sessions",
            "Resume after usage limit",
            "Learn working commands per project",
            "Mark sessions stuck on the same failure",
            "Suggest turning off unused tool servers",
            "Nudge a stuck session (needs the session channel)",
            "—",
            "Dark Army may start sessions",
            "The Chief Agent may rebuild and restart Dark Army",
            "Fast track: a Lead makes small changes on main",
            "Delivery Agent: puts its own fixes on main", "Deploy: repairs a failed GitHub test by itself",
            "Pipeline",
            "Model router",
            "Local model",
            "Accounts",
            "Maintenance",
            "Agent models",
            "Close the terminal when a card is done",
            "Show the board as lines",
            "Show cards in epics",
            "Sort cards by",
            "Turn the order round",
            "Group new cards into epics automatically",
            "Regroup now",
            "Not regrouped yet",
            "Window size", "Classic look", "New look",
            "Hosted terminal",
            "Analytics",
            "Dictation",
            "Talk by voice",
            "—",
            "Projects",
            "Devices",
            "Security",
            "—",
            "Design system",
            "—",
            "Advanced",
            "Temporary folders",
            "—",
            "Restart",
            "—",
            "Quit",
        ])
        let submenus = rows(settings: modelSettings()).compactMap { row -> String? in
            if case .submenu = row.kind { return row.title }
            return nil
        }
        XCTAssertEqual(submenus, [
            "Notifications", "Pipeline", "Model router", "Local model", "Accounts", "Maintenance", "Agent models", "Sort cards by", "Window size", "Hosted terminal", "Analytics",
            "Dictation", "Talk by voice",
            "Projects", "Devices", "Security", "Design system", "Advanced",
            "Temporary folders",
        ])
        let removed = [
            "Agent name on tab",
            "Name sessions automatically",
            "Plain-language summaries (new sessions)",
            "End-of-work reports (new sessions)",
            "Answer tool asks from Dark Army",
            "Live cost & context",
            "Wrap up when a card is done",
            "Write card text",
            "File Cards into Folders for Me",
            "Edge ribbon",
            "Nudge when an agent needs you",
            "Ribbon",
            "Launch at login",
            "Session timeout",
        ]
        let titles = Set(SettingsMenuModel.flattened(rows()).map(\.title))
        for title in removed {
            XCTAssertFalse(titles.contains(title), "removed row still present: \(title)")
        }
    }

    func testStaysOpenExactlyForEveryToggleAction() {
        // The full inventory needs the two conditional toggles present: Away
        // access (a daemon that states `remote_enabled`) and Socket link (one
        // that states `relay_ws_enabled` too).
        var devices = Devices()
        devices.remoteStated = true
        devices.relayWSStated = true
        let flat = SettingsMenuModel.flattened(rows(devices: devices))
        let toggleRows = flat.filter {
            if case .toggle = $0.kind { return true }
            return false
        }
        let actions = toggleRows.compactMap(toggleAction)
        XCTAssertEqual(actions, SettingsMenuModel.toggleActions)
        XCTAssertEqual(actions.count, SettingsMenuModel.toggleActions.count)
        for row in toggleRows {
            XCTAssertTrue(row.staysOpen, row.title)
        }
        let withoutRemote = SettingsMenuModel.flattened(rows())
        XCTAssertEqual(withoutRemote.filter { toggleAction($0) != nil }.count,
                       SettingsMenuModel.toggleActions.count - 2)
        XCTAssertFalse(withoutRemote.contains { toggleAction($0) == "set_remote_access" })
        XCTAssertFalse(withoutRemote.contains { toggleAction($0) == "set_relay_ws" })
    }

    func testThePauseSaysUntilWhenFromTheMenuBarsAnswer() throws {
        var settings = DaemonClient.Settings()
        let row = { (s: DaemonClient.Settings, id: String) -> SettingsRow? in
            SettingsMenuModel.flattened(self.rows(settings: s)).first { $0.id == id }
        }
        XCTAssertEqual(row(settings, "toggle:pause_notifications").flatMap(toggleIsOn), false)
        XCTAssertNil(row(settings, "info:notification-buttons"))
        settings = DaemonClient.Settings(["notifications_paused_until": 1_800_000_000.0,
                                          "notification_buttons": false], base: settings)
        let paused = try XCTUnwrap(row(settings, "toggle:pause_notifications"))
        XCTAssertEqual(toggleIsOn(paused), true)
        XCTAssertTrue(paused.tooltip.hasPrefix("Until "), paused.tooltip)
        XCTAssertNotNil(row(settings, "info:notification-buttons"))
        XCTAssertEqual(DaemonClient.Settings(["notifications_paused_until": 0.0], base: settings)
            .notificationsPausedUntil, 0)
    }

    func testStaysOpenForTogglesAndPicksOnly() {
        let flat = SettingsMenuModel.flattened(rows())
        for row in flat {
            switch row.kind {
            case .toggle, .pick:
                XCTAssertTrue(row.staysOpen, row.title)
            default:
                XCTAssertFalse(row.staysOpen, row.title)
            }
        }
        let pickActions = Set(flat.compactMap { row -> String? in
            if case .pick(let action, _, _) = row.kind { return action }
            return nil
        })
        XCTAssertEqual(pickActions, ["set_board_parallel", "set_board_launcher",
                                      "set_board_load_ceiling", "set_default_tool",
                                      "set_deploy_ci_reruns", "set_suite_parallel",
                                      "set_launch_account_choice",
                                      "set_helper_account_choice",
                                      "set_account_thresholds",
                                      "set_maintenance_hour",
                                      "set_panel_scale", "set_battery_buzz_percent",
                                      "set_local_split_mode", "set_local_split_model",
                                      "set_board_sort"])
    }

    /// Two picks, the stored one ticked; 2 when the menu bar sends no key.
    func testBigTestRunsAtOnceTicksTheStoredNumber() {
        func picks(_ settings: DaemonClient.Settings) -> [(String, Bool)] {
            SettingsMenuModel.flattened(rows(settings: settings)).compactMap { row in
                if case .pick("set_suite_parallel", _, let on) = row.kind {
                    return (row.title, on)
                }
                return nil
            }
        }
        let absent = picks(DaemonClient.Settings())
        XCTAssertEqual(absent.map(\.0), ["1 (one at a time)", "2"])
        XCTAssertEqual(absent.map(\.1), [false, true])
        let one = DaemonClient.Settings(["suite_parallel": 1], base: DaemonClient.Settings())
        XCTAssertEqual(picks(one).map(\.1), [true, false])
    }

    /// Off is ticked by default; a chosen level ticks that one row alone.
    func testLowBatteryBuzzTicksTheChosenLevel() {
        func ticked(_ settings: DaemonClient.Settings) -> [String] {
            SettingsMenuModel.flattened(rows(settings: settings)).compactMap { row in
                if case .pick("set_battery_buzz_percent", _, true) = row.kind {
                    return row.title
                }
                return nil
            }
        }
        XCTAssertEqual(ticked(DaemonClient.Settings()), ["Off"])
        var settings = DaemonClient.Settings()
        settings.batteryBuzzPercent = 20
        XCTAssertEqual(ticked(settings), ["20%"])
    }

    func testTickStatesMirrorSettingsFields() {
        var settings = DaemonClient.Settings()
        settings.boardDispatch = false
        settings.boardCloseTerminal = true
        let tree = rows(settings: settings)
        XCTAssertEqual(toggleIsOn(findToggle(tree, title: "Dark Army may start sessions")!), false)
        XCTAssertEqual(toggleIsOn(findToggle(tree, title: "Close the terminal when a card is done")!), true)

        settings.boardDispatch = true
        settings.boardCloseTerminal = false
        let flipped = rows(settings: settings)
        XCTAssertEqual(toggleIsOn(findToggle(flipped, title: "Dark Army may start sessions")!), true)
        XCTAssertEqual(toggleIsOn(findToggle(flipped, title: "Close the terminal when a card is done")!), false)
    }

    /// The switches nobody flipped left the window on 20 Sep 2026; their
    /// preference keys are never renamed and a hand-edited value still
    /// applies, so the *rows* going is all this pins.
    func testRetiredRowsAreAbsentAndTheirKeysStillDecode() {
        let flat = SettingsMenuModel.flattened(rows())
        // Panel size came back on 25 Sep 2026 (the four steps were
        // reachable only by hand-editing the key); it is not retired.
        for title in ["Reply by typing (VS Code sessions)",
                      "Phone push notifications", "Troubleshooting"] {
            XCTAssertFalse(flat.contains { $0.title == title }, title)
        }
        XCTAssertFalse(flat.contains { toggleAction($0) == "set_typed_reply" })
        XCTAssertFalse(flat.contains { toggleAction($0) == "set_phone_push" })
        var settings = DaemonClient.Settings()
        settings.typedReply = true
        settings.panelScale = 150
        settings.phonePush = false
        XCTAssertTrue(settings.typedReply)
        XCTAssertEqual(PanelScale.resolved(settings.panelScale), 150)
    }

    /// Everything a person presses only when something is wrong, or only on
    /// a development checkout, sits under one heading; Restart and Quit stay
    /// on the top level.
    func testAdvancedHoldsTheInstallersTheLaunchLineTheLogAndTheBuild() {
        let tree = rows()
        let advanced = tree.first { $0.title == "Advanced" }
        guard case .submenu(_, let nested)? = advanced?.kind else {
            return XCTFail("Advanced submenu missing")
        }
        XCTAssertEqual(nested.map(\.id), [
            "send:install_hooks",
            SettingsMenuModel.launchRowId,
            "divider:advanced-log",
            "send:open_log",
        ])
        let labels = SettingsMenuModel.topLevelLabels(tree)
        XCTAssertTrue(labels.contains("Restart"))
        XCTAssertTrue(labels.contains("Quit"))
    }

    /// The launch line stays reachable after the first-run checklist has
    /// gone (it lives here, not only on the checklist), and a pending
    /// result updates in place as the context echoes.
    func testTheLaunchLineIsAnInfoRowThatUpdatesFromTheContext() {
        var settings = DaemonClient.Settings()
        let pending = SettingsMenuModel.flattened(rows(settings: settings))
            .first { $0.id == SettingsMenuModel.launchRowId }
        XCTAssertNotNil(pending)
        guard case .info = pending?.kind else { return XCTFail("launch row is not info") }
        XCTAssertEqual(pending?.title,
                       "This launch: Claude Code connection checking…; start at login checking….")
        settings = DaemonClient.Settings(
            ["launch": ["hooks": ["status": "unchanged"],
                        "login_item": ["status": "failed",
                                       "detail": "login item written but launchd did not register it"]]],
            base: settings)
        let settled = SettingsMenuModel.flattened(rows(settings: settings))
            .first { $0.id == SettingsMenuModel.launchRowId }
        XCTAssertEqual(settled?.title,
                       "This launch had a problem: Claude Code connection in place; "
                       + "start at login failed — login item written but launchd did not register it.")
    }

    func testEnrollmentThreeState() {
        let unavailable = SettingsMenuModel.flattened(rows(enrollment: Enrollment()))
        XCTAssertTrue(unavailable.contains { $0.title == "Dark Army has not sent the list of projects yet." })
        XCTAssertFalse(unavailable.contains { $0.title == "No project is enrolled" })

        var empty = Enrollment()
        empty.available = true
        let emptyTree = SettingsMenuModel.flattened(rows(enrollment: empty))
        XCTAssertTrue(emptyTree.contains { $0.title == "No project is enrolled" })
        XCTAssertFalse(emptyTree.contains { $0.title == "Dark Army has not sent the list of projects yet." })

        var listed = Enrollment()
        listed.available = true
        listed.enrolled = [EnrolledProject(root: "/a/proj", label: "proj")]
        let listedTree = rows(enrollment: listed)
        let projects = listedTree.first { $0.title == "Projects" }
        guard case .submenu(_, let nested)? = projects?.kind else {
            return XCTFail("Projects submenu missing")
        }
        XCTAssertEqual(nested.map(\.title), [
            "proj", "", "Enrol a folder…",
        ])
        XCTAssertTrue(nested.contains { if case .divider = $0.kind { return true }; return false })
    }

    func testKnowledgeRowPerEnrolledProject() {
        var listed = Enrollment()
        listed.available = true
        listed.enrolled = [EnrolledProject(root: "/a/proj", label: "proj")]
        let with = SettingsMenuModel.flattened(rows(enrollment: listed))
        XCTAssertTrue(with.contains { $0.title == "Knowledge" })
        let knowledge = with.first { $0.title == "Knowledge" }
        if case .custom(.knowledge(let root))? = knowledge?.kind {
            XCTAssertEqual(root, "/a/proj")
        } else {
            XCTFail("Knowledge must be custom knowledge")
        }
    }

    func testUnenrolIsOnePlainRedRow() {
        var listed = Enrollment()
        listed.available = true
        listed.enrolled = [EnrolledProject(root: "/a/proj", label: "proj")]
        let rows = SettingsMenuModel.flattened(rows(enrollment: listed))
        let unenrol = rows.first { $0.title == "Un-enrol" }
        XCTAssertEqual(unenrol?.kind, .custom(.unenrol(root: "/a/proj")))
        XCTAssertEqual(unenrol?.danger, true)
    }

    func testPairDeviceIsAbsentWhilePhoneAccessIsOff() {
        var listed = Devices()
        listed.available = true
        let off = SettingsMenuModel.flattened(rows(devices: listed))
        XCTAssertFalse(off.contains { $0.title == "Pair a device…" })
        XCTAssertTrue(off.contains { $0.title == "Phone access" })
    }

    func testPairDeviceIsAbsentWhenLanIsNotListening() {
        var listed = Devices()
        listed.available = true
        listed.lanEnabled = false
        var settings = DaemonClient.Settings()
        settings.lanAccess = true
        let tree = SettingsMenuModel.flattened(
            rows(settings: settings, devices: listed))
        XCTAssertTrue(tree.contains { $0.title == "Phone access" })
        XCTAssertFalse(tree.contains { $0.title == "Pair a device…" })
    }

    func testPairDeviceIsPresentWhenLanEnabled() {
        var listed = Devices()
        listed.available = true
        listed.lanEnabled = true
        var settings = DaemonClient.Settings()
        settings.lanAccess = true
        let tree = SettingsMenuModel.flattened(
            rows(settings: settings, devices: listed))
        XCTAssertTrue(tree.contains { $0.title == "Pair a device…" })
    }

    /// The exposure caption sits under Phone access only while the listener
    /// is actually bound — the preference alone draws nothing.
    func testLanExposureCaptionIsPresentWhileTheDoorIsOpen() {
        var listed = Devices()
        listed.available = true
        listed.lanEnabled = true
        var settings = DaemonClient.Settings()
        settings.lanAccess = true
        let tree = SettingsMenuModel.flattened(
            rows(settings: settings, devices: listed))
        let caption = tree.first { $0.id == "info:lan-exposure" }
        XCTAssertNotNil(caption)
        XCTAssertTrue(caption?.title.contains("Every device on this Wi-Fi") ?? false)
        XCTAssertTrue(caption?.title.contains("VPN") ?? false)
        let toggleIndex = tree.firstIndex { $0.title == "Phone access" }
        let captionIndex = tree.firstIndex { $0.id == "info:lan-exposure" }
        XCTAssertEqual(captionIndex, toggleIndex.map { $0 + 1 })
    }

    func testLanExposureCaptionIsAbsentWhileTheDoorIsShut() {
        var listed = Devices()
        listed.available = true
        listed.lanEnabled = false
        var settings = DaemonClient.Settings()
        settings.lanAccess = true
        let tree = SettingsMenuModel.flattened(
            rows(settings: settings, devices: listed))
        XCTAssertFalse(tree.contains { $0.id == "info:lan-exposure" })
        let off = SettingsMenuModel.flattened(rows(devices: listed))
        XCTAssertFalse(off.contains { $0.id == "info:lan-exposure" })
    }

    func testUnpairIsOnePlainRedRow() {
        var listed = Devices()
        listed.available = true
        listed.devices = [PairedDevice(id: "dev1", name: "Kitchen")]
        var settings = DaemonClient.Settings()
        settings.lanAccess = true
        let rows = SettingsMenuModel.flattened(rows(settings: settings, devices: listed))
        let unpair = rows.first { $0.title == "Un-pair" }
        XCTAssertEqual(unpair?.kind, .custom(.unpair(deviceId: "dev1")))
        XCTAssertEqual(unpair?.danger, true)
    }

    func testPickerSelectedMapping() {
        var settings = DaemonClient.Settings()
        settings.boardParallel = 2
        let flat = SettingsMenuModel.flattened(rows(settings: settings))

        func pick(_ action: String, selected: Bool) -> [String] {
            flat.compactMap { row in
                guard case .pick(let act, _, let isSelected) = row.kind,
                      act == action, isSelected == selected else { return nil }
                return row.title
            }
        }
        XCTAssertEqual(pick("set_board_parallel", selected: true), ["2"])
        XCTAssertTrue(pick("set_board_parallel", selected: false)
            .contains("1 (one at a time)"))
    }

    /// Six published choices make six rows; a stored 8 is ticked, and a
    /// hand-edited 5 is listed and ticked.
    func testTheDialListsThePublishedChoices() {
        func dial(_ stored: Int) -> (all: [String], ticked: [String]) {
            var settings = DaemonClient.Settings()
            settings.boardParallel = stored
            let flat = SettingsMenuModel.flattened(SettingsMenuModel.rows(
                settings: settings, context: DaemonClient.PanelContext(),
                enrollment: Enrollment(), recordingShortcut: false,
                parallelChoices: [1, 2, 3, 4, 6, 8]))
            var all: [String] = []
            var ticked: [String] = []
            for row in flat {
                guard case .pick(let act, _, let selected) = row.kind,
                      act == "set_board_parallel" else { continue }
                all.append(row.title)
                if selected { ticked.append(row.title) }
            }
            return (all, ticked)
        }
        XCTAssertEqual(dial(8).all, ["1 (one at a time)", "2", "3", "4", "6", "8"])
        XCTAssertEqual(dial(8).ticked, ["8"])
        XCTAssertEqual(dial(5).all,
                       ["1 (one at a time)", "2", "3", "4", "5", "6", "8"])
        XCTAssertEqual(dial(5).ticked, ["5"])
    }

    func testBuildLineIsDisabledAndRebuildIsOmittedByDefault() {
        var context = DaemonClient.PanelContext()
        context.build = "Build stale (built Aug 30 15:06)"
        var settings = DaemonClient.Settings()
        settings.version = "1.2.3"
        let flat = SettingsMenuModel.flattened(rows(settings: settings, context: context))
        let titles = flat.map(\.title)
        XCTAssertTrue(titles.contains("Build stale (built Aug 30 15:06) — 1.2.3"))
        XCTAssertFalse(titles.contains(RebuildControl.name))
        let build = flat.first { $0.id == "info:build" }
        XCTAssertEqual(build?.disabled, true)
        if case .info? = build?.kind {} else { XCTFail("build line must be info") }

        XCTAssertFalse(SettingsMenuModel.flattened(rows()).contains { row in
            row.title.hasPrefix("Rebuild")
        })
    }

    func testCanRebuildFalseOmitsRebuildAndTrueInsertsItUnderAdvanced() {
        XCTAssertFalse(SettingsMenuModel.flattened(rows()).contains { $0.title == RebuildControl.name })

        var context = DaemonClient.PanelContext()
        context.canRebuild = true
        context.rebuildLabel = "Rebuild & Deploy"
        let flat = SettingsMenuModel.flattened(rows(context: context))
        XCTAssertTrue(flat.contains { $0.title == RebuildControl.name })
        // Under Advanced, never on the top level.
        XCTAssertFalse(SettingsMenuModel.topLevelLabels(rows(context: context))
            .contains(RebuildControl.name))
        let rebuild = flat.first { $0.id == "send:rebuild" }
        XCTAssertEqual(rebuild?.disabled, false)
        XCTAssertTrue(rebuild?.tooltip.contains("puts it in Applications") ?? false)

        var settings = DaemonClient.Settings()
        settings.rebuilding = true
        let busy = SettingsMenuModel.flattened(rows(settings: settings, context: context))
            .first { $0.id == "send:rebuild" }
        XCTAssertEqual(busy?.title, "Rebuilding…")
        XCTAssertEqual(busy?.disabled, true)
    }

    func testTooltipsNonEmptyOnEveryRowThatCarriesHelpToday() {
        var settings = DaemonClient.Settings()
        settings.accessibilityTrusted = false
        let flat = SettingsMenuModel.flattened(rows(settings: settings))
        let mustHaveHelp = [
            "Session channel (new sessions)",
            "Compact full sessions",
            "Dark Army may start sessions",
            "Agents per project",
            "Start queued cards automatically",
            "Close the terminal when a card is done",
            "Record shortcut…",
            "Open Accessibility Settings",
        ]
        for title in mustHaveHelp {
            guard let row = flat.first(where: { $0.title == title }) else {
                XCTFail("missing row \(title)")
                continue
            }
            XCTAssertFalse(row.tooltip.isEmpty, "\(title) must keep its help text")
        }
    }

    @MainActor
    // MARK: - Agent pack

    func testPackRowsAbsentWhenUnavailable() {
        var listed = Enrollment()
        listed.available = true
        listed.enrolled = [EnrolledProject(root: "/a/proj", label: "proj")]
        let flat = SettingsMenuModel.flattened(rows(enrollment: listed))
        XCTAssertFalse(flat.contains { $0.id.hasPrefix("custom:installPack:") })
        XCTAssertFalse(flat.contains { $0.title.contains("Dark Army does not install") })
    }

    func testPackSelfRootsShowRefusalWithoutStamp() {
        var listed = Enrollment()
        listed.available = true
        listed.enrolled = [EnrolledProject(root: "/a/checkout", label: "checkout")]
        var settings = DaemonClient.Settings()
        settings.agentPack.available = true
        settings.agentPack.selfRoots = ["/a/checkout"]
        let flat = SettingsMenuModel.flattened(
            rows(settings: settings, enrollment: listed))
        XCTAssertTrue(flat.contains {
            $0.title == "Dark Army does not install the pack into its own project"
        })
        XCTAssertFalse(flat.contains { $0.id.hasPrefix("custom:installPack:") })
        XCTAssertFalse(flat.contains { $0.title == "Web" })
    }

    func testPackSelfRootShowsRefusalNotProfiles() {
        var listed = Enrollment()
        listed.available = true
        listed.enrolled = [EnrolledProject(root: "/a/bob", label: "bob")]
        var settings = DaemonClient.Settings()
        settings.agentPack.available = true
        settings.agentPack.selfRoot = "/a/bob"
        let flat = SettingsMenuModel.flattened(
            rows(settings: settings, enrollment: listed))
        XCTAssertTrue(flat.contains {
            $0.title == "Dark Army does not install the pack into its own project"
        })
        XCTAssertFalse(flat.contains { $0.id.hasPrefix("custom:installPack:") })
        XCTAssertFalse(flat.contains { $0.title == "Web" })
    }

    func testPackInstallingHidesProfiles() {
        var listed = Enrollment()
        listed.available = true
        listed.enrolled = [EnrolledProject(root: "/a/proj", label: "proj")]
        var settings = DaemonClient.Settings()
        settings.agentPack.available = true
        settings.agentPack.installing = ["/a/proj"]
        let flat = SettingsMenuModel.flattened(
            rows(settings: settings, enrollment: listed))
        XCTAssertTrue(flat.contains { $0.title == "Installing the agent pack…" })
        XCTAssertFalse(flat.contains { $0.title == "Web" })
        XCTAssertFalse(flat.contains { $0.id.hasPrefix("custom:installPack:") })
    }

    func testPackOfferHasThreeProfilesAndArms() {
        var listed = Enrollment()
        listed.available = true
        listed.enrolled = [EnrolledProject(root: "/a/proj", label: "proj")]
        var settings = DaemonClient.Settings()
        settings.agentPack.available = true
        let idle = SettingsMenuModel.flattened(
            rows(settings: settings, enrollment: listed))
        let ticks = idle.filter { $0.id.hasPrefix("custom:packKind:/a/proj:") }
        XCTAssertEqual(ticks.map(\.title), ["Web", "iOS", "Mac app"])
        XCTAssertFalse(ticks.contains(where: \.checked))
        let install = idle.first { $0.id == "custom:installPack:/a/proj" }
        XCTAssertEqual(install?.title, "Install")
        XCTAssertEqual(install?.disabled, true)
        XCTAssertEqual(install?.tooltip, "Tick at least one kind.")
        let nine = SettingsMenuModel.flattened(SettingsMenuModel.packRows(
            for: "/a/proj", pack: settings.agentPack,
            ticks: Set((1...9).map { "k\($0)" })))
            .first { $0.id == "custom:installPack:/a/proj" }
        XCTAssertEqual(nine?.disabled, true)
        XCTAssertEqual(nine?.tooltip, "Tick at most eight kinds.")
    }

    func testPackOfferDrawsTheDaemonsProfileList() {
        var listed = Enrollment()
        listed.available = true
        listed.enrolled = [EnrolledProject(root: "/a/proj", label: "proj")]
        let raw: [String: Any] = [
            "agent_pack": [
                "available": true,
                "profiles": [
                    ["id": "web", "label": "Web"],
                    ["id": "python-cli", "label": ""],
                    ["label": "no id"],
                ],
            ] as [String: Any],
        ]
        let settings = DaemonClient.Settings(raw, base: DaemonClient.Settings())
        XCTAssertEqual(settings.agentPack.profiles.map(\.id), ["web", "python-cli"])
        let flat = SettingsMenuModel.flattened(
            rows(settings: settings, enrollment: listed))
        XCTAssertTrue(flat.contains { $0.title == "Web" })
        XCTAssertTrue(flat.contains { $0.title == "python-cli" })
        let mine = flat.first { $0.id == "custom:packKind:/a/proj:python-cli" }
        XCTAssertEqual(mine?.kind,
                       .custom(.packKind(root: "/a/proj", kind: "python-cli")))
    }

    func testPackInstalledShowsStatusReinstallAndStop() {
        var listed = Enrollment()
        listed.available = true
        listed.enrolled = [EnrolledProject(root: "/a/proj", label: "proj")]
        var settings = DaemonClient.Settings()
        settings.agentPack.available = true
        var row = DaemonClient.AgentPackProject()
        row.root = "/a/proj"
        row.profile = "both"
        row.lastSyncAt = Date().timeIntervalSince1970
        row.lastResult = "ok"
        settings.agentPack.projects = [row]
        let idle = SettingsMenuModel.flattened(
            rows(settings: settings, enrollment: listed))
        XCTAssertTrue(idle.contains { $0.title.hasPrefix("Agent pack: Web and iOS · synced") })
        XCTAssertEqual(idle.filter(\.checked).map(\.title), ["Web", "iOS"])
        XCTAssertTrue(idle.contains { $0.title == "Re-install Web and iOS" })
        XCTAssertTrue(idle.contains { $0.title == "Stop syncing" })
        XCTAssertEqual(idle.first { $0.title == "Stop syncing" }?.danger, true)

        // A sync that failed says why instead of when.
        settings.agentPack.projects[0].profile = "web"
        settings.agentPack.projects[0].lastResult = "not enrolled"
        XCTAssertTrue(SettingsMenuModel.flattened(
            rows(settings: settings, enrollment: listed)).contains {
            $0.title == "Agent pack: Web · last sync: not enrolled"
        })
    }

    func testAgentPackDecodesAbsentAsUnavailable() {
        let settings = DaemonClient.Settings([:], base: DaemonClient.Settings())
        XCTAssertFalse(settings.agentPack.available)
        XCTAssertEqual(settings.agentPack.projects.count, 0)
        let raw: [String: Any] = [
            "agent_pack": [
                "available": true,
                "self_root": "/a/bob",
                "installing": ["/a/proj"],
                "projects": [[
                    "root": "/a/proj",
                    "profile": "ios",
                    "last_sync_at": 1,
                    "last_result": "ok",
                ]],
            ] as [String: Any],
        ]
        let decoded = DaemonClient.Settings(raw, base: DaemonClient.Settings())
        XCTAssertTrue(decoded.agentPack.available)
        XCTAssertEqual(decoded.agentPack.selfRoot, "/a/bob")
        XCTAssertEqual(decoded.agentPack.installing, ["/a/proj"])
        XCTAssertEqual(decoded.agentPack.projects.first?.profile, "ios")
        let withSelves = DaemonClient.Settings(
            ["agent_pack": ["available": true, "self_roots": ["/a/checkout"]]
                as [String: Any]],
            base: DaemonClient.Settings())
        XCTAssertEqual(withSelves.agentPack.selfRoots, ["/a/checkout"])
        XCTAssertTrue(withSelves.agentPack.isSelf("/a/checkout"))
    }

    func testResyncRowOnlyWhenPackAvailable() {
        let hidden = SettingsMenuModel.flattened(rows())
        XCTAssertFalse(hidden.contains { $0.title == "Re-sync agent packs" })
        var settings = DaemonClient.Settings()
        settings.agentPack.available = true
        let shown = SettingsMenuModel.flattened(rows(settings: settings))
        XCTAssertTrue(shown.contains { $0.title == "Re-sync agent packs" })
    }

    // MARK: - The kill switch

    /// First in the inventory, and drawn in the settings window's sidebar
    /// footer beside Restart and Quit, on every section.
    func testKillSwitchLeadsTheInventory() {
        let tree = rows()
        XCTAssertEqual(tree.first?.id, SettingsMenuModel.killRowId)
        XCTAssertEqual(tree.first?.title, SettingsMenuModel.killTitle)
        XCTAssertEqual(tree.first?.danger, true)
        if case .custom(let action) = tree.first?.kind {
            XCTAssertEqual(action, .killSwitch)
        } else {
            XCTFail("the kill switch is not a custom row")
        }
        // Red words are the rows that ask before they act, and no other.
        for row in SettingsMenuModel.flattened(tree) where row.danger {
            guard case .custom(let action) = row.kind else {
                return XCTFail("\(row.id) is red and is no asked press")
            }
            XCTAssertTrue(SettingsAsks.asks(action), row.id)
        }
    }

    /// The tooltip has to say what survives, or the press is a guess.
    func testKillSwitchTooltipNamesWhatIsLeftAlone() {
        let tip = SettingsMenuModel.killTooltip
        XCTAssertTrue(tip.contains("VS Code"), tip)
        XCTAssertTrue(tip.contains("no undo"), tip)
    }

    // MARK: - Agent models

    func testAgentModelsPageIsAbsentWhenTheMenuBarSendsNoTable() {
        let ids = SettingsMenuModel.structureIds(rows())
        XCTAssertFalse(ids.contains(SettingsMenuModel.agentModelsRowId))
        XCTAssertFalse(ids.contains { $0.hasPrefix("submenu:agent-models") })
        XCTAssertFalse(DaemonClient.Settings().agentModels.available)
        // An older push carrying only the pack block leaves it absent too.
        let older = DaemonClient.Settings(["agent_pack": ["available": true]],
                                          base: DaemonClient.Settings())
        XCTAssertFalse(older.agentModels.available)
    }

    func testAgentModelsDecodeFromTheContextPush() {
        let models = modelSettings().agentModels
        XCTAssertTrue(models.available)
        XCTAssertEqual(models.slots, ["main", "planner", "card-preparer"])
        XCTAssertEqual(models.chosen(provider: "claude", slot: "planner"), "opus")
        XCTAssertEqual(models.chosen(provider: "grok", slot: "main"), "grok-4.5")
        XCTAssertEqual(models.override(root: "/Users/me/proj", provider: "claude",
                                       slot: "planner"), "sonnet")
        XCTAssertNil(models.override(root: "/Users/me/proj", provider: "codex",
                                     slot: "planner"))
        XCTAssertEqual(models.allowed(provider: "codex", slot: "card-preparer"),
                       ["gpt-6-astra", "gpt-6-sol", "gpt-6-luna", "gpt-5.6-sol",
                        "gpt-5.6-terra", "gpt-5.6-luna", "gpt-5.5"])
    }

    func testEachProviderBlockHasOneInfoRowThenTheChipsPerDrawableSlot() {
        let tree = rows(settings: modelSettings())
        let models = modelSettings().agentModels
        for provider in DaemonClient.AgentModels.providers {
            guard let block = submenuRows(tree, id: "submenu:agent-models:\(provider)") else {
                return XCTFail("no block for \(provider)")
            }
            var cursor = 0
            for slot in models.slots {
                let head = block[cursor]
                XCTAssertEqual(head.kind, .info)
                XCTAssertEqual(head.title, SettingsMenuModel.slotLabel(slot))
                let allowed = models.allowed(provider: provider, slot: slot)
                let chips = Array(block[(cursor + 1)...(cursor + 1 + allowed.count)])
                XCTAssertEqual(picks(chips).count, 1 + allowed.count, "\(provider)/\(slot)")
                XCTAssertEqual(chips[0].title, SettingsMenuModel.defaultModelLabel)
                XCTAssertEqual(chips.dropFirst().map(\.title), allowed)
                for chip in chips {
                    guard case .pick(let action, _, _) = chip.kind else {
                        return XCTFail("not a pick: \(chip.id)")
                    }
                    XCTAssertEqual(action, SettingsMenuModel.agentModelAction)
                    let value = mapValue(chip)
                    XCTAssertEqual(value?["provider"], provider)
                    XCTAssertEqual(value?["slot"], slot)
                    XCTAssertNotNil(value?["model"])
                    XCTAssertNil(value?["root"])
                }
                cursor += 1 + 1 + allowed.count
            }
            XCTAssertEqual(cursor, block.count, "\(provider) block has extra rows")
        }
        // `main` reads "Builder session"; a role is its brief's name.
        XCTAssertEqual(SettingsMenuModel.slotLabel("main"), "Builder session")
        XCTAssertEqual(SettingsMenuModel.slotLabel("card-preparer"), "card-preparer")
        // The shunt skill's cheap helper has a plain name; it is not a brief.
        XCTAssertEqual(SettingsMenuModel.slotLabel("worker"), "Shunt worker")
    }

    func testTheSelectedChipMatchesTheResolvedTable() {
        let tree = rows(settings: modelSettings())
        let claude = submenuRows(tree, id: "submenu:agent-models:claude")!
        let selected = picks(claude).filter(isSelected).map { mapValue($0)! }
        XCTAssertEqual(selected, [
            ["provider": "claude", "slot": "main", "model": ""],
            ["provider": "claude", "slot": "planner", "model": "opus"],
            ["provider": "claude", "slot": "card-preparer", "model": "haiku"],
        ])
        let grok = submenuRows(tree, id: "submenu:agent-models:grok")!
        let grokMain = picks(grok).filter(isSelected).first!
        XCTAssertEqual(grokMain.title, "grok-4.5")
        XCTAssertEqual(mapValue(grokMain)?["model"], "grok-4.5")
        let codex = submenuRows(tree, id: "submenu:agent-models:codex")!
        let codexSelected = picks(codex).filter(isSelected).map { mapValue($0)! }
        XCTAssertEqual(codexSelected, [
            ["provider": "codex", "slot": "main", "model": "gpt-6-sol"],
            ["provider": "codex", "slot": "planner", "model": "gpt-6-astra"],
            ["provider": "codex", "slot": "card-preparer", "model": "gpt-6-luna"],
        ])
    }

    func testAnUndrawableSlotProducesNoRows() {
        let tree = rows(settings: modelSettings())
        let flat = SettingsMenuModel.flattened(tree)
        XCTAssertFalse(flat.contains { $0.id.contains("integration-reviewer") })
        XCTAssertFalse(flat.contains { mapValue($0)?["slot"] == "integration-reviewer" })
    }

    func testTheProjectSubmenuLeadsWithInheritAndCarriesTheRoot() {
        var enrollment = Enrollment()
        enrollment.available = true
        enrollment.enrolled = [EnrolledProject(root: "/Users/me/proj", label: "proj")]
        let tree = rows(settings: modelSettings(), enrollment: enrollment)
        let root = "/Users/me/proj"
        guard let project = submenuRows(
            tree, id: SettingsMenuModel.projectAgentModelsPrefix + root) else {
            return XCTFail("no per-project Agent models submenu")
        }
        XCTAssertEqual(project.count, 3)
        guard let claude = submenuRows(project, id: "submenu:agent-models:claude:\(root)") else {
            return XCTFail("no claude block under the project")
        }
        let models = modelSettings().agentModels
        var cursor = 0
        for slot in models.slots {
            XCTAssertEqual(claude[cursor].kind, .info)
            let allowed = models.allowed(provider: "claude", slot: slot)
            let chips = Array(claude[(cursor + 1)...(cursor + 2 + allowed.count)])
            XCTAssertEqual(chips.count, 2 + allowed.count)
            XCTAssertEqual(chips[0].title, SettingsMenuModel.inheritLabel)
            XCTAssertEqual(mapValue(chips[0])?["model"], "inherit")
            XCTAssertEqual(chips[1].title, SettingsMenuModel.defaultModelLabel)
            for chip in chips {
                XCTAssertEqual(mapValue(chip)?["root"], root)
                XCTAssertEqual(mapValue(chip)?["provider"], "claude")
                XCTAssertEqual(mapValue(chip)?["slot"], slot)
            }
            // Inherit is selected where the override map has no entry; the
            // override's own name where it has one.
            let chosen = chips.filter(isSelected)
            XCTAssertEqual(chosen.count, 1, slot)
            if slot == "planner" {
                XCTAssertEqual(chosen.first?.title, "sonnet")
            } else {
                XCTAssertEqual(chosen.first?.title, SettingsMenuModel.inheritLabel)
            }
            cursor += 2 + allowed.count + 1
        }
        XCTAssertEqual(cursor, claude.count)
        // The machine-wide page carries no root.
        let global = submenuRows(tree, id: "submenu:agent-models:claude")!
        XCTAssertTrue(picks(global).allSatisfy { mapValue($0)?["root"] == nil })
        XCTAssertFalse(picks(global).contains { $0.title == SettingsMenuModel.inheritLabel })
    }

    func testTheProjectSubmenuIsAbsentWithoutATable() {
        var enrollment = Enrollment()
        enrollment.available = true
        enrollment.enrolled = [EnrolledProject(root: "/Users/me/proj", label: "proj")]
        let ids = SettingsMenuModel.structureIds(rows(enrollment: enrollment))
        XCTAssertFalse(ids.contains { $0.hasPrefix("submenu:agent-models") })
        XCTAssertFalse(ids.contains {
            $0.hasPrefix(SettingsMenuModel.projectAgentModelsPrefix) })
    }

    func testEveryAgentModelChipNamesItsProviderAndSlotOnHover() {
        var enrollment = Enrollment()
        enrollment.available = true
        enrollment.enrolled = [EnrolledProject(root: "/Users/me/proj", label: "proj")]
        let tree = rows(settings: modelSettings(), enrollment: enrollment)
        let chips = SettingsMenuModel.flattened(tree).filter {
            if case .pick(let action, _, _) = $0.kind {
                return action == SettingsMenuModel.agentModelAction
            }
            return false
        }
        XCTAssertFalse(chips.isEmpty)
        for chip in chips {
            let value = mapValue(chip)!
            let expected = SettingsMenuModel.agentModelTooltip(
                provider: value["provider"]!, slot: value["slot"]!, root: value["root"])
            XCTAssertEqual(chip.tooltip, expected)
            XCTAssertTrue(chip.tooltip.hasPrefix(value["provider"]! + " · "))
            XCTAssertTrue(chip.tooltip.contains(SettingsMenuModel.slotLabel(value["slot"]!)))
            if value["root"] != nil {
                XCTAssertTrue(chip.tooltip.hasSuffix(" · proj"), chip.tooltip)
            }
        }
    }

    func testEveryAgentModelValueIsAMapAndBoxesToADictionary() {
        let tree = rows(settings: modelSettings())
        let chips = SettingsMenuModel.flattened(tree).filter {
            if case .pick(let action, _, _) = $0.kind {
                return action == SettingsMenuModel.agentModelAction
            }
            return false
        }
        XCTAssertFalse(chips.isEmpty)
        var ids = Set<String>()
        for chip in chips {
            guard case .pick(_, let value, _) = chip.kind,
                  case .map(let record) = value else {
                return XCTFail("not a map: \(chip.id)")
            }
            XCTAssertEqual(Set(record.keys), ["provider", "slot", "model"])
            XCTAssertTrue(value.boxed is [String: String])
            XCTAssertTrue(chip.staysOpen)
            XCTAssertTrue(ids.insert(chip.id).inserted, "duplicate id \(chip.id)")
        }
    }

    // MARK: - Security

    func testSecurityGroupStatesTheOpenAlertCountAndOffersTheLog() {
        let none = SettingsMenuModel.securityRows(SecuritySection(available: true))
        XCTAssertEqual(none.map(\.title), ["No open alerts", "Every refused try"])
        XCTAssertEqual(none[1].kind, .custom(.accessLog))
        let one = SettingsMenuModel.securityRows(
            SecuritySection(available: true, alerts: [AccessAlert(id: "a")]))
        XCTAssertEqual(one[0].title, "1 open alert")
        let two = SettingsMenuModel.securityRows(
            SecuritySection(available: true,
                            alerts: [AccessAlert(id: "a"), AccessAlert(id: "b")]))
        XCTAssertEqual(two[0].title, "2 open alerts")
        // An older daemon states nothing: the log is unavailable, and
        // nothing it happens to carry is counted.
        let stale = SettingsMenuModel.securityRows(
            SecuritySection(available: false, alerts: [AccessAlert(id: "a")]))
        XCTAssertEqual(stale[0].title, "Refused tries have not been reported yet")
        XCTAssertEqual(SettingsMenuModel.securityRows(SecuritySection())[0].title,
                       "Refused tries have not been reported yet")
    }

    // MARK: - Accounts (docs/launch-accounts.md)

    private func accountSettings(choice: String = "auto",
                                 status: String = "current") -> DaemonClient.Settings {
        DaemonClient.Settings([
            "launch_accounts_enabled": true,
            "launch_account_choice": choice,
            "launch_accounts": [[
                "id": "a1b2c3d4", "label": "Work", "config_dir": "/Users/x/.claude-work",
                "status": status, "status_words": "needs a repair", "seen": true,
                "ready": status == "current", "five_hour_pct": 42.0,
            ]],
            "launch_account_main": ["five_hour_pct": 91],
        ], base: DaemonClient.Settings())
    }

    func testTheAccountsSwitchIsAToggleAction() {
        XCTAssertTrue(SettingsMenuModel.toggleActions.contains("set_launch_accounts_enabled"))
        let flat = SettingsMenuModel.flattened(rows(settings: accountSettings()))
        let row = flat.first { $0.id == "toggle:set_launch_accounts_enabled" }
        XCTAssertEqual(row.flatMap(toggleIsOn), true)
        XCTAssertEqual(row?.title, "Use more than one Claude account")
    }

    func testAnOlderMenuBarDrawsTheSwitchOffAndNoAccounts() {
        let s = DaemonClient.Settings()
        XCTAssertFalse(s.launchAccountsEnabled)
        XCTAssertEqual(s.launchAccountChoice, "auto")
        XCTAssertTrue(s.launchAccounts.isEmpty)
        let list = submenuRows(rows(), id: "submenu:account-list") ?? []
        XCTAssertEqual(list.map(\.id), ["info:account:main"])
    }

    func testTheChoicePicksSendAutoMainAndIdsAndMarkTheCurrentOne() {
        let choices = submenuRows(rows(settings: accountSettings(choice: "a1b2c3d4")),
                                  id: "submenu:new-sessions-use") ?? []
        var sent: [String] = []
        var selected: [String] = []
        for row in choices {
            guard case .pick(let action, let value, let isSelected) = row.kind,
                  case .string(let text) = value else { return XCTFail("not a pick") }
            XCTAssertEqual(action, "set_launch_account_choice")
            sent.append(text)
            if isSelected { selected.append(text) }
        }
        XCTAssertEqual(sent, ["auto", "main", "a1b2c3d4"])
        XCTAssertEqual(selected, ["a1b2c3d4"])
        XCTAssertEqual(choices.map(\.title).last, "Work")
    }

    func testHelpersUseFollowsSessionsStartOnAndPicksMainPlusEachAccount() {
        let flat = SettingsMenuModel.flattened(rows(settings: accountSettings()))
        let ids = flat.map(\.id)
        let sessions = ids.firstIndex(of: "submenu:new-sessions-use")
        let helpers = ids.firstIndex(of: "submenu:helpers-use")
        XCTAssertNotNil(helpers)
        if let sessions, let helpers { XCTAssertTrue(helpers > sessions) }
        let choices = submenuRows(rows(settings: accountSettings()),
                                  id: "submenu:helpers-use") ?? []
        var sent: [String] = []
        for row in choices {
            guard case .pick(let action, let value, _) = row.kind,
                  case .string(let text) = value else { return XCTFail("not a pick") }
            XCTAssertEqual(action, "set_helper_account_choice")
            sent.append(text)
        }
        XCTAssertEqual(sent, ["main", "a1b2c3d4"])
    }

    func testHelpersUseSelectionFollowsTheStoredChoiceAndReadsMainWhenAbsent() {
        XCTAssertEqual(DaemonClient.Settings().helperAccountChoice, "main")
        var settings = accountSettings()
        settings = DaemonClient.Settings(["helper_account_choice": "a1b2c3d4"],
                                         base: settings)
        var selected: [String] = []
        for row in submenuRows(rows(settings: settings), id: "submenu:helpers-use") ?? [] {
            if case .pick(_, .string(let text), true) = row.kind { selected.append(text) }
        }
        XCTAssertEqual(selected, ["a1b2c3d4"])
        let plain = submenuRows(rows(settings: accountSettings()),
                                id: "submenu:helpers-use") ?? []
        var plainSelected: [String] = []
        for row in plain {
            if case .pick(_, .string(let text), true) = row.kind { plainSelected.append(text) }
        }
        XCTAssertEqual(plainSelected, ["main"])
    }

    func testHelperInfoRowsAppearOnlyWithANonEmptyLine() {
        XCTAssertEqual(DaemonClient.LaunchAccount(row: ["id": "x1"])?.helperLine, "")
        let none = SettingsMenuModel.flattened(rows(settings: accountSettings())).map(\.id)
        XCTAssertFalse(none.contains("info:account-helpers:a1b2c3d4"))
        XCTAssertFalse(none.contains("info:account-helpers:main"))
        let with = DaemonClient.Settings([
            "launch_accounts_enabled": true,
            "launch_accounts": [["id": "a1b2c3d4", "label": "Work",
                                 "helper_line": "Helpers today: 1 hand-off"]],
            "launch_account_main": ["helper_line": "Helpers today: 2 hand-offs, 2 of them a fallback"],
        ], base: DaemonClient.Settings())
        let ids = SettingsMenuModel.flattened(rows(settings: with)).map(\.id)
        XCTAssertTrue(ids.contains("info:account-helpers:a1b2c3d4"))
        XCTAssertTrue(ids.contains("info:account-helpers:main"))
    }

    func testTheLimitsReadTheirDefaultsAndFollowTheStoredValues() {
        let s = DaemonClient.Settings()
        XCTAssertEqual(s.launchAccountFiveHourPercent, 90)
        XCTAssertEqual(s.launchAccountSevenDayPercent, 97)
        XCTAssertFalse(s.accountHandoffEnabled)
        XCTAssertTrue(s.accountEarlyMoveEnabled)
        XCTAssertFalse(DaemonClient.Settings(
            ["account_early_move_enabled": false],
            base: DaemonClient.Settings()).accountEarlyMoveEnabled)
        let custom = DaemonClient.Settings([
            "launch_account_five_hour_percent": 85,
            "launch_account_seven_day_percent": 99,
            "account_handoff_enabled": true,
        ], base: DaemonClient.Settings())
        XCTAssertEqual(custom.launchAccountFiveHourPercent, 85)
        XCTAssertEqual(custom.launchAccountSevenDayPercent, 99)
        XCTAssertTrue(custom.accountHandoffEnabled)
    }

    func testTheAutomaticLabelFollowsTheLimits() {
        let custom = DaemonClient.Settings([
            "launch_accounts_enabled": true,
            "launch_account_five_hour_percent": 80,
            "launch_account_seven_day_percent": 93,
        ], base: DaemonClient.Settings())
        let choices = submenuRows(rows(settings: custom),
                                  id: "submenu:new-sessions-use") ?? []
        XCTAssertEqual(choices.first?.title,
                       "Automatic: Main, then an account with room (5h 80% · 7d 93%)")
    }

    func testTheLimitPicksSendTheirOwnWindowAndMarkTheCurrentOnes() {
        let five = submenuRows(rows(settings: accountSettings()),
                               id: "submenu:account-five-hour") ?? []
        XCTAssertEqual(five.count, 4)
        var selected: [String] = []
        for row in five {
            guard case .pick(let action, let value, let isSelected) = row.kind,
                  case .map(let record) = value else { return XCTFail("not a pick") }
            XCTAssertEqual(action, "set_account_thresholds")
            XCTAssertNil(record["seven_day"])
            if isSelected { selected.append(record["five_hour"] ?? "") }
        }
        XCTAssertEqual(selected, ["90"])
        let seven = submenuRows(rows(settings: accountSettings()),
                                id: "submenu:account-seven-day") ?? []
        XCTAssertEqual(seven.count, 5)
    }

    func testTheHandoffSwitchAndTheHandOffNowRowAreInTheAccountsGroup() {
        XCTAssertTrue(SettingsMenuModel.toggleActions.contains("set_account_handoff_enabled"))
        let group = submenuRows(rows(settings: accountSettings()), id: "submenu:accounts") ?? []
        let toggle = group.first { $0.id == "toggle:set_account_handoff_enabled" }
        XCTAssertEqual(toggle?.title,
                       "Hand off running sessions when their account reaches its limit")
        XCTAssertEqual(toggle.flatMap(toggleIsOn), false)
        XCTAssertTrue(SettingsMenuModel.toggleActions.contains("set_account_early_move_enabled"))
        let ids = group.map(\.id)
        let at = ids.firstIndex(of: "toggle:set_account_handoff_enabled") ?? -2
        XCTAssertEqual(ids.firstIndex(of: "toggle:set_account_early_move_enabled"), at + 1)
        let early = group.first { $0.id == "toggle:set_account_early_move_enabled" }
        XCTAssertEqual(early?.title,
                       "Move the Chief Agent and Lead Agents before their account's limit")
        XCTAssertEqual(early.flatMap(toggleIsOn), true)
        XCTAssertEqual(early?.disabled, false)
        let now = group.first { $0.id == "custom:accountHandoffNow" }
        XCTAssertEqual(now?.title, "Hand off running sessions now")
        XCTAssertEqual(now?.disabled, true)
        XCTAssertEqual(now?.danger, true)
    }

    func testTheNewRowsDimWithTheMasterSwitch() {
        let page = SettingsHomes.pages(rows(settings: accountSettings()))
            .first { $0.id == .accounts }!
        let master = "toggle:set_launch_accounts_enabled"
        let governed = page.groups.reduce(into: Set<String>()) {
            $0.formUnion(SettingsPageView.dependentLines(
                SettingsPageView.groupLines($1), master: master))
        }
        XCTAssertTrue(governed.contains("submenu:account-limits")
                      || governed.contains("heading:submenu:account-limits"))
        for id in ["toggle:set_account_handoff_enabled", "custom:accountHandoffNow"] {
            XCTAssertTrue(governed.contains(id), id)
        }
        XCTAssertTrue(governed.contains("toggle:set_account_early_move_enabled"))
        XCTAssertFalse(governed.contains(master))
    }

    func testAStaleAccountOffersRepairAndACurrentOneDoesNot() {
        let stale = submenuRows(rows(settings: accountSettings(status: "stale")),
                                id: "submenu:account:a1b2c3d4") ?? []
        XCTAssertTrue(stale.contains { $0.kind == .custom(.repairAccount(id: "a1b2c3d4")) })
        let current = submenuRows(rows(settings: accountSettings()),
                                  id: "submenu:account:a1b2c3d4") ?? []
        XCTAssertFalse(current.contains { $0.kind == .custom(.repairAccount(id: "a1b2c3d4")) })
        XCTAssertTrue(current.contains { $0.kind == .custom(.accountLogin(id: "a1b2c3d4")) })
        XCTAssertTrue(current.contains { $0.title == "Ready · 5h 42% used" })
    }

    func testRemoveIsOnePlainRedRow() {
        let idle = submenuRows(rows(settings: accountSettings()),
                               id: "submenu:account:a1b2c3d4") ?? []
        let plain = idle.first { $0.id == "custom:removeAccount:a1b2c3d4" }
        XCTAssertEqual(plain?.title, "Remove")
        XCTAssertEqual(plain?.danger, true)
    }

    func testMainLeadsTheListWithItsReadingAndAddClosesTheGroup() {
        let group = submenuRows(rows(settings: accountSettings()), id: "submenu:accounts") ?? []
        XCTAssertEqual(group.last?.kind, .custom(.addAccount))
        let list = submenuRows(rows(settings: accountSettings()), id: "submenu:account-list") ?? []
        XCTAssertEqual(list.first?.title, "Main · ~/.claude · 5h 91% used")
    }

    func testANoteIsNotDrawnAsARefusal() {
        let s = DaemonClient.Settings(["account_note": "it keeps a status line of its own"],
                                      base: accountSettings())
        let group = submenuRows(rows(settings: s), id: "submenu:accounts") ?? []
        XCTAssertTrue(group.contains { $0.title == "Set up. Note: it keeps a status line of its own" })
        XCTAssertFalse(group.contains { $0.title.hasPrefix("Not done") })
        XCTAssertEqual(DaemonClient.Settings().accountNote, "")
    }

    func testAnAccountNobodySignedInToSaysItIsWaiting() {
        let raw: [String: Any] = ["launch_accounts": [[
            "id": "a1b2c3d4", "label": "Work", "config_dir": "/x",
            "status": "current", "seen": false, "ready": false]]]
        let s = DaemonClient.Settings(raw, base: DaemonClient.Settings())
        let block = submenuRows(rows(settings: s), id: "submenu:account:a1b2c3d4") ?? []
        XCTAssertTrue(block.contains {
            $0.title.hasPrefix("Waiting for you to sign in")
        })
    }

    func testAnAddInFlightAndARefusalAreSaid() {
        var s = accountSettings()
        s = DaemonClient.Settings(["account_busy": ["new"], "account_error": "no room"], base: s)
        let group = submenuRows(rows(settings: s), id: "submenu:accounts") ?? []
        let add = group.first { $0.id == SettingsMenuModel.addAccountRowId }
        XCTAssertEqual(add?.disabled, true)
        XCTAssertEqual(add?.title, "Adding an account…")
        XCTAssertTrue(group.contains { $0.title == "Not done: no room" })
    }
}

/// Where Start opens its terminal: two picks that send one string, ticked
/// from the launcher the menu bar named; an old "editor" or none reads own.
final class BoardLauncherRowsTests: XCTestCase {
    func testTheValuesAreTheDaemonsTwoLaunchers() {
        XCTAssertEqual(SettingsMenuModel.launcherOptions.map(\.value),
                       ["own", "terminal"])
    }

    func testAnOlderMenuBarFallsBackToOwn() {
        var s = DaemonClient.Settings()
        XCTAssertEqual(s.effectiveBoardLauncher, "own")
        s.boardLauncher = "editor"
        XCTAssertEqual(s.effectiveBoardLauncher, "own")
        s.boardLauncher = "terminal"
        XCTAssertEqual(s.effectiveBoardLauncher, "terminal")
        s.boardLauncher = "nonsense"
        XCTAssertEqual(s.effectiveBoardLauncher, "own")
    }

    // MARK: - Maintenance (docs/maintenance-runs.md)

    func testMaintenanceGroupHoldsTheSwitchesTheLinesAndTheHour() {
        var settings = DaemonClient.Settings()
        XCTAssertFalse(settings.maintenanceEnabled, "off until the person turns it on")
        settings.maintenanceHour = 2
        let section = MaintenanceSection(
            available: true, enabled: false, hour: 2, windowHours: 4,
            chores: [MaintenanceChore(id: "docs", title: "Docs check", enabled: true,
                                      line: "Has not run yet. Ready")])
        let group = SettingsMenuModel.rows(
            settings: settings, context: DaemonClient.PanelContext(),
            enrollment: Enrollment(), recordingShortcut: false, maintenance: section)
            .first { $0.id == "submenu:maintenance" }!
        guard case .submenu(_, let children) = group.kind else {
            return XCTFail("Maintenance is a group")
        }
        let toggles: [String] = children.compactMap {
            if case .toggle(let action, _) = $0.kind { return action }
            return nil
        }
        XCTAssertEqual(toggles, ["set_maintenance", "set_maintenance_docs",
                                 "set_maintenance_sweep", "set_maintenance_crew",
                                 "set_maintenance_full_tests"])
        for action in toggles {
            XCTAssertTrue(SettingsMenuModel.toggleActions.contains(action), action)
        }
        // The daemon's line is drawn verbatim; a chore it does not list says so.
        XCTAssertEqual(children.first { $0.id == "info:maintenance-docs" }?.title,
                       "Has not run yet. Ready")
        XCTAssertEqual(children.first { $0.id == "info:maintenance-sweep" }?.title,
                       "No report from this Mac yet")
        XCTAssertEqual(children.first { $0.id == "info:maintenance-crew" }?.title,
                       "No report from this Mac yet")
        XCTAssertFalse(settings.maintenanceCrew, "Crew check is off by default")
        guard let hour = children.first(where: { $0.id == "submenu:maintenance-hour" }),
              case .submenu(_, let picks) = hour.kind else {
            return XCTFail("the start hour is a pick")
        }
        XCTAssertEqual(picks.count, 7)
        let selected = picks.filter {
            if case .pick(_, _, let on) = $0.kind { return on }
            return false
        }
        XCTAssertEqual(selected.map(\.title), ["02:00"])
    }
}

extension SettingsMenuModelTests {
    // MARK: - Readiness rows

    private func readinessEnrollment() throws -> Enrollment {
        let json = """
        {"available": true,
         "enrolled": [{"root": "/a/one", "label": "one"}, {"root": "/a/two", "label": "two"}],
         "readiness": {"available": true, "roots": [
           {"root": "/a/one", "score": 5, "total": 7, "warn": true,
            "line": "READY 5 of 7 · missing: merge check, knowledge notes",
            "items": [
              {"key": "git", "label": "Clean starting point", "state": "pass", "detail": "Nothing unsaved"},
              {"key": "remote", "label": "A remote", "state": "pass"},
              {"key": "setup", "label": "Worktree setup script", "state": "pass"},
              {"key": "tests", "label": "Test command", "state": "pass"},
              {"key": "merge_check", "label": "Merge check", "state": "missing", "fix": "Add the merge check"},
              {"key": "knowledge", "label": "Knowledge notes", "state": "missing", "fix": "Save a note"},
              {"key": "pack", "label": "Agent pack", "state": "pass"}]}]}}
        """
        return try JSONDecoder().decode(Enrollment.self, from: Data(json.utf8))
    }

    func testTheReadinessSubmenuHoldsOneRowPerItem() throws {
        let enrollment = try readinessEnrollment()
        let rows = SettingsMenuModel.projectRows(
            enrollment, pack: DaemonClient.AgentPack())
        let flat = SettingsMenuModel.flattened(rows)
        let menu = try XCTUnwrap(flat.first { $0.id == "submenu:readiness:/a/one" })
        XCTAssertEqual(menu.title, "Readiness · 5 of 7")
        let itemRows = flat.filter {
            $0.id.hasPrefix("info:readiness:/a/one:") && !$0.id.hasSuffix(":fix")
        }
        XCTAssertEqual(itemRows.count, 7)
        let fixes = flat.filter { $0.id.hasSuffix(":fix") }
        XCTAssertEqual(fixes.count, 2)
    }

    func testAnUnmeasuredRootSaysSo() throws {
        let enrollment = try readinessEnrollment()
        let rows = SettingsMenuModel.projectRows(
            enrollment, pack: DaemonClient.AgentPack())
        let flat = SettingsMenuModel.flattened(rows)
        let menu = try XCTUnwrap(flat.first { $0.id == "submenu:readiness:/a/two" })
        XCTAssertEqual(menu.title, "Readiness · not measured yet")
    }
}
