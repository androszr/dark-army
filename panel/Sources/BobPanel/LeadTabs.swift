import Foundation

/// What the list of agents reads about a Lead's tab: which tabs are Leads,
/// what waits for each and whether it is still starting. A Lead's name and
/// projects are `LeadFacts`'.
enum LeadTabs {
    /// The Leads in order: the main tab, then every extra tab that is
    /// neither his own, a Support Agent's nor Scout's. `("main", id)` for the main tab.
    static func leads(mission: MissionSection) -> [(tabId: String, sessionId: String)] {
        var out: [(tabId: String, sessionId: String)] = [("main", mission.sessionId)]
        for tab in mission.tabs
        where !tab.chief && !tab.support && !tab.delivery && !tab.scout {
            out.append((tab.id, tab.sessionId))
        }
        return out.filter { !$0.sessionId.isEmpty }
    }

    /// What waits for the Lead: the mission's own line for its tab (the
    /// daemon's `message_queue`), else the row's.
    static func queue(tabId: String, mission: MissionSection, agent: Agent?) -> MessageQueue? {
        let own = tabId == "main"
            ? mission.mainMessageQueue
            : mission.tabs.first(where: { $0.id == tabId })?.messageQueue
        return own ?? agent?.messageQueue
    }

    /// The amber line: the queue's headline and its first item's words,
    /// verbatim; nil while nothing waits.
    static func waitingLine(_ q: MessageQueue?) -> (headline: String, excerpt: String)? {
        guard let q, let first = q.items.first else { return nil }
        return (q.headline, first.excerpt)
    }

    /// The Lead's job in its tab's own words.
    static func jobWords(agent: Agent) -> String {
        DashboardRules.missionLine(title: agent.name, activity: agent.agentActivity)
    }

    /// How long after its tab opens a Lead with no row is still starting.
    /// The daemon's `chief.DELIVERY_WAIT_SECONDS`.
    static let launchWindowSeconds: Double = 240

    /// What a Lead with no row says: `starting` just after its tab opened,
    /// else `idle`.
    static func restingWords(openedAt: Double, asOf: Double) -> String {
        openedAt > 0 && asOf - openedAt < launchWindowSeconds ? "starting" : "idle"
    }

    /// The row's nickname, else the tab's label: a Lead whose tab
    /// `LeadFacts` does not call open.
    static func name(agent: Agent?, tabId: String, mission: MissionSection) -> String {
        if let nick = agent?.nickname, !nick.isEmpty { return nick }
        return MissionTabRules.label(tabId == "main" ? "" : tabId, tabs: mission.tabs,
                                     mainName: mission.mainName)
    }

    /// Whether any Lead has a hand-off waiting (the shown event's flag).
    static func anyWaiting(snapshot: Snapshot) -> Bool {
        leads(mission: snapshot.mission).contains { lead in
            let agent = snapshot.agents.row(session: lead.sessionId)?.0
            return waitingLine(queue(tabId: lead.tabId, mission: snapshot.mission, agent: agent)) != nil
        }
    }
}
