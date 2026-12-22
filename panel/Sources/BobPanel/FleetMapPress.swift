import Foundation

/// Where a press on a Map face goes. Panel-only: the phone's Map opens a
/// sheet and has no tabs, so this stays out of the byte-pinned `FleetMap`.
/// Every Lead Agents face (the main tab's included), the Chief and a Support
/// Agent open their own tab; only a card agent is a plain row.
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
        if CommRules.isMissionRow(sessionId: sessionId, originBy: originBy,
                                  missionSessionId: mission.sessionId,
                                  tabSessionIds: mission.tabs.map(\.sessionId)) {
            return .missionTab("")
        }
        return .row
    }

    /// `main` / `extra` / `none`: an enum word for the log and analytics.
    static func tabWord(_ target: Target) -> String {
        switch target {
        case .missionTab(let id): return id.isEmpty ? "main" : "extra"
        case .row: return "none"
        }
    }
}
