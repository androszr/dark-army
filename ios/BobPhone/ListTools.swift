import SwiftUI

/// The `>` search line of the lists that are not the Board — Fleet, Needs
/// you, Terminals, Worktrees and Review runs — drawn like `BoardView`'s own:
/// a field well under the prompt, the keyboard's Search key puts the
/// keyboard away, and one control that says DONE over an empty query and
/// CLEAR over a typed one. The rule it feeds is `ListSearch`.
struct ListSearchLine: View {
    @Binding var query: String
    /// What the line searches, for VoiceOver ("Search the fleet").
    let label: String
    let hint: String
    @FocusState private var focused: Bool

    var body: some View {
        HStack(spacing: 8) {
            Text(">")
                .font(Theme.mono(12, weight: .medium))
                .foregroundStyle(Theme.phosphor)
            TextField("", text: $query,
                      prompt: Text(ListSearch.placeholder).foregroundStyle(Theme.faint))
                .font(Theme.mono(12))
                .foregroundStyle(Theme.phosphorBright)
                .textFieldStyle(.plain)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .submitLabel(.search)
                .onSubmit { focused = false }
                .focused($focused)
                .accessibilityLabel(label)
                .accessibilityHint(hint)
            if focused || !query.isEmpty {
                DecryptButton(query.isEmpty ? "× DONE" : "× CLEAR") {
                    query = ""
                    focused = false
                }
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.phosphor)
                    .frame(minWidth: 44, minHeight: 44)
                    .contentShape(Rectangle())
                    .buttonStyle(.plain)
                    .accessibilityLabel(query.isEmpty ? "Hide the keyboard"
                                                      : "Clear the search")
            }
        }
        .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
        .padding(.horizontal, 12)
        .fieldWell(focused: focused, glass: true, onTap: { focused = true })
        .padding(.horizontal, 12)
    }
}

/// The one RETRY under a failure sentence on a read screen: a deliberate
/// press, at the 44pt floor, that asks the same read again. Not an acting
/// verb — it changes nothing on the Mac — so it does not arm.
struct RetryButton: View {
    let action: () -> Void

    var body: some View {
        DecryptButton(action: { PhoneAnalytics.shared.retryPressed(); action() }) {
            Text("Retry")
                .font(Theme.mono(12, weight: .semibold))
                .foregroundStyle(Theme.phosphor)
                .frame(minWidth: 44, minHeight: 44, alignment: .leading)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Retry")
        .accessibilityHint("Asks the Mac for this list again")
    }
}

/// Row actions without opening the row, for an agent's row on Fleet: the
/// trailing swipe Needs you offers (Close terminal, More) and the long-press
/// menu (Open, Open card, then the row's own verbs).
///
/// **The same path as Needs you**, not a fork: the verbs are
/// `InboxAgentVerb.offered(for:)` — each gated on the agent's own `can_*`
/// flag — and a press is queued through `client.enqueue` under the agent,
/// exactly as `NeedsYouView.press` does. And the same two presses: the swipe
/// or menu item only *arms* (it opens the confirmation dialog naming the
/// verb); the dialog's button is the second, deliberate press that sends.
struct AgentRowActions: ViewModifier {
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @ObservedObject var client: PhoneClient
    let agent: Agent
    let category: Category
    let card: BoardCard?
    /// The trailing swipe is Fleet's; a screen that wants only the long-press
    /// menu passes false.
    var swipe = true
    /// What Open does; nil opens the agent's sheet.
    var onOpen: (() -> Void)?

    init(client: PhoneClient, agent: Agent, category: Category,
         card: BoardCard?, swipe: Bool = true, onOpen: (() -> Void)? = nil) {
        self.onOpen = onOpen
        self.client = client
        self.agent = agent
        self.category = category
        self.card = card
        self.swipe = swipe
    }

    /// The verb waiting on its confirming press.
    @State private var pending: InboxAgentVerb?
    /// The swipe's More: the verbs other than Close, in a dialog.
    @State private var moreOpen = false

    private var verbs: [InboxAgentVerb] {
        InboxAgentVerb.offered(
            for: agent, wrapUpWritable: client.snapshot.board.parityVerbsWritable)
    }
    private var closes: Bool { verbs.contains(.close) }
    private var dismisses: Bool { verbs.contains(.dismissFinished) }
    private var others: [InboxAgentVerb] {
        verbs.filter { $0 != .close && $0 != .dismissFinished }
    }

    func body(content: Content) -> some View {
        content
            .swipeActions(edge: .trailing, allowsFullSwipe: false) {
                if swipe && closes {
                    DecryptButton(action: { pending = .close }) {
                        Label(Verbs.closeTerminal.label, systemImage: "xmark.square")
                    }
                    .tint(SwipeInk.close)
                }
                if swipe && dismisses {
                    // One press, no arm: the word table's rule for Dismiss.
                    DecryptButton(action: { press(.dismissFinished) }) {
                        Label(Verbs.dismiss.label, systemImage: "xmark.circle")
                    }
                    .tint(SwipeInk.dismiss)
                }
                if swipe && !others.isEmpty {
                    DecryptButton(action: { moreOpen = true }) {
                        Label("More", systemImage: "ellipsis")
                    }
                    .tint(SwipeInk.more)
                }
            }
            .contextMenu {
                DecryptButton("Open") {
                    if let onOpen { onOpen() } else { sheets.show(.agent(agent, category)) }
                }
                if let card {
                    DecryptButton("Open card") { sheets.show(.card(card)) }
                }
                ForEach(verbs) { verb in
                    DecryptButton(verb.label, role: verb.destructive ? .destructive : nil) {
                        if verb == .dismissFinished { press(.dismissFinished) } else { pending = verb }
                    }
                }
            }
            .accessibilityActions {
                if swipe && closes {
                    DecryptButton(InboxAgentVerb.close.label) { pending = .close }
                }
                if swipe && dismisses {
                    DecryptButton(InboxAgentVerb.dismissFinished.label) { press(.dismissFinished) }
                }
                if swipe && !others.isEmpty {
                    DecryptButton("More actions") { moreOpen = true }
                }
                if let card {
                    DecryptButton("Open card") { sheets.show(.card(card)) }
                }
            }
            .confirmationDialog(
                pending.map { title(for: $0) } ?? "",
                isPresented: Binding(get: { pending != nil },
                                     set: { if !$0 { pending = nil } }),
                titleVisibility: .visible,
                presenting: pending
            ) { verb in
                DecryptButton(verb.label, role: verb.destructive ? .destructive : nil) {
                    press(verb)
                }
                DecryptButton("Cancel", role: .cancel) {}
            }
            .confirmationDialog(
                "More for \(label)",
                isPresented: $moreOpen,
                titleVisibility: .visible
            ) {
                ForEach(others) { verb in
                    DecryptButton(verb.label, role: verb.destructive ? .destructive : nil) {
                        // One confirmation rule (UI audit B2): Stop and Wrap
                        // up cannot be taken back, so picking one here asks
                        // its own question (the dialog above) once this one
                        // has gone; Hide and Low priority send at once.
                        if verb.destructive {
                            Task { @MainActor in
                                try? await Task.sleep(nanoseconds: 350_000_000)
                                pending = verb
                            }
                        } else {
                            press(verb)
                        }
                    }
                }
                DecryptButton("Cancel", role: .cancel) {}
            }
    }

    private var label: String {
        agent.nickname.isEmpty ? String(agent.sessionId.prefix(6)) : agent.nickname
    }

    private func title(for verb: InboxAgentVerb) -> String {
        verb == .close ? (Verbs.closeTerminal.noUndo ?? verb.label)
            : verb == .wrapUp ? PhoneWrapUp.question(label)
                       : "\(verb.label) \(label)?"
    }

    private func press(_ verb: InboxAgentVerb) {
        Task {
            _ = await client.enqueue(
                action: verb.action, fields: verb.fields(session: agent.sessionId),
                scope: agent.sessionId)
        }
    }
}

extension View {
    func agentRowActions(client: PhoneClient, agent: Agent, category: Category,
                         card: BoardCard?) -> some View {
        modifier(AgentRowActions(client: client, agent: agent,
                                 category: category, card: card))
    }
}
