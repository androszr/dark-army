import Foundation

/// **The fleet's tiles, as rules** (`FleetTileView.swift` draws them): who is
/// on the right of the Chief Agent, in which band, and what each tile says.
/// Pure over one snapshot. The buckets are the daemon's and needs-you is the
/// panel's set of ids; nothing here derives either.

enum FleetTileBand: String, CaseIterable {
    case leads, cards, others, idle, finished

    var title: String {
        switch self {
        case .leads: return "Leads"
        case .cards: return "Working on cards"
        case .others: return "Reviews and others"
        case .idle: return "Idle"
        case .finished: return "Recently finished"
        }
    }

    /// Only the quiet bands fold: a folded working band could hide an agent
    /// that needs the person.
    var folds: Bool { self == .idle || self == .finished }
}

/// One tile's drawn values and nothing else, so an unchanged tile does not
/// redraw.
struct FleetTile: Equatable, Identifiable {
    var id: String
    var band: FleetTileBand
    var sessionId = ""
    /// A Lead or Support tab's id (`""` for the main one); nil otherwise.
    var tabId: String?
    var support = false
    /// A card whose agent has gone.
    var gone = false
    var cardId = ""
    var name = ""
    /// The cast slug; `""` draws the initial.
    var face = ""
    var mark: AgentStateMark?
    var word = ""
    var needsYou = false
    /// `Agent.isJumpable`, copied.
    var canJump = false
    /// A card is bound to the session (`⌗`).
    var hasCard = false
    var ageSince: Double?
    /// `ageSince` counts from `finished_at`, not from the start.
    var ageFromFinish = false
    /// Context as a whole percentage, nil where it is not drawn.
    var ctx: Int?
    var ctxOver = false
    var title = ""
    /// Set on a Lead with no row, whose second line ages against the clock.
    var restingSince: Double?
    var detail = ""
    /// The detail is a waiting hand-off.
    var handoff = false
    /// Why the last press on this agent was refused, in the daemon's words
    /// (`RowActions.refusals`): a jump that opened nothing says so here.
    var refusal = ""
    var help = ""
}

/// Where a press on a tile goes.
enum FleetTilePress: Equatable {
    case missionTab(String)
    case session(String)
    case card(String)

    static func target(_ tile: FleetTile) -> FleetTilePress {
        if tile.gone { return .card(tile.cardId) }
        if let tab = tile.tabId { return .missionTab(tab) }
        return .session(tile.sessionId)
    }

    /// `chief_team_pressed`'s `target` for a press on the tile.
    static func analytics(_ tile: FleetTile) -> String {
        switch target(tile) {
        case .card: return "card_window"
        case .missionTab: return tile.support ? "support_open" : "lead_open"
        case .session: return tile.band == .finished ? "finished_open" : "agent_open"
        }
    }
}

@MainActor
enum FleetTiles {
    /// `session_stats.FINISHED_IDLE_GRACE_SECONDS`.
    static let quietSeconds: Double = 120

    struct Section: Equatable {
        var band: FleetTileBand
        var tiles: [FleetTile]
        var needsYou: Int

        @MainActor var note: String? { FleetTiles.needsNote(needsYou) }
    }

    static func needsNote(_ count: Int) -> String? {
        guard count > 0 else { return nil }
        return count == 1 ? "1 needs you" : "\(count) need you"
    }

    /// The tiles a section draws: none while its fold is closed.
    static func drawn(_ section: Section, open: Set<FleetTileBand>) -> [FleetTile] {
        section.band.folds && !open.contains(section.band) ? [] : section.tiles
    }

    /// What VoiceOver hears beside the tile's label: when the age counts
    /// from, as a clock time, and the context. A time of day never goes
    /// stale, so no tile redraws to keep it true.
    static func spokenValue(_ tile: FleetTile) -> String {
        var parts: [String] = []
        if let since = tile.ageSince {
            let date = Date(timeIntervalSince1970: since)
            let when = date.formatted(
                date: Calendar.current.isDateInToday(date) ? .omitted : .abbreviated,
                time: .shortened)
            let verb = !tile.ageFromFinish ? "started"
                : tile.band == .finished ? "finished" : "quiet since"
            parts.append("\(verb) \(when)")
        }
        if let ctx = tile.ctx { parts.append("context \(ctx) percent") }
        return parts.joined(separator: ", ")
    }

    static func rowlessWords(openedAt: Double, asOf: Double) -> String {
        ChiefTeamRules.restingWords(openedAt: openedAt, asOf: asOf) == "starting"
            ? "starting" : "waiting for a message"
    }

    private struct Row {
        let agent: Agent
        let category: Category

        /// A live session the daemon filed under finished for being quiet.
        var live: Bool { category != .finished || agent.alive == true }
    }

    /// What the whole build reads, so a tile's parts can ask it.
    private struct Context {
        let agents: Agents
        let mission: MissionSection
        let cards: [BoardCard]
        let sessionCards: [String: BoardCard]
        let needsYou: Set<String>

        func boundCard(_ agent: Agent) -> BoardCard? {
            if let card = sessionCards[agent.sessionId] { return card }
            guard !agent.originCard.isEmpty else { return nil }
            return cards.first { $0.id == agent.originCard }
        }
    }

    static func build(agents: Agents, mission: MissionSection, cards: [BoardCard],
                      sessionCards: [String: BoardCard],
                      needsYou: Set<String>,
                      refusals: [String: String] = [:]) -> [Section] {
        let context = Context(agents: agents, mission: mission, cards: cards,
                              sessionCards: sessionCards, needsYou: needsYou)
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
        let leads = ChiefTeamRules.leads(mission: mission)
        let leadIds = Set(leads.map(\.sessionId))

        var bands: [FleetTileBand: [FleetTile]] = [:]
        var sorted: [FleetTileBand: [(start: Double, tile: FleetTile)]] = [:]
        bands[.leads] = leads.map { lead in
            leadTile(tabId: lead.tabId, sessionId: lead.sessionId,
                     row: bySession[lead.sessionId], context: context)
        }

        // Cards in progress whose agent has gone.
        let live = rows.filter(\.live)
        var tombstones: Set<String> = []
        for card in cards where card.column == "in_progress" && card.needsYou {
            let held = live.contains { row in
                row.agent.sessionId == card.sessionId
                    || sessionCards[row.agent.sessionId]?.id == card.id
            }
            guard !held else { continue }
            let tomb = agents.row(session: card.sessionId)?.0
            if let tomb { tombstones.insert(tomb.sessionId) }
            sorted[.cards, default: []].append(
                (tomb?.startedAt ?? .greatestFiniteMagnitude,
                 goneTile(card, tomb: tomb, context: context)))
        }

        for row in rows {
            let sid = row.agent.sessionId
            if leadIds.contains(sid) { continue }
            let resting = isResting(row, needsYou: needsYou)
            let band = bandOf(row, resting: resting, context: context)
            if band == .finished, tombstones.contains(sid) { continue }
            let tile = agentTile(row, band: band, context: context)
            if band == .finished {
                // The daemon's own newest-first order.
                bands[.finished, default: []].append(tile)
            } else {
                sorted[band, default: []].append(
                    (row.agent.startedAt ?? .greatestFiniteMagnitude, tile))
            }
        }
        // By start, never by state: a tile keeps its place.
        for (band, entries) in sorted {
            bands[band] = entries.sorted {
                $0.start != $1.start ? $0.start < $1.start : $0.tile.id < $1.tile.id
            }.map(\.tile)
        }
        return FleetTileBand.allCases.compactMap { band in
            guard var tiles = bands[band], !tiles.isEmpty else { return nil }
            for at in tiles.indices { tiles[at].refusal = refusals[tiles[at].sessionId] ?? "" }
            return Section(band: band, tiles: tiles,
                           needsYou: tiles.filter(\.needsYou).count)
        }
    }

    private static func isResting(_ row: Row, needsYou: Set<String>) -> Bool {
        let agent = row.agent
        // An `idleIsAge` number says nothing about silence
        // (`daemon.py`'s own promotion skips these rows too).
        if needsYou.contains(agent.sessionId) || agent.goalPilot || agent.idleIsAge {
            return false
        }
        if row.category == .finished { return agent.alive == true }
        return row.category == .sleeping && agent.idleSeconds > quietSeconds
    }

    /// First match wins; a current Lead was taken before this is asked.
    private static func bandOf(_ row: Row, resting: Bool, context: Context) -> FleetTileBand {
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

    /// The word and mark: the bucket, a quiet live session reading as asleep.
    private static func state(_ row: Row) -> (AgentStateMark?, String) {
        let category: Category = row.category == .finished && row.agent.alive == true
            ? .sleeping : row.category
        let with = category == .sleeping
            ? ProcessRow.withWords(row.agent.withWho) : ""
        return (AgentStateMark(bucket: category.rawValue),
                with.isEmpty
                    ? ProcessRow.stateWord(category: category, finishWord: row.agent.finishWord)
                    : with)
    }

    /// The fields every tile with a row shares.
    private static func rowTile(_ row: Row, id: String, band: FleetTileBand,
                                context: Context) -> FleetTile {
        let agent = row.agent
        var tile = FleetTile(id: id, band: band, sessionId: agent.sessionId)
        tile.name = agent.nickname.isEmpty ? String(agent.sessionId.prefix(6))
                                           : agent.nickname
        tile.face = Cast.character(for: agent)
        (tile.mark, tile.word) = state(row)
        tile.needsYou = context.needsYou.contains(agent.sessionId)
        tile.canJump = agent.isJumpable
        tile.hasCard = context.sessionCards[agent.sessionId] != nil
        let since = FleetAge.anchor(startedAt: agent.startedAt, finishedAt: agent.finishedAt,
                                    finished: row.category == .finished)
        tile.ageSince = (since ?? 0) > 0 ? since : nil
        tile.ageFromFinish = row.category == .finished && agent.finishedAt > 0
        if band != .idle, band != .finished, let pct = agent.metrics.ctxUsedPct {
            tile.ctx = Int(pct.rounded())
            tile.ctxOver = agent.metrics.exceeds200k
        }
        return tile
    }

    private static func leadTile(tabId: String, sessionId: String, row: Row?,
                                 context: Context) -> FleetTile {
        let mission = context.mission
        let name = ChiefTeamRules.name(agent: row?.agent, tabId: tabId, mission: mission)
        var tile: FleetTile
        if let row {
            tile = rowTile(row, id: sessionId, band: .leads, context: context)
            tile.title = ChiefTeamRules.jobWords(agent: row.agent)
        } else {
            tile = FleetTile(id: sessionId, band: .leads, sessionId: sessionId)
            tile.mark = .idle
            tile.word = ProcessRow.stateWord(category: .sleeping, finishWord: "")
            tile.restingSince = tabId == "main"
                ? mission.openedAt
                : mission.tabs.first { $0.id == tabId }?.openedAt ?? 0
        }
        tile.name = name
        tile.tabId = tabId == "main" ? "" : tabId
        let waiting = ChiefTeamRules.waitingLine(
            ChiefTeamRules.queue(tabId: tabId, mission: mission, agent: row?.agent))
        if let waiting {
            tile.detail = "\u{29D7} \(waiting.headline) \u{00B7} \(waiting.excerpt)"
            tile.handoff = true
        } else if let row {
            tile.detail = detail(row, band: .leads, context: context)
        }
        tile.help = help(tile, agent: row?.agent)
        return tile
    }

    private static func agentTile(_ row: Row, band: FleetTileBand,
                                  context: Context) -> FleetTile {
        let agent = row.agent
        var tile = rowTile(row, id: agent.sessionId, band: band, context: context)
        if let tab = context.mission.tabs.first(where: {
            $0.support && $0.sessionId == agent.sessionId
        }) {
            tile.tabId = tab.id
            tile.support = true
        }
        tile.title = commandLines(agent, context: context).title
        tile.detail = detail(row, band: band, context: context)
        tile.help = help(tile, agent: agent)
        return tile
    }

    private static func goneTile(_ card: BoardCard, tomb: Agent?,
                                 context: Context) -> FleetTile {
        var tile = FleetTile(id: "card:\(card.id)", band: .cards,
                             sessionId: tomb?.sessionId ?? "")
        tile.gone = true
        tile.cardId = card.id
        tile.name = "no agent"
        if let tomb {
            tile.name = tomb.nickname.isEmpty ? String(tomb.sessionId.prefix(6))
                                              : tomb.nickname
            tile.face = Cast.character(for: tomb)
            tile.canJump = tomb.isJumpable
        }
        tile.word = "gone"
        tile.title = card.title
        tile.detail = handedBy(card.id, context: context) ?? ""
        tile.help = help(tile, agent: tomb)
        return tile
    }

    private static func commandLines(_ agent: Agent,
                                     context: Context) -> (top: String, title: String) {
        let bound = context.sessionCards[agent.sessionId]
        var pilot = ""
        if agent.goalPilot, let goal = context.boundCard(agent) {
            var board = Board()
            board.cards = context.cards
            pilot = board.pilotLine(goal: goal)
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
        let agent = context.agents.row(session: session)?.0
        return "for " + ChiefTeamRules.name(agent: agent, tabId: entry.tab, mission: mission)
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

    /// Line 3 where no hand-off waits.
    private static func detail(_ row: Row, band: FleetTileBand,
                               context: Context) -> String {
        let agent = row.agent
        let card = context.boundCard(agent)
        var parts: [String] = []
        if let card, let by = handedBy(card.id, context: context) { parts.append(by) }
        if band == .others, let kind = kindWord(agent, context: context) {
            parts.append(kind)
        }
        let said = agent.lastSummary.isEmpty ? agent.question.text : agent.lastSummary
        if context.needsYou.contains(agent.sessionId), !said.isEmpty {
            parts.append(said)
        } else {
            let top = commandLines(agent, context: context).top
            if !top.isEmpty { parts.append(top) }
            if let health = context.sessionCards[agent.sessionId]?.runHealth,
               health.attention {
                parts.append(RunHealthLine.chip(health))
            }
        }
        return parts.joined(separator: " \u{00B7} ")
    }

    /// The tooltip and spoken words. Quiet time is whole minutes, so it
    /// cannot redraw a tile on every frame.
    private static func help(_ tile: FleetTile, agent: Agent?) -> String {
        var parts = [tile.title, tile.detail]
        if let agent {
            parts.append(agent.project)
            parts.append(ProviderMark.displayName(agent.provider))
            parts.append(agent.originLine)
            if tile.mark == .idle, !agent.idleIsAge, agent.idleSeconds >= 60 {
                parts.append("quiet \(Int(agent.idleSeconds / 60))m")
            }
        }
        return parts.filter { !$0.isEmpty }.joined(separator: "\n")
    }
}
