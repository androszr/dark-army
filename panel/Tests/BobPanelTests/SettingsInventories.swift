import Foundation
@testable import BobPanel

/// The inventories `SettingsSectionsTests` walks, plus one with every
/// optional row at once. `SettingsRowsFixture` was written from them on the
/// last build before the nine sections.
enum SettingsInventories {
    static func rows(
        settings: DaemonClient.Settings = DaemonClient.Settings(),
        context: DaemonClient.PanelContext = DaemonClient.PanelContext(),
        enrollment: Enrollment = Enrollment(),
        devices: Devices = Devices(),
        security: SecuritySection = SecuritySection()
    ) -> [SettingsRow] {
        SettingsMenuModel.rows(
            settings: settings, context: context, enrollment: enrollment,
            devices: devices, recordingShortcut: false,
            security: security)
    }

    static func modelSettings() -> DaemonClient.Settings {
        DaemonClient.Settings(SettingsMenuModelTests.modelsRaw, base: DaemonClient.Settings())
    }

    static func enrolledOne() -> Enrollment {
        var enrollment = Enrollment()
        enrollment.available = true
        enrollment.enrolled = [EnrolledProject(root: "/Users/me/proj", label: "proj")]
        return enrollment
    }

    static func pairedEverything() -> Devices {
        var devices = Devices()
        devices.available = true
        devices.lanEnabled = true
        devices.remoteStated = true
        devices.relayWSStated = true
        var phone = PairedDevice(id: "abc", name: "Kitchen")
        phone.relay = true
        phone.leaseDays = 7
        phone.leaseExpiresAt = Date().timeIntervalSince1970 + 3600
        phone.lockScreenActions = true
        devices.devices = [phone]
        let json = #"{"device_id": "abc", "action": "board_start", "at": 1000, "ok": true}"#
        devices.remoteActivity = [try! JSONDecoder().decode(RemoteAction.self,
                                                            from: Data(json.utf8))]
        return devices
    }

    /// Every optional row at once.
    static func everything() -> [SettingsRow] {
        var raw = SettingsMenuModelTests.modelsRaw
        raw["launch_accounts_enabled"] = true
        raw["account_handoff_enabled"] = true
        raw["launch_accounts"] = [
            ["id": "work", "label": "Work", "config_dir": "~/.claude-work",
             "status": "stale", "helper_line": "Helpers on Main"],
        ]
        raw["launch_account_main"] = ["helper_line": "Helpers on Main"]
        raw["account_error"] = "no room"
        raw["account_note"] = "sign in once"
        raw["model_router_enabled"] = true
        raw["model_router_key_set"] = true
        raw["helpers_local_model"] = "qwen"
        raw["mission_local_model"] = "qwen"
        raw["local_split_model"] = "qwen"
        raw["remote_access"] = true
        raw["relay_ws"] = true
        raw["magpie_installed"] = true
        raw["lan_access"] = true
        raw["hooks_installed"] = true
        raw["version"] = "1.0.0"
        raw["talk_enabled"] = true
        raw["agent_pack"] = [
            "available": true,
            "projects": [["root": "/Users/me/proj", "profile": "mac",
                          "last_result": "ok"]],
        ]
        raw["agent_issues_by_root"] = ["/Users/me/proj": true]
        raw["settings_restore"] = [
            "available": true, "readable": true, "same": false,
            "prev_keys": 41, "current_keys": 3, "stamp": "s1",
            "consent_back": ["analytics"], "note": "kept",
        ]
        let settings = DaemonClient.Settings(raw, base: DaemonClient.Settings())

        var context = DaemonClient.PanelContext()
        context.canRebuild = true
        context.build = "built 5 Sep 14:02"
        context.deskToken = "desk"

        var enrollment = enrolledOne()
        enrollment.checklist = EnrollmentChecklist(
            available: true,
            roots: [ChecklistRootFacts(root: "/Users/me/proj", ownCheckout: true)])
        var readiness = ProjectReadiness()
        readiness.root = "/Users/me/proj"
        readiness.total = 2
        readiness.score = 1
        readiness.items = [
            ReadinessItem(key: "git", label: "Clean", state: "pass"),
            ReadinessItem(key: "tests", label: "Tests", state: "missing", fix: "Add one"),
        ]
        enrollment.readiness = ReadinessTable(available: true, roots: [readiness])

        var devices = pairedEverything()
        devices.homeSealed = true
        devices.relayHealth.stated = true
        devices.relayWSHealth.stated = true
        devices.relayWSHealth.state = "no-address"
        var bot = PairedDevice(id: "bot", name: "Bot")
        bot.relay = true
        bot.botAccess = BotAccess(read: BotGrant(mode: "1h", until: Date().timeIntervalSince1970 + 60),
                                  write: BotGrant(mode: "off"))
        devices.devices.append(bot)

        var report = ScratchSpaceReport()
        report.available = true
        report.freeableBytes = 4_200_000_000
        report.freeableCount = 3

        var offer = MissionLocalOffer()
        offer.suggested = "qwen"
        var router = ModelRouterSection()
        router.headline = "Model router on"
        router.howTo = "Set it up"
        var split = LocalSplitSection()
        split.headline = "Local model on"

        return SettingsMenuModel.rows(
            settings: settings, context: context, enrollment: enrollment,
            devices: devices, recordingShortcut: false,
            security: SecuritySection(available: true, alerts: [AccessAlert(id: "a")]),
            maintenance: MaintenanceSection(available: true),
            scratchSpace: report, scratchFreeNote: "Freed",
            talkConsent: .denied, talkClash: true, talkRegistrationRefusal: "held",
            githubNotes: ["/Users/me/proj": "made"],
            localModels: ["qwen"], routerModels: ["router:x"],
            missionLocal: offer, modelRouter: router, localSplit: split)
    }

    static func all() -> [(name: String, rows: [SettingsRow])] {
        var built = DaemonClient.PanelContext()
        built.build = "built 5 Sep 14:02"
        var rebuildable = DaemonClient.PanelContext()
        rebuildable.canRebuild = true
        rebuildable.build = "built 5 Sep 14:02"
        var remoteOn = DaemonClient.Settings()
        remoteOn.remoteAccess = true
        remoteOn.relayWS = true
        return [
            ("bare", rows()),
            ("built", rows(context: built)),
            ("rebuildable", rows(context: rebuildable)),
            ("away", rows(settings: remoteOn, enrollment: enrolledOne(),
                          devices: pairedEverything())),
            ("models", rows(settings: modelSettings(), enrollment: enrolledOne())),
            ("everything", everything()),
        ]
    }
}
