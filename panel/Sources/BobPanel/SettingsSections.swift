import Foundation

/// The settings window's nine sidebar sections, in the order the sidebar
/// lists them and ⌘1…⌘9 reach them.
enum SettingsSectionID: String, CaseIterable, Identifiable {
    case general, board, accounts, models, projects, devices, security, thisMac, advanced

    var id: String { rawValue }

    var title: String {
        switch self {
        case .general: return "General"
        case .board: return "Board"
        case .accounts: return "Accounts"
        case .models: return "Models"
        case .projects: return "Projects"
        case .devices: return "Devices"
        case .security: return "Security"
        case .thisMac: return "This Mac"
        case .advanced: return "Advanced"
        }
    }

    /// The page's one line under its title.
    var subtitle: String {
        switch self {
        case .general:
            return "The look, notifications, chats, voice and privacy."
        case .board:
            return "Starting, working, finishing and the look of the board."
        case .accounts:
            return "Which Claude account the sessions Dark Army opens sign in as."
        case .models:
            return "Which model runs what. A project can choose its own under Projects."
        case .projects:
            return "The folders Dark Army watches, and what each one has."
        case .devices:
            return "Your paired phones and how they reach this Mac."
        case .security:
            return "Refused tries to reach Dark Army from a phone's way in."
        case .thisMac:
            return "Dark Army itself on this Mac: rebuilding, night chores and stopping."
        case .advanced:
            return "Repairs, temporary folders and tools. You should rarely need these."
        }
    }

    var symbol: String {
        switch self {
        case .general: return "gearshape"
        case .board: return "square.grid.3x2"
        case .accounts: return "person.crop.circle"
        case .models: return "cpu"
        case .projects: return "folder"
        case .devices: return "iphone"
        case .security: return "lock.shield"
        case .thisMac: return "laptopcomputer"
        case .advanced: return "wrench.and.screwdriver"
        }
    }

    /// 1…9: the case's ordinal, the digit ⌘ reaches it by.
    var keyDigit: Int {
        (Self.allCases.firstIndex(of: self) ?? 0) + 1
    }
}

/// One section's page: its headings, in the homes table's order.
struct SettingsPage: Equatable, Identifiable {
    var id: SettingsSectionID
    var groups: [SettingsGroup]

    var title: String { id.title }
}

/// What the daemon is told about where a row stands, and what moves with a
/// master switch.
enum SettingsSections {
    /// **The words on the wire, and they are the old ones.** This is the
    /// table of the window before the nine sections, copied unchanged: the
    /// daemon guards rows by the section word the panel sends
    /// (`daemon_handoff_verbs.GUARDED_SETTING_SECTIONS`: `security`,
    /// `devices`, `advanced`) and drops a word it does not know, so sending a
    /// drawn section's name would take the guard off some rows and lose
    /// others. `SettingsHomes` says where a row is *drawn*; only this says
    /// what is *sent*.
    static let wireMembers: [(word: String, groups: [String])] = [
        ("general", ["submenu:notifications", "submenu:panel-size", "loose:Look", "submenu:terminal", "submenu:analytics", "submenu:dictation", "submenu:talk"]),
        ("sessions", ["loose:Sessions"]),
        ("board", ["loose:Board", "submenu:pipeline", "submenu:model-router", "submenu:local-split", "submenu:accounts", "submenu:maintenance"]),
        ("models", [SettingsMenuModel.agentModelsRowId]),
        ("projects", ["submenu:projects"]),
        ("devices", ["submenu:devices"]),
        ("security", ["submenu:security"]),
        ("pilotLessons", ["submenu:pilot-lessons"]),
        ("advanced", ["submenu:advanced", "submenu:temporary-folders", "submenu:design-system"]),
        ("footer", ["loose:Kill switch", "loose:This app"]),
    ]

    /// Master row id → the ids that only matter while it is on. Dependents are
    /// drawn indented and dimmed on the master's *drawn* state, and stay
    /// pressable — dimmed, never disabled: the two phone switches are
    /// independent by design.
    static let dependents: [String: [String]] = [
        "toggle:set_board_dispatch": [
            "submenu:agents-per-project", "toggle:set_board_autostart",
            "submenu:board-launcher", "submenu:load-ceiling", "submenu:default-assistant",
        ],
        "toggle:set_launch_accounts_enabled": [
            "submenu:new-sessions-use", "submenu:helpers-use", "submenu:account-limits",
            "submenu:account-five-hour", "submenu:account-seven-day",
            "toggle:set_account_handoff_enabled",
            "toggle:set_account_early_move_enabled", "custom:accountHandoffNow",
        ],
        "toggle:set_lan_access": [
            "toggle:set_remote_access", "custom:relayAddress", "toggle:set_relay_ws",
            "custom:relaySocketAddress", "info:away-needs-lan",
        ],
    ]

    /// The master a dependent id belongs to, or nil.
    static func master(of id: String) -> String? {
        dependents.first { $0.value.contains(id) }?.key
    }

    /// The count a sidebar row wears, or nil: the proposals whose rows are on
    /// that section, and on Security also the open alerts — the same
    /// `security.alerts.count` its page states in words.
    static func badge(for section: SettingsSectionID, security: SecuritySection,
                      proposals: [SettingsSectionID] = []) -> String? {
        var count = proposals.filter { $0 == section }.count
        if section == .security, security.available { count += security.alerts.count }
        return count > 0 ? String(count) : nil
    }
}
