import SwiftUI

/// An open agent's name, state, tabs and buttons, in one of two places: the
/// window's toolbar where the page is the agent's own and wide enough, else
/// one row on top of the agent's half (beside the Board, on the Terminals
/// page, in a narrow window). Both are filled from here.
enum AgentPaneBar {
    /// Under this width the toolbar has no room for the tabs.
    static let toolbarFits: CGFloat = 1_000

    static func name(_ agent: Agent) -> String {
        agent.nickname.isEmpty ? String(agent.sessionId.prefix(8)) : agent.nickname
    }

    /// The card's title, or else the agent's name.
    static func title(_ agent: Agent, card: BoardCard?) -> String {
        let bound = AgentDetailHeader.cardLine(card: card, sessionId: agent.sessionId)
        let title = bound.isEmpty
            ? agent.cardTitle.trimmingCharacters(in: .whitespacesAndNewlines) : bound
        return title.isEmpty ? name(agent) : title
    }

    static func whereabouts(_ agent: Agent) -> TerminalWhereabouts {
        TerminalWhereabouts.of(originBy: agent.originBy, hosted: agent.ownTerminal,
                               tabGone: agent.tabGone, terminalApp: agent.terminalApp)
    }

    /// "Cipher · pocket-weather · runs in its own terminal": the words that
    /// stand still. `AgentStateLine` follows with the ones that move.
    static func detail(_ agent: Agent, card: BoardCard?) -> String {
        var parts: [String] = []
        if title(agent, card: card) != name(agent) { parts.append(name(agent)) }
        parts.append(agent.project)
        if !agent.ownTerminal || agent.tabGone { parts.append(whereabouts(agent).label) }
        return parts.filter { !$0.isEmpty }.joined(separator: " · ")
    }

    /// The state in plain words, the wait counted for one that waits, and the
    /// time left only where the board has an estimate.
    static func state(_ agent: Agent, category: Category, estimate: RunEstimate.Estimate?,
                      asOf: Double, now: Double) -> String {
        var parts: [String] = []
        switch category {
        case .waiting:
            parts.append("Waiting for you")
            let waited = AgentFacts.aged(agent.idleSeconds, asOf: asOf, now: now)
            if agent.idleSeconds > 0, waited >= 60 {
                parts.append(AskRules.waited(since: now - waited, now: now))
            }
        case .running:
            parts.append("Working")
            if let estimate {
                parts.append(RunEstimate.timeLeft(estimate)
                    .replacingOccurrences(of: "~", with: "about "))
            }
        case .sleeping: parts.append("Idle")
        case .finished: parts.append("Finished")
        case .abandoned: parts.append(category.title)
        }
        return parts.filter { !$0.isEmpty }.joined(separator: " · ")
    }

    static func tabs(_ agent: Agent, carded: Bool) -> [DetailTab] {
        DetailTab.tabs(hosted: agent.ownTerminal, carded: carded, readable: readable(agent))
    }

    static func readable(_ agent: Agent) -> Bool {
        // An agent that can only be written to through Dark Army keeps its chat.
        agent.channel
            || DetailTab.readable(hosted: agent.ownTerminal, provider: agent.provider)
    }

    static func intent(_ tab: DetailTab) -> TriageIntent {
        switch tab {
        case .summary: return .showSummary
        case .card: return .showCard
        case .chat: return .showChat
        case .terminal: return .showTerminal
        }
    }

    static func tab(_ intent: TriageIntent) -> DetailTab? {
        DetailTab.allCases.first { self.intent($0) == intent }
    }

    /// The chord that shows `tab`, from the key monitor's own list.
    static func shortcut(_ tab: DetailTab) -> String {
        TriageKeys.detailChords.first { $0.intent == intent(tab) }?.glyph ?? ""
    }

    /// The card and the jump, each absent with nothing to open.
    static func buttons(_ agent: Agent, onShowCard: (() -> Void)?,
                        onJump: @escaping () -> Void) -> [LookBarButton] {
        var out: [LookBarButton] = []
        if let onShowCard {
            out.append(LookBarButton(id: "card", symbol: "rectangle.stack",
                                     label: "Open this agent's card", action: onShowCard))
        }
        if agent.canJump, !agent.ownTerminal {
            out.append(LookBarButton(id: "jump", symbol: "arrow.up.forward.square",
                                     label: "Jump to its terminal", action: onJump))
        }
        return out
    }
}

/// The state mark and words that follow the detail, on the panel's own clock.
struct AgentStateLine: View {
    let agent: Agent
    let category: Category
    let estimate: RunEstimate.Estimate?
    var asOf: Double = 0
    var ticking = true

    var body: some View {
        if ticking, category == .waiting {
            TimelineView(.periodic(from: .now, by: 30)) { line($0.date) }
        } else {
            line(Date())
        }
    }

    private func line(_ now: Date) -> some View {
        HStack(spacing: 4) {
            Text("·").foregroundStyle(Look.muted)
            StateMarkView(mark: AgentStateMark(bucket: category.rawValue,
                                               waitingReason: agent.waitingReason), size: 11)
            Text(AgentPaneBar.state(agent, category: category, estimate: estimate,
                                    asOf: asOf, now: now.timeIntervalSince1970))
                .foregroundStyle(category == .waiting ? Look.needsYou : Look.muted)
        }
        .lookFont(.fine)
        .accessibilityElement(children: .combine)
    }
}

/// The tabs with each one's key on its hover text. One tab draws nothing.
struct AgentTabs: View {
    let tabs: [DetailTab]
    @Binding var tab: DetailTab

    var body: some View {
        if tabs.count > 1 {
            LookSegments(items: tabs.map { ($0.rawValue, $0.title) },
                         choice: Binding(get: { tab.rawValue },
                                         set: { tab = DetailTab(rawValue: $0) ?? .summary }),
                         hints: Self.hints(tabs))
        }
    }

    /// The tab `memory` holds for `agent`; written only for one on offer.
    @MainActor
    static func choice(_ agent: Agent, tabs: [DetailTab],
                       memory: DetailMemory) -> Binding<String> {
        Binding(get: {
            let kept = memory.place(for: agent.sessionId).tab
            return (tabs.contains(kept) ? kept : .summary).rawValue
        }, set: {
            guard let tab = DetailTab(rawValue: $0), tabs.contains(tab) else { return }
            CommFocusGesture.arm()
            memory.setTab(tab, for: agent.sessionId)
        })
    }

    static func hints(_ tabs: [DetailTab]) -> [String: String] {
        Dictionary(uniqueKeysWithValues: tabs.map {
            ($0.rawValue, "\($0.title) — \(AgentPaneBar.shortcut($0))")
        })
    }
}

/// The toolbar over an open agent follows its tab; the window does not
/// observe the memory, so a tab press redraws no more than this.
struct DetailWatch<Content: View>: View {
    @ObservedObject var memory: DetailMemory
    @ViewBuilder var content: () -> Content

    var body: some View { content() }
}

/// The same tabs and buttons in one row on the page, with the way back, and
/// the title too where the toolbar belongs to another page.
struct AgentPaneRow: View {
    let agent: Agent
    let category: Category
    let card: BoardCard?
    let estimate: RunEstimate.Estimate?
    var asOf: Double = 0
    var ticking = true
    let titled: Bool
    let backTitle: String
    @Binding var tab: DetailTab
    var onBack: () -> Void = {}
    var onShowCard: (() -> Void)?
    var onJump: () -> Void = {}

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                if titled {
                    LookBarGroup([LookBarButton(id: "back", symbol: "chevron.left",
                                                label: "Back to \(backTitle)", action: onBack)])
                    VStack(alignment: .leading, spacing: 0) {
                        Text(AgentPaneBar.title(agent, card: card))
                            .lookFont(.strong, .bold)
                            .foregroundStyle(Look.text)
                            .accessibilityAddTraits(.isHeader)
                            .help(AgentPaneBar.title(agent, card: card))
                        HStack(spacing: 4) {
                            Text(AgentPaneBar.detail(agent, card: card))
                                .lookFont(.fine)
                                .foregroundStyle(Look.muted)
                            AgentStateLine(agent: agent, category: category, estimate: estimate,
                                           asOf: asOf, ticking: ticking)
                                .fixedSize()
                        }
                    }
                    .lineLimit(1)
                    Spacer(minLength: 0)
                } else {
                    tabs
                    Spacer(minLength: 0)
                }
                let buttons = AgentPaneBar.buttons(agent, onShowCard: onShowCard, onJump: onJump)
                if !buttons.isEmpty { LookBarGroup(buttons) }
            }
            if titled { tabs }
        }
        .padding(.horizontal, Look.Size.gap)
        .padding(.vertical, 6)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var tabs: some View {
        AgentTabs(tabs: AgentPaneBar.tabs(agent, carded: card != nil), tab: $tab)
    }
}
