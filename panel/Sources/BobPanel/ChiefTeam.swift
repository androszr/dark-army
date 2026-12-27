import SwiftUI

/// **The fleet beside the Chief Agent**
/// (`plans/2026-12-22-fleet-tiles-in-chief-column.md`): what the right column
/// draws in place of his chat while his conversation is in the middle. One
/// tile per agent, in bands (`FleetTiles`), and a link that brings his chat
/// back. Mac only; nothing here is byte-pinned.

/// `mission.chief_chain` (`chief_chain.py`): the cards the Chief Agent or one
/// of his Leads started on his hand-off. Every key through the tolerant
/// helpers; a malformed entry is skipped, never the section.
struct ChiefChain: Decodable, Equatable {
    struct Card: Decodable, Equatable {
        var cardId = ""
        /// `chief` (he started it) or `lead` (a Lead did, on his hand-off).
        var by = ""
        /// The tab id of the Lead, `""` when unknown.
        var tab = ""
        var at: Double = 0

        enum CodingKeys: String, CodingKey { case by, tab, at; case cardId = "card_id" }

        init(cardId: String = "", by: String = "", tab: String = "", at: Double = 0) {
            self.cardId = cardId
            self.by = by
            self.tab = tab
            self.at = at
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            cardId = c.value(.cardId, "")
            by = c.value(.by, "")
            tab = c.value(.tab, "")
            at = c.value(.at, 0)
        }
    }

    private struct Lossy<T: Decodable>: Decodable {
        let value: T?
        init(from decoder: Decoder) throws { value = try? T(from: decoder) }
    }

    var cards: [Card] = []

    enum CodingKeys: String, CodingKey { case cards }

    init() {}

    init(cards: [Card]) {
        self.cards = cards
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let rawCards: [Lossy<Card>] = c.value(.cards, [])
        cards = rawCards.compactMap(\.value).filter { !$0.cardId.isEmpty }
    }
}

/// The rules behind the Leads' tiles and the panel's links.
enum ChiefTeamRules {
    static let armSeconds: Double = 4
    static let footerLink = "Show his chat here"
    static let teamHereLink = "Show the fleet here"
    static let restartQuestion = "Really restart?"

    /// The Leads in order: the main tab, then every extra tab that is
    /// neither his own, a Support Agent's nor the Scout Agent's. `("main", id)` for the main tab.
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

    /// The face's name: the row's nickname, else the tab's label.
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

/// Whether his chat is pinned to the right column while his terminal fills
/// the middle ("Show his chat here"). Window life only, never written; the
/// column clears it when the middle stops showing him.
@MainActor
final class ChiefTeamChoice: ObservableObject {
    static let shared = ChiefTeamChoice()
    @Published var chatHere = false
    /// The folding bands a person opened. Held here and not in the panel,
    /// which goes whenever the slot turns to his chat.
    @Published var openBands: Set<FleetTileBand> = []
    /// The sessions that need the person, as the panel last handed the
    /// column, for the shown event's count. Not published: it redraws
    /// nothing.
    var needsYou: Set<String> = []
}

/// The fleet, drawn: the bands of tiles and the footer link.
struct ChiefTeamPanel: View {
    @ObservedObject var client: DaemonClient
    /// The sessions that need the person: the panel's `inAttention`.
    let needsYou: Set<String>
    let sessionCards: [String: BoardCard]
    /// The words of the last refused press, by session id.
    var refusals: [String: String] = [:]
    let onPress: (FleetTile) -> Void
    /// `⌗` and `↗`, by session id.
    let onShowCard: (String) -> Void
    let onJump: (String) -> Void
    let onRestartCard: (BoardCard) -> Void
    let onBringChatHere: () -> Void

    /// The gone card whose Restart is asking, by card id.
    @State private var armed: String?
    @ObservedObject private var choice = ChiefTeamChoice.shared

    private var snapshot: Snapshot { client.snapshot }

    private var sections: [FleetTiles.Section] {
        FleetTiles.build(agents: snapshot.agents, mission: snapshot.mission,
                         cards: snapshot.board.cards, sessionCards: sessionCards,
                         needsYou: needsYou, refusals: refusals)
    }

    /// As tall as its tiles: the column scrolls it with the question queue
    /// (`ChiefScrollLayout`), so it has no scroll of its own.
    var body: some View {
        let sections = self.sections
        let gone = Set(sections.flatMap(\.tiles).filter(\.gone).map(\.cardId))
        return VStack(alignment: .leading, spacing: 0) {
            ForEach(sections, id: \.band) { section in
                SectionHeader(
                    title: section.band.title, count: section.tiles.count,
                    collapsed: section.band.folds && !choice.openBands.contains(section.band),
                    collapsible: section.band.folds,
                    note: section.note ?? "", noteTint: Theme.needsYou,
                    toggle: { toggle(section.band) })
                ForEach(FleetTiles.drawn(section, open: choice.openBands)) { tile in
                    tileView(tile)
                }
            }
            Button {
                ColumnPress.settle([FleetWords.pressSubject])
                PanelAnalytics.track("chief_team_pressed", ["target": "chat_here"])
                onBringChatHere()
            } label: {
                Text(ChiefTeamRules.footerLink)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.accent)
            }
            .buttonStyle(.plain)
            .clickable()
            .padding(14)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        // An arm never outlives its tile.
        .onChange(of: gone) { _, now in
            if let id = armed, !now.contains(id) { armed = nil }
        }
    }

    private func tileView(_ tile: FleetTile) -> some View {
        FleetTileView(
            tile: tile,
            armed: tile.gone && armed == tile.cardId,
            ticking: client.visible,
            onPress: {
                PanelAnalytics.track("chief_team_pressed",
                                     ["target": FleetTilePress.analytics(tile)])
                onPress(tile)
            },
            onShowCard: {
                PanelAnalytics.track("chief_team_pressed", ["target": "card_window"])
                onShowCard(tile.sessionId)
            },
            onJump: {
                PanelAnalytics.track("chief_team_pressed", ["target": "terminal_jump"])
                onJump(tile.sessionId)
            },
            onRestart: {
                if let card = snapshot.board.cards.first(where: { $0.id == tile.cardId }) {
                    pressRestart(card)
                }
            })
            .equatable()
    }

    private func toggle(_ band: FleetTileBand) {
        guard band.folds else { return }
        ColumnPress.settle([FleetWords.pressSubject])
        PanelAnalytics.track("chief_team_pressed", ["target": "band_\(band.rawValue)"])
        if choice.openBands.remove(band) == nil { choice.openBands.insert(band) }
    }

    /// The first press asks; the second, inside four seconds, restarts.
    private func pressRestart(_ card: BoardCard) {
        if armed == card.id {
            armed = nil
            PanelAnalytics.track("chief_team_pressed", ["target": "card_restart"])
            onRestartCard(card)
        } else {
            armed = card.id
            let id = card.id
            Task { @MainActor in
                try? await Task.sleep(for: .seconds(ChiefTeamRules.armSeconds))
                if armed == id { armed = nil }
            }
        }
    }
}
