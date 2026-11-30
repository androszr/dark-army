import Foundation

/// The Comm tab's terminal tabs: the words and the choice. `MissionTab`, the
/// decoded row, lives beside `MissionSection` in each client's models file.
/// Foundation only, and copied **byte-equal** into
/// `ios/BobPhone/MissionTabs.swift` (`test_terminal_tabs.py`).

/// The words and the choice for the Comm tab's terminal tabs. `""` is the
/// main Mission Control terminal.
enum MissionTabRules {
    static let mainLabel = "main"
    static let addLabel = "+"
    static let closeQuestion = "Close this Mission Control terminal?"
    static let closeVerb = "Close terminal"

    /// The name a person gave the tab on the Mac (right-click Rename) when
    /// there is one; else `main`, then `#2`, `#3`… in the order the Mac
    /// lists them. `mainName` is the section's `main_name`.
    static func label(_ id: String, tabs: [MissionTab], mainName: String = "") -> String {
        if id.isEmpty { return mainName.isEmpty ? mainLabel : mainName }
        guard let at = tabs.firstIndex(where: { $0.id == id }) else { return "#?" }
        let name = tabs[at].name
        return name.isEmpty ? "#\(at + 2)" : name
    }

    /// The numbered default alone, whatever the tab is named — what Rename
    /// falls back to and what an accessibility label can add.
    static func defaultLabel(_ id: String, tabs: [MissionTab]) -> String {
        if id.isEmpty { return mainLabel }
        guard let at = tabs.firstIndex(where: { $0.id == id }) else { return "#?" }
        return "#\(at + 2)"
    }

    /// The tab to show: the chosen one while the Mac still lists it, else
    /// main.
    static func selection(_ selected: String, tabs: [MissionTab]) -> String {
        selected.isEmpty || tabs.contains(where: { $0.id == selected }) ? selected : ""
    }

    /// Every session Mission Control runs in, main first — what the fleet
    /// lists leave out, as they always left out the main one.
    static func sessions(main: String, tabs: [MissionTab]) -> [String] {
        ([main] + tabs.map(\.sessionId)).filter { !$0.isEmpty }
    }
}
