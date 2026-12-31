import Foundation

/// Where every Settings row lives: the nine sections, their headings and the
/// ids under each, in drawing order. **Names places, never rows**:
/// `SettingsMenuModel.rows` stays the one inventory.
///
/// A pattern is an exact id, or a prefix when it ends in ":". A row's home is
/// its own match (the longest), else its nearest parent's; a row inside an
/// enrolled project belongs to the project whatever its own id says. There is
/// **no fallback**: an id nothing matches has no home, and
/// `SettingsHomesTests` fails on it.
struct SettingsHome: Equatable {
    var section: SettingsSectionID
    /// "" where the section's page needs no heading of its own.
    var heading: String
    var patterns: [String]
    /// Draw the heading's rows in the patterns' order rather than the
    /// inventory's (`false` wherever rows come in blocks, one a device or an
    /// account).
    var ordered = false
}

enum SettingsHomes {
    static let table: [SettingsHome] = [
        SettingsHome(section: .general, heading: "Look", patterns: [
            "submenu:panel-size", "pick:set_panel_scale:", "toggle:set_classic_look",
            "custom:new-look",
        ], ordered: true),
        SettingsHome(section: .general, heading: "Notifications", patterns: [
            "submenu:notifications", "toggle:set_notification_sound",
            "toggle:set_notification_banners", "info:notification-buttons",
            "send:open_notification_settings", "toggle:pause_notifications",
        ], ordered: true),
        SettingsHome(section: .general, heading: "Chats and terminals", patterns: [
            "submenu:terminal", "toggle:set_cyber_cursor", "toggle:set_comm_chat",
        ], ordered: true),
        SettingsHome(section: .general, heading: "Voice", patterns: [
            "submenu:talk", "submenu:dictation", "toggle:set_talk_enabled",
            "toggle:set_talk_to_chief", "custom:recordTalkShortcut",
            "custom:openPrivacySettings", "info:talk-clash",
            "info:talk-registration", "info:talk-consent", "custom:recordShortcut",
            "info:macwhisper", "send:open_accessibility_settings",
        ], ordered: true),
        SettingsHome(section: .general, heading: "Privacy", patterns: [
            "submenu:analytics", "toggle:set_analytics_enabled",
            "toggle:set_analytics_review_enabled",
        ], ordered: true),

        SettingsHome(section: .board, heading: "Starting", patterns: [
            "submenu:pipeline", "toggle:set_board_dispatch", "submenu:agents-per-project",
            "pick:set_board_parallel:", "toggle:set_board_autostart",
            "submenu:board-launcher", "pick:set_board_launcher:", "submenu:load-ceiling",
            "pick:set_board_load_ceiling:", "submenu:default-assistant",
            "pick:set_default_tool:",
        ], ordered: true),
        SettingsHome(section: .board, heading: "While agents work", patterns: [
            "toggle:set_channel", "toggle:set_auto_compact", "toggle:set_limit_resume",
            "toggle:set_repo_facts_enabled", "toggle:set_stuck_turn_enabled",
            "toggle:set_stuck_nudge_enabled", "toggle:set_tool_suggestions_enabled",
            "submenu:suite-parallel", "pick:set_suite_parallel:",
        ], ordered: true),
        SettingsHome(section: .board, heading: "Finishing", patterns: [
            "toggle:set_board_close_terminal", "toggle:set_fast_track",
            "toggle:set_factory_fixes", "toggle:set_deploy_repairs",
            "submenu:deploy-ci-reruns", "pick:set_deploy_ci_reruns:",
        ], ordered: true),
        SettingsHome(section: .board, heading: "How the board looks", patterns: [
            "toggle:set_board_compact", "toggle:set_board_show_epics",
            "submenu:board-sort", "pick:set_board_sort:",
            "toggle:set_board_sort_turned",
        ], ordered: true),
        SettingsHome(section: .board, heading: "Epics", patterns: [
            "toggle:set_board_epics", "send:regroup_epics", "info:epic-regroup",
        ], ordered: true),
        // `BoardSourceChooser` draws here: a view, not a row, so no id.

        SettingsHome(section: .accounts, heading: "Which account", patterns: [
            "submenu:accounts", "toggle:set_launch_accounts_enabled",
            "submenu:new-sessions-use", "pick:set_launch_account_choice:",
            "submenu:helpers-use", "pick:set_helper_account_choice:",
            "submenu:account-limits", "submenu:account-five-hour",
            "submenu:account-seven-day", "pick:set_account_thresholds:",
            "toggle:set_account_handoff_enabled",
            "toggle:set_account_early_move_enabled", "custom:accountHandoffNow",
        ]),
        SettingsHome(section: .accounts, heading: "Your accounts", patterns: [
            "submenu:account-list", "submenu:account:", "info:account:",
            "info:account-folder:", "info:account-state:", "info:account-helpers:",
            "info:account-error", "info:account-note", "custom:accountLogin:",
            "custom:repairAccount:", "custom:removeAccount:", "custom:addAccount",
        ]),

        SettingsHome(section: .models, heading: "", patterns: [
            "submenu:agent-models", "submenu:agent-models:", "info:agent-model:",
            "info:agent-effort:", "pick:set_agent_model:", "pick:set_agent_effort:",
        ]),
        SettingsHome(section: .models, heading: "Local models", patterns: [
            "submenu:helpers-local-model", "pick:set_helpers_local_model:",
            "submenu:mission-local-model", "pick:set_mission_local_model:",
            "submenu:local-split", "submenu:local-split-mode", "pick:set_local_split_mode:",
            "submenu:local-split-model", "pick:set_local_split_model:",
            "info:local-split-status",
        ]),
        SettingsHome(section: .models, heading: "Model router", patterns: [
            "submenu:model-router", "toggle:set_model_router", "info:model-router-status",
            "info:model-router-how-to", "custom:model-router-models",
            "custom:model-router-key", "send:set_model_router_key",
        ]),

        SettingsHome(section: .projects, heading: "", patterns: [
            "submenu:projects", "submenu:project:", "info:enrollment", "custom:enrolFolder",
        ]),

        SettingsHome(section: .devices, heading: paired, patterns: [
            "submenu:devices", "custom:pairDevice", "submenu:device:", "info:device-id:",
            "info:device-home:", "info:device-lease:", "info:device-away:",
            "info:device-socket:", "info:device-grant:", "info:device-lock-screen:",
            "info:device-bot-read:", "info:device-bot-write:", "info:devices",
            "custom:away-days:", "custom:away-off:", "custom:bot-access:",
            "custom:bot-restart:", "custom:lock-screen:", "custom:unpair:",
        ]),
        SettingsHome(section: .devices, heading: "On this Wi-Fi", patterns: [
            "toggle:set_lan_access", "info:lan-exposure", "toggle:set_magpie_enabled",
            "info:magpie", "submenu:battery-buzz", "pick:set_battery_buzz_percent:",
        ]),
        SettingsHome(section: .devices, heading: awayFromHome, patterns: [
            "toggle:set_remote_access", "info:away-needs-lan", "custom:relayAddress",
            "toggle:set_relay_ws", "custom:relaySocketAddress", "submenu:remote-activity",
            "info:remote-activity:",
        ]),

        SettingsHome(section: .security, heading: "Refused tries", patterns: [
            "submenu:security", "info:security", "custom:accessLog",
        ]),

        SettingsHome(section: .thisMac, heading: "Dark Army on this Mac", patterns: [
            "info:build", "send:rebuild", "toggle:set_chief_rebuilds", "send:restart",
        ], ordered: true),
        SettingsHome(section: .thisMac, heading: "Night maintenance", patterns: [
            "submenu:maintenance", "toggle:set_maintenance", "submenu:maintenance-hour",
            "pick:set_maintenance_hour:", "toggle:set_maintenance_docs",
            "info:maintenance-docs", "toggle:set_maintenance_sweep",
            "info:maintenance-sweep", "toggle:set_maintenance_crew",
            "info:maintenance-crew", "toggle:set_maintenance_full_tests",
            "info:maintenance-full_tests", "info:maintenance-hardrules",
            "custom:hardRules:maintenance:",
        ], ordered: true),
        SettingsHome(section: .thisMac, heading: "Stop", patterns: [
            "send:quit_app", SettingsMenuModel.killRowId,
        ], ordered: true),

        SettingsHome(section: .advanced, heading: "Repairs", patterns: [
            "submenu:advanced", "send:install_hooks", "send:resync_agent_packs",
            "info:launch", "send:open_log", SettingsMenuModel.restoreRowId,
            SettingsMenuModel.restoreReasonRowId, SettingsMenuModel.restoreNoteRowId,
        ]),
        SettingsHome(section: .advanced, heading: temporaryFolders, patterns: [
            "submenu:temporary-folders", "info:scratch-total", "info:scratch-kept",
            "info:scratch-freeable", "info:scratch-measured", "info:scratch-freed",
            "custom:measureScratch", "custom:freeScratch",
        ]),
        SettingsHome(section: .advanced, heading: developerTools, patterns: [
            "submenu:design-system", SettingsMenuModel.deskTokenRowId, "custom:design-system",
        ], ordered: true),
    ]

    static let paired = "Paired"
    static let awayFromHome = "Away from home"
    static let temporaryFolders = "Temporary folders"
    static let developerTools = "Developer tools"
    static let designSystemRowId = "custom:design-system"
    /// The Developer tools fold's key in `SettingsWindowState.openBlocks`.
    static let developerFold = "fold:developer"
    /// The Model router's set-up words, folded away under its rows.
    static let routerFold = "fold:router"
    static let routerHowToRowId = "info:model-router-how-to"

    /// Headings that are no longer drawn as rows. Their words still find the
    /// rows under them.
    static let undrawn: Set<String> = [
        "submenu:notifications", "submenu:terminal", "submenu:dictation", "submenu:talk",
        "submenu:analytics", "submenu:pipeline", "submenu:accounts", "submenu:maintenance",
        "submenu:model-router", "submenu:local-split", "submenu:projects",
        "submenu:devices", "submenu:security", "submenu:advanced",
        "submenu:temporary-folders", "submenu:design-system", "submenu:agent-models",
    ]

    /// Old names of a row, never drawn, so a search still finds it.
    static let searchWords: [String: [String]] = [
        "toggle:set_relay_ws": ["Socket link"],
        "custom:relaySocketAddress": ["Socket address"],
    ]

    private static let projectPrefix = "submenu:project:"

    static func matches(_ pattern: String, _ id: String) -> Bool {
        pattern.hasSuffix(":") ? id.hasPrefix(pattern) : id == pattern
    }

    /// Pattern to its home's place in `table`. The whole inventory is placed
    /// on every snapshot (`SettingsInventoryPublisher`), window open or not,
    /// so a row is looked up, never compared with every pattern.
    private static let homeByPattern: [String: Int] = Dictionary(
        table.enumerated().flatMap { index, home in home.patterns.map { ($0, index) } },
        uniquingKeysWith: { first, _ in first })

    /// The row's own match, the longest pattern: its id, then each prefix of
    /// it that ends in ":", longest first.
    private static func own(_ id: String) -> Int? {
        if let exact = homeByPattern[id] { return exact }
        var rest = Substring(id)
        while let cut = rest.lastIndex(of: ":") {
            if let found = homeByPattern[String(rest[...cut])] { return found }
            rest = rest[..<cut]
        }
        return nil
    }

    /// `parents` are the ids of the rows it is nested in, outermost first.
    static func home(rowId: String, parents: [String] = []) -> SettingsHome? {
        homeIndex(rowId: rowId, parents: parents).map { table[$0] }
    }

    private static func homeIndex(rowId: String, parents: [String]) -> Int? {
        if let project = parents.first(where: { $0.hasPrefix(projectPrefix) }) {
            return own(project)
        }
        if let found = own(rowId) { return found }
        for parent in parents.reversed() {
            if let found = own(parent) { return found }
        }
        return nil
    }

    /// The section a section word names, the old words included.
    static func landing(_ word: String) -> SettingsSectionID? {
        switch word {
        case "sessions": return .board
        default: return SettingsSectionID(rawValue: word)
        }
    }

    /// The pilots' lessons left Settings for the Autopilot page: an old
    /// section word or row id of theirs opens that page.
    static func isPilotLessons(_ word: String) -> Bool {
        ["pilotLessons", "submenu:pilot-lessons", "info:pilot-lessons"].contains(word)
    }

    private struct Placed {
        var entry: SettingsEntry
        var rank: Int
        var order: Int
    }

    /// Nine pages in `SettingsSectionID.allCases` order, each section's rows
    /// under its headings. A heading with no row is left out.
    static func pages(_ rows: [SettingsRow]) -> [SettingsPage] {
        var buckets: [[Placed]] = table.map { _ in [] }
        var order = 0
        func walk(_ rows: [SettingsRow], parents: [SettingsRow], block: String,
                  fold: String?) {
            for row in rows {
                if case .divider = row.kind { continue }
                let ids = parents.map(\.id)
                if let index = homeIndex(rowId: row.id, parents: ids) {
                    let home = table[index]
                    var entry = SettingsEntry(row: row, block: block, foldedUnder: fold)
                    entry.words = parents.filter { undrawn.contains($0.id) }
                        .flatMap { [$0.title, $0.tooltip] }
                        .filter { !$0.isEmpty } + (searchWords[row.id] ?? [])
                    order += 1
                    let rank = home.ordered
                        ? home.patterns.firstIndex { matches($0, row.id) } ?? Int.max : 0
                    buckets[index].append(Placed(entry: entry, rank: rank, order: order))
                }
                if case .submenu(let title, let nested) = row.kind {
                    let hidden = undrawn.contains(row.id)
                    let inner = hidden ? block
                        : (block.isEmpty ? title : "\(block) ▸ \(title)")
                    walk(nested, parents: parents + [row], block: inner,
                         fold: fold ?? (SettingsSearch.foldable(row) ? row.id : nil))
                }
            }
        }
        walk(rows, parents: [], block: "", fold: nil)

        return SettingsSectionID.allCases.map { section in
            var groups: [SettingsGroup] = []
            for (index, home) in table.enumerated() where home.section == section {
                var placed = buckets[index]
                if home.ordered {
                    placed.sort { ($0.rank, $0.order) < ($1.rank, $1.order) }
                }
                guard !placed.isEmpty else { continue }
                let tooltip = home.heading.isEmpty
                    ? placed.first { $0.entry.id == SettingsMenuModel.agentModelsRowId }?
                        .entry.row.tooltip ?? ""
                    : ""
                groups.append(SettingsGroup(
                    id: "home:\(section.rawValue):\(home.heading)", title: home.heading,
                    entries: placed.map(\.entry), tooltip: tooltip))
            }
            return SettingsPage(id: section, groups: groups)
        }
    }
}
