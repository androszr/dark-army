import Foundation

// The ⌘K command palette's rules (UI audit B4, 6 Dec 2026,
// `plans/2026-12-06-ui-audit-pass.md`). **It owns no verb.** Every entry
// is a door onto a verb the panel already has — a triage intent out of
// `TriageKeys`, a view the brand bar's switch opens, an agent's row, a
// card's window, a rail project, a settings section — and it is listed
// with the shortcut that same verb already answers to, so the palette
// teaches the keys rather than replacing them. Foundation only: the list,
// the filter and the cursor are run under `swiftc` by
// `host/tests/test_mac_keyboard_and_layout.py`.

enum CommandPalette {
    /// The headings the list is drawn under, in this order.
    enum Group: String, CaseIterable {
        case agent = "Selected agent"
        case views = "Views"
        case window = "Window"
        case projects = "Projects"
        case agents = "Agents"
        case cards = "Cards"
        case settings = "Settings"
    }

    /// What choosing an entry does. Each case names a verb the panel
    /// already performs; `PanelView.runPalette` is the one place that
    /// performs them.
    enum Action: Equatable {
        /// A triage intent, sent exactly as its key sends it.
        case intent(TriageIntent)
        /// A view on the brand bar's switch or the rail's tabs, by name.
        case view(String)
        /// An agent's row, opened as a click on it opens it.
        case agent(String)
        /// A Lead Agents, Chief, Delivery Agent, Support or Scout Agent conversation,
        /// by its tab; `""` is the main one.
        case conversation(String)
        /// A card, opened in the card window as a double click opens it.
        case card(id: String, root: String)
        /// One rail project shown alone; `""` is ALL.
        case project(String)
        /// The rail's **+**, the project picker.
        case moreProjects
        /// The settings window, on a section (`SettingsSectionID`'s raw
        /// value); `""` keeps the section it last showed.
        case settings(String)
    }

    struct Entry: Identifiable, Equatable {
        let id: String
        let group: Group
        let title: String
        /// One line of context, drawn muted beside the title.
        let detail: String
        /// The key that does the same thing, drawn as keycap chips; `""`
        /// where the verb has none.
        let shortcut: String
        let action: Action
    }

    struct AgentFact: Equatable {
        var id: String
        var name: String
        var project: String
        var state: String
        /// The conversation's tab, for one of the standing agents.
        var tab: String? = nil
    }

    struct CardFact: Equatable {
        var id: String
        var root: String
        var title: String
        var column: String
        var project: String
    }

    struct ProjectFact: Equatable {
        var name: String
        /// ⌘1…⌘9 for the first nine rail tiles, nil after.
        var number: Int?
    }

    /// The places, each with its own key, then the waiting list and the
    /// four agent places.
    static var views: [(name: String, title: String, shortcut: String)] {
        WindowPlace.views.map {
            (name: $0.rawValue, title: $0.title, shortcut: WindowCommands.glyph(.go($0)))
        }
        + [(name: "Needs you", title: "Needs you",
            shortcut: WindowCommands.glyph(.needsList))]
        + WindowPlace.agents.map {
            (name: $0.rawValue, title: $0.title, shortcut: WindowCommands.glyph(.go($0)))
        }
    }

    /// What the list holds before anything is typed: the seven places, then
    /// up to five agents and cards lately chosen here (memory only).
    static func opening(_ entries: [Entry], recent: [String]) -> [Entry] {
        let places = entries.filter { entry in
            guard case .view(let name) = entry.action else { return false }
            return WindowPlace(rawValue: name).map { $0.number != nil } ?? false
        }
        let lately = recent.prefix(5).compactMap { id in entries.first { $0.id == id } }
        return places + lately
    }

    /// Every entry, in group order. `selected` is the selected agent's
    /// name, or nil: the agent verbs are listed only while one is selected,
    /// because they act on the selection exactly as their letters do.
    static func entries(selected: String?, agents: [AgentFact], cards: [CardFact],
                        projects: [ProjectFact],
                        settings: [(id: String, title: String)]) -> [Entry] {
        var out: [Entry] = []
        if let selected {
            for row in TriageKeys.table where agentIntents.contains(row.intent) {
                out.append(Entry(id: "verb:\(row.key)", group: .agent,
                                 title: capitalised(row.word), detail: selected,
                                 shortcut: TriageKeys.glyph(for: row.key),
                                 action: .intent(row.intent)))
            }
            if let jump = TriageKeys.leading.first(where: { $0.word == "jump" }) {
                out.append(Entry(id: "verb:jump", group: .agent, title: "Jump to its terminal",
                                 detail: selected, shortcut: jump.glyph,
                                 action: .intent(.jump)))
            }
            for chord in TriageKeys.detailChords {
                out.append(Entry(id: "verb:\(chord.word)", group: .agent,
                                 title: "Show \(chord.word)", detail: selected,
                                 shortcut: chord.glyph, action: .intent(chord.intent)))
            }
        }
        for view in views {
            out.append(Entry(id: "view:\(view.name)", group: .views, title: view.title,
                             detail: "", shortcut: view.shortcut, action: .view(view.name)))
        }
        for command in [WindowCommand.map, .column, .sidebar, .shortcuts] {
            guard let row = WindowCommands.row(command) else { continue }
            out.append(Entry(id: "window:\(row.analytics)", group: .window,
                             title: row.title, detail: "",
                             shortcut: WindowCommands.glyph(command),
                             action: .intent(.window(command))))
        }
        out.append(Entry(id: "project:", group: .projects, title: "All projects",
                         detail: "", shortcut: "", action: .project("")))
        for project in projects {
            out.append(Entry(id: "project:\(project.name)", group: .projects,
                             title: "Show \(project.name)", detail: "",
                             shortcut: project.number.map { "⌃\($0)" } ?? "",
                             action: .project(project.name)))
        }
        out.append(Entry(id: "project:+", group: .projects, title: "More projects…",
                         detail: "", shortcut: WindowCommands.glyph(.pickProject),
                         action: .moreProjects))
        for agent in agents {
            out.append(Entry(id: agent.tab.map { "conversation:\($0)" } ?? "agent:\(agent.id)",
                             group: .agents, title: agent.name,
                             detail: [agent.project, agent.state].filter { !$0.isEmpty }
                                .joined(separator: " · "),
                             shortcut: "",
                             action: agent.tab.map { .conversation($0) } ?? .agent(agent.id)))
        }
        for card in cards {
            out.append(Entry(id: "card:\(card.root)|\(card.id)", group: .cards,
                             title: card.title.isEmpty ? "Untitled card" : card.title,
                             detail: [card.column, card.project].filter { !$0.isEmpty }
                                .joined(separator: " · "),
                             shortcut: "", action: .card(id: card.id, root: card.root)))
        }
        out.append(Entry(id: "settings:", group: .settings, title: "Settings…", detail: "",
                         shortcut: "⌘,", action: .settings("")))
        for (index, section) in settings.enumerated() {
            out.append(Entry(id: "settings:\(section.id)", group: .settings,
                             title: "Settings › \(section.title)", detail: "",
                             shortcut: index < 9 ? "⌘, ⌘\(index + 1)" : "⌘,",
                             action: .settings(section.id)))
        }
        return out
    }

    /// The intents listed under the selected agent: the letter verbs that
    /// act on the selection.
    static let agentIntents: [TriageIntent] = [.open, .dismiss, .stop, .retire, .wrapUp]

    /// The entries a query keeps: every word of it found somewhere in the
    /// entry's heading, title or detail, case-insensitively. A title that
    /// starts with the query sorts first; otherwise the list keeps its
    /// order, so the groups stay together.
    static func filter(_ entries: [Entry], query: String) -> [Entry] {
        let words = query.lowercased().split(whereSeparator: { $0 == " " }).map(String.init)
        guard !words.isEmpty else { return entries }
        // While words are typed the groups read cards first.
        let order: [Group] = [.cards, .agents, .settings, .views, .projects, .agent, .window]
        let ranked = order.flatMap { group in entries.filter { $0.group == group } }
        let kept = ranked.filter { entry in
            let hay = "\(entry.group.rawValue) \(entry.title) \(entry.detail)".lowercased()
            return words.allSatisfy { hay.contains($0) }
        }
        let whole = query.lowercased().trimmingCharacters(in: .whitespaces)
        return kept.filter { $0.title.lowercased().hasPrefix(whole) }
            + kept.filter { !$0.title.lowercased().hasPrefix(whole) }
    }

    /// The four keys the palette steers by, read by key code in the key
    /// monitor's palette rung; every other key types into the search box.
    enum Key: Equatable { case up, down, choose, close }

    static func key(for keyCode: UInt16) -> Key? {
        switch keyCode {
        case 126: return .up
        case 125: return .down
        case 36, 76: return .choose
        case 53: return .close
        default: return nil
        }
    }

    /// The cursor after an arrow, wrapping at both ends; 0 on an empty list.
    static func moved(_ cursor: Int, by step: Int, count: Int) -> Int {
        guard count > 0 else { return 0 }
        return ((cursor + step) % count + count) % count
    }

    private static func capitalised(_ word: String) -> String {
        word.prefix(1).uppercased() + word.dropFirst()
    }
}
