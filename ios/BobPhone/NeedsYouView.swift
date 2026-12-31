import SwiftUI
import UIKit

/// A tab root pushes the project screen itself. Under the Menu nothing below
/// Needs you can, so Needs you pushes from its own page.
private struct MenuProjectPush: ViewModifier {
    let active: Bool
    let client: PhoneClient
    @EnvironmentObject private var choice: PhoneProjectChoice

    func body(content: Content) -> some View {
        if active {
            content.navigationDestination(item: choice.binding(for: .menu)) { name in
                ProjectScreen(client: client, name: name)
            }
        } else {
            content
        }
    }
}

/// One decision list: the Mac Inbox's three kinds, projected by
/// `PhoneInbox`, every ask answered where it is read
/// (`docs/phone-contract.md`, *One decision list*).
///
/// Classification lives in that reducer and the order is
/// `client.decisionItems`: one entry per row, no headings. A question or a
/// permission is its `AskCard`, pressed through `AskPress` with its five
/// seconds of Undo; everything else is a row that opens its page through
/// `PhoneInboxRoute`, never a second presenter. Swipe hides an entry until
/// it changes (held behind one Undo for all of them), and a verb that cannot
/// be taken back asks once first.
struct NeedsYouView: View {
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @EnvironmentObject private var projectChoice: PhoneProjectChoice
    @Environment(\.dismiss) private var dismiss
    @ObservedObject var client: PhoneClient
    /// The page showing this list: a paused project's screen is pushed there.
    var page: PhoneTab = .dashboard
    @ObservedObject private var press = AskPress.shared
    /// Allow and Deny, held behind Undo, keyed by request id.
    @ObservedObject private var verdicts = VerdictHold.shared
    /// A refused row verb, in the Mac's words, under the row it was about.
    @State private var notes: [String: String] = [:]
    /// The one question asked before a verb that cannot be taken back.
    @State private var ask: LookAsk?
    /// Quick decisions is pushed on this tab's stack.
    @State private var quickOpen = false
    /// The last reading `StandingWatch` wrote; nil until its first.
    @State private var standing: Standing?

    /// What time alone changes on the page. Nothing publishes it.
    private struct Standing: Equatable {
        var silent: Bool
        var states: [AskState]
        var notes: [String]
    }

    @Environment(\.colorScheme) private var scheme
    @Environment(\.colorSchemeContrast) private var contrast
    @Environment(\.lookOptions) private var lookOptions

    private var snapshot: Snapshot { client.snapshot }

    var body: some View {
        // The page's clock stands behind the list and never around it: a
        // clock enclosing a `List` whose rows hold clocks of their own locks
        // SwiftUI's layout for seconds on every update
        // (`docs/machine-load.md`, *Rules that keep Dark Army quick*). The
        // first frame reads the silence itself, so a silent Mac is said at
        // once.
        page(silent: standing?.silent ?? MacSilent.now(client, at: Date()))
        .background {
            StandingWatch(client: client, every: 5,
                          read: { standingNow(silent: MacSilent.now(client, at: $0)) },
                          standing: $standing)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Look.canvas)
        .lookBars(top: { topBar }, bottom: { EmptyView() })
        .safeAreaInset(edge: .bottom, spacing: 0) { dismissBar }
        .toolbar(.hidden, for: .navigationBar)
        .background(SwipeBackKeeper())
        .lookAsk($ask)
        .navigationDestination(isPresented: $quickOpen) {
            QuickDecisionsView(client: client)
        }
        .modifier(MenuProjectPush(active: page == .menu, client: client))
        .onAppear { PhoneAnalytics.shared.pushOverlay("needs_you") }
        .onDisappear { PhoneAnalytics.shared.popOverlay("needs_you") }
        .onChange(of: snapshot.permissions.map(\.requestId)) { _, ids in
            // A changed list drops a held verdict for an ask answered
            // elsewhere.
            verdicts.keep(only: ids)
        }
    }

    /// What the watch compares: the silence, and each drawn entry's state and
    /// line, which a taken answer and an old refusal change by time alone.
    /// No time of day goes in, so an unchanged page writes nothing.
    private func standingNow(silent: Bool) -> Standing {
        let items = client.decisionItems.filter { !press.isHidden($0, client: client) }
        return Standing(silent: silent,
                        states: items.map { press.state($0, client: client) },
                        notes: items.map { rowNote($0) ?? "" })
    }

    /// The list, or the empty page. While the Mac is silent both say so,
    /// keep what was held and dim it.
    private func page(silent: Bool) -> some View {
        let items = client.decisionItems.filter { !press.isHidden($0, client: client) }
        let increased = contrast == .increased || lookOptions.moreContrast
        let opacity = silent && !increased ? (scheme == .dark ? 0.8 : 0.9) : 1.0
        return Group {
            if items.isEmpty {
                empty(silent: silent)
            } else {
                List {
                    if silent { row(MacSilentCard(client: client)) }
                    ForEach(items) { item in
                        row(entry(item).opacity(opacity))
                    }
                    if !snapshot.needsYou.macLine.isEmpty { row(macLine) }
                }
                .listStyle(.plain)
                .scrollContentBackground(.hidden)
                .refreshable { PhoneAnalytics.shared.pulled(); await client.refreshNow() }
            }
        }
    }

    private func row(_ content: some View) -> some View {
        content
            .listRowInsets(EdgeInsets(top: 6, leading: Look.Size.edge,
                                      bottom: 6, trailing: Look.Size.edge))
            .listRowSeparator(.hidden)
            .listRowBackground(Color.clear)
    }

    // MARK: - the bar

    private var decide: (title: String, open: () -> Void)? {
        let items = QuickDecisions.items(
            board: snapshot.board,
            needsYouIds: Set(client.decisionItems.compactMap {
                $0.cardId.isEmpty ? nil : $0.cardId }))
        let done = items.filter { $0.group == .done }.count
        let title = AskRules.decideTitle(done: done, planned: items.count - done)
        return title.isEmpty ? nil : (title, { quickOpen = true })
    }

    /// The rows Dismiss all would hide: every dismissable entry, only where
    /// the Mac keeps a hide list. A permission ask stays.
    private var dismissableRows: [PhoneInboxItem] {
        guard snapshot.inbox.available else { return [] }
        return PhoneInbox.dismissable(client.decisionItems)
            .filter { !press.isHidden($0, client: client) }
    }

    private var menu: [LookVerb] {
        var verbs: [LookVerb] = []
        if let decide {
            verbs.append(LookVerb(id: "decide", title: decide.title,
                                  symbol: "rectangle.stack", role: .plain,
                                  action: decide.open))
        }
        let rows = dismissableRows
        if !rows.isEmpty {
            verbs.append(LookVerb(id: "dismiss-all", title: "Dismiss all",
                                  symbol: "eye.slash", role: .plain,
                                  action: { Task { await press.dismiss(rows, client: client) } }))
        }
        return verbs
    }

    private var topBar: some View {
        let count = press.waitingCount(client)
        let verbs = menu
        return LookTopBar(
            lead: .back { dismiss() }, title: "Needs you",
            detail: count > 0 ? "\(count) waiting" : nil,
            buttons: verbs.isEmpty ? [] : [LookBarButton(
                id: "more", symbol: "ellipsis", label: "More", menu: verbs)])
    }

    @ViewBuilder
    private var dismissBar: some View {
        if press.presses.current?.id == PressID.dismiss, let held = press.presses.current {
            LookBarShell {
                LookUndoBar(words: held.words, since: held.since) { press.undoDismiss() }
            }
        }
    }

    // MARK: - nothing waiting

    /// What waits and only the Mac can show (a proposed setting).
    private var macLine: some View {
        LookRow(symbol: "desktopcomputer", title: snapshot.needsYou.macLine, detail: "")
    }

    private func empty(silent: Bool) -> some View {
        let onMac = silent ? "" : snapshot.needsYou.macLine
        let words = AskRules.emptyPage(
            offline: silent,
            working: snapshot.counts.workingWithHelpers,
            slow: MacSilent.kind(client) == .slow)
        return ScrollView {
            VStack(spacing: 0) {
                if silent { MacSilentCard(client: client).padding(Look.Size.edge) }
                // Something waits on the Mac: the page never says it is quiet.
                LookEmptyPage(symbol: onMac.isEmpty ? words.symbol : "desktopcomputer",
                              title: onMac.isEmpty ? words.title : onMac,
                              detail: words.detail,
                              verb: decide.map { found in
                                  LookVerb(id: "decide", title: found.title,
                                           symbol: "rectangle.stack", role: .plain,
                                           action: found.open)
                              })
                    .containerRelativeFrame(silent ? .horizontal : [.horizontal, .vertical])
            }
        }
        .refreshable { PhoneAnalytics.shared.pulled(); await client.refreshNow() }
    }

    // MARK: - an entry

    /// The agent verbs this row offers — the agent screen's own, read off
    /// the same row the fleet draws, and none where there is no such row.
    private func agentVerbs(_ item: PhoneInboxItem) -> [InboxAgentVerb] {
        guard !item.sessionId.isEmpty,
              let (agent, _) = PhoneInbox.uniqueAgent(
                  session: item.sessionId, agents: snapshot.agents)
        else { return [] }
        // Needs you's own Dismiss (`inbox_ack`) already sits on the row; the
        // finished-row Dismiss is Fleet's, so one verb keeps one meaning here.
        return InboxAgentVerb.offered(
            for: agent, wrapUpWritable: snapshot.board.parityVerbsWritable)
            .filter { $0 != .dismissFinished }
    }

    /// The subject a press is queued under — the agent, else the card — so it
    /// wears the same mark on the agent or card screen and queues behind that
    /// subject's earlier presses.
    private func scope(_ item: PhoneInboxItem) -> String {
        item.sessionId.isEmpty ? item.cardId : item.sessionId
    }

    /// A verb that cannot be taken back asks once, with keeping as the filled
    /// button.
    private func choose(_ verb: InboxAgentVerb, on item: PhoneInboxItem) {
        let name = AskWho(item, snapshot: snapshot).name
        if verb.destructive {
            ask = LookAsk(
                id: "\(verb.id):\(item.id)",
                title: "\(verb.label) \(name)?",
                detail: verb.warning,
                act: verb.label, keep: "Keep it running",
                perform: { send(verb, on: item) })
        } else {
            send(verb, on: item)
        }
    }

    /// Queued under the agent, like the agent screen's own press, so the
    /// row wears the same mark and a refusal lands under it.
    private func send(_ verb: InboxAgentVerb, on item: PhoneInboxItem) {
        let key = press.noteKey(item, snapshot: snapshot)
        Task {
            let result = await client.enqueue(
                action: verb.action, fields: verb.fields(session: item.sessionId),
                scope: scope(item))
            notes[key] = result.ok ? "" : result.detail
        }
    }

    private func open(_ item: PhoneInboxItem) {
        PhoneInboxRoute.open(item, snapshot: snapshot, sheets: sheets,
                             choice: projectChoice, on: page)
    }

    /// The agent's sheet on its chat page.
    private func chat(_ item: PhoneInboxItem, terminal: Bool) {
        guard let (agent, category) = PhoneInbox.uniqueAgent(
            session: item.sessionId, agents: snapshot.agents) else { return }
        if terminal {
            // The Terminals list's own request: the chat, its raw screen one
            // press away.
            sheets.terminalRequest = item.sessionId
        } else {
            PhonePlaceStore.shared.notePage(AgentScreen.conversation.rawValue,
                                            session: item.sessionId)
        }
        sheets.show(.agent(agent, category))
    }

    /// A refusal under the row: the immediate one `enqueue` answered (a
    /// duplicate, the Face ID sentence), else the Mac's own words about the
    /// queued press, arriving later on the receipt.
    private func rowNote(_ item: PhoneInboxItem) -> String? {
        if let own = notes[press.noteKey(item, snapshot: snapshot)], !own.isEmpty {
            return own
        }
        return press.rowNote(item, client: client)
    }

    private func isOpen(_ item: PhoneInboxItem) -> Bool {
        if case .open = press.state(item, client: client) { return true }
        return false
    }

    @ViewBuilder
    private func entry(_ item: PhoneInboxItem) -> some View {
        let opens = PhoneInboxRoute.opens(item, snapshot: snapshot)
        let shape = AskPress.shape(item, snapshot: snapshot)
        let verbs = agentVerbs(item)
        let dismissable = PhoneInboxAck.showsDismiss(wire: item.wire,
                                                     available: snapshot.inbox.available)
        VStack(alignment: .leading, spacing: 4) {
            if shape == .row {
                LookCard {
                    AskRow(item: item, client: client, inFull: true,
                           opens: opens ? { open(item) } : nil)
                }
                .accessibilityElement(children: .contain)
            } else {
                AskCard(item: item, client: client, press: press,
                        open: opens ? { open(item) } : nil)
                let orphan = PhoneInbox.sentence(
                    for: item, refusal: item.card(in: snapshot)?.dispatchError ?? "",
                    queueReason: item.card(in: snapshot)?.queueReason ?? "")
                if !orphan.isEmpty { line(orphan, ink: Look.muted) }
            }
            // An ask with its buttons up has no answer in play, so a mark
            // there is a row verb's.
            if let mark = client.queueMark(for: scope(item)),
               shape == .row || isOpen(item) {
                line(mark, ink: Look.muted)
            }
            if let note = rowNote(item), !note.isEmpty {
                line(note, ink: Look.warning)
                    // Drawn is read: the queued press's refusal ages off the
                    // QUEUE list as finished business.
                    .onAppear { press.readNote(item, client: client) }
                    .onChange(of: note) { _, _ in
                        press.readNote(item, client: client)
                    }
            }
        }
        // Long press: the row's own verbs. A verb that cannot be taken back
        // asks first, so nothing destructive fires on one press.
        .contextMenu {
            if !item.sessionId.isEmpty,
               PhoneInbox.uniqueAgent(session: item.sessionId, agents: snapshot.agents) != nil {
                DecryptButton { chat(item, terminal: false) } label: {
                    Label("Chat", systemImage: "text.bubble")
                }
            } else if opens {
                DecryptButton("Open") { open(item) }
            }
            if let card = item.card(in: snapshot) {
                DecryptButton { sheets.show(.card(card)) } label: {
                    Label("Open its card", systemImage: "rectangle.stack")
                }
            }
            if let (agent, _) = PhoneInbox.uniqueAgent(session: item.sessionId,
                                                       agents: snapshot.agents),
               agent.ownTerminal, snapshot.board.terminalSupported {
                DecryptButton { chat(item, terminal: true) } label: {
                    Label("Show the terminal", systemImage: "terminal")
                }
            }
            Divider()
            if dismissable {
                DecryptButton { Task { await press.dismiss([item], client: client) } } label: {
                    Label(Verbs.dismiss.label, systemImage: "eye.slash")
                }
            }
            ForEach(InboxAgentVerb.menuOrder.filter { verbs.contains($0) }) { verb in
                DecryptButton(role: verb.destructive ? .destructive : nil) {
                    choose(verb, on: item)
                } label: {
                    Text(verb.destructive ? verb.label + "…" : verb.label)
                }
            }
        }
        .modifier(InboxSwipeModifier(
            dismissable: dismissable, closes: verbs.contains(.close),
            onDismiss: { Task { await press.dismiss([item], client: client) } },
            onClose: { choose(.close, on: item) },
            others: InboxAgentVerb.menuOrder.filter { verbs.contains($0) && $0 != .close },
            onVerb: { choose($0, on: item) }))
    }

    private func line(_ words: String, ink: LookColor) -> some View {
        Text(words)
            .lookFont(.detail)
            .foregroundStyle(ink)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, 6)
    }
}

/// A page's own clock, drawn behind the page: it reads what time alone
/// changes and writes it down only when it differs, so the page is drawn
/// again then and at no other tick. Needs you and Agents stand on it.
struct StandingWatch<Value: Equatable>: View {
    let client: PhoneClient
    /// Seconds between two readings.
    let every: Double
    /// The reading, given the time it is taken at.
    let read: (Date) -> Value
    @Binding var standing: Value?

    var body: some View {
        ClockReader(clock: client.clock) {
            TimelineView(.periodic(from: .now, by: every)) { context in
                Color.clear.onChange(of: read(context.date), initial: true) { _, found in
                    if standing != found { standing = found }
                }
            }
        }
        .accessibilityHidden(true)
        .allowsHitTesting(false)
    }
}

/// The system bar is hidden here for the shared one, which would switch off
/// the edge swipe back; this puts it back while the page stands, and hands
/// the gesture back to the system's own delegate when the page is left.
struct SwipeBackKeeper: UIViewControllerRepresentable {
    final class Keeper: UIViewController, UIGestureRecognizerDelegate {
        private weak var gesture: UIGestureRecognizer?
        private weak var system: UIGestureRecognizerDelegate?

        override func didMove(toParent parent: UIViewController?) {
            super.didMove(toParent: parent)
            if parent == nil { restore() } else { keep() }
        }

        override func viewDidAppear(_ animated: Bool) {
            super.viewDidAppear(animated)
            keep()
        }

        /// Only once the page has really gone: a swipe let go half way
        /// never gets here.
        override func viewDidDisappear(_ animated: Bool) {
            super.viewDidDisappear(animated)
            restore()
        }

        private func keep() {
            guard let found = navigationController?.interactivePopGestureRecognizer
            else { return }
            gesture = found
            if !(found.delegate is Keeper) { system = found.delegate }
            found.delegate = self
        }

        private func restore() {
            guard let gesture, gesture.delegate === self else { return }
            gesture.delegate = system
        }

        func gestureRecognizerShouldBegin(_ gestureRecognizer: UIGestureRecognizer) -> Bool {
            (navigationController?.viewControllers.count ?? 0) > 1
        }
    }

    func makeUIViewController(context: Context) -> Keeper { Keeper() }
    func updateUIViewController(_ controller: Keeper, context: Context) {}
}

/// Trailing swipe on Needs you: **Dismiss**, on every row the Mac would
/// honour it for — never a permission ask, and nothing against a Mac that
/// keeps no hide list — then **Close terminal**, which asks first. The rest
/// of the row's verbs are in its long-press menu and as accessibility actions.
private struct InboxSwipeModifier: ViewModifier {
    let dismissable: Bool
    let closes: Bool
    let onDismiss: () -> Void
    let onClose: () -> Void
    let others: [InboxAgentVerb]
    let onVerb: (InboxAgentVerb) -> Void

    @ViewBuilder
    func body(content: Content) -> some View {
        if dismissable || closes || !others.isEmpty {
            content
                .swipeActions(edge: .trailing, allowsFullSwipe: false) {
                    if dismissable {
                        DecryptButton(action: onDismiss) {
                            Label(Verbs.dismiss.label, systemImage: "checkmark")
                        }
                        .tint(SwipeInk.dismiss)
                    }
                    if closes {
                        DecryptButton(action: onClose) {
                            Label(Verbs.closeTerminal.label, systemImage: "xmark.square")
                        }
                        .tint(SwipeInk.close)
                    }
                }
                .accessibilityActions {
                    if dismissable { DecryptButton(Verbs.dismiss.label, action: onDismiss) }
                    if closes { DecryptButton(InboxAgentVerb.close.label, action: onClose) }
                    ForEach(others) { verb in
                        DecryptButton(verb.label) { onVerb(verb) }
                    }
                }
        } else {
            content
        }
    }
}

/// The agent screen's verbs, offered on a Needs you row too, so a person
/// acknowledges and closes a finished agent without opening it. Each is
/// gated on the same `can_*` flag the agent screen reads and sends the
/// same action with the same fields; the **question's** answer stays on the
/// agent screen or the ask's own card (`AskCard`), and an abandoned row's removal is never offered here.
enum InboxAgentVerb: String, Identifiable, CaseIterable {
    case close, wrapUp, hide, lowPriority, stop, dismissFinished, switchLocal

    var id: String { rawValue }

    static func offered(for agent: Agent, wrapUpWritable: Bool = false) -> [InboxAgentVerb] {
        var verbs: [InboxAgentVerb] = []
        if agent.canClose { verbs.append(.close) }
        if agent.canClose && wrapUpWritable { verbs.append(.wrapUp) }
        if agent.canHide { verbs.append(.hide) }
        if agent.canLowPriority { verbs.append(.lowPriority) }
        if agent.canStop { verbs.append(.stop) }
        if agent.canDismiss { verbs.append(.dismissFinished) }
        if agent.canSwitchLocal { verbs.append(.switchLocal) }
        return verbs
    }

    var action: String {
        switch self {
        case .close: return PhoneActions.closeTerminal
        case .wrapUp: return PhoneActions.wrapUp
        case .hide: return PhoneActions.hideSession
        case .lowPriority: return PhoneActions.lowPriority
        case .stop: return PhoneActions.stopSession
        case .dismissFinished: return PhoneActions.dismissFinished
        case .switchLocal: return PhoneActions.switchLocal
        }
    }

    /// `by_person` on Close is the agent screen's own assertion that a
    /// human pressed it: only a person's close finishes the board card.
    func fields(session: String) -> [String: String] {
        switch self {
        case .close, .wrapUp: return ["session_id": session, "by_person": "1"]
        case .hide, .lowPriority, .stop, .dismissFinished, .switchLocal: return ["session_id": session]
        }
    }

    var label: String {
        switch self {
        case .close: return Verbs.closeTerminal.label
        case .wrapUp: return PhoneWrapUp.label
        case .hide: return Verbs.hide.label
        case .lowPriority: return Verbs.lowPriority.label
        case .stop: return Verbs.stop.label
        case .dismissFinished: return Verbs.dismiss.label
        case .switchLocal: return Verbs.switchLocal.label
        }
    }

    var destructive: Bool { self == .close || self == .wrapUp || self == .stop || self == .switchLocal }

    /// The order a row's menu lists them in.
    static let menuOrder: [InboxAgentVerb] = [
        .hide, .lowPriority, .wrapUp, .switchLocal, .close, .stop, .dismissFinished]

    /// What is said before a verb that cannot be taken back.
    var warning: String {
        switch self {
        case .close: return Verbs.closeTerminal.noUndo ?? ""
        case .switchLocal: return Verbs.switchLocal.noUndo ?? ""
        case .wrapUp: return PhoneWrapUp.hint + ". There is no undo."
        case .stop: return "Stops the agent where it is. There is no undo."
        case .hide, .lowPriority, .dismissFinished: return ""
        }
    }
}

/// Typed destination adapter onto the existing `PhoneSheet` factories.
/// Outside the Foundation-only reducer so tests can drive routing without
/// SwiftUI, and so Needs you never presents a sheet of its own.
@MainActor
enum PhoneInboxRoute {
    static func sheet(for item: PhoneInboxItem, snapshot: Snapshot) -> PhoneSheet? {
        switch item.target {
        case .session(let id):
            guard let (agent, category) = PhoneInbox.uniqueAgent(
                session: id, agents: snapshot.agents)
            else { return nil }
            return .agent(agent, category)
        case .card(let id):
            // A parked decision opens the card, never the agent: the answer
            // box is on the card (the one exception to the rule below).
            if item.wire == .decision,
               let card = snapshot.board.cards.first(where: { $0.id == id }) {
                return .card(card)
            }
            // A card whose assistant is still in the fleet opens that agent —
            // its Main / Conversation / Details tabs, with OPEN CARD one press
            // away — because the entry is about what the agent did (3 Oct
            // 2026: "tapping Needs you should lead to the agent view with
            // tabs"). The card sheet is the fallback once the agent is gone.
            if !item.sessionId.isEmpty,
               let (agent, category) = PhoneInbox.uniqueAgent(
                   session: item.sessionId, agents: snapshot.agents) {
                return .agent(agent, category)
            }
            guard let card = snapshot.board.cards.first(where: { $0.id == id })
            else { return nil }
            return .card(card)
        case .review(let id):
            // A run waiting on picks opens its own terminal's agent, where
            // its assistant is; the phone has no review screen.
            guard let run = snapshot.review.run(id: id),
                  let (agent, category) = PhoneInbox.uniqueAgent(
                      session: run.sessionId, agents: snapshot.agents)
            else { return nil }
            return .agent(agent, category)
        case .project:
            // A paused project has no sheet: its entry pushes the project's
            // own screen, where the Resume button sits (`open`).
            return nil
        }
    }

    /// Whether a press on this entry has anywhere to go — false for an
    /// orphan permission, which is read where it is. A paused project's
    /// entry opens while the board still publishes that trip.
    static func opens(_ item: PhoneInboxItem, snapshot: Snapshot) -> Bool {
        if case .project(let root) = item.target {
            return snapshot.board.mergeTrips.contains { $0.root == root }
        }
        return sheet(for: item, snapshot: snapshot) != nil
    }

    static func open(_ item: PhoneInboxItem, snapshot: Snapshot,
                     sheets: PhoneSheetRouter,
                     choice: PhoneProjectChoice? = nil,
                     on page: PhoneTab = .dashboard) {
        if case .project(let root) = item.target {
            // The chip's own `(tab, name)` push, on the page that shows
            // Needs you.
            guard let trip = snapshot.board.mergeTrips.first(where: { $0.root == root })
            else { return }
            choice?.push(project: trip.project, on: page)
            return
        }
        if let sheet = sheet(for: item, snapshot: snapshot) {
            sheets.show(sheet)
        }
    }
}

/// Swipe-action background. The list's `.tint(Theme.phosphor)` would paint
/// the button bright green under the system's white label — about 1.6:1,
/// unreadable in daylight and below every WCAG rung. Dark phosphor reads at
/// ~5.2:1 against white (AA for normal text), and the button also carries a
/// glyph, so colour is never the only thing saying what it is.
enum SwipeInk {
    static let dismiss = Color(red: 61 / 255, green: 122 / 255, blue: 61 / 255)
    /// Close ends the agent: the alarm's red, darkened to hold white text.
    static let close = Color(red: 150 / 255, green: 40 / 255, blue: 40 / 255)
    static let more = Color(red: 70 / 255, green: 70 / 255, blue: 70 / 255)
}

/// The Allow / Deny pair's one geometry, shared by the agent screen and Comm
/// (UI audit Q2): Deny (`.danger`) leading, Allow (`.primary`) trailing, each
/// label filling an equal half of the row so a changed label never changes a
/// width, 48pt tall through `AlarmOutline`'s own floor, this far apart.
enum PermissionVerdictRow {
    static let spacing: CGFloat = 12
}

/// The phone's five-second Undo (UI audit B2), the Mac's
/// `BoardUndoOffer.seconds`: a reversible, expected verb fires on its press
/// and Undo stands this long.
enum PhoneUndo {
    static let seconds: Double = 5
}

/// Allow and Deny on Needs you and Comm, held client-side (UI audit B2):
/// the press is the decision and Undo stands five seconds, because the
/// daemon has no verb that takes a verdict back — so the `permission_verdict`
/// is sent only when the time is up, and Undo cancels it unsent. One
/// instance for both surfaces, keyed by request id, so the ask wears the same
/// held face wherever it is drawn and a second press on either surface is the
/// other half's Undo, never a second verdict.
@MainActor
final class VerdictHold: ObservableObject {
    static let shared = VerdictHold()
    /// Held answers to questions, apart from `.shared`: the screens that
    /// call `keep(only:)` there compare request ids and would drop these.
    static let answers = VerdictHold()

    private struct Held: Equatable {
        let behavior: String
        let seq: Int
        let since: Date
    }

    /// How long a press waits: five seconds, shorter only in tests.
    let seconds: Double

    init(seconds: Double = PhoneUndo.seconds) {
        self.seconds = seconds
    }

    @Published private var held: [String: Held] = [:]
    private var seq = 0
    /// Each held verdict's send, by its `seq`, so `flush` can send it early.
    private var sends: [Int: @MainActor () -> Void] = [:]

    /// The behavior held for this ask, or nil.
    func behavior(for requestId: String) -> String? { held[requestId]?.behavior }

    /// When the held press was made, or nil.
    func since(for requestId: String) -> Date? { held[requestId]?.since }

    /// Whether any press whose id starts with `prefix` is held.
    func holds(prefix: String) -> Bool { held.keys.contains { $0.hasPrefix(prefix) } }

    /// Drops, unsent, every held press whose id starts with `prefix`.
    func drop(prefix: String) {
        held = held.filter { !$0.key.hasPrefix(prefix) }
    }

    /// Holds `behavior` for `requestId`; `send` runs when the five seconds
    /// are up, unless Undo (or the ask leaving the list) cancelled it.
    func hold(requestId: String, behavior: String, send: @escaping @MainActor () -> Void) {
        seq += 1
        let mine = Held(behavior: behavior, seq: seq, since: Date())
        held[requestId] = mine
        sends[mine.seq] = send
        let wait = seconds
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: UInt64(wait * 1_000_000_000))
            let due = self.sends.removeValue(forKey: mine.seq)
            guard self.held[requestId] == mine else { return }
            self.held[requestId] = nil
            due?()
        }
    }

    /// The app is leaving the foreground: iOS pauses the five-second timer
    /// there, so every held verdict is sent now rather than when the app
    /// next opens — the agent is blocked on it, and the person has answered.
    func flush() {
        let due = held.values.compactMap { sends.removeValue(forKey: $0.seq) }
        held = [:]
        for send in due { send() }
    }

    /// Undo: the held verdict is dropped unsent.
    func undo(requestId: String) { held[requestId] = nil }

    /// An ask answered elsewhere (the Mac, the Lock Screen) leaves the list;
    /// its held verdict is dropped rather than sent into a refusal.
    func keep(only requestIds: [String]) {
        let live = Set(requestIds)
        held = held.filter { live.contains($0.key) }
    }
}

