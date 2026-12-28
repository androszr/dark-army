import SwiftUI

/// The verbs of one agent in one box: Stop, Delete, Rebuild, Low priority,
/// Local model, close, Hide, Open in terminal and Dismiss, each with its own
/// condition and its second press. Last on Summary and in the agent's chat;
/// on Card and Terminal only one that is armed shows, so the letters S, R and
/// W never arm something nobody can see.
struct AgentVerbBars: View {
    enum Place: Equatable {
        /// Summary: every verb that applies.
        case page
        /// The chat, where the message field already stops a turn: Stop only
        /// while it is armed.
        case chat
        /// Card and Terminal: an armed verb alone.
        case armed
    }

    let agent: Agent
    let category: Category
    let prompt: PermissionPrompt?
    @ObservedObject var actions: RowActions
    /// Presses only: the bars read the client's facts from `client.answerBars`.
    let client: DaemonClient
    let place: Place

    #if DEBUG
    /// How many times any box's `body` ran — the redraw tests' probe
    /// (`AgentTabChatRedrawTests`).
    @MainActor static var bodyEvaluations = 0
    #endif

    private static func stopped(_ category: Category) -> Bool {
        category == .waiting || category == .sleeping
    }

    /// Whether the page has any verb to draw, so an empty box is never drawn.
    @MainActor
    static func any(agent: Agent, category: Category, prompt: PermissionPrompt?,
                    client: DaemonClient) -> Bool {
        if agent.canStop || agent.canHide || agent.canReopen || agent.canDismiss
            || category == .abandoned { return true }
        if agent.rebuildOffered, client.answerBars.facts.canRebuild { return true }
        guard prompt == nil, stopped(category) else { return false }
        return agent.canLowPriority || agent.canSwitchLocal || agent.canClose
            || NoWorkWrapUpSlot.noWorkCard(board: client.boardFeed.board,
                                           sessionId: agent.sessionId) != nil
    }

    var body: some View {
        #if DEBUG
        let _ = Self.bodyEvaluations += 1
        #endif
        let id = agent.id
        let full = place != .armed
        let free = prompt == nil && Self.stopped(category)
        VStack(alignment: .leading, spacing: 8) {
            if agent.canStop, place == .page || actions.armedStop == id {
                StopBar(agent: agent, actions: actions, client: client)
            }
            if category == .abandoned, full || actions.armedRetire == id {
                DeleteBar(agent: agent, actions: actions, client: client)
            }
            if full, agent.rebuildOffered {
                RebuildBar(agent: agent, client: client, bar: client.answerBars)
            }
            if free, agent.canLowPriority, full || actions.armedLowPriority == id {
                LowPriorityBar(agent: agent, actions: actions, client: client)
            }
            if free, agent.canSwitchLocal, full || actions.armedSwitchLocal == id {
                SwitchLocalBar(agent: agent, actions: actions, client: client)
            }
            if free, full || actions.armedWrapUp == id {
                // A planning run that found nothing to plan ends on Delete
                // card & close terminal instead; every other stopped session
                // keeps the plain close.
                NoWorkWrapUpSlot(agent: agent, actions: actions, client: client)
            }
            if full, agent.canHide {
                plain(Verbs.hide.label, hint: "Hide this row until the session changes") {
                    actions.dismiss(agent, client: client)
                }
            }
            if full, agent.canReopen {
                plain(actions.reopening == id ? "Opening\u{2026}" : "Open in terminal",
                      hint: "Continue this session in a terminal inside Dark Army") {
                    actions.reopen(agent, client: client)
                }
                .disabled(actions.reopening != nil)
            }
            if full, agent.canDismiss {
                plain(Verbs.dismiss.label,
                      hint: "Clear this finished agent from the list until it runs again") {
                    actions.dismiss(agent, client: client)
                }
            }
        }
    }

    private func plain(_ title: String, hint: String,
                       action: @escaping () -> Void) -> some View {
        LookVerbButton(verb: LookVerb(id: title, title: title, role: .plain, action: action))
            .reportsKeyboardFocus()
            .accessibilityHint(hint)
    }
}

/// `CommAnswers`' own key (the clocks and meters are left out): the bars
/// observe `actions` and `client.answerBars` on their own.
extension AgentVerbBars: Equatable {
    static func == (l: AgentVerbBars, r: AgentVerbBars) -> Bool {
        CommAnswers.steady(l.agent) == CommAnswers.steady(r.agent)
            && l.category == r.category && l.prompt == r.prompt && l.place == r.place
            && ObjectIdentifier(l.actions) == ObjectIdentifier(r.actions)
            && ObjectIdentifier(l.client) == ObjectIdentifier(r.client)
    }
}

/// What the daemon says about answering this agent, where the question itself
/// does not say it already.
struct AgentAskNotes: View {
    let agent: Agent
    let ask: Ask?
    let prompt: PermissionPrompt?

    static func lines(agent: Agent, ask: Ask?, permission: Bool) -> [String] {
        var out: [String] = []
        if !agent.interactionNote.isEmpty, ask?.note != agent.interactionNote {
            out.append(agent.interactionNote)
        }
        if !agent.askNote.isEmpty, !permission { out.append(agent.askNote) }
        return out
    }

    var body: some View {
        ForEach(Self.lines(agent: agent, ask: ask, permission: prompt != nil), id: \.self) {
            Text($0)
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}

/// The one refusal of an agent's verbs, in the daemon's words, until the next
/// press or *Put away*. An answer's own refusal is drawn by its card.
struct AgentRefusal: View {
    let agent: Agent
    let ask: Ask?
    @ObservedObject var actions: RowActions
    @ObservedObject var presses: AskPresses = .shared

    private var words: String {
        let words = actions.refusal(for: agent)
        if let ask, case .refused(let said) = presses.state(of: ask), said == words { return "" }
        return words
    }

    var body: some View {
        if !words.isEmpty {
            HStack(spacing: 8) {
                LookRefused(words: words)
                LookVerbButton(verb: LookVerb(id: "putaway", title: "Put away", role: .quiet,
                                              action: { actions.putAway(agent) }))
            }
        }
    }
}
