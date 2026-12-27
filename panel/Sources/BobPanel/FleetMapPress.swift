import Foundation

/// Where a press on a Map face goes. Panel-only: the phone's Map opens a
/// sheet and has no tabs, so this stays out of the byte-pinned `FleetMap`.
/// Every Lead Agents face (the main tab's included), the Chief and a Support
/// Agent open their own tab; only a card agent is a plain row. Every other
/// press that names a session asks here too, so none of them can open the tab
/// that happens to be chosen.
enum FleetMapPress {
    enum Target: Equatable {
        /// A Lead Agents tab id; `""` is the main tab.
        case missionTab(String)
        case row
    }

    static func target(sessionId: String, originBy: String,
                       mission: MissionSection) -> Target {
        if !sessionId.isEmpty,
           let tab = mission.tabs.first(where: { $0.sessionId == sessionId }) {
            return .missionTab(tab.id)
        }
        if !sessionId.isEmpty, sessionId == mission.sessionId {
            return .missionTab("")
        }
        // An older Mac names no tab at all, so its Lead Agents row is the main
        // one. Otherwise a Lead Agents row no tab holds (its tab was cleared
        // or closed) opens as itself, never as somebody else's conversation.
        if originBy == "mission", mission.sessionId.isEmpty, mission.tabs.isEmpty {
            return .missionTab("")
        }
        return .row
    }

    /// The tab holding a session, nil when none does.
    static func tab(of sessionId: String, mission: MissionSection) -> String? {
        guard case .missionTab(let id) = target(sessionId: sessionId, originBy: "",
                                                mission: mission) else { return nil }
        return id
    }

    /// Every conversation that can be opened by name, main first.
    static func conversations(in mission: MissionSection) -> [(tab: String, session: String)] {
        (mission.sessionId.isEmpty ? [] : [(tab: "", session: mission.sessionId)])
            + mission.tabs.filter(\.alive).map { (tab: $0.id, session: $0.sessionId) }
    }

    /// `main` / `extra` / `none`: an enum word for the log and analytics.
    static func tabWord(_ target: Target) -> String {
        switch target {
        case .missionTab(let id): return id.isEmpty ? "main" : "extra"
        case .row: return "none"
        }
    }
}
