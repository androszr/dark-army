import SwiftUI

/// **The Chief Agent's column** (`docs/context-panel.md`): the window's right
/// side, opened per place (`ChiefColumnState`). From the top: who he is and
/// what he is doing, his own question while he asks one, the person's
/// question queue, then his chat filling the rest; on his own page the list of
/// agents (`AgentsColumn`) in place of the head and the chat. One scroll
/// moves all of it (`plans/2026-12-22-queue-shares-one-scroll.md`). The
/// toolbar's coral label lists what waits elsewhere; the column does not.
///
/// The column only arranges what the panel hands it; every verb is the
/// panel's own. **His question is asked once**: here, with the chat's dock
/// away, or in the dock where the middle draws his chat. His chat is mounted
/// once: here, or in the middle on his own page.
enum ChiefColumnRules {
    /// The height his chat keeps under a long queue; the column scrolls
    /// rather than squeeze it.
    static let chatMinHeight: CGFloat = 360
    /// His chat's height: what the queue leaves of the
    /// viewport, never under the minimum — or the whole viewport when that
    /// is shorter still.
    static func chatHeight(viewport: CGFloat, queue: CGFloat) -> CGFloat {
        max(min(chatMinHeight, viewport), viewport - queue)
    }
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

    /// Whether his question stands in the column: not where the middle draws
    /// his chat, whose dock asks it there.
    static func showsOwnQuestion(asking: Bool, middleShowsChat: Bool) -> Bool {
        asking && !middleShowsChat
    }

    /// Whether his chat's phase pill is drawn: not while he asks (the dock
    /// below is that signal).
    static func showsPhaseBar(_ phase: CommChat.Phase) -> Bool { phase != .needsYou }

    /// Every place in the column that says "something needs you" while he
    /// asks; the test pins it to one. The queue is folded behind his question.
    static func needsSignals(mood: ChiefBannerRules.Mood, chiefAsking: Bool,
                             asks: [ChiefAsk]) -> [String] {
        var out: [String] = []
        if face(mood) == .needsYou { out.append("head") }
        if chiefAsking { out.append("card") }
        if !ChiefQueueRules.folds(asks, behindHis: chiefAsking),
           ChiefQueueRules.queueIsUrgent(asks) { out.append("queue") }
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

/// The column's scrolled content: the queue's part at its natural height,
/// then the list of agents at its own height, or his chat at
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
    /// The list for the column's width; true while the middle draws his chat.
    @ViewBuilder let agents: (CGFloat, Bool) -> Agents
    /// **Show it to me now** on a question he still has.
    var onShowNow: (String) async -> String = { _ in "" }
    @ObservedObject private var tabChoice = MissionTabChoice.shared
    @ObservedObject private var presses = AskPresses.shared

    private var mood: ChiefBannerRules.Mood { ChiefBannerRules.mood(in: client.snapshot) }

    private var middleShowsChat: Bool {
        ChiefPlacement.middleShowsChat(
            missionShown: missionShown,
            chiefSelected: tabChoice.extra(in: client.snapshot.mission)?.chief == true,
            preference: client.context.settings.commChat,
            flipped: tabChoice.flipped)
    }

    /// His own page: his chat or his terminal in the middle.
    private var middleShowsChief: Bool {
        ChiefPlacement.middleShowsChief(
            missionShown: missionShown,
            chiefSelected: tabChoice.extra(in: client.snapshot.mission)?.chief == true)
    }

    var body: some View {
        VStack(spacing: 0) {
            // On his own page the toolbar names him and says what he does.
            if !middleShowsChief {
                header
                    .stalePicture(client.link)
                Divider()
            }
            scrolled
        }
        .backgroundUnlessGlass(Theme.bg)
        .onAppear { presses.showing(.queue, true) }
        .onDisappear { presses.showing(.queue, false) }
    }

    /// The queue, then the list or his chat, in the column's one scroll.
    /// Both halves keep their place in the tree whatever arrives, so a
    /// half-typed message survives a question coming or going.
    private var scrolled: some View {
        GeometryReader { geometry in
            ScrollView(.vertical) {
                ChiefScrollLayout(viewport: geometry.size.height, fillsChat: !middleShowsChief) {
                    VStack(spacing: 0) {
                        if ChiefColumnRules.showsOwnQuestion(
                            asking: hasOwnQuestion, middleShowsChat: middleShowsChat) {
                            ChiefOwnQuestion(client: client, onOpen: onOpenChief)
                        }
                        // An answer of his that its question did not wait for.
                        ForEach(leftBehind) { ask in
                            AskCard(ask: ask, from: .queue, live: false)
                                .padding(.horizontal, 12)
                                .padding(.top, 12)
                        }
                        asks()
                        // With an empty queue too: it is where he is said
                        // to have one.
                        ChiefHeldLine(held: client.snapshot.mission.chiefHeld,
                                      onShowNow: onShowNow)
                    }
                    VStack(spacing: 0) {
                        if middleShowsChief {
                            agents(geometry.size.width, middleShowsChat)
                                .frame(maxWidth: .infinity, alignment: .leading)
                        } else {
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

    /// Answers given to his own question that is no longer the one asked.
    private var leftBehind: [Ask] {
        let now = ChiefOwnQuestionRules.ask(in: client.snapshot).map { [$0.id] } ?? []
        return presses.kept(besides: Set(now), inQueue: true).filter {
            if case .queue = $0.id { return false } else { return true }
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
