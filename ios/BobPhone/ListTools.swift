import SwiftUI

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

/// An agent's row actions on the Agents list: the trailing swipe (Close
/// terminal or Dismiss, and More) and the long-press menu (Chat, Open its
/// card, Show the terminal, then the verbs). **One list** for both, in
/// `InboxAgentVerb.menuOrder`, each verb gated on the agent's own `can_*`
/// flag; a final one ends in "…" and asks once. Every press goes through
/// `AgentPresses`, which holds, asks, sends and keeps the refusal.
struct AgentRowActions: ViewModifier {
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @ObservedObject var client: PhoneClient
    let agent: Agent
    let category: Category
    let card: BoardCard?
    /// What the menu lifts off the page while it is open.
    let row: AgentRow
    let name: String
    /// A verb that cannot be taken back, to be asked.
    let ask: (LookAsk) -> Void
    /// The menu opened or closed: the row is held still meanwhile.
    let menuShown: (Bool) -> Void

    /// The swipe's More: the verbs in a dialog.
    @State private var moreOpen = false

    /// The one list the menu, the swipe's More and VoiceOver draw.
    static func list(for agent: Agent, wrapUpWritable: Bool) -> [InboxAgentVerb] {
        let offered = InboxAgentVerb.offered(for: agent, wrapUpWritable: wrapUpWritable)
        return InboxAgentVerb.menuOrder.filter { offered.contains($0) }
    }

    private var verbs: [InboxAgentVerb] {
        Self.list(for: agent, wrapUpWritable: client.snapshot.board.parityVerbsWritable)
    }
    private var closes: Bool { verbs.contains(.close) }
    private var dismisses: Bool { verbs.contains(.dismissFinished) }
    /// The raw screen exists only for a terminal Dark Army hosts.
    private var hasTerminal: Bool {
        agent.ownTerminal && client.snapshot.board.terminalSupported
    }

    func body(content: Content) -> some View {
        content
            .swipeActions(edge: .trailing, allowsFullSwipe: false) {
                if closes {
                    DecryptButton(action: { choose(.close) }) {
                        Label(Verbs.closeTerminal.label, systemImage: "xmark.square")
                    }
                    .tint(SwipeInk.close)
                } else if dismisses {
                    DecryptButton(action: { choose(.dismissFinished) }) {
                        Label(Verbs.dismiss.label, systemImage: "xmark.circle")
                    }
                    .tint(SwipeInk.dismiss)
                }
                if !verbs.isEmpty {
                    DecryptButton(action: { moreOpen = true }) {
                        Label("More", systemImage: "ellipsis")
                    }
                    .tint(SwipeInk.more)
                }
            }
            .contextMenu {
                DecryptButton(action: { openChat() }) {
                    Label("Chat", systemImage: "text.bubble")
                }
                if let card {
                    DecryptButton(action: { sheets.show(.card(card)) }) {
                        Label("Open its card", systemImage: "rectangle.stack")
                    }
                }
                if hasTerminal {
                    DecryptButton(action: { openTerminal() }) {
                        Label("Show the terminal", systemImage: "terminal")
                    }
                }
                if !verbs.isEmpty { Divider() }
                ForEach(verbs) { verb in
                    DecryptButton(role: verb.destructive ? .destructive : nil,
                                  action: { choose(verb) }) {
                        Label(AgentRowActions.words(verb), systemImage: AgentRowActions.symbol(verb))
                    }
                }
            } preview: {
                row
                    .padding(.horizontal, Look.Size.edge)
                    .frame(minWidth: 300)
                    .background(Look.card)
                    .onAppear { menuShown(true) }
                    .onDisappear { menuShown(false) }
            }
            .accessibilityActions {
                ForEach(verbs) { verb in
                    DecryptButton(AgentRowActions.words(verb)) { choose(verb) }
                }
                if let card {
                    DecryptButton("Open its card") { sheets.show(.card(card)) }
                }
            }
            // The swipe's dialog holds the row still as the menu does.
            .onChange(of: moreOpen) { _, open in
                if open { menuShown(true) }
            }
            .confirmationDialog("More for \(name)", isPresented: $moreOpen,
                                titleVisibility: .visible) {
                ForEach(verbs) { verb in
                    DecryptButton(AgentRowActions.words(verb),
                                  role: verb.destructive ? .destructive : nil) {
                        // The question stands after this dialog has gone.
                        choose(verb, after: 350_000_000)
                    }
                }
                DecryptButton("Cancel", role: .cancel) { menuShown(false) }
            }
    }

    static func words(_ verb: InboxAgentVerb) -> String {
        verb.destructive ? verb.label + "…" : verb.label
    }

    static func symbol(_ verb: InboxAgentVerb) -> String {
        switch verb {
        case .hide: return "eye.slash"
        case .lowPriority: return "arrow.down.circle"
        case .wrapUp: return "pause"
        case .switchLocal: return "desktopcomputer"
        case .close: return "xmark.square"
        case .stop: return "xmark.circle.fill"
        case .dismissFinished: return "xmark.circle"
        }
    }

    private func openChat() {
        TerminalSwitcher.open(agent, category: category, sheets: sheets)
    }

    /// The agent's sheet on its raw screen.
    private func openTerminal() {
        sheets.show(.agent(agent, category))
        sheets.topState?.opensFromMemory = false
        sheets.topState?.agentScreen = .terminal
    }

    private func choose(_ verb: InboxAgentVerb, after delay: UInt64 = 0) {
        let session = agent.sessionId
        Task { @MainActor in
            if delay > 0 { try? await Task.sleep(nanoseconds: delay) }
            if let question = await AgentPresses.shared.press(verb, session: session, name: name,
                                                              client: client) {
                ask(question)
            }
            // A choice closes the menu; the Undo or the question has its own
            // hold by now, and a preview that never disappeared lets go here.
            menuShown(false)
        }
    }
}

extension View {
    func agentRowActions(client: PhoneClient, agent: Agent, category: Category,
                         card: BoardCard?, row: AgentRow, name: String,
                         ask: @escaping (LookAsk) -> Void,
                         menuShown: @escaping (Bool) -> Void) -> some View {
        modifier(AgentRowActions(client: client, agent: agent, category: category,
                                 card: card, row: row, name: name, ask: ask,
                                 menuShown: menuShown))
    }
}
