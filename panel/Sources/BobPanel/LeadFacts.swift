import Foundation

// Who the Lead Agents are and which projects each follows, read off one
// snapshot. Foundation only. The daemon names a card's Lead (`lead_label`,
// `daemon_chief._delegate_name`); this file reads that name back against the
// open tabs in the same order the daemon chooses it.

enum LeadFacts {
    struct Lead: Equatable {
        /// `main` for the main tab.
        var tab: String
        var session: String
        var name: String
        var face: String
    }

    /// Open Lead tabs in tab order: no Chief, no Support.
    static func leads(in snapshot: Snapshot) -> [Lead] {
        rows(in: snapshot).map(\.lead)
    }

    /// The Lead's name, `""` for a session that is no open Lead tab.
    static func name(session: String, in snapshot: Snapshot) -> String {
        guard !session.isEmpty else { return "" }
        return leads(in: snapshot).first { $0.session == session }?.name ?? ""
    }

    /// The open Lead a card's `lead_label` names. The face on the Lead's row
    /// first, then the name the person gave the tab, then the fallback words;
    /// the first of the three with a match decides, and none or two there is
    /// nil. Case is ignored.
    static func lead(for label: String, in snapshot: Snapshot) -> Lead? {
        let want = label.trimmingCharacters(in: .whitespaces).lowercased()
        guard !want.isEmpty else { return nil }
        let open = rows(in: snapshot)
        for tier in [\Row.face, \Row.custom, \Row.fallback] {
            let matches = open.filter { $0[keyPath: tier].lowercased() == want }
            if matches.isEmpty { continue }
            return matches.count == 1 ? matches[0].lead : nil
        }
        return nil
    }

    /// The projects of the cards this Lead follows, most cards first.
    static func projects(of lead: Lead, in snapshot: Snapshot) -> [String] {
        projectsByTab(in: snapshot)[lead.tab] ?? []
    }

    /// The same for every Lead at once, each label read back only once.
    static func projectsByTab(in snapshot: Snapshot) -> [String: [String]] {
        var tabs: [String: String] = [:]
        var counts: [String: [String: Int]] = [:]
        for card in snapshot.board.cards
        where !card.leadLabel.isEmpty && !card.project.isEmpty {
            let tab = tabs[card.leadLabel]
                ?? lead(for: card.leadLabel, in: snapshot)?.tab ?? ""
            tabs[card.leadLabel] = tab
            if !tab.isEmpty { counts[tab, default: [:]][card.project, default: 0] += 1 }
        }
        return counts.mapValues { count in
            count.keys.sorted {
                count[$0] == count[$1] ? $0 < $1 : count[$0]! > count[$1]!
            }
        }
    }

    static func projectsLine(_ names: [String]) -> String {
        switch names.count {
        case 0: return ""
        case 1: return names[0]
        case 2: return names[0] + " + " + names[1]
        default: return "\(names.count) projects"
        }
    }

    private struct Row {
        var lead: Lead
        var face: String
        var custom: String
        var fallback: String
    }

    private static func rows(in snapshot: Snapshot) -> [Row] {
        let mission = snapshot.mission
        var open: [(tab: String, session: String, custom: String)] = []
        if mission.alive && !mission.sessionId.isEmpty {
            open.append(("main", mission.sessionId, mission.mainName))
        }
        for tab in mission.tabs
        where !tab.chief && !tab.support && !tab.delivery && !tab.scout && tab.alive {
            open.append((tab.id, tab.sessionId, tab.name))
        }
        let titles = MissionTabRules.titles(
            mainSession: mission.sessionId, tabs: mission.tabs,
            row: { snapshot.agents.row(session: $0)?.0.name })
        return open.map { entry in
            let nickname = snapshot.agents.row(session: entry.session)?.0.nickname ?? ""
            let face = nickname == "Chief" ? "" : nickname
            let id = entry.tab == "main" ? "" : entry.tab
            let name = face.isEmpty
                ? MissionTabRules.label(id, tabs: mission.tabs,
                                        mainName: mission.mainName, titles: titles)
                : face
            return Row(lead: Lead(tab: entry.tab, session: entry.session, name: name,
                                  face: Cast.leadFace(nickname: nickname)),
                       face: face,
                       custom: entry.custom.trimmingCharacters(in: .whitespaces),
                       fallback: entry.tab == "main" ? "main tab" : "tab \(entry.tab)")
        }
    }
}
