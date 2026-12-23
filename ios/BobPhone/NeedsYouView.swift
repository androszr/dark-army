import SwiftUI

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
/// `PhoneInbox`, drawn as short rows.
///
/// Classification lives in that reducer. This view draws one grouped list
/// of compact rows — face, the kind's word, title, how long it has waited,
/// the detail in full, Dark Army's own line where it has one — and opens the
/// agent or card screen through `PhoneInboxRoute`, never a second
/// presenter. **The tab routes, and answers one thing** (14 Nov 2026): a
/// permission ask carries Allow / Deny on its row beneath the full ask
/// (`verdictRow`): the press fires, held five seconds client-side behind an
/// Undo (`VerdictHold`, UI audit B2), keyed by request id so Comm draws the
/// same hold, and the daemon refuses a second answer by id. The question's answer, the answer box, Mark done and
/// the rest still live on the screen a row opens. The swipe carries **Dismiss** (and Dismiss all above the list),
/// which hides an entry until it changes — held five seconds behind an Undo
/// before the `inbox_ack` is queued (`holdDismiss`) — and — on an agent's row — that
/// agent's own verbs from its screen (`InboxAgentVerb`: Close terminal,
/// Hide, Low priority, Stop — the words are `Verbs`), each gated on the same `can_*` flag, so a
/// finished agent is acknowledged and closed without opening it.
struct NeedsYouView: View {
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @EnvironmentObject private var projectChoice: PhoneProjectChoice
    @ObservedObject var client: PhoneClient
    /// The page showing this list: a paused project's screen is pushed there.
    var page: PhoneTab = .dashboard
    /// A refused dismiss, in the Mac's words, under the row it was about.
    @State private var notes: [String: String] = [:]
    /// Dismiss all is armed against the exact set of rows it would hide,
    /// and a changed list disarms it — the Mac's own rule.
    @State private var dismissAllArmed: Set<String> = []
    @State private var dismissingAll = false
    /// A swiped Close terminal, waiting on its confirmation.
    @State private var closing: PhoneInboxItem?
    /// The row whose More was pressed: its other agent verbs, in a dialog.
    @State private var moreFor: PhoneInboxItem?
    /// Allow / Deny, held five seconds behind Undo, keyed by request id.
    @ObservedObject private var verdicts = VerdictHold.shared
    /// Dismiss's five-second Undo (the Mac's `InboxView.holdDismiss`): the
    /// rows hidden while their `inbox_ack` waits, the one offering Undo, and
    /// the holds Undo cancelled.
    @State private var heldDismisses: Set<String> = []
    @State private var dismissUndo: (itemId: String, seq: Int)?
    @State private var dismissSeq = 0
    @State private var cancelledDismisses: Set<Int> = []
    /// request id -> the behavior whose verdict is on its way.
    @State private var verdictInPlay: [String: String] = [:]
    /// The `>` line's words (`ListSearch`), over the rows already held.
    @State private var query = ""
    /// Quick decisions is pushed on this tab's stack.
    @State private var quickOpen = false

    private var snapshot: Snapshot { client.snapshot }
    /// The groups drawn: the projected list, cut by the search line to the
    /// rows whose title, detail, project, kind word or card title match.
    private var groups: [PhoneInboxGroup] {
        let all = PhoneInbox.groups(client.decisionItems)
        guard ListSearch.isSearching(query) else { return all }
        return all.compactMap { group in
            let kept = group.items.filter { item in
                ListSearch.matches(query: query, fields: [
                    item.title, item.detail, item.project, item.kind.word,
                    item.card(in: snapshot)?.title ?? ""])
            }
            return kept.isEmpty ? nil
                : PhoneInboxGroup(project: group.project, items: kept)
        }
    }

    /// How many rows the search line removed from view.
    private func hiddenBySearch(_ groups: [PhoneInboxGroup]) -> Int {
        guard ListSearch.isSearching(query) else { return 0 }
        return client.decisionItems.count - groups.reduce(0) { $0 + $1.items.count }
    }

    var body: some View {
        // The groups are folded once per body, not once per read.
        let groups = self.groups
        let hidden = hiddenBySearch(groups)
        List {
            if client.refreshing {
                AgentChatterView(.line, wait: .refreshing, seed: "refresh",
                                 spoken: "Checking with the Mac")
                    .id("refresh")
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            }
            quickDecisionsRow
            dismissAllRow
            if !client.decisionItems.isEmpty {
                ListSearchLine(query: $query, label: "Search Needs you",
                               hint: "Narrows the list to rows whose title, detail, project, kind or card contain the words")
                    .listRowInsets(EdgeInsets(top: 8, leading: 0, bottom: 4, trailing: 0))
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            }
            if client.decisionItems.isEmpty {
                CommentLine(text: "nobody needs you")
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            } else if groups.isEmpty {
                CommentLine(text: ListSearch.noMatchLine(query: query))
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            }
            if hidden > 0 {
                CommentLine(text: "\(hidden) more hidden by the search")
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            }
            ForEach(groups) { group in
                // A heading only where there is something to tell apart.
                if groups.count > 1 {
                    PhoneSectionHeader(title: group.heading.uppercased())
                }
                ForEach(group.items) { item in
                    Group {
                        if heldDismisses.contains(item.id) {
                            if dismissUndo?.itemId == item.id { dismissUndoLine }
                        } else {
                            entry(item)
                        }
                    }
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
                }
            }
        }
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
        .background(Theme.bg)
        .tint(Theme.phosphor)
        .navigationDestination(isPresented: $quickOpen) {
            QuickDecisionsView(client: client)
        }
        .modifier(MenuProjectPush(active: page == .menu, client: client))
        .refreshable { PhoneAnalytics.shared.pulled(); await client.refreshNow() }
        // Leaving the tab ends the search, so a return shows the whole list.
        .onAppear { PhoneAnalytics.shared.pushOverlay("needs_you") }
        .onDisappear { query = "" }
        .onDisappear { PhoneAnalytics.shared.popOverlay("needs_you") }
        .onChange(of: snapshot.permissions.map(\.requestId)) { _, ids in
            // A changed list drops a held verdict for an ask answered
            // elsewhere and forgets answered asks.
            verdicts.keep(only: ids)
            verdictInPlay = verdictInPlay.filter { ids.contains($0.key) }
        }
        .confirmationDialog(
            Verbs.closeTerminal.noUndo ?? "",
            isPresented: Binding(get: { closing != nil },
                                 set: { if !$0 { closing = nil } }),
            titleVisibility: .visible,
            presenting: closing
        ) { item in
            DecryptButton(InboxAgentVerb.close.label, role: .destructive) {
                press(.close, on: item)
            }
            DecryptButton("Cancel", role: .cancel) {}
        }
        .confirmationDialog(
            moreFor.map { "More for \($0.title)" } ?? "More",
            isPresented: Binding(get: { moreFor != nil },
                                 set: { if !$0 { moreFor = nil } }),
            titleVisibility: .visible,
            presenting: moreFor
        ) { item in
            ForEach(agentVerbs(item).filter { $0 != .close }) { verb in
                DecryptButton(verb.label, role: verb.destructive ? .destructive : nil) {
                    press(verb, on: item)
                }
            }
            DecryptButton("Cancel", role: .cancel) {}
        }
    }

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

    /// Queued under the agent, like the agent screen's own press, so the
    /// row wears the same mark and a refusal lands under it.
    private func press(_ verb: InboxAgentVerb, on item: PhoneInboxItem) {
        Task {
            let result = await client.enqueue(
                action: verb.action, fields: verb.fields(session: item.sessionId),
                scope: scope(item))
            notes[item.id] = result.ok ? "" : result.detail
        }
    }

    /// The way into Quick decisions: one 44pt line, drawn only while there is
    /// something to walk (`QuickDecisions.items`). It opens a screen pushed on
    /// this tab's own stack.
    @ViewBuilder
    private var quickDecisionsRow: some View {
        let count = QuickDecisions.items(
            board: snapshot.board,
            needsYouIds: Set(client.decisionItems.compactMap {
                $0.cardId.isEmpty ? nil : $0.cardId })).count
        if count > 0 {
            DecryptButton { quickOpen = true } label: {
                HStack(spacing: 8) {
                    Image(systemName: "rectangle.stack")
                        .accessibilityHidden(true)
                    Text(QuickDecisions.entryLine(count: count))
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 0)
                    Image(systemName: "chevron.right")
                        .accessibilityHidden(true)
                }
                .font(Theme.Text.meta.mono(.medium))
                .foregroundStyle(Theme.phosphor)
                .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .padding(.horizontal, 12)
            .accessibilityLabel("Quick decisions, \(count) waiting")
            .accessibilityHint("Walks finished and planned cards one at a time")
            .listRowInsets(EdgeInsets())
            .listRowSeparator(.hidden)
            .listRowBackground(Theme.bg)
        }
    }

    /// **Dismiss all**: `inbox_ack` per dismissable row, armed then
    /// confirmed. Absent when nothing is dismissable or the Mac keeps no
    /// hide list; the armed label names the count. A permission ask stays.
    @ViewBuilder
    private var dismissAllRow: some View {
        let rows = snapshot.inbox.available
            ? PhoneInbox.dismissable(client.decisionItems) : []
        let ids = Set(rows.map(\.id))
        // Never while a search narrows the list: it would act on rows the
        // person cannot see.
        if !rows.isEmpty && !ListSearch.isSearching(query) {
            let armed = !dismissAllArmed.isEmpty && dismissAllArmed == ids
            DecryptButton(dismissingAll ? "HIDING…"
                          : armed ? "Dismiss \(rows.count)?" : "Dismiss all") {
                if armed {
                    dismissAllArmed = []
                    Task { await dismissAll(rows) }
                } else {
                    dismissAllArmed = ids
                }
            }
            .buttonStyle(AlarmOutline())
            .disabled(dismissingAll)
            .accessibilityLabel(armed ? "Dismiss \(rows.count) rows, press again to confirm"
                                : "Dismiss all; asks first. A permission ask stays.")
            .padding(.horizontal, 12)
            .padding(.vertical, 4)
            .listRowInsets(EdgeInsets())
            .listRowSeparator(.hidden)
            .listRowBackground(Theme.bg)
            .onChange(of: ids) { _, fresh in
                // A changed list disarms: the press was about *these* rows.
                if dismissAllArmed != fresh { dismissAllArmed = [] }
            }
        }
    }

    /// One `inbox_ack` per row, each written into the queue under its own
    /// subject and gone in turn; the poll brings the list back. Nothing is
    /// awaited on the transport and no refresh is forced: a press is
    /// queued, not awaited.
    private func dismissAll(_ rows: [PhoneInboxItem]) async {
        dismissingAll = true
        defer { dismissingAll = false }
        var anyOk = false
        for row in rows {
            let result = await client.enqueue(
                action: PhoneActions.inboxAck,
                fields: ackFields(row), scope: scope(row))
            if !result.ok { notes[row.id] = result.detail }
            anyOk = anyOk || result.ok
        }
        // One tap for the whole batch, not one per row.
        if anyOk { Haptics.success() }
    }

    /// A refusal under the row: the immediate one `enqueue` answered (a
    /// duplicate, the Face ID sentence), else the Mac's own words about the
    /// queued dismiss, arriving later on the receipt.
    private func rowNote(_ item: PhoneInboxItem) -> String? {
        if let own = notes[item.id], !own.isEmpty { return own }
        return client.queueNote(for: scope(item))?.text
    }

    /// The subject a dismiss is queued under — the agent, else the card —
    /// so it wears the same mark on the agent or card screen and queues
    /// behind that subject's earlier presses. Never the bare verb: every
    /// row's dismiss would then wait behind, and be refused as a copy of,
    /// every other row's.
    private func scope(_ item: PhoneInboxItem) -> String {
        item.sessionId.isEmpty ? item.cardId : item.sessionId
    }

    /// One row: the whole thing is the press that opens the subject's
    /// screen; the swipe is Dismiss where the Mac would honour it.
    @ViewBuilder
    private func entry(_ item: PhoneInboxItem) -> some View {
        let opens = PhoneInboxRoute.opens(item, snapshot: snapshot)
        VStack(alignment: .leading, spacing: 4) {
            if opens {
                DecryptButton(action: {
                    PhoneInboxRoute.open(item, snapshot: snapshot, sheets: sheets,
                                     choice: projectChoice, on: page)
                }) {
                    InboxRow(item: item, face: face(item), mark: mark(item))
                }
                .buttonStyle(.plain)
                .accessibilityLabel(PhoneInbox.spokenLabel(for: item, card: item.card(in: snapshot)))
                .accessibilityAddTraits(.isButton)
            } else {
                // An orphan permission: a published prompt with no agent
                // row behind it, so nothing to open. Read where it is.
                InboxRow(item: item, face: nil)
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel(PhoneInbox.spokenLabel(for: item))
            }
            bobsLine(item)
            verdictRow(item)
            if let mark = client.queueMark(for: scope(item)) {
                Text(mark)
                    .font(Theme.Text.micro.mono(.semibold))
                    .tracking(0.8)
                    .foregroundStyle(Theme.faint)
                    .padding(.horizontal, 12)
            }
            if let note = rowNote(item), !note.isEmpty {
                Text(note)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.attention)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 12)
                    // Drawn is read: the queued dismiss's refusal ages off
                    // the QUEUE list as finished business.
                    .onAppear { client.readQueueNote(for: scope(item)) }
                    .onChange(of: note) { _, _ in
                        client.readQueueNote(for: scope(item))
                    }
            }
        }
        .padding(.vertical, 6)
        .accessibilityElement(children: .contain)
        // Long press: Open, Open card and the row's own verbs. Close and
        // More only open the same confirmation dialogs the swipe opens, so
        // nothing destructive fires on one press.
        .contextMenu {
            if opens {
                DecryptButton("Open") {
                    PhoneInboxRoute.open(item, snapshot: snapshot, sheets: sheets,
                                     choice: projectChoice, on: page)
                }
            }
            if let card = item.card(in: snapshot) {
                DecryptButton("Open card") { sheets.show(.card(card)) }
            }
            if snapshot.inbox.available,
               PhoneInboxAck.showsDismiss(wire: item.wire, available: true) {
                DecryptButton(Verbs.dismiss.label) { dismiss(item) }
            }
            let verbs = agentVerbs(item)
            if verbs.contains(.close) {
                DecryptButton(InboxAgentVerb.close.label, role: .destructive) {
                    closing = item
                }
            }
            if verbs.contains(where: { $0 != .close }) {
                DecryptButton("More…") { moreFor = item }
            }
        }
        .modifier(InboxSwipeModifier(
            item: item,
            available: snapshot.inbox.available,
            verbs: agentVerbs(item),
            onDismiss: { dismiss(item) },
            onClose: { closing = item },
            onMore: { moreFor = item }))
    }

    /// Allow and Deny beneath a permission ask, or the Mac's note where it
    /// cannot be answered from the phone. Siblings of the row's own button,
    /// never nested in its label.
    @ViewBuilder
    private func verdictRow(_ item: PhoneInboxItem) -> some View {
        if PhoneInboxVerdict.offered(item) {
            // In play only while the verdict is still in the queue: a Mac
            // refusal that leaves the ask published frees the row to retry.
            let inPlay = client.queuedAction(for: scope(item))
                == PhoneActions.permissionVerdict
                ? verdictInPlay[item.requestId] : nil
            // Deny leading, Allow trailing (UI audit Q2): two equal halves of
            // the row, 48pt each through the chrome, 12pt apart. Each label
            // fills its half, so an armed label never moves the other button.
            GlassGroup(spacing: PermissionVerdictRow.spacing) {
            HStack(spacing: PermissionVerdictRow.spacing) {
                verdictButton("deny", on: item, inPlay: inPlay)
                    .buttonStyle(AlarmOutline(variant: .danger))
                verdictButton("allow", on: item, inPlay: inPlay)
                    .buttonStyle(AlarmOutline(variant: .primary))
            }
            }
            // Large Allow / Deny on glass (Allow accent-tinted, Deny plain);
            // `AlarmOutline` draws the glass itself where this is set.
            .environment(\.signalVerbOnGlassBar, true)
            .padding(.horizontal, 12)
        } else {
            let note = PhoneInboxVerdict.note(item)
            if !note.isEmpty {
                Text(note)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 12)
            }
        }
    }

    /// One half of the pair. Unheld it is the verdict; while a verdict is
    /// held, the pressed half says so ("Allowing…", inert) and the other half
    /// is Undo — the same two equal halves, so nothing moves, and a second
    /// tap on the pressed half lands on nothing.
    private func verdictButton(_ behavior: String, on item: PhoneInboxItem,
                               inPlay: String?) -> some View {
        let held = verdicts.behavior(for: item.requestId)
        let label: String
        let spoken: String
        if inPlay == behavior, let mark = client.queueMark(for: scope(item)) {
            label = mark
            spoken = mark
        } else if let held {
            label = held == behavior ? PhoneInboxVerdict.heldLabel(behavior)
                : PhoneInboxVerdict.undoLabel
            spoken = held == behavior ? PhoneInboxVerdict.heldSpoken(behavior)
                : PhoneInboxVerdict.undoSpoken(held)
        } else {
            label = PhoneInboxVerdict.pressLabel(behavior)
            spoken = PhoneInboxVerdict.pressSpoken(behavior)
        }
        return DecryptButton(action: { pressVerdict(behavior, on: item) }) {
            Text(label).frame(maxWidth: .infinity)
        }
        .disabled(inPlay != nil || held == behavior)
        .accessibilityLabel(spoken)
    }

    /// A press holds the verdict five seconds (`VerdictHold`), then sends
    /// the one `permission_verdict` the agent screen and the banner send,
    /// aimed at the request id this row drew. Pressed while the other half
    /// is held, it is that half's Undo.
    private func pressVerdict(_ behavior: String, on item: PhoneInboxItem) {
        let requestId = item.requestId
        if let held = verdicts.behavior(for: requestId) {
            if held != behavior { verdicts.undo(requestId: requestId) }
            return
        }
        verdicts.hold(requestId: requestId, behavior: behavior) {
            verdictInPlay[requestId] = behavior
            Task {
                let result = await client.enqueue(
                    action: PhoneActions.permissionVerdict,
                    fields: ["request_id": requestId, "behavior": behavior],
                    scope: scope(item))
                if result.ok {
                    notes[item.id] = ""
                } else {
                    verdictInPlay[requestId] = nil
                    notes[item.id] = result.detail
                }
            }
        }
    }

    /// The face the fleet's own row wears for this session — never a
    /// hashed stranger for a session the fleet has forgotten.
    private func face(_ item: PhoneInboxItem) -> (character: String, state: Cast.State)? {
        guard !item.sessionId.isEmpty,
              let (agent, category) = PhoneInbox.uniqueAgent(
                  session: item.sessionId, agents: snapshot.agents)
        else { return nil }
        return (Cast.character(for: agent), Cast.state(for: agent, category: category))
    }

    /// The state mark of the agent an entry is about — the same unique fleet
    /// row the face reads, so the two cannot disagree.
    private func mark(_ item: PhoneInboxItem) -> AgentStateMark? {
        guard !item.sessionId.isEmpty,
              let (_, category) = PhoneInbox.uniqueAgent(
                  session: item.sessionId, agents: snapshot.agents)
        else { return nil }
        return AgentStateMark(bucket: category.rawValue)
    }

    /// Dark Army's own words, drawn only where it has some: a refusal in orange,
    /// a queued wait or the orphan line in the quiet tone.
    @ViewBuilder
    private func bobsLine(_ item: PhoneInboxItem) -> some View {
        let card = item.card(in: snapshot)
        let refusal = card?.dispatchError ?? ""
        let line = PhoneInbox.sentence(for: item, refusal: refusal,
                                       queueReason: card?.queueReason ?? "")
        if !line.isEmpty {
            Text(line)
                .font(Theme.Text.micro.mono())
                .foregroundStyle(refusal.isEmpty ? Theme.dim : Theme.attention)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 12)
        }
    }

    private func ackFields(_ item: PhoneInboxItem) -> [String: String] {
        [
            "key": item.target.key,
            "kind": item.wire.name,
            "fingerprint": PhoneInbox.fingerprint(item, snapshot: snapshot),
        ]
    }

    /// Dismiss's one press (UI audit B2, the Mac's `InboxView.holdDismiss`):
    /// the row leaves at once and its Undo stands five seconds; the
    /// `inbox_ack` is queued only when they are up, unless Undo cancelled
    /// it. A second Dismiss replaces the offer; the first still goes on its
    /// own clock.
    private func dismiss(_ item: PhoneInboxItem) {
        dismissSeq += 1
        let seq = dismissSeq
        heldDismisses.insert(item.id)
        dismissUndo = (item.id, seq)
        // Stamped at the press: what the person dismissed, not what is live
        // five seconds later (a newer question stays shown).
        let fields = ackFields(item)
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: UInt64(PhoneUndo.seconds * 1_000_000_000))
            if dismissUndo?.seq == seq { dismissUndo = nil }
            if cancelledDismisses.remove(seq) != nil { return }
            sendDismiss(item, fields: fields)
            // Hidden until the refreshed list drops it; a refused row comes
            // back with the Mac's words under it.
            try? await Task.sleep(nanoseconds: 3_000_000_000)
            heldDismisses.remove(item.id)
        }
    }

    /// Undo: the held Dismiss is cancelled and the row comes straight back.
    private func undoDismiss() {
        guard let offer = dismissUndo else { return }
        cancelledDismisses.insert(offer.seq)
        heldDismisses.remove(offer.itemId)
        dismissUndo = nil
    }

    /// Where a dismissed row was, for five seconds: the words and Undo.
    private var dismissUndoLine: some View {
        HStack(spacing: 8) {
            Text("Dismissed")
                .font(Theme.Text.meta.prose())
                .foregroundStyle(Theme.dim)
            Spacer(minLength: 0)
            DecryptButton(PhoneInboxVerdict.undoLabel) { undoDismiss() }
                .buttonStyle(AlarmOutline(variant: .quiet))
                .accessibilityLabel("Undo dismiss")
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 6)
    }

    /// The queued `inbox_ack` itself, once the hold is up.
    private func sendDismiss(_ item: PhoneInboxItem, fields: [String: String]) {
        Task {
            let result = await client.enqueue(
                action: PhoneActions.inboxAck, fields: fields,
                scope: scope(item))
            notes[item.id] = result.ok ? "" : result.detail
        }
    }
}

/// One compact entry: face, the kind's word, title and age on the first
/// line; the detail in full beneath. Nothing here is clipped — a truncated
/// question is a walk to the desk, which is the thing this tab exists to
/// save — and nothing here is a second control.
struct InboxRow: View {
    let item: PhoneInboxItem
    let face: (character: String, state: Cast.State)?
    /// The agent's state mark, from the same fleet row as the face; nil for
    /// an entry with no live agent. The red edge below stays — it marks the
    /// list, not one agent's state.
    var mark: AgentStateMark? = nil

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            if let face {
                PixelMark(character: face.character, state: face.state, size: 24)
            } else {
                Color.clear.frame(width: 24, height: 24)
            }
            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 8) {
                    StateMarkView(mark: mark, size: 11)
                    Text(item.kind.word)
                        .font(Theme.Text.micro.mono(.semibold))
                        .tracking(0.8)
                        .foregroundStyle(Theme.faint)
                    Text(item.title)
                        .font(Theme.Text.title.prose(.semibold))
                        .foregroundStyle(Theme.text)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .fixedSize(horizontal: false, vertical: true)
                    age
                }
                if !item.detail.isEmpty {
                    Text(item.detail)
                        .font(Theme.Text.body.prose())
                        .foregroundStyle(Theme.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 6)
        .frame(minHeight: 44)
        .contentShape(Rectangle())
        .overlay(alignment: .leading) {
            Rectangle().fill(Theme.needsYou).frame(width: 2)
        }
        .accessibilityHidden(true)
    }

    /// How long this has waited, on the fleet's own clock; undated draws
    /// nothing rather than a dash that would read as "no time".
    @ViewBuilder
    private var age: some View {
        if item.since > 0 {
            TimelineView(.periodic(from: .now, by: 1)) { context in
                let now = context.date.timeIntervalSince1970
                Text(FleetAge.text(startedAt: item.since, now: now))
                    .font(Theme.Text.micro.mono().monospacedDigit())
                    .foregroundStyle(Theme.dim)
            }
        }
    }
}

/// Trailing swipe on Needs you: **Dismiss**, on every row the Mac would
/// honour it for — never a permission ask, and nothing against a Mac that
/// keeps no hide list — then the agent's own verbs: **Close terminal**
/// (confirmed in a dialog) and **More** for the rest.
private struct InboxSwipeModifier: ViewModifier {
    let item: PhoneInboxItem
    let available: Bool
    let verbs: [InboxAgentVerb]
    let onDismiss: () -> Void
    let onClose: () -> Void
    let onMore: () -> Void

    private var dismissable: Bool {
        PhoneInboxAck.showsDismiss(wire: item.wire, available: available)
    }
    private var closes: Bool { verbs.contains(.close) }
    private var more: Bool { verbs.contains { $0 != .close } }

    @ViewBuilder
    func body(content: Content) -> some View {
        if dismissable || closes || more {
            content
                .swipeActions(edge: .trailing, allowsFullSwipe: false) {
                    if PhoneInboxAck.showsDismiss(wire: item.wire, available: available) {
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
                    if more {
                        DecryptButton(action: onMore) {
                            Label("More", systemImage: "ellipsis")
                        }
                        .tint(SwipeInk.more)
                    }
                }
                .accessibilityActions {
                    if dismissable { DecryptButton(Verbs.dismiss.label, action: onDismiss) }
                    if closes { DecryptButton(InboxAgentVerb.close.label, action: onClose) }
                    if more { DecryptButton("More actions", action: onMore) }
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
/// agent screen (a permission verdict is the row's own, below the ask:
/// `verdictRow`), and an abandoned row's removal is never offered here.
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

/// The Allow / Deny pair's one geometry, shared by Needs you and Comm (UI
/// audit Q2): Deny (`.danger`) leading, Allow (`.primary`) trailing, each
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

    private struct Held: Equatable {
        let behavior: String
        let seq: Int
    }

    @Published private var held: [String: Held] = [:]
    private var seq = 0
    /// Each held verdict's send, by its `seq`, so `flush` can send it early.
    private var sends: [Int: @MainActor () -> Void] = [:]

    /// The behavior held for this ask, or nil.
    func behavior(for requestId: String) -> String? { held[requestId]?.behavior }

    /// Holds `behavior` for `requestId`; `send` runs when the five seconds
    /// are up, unless Undo (or the ask leaving the list) cancelled it.
    func hold(requestId: String, behavior: String, send: @escaping @MainActor () -> Void) {
        seq += 1
        let mine = Held(behavior: behavior, seq: seq)
        held[requestId] = mine
        sends[mine.seq] = send
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: UInt64(PhoneUndo.seconds * 1_000_000_000))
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

