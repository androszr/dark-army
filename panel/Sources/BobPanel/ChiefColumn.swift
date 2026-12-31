import SwiftUI

/// **The Chief Agent's column** (`docs/context-panel.md`): the window's right
/// side, opened per place (`ChiefColumnState`). From the top: who he is and
/// what he is doing, his own question while he asks one, the Queue | Chat
/// switch, then one side: the person's question queue or his chat. On his own
/// page the middle holds both, and the column is the list of agents
/// (`AgentsColumn`) alone. The toolbar's coral label lists what waits
/// elsewhere; the column does not.
///
/// The column only arranges what the panel hands it; every verb is the
/// panel's own. **His question is asked once**: above the switch, or on his
/// own page in the chat's dock or on the Queue side. His chat is mounted
/// once: here, or in the middle on his own page.
enum ChiefColumnRules {
    /// The head's second line: what he is doing, in words.
    static func headline(_ mood: ChiefBannerRules.Mood) -> String {
        switch mood {
        case .needsYou: return "Asking you"
        case .browsing: return "Browsing"
        case .working: return "Working"
        case .coffee: return "Having a coffee"
        case .offDuty: return "Off duty"
        }
    }

    /// His face's mark. While he asks the card under it is the column's one
    /// coral signal, so the head stays quiet.
    static func face(_ mood: ChiefBannerRules.Mood) -> LookFace.State {
        mood == .working || mood == .browsing ? .working : .quiet
    }

    /// Whether his question stands in the column: not on his own page, where
    /// the middle asks it.
    static func showsOwnQuestion(asking: Bool, onHisPage: Bool) -> Bool {
        asking && !onHisPage
    }

    /// Whether his chat's phase pill is drawn: not while he asks (the dock
    /// below is that signal).
    static func showsPhaseBar(_ phase: CommChat.Phase) -> Bool { phase != .needsYou }

    /// Every place in the column that says "something needs you"; the test
    /// pins it to one. While he asks it is his card, and the queue's count
    /// stays quiet.
    static func needsSignals(mood: ChiefBannerRules.Mood, chiefAsking: Bool,
                             asks: [ChiefAsk]) -> [String] {
        var out: [String] = []
        if face(mood) == .needsYou { out.append("head") }
        if chiefAsking { out.append("card") }
        if !chiefAsking, ChiefQueueRules.awakeCount(asks) > 0 { out.append("queue") }
        if chiefAsking, showsPhaseBar(.needsYou) { out.append("pill") }
        return out
    }
}

/// **Where the Chief Agent's chat is mounted** — one place at a time. The
/// middle column's Chief entry honours the Queue | Chat switch and the chat |
/// terminal switch like every Lead Agents tab. When the middle shows his chat,
/// the column's slot steps aside; when it shows his terminal, or anything
/// else, the column holds his chat. The two complement, never duplicate.
enum ChiefPlacement {
    /// What the middle draws of him.
    enum Middle: Equatable { case none, queue, chat, terminal }

    /// His tab is the one drawn: the chosen one is his, or his own page stands
    /// over a conversation that has closed. The one rule his page's switch, the
    /// toolbar and the column all read.
    @MainActor
    static func chiefSelected(at place: WindowPlace, chosen: String,
                              mission: MissionSection) -> Bool {
        if PanelView.conversationClosed(at: place, chosen: chosen, mission: mission) {
            return place == .chief
        }
        let tab = MissionTabRules.selection(chosen, tabs: mission.tabs)
        return mission.tabs.first { $0.id == tab }?.chief == true
    }

    static func middle(missionShown: Bool, chiefSelected: Bool, preference: Bool,
                       flipped: Bool, side: ChiefSide) -> Middle {
        guard middleShowsChief(missionShown: missionShown, chiefSelected: chiefSelected)
        else { return .none }
        if side == .queue { return .queue }
        return CommChat.showsChat(preference: preference, phone: false, flipped: flipped)
            ? .chat : .terminal
    }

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

    /// The `flipped` value that makes the middle draw a terminal, whatever
    /// the setting: "Answer in the terminal" means the terminal.
    static func flippedForTerminal(preference: Bool) -> Bool { preference }

    /// The `flipped` value that makes the middle draw the chat.
    static func flippedForChat(preference: Bool) -> Bool { !preference }
}

struct ChiefColumn<Asks: View, Chat: View, Agents: View>: View {
    @ObservedObject var client: DaemonClient
    /// Lead Agents' terminals are on screen (`ChiefPlacement.missionOnScreen`;
    /// the Chief tab may be the one showing).
    let missionShown: Bool
    let hasOwnQuestion: Bool
    let onOpenChief: () -> Void
    /// His raw terminal, nil while he is off duty.
    var onTerminal: (() -> Void)?
    var onHide: () -> Void = {}
    @ViewBuilder let asks: () -> Asks
    @ViewBuilder let chat: () -> Chat
    /// The list for the column's width, told what the middle draws of him.
    @ViewBuilder let agents: (CGFloat, ChiefPlacement.Middle) -> Agents
    /// **Show it to me now** on a question he still has.
    var onShowNow: (String) async -> String = { _ in "" }
    /// The window's place, for his page over a closed conversation.
    var place = WindowPlace.board
    @ObservedObject private var tabChoice = MissionTabChoice.shared

    private var mood: ChiefBannerRules.Mood { ChiefBannerRules.mood(in: client.snapshot) }

    private var middle: ChiefPlacement.Middle {
        ChiefPlacement.middle(
            missionShown: missionShown,
            chiefSelected: ChiefPlacement.chiefSelected(
                at: place, chosen: tabChoice.selected, mission: client.snapshot.mission),
            preference: client.context.settings.commChat,
            flipped: tabChoice.flipped,
            side: tabChoice.chiefSide)
    }

    var body: some View {
        VStack(spacing: 0) {
            // On his own page the toolbar names him and says what he does.
            if middle == .none {
                header
                    .stalePicture(client.link)
                Divider()
                sides
            } else {
                list
            }
        }
        .backgroundUnlessGlass(Theme.bg)
    }

    /// The list of agents beside his page, in one scroll of its own.
    private var list: some View {
        GeometryReader { geometry in
            ScrollView(.vertical) {
                agents(geometry.size.width, middle)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            .scrollBounceBehavior(.basedOnSize)
        }
    }

    /// His question, the switch and one side. The first two keep their place
    /// in the tree whichever side shows.
    private var sides: some View {
        GeometryReader { geometry in
            VStack(spacing: 0) {
                ChiefQuestionSlot(
                    client: client,
                    shows: ChiefColumnRules.showsOwnQuestion(asking: hasOwnQuestion,
                                                             onHisPage: false),
                    onOpen: onOpenChief, room: geometry.size.height / 2)
                ChiefSideSwitch(client: client, asking: hasOwnQuestion)
                    .stalePicture(client.link)
                Divider()
                if tabChoice.chiefSide == .queue {
                    ScrollView(.vertical) {
                        VStack(spacing: 0) {
                            asks()
                            // With an empty queue too: it is where he is
                            // said to have one.
                            ChiefHeldLine(held: client.snapshot.mission.chiefHeld,
                                          onShowNow: onShowNow)
                        }
                    }
                    .scrollBounceBehavior(.basedOnSize)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    chat()
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                        .clipped()
                }
            }
        }
    }

    private var header: some View {
        HStack(spacing: 6) {
            Button(action: onOpenChief) {
                HStack(spacing: 10) {
                    LookFace(slug: "chief", state: ChiefColumnRules.face(mood), size: 36)
                        .accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: 1) {
                        Text(ChiefAgent.role)
                            .lookFont(.strong)
                            .foregroundStyle(Look.text)
                            .lineLimit(1)
                        // May take a second line in a narrow column, never a third.
                        Text(ChiefColumnRules.headline(mood))
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .lineLimit(2)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .clickable()
            .accessibilityLabel("\(ChiefAgent.role). \(ChiefColumnRules.headline(mood))")
            .accessibilityHint(ChiefAgent.openHint)
            if let onTerminal {
                Button(action: onTerminal) { icon("arrow.up.forward.square") }
                    .buttonStyle(.plain)
                    .clickable()
                    .accessibilityLabel(Self.terminalWords)
            }
            Menu {
                Button("Open his conversation", action: onOpenChief)
                if let onTerminal { Button(Self.terminalWords, action: onTerminal) }
                Button("Hide this column (\(WindowCommands.glyph(.column)))", action: onHide)
            } label: { icon("ellipsis") }
                .menuStyle(.button)
                .buttonStyle(.plain)
                .menuIndicator(.hidden)
                .fixedSize()
                .clickable()
                .accessibilityLabel("More for the Chief Agent")
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
    }

    private static var terminalWords: String { "Jump to his terminal" }

    private func icon(_ symbol: String) -> some View {
        Image(systemName: symbol)
            .lookFont(.body)
            .foregroundStyle(Look.muted)
            .frame(width: 26, height: 26)
            .contentShape(Rectangle())
    }
}
