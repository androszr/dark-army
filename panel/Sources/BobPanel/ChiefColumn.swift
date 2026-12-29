import SwiftUI

/// **The Chief Agent's column** (`plans/2026-12-21-chief-column-dashboard-map.md`):
/// the window's right side, opened per place (`ChiefColumnState`), in place of the Inbox / Agents /
/// Map / Chief tab strip. From the top: his face and mood, a one-line count of
/// the team, the person's question queue, then his chat with
/// its fixed question dock and the composer with hold-to-talk filling the rest.
/// The queue is as tall as its questions, and one scroll under the counts
/// moves it with the slot below (`plans/2026-12-22-queue-shares-one-scroll.md`).
/// The column draws no Needs you list (`plans/2026-12-21-remove-chief-column-needs-you.md`):
/// the toolbar's coral label lists what waits instead.
///
/// The column only arranges what the panel hands it; every verb is the
/// panel's own. **Each of his questions shows once, in his chat's dock**
/// (21 Dec 2026, after the first build drew it three times): the counts'
/// tally counts it, never a copy; the transcript keeps a one-line stub (`CommAskStub.line`). His chat is mounted
/// once: here, unless his conversation fills the middle column, in which case
/// the slot shows the fleet's tiles instead (`ChiefTeam.swift`) and a link brings his
/// chat back (`ChiefPlacement.slot`).
enum ChiefColumnRules {
    /// The height his chat keeps under a long queue; the column scrolls
    /// rather than squeeze it.
    static let chatMinHeight: CGFloat = 360
    /// His chat's height: what the queue (and the team bar) leaves of the
    /// viewport, never under the minimum — or the whole viewport when that
    /// is shorter still.
    static func chatHeight(viewport: CGFloat, queue: CGFloat) -> CGFloat {
        max(min(chatMinHeight, viewport), viewport - queue)
    }
    /// The corner-office scene, at the header's right beside his name: a
    /// low header (21 Dec 2026), the scene's own 96 × 28 shape.
    static let officeHeight: CGFloat = 48
    static let officeWidth: CGFloat = officeHeight * 96 / 28
    /// The narrowest column that draws the office beside his whole name.
    static let officeFrom: CGFloat = 380

    /// The header's second line: his mood in plain words — except while he
    /// asks, when the dock is the one place that says so (the counts' tally
    /// is the one needs-you signal); the header then reads quietly.
    static func headline(_ mood: ChiefBannerRules.Mood) -> String {
        mood == .needsYou ? askingHeadline : ChiefBannerRules.line(mood)
    }
    static let askingHeadline = "Chief Agent is on duty"
    /// Whether the header wears the red alert (tint and mark): never — the
    /// counts' "need you" tally is the column's one needs-you signal.
    static func headerAlerts(_ mood: ChiefBannerRules.Mood) -> Bool { false }

    /// Whether the delegates' queue is drawn: only while it holds a question
    /// and he is not asking one himself — his question *is* the queue's
    /// question carried to the person, so both would say it twice.
    static func showsAsks(count: Int, chiefAsking: Bool) -> Bool {
        count > 0 && !chiefAsking
    }

    /// Whether his chat's phase pill is drawn: not while he asks (the dock
    /// below is that signal).
    static func showsPhaseBar(_ phase: CommChat.Phase) -> Bool { phase != .needsYou }

    /// Every surface in the column that says "something needs you", for one
    /// state — the test pins it to one while he asks.
    static func needsSignals(mood: ChiefBannerRules.Mood, chiefAsking: Bool,
                             tally: Int, delegateAsks: Int) -> [String] {
        var out: [String] = []
        if tally > 0 { out.append("tally") }
        if headerAlerts(mood) || headline(mood) == ChiefBannerRules.line(.needsYou) {
            out.append("header")
        }
        if chiefAsking, showsAsks(count: delegateAsks, chiefAsking: chiefAsking) {
            out.append("queue")
        }
        if chiefAsking, showsPhaseBar(.needsYou) { out.append("pill") }
        return out
    }

}

/// **Where the Chief Agent's chat is mounted** — one place at a time. The
/// middle column's Chief entry honours the chat | terminal switch like every
/// Lead Agents tab (before, it was forced to the terminal while the column
/// showed, so "chat" could not be picked). When the middle shows his chat,
/// the column's slot steps aside; when it shows his terminal, or anything
/// else, the column holds his chat. The two complement, never duplicate.
enum ChiefPlacement {
    /// Whether the middle column is drawing his chat right now.
    static func middleShowsChat(missionShown: Bool, chiefSelected: Bool,
                                preference: Bool, flipped: Bool) -> Bool {
        missionShown && chiefSelected
            && CommChat.showsChat(preference: preference, phone: false, flipped: flipped)
    }

    /// Whether the column mounts his chat.
    static func columnMountsChat(middleShowsChat: Bool) -> Bool { !middleShowsChat }

    /// Whether Lead Agents' terminals are really on screen: the Terminals
    /// view is the wide pane, it is turned to them, and the dashboard is not
    /// drawn over it. The one rule the rail and the column both read.
    static func missionOnScreen(pane: RailLayout.LeftPane, missionShown: Bool,
                                dashboardOpen: Bool) -> Bool {
        pane == .terminals && missionShown && !dashboardOpen
    }

    /// Whether his tab is the one the middle column shows (chat or terminal).
    static func middleShowsChief(missionShown: Bool, chiefSelected: Bool) -> Bool {
        missionShown && chiefSelected
    }

    /// What the column's lower slot holds: his chat or the fleet's tiles
    /// (`team`). His chat is never here while the middle draws it; over his
    /// terminal the tiles show unless the person pinned his chat here.
    enum Slot: Equatable { case chat, team }

    static func slot(middleShowsChief: Bool, middleShowsChat: Bool,
                     chatPinnedHere: Bool) -> Slot {
        if middleShowsChat { return .team }
        if !middleShowsChief { return .chat }
        return chatPinnedHere ? .chat : .team
    }

    /// The `flipped` value that makes the middle draw a terminal, whatever
    /// the setting: "Answer in the terminal" means the terminal.
    static func flippedForTerminal(preference: Bool) -> Bool { preference }

    /// The `flipped` value that makes the middle draw the chat.
    static func flippedForChat(preference: Bool) -> Bool { !preference }
}

/// The column's scrolled content: the queue's part at its natural height,
/// then the slot — the team at its own height, or his chat at
/// `ChiefColumnRules.chatHeight`. A layout rather than a measured `@State`,
/// so no frame is drawn at the wrong height.
private struct ChiefScrollLayout: Layout {
    let viewport: CGFloat
    let fillsChat: Bool

    private func heights(width: CGFloat?, subviews: Subviews) -> (CGFloat, CGFloat) {
        let natural = ProposedViewSize(width: width, height: nil)
        let above = subviews[0].sizeThatFits(natural).height
        let below = fillsChat
            ? ChiefColumnRules.chatHeight(viewport: viewport, queue: above)
            : subviews[1].sizeThatFits(natural).height
        return (above, below)
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews,
                      cache: inout ()) -> CGSize {
        let width = proposal.replacingUnspecifiedDimensions().width
        let (above, below) = heights(width: width, subviews: subviews)
        return CGSize(width: width, height: above + below)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews,
                       cache: inout ()) {
        let (above, below) = heights(width: bounds.width, subviews: subviews)
        subviews[0].place(at: bounds.origin,
                          proposal: ProposedViewSize(width: bounds.width, height: above))
        subviews[1].place(at: CGPoint(x: bounds.minX, y: bounds.minY + above),
                          proposal: ProposedViewSize(width: bounds.width, height: below))
    }
}

struct ChiefColumn<Asks: View, Chat: View, Team: View>: View {
    @ObservedObject var client: DaemonClient
    /// Lead Agents' terminals are on screen (`ChiefPlacement.missionOnScreen`;
    /// the Chief tab may be the one showing).
    let missionShown: Bool
    /// The view is open on Lead Agents, covered by the dashboard or not: only
    /// the pin reads it, so "Show his chat here" outlives the dashboard.
    let missionOpen: Bool
    let hasOwnQuestion: Bool
    let onOpenChief: () -> Void
    @ViewBuilder let asks: () -> Asks
    @ViewBuilder let chat: () -> Chat
    @ViewBuilder let team: () -> Team
    /// **Show it to me now** on a question he still has.
    var onShowNow: (String) async -> String = { _ in "" }
    @Environment(\.fleetRailWidth) private var columnWidth

    @ObservedObject private var tabChoice = MissionTabChoice.shared
    @ObservedObject private var teamChoice = ChiefTeamChoice.shared

    private var mood: ChiefBannerRules.Mood { ChiefBannerRules.mood(in: client.snapshot) }

    private var middleShowsChat: Bool {
        ChiefPlacement.middleShowsChat(
            missionShown: missionShown,
            chiefSelected: tabChoice.extra(in: client.snapshot.mission)?.chief == true,
            preference: client.context.settings.commChat,
            flipped: tabChoice.flipped)
    }

    private var middleShowsChief: Bool {
        ChiefPlacement.middleShowsChief(
            missionShown: missionShown,
            chiefSelected: tabChoice.extra(in: client.snapshot.mission)?.chief == true)
    }

    private var chiefTabOpen: Bool {
        ChiefPlacement.middleShowsChief(
            missionShown: missionOpen,
            chiefSelected: tabChoice.extra(in: client.snapshot.mission)?.chief == true)
    }

    private var slot: ChiefPlacement.Slot {
        ChiefPlacement.slot(middleShowsChief: middleShowsChief,
                            middleShowsChat: middleShowsChat,
                            chatPinnedHere: teamChoice.chatHere)
    }

    /// Tell the daemon-side count the tiles' slot turned on, once per turn.
    private func trackTeamShown() {
        let snapshot = client.snapshot
        let sections = FleetTiles.build(
            agents: snapshot.agents, mission: snapshot.mission,
            cards: snapshot.board.cards, sessionCards: snapshot.board.cardsBySession(),
            needsYou: teamChoice.needsYou)
        func count(_ band: FleetTileBand) -> Int {
            min(50, sections.first { $0.band == band }?.tiles.count ?? 0)
        }
        PanelAnalytics.track("chief_team_shown", [
            "middle": middleShowsChat ? "chat" : "terminal",
            "waiting": ChiefTeamRules.anyWaiting(snapshot: snapshot),
            "needs_you": min(50, sections.flatMap(\.tiles).filter(\.needsYou).count),
            "on_cards": count(.cards), "others": count(.others), "idle": count(.idle)])
    }

    var body: some View {
        VStack(spacing: 0) {
            header
                .stalePicture(client.link)
            Divider()
            scrolled
        }
        .backgroundUnlessGlass(Theme.bg)
        .onAppear { if slot == .team { trackTeamShown() } }
        .onChange(of: slot) { _, now in if now == .team { trackTeamShown() } }
        // The pin never outlives the reason for it: gone when the view leaves
        // his tab, or the middle draws his chat itself.
        .onChange(of: chiefTabOpen) { _, now in
            if !now { teamChoice.chatHere = false }
        }
        .onChange(of: middleShowsChat) { _, now in
            if now { teamChoice.chatHere = false }
        }
    }

    /// The queue and the slot under the counts, in the column's one scroll.
    /// Both halves keep their place in the tree whatever arrives, so a
    /// half-typed message survives a question coming or going.
    private var scrolled: some View {
        GeometryReader { geometry in
            ScrollView(.vertical) {
                ChiefScrollLayout(viewport: geometry.size.height, fillsChat: slot == .chat) {
                    VStack(spacing: 0) {
                        if ChiefColumnRules.showsAsks(
                            count: client.snapshot.mission.chiefAsks.count,
                            chiefAsking: hasOwnQuestion) {
                            asks()
                            Divider()
                        }
                        // With an empty queue too: it is where he is said
                        // to have one.
                        ChiefHeldLine(held: client.snapshot.mission.chiefHeld,
                                      onShowNow: onShowNow)
                        if slot == .chat, middleShowsChief { showTeamBar }
                    }
                    VStack(spacing: 0) {
                        switch slot {
                        case .team:
                            team()
                                .frame(maxWidth: .infinity, alignment: .leading)
                        case .chat:
                            chat()
                                .frame(maxWidth: .infinity, maxHeight: .infinity)
                                .clipped()
                        }
                    }
                }
            }
            .scrollBounceBehavior(.basedOnSize)
        }
    }

    private var header: some View {
        let alert = ChiefColumnRules.headerAlerts(mood)
        let tint = alert ? Theme.needsYou : Theme.phosphor
        return Button(action: onOpenChief) {
            HStack(spacing: 10) {
                Image(systemName: ChiefAgent.railSymbol)
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundStyle(tint)
                    .frame(width: 30, height: 30)
                    .background(Circle().fill(tint.opacity(0.14)))
                VStack(alignment: .leading, spacing: 1) {
                    Text(ChiefAgent.title)
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(Theme.text)
                        .lineLimit(1)
                    // May take a second line in a narrow column, never a third.
                    Text(ChiefColumnRules.headline(mood))
                        .font(Theme.mono(10))
                        .foregroundStyle(alert ? Theme.needsYou : Theme.muted)
                        .lineLimit(2)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                // His corner office, live, beside his name: what he is
                // doing, drawn (`ChiefOffice.swift`).
                // In a narrow column his name wins over the drawing.
                if columnWidth >= ChiefColumnRules.officeFrom {
                    ChiefOfficeView(mood: mood)
                        .frame(width: ChiefColumnRules.officeWidth,
                               height: ChiefColumnRules.officeHeight)
                }
            }
            .padding(.horizontal, 14)
            .padding(.top, 10)
            .padding(.bottom, 6)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityLabel("\(ChiefAgent.title). \(ChiefColumnRules.headline(mood))")
        .accessibilityHint(ChiefAgent.openHint)
    }

    private var showTeamBar: some View {
        HStack {
            Button {
                PanelAnalytics.track("chief_team_pressed", ["target": "team_here"])
                teamChoice.chatHere = false
            } label: {
                Text(ChiefTeamRules.teamHereLink)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.accent)
            }
            .buttonStyle(.plain)
            .clickable()
            Spacer()
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 6)
    }
}
