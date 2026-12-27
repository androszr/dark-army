import Foundation

/// **The agents beside the Chief Agent, as rules** (`AgentsColumn.swift`
/// draws them): who is listed, in which group and order, and what each says.
/// Pure over one snapshot. A row's state is the daemon's bucket and who waits
/// is the Needs you list; nothing here derives either.

enum AgentsLook: String { case tiles, rows }

enum AgentGroup: String, CaseIterable {
    case needsYou = "needs_you", leads, cards, others, idle, finished

    var title: String {
        switch self {
        case .needsYou: return "Needs you"
        case .leads: return "Leads"
        case .cards: return "Working on cards"
        case .others: return "Reviews and others"
        case .idle: return "Idle"
        case .finished: return "Recently finished"
        }
    }

    /// Only the quiet groups fold.
    var folds: Bool { self == .idle || self == .finished }
}

/// One agent's drawn values and nothing else, so an unchanged tile does not
/// redraw.
struct AgentTile: Equatable, Identifiable {
    var id: String
    var group: AgentGroup
    var sessionId = ""
    /// A Lead or Support tab's id (`""` for the main one); nil otherwise.
    var tabId: String?
    var lead = false
    var support = false
    /// A card in progress whose agent has gone: Restart.
    var gone = false
    /// The card it works, or the one it left.
    var cardId = ""
    var name = ""
    /// The cast slug; `""` draws the initial.
    var face = ""
    var mark: AgentStateMark?
    var word = ""
    /// It stands on the Needs you list.
    var waits = false
    /// What it asks, on one line; only on a waiting one.
    var ask = ""
    /// `Agent.isJumpable`, copied.
    var canJump = false
    /// A card is bound to the session.
    var hasCard = false
    var ageSince: Double?
    /// `ageSince` counts from `finished_at`, not from the start.
    var ageFromFinish = false
    /// Context as a whole percentage, nil where it is not drawn.
    var ctx: Int?
    var ctxOver = false
    var title = ""
    /// The projects it stands under in the filter; a Lead may have several.
    var projects: [String] = []
    var place = ""
    /// Set on a Lead with no row, whose words age against the clock.
    var restingSince: Double?
    var detail = ""
    /// The detail is a waiting hand-off.
    var handoff = false
    var help = ""

    var quiet: Bool { group.folds }
}

/// Where a press on an agent goes.
enum AgentPress: Equatable {
    case missionTab(String)
    case session(String)
    case card(String)

    static func target(_ tile: AgentTile) -> AgentPress {
        if tile.sessionId.isEmpty || tile.gone { return .card(tile.cardId) }
        if let tab = tile.tabId { return .missionTab(tab) }
        return .session(tile.sessionId)
    }

    /// `chief_team_pressed`'s `target` for a press on the agent.
    static func analytics(_ tile: AgentTile) -> String {
        switch target(tile) {
        case .card: return "card_window"
        case .missionTab: return tile.support ? "support_open" : "lead_open"
        case .session: return tile.group == .finished ? "finished_open" : "agent_open"
        }
    }
}

/// What a tile offers, as its icons, its right-click menu and VoiceOver's
/// actions: one short list.
enum AgentVerb: String, CaseIterable {
    case open, jump, card, restart

    var title: String {
        switch self {
        case .open: return "Open"
        case .jump: return "Jump to terminal"
        case .card: return "Open card"
        case .restart: return "Restart"
        }
    }

    static func offered(_ tile: AgentTile) -> [AgentVerb] {
        allCases.filter { verb in
            switch verb {
            case .open: return true
            case .jump: return tile.canJump
            // Pressing a gone one opens its card already.
            case .card: return tile.hasCard
            case .restart: return tile.gone
            }
        }
    }
}

@MainActor
enum AgentOrder {
    /// `session_stats.FINISHED_IDLE_GRACE_SECONDS`.
    static let quietSeconds: Double = 120
    static let goneWords = "Terminal closed \u{00B7} card still in progress"

    struct Section: Equatable, Identifiable {
        var group: AgentGroup
        var tiles: [AgentTile]
        var id: AgentGroup { group }
    }

    // MARK: - the list around the tiles

    /// The agents that are not finished.
    static func live(_ sections: [Section]) -> Int {
        sections.filter { $0.group != .finished }.reduce(0) { $0 + $1.tiles.count }
    }

    /// The tiles a group draws: while its fold is closed only one that began
    /// to wait under a held order.
    static func drawn(_ section: Section, open: Set<AgentGroup>) -> [AgentTile] {
        section.group.folds && !open.contains(section.group) 
            ? section.tiles.filter(\.waits) : section.tiles
    }

    /// One project's agents, `""` for all, and how many wait outside it.
    static func only(_ project: String,
                     of sections: [Section]) -> (sections: [Section], waitOutside: Int) {
        guard !project.isEmpty else { return (sections, 0) }
        var outside = 0
        let kept = sections.compactMap { section -> Section? in
            let tiles = section.tiles.filter { $0.projects.contains(project) }
            outside += section.tiles.filter { $0.waits && !$0.projects.contains(project) }.count
            return tiles.isEmpty ? nil : Section(group: section.group, tiles: tiles)
        }
        return (kept, outside)
    }

    static func outsideWords(_ count: Int) -> String {
        count == 0 ? "" : count == 1 ? "1 more waits in other projects"
            : "\(count) more wait in other projects"
    }

    /// The live order, as `OrderHold` keeps it.
    static func order(_ sections: [Section]) -> [OrderHold<String>.Group] {
        sections.map { .init(key: $0.group.rawValue, ids: $0.tiles.map(\.id)) }
    }

    /// The sections in a held order: every tile keeps its drawn place and
    /// says what is true now.
    static func arranged(_ sections: [Section],
                         _ order: [OrderHold<String>.Group]) -> [Section] {
        let tiles = Dictionary(sections.flatMap(\.tiles).map { ($0.id, $0) },
                               uniquingKeysWith: { first, _ in first })
        return order.compactMap { drawn in
            guard let group = AgentGroup(rawValue: drawn.key) else { return nil }
            let mine = drawn.ids.compactMap { tiles[$0] }
            return mine.isEmpty ? nil : Section(group: group, tiles: mine)
        }
    }

    /// What VoiceOver hears beside the tile's label: when the age counts
    /// from, as a clock time, and the context. A time of day never goes
    /// stale, so no tile redraws to keep it true.
    static func spokenValue(_ tile: AgentTile) -> String {
        var parts: [String] = []
        if let since = tile.ageSince {
            let date = Date(timeIntervalSince1970: since)
            let when = date.formatted(
                date: Calendar.current.isDateInToday(date) ? .omitted : .abbreviated,
                time: .shortened)
            let verb = !tile.ageFromFinish ? "started"
                : tile.group == .finished ? "finished" : "quiet since"
            parts.append("\(verb) \(when)")
        }
        if let ctx = tile.ctx { parts.append("context \(ctx) percent") }
        return parts.joined(separator: ", ")
    }

    static func rowlessWords(openedAt: Double, asOf: Double) -> String {
        LeadTabs.restingWords(openedAt: openedAt, asOf: asOf) == "starting"
            ? "starting" : "waiting for a message"
    }

    /// The question's own words, or what it wants to do.
    static func askWords(_ ask: Ask) -> String {
        guard let permission = ask.permission else { return oneLine(ask.question) }
        switch permission.question {
        case "Run this command?": return "Wants to run a command"
        case "Change this file?": return "Wants to change a file"
        default: return "Wants to use \(ask.tool.isEmpty ? "a tool" : ask.tool)"
        }
    }

    private static func oneLine(_ words: String) -> String {
        words.split(whereSeparator: \.isWhitespace).joined(separator: " ")
    }

    // MARK: - the groups

    private struct Row {
        let agent: Agent
        let category: Category

        /// A live session the daemon filed under finished for being quiet.
        var live: Bool { category != .finished || agent.alive == true }
    }

    /// What the whole build reads, so a tile's parts can ask it.
    private struct Context {
        let snapshot: Snapshot
        let sessionCards: [String: BoardCard]
        let leads: [String: LeadFacts.Lead]
        let projects: [String: [String]]

        var mission: MissionSection { snapshot.mission }
        var cards: [BoardCard] { snapshot.board.cards }

        func boundCard(_ agent: Agent) -> BoardCard? {
            if let card = sessionCards[agent.sessionId] { return card }
            guard !agent.originCard.isEmpty else { return nil }
            return cards.first { $0.id == agent.originCard }
        }
    }

    /// Whether a card in progress has lost its agent. The daemon says it
    /// needs the person; no live session may hold it.
    static func isGone(_ card: BoardCard, in snapshot: Snapshot,
                       sessionCards: [String: BoardCard]) -> Bool {
        guard card.column == "in_progress", card.needsYou else { return false }
        let agents = snapshot.agents
        return !(agents.running + agents.waiting + agents.sleeping
            + agents.finished.filter { $0.alive == true }).contains {
                $0.sessionId == card.sessionId || sessionCards[$0.sessionId]?.id == card.id
            }
    }

    static func groups(snapshot: Snapshot, sessionCards: [String: BoardCard],
                       needs: NeedsYou) -> [Section] {
        let agents = snapshot.agents, mission = snapshot.mission
        let context = Context(
            snapshot: snapshot, sessionCards: sessionCards,
            leads: Dictionary(LeadFacts.leads(in: snapshot).map { ($0.session, $0) },
                              uniquingKeysWith: { first, _ in first }),
            projects: LeadFacts.projectsByTab(in: snapshot))
        let waiting = Set(needs.items.map(\.sessionId).filter { !$0.isEmpty })
        let buckets: [(Category, [Agent])] = [
            (.running, agents.running), (.waiting, agents.waiting),
            (.sleeping, agents.sleeping), (.finished, agents.finished)]
        let all = buckets.flatMap { category, rows in
            rows.map { Row(agent: $0, category: category) }
        }
        let chiefIds = Set(mission.tabs.filter(\.chief).map(\.sessionId)
            .filter { !$0.isEmpty })
        let rows = FleetMap.mapRows(all, sessionId: { $0.agent.sessionId },
                                    originBy: { $0.agent.originBy }, mission: mission)
            .filter { !chiefIds.contains($0.agent.sessionId) }
        let bySession = Dictionary(rows.map { ($0.agent.sessionId, $0) },
                                   uniquingKeysWith: { first, _ in first })

        var groups: [AgentGroup: [AgentTile]] = [:]
        // Smallest key first.
        var sorted: [AgentGroup: [(key: Double, tile: AgentTile)]] = [:]
        /// Waiting ones leave their other group: longest wait first, one
        /// whose wait has no time last.
        func wait(_ row: Row, _ tile: AgentTile) {
            let idle = row.agent.idleIsAge ? 0 : row.agent.idleSeconds
            sorted[.needsYou, default: []].append((idle > 0 ? -idle : .infinity, tile))
        }

        let leads = LeadTabs.leads(mission: mission)
        let leadIds = Set(leads.map(\.sessionId))
        for lead in leads {
            let row = bySession[lead.sessionId]
            let waits = row.map { $0.live && waiting.contains(lead.sessionId) } ?? false
            let tile = leadTile(tabId: lead.tabId, sessionId: lead.sessionId, row: row,
                                waits: waits, context: context)
            if waits, let row { wait(row, tile) } else { groups[.leads, default: []].append(tile) }
        }

        var tombstones: Set<String> = []
        for card in context.cards where card.column == "in_progress" {
            if isGone(card, in: snapshot, sessionCards: sessionCards) {
                let tomb = agents.row(session: card.sessionId)?.0
                if let tomb { tombstones.insert(tomb.sessionId) }
                sorted[.cards, default: []].append(
                    (newest(tomb?.startedAt), cardTile(card, tomb: tomb, context: context)))
            } else if card.linkState == "dispatching",
                      !rows.contains(where: { $0.agent.sessionId == card.sessionId && $0.live }) {
                sorted[.cards, default: []].append(
                    (-.infinity, cardTile(card, tomb: nil, starting: true, context: context)))
            }
        }

        for row in rows {
            let sid = row.agent.sessionId
            if leadIds.contains(sid) { continue }
            let waits = row.live && waiting.contains(sid)
            let home = groupOf(row, resting: !waits && isResting(row), context: context)
            if home == .finished, tombstones.contains(sid) { continue }
            let tile = agentTile(row, home: home, waits: waits, context: context)
            if waits {
                wait(row, tile)
            } else if home == .finished {
                // The daemon's own newest-first order.
                groups[.finished, default: []].append(tile)
            } else {
                sorted[home, default: []].append(
                    (home == .idle ? row.agent.idleSeconds : newest(row.agent.startedAt), tile))
            }
        }
        for (group, entries) in sorted {
            groups[group] = entries.sorted {
                $0.key != $1.key ? $0.key < $1.key : $0.tile.id < $1.tile.id
            }.map(\.tile)
        }
        return AgentGroup.allCases.compactMap { group in
            guard let tiles = groups[group], !tiles.isEmpty else { return nil }
            return Section(group: group, tiles: tiles)
        }
    }

    /// Newest start first, an unknown one last.
    private static func newest(_ start: Double?) -> Double {
        (start ?? 0) > 0 ? -(start ?? 0) : .greatestFiniteMagnitude
    }

    private static func isResting(_ row: Row) -> Bool {
        let agent = row.agent
        // An `idleIsAge` number says nothing about silence
        // (`daemon.py`'s own promotion skips these rows too).
        if agent.goalPilot || agent.idleIsAge { return false }
        if row.category == .finished { return agent.alive == true }
        return row.category == .sleeping && agent.idleSeconds > quietSeconds
    }

    /// First match wins; a current Lead was taken before this is asked.
    private static func groupOf(_ row: Row, resting: Bool, context: Context) -> AgentGroup {
        let agent = row.agent
        if !row.live { return .finished }
        if resting { return .idle }
        if ["review", "card-review", "card-review-merge", "card-merge-fix",
            "maintenance"].contains(agent.originBy)
            || isSupport(agent.sessionId, context: context) {
            return .others
        }
        if context.sessionCards[agent.sessionId] != nil || !agent.originCard.isEmpty
            || agent.goalPilot {
            return .cards
        }
        return .others
    }

    private static func isSupport(_ sessionId: String, context: Context) -> Bool {
        context.mission.tabs.contains { $0.support && $0.sessionId == sessionId }
    }

    // MARK: - one agent

    /// The fields every tile with a row shares.
    private static func rowTile(_ row: Row, home: AgentGroup, waits: Bool,
                                context: Context) -> AgentTile {
        let agent = row.agent
        var tile = AgentTile(id: agent.sessionId, group: waits ? .needsYou : home,
                             sessionId: agent.sessionId)
        tile.name = agent.nickname.isEmpty ? String(agent.sessionId.prefix(6))
                                           : agent.nickname
        tile.face = Cast.character(for: agent)
        // The bucket, a quiet live session reading as asleep.
        let category: Category = row.category == .finished && agent.alive == true
            ? .sleeping : row.category
        tile.mark = AgentStateMark(bucket: category.rawValue, waitingReason: agent.waitingReason)
        if waits, tile.mark != .failed { tile.mark = .waiting }
        let with = category == .sleeping ? ProcessRow.withWords(agent.withWho) : ""
        tile.word = !with.isEmpty && !waits ? with
            : tile.mark?.word ?? (agent.finishWord.isEmpty ? "done" : agent.finishWord)
        tile.waits = waits
        if waits {
            let said = agent.lastSummary.isEmpty ? agent.question.text : agent.lastSummary
            let own = AskModel.ask(session: agent.sessionId, in: context.snapshot)
                .map(askWords) ?? oneLine(said)
            tile.ask = !own.isEmpty ? own
                : tile.mark == .failed ? "Its last turn failed" : "Waits for you"
        }
        tile.canJump = agent.isJumpable
        tile.hasCard = context.sessionCards[agent.sessionId] != nil
        tile.cardId = context.boundCard(agent)?.id ?? ""
        tile.projects = agent.project.isEmpty ? [] : [agent.project]
        tile.place = agent.project
        let since = FleetAge.anchor(startedAt: agent.startedAt, finishedAt: agent.finishedAt,
                                    finished: row.category == .finished)
        tile.ageSince = (since ?? 0) > 0 ? since : nil
        tile.ageFromFinish = row.category == .finished && agent.finishedAt > 0
        if !tile.group.folds, let pct = agent.metrics.ctxUsedPct {
            tile.ctx = Int(pct.rounded())
            tile.ctxOver = agent.metrics.exceeds200k
        }
        return tile
    }

    private static func leadTile(tabId: String, sessionId: String, row: Row?, waits: Bool,
                                 context: Context) -> AgentTile {
        let mission = context.mission
        var tile: AgentTile
        if let row {
            tile = rowTile(row, home: .leads, waits: waits, context: context)
            tile.title = LeadTabs.jobWords(agent: row.agent)
        } else {
            tile = AgentTile(id: sessionId, group: .leads, sessionId: sessionId)
            tile.mark = .idle
            tile.word = AgentStateMark.idle.word
            tile.restingSince = tabId == "main"
                ? mission.openedAt
                : mission.tabs.first { $0.id == tabId }?.openedAt ?? 0
        }
        let known = context.leads[sessionId]
        tile.lead = true
        tile.name = known?.name
            ?? LeadTabs.name(agent: row?.agent, tabId: tabId, mission: mission)
        if tile.face.isEmpty { tile.face = known?.face ?? "" }
        tile.projects = context.projects[tabId] ?? []
        tile.place = LeadFacts.projectsLine(tile.projects)
        tile.tabId = tabId == "main" ? "" : tabId
        if let waiting = LeadTabs.waitingLine(
            LeadTabs.queue(tabId: tabId, mission: mission, agent: row?.agent)) {
            tile.detail = "\u{29D7} \(waiting.headline) \u{00B7} \(waiting.excerpt)"
            tile.handoff = true
        } else if let row {
            tile.detail = detail(row, home: .leads, waits: waits, context: context)
        }
        tile.help = help(tile, agent: row?.agent)
        return tile
    }

    private static func agentTile(_ row: Row, home: AgentGroup, waits: Bool,
                                  context: Context) -> AgentTile {
        let agent = row.agent
        var tile = rowTile(row, home: home, waits: waits, context: context)
        if let tab = context.mission.tabs.first(where: {
            $0.support && $0.sessionId == agent.sessionId
        }) {
            tile.tabId = tab.id
            tile.support = true
        }
        tile.title = commandLines(agent, context: context).title
        tile.detail = detail(row, home: home, waits: waits, context: context)
        tile.help = help(tile, agent: agent)
        return tile
    }

    /// A card with nobody on it: its agent has gone, or is on its way.
    private static func cardTile(_ card: BoardCard, tomb: Agent?, starting: Bool = false,
                                 context: Context) -> AgentTile {
        var tile = AgentTile(id: "card:\(card.id)", group: .cards,
                             sessionId: tomb?.sessionId ?? "")
        tile.gone = !starting
        tile.cardId = card.id
        tile.name = starting ? "A new agent" : "No agent"
        if let tomb {
            tile.name = tomb.nickname.isEmpty ? String(tomb.sessionId.prefix(6))
                                              : tomb.nickname
            tile.face = Cast.character(for: tomb)
            tile.canJump = tomb.isJumpable
        }
        tile.mark = starting ? nil : .failed
        tile.word = starting ? "starting" : "gone"
        tile.title = card.title
        tile.projects = card.project.isEmpty ? [] : [card.project]
        tile.place = card.project
        tile.detail = ([starting ? "" : goneWords, handedBy(card.id, context: context) ?? ""])
            .filter { !$0.isEmpty }.joined(separator: " \u{00B7} ")
        tile.help = help(tile, agent: tomb)
        return tile
    }

    private static func commandLines(_ agent: Agent,
                                     context: Context) -> (top: String, title: String) {
        let bound = context.sessionCards[agent.sessionId]
        var pilot = ""
        if agent.goalPilot, let goal = context.boundCard(agent) {
            pilot = context.snapshot.board.pilotLine(goal: goal)
        }
        return ProcessRow.commandLines(
            for: agent,
            cardLine: AgentDetailHeader.cardLine(card: bound, sessionId: agent.sessionId),
            pilotLine: pilot)
    }

    /// `for <name>`, on a card a Chief Agent hand-off started.
    private static func handedBy(_ cardId: String, context: Context) -> String? {
        let mission = context.mission
        guard let entry = mission.chiefChain.cards.first(where: { $0.cardId == cardId })
        else { return nil }
        if entry.by == "chief" { return "for \(ChiefAgent.persona)" }
        guard entry.by == "lead",
              entry.tab == "main" || mission.tabs.contains(where: { $0.id == entry.tab })
        else { return nil }
        let session = entry.tab == "main"
            ? mission.sessionId
            : mission.tabs.first { $0.id == entry.tab }?.sessionId ?? ""
        let agent = context.snapshot.agents.row(session: session)?.0
        return "for " + (context.leads[session]?.name
            ?? LeadTabs.name(agent: agent, tabId: entry.tab, mission: mission))
    }

    private static func kindWord(_ agent: Agent, context: Context) -> String? {
        switch agent.originBy {
        case "review": return "review"
        case "card-review": return "card review"
        case "card-review-merge": return "review & merge"
        case "card-merge-fix": return "merge fix"
        case "maintenance": return "maintenance"
        default:
            if context.mission.tabs.contains(where: {
                $0.delivery && $0.sessionId == agent.sessionId
            }) { return "delivery" }
            return isSupport(agent.sessionId, context: context) ? "support" : nil
        }
    }

    /// The small line where no hand-off waits.
    private static func detail(_ row: Row, home: AgentGroup, waits: Bool,
                               context: Context) -> String {
        let agent = row.agent
        let card = context.boundCard(agent)
        var parts: [String] = []
        if let card, let by = handedBy(card.id, context: context) { parts.append(by) }
        if home == .others, let kind = kindWord(agent, context: context) {
            parts.append(kind)
        }
        if !waits {
            let top = commandLines(agent, context: context).top
            if !top.isEmpty { parts.append(top) }
        }
        if let health = context.sessionCards[agent.sessionId]?.runHealth, health.attention {
            parts.append(RunHealthLine.chip(health))
        }
        return parts.joined(separator: " \u{00B7} ")
    }

    /// The tooltip and spoken words. Quiet time is whole minutes, so it
    /// cannot redraw a tile on every frame.
    private static func help(_ tile: AgentTile, agent: Agent?) -> String {
        var parts = [tile.ask, tile.title, tile.detail, tile.place]
        if let agent {
            parts.append(ProviderMark.displayName(agent.provider))
            parts.append(agent.originLine)
            if tile.mark == .idle, !agent.idleIsAge, agent.idleSeconds >= 60 {
                parts.append("quiet \(Int(agent.idleSeconds / 60))m")
            }
        }
        return parts.filter { !$0.isEmpty }.joined(separator: "\n")
    }
}
