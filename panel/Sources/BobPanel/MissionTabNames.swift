import Foundation

/// Renaming the Comm tab's Mission Control terminals on the Mac: right click
/// a tab, Rename. The name is kept by Dark Army (`mission_tab_rename`,
/// loopback only) and rides `mission.tabs[].name` / `mission.main_name`, so
/// the phone draws it too through the byte-pinned `MissionTabRules.label`.
/// This file is Mac-only: the verbs and what a typed name becomes.
enum MissionTabNames {
    /// The longest name kept — the daemon's `mission.TAB_NAME_MAX`.
    static let maxLength = 24
    static let renameVerb = "Rename…"
    static let resetVerb = "Reset name"

    /// What a typed name becomes: one line, trimmed, at most `maxLength`
    /// characters. Empty means "back to the default".
    static func cleaned(_ typed: String) -> String {
        let one = typed.components(separatedBy: .newlines).joined(separator: " ")
        let trimmed = one.trimmingCharacters(in: .whitespacesAndNewlines)
        return String(trimmed.prefix(maxLength))
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// The name to send for `typed`: `""` (the default) when it is empty or
    /// the numbered label itself.
    static func toSend(_ typed: String, id: String, tabs: [MissionTab]) -> String {
        let name = cleaned(typed)
        return name == MissionTabRules.defaultLabel(id, tabs: tabs) ? "" : name
    }

    /// Whether the tab wears a person's name now.
    static func isNamed(_ id: String, mission: MissionSection) -> Bool {
        if id.isEmpty { return !mission.mainName.isEmpty }
        return !(mission.tabs.first { $0.id == id }?.name ?? "").isEmpty
    }
}
