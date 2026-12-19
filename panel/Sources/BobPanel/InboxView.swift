import AppKit
import SwiftUI

/// The numbers and the one ink decision behind the inbox's drawing.
///
/// A table rather than literals scattered through `body`: the whole
/// diagnosis this layout answers is that an entry's own lines sat as far
/// apart as two entries did, which is `entryVPad` against `textSpacing` and
/// is asserted as such.
enum InboxLayout {
    /// The portrait's edge, and the minimum height of the title line it
    /// sits beside — a one-line entry must not draw a face taller than its
    /// own text.
    static let face: CGFloat = 28
    /// Vertical padding inside an entry, above and below.
    static let entryVPad: CGFloat = 10
    /// Spacing inside an entry's text stack. Deliberately smaller than
    /// `entryVPad`: that contrast is what makes an entry read as one thing.
    static let textSpacing: CGFloat = 4
    /// The `AlarmOutline` size an inbox action is drawn at: the `meta` role.
    static let actionSize: CGFloat = Theme.Text.meta.size

    /// The one place an armed press's variant is decided (Q1): `Dismiss all`
    /// is `.quiet` at rest and `.danger` once armed. Red is never the only
    /// clue — the wording changes too — but it is unmissable.
    static func dismissAllVariant(armed: Bool) -> AlarmOutline.Variant {
        armed ? .danger : .quiet
    }

    /// The entry's one `.primary` button, named by what the press lets the
    /// person do (Q1): **Answer** a question, a permission ask or a start
    /// request; **Review** finished work or a review run's report; **Check**
    /// a manual check; **Open** anything else. The press is the row's own
    /// press — it opens the surface that can answer; the inbox still
    /// answers nothing itself.
    static func verb(for wire: InboxWireKind) -> String {
        switch wire {
        case .permission, .question, .startAsked: return "Answer"
        case .decision: return "Answer"
        case .endedWork, .reviewPicks: return "Review"
        case .mergeTrip: return "Open"
        case .settingProposed: return "Answer"
        case .manualCheck: return "Check"
        case .waiting: return "Open"
        }
    }
}

/// A Dismiss held for its Undo (`InboxView.holdDismiss`): which entry, and
/// which press, so a later Dismiss's timer never clears this one's offer.
struct InboxDismissUndo: Equatable {
    let itemId: String
    let seq: Int
}

/// The inbox, drawn. Every judgment is `Inbox`'s; this file only arranges it.
///
/// **The inbox routes; it does not answer.** The whole row is one press,
/// and that press opens the surface that can answer — the process table for
/// a session, the board for a card. The row also draws that press as one
/// `.primary` button named by kind (`InboxLayout.verb`), so the way in is
/// visible, plus a quiet **×** for Dismiss; the one control above the list
/// is **Dismiss all**. Dismiss and Dismiss all mean the same thing (hide
/// until this changes) and neither answers, moves, closes or deletes
/// anything.
struct InboxView: View {
    @ObservedObject var client: DaemonClient
    /// Not observed whole: the view reads the refusal words only, through
    /// `BoardPanelMirror`.
    let board: BoardState
    @ObservedObject private var boardMirror: BoardPanelMirror
    let groups: [InboxGroup]
    let onOpen: (InboxItem) -> Void
    /// The face of the agent an entry is about, resolved by the caller
    /// against the fleet — the band's own `faceFor` shape, and for its
    /// reason: this view joins nothing, and an entry whose session the fleet
    /// has forgotten draws an empty slot rather than a stranger. `mark` is
    /// the same row's `AgentStateMark`, nil for a record.
    var faceFor: (InboxItem) -> (character: String, state: Cast.State, mark: AgentStateMark?)? = { _ in nil }
    /// The empty inbox's **Open board** press; nil draws no action.
    var onOpenBoard: (() -> Void)? = nil

    init(client: DaemonClient, board: BoardState, groups: [InboxGroup],
         onOpen: @escaping (InboxItem) -> Void,
         faceFor: @escaping (InboxItem) -> (character: String, state: Cast.State, mark: AgentStateMark?)? = { _ in nil },
         onOpenBoard: (() -> Void)? = nil) {
        self.client = client
        self.board = board
        _boardMirror = ObservedObject(wrappedValue: board.panelMirror)
        self.groups = groups
        self.onOpen = onOpen
        self.faceFor = faceFor
        self.onOpenBoard = onOpenBoard
    }

    /// The one Dismiss-all press, armed then confirmed. A bulk hide is
    /// still a removal of what the panel was opened to read.
    @State private var dismissAllArmed = false

    /// One Dismiss fires at once and leaves a 5-second **Undo** (UI audit
    /// B2). `inbox_ack` has no reversing verb, so the press is held here,
    /// client-side, for `BoardUndoOffer.seconds` and sent only if Undo was
    /// not pressed — `BoardState.hold`'s rule. The entries hidden meanwhile
    /// (and for a moment after the send, until the refreshed list drops
    /// them; a refused one comes back carrying the daemon's words), the one
    /// Undo on offer, and the holds Undo cancelled.
    @State private var heldDismisses: Set<String> = []
    @State private var dismissUndo: InboxDismissUndo?
    @State private var cancelledDismisses: Set<Int> = []
    @State private var dismissSeq = 0

    /// Every drawn entry, in draw order — what Dismiss all is counted over.
    private var allItems: [InboxItem] { groups.flatMap(\.items) }

    var body: some View {
        if groups.isEmpty {
            Blankslate(mark: .symbol("checkmark.circle"),
                       heading: BlankslateCopy.inboxHeading,
                       line: BlankslateCopy.inboxLine,
                       action: onOpenBoard.map {
                           BlankslateAction(title: BlankslateCopy.inboxAction, run: $0)
                       })
        } else {
            VStack(alignment: .leading, spacing: 0) {
                header
                ScrollView(.vertical) {
                VStack(alignment: .leading, spacing: 14) {
                    ForEach(groups) { group in
                        VStack(alignment: .leading, spacing: 0) {
                            // A heading only where there is something to
                            // tell apart: one project's entries under one
                            // project's name is a line that says nothing.
                            if groups.count > 1 { heading(group) }
                            // The rule is drawn *before* every entry but the
                            // first — in one place only, so no two entries
                            // can put two lines between them.
                            ForEach(Array(group.items.enumerated()),
                                    id: \.element.id) { index, item in
                                if index > 0 { entryDivider }
                                row(item)
                            }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                    }
                }
                .padding(12)
                .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(maxHeight: .infinity)
            }
        }
    }

    /// A project heading with a line under it, so it stops reading like
    /// another entry's title.
    private func heading(_ group: InboxGroup) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(group.heading.uppercased())
                .font(Theme.mono(10, weight: .semibold))
                .tracking(0.8)
                .foregroundStyle(Theme.faint)
            Rectangle().fill(Theme.hair).frame(height: 1)
                .accessibilityHidden(true)
        }
        .padding(.bottom, 6)
    }

    /// The line between two entries. Decoration: it says nothing a screen
    /// reader has not already been told by the entries themselves.
    private var entryDivider: some View {
        Rectangle().fill(Theme.rule).frame(height: 1)
            .accessibilityHidden(true)
    }

    /// The list's own header: one number — the same one the top bar and the
    /// tab badge draw — and the one press that hides what can honestly be
    /// hidden. The press names its own scope, because a permission ask
    /// stays.
    @ViewBuilder
    private var header: some View {
        let items = allItems
        let dismissable = Inbox.dismissable(items)
        HStack(spacing: 8) {
            Text("\(items.count) WAITING ON YOU")
                .font(Theme.mono(10, weight: .semibold))
                .tracking(0.8)
                .foregroundStyle(Theme.needsYou)
            Spacer(minLength: 0)
            if client.snapshot.inbox.available, !dismissable.isEmpty {
                Button(dismissAllArmed ? "Dismiss \(dismissable.count)?"
                                       : "Dismiss all") {
                    if dismissAllArmed {
                        dismissAllArmed = false
                        PanelUsage.shared.sessionVerb(.inboxDismissAll, via: .inbox)
                        for item in dismissable { dismiss(item) }
                    } else {
                        dismissAllArmed = true
                    }
                }
                .buttonStyle(AlarmOutline(variant: InboxLayout.dismissAllVariant(armed: dismissAllArmed),
                                          size: InboxLayout.actionSize))
                .clickable()
                .help("Hide every entry here until it changes. "
                      + "A permission ask stays: it still blocks its tool call.")
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 7)
        .frame(maxWidth: .infinity, alignment: .leading)
        .overlay(alignment: .bottom) {
            Rectangle().fill(Theme.hair).frame(height: 1)
        }
        // A changed list is a changed question: never fire a confirmation
        // that was armed against a different set of rows.
        .onChange(of: dismissable.count) { _, _ in dismissAllArmed = false }
    }

    /// One entry: the red edge, the face, the kind's one word, the subject,
    /// how long it has waited, a line of detail, and Dark Army's own words only
    /// where it has some. The whole entry is the press that opens it;
    /// Dismiss keeps its own smaller target and takes a press ahead of it.
    ///
    /// One clock drives the drawn age and the spoken one: a dated entry is
    /// drawn inside the shared second hand while the panel can be seen
    /// (`ProcessRow.ticking`'s shape), so VoiceOver reads the same "waiting"
    /// the row shows; hidden or undated, it is drawn once from the moment.
    @ViewBuilder
    private func row(_ item: InboxItem) -> some View {
        if dismissUndo?.itemId == item.id {
            dismissUndoLine
        } else if heldDismisses.contains(item.id) {
            EmptyView()
        } else if item.since > 0, client.visible, Self.voiceOverOn {
            // VoiceOver reads the entry's spoken age, so only then does the
            // whole entry ride the second hand; otherwise just the drawn age
            // ticks (`waitedText`) and the rest of the entry is drawn once.
            TimelineView(Clocks.SecondHand()) { context in
                entry(item, now: context.date.timeIntervalSince1970)
            }
        } else {
            entry(item, now: Date().timeIntervalSince1970)
        }
    }

    private func entry(_ item: InboxItem, now: TimeInterval) -> some View {
        // A real button, so VoiceOver reads it as one and can press it; it
        // was a tap gesture over a content shape, which a screen reader read
        // as loose fragments and could not press. `Dismiss` stays a nested button
        // with its own target, and a screen reader also finds it among the
        // row's actions.
        Button(action: { onOpen(item) }) {
            HStack(alignment: .top, spacing: 8) {
                Rectangle()
                    .fill(Theme.needsYou)
                    .frame(width: 3)
                // Who this is about, at the size a face is actually recognised
                // at. An entry whose session the fleet has forgotten keeps the
                // slot empty, so every title in the list still shares one edge.
                if let face = faceFor(item) {
                    PixelMark(character: face.character, state: face.state,
                              size: InboxLayout.face)
                } else {
                    Color.clear
                        .frame(width: InboxLayout.face, height: InboxLayout.face)
                        .accessibilityHidden(true)
                }
                VStack(alignment: .leading, spacing: InboxLayout.textSpacing) {
                    HStack(spacing: 6) {
                        // The agent's state mark, beside its face: what it is
                        // doing right now (a permission ask on a working
                        // agent reads `▸`). The red edge above stays — it
                        // marks the list, not one agent's state.
                        if let mark = faceFor(item)?.mark {
                            StateMarkView(mark: mark, size: 10)
                        }
                        Text(item.kind.word)
                            .font(Theme.Text.micro.mono(.semibold))
                            .tracking(0.8)
                            .foregroundStyle(Theme.faint)
                        Text(item.title)
                            .font(Theme.prose(14, weight: .semibold))
                            .multilineTextAlignment(.leading)
                        Spacer(minLength: 0)
                        if item.since > 0 { waitedText(item, now: now) }
                        primaryButton(item)
                        dismissButton(item)
                    }
                    // The block the face is aligned with is never shorter than
                    // the face, so a one-line entry draws no overhang.
                    .frame(minHeight: InboxLayout.face)
                    if !item.detail.isEmpty {
                        Text(item.detail)
                            .font(Theme.prose(12))
                            .foregroundStyle(Theme.faint)
                            .multilineTextAlignment(.leading)
                            .lineLimit(3)
                    }
                    let line = Inbox.sentence(for: item, refusal: refusal(item),
                                              queueReason: queueReason(item))
                    if !line.isEmpty {
                        Text(line)
                            .font(Theme.mono(11))
                            .foregroundStyle(refusal(item).isEmpty ? Theme.phosphor : Theme.attention)
                            .multilineTextAlignment(.leading)
                    }
                }
            }
            .padding(.vertical, InboxLayout.entryVPad)
            .padding(.trailing, 4)
            // The row is a press, so it lights under the pointer (Q1): the
            // shared `raised` hover fill every quiet control wears.
            .quietHover()
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        // Tabbed onto, the entry opens on Return as well as Space: on this
        // platform Return presses the default button, never a focused one.
        // Only while the entry itself is focused — a Return on its focused
        // Dismiss stays Dismiss's (`ClaimsKeyboardFocus`).
        .reportsKeyboardFocus(onPress: { onOpen(item) })
        .accessibilityLabel(Inbox.spokenLabel(
            for: item,
            waited: FleetAge.spoken(startedAt: item.since, now: now),
            sentence: Inbox.sentence(for: item, refusal: refusal(item),
                                     queueReason: queueReason(item))))
        .accessibilityActions {
            if item.wire.dismissable, client.snapshot.inbox.available {
                Button(Verbs.dismiss.label) { holdDismiss(item) }
            }
        }
        .fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// How long this has been waiting, on the fleet's own scan-form clock
    /// (`12s` / `5m` / `1h`), at the moment `row` hands it. Undated draws
    /// nothing at all — a dash would read as "no time", and the honest
    /// statement is silence.
    @ViewBuilder
    private func waitedText(_ item: InboxItem, now: TimeInterval) -> some View {
        if client.visible, !Self.voiceOverOn {
            TimelineView(Clocks.SecondHand()) { context in
                waitedLabel(item, now: context.date.timeIntervalSince1970)
            }
        } else {
            waitedLabel(item, now: now)
        }
    }

    /// Read at each draw: the answer changes only when the person flips
    /// VoiceOver, and the next draw picks it up.
    private static var voiceOverOn: Bool { NSWorkspace.shared.isVoiceOverEnabled }

    private func waitedLabel(_ item: InboxItem, now: TimeInterval) -> some View {
        Text(FleetAge.text(startedAt: item.since, now: now))
            .font(Theme.mono(10).monospacedDigit())
            .foregroundStyle(Theme.faint)
            .accessibilityLabel(
                "waiting " + FleetAge.spoken(startedAt: item.since, now: now))
    }

    /// The entry's way in, drawn (Q1): the row's own press as a `.primary`
    /// button named by kind. A nested button with its own target, like
    /// Dismiss, so it takes a press ahead of the row — and does the same.
    private func primaryButton(_ item: InboxItem) -> some View {
        Button(InboxLayout.verb(for: item.wire)) { onOpen(item) }
            .buttonStyle(AlarmOutline(variant: .primary, size: InboxLayout.actionSize))
            .clickable()
            .reportsKeyboardFocus()
    }

    /// The row's quiet **×**, absent where the daemon would refuse it:
    /// on a permission ask, and against a daemon too old to hold a hide
    /// list. Words only on hover and to VoiceOver — the icon is the quiet
    /// variant's drawing (`quietHover`), never a second outlined button
    /// beside the primary one.
    @ViewBuilder
    private func dismissButton(_ item: InboxItem) -> some View {
        if item.wire.dismissable, client.snapshot.inbox.available {
            Button { holdDismiss(item) } label: {
                Image(systemName: "xmark")
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(Theme.muted)
                    .frame(width: 24, height: 24)
                    .quietHover()
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .clickable()
            .reportsKeyboardFocus()
            .help("Dismiss")
            .accessibilityLabel(Verbs.dismiss.label)
            .accessibilityHint("Hides this until it changes. Nothing is answered, moved or closed.")
        }
    }

    /// Dismiss's one press: the entry leaves at once and its Undo stands
    /// for five seconds; the `inbox_ack` goes when they are up, unless Undo
    /// cancelled it. A second Dismiss replaces the offer; the first still
    /// goes on its own clock.
    private func holdDismiss(_ item: InboxItem) {
        dismissSeq += 1
        let seq = dismissSeq
        heldDismisses.insert(item.id)
        dismissUndo = InboxDismissUndo(itemId: item.id, seq: seq)
        // Fingerprinted at the press: what the person dismissed, not what
        // is live five seconds later (a newer question stays shown).
        let kind = item.wire.name
        let fp = liveFingerprint(item)
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: UInt64(BoardUndoOffer.seconds * 1_000_000_000))
            if dismissUndo?.seq == seq { dismissUndo = nil }
            if cancelledDismisses.remove(seq) != nil { return }
            PanelUsage.shared.sessionVerb(.inboxDismiss, via: .inbox)
            ack(item, kind: kind, fingerprint: fp)
            // Hidden until the refreshed list drops it; a refused entry
            // comes back with the daemon's words under it.
            try? await Task.sleep(nanoseconds: 3_000_000_000)
            heldDismisses.remove(item.id)
        }
    }

    /// Undo: the held Dismiss is cancelled and the entry comes straight back.
    private func undoDismiss() {
        guard let offer = dismissUndo else { return }
        cancelledDismisses.insert(offer.seq)
        heldDismisses.remove(offer.itemId)
        dismissUndo = nil
    }

    /// Where a dismissed entry was, for five seconds: the words and Undo.
    private var dismissUndoLine: some View {
        HStack(spacing: 8) {
            Text("Dismissed")
                .font(Theme.prose(11))
                .foregroundStyle(Theme.dim)
            Button("Undo") { undoDismiss() }
                .buttonStyle(.plain)
                .font(Theme.prose(11, weight: .semibold))
                .foregroundStyle(Theme.accent)
                .padding(.horizontal, 3)
                .quietHover()
                .clickable()
                .reportsKeyboardFocus()
            Spacer(minLength: 0)
        }
        .padding(.vertical, 6)
    }

    /// The card behind a card entry, re-resolved against the current snapshot
    /// rather than captured at draw time — the same re-check every other press
    /// on a card makes.
    private func card(_ item: InboxItem) -> BoardCard? {
        guard !item.cardId.isEmpty else { return nil }
        return client.snapshot.board.cards.first { $0.id == item.cardId }
    }

    private func refusal(_ item: InboxItem) -> String {
        boardMirror.refusals[refusalSlot(item)] ?? ""
    }

    /// Cards keep the store id; session rows use the target key so a 409
    /// is not written to the empty `cardId` and swallowed.
    private func refusalSlot(_ item: InboxItem) -> String {
        item.cardId.isEmpty ? item.target.key : item.cardId
    }

    private func queueReason(_ item: InboxItem) -> String {
        card(item)?.queueReason ?? ""
    }

    /// Hide one entry until its subject changes — the daemon's `inbox_ack`,
    /// fingerprinted against what is live *now*, so a press on a stale
    /// entry is refused in the daemon's words rather than hiding the
    /// entry that replaced it.
    func dismiss(_ item: InboxItem) {
        ack(item, kind: item.wire.name, fingerprint: liveFingerprint(item))
    }

    private func ack(_ item: InboxItem, kind: String, fingerprint fp: String) {
        write(refusalSlot(item)) {
            await client.inboxAck(key: item.target.key, kind: kind, fingerprint: fp)
        }
    }

    private func liveFingerprint(_ item: InboxItem) -> String {
        switch item.wire {
        case .question:
            let questions: [AgentQuestion]
            if !item.sessionId.isEmpty,
               let (agent, _) = client.snapshot.agents.row(session: item.sessionId) {
                questions = agent.questionList
            } else {
                questions = []
            }
            return InboxFingerprint.value(wire: item.wire, questions: questions)
        case .reviewPicks, .mergeTrip:
            return InboxFingerprint.value(wire: item.wire, material: item.material)
        case .settingProposed:
            return InboxFingerprint.value(wire: item.wire, material: item.material)
        default:
            return InboxFingerprint.value(wire: item.wire, card: card(item))
        }
    }

    /// One shape for every write: run it, keep the refusal against the
    /// entry, then ask for a fresh reading.
    private func write(_ slot: String,
                       _ run: @escaping () async -> ActionResult) {
        Task { @MainActor in
            let result = await run()
            board.refusals[slot] = result.ok ? "" : result.detail
            await client.refresh()
        }
    }
}
