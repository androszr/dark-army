import SwiftUI

/// **The Chief Agent's column** (`plans/2026-12-21-chief-column-dashboard-map.md`):
/// the window's right side on every top view, in place of the Inbox / Agents /
/// Map / Chief tab strip. From the top: his face and mood, a one-line count of
/// the team, a short Needs you list (the inbox, its rows and presses
/// unchanged), the person's question queue, then his chat with
/// its fixed question dock and the composer with hold-to-talk filling the rest.
///
/// The column only arranges what the panel hands it; every verb is the
/// panel's own. **Each of his questions shows once, in his chat's dock**
/// (21 Dec 2026, after the first build drew it three times): the Needs you
/// section counts it and points at the dock in one line, never a copy; the
/// transcript keeps a one-line stub (`CommAskStub.line`). His chat is mounted
/// once: here, unless his conversation fills the middle column, in which case
/// the slot shows his team instead (`ChiefTeam.swift`) and a link brings his
/// chat back (`ChiefPlacement.slot`).
enum ChiefColumnRules {
    /// Needs you rows visible before the list scrolls: about four.
    static let needsMaxHeight: CGFloat = 232
    /// The question queue's cap, so the chat keeps the room: three lanes fit.
    static let asksMaxHeight: CGFloat = 220
    /// How long a jump to Needs you lights it.
    static let flashSeconds: Double = 1.4
    /// The corner-office scene, at the header's right beside his name: a
    /// low header (21 Dec 2026), the scene's own 96 × 28 shape.
    static let officeHeight: CGFloat = 48
    static let officeWidth: CGFloat = officeHeight * 96 / 28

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

    /// Whether the Needs you section is drawn as a list: only while the
    /// inbox holds something. His own question is never a row here — its
    /// words are in his dock.
    static func listsNeeds(count: Int) -> Bool { count > 0 }

    /// What the Needs you section draws (24 Dec 2026, after the person saw
    /// "needs you" three times in one column): the inbox's rows when it
    /// holds any; nothing at all while only his own question waits (the dock
    /// has it, the tally counts it); one quiet line when nothing waits.
    enum NeedsSection: Equatable { case list, hidden, nothing }
    static func needsSection(inbox: Int, chiefAsking: Bool) -> NeedsSection {
        if inbox > 0 { return .list }
        return chiefAsking ? .hidden : .nothing
    }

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
    static func needsSignals(mood: ChiefBannerRules.Mood, inbox: Int, chiefAsking: Bool,
                             tally: Int, delegateAsks: Int) -> [String] {
        var out: [String] = []
        if tally > 0 { out.append("tally") }
        if headerAlerts(mood) || headline(mood) == ChiefBannerRules.line(.needsYou) {
            out.append("header")
        }
        if needsSection(inbox: inbox, chiefAsking: chiefAsking) == .list { out.append("needs") }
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

    /// Whether his tab is the one the middle column shows (chat or terminal).
    static func middleShowsChief(missionShown: Bool, chiefSelected: Bool) -> Bool {
        missionShown && chiefSelected
    }

    /// What the column's lower slot holds: his chat or his team. His chat is
    /// never here while the middle draws it; over his terminal the team shows
    /// unless the person pinned his chat here.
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

struct ChiefColumn<Counts: View, Needs: View, Asks: View, Chat: View, Team: View>: View {
    @ObservedObject var client: DaemonClient
    /// What the inbox holds, the same number the brand bar draws.
    let inboxCount: Int
    /// The Terminals view is open on Lead Agents (its Chief tab may be the
    /// one showing).
    let missionShown: Bool
    /// Bumped by a jump to Needs you (the bar's status tally, a banner tap):
    /// the section lights for a moment.
    let flash: Int
    let hasOwnQuestion: Bool
    let onOpenChief: () -> Void
    @ViewBuilder let counts: () -> Counts
    @ViewBuilder let needs: () -> Needs
    @ViewBuilder let asks: () -> Asks
    @ViewBuilder let chat: () -> Chat
    @ViewBuilder let team: () -> Team

    @State private var lit = false
    @ObservedObject private var tabChoice = MissionTabChoice.shared
    @ObservedObject private var teamChoice = ChiefTeamChoice.shared
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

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

    private var slot: ChiefPlacement.Slot {
        ChiefPlacement.slot(middleShowsChief: middleShowsChief,
                            middleShowsChat: middleShowsChat,
                            chatPinnedHere: teamChoice.chatHere)
    }

    /// Tell the daemon-side count the team slot turned on, once per turn.
    private func trackTeamShown() {
        let snapshot = client.snapshot
        let under = ChiefTeamRules.underWay(chain: snapshot.mission.chiefChain,
                                            cards: snapshot.board.cards)
        PanelAnalytics.track("chief_team_shown", [
            "middle": middleShowsChat ? "chat" : "terminal",
            "waiting": ChiefTeamRules.anyWaiting(snapshot: snapshot),
            "under_way": min(50, under.cards.count + under.more)])
    }

    var body: some View {
        VStack(spacing: 0) {
            header
            counts()
            Divider()
            needsSection
            if ChiefColumnRules.showsAsks(count: client.snapshot.mission.chiefAsks.count,
                                          chiefAsking: hasOwnQuestion) {
                // Clipped: a capped frame does not clip in SwiftUI, and the
                // first build's taller card drew over Needs you and the chat.
                asks()
                    .frame(maxHeight: ChiefColumnRules.asksMaxHeight)
                    .clipped()
                Divider()
            }
            switch slot {
            case .team:
                team()
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .clipped()
            case .chat:
                if middleShowsChief { showTeamBar }
                chat()
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .clipped()
            }
        }
        .backgroundUnlessGlass(Theme.bg)
        .onChange(of: flash) { _, _ in light() }
        .onAppear { if slot == .team { trackTeamShown() } }
        .onChange(of: slot) { _, now in if now == .team { trackTeamShown() } }
        // The pin never outlives the reason for it: gone when the middle
        // stops showing him, or draws his chat itself.
        .onChange(of: middleShowsChief) { _, now in
            if !now { teamChoice.chatHere = false }
        }
        .onChange(of: middleShowsChat) { _, now in
            if now { teamChoice.chatHere = false }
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
                ChiefOfficeView(mood: mood)
                    .frame(width: ChiefColumnRules.officeWidth,
                           height: ChiefColumnRules.officeHeight)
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

    @ViewBuilder
    private var needsSection: some View {
        switch ChiefColumnRules.needsSection(inbox: inboxCount, chiefAsking: hasOwnQuestion) {
        case .hidden:
            EmptyView()
        case .list, .nothing:
            VStack(alignment: .leading, spacing: 0) {
                HStack(spacing: 6) {
                    Text("NEEDS YOU")
                        .font(Theme.mono(10, weight: .semibold))
                        .tracking(0.8)
                        .foregroundStyle(inboxCount > 0 ? Theme.needsYou : Theme.faint)
                    if inboxCount > 0 {
                        Text("\(inboxCount)")
                            .font(Theme.mono(10, weight: .semibold))
                            .foregroundStyle(Theme.needsYou)
                    }
                    Spacer()
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 6)
                if inboxCount > 0 {
                    needs()
                        .frame(maxHeight: ChiefColumnRules.needsMaxHeight)
                        .clipped()
                } else {
                    Text("Nothing needs you.")
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.dim)
                        .padding(.horizontal, 14)
                        .padding(.bottom, 8)
                }
                Divider()
            }
            .background(lit ? Theme.needsYou.opacity(0.12) : Color.clear)
        }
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

    private func light() {
        Motion.animate(.easeOut(duration: 0.2), reduced: reduceMotion) { lit = true }
        Task { @MainActor in
            try? await Task.sleep(for: .seconds(ChiefColumnRules.flashSeconds))
            Motion.animate(.easeOut(duration: 0.4), reduced: reduceMotion) { lit = false }
        }
    }
}
