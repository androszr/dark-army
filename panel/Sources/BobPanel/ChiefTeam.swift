import SwiftUI

/// **The Chief Agent's team** (`plans/2026-12-21-right-column-team-panel.md`):
/// what the right column draws in place of his chat while his conversation is
/// in the middle. One row per Lead (face, ring, job, the hand-off of his still
/// waiting for it), the cards his hand-offs started that are still running,
/// and the last that finished. Mac only; nothing here is byte-pinned.

/// `mission.chief_chain` (`chief_chain.py`): the cards the Chief Agent or one
/// of his Leads started on his hand-off, and the last that finished. Every key
/// through the tolerant helpers; a malformed entry is skipped, never the
/// section.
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

    struct Landed: Decodable, Equatable {
        var cardId = ""
        var title = ""
        var nickname = ""
        var at: Double = 0

        enum CodingKeys: String, CodingKey {
            case title, nickname, at
            case cardId = "card_id"
        }

        init(cardId: String = "", title: String = "", nickname: String = "", at: Double = 0) {
            self.cardId = cardId
            self.title = title
            self.nickname = nickname
            self.at = at
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            cardId = c.value(.cardId, "")
            title = c.value(.title, "")
            nickname = c.value(.nickname, "")
            at = c.value(.at, 0)
        }
    }

    private struct Lossy<T: Decodable>: Decodable {
        let value: T?
        init(from decoder: Decoder) throws { value = try? T(from: decoder) }
    }

    var cards: [Card] = []
    var landed: [Landed] = []

    enum CodingKeys: String, CodingKey { case cards, landed }

    init() {}

    init(cards: [Card], landed: [Landed]) {
        self.cards = cards
        self.landed = landed
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let rawCards: [Lossy<Card>] = c.value(.cards, [])
        let rawLanded: [Lossy<Landed>] = c.value(.landed, [])
        cards = rawCards.compactMap(\.value).filter { !$0.cardId.isEmpty }
        landed = rawLanded.compactMap(\.value).filter { !$0.cardId.isEmpty }
    }
}

/// The pure rules behind the team panel: who is listed, what each line says,
/// which cards are under way and which verb a card gets.
enum ChiefTeamRules {
    static let maxUnderWay = 5
    static let armSeconds: Double = 4
    static let footerLink = "Show his chat here"
    static let teamHereLink = "Show the team here"
    static let restartQuestion = "Really restart?"

    /// The Leads in order: the main tab, then every extra tab that is
    /// neither his own nor a Support Agent's. `("main", id)` for the main tab.
    static func leads(mission: MissionSection) -> [(tabId: String, sessionId: String)] {
        var out: [(tabId: String, sessionId: String)] = [("main", mission.sessionId)]
        for tab in mission.tabs where !tab.chief && !tab.support {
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

    /// How long it has been at it, or how long it has sat.
    static func age(agent: Agent, bucket: String, asOf: Double) -> String {
        if bucket == "running" {
            guard let started = agent.startedAt, started > 0 else { return "" }
            return AgentFacts.elapsed(asOf - started)
        }
        return AgentFacts.elapsed(agent.idleSeconds)
    }

    struct UnderWay: Equatable {
        var cards: [BoardCard]
        var more: Int
    }

    /// The chain's cards still running, newest start first, at most five.
    static func underWay(chain: ChiefChain, cards: [BoardCard]) -> UnderWay {
        let byId = Dictionary(cards.map { ($0.id, $0) }, uniquingKeysWith: { first, _ in first })
        let running = chain.cards
            .sorted { $0.at > $1.at }
            .compactMap { byId[$0.cardId] }
            .filter { $0.column == "in_progress" }
        return UnderWay(cards: Array(running.prefix(maxUnderWay)),
                        more: max(0, running.count - maxUnderWay))
    }

    enum Verb: Equatable { case open, restart }

    /// Restart when its assistant has gone; Open otherwise.
    static func verb(card: BoardCard) -> Verb { card.needsYou ? .restart : .open }

    static func teamHeading(count: Int) -> String {
        "THE TEAM \u{00B7} \(count) \(count == 1 ? "LEAD" : "LEADS")"
    }

    static func underWayHeading(count: Int) -> String {
        "UNDER WAY \u{00B7} FROM \(ChiefAgent.persona.uppercased())'S HAND-OFFS \u{00B7} \(count)"
    }

    static let landedHeading = "LANDED \u{00B7} LAST HOUR"

    /// `✓ Cipher finished Title`, or `✓ Title` without a nickname.
    static func landedLine(_ l: ChiefChain.Landed) -> String {
        l.nickname.isEmpty
            ? "\u{2713} \(l.title)"
            : "\u{2713} \(l.nickname) finished \(l.title)"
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
}

/// The team, drawn: Leads, under way, landed, and the footer link.
struct ChiefTeamPanel: View {
    @ObservedObject var client: DaemonClient
    /// A Lead's Open: the middle switches to that Lead's tab (`"main"` or an id).
    let onOpenLead: (String) -> Void
    let onOpenCard: (BoardCard) -> Void
    let onRestartCard: (BoardCard) -> Void
    let onBringChatHere: () -> Void

    @State private var expanded: String?
    @State private var armed: String?

    private var snapshot: Snapshot { client.snapshot }

    var body: some View {
        let leads = ChiefTeamRules.leads(mission: snapshot.mission)
        let chain = snapshot.mission.chiefChain
        let under = ChiefTeamRules.underWay(chain: chain, cards: snapshot.board.cards)
        return VStack(alignment: .leading, spacing: 0) {
            heading(ChiefTeamRules.teamHeading(count: leads.count))
            ForEach(leads, id: \.tabId) { lead in leadRow(lead) }
            if !under.cards.isEmpty {
                heading(ChiefTeamRules.underWayHeading(count: under.cards.count + under.more))
                ForEach(under.cards) { card in cardRow(card) }
                if under.more > 0 {
                    Text("+\(under.more) more")
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.faint)
                        .padding(.horizontal, 14)
                        .padding(.vertical, 4)
                }
            }
            if !chain.landed.isEmpty {
                heading(ChiefTeamRules.landedHeading)
                ForEach(chain.landed, id: \.cardId) { landed in
                    ColumnText(text: ChiefTeamRules.landedLine(landed), size: 11,
                               color: Theme.dim, lineLimit: 2)
                        .padding(.horizontal, 14)
                        .padding(.vertical, 3)
                }
            }
            Button {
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
    }

    private func heading(_ text: String) -> some View {
        Text(text)
            .font(Theme.mono(10, weight: .semibold))
            .tracking(0.8)
            .foregroundStyle(Theme.faint)
            .lineLimit(1)
            .truncationMode(.tail)
            .padding(.horizontal, 14)
            .padding(.top, 10)
            .padding(.bottom, 4)
    }

    // MARK: a Lead

    private func leadRow(_ lead: (tabId: String, sessionId: String)) -> some View {
        let mission = snapshot.mission
        let hit = snapshot.agents.row(session: lead.sessionId)
        let agent = hit?.0
        let bucket = hit?.1 ?? ""
        let name = ChiefTeamRules.name(agent: agent, tabId: lead.tabId, mission: mission)
        let waiting = ChiefTeamRules.waitingLine(
            ChiefTeamRules.queue(tabId: lead.tabId, mission: mission, agent: agent))
        let open = expanded == lead.tabId
        let subject = "lead:\(lead.tabId)"
        let toggle = {
            if !open { PanelAnalytics.track("chief_team_pressed", ["target": "lead_preview"]) }
            expanded = open ? nil : lead.tabId
        }
        let openedAt = lead.tabId == "main"
            ? mission.openedAt
            : mission.tabs.first(where: { $0.id == lead.tabId })?.openedAt ?? 0
        return VStack(alignment: .leading, spacing: 3) {
            HStack(alignment: .top, spacing: 8) {
                face(agent: agent, bucket: bucket, name: name)
                    .allowsHitTesting(false)
                VStack(alignment: .leading, spacing: 1) {
                    HStack(spacing: 6) {
                        ColumnText(text: name, size: 11, weight: .semibold, color: Theme.text,
                                   lineLimit: 1, onPress: toggle, pressIsLocal: true, pressSubject: subject)
                        if let agent {
                            let meta = meta(agent: agent, bucket: bucket)
                            if !meta.isEmpty {
                                Text(meta)
                                    .font(Theme.mono(10))
                                    .foregroundStyle(Theme.faint)
                                    .lineLimit(1)
                                    .allowsHitTesting(false)
                            }
                        }
                    }
                    if let agent {
                        jobText(ChiefTeamRules.jobWords(agent: agent), toggle: toggle, subject: subject)
                    } else {
                        resting(openedAt: openedAt, toggle: toggle, subject: subject)
                    }
                    if let waiting {
                        ColumnText(text: "\u{29D7} \(waiting.headline) \u{00B7} \(waiting.excerpt)",
                                   size: 10, color: Theme.attention, lineLimit: 2,
                                   onPress: toggle, pressIsLocal: true, pressSubject: subject)
                    }
                }
                Spacer(minLength: 0)
            }
            // The words sit above the button: the row's face and empty space
            // press it, and so does a plain click on a word.
            .background {
                Button {
                    ColumnPress.settle([subject])
                    toggle()
                } label: { Color.clear.contentShape(Rectangle()) }
                    .buttonStyle(.plain)
                    .accessibilityLabel([name,
                                         agent.map { ChiefTeamRules.jobWords(agent: $0) }
                                             ?? ChiefTeamRules.restingWords(
                                                 openedAt: openedAt, asOf: Date().timeIntervalSince1970),
                                         waiting.map { "\($0.headline) \u{00B7} \($0.excerpt)" } ?? ""]
                        .filter { !$0.isEmpty }.joined(separator: ", "))
            }
            .clickable()
            if open, let agent {
                let said = agent.lastSummary.isEmpty ? agent.lastText : agent.lastSummary
                VStack(alignment: .leading, spacing: 6) {
                    if !said.isEmpty {
                        ColumnText(text: said, size: 10, color: Theme.dim, lineLimit: 2)
                    }
                    Button("Open") {
                        PanelAnalytics.track("chief_team_pressed", ["target": "lead_open"])
                        onOpenLead(lead.tabId)
                    }
                    .clickable()
                    .controlSize(.small)
                    .buttonStyle(.bordered)
                }
                .padding(.leading, 36)
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 5)
    }

    /// The row's second line: selectable, and a plain press on it toggles.
    private func jobText(_ words: String, toggle: @escaping () -> Void,
                         subject: String) -> some View {
        ColumnText(text: words, size: 11, color: Theme.dim, lineLimit: 1,
                   onPress: toggle, pressIsLocal: true, pressSubject: subject)
    }

    /// A Lead with no row, aged against the panel's own clock: the
    /// snapshot's stands still while nothing changes.
    @ViewBuilder
    private func resting(openedAt: Double, toggle: @escaping () -> Void,
                         subject: String) -> some View {
        if client.visible {
            TimelineView(.periodic(from: .now, by: 5)) { context in
                jobText(ChiefTeamRules.restingWords(
                    openedAt: openedAt, asOf: context.date.timeIntervalSince1970),
                        toggle: toggle, subject: subject)
            }
        } else {
            jobText(ChiefTeamRules.restingWords(
                openedAt: openedAt, asOf: Date().timeIntervalSince1970),
                    toggle: toggle, subject: subject)
        }
    }

    private func meta(agent: Agent, bucket: String) -> String {
        var parts: [String] = []
        let helpers = agent.subagentRows.count
        if helpers > 0 { parts.append("\(helpers) helper\(helpers == 1 ? "" : "s")") }
        let age = ChiefTeamRules.age(agent: agent, bucket: bucket, asOf: snapshot.generatedAt)
        if !age.isEmpty { parts.append(age) }
        return parts.joined(separator: " \u{00B7} ")
    }

    @ViewBuilder
    private func face(agent: Agent?, bucket: String, name: String) -> some View {
        let category = Category(rawValue: bucket) ?? .sleeping
        let errors = agent.flatMap { snapshot.fleetActivity.sessions[$0.sessionId]?.errors } ?? 0
        let ring = FleetMap.ringState(category: category, errors: errors)
        let size: CGFloat = 28
        ZStack {
            FleetRing(state: ring,
                      fill: FleetMap.ringFill(state: ring,
                                              ctxPercent: agent?.metrics.ctxUsedPct),
                      size: size + 6)
            if let agent, let image = Cast.portrait(Cast.character(for: agent)) {
                Image(nsImage: image)
                    .interpolation(.high)
                    .resizable()
                    .scaledToFill()
                    .frame(width: size, height: size)
                    .clipShape(Circle())
                    .opacity(AvatarView.portraitDim)
            } else {
                Text(AvatarView.initial(of: name.lowercased()))
                    .font(Theme.mono(size * 0.4, weight: .medium))
                    .foregroundStyle(Theme.faint)
                    .frame(width: size, height: size)
                    .background(Circle().fill(Theme.bg))
            }
        }
        .frame(width: size + 6, height: size + 6)
    }

    // MARK: a card

    private func cardRow(_ card: BoardCard) -> some View {
        let verb = ChiefTeamRules.verb(card: card)
        let isArmed = armed == card.id
        let health = card.runHealth
        let figures = RunFigures.line(card.runFigures)
        return VStack(alignment: .leading, spacing: 2) {
            ColumnText(text: card.title, size: 11, weight: .semibold, color: Theme.text,
                       lineLimit: 1)
            if let health {
                Text(RunHealthLine.text(health))
                    .font(Theme.mono(10))
                    .foregroundStyle(health.attention ? Theme.attention : Theme.dim)
                    .lineLimit(1)
                    .truncationMode(.tail)
            }
            if let figures {
                Text(figures)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
                    .lineLimit(1)
                    .truncationMode(.tail)
            }
            Button(verb == .open ? "Open" : (isArmed ? ChiefTeamRules.restartQuestion : "Restart")) {
                press(card, verb: verb)
            }
            .clickable()
            .controlSize(.small)
            .buttonStyle(.bordered)
            .padding(.top, 2)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 5)
    }

    private func press(_ card: BoardCard, verb: ChiefTeamRules.Verb) {
        switch verb {
        case .open:
            PanelAnalytics.track("chief_team_pressed", ["target": "card_open"])
            onOpenCard(card)
        case .restart:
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
}
