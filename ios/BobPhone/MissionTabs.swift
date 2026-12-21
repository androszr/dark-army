import Foundation

/// The Comm tab's terminal tabs: the words and the choice. `MissionTab`, the
/// decoded row, lives beside `MissionSection` in each client's models file.
/// Foundation only, and copied **byte-equal** into
/// `ios/BobPhone/MissionTabs.swift` (`test_terminal_tabs.py`).

/// The words and the choice for the Comm tab's terminal tabs. `""` is the
/// main Lead Agents terminal.
enum MissionTabRules {
    static let mainLabel = "main"
    static let addLabel = "+"
    static let closeQuestion = "Close this Lead Agents terminal?"
    static let closeVerb = "Close terminal"

    /// The name a person gave the tab on the Mac (right-click Rename) when
    /// there is one; else what its session is on, in the few words of the
    /// session's own title (`topic`); else `main`, then `#2`, `#3`… in the
    /// order the Mac lists them. `mainName` is the section's `main_name`;
    /// `titles` maps a tab id (`""` for main) to its session row's name.
    static func label(_ id: String, tabs: [MissionTab], mainName: String = "",
                      titles: [String: String] = [:]) -> String {
        let topic = Self.topic(titles[id] ?? "")
        if id.isEmpty {
            if !mainName.isEmpty { return mainName }
            return topic.isEmpty ? mainLabel : topic
        }
        guard let at = tabs.firstIndex(where: { $0.id == id }) else { return "#?" }
        let name = tabs[at].name
        if !name.isEmpty { return name }
        return topic.isEmpty ? "#\(at + 2)" : topic
    }

    /// What a Lead Agents session is on, from its title: the `[Lead]:`
    /// prefix the title hook adds taken off, and `""` for the placeholder
    /// titles a session wears before its first request ("Lead Agents",
    /// "Lead Agents - Ready"). A title that starts `LA ` is the daemon's own
    /// name for the tab (`LA Alpha: what it is on`, or `LA Alpha` while idle,
    /// `mission.row_name`) and is shown unchanged.
    static func topic(_ title: String) -> String {
        var text = title.trimmingCharacters(in: .whitespaces)
        if text.hasPrefix("LA ") { return text }
        for prefix in ["[Lead]:", "[Lead]", "[MC]:", "[MC]"] where text.hasPrefix(prefix) {
            text = String(text.dropFirst(prefix.count)).trimmingCharacters(in: .whitespaces)
            break
        }
        let placeholders = ["Lead Agents", "Lead Agents - Ready",
                            "Lead Agents \u{2014} Ready"]
        return placeholders.contains(text) ? "" : text
    }

    /// `label`'s `titles`: each tab id (`""` for main) to the name on its
    /// session's row, looked up by `row` (the snapshot's own lookup).
    static func titles(mainSession: String, tabs: [MissionTab],
                       row: (String) -> String?) -> [String: String] {
        var out: [String: String] = [:]
        if !mainSession.isEmpty, let name = row(mainSession) { out[""] = name }
        for tab in tabs where !tab.sessionId.isEmpty {
            if let name = row(tab.sessionId) { out[tab.id] = name }
        }
        return out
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

    /// Every session Lead Agents runs in, main first — what the fleet
    /// lists leave out, as they always left out the main one.
    static func sessions(main: String, tabs: [MissionTab]) -> [String] {
        ([main] + tabs.map(\.sessionId)).filter { !$0.isEmpty }
    }
}

/// The + on the Comm strip may ask "Claude or Local?" (`docs/local-model.md`,
/// *Lead Agents on the local model*). Three small rules over what the
/// daemon composes (`mission.local_offer`, each tab's `local_model`): neither
/// client holds the switch, Ollama's state or the model order. Copied
/// byte-equal into `ios/BobPhone/MissionTabs.swift`.
enum MissionLocalChoice {
    static let prompt = "Start the new conversation on"
    static let claudeLabel = "Claude"

    /// Ask only when the daemon offers a model; an older Mac sends no offer.
    static func asks(_ offer: MissionLocalOffer) -> Bool {
        offer.offered && !offer.model.isEmpty
    }

    /// The fields the open verb carries: none for Claude, the model for Local.
    static func fields(local: Bool, offer: MissionLocalOffer) -> [String: String] {
        local && asks(offer) ? ["model": offer.model] : [:]
    }

    /// An extra tab the record marks local. Main is always Claude.
    static func isLocal(_ id: String, mission: MissionSection) -> Bool {
        guard !id.isEmpty else { return false }
        return !(mission.tabs.first { $0.id == id }?.localModel ?? "").isEmpty
    }
}
