import SwiftUI

/// The strip's menu, top to bottom as drawn: what waits, who works, the
/// limits, and the few rows that lead on.
struct StripMenuView: View {
    @ObservedObject var client: DaemonClient
    @ObservedObject var model: StripMenuModel
    @ObservedObject var presses: AskPresses

    @State private var height: CGFloat = 120
    /// The question given the keyboard at the first picture, by its proof:
    /// never another, also not the next one in the same session.
    @State private var keyed: String?

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
        ScrollView(.vertical) {
            content
                .padding(8)
                .frame(width: StripMenuRules.width)
                .fixedSize(horizontal: false, vertical: true)
                .onGeometryChange(for: CGFloat.self, of: { $0.size.height }) { now in
                    height = now
                    model.onHeight?(now)
                }
        }
        .scrollBounceBehavior(.basedOnSize)
        .frame(width: StripMenuRules.width, height: min(height, model.room))
        .clipShape(shape)
        .lookGlass(in: shape)
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Dark Army")
        .onChange(of: presses.pressed(from: .menu).last?.stamp) { old, now in
            guard now != nil, now != old, let last = presses.pressed(from: .menu).last,
                  !last.sending else { return }
            AccessibilityNotification.Announcement(
                "\(last.words). \(LookWords.undo) with Command Z.").post()
        }
    }

    @ViewBuilder
    private var content: some View {
        VStack(alignment: .leading, spacing: 8) {
            switch model.page {
            case .loading:
                LookLoading("Loading…").padding(.vertical, 18)
            case .failed:
                LookFailed(title: StripMenuRules.silentTitle,
                           detail: StripMenuRules.silentDetail,
                           retry: { model.onRetry?() })
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 10)
            case .ready:
                ready
            }
            StripMenuLine()
            rows
        }
    }

    // MARK: - what waits

    @ViewBuilder
    private var ready: some View {
        let snapshot = client.snapshot
        let needs = NeedsYou.waiting(in: snapshot, now: snapshot.agentsStamp)
        let listed = AskModel.asks(needs.items, in: snapshot)
        // A card with something to say stays, also once its ask has gone.
        let kept = presses.kept(besides: Set(listed.map(\.id)))
            .filter { presses.place(of: $0.id) == .menu }
        let shown = StripMenuRules.shown(listed + kept) { presses.state(of: $0) != .open }
        headline(needs.count)
        ForEach(shown) { ask in
            AskCard(ask: ask, from: .menu, wantsKeys: keyed == ask.proof,
                    wire: needs.items.first { $0.id == ask.itemID }?.wire,
                    live: listed.contains { $0.id == ask.id },
                    open: { model.onLeave?(.need($0.itemID)) },
                    openWord: StripMenuRules.openWord, presses: presses)
                // A question replaced in place starts clean: no mark, focus
                // or elapsed guard of the one before it.
                .id(ask.proof)
        }
        .onAppear { if keyed == nil { keyed = StripMenuRules.keyboardCard(shown) } }
        if let all = StripMenuRules.showAll(count: max(needs.count, listed.count),
                                            shown: shown.count - kept.count) {
            LookVerbButton(verb: LookVerb(id: "all", title: all, role: .quiet,
                                          action: { model.onLeave?(.need("")) }))
        }
        working(snapshot)
        limits
    }

    private func headline(_ count: Int) -> some View {
        HStack(spacing: 8) {
            Image(systemName: count > 0 ? "hand.raised.fill" : "checkmark.circle.fill")
                .foregroundStyle(count > 0 ? Look.needsYou : Look.accent)
                .accessibilityHidden(true)
            Text(LookWords.needYou(count))
                .foregroundStyle(Look.text)
            Spacer(minLength: 0)
        }
        .lookFont(.strong)
        .padding(.horizontal, 8)
        .padding(.top, 4)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }

    // MARK: - who works, and the limits

    private func working(_ snapshot: Snapshot) -> some View {
        let running = snapshot.agents.running
        let count = snapshot.counts.workingWithHelpers
        return HStack(spacing: 8) {
            Image(systemName: count > 0 ? "play.circle.fill" : "moon.fill")
                .foregroundStyle(count > 0 ? Look.accent : Look.muted)
                .accessibilityHidden(true)
            Text(StripMenuRules.working(count, nextFinish: AskBandRules.nextFinish(
                snapshot.board.cards)))
                .lookFont(.body)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            HStack(spacing: -6) {
                ForEach(running.prefix(StripMenuRules.faces)) { agent in
                    LookFace(slug: Cast.character(for: agent), state: .working, size: 20)
                }
            }
            .accessibilityHidden(true)
        }
        .padding(.horizontal, 8)
        .accessibilityElement(children: .combine)
    }

    @ViewBuilder
    private var limits: some View {
        let all = UsageDialRules.windowRings(UsageDialRules.dials(UsageRow.collect(client)))
        if !all.isEmpty {
            ViewThatFits(in: .horizontal) {
                ForEach(Array(UsageDialRules.topBarCandidates(all).enumerated()),
                        id: \.offset) { _, candidate in
                    LookRings(rings: candidate.shown, more: candidate.more,
                              openLimits: { model.onLeave?(.limits) })
                }
            }
        }
    }

    // MARK: - the rows

    @ViewBuilder
    private var rows: some View {
        VStack(alignment: .leading, spacing: 0) {
            StripMenuRow(title: "Show Dark Army", note: "click the strip") {
                model.onLeave?(.window)
            }
            StripMenuRow(title: "Settings…", key: "⌘,") { model.onLeave?(.settings) }
            // Stays open: the row says "until" once the menu bar app has.
            let paused = client.context.settings.notificationsPausedUntil
            StripMenuRow(title: StripMenuRules.pauseTitle(until: paused),
                         note: StripMenuRules.pauseNote(until: paused),
                         noteSpoken: true) {
                model.onPause?(paused <= 0)
            }
            StripMenuRow(title: "Quit Dark Army", key: "⌘Q") { model.onLeave?(.quit) }
            StripMenuLine().padding(.vertical, 4)
            StripMenuRow(title: model.armed ? StripMenuRules.armedStop
                            : SettingsMenuModel.killTitle, danger: true) {
                model.onStop?()
            }
        }
    }
}

struct StripMenuLine: View {
    var body: some View {
        Rectangle().fill(Look.line).frame(height: 1)
            .padding(.horizontal, 8)
            .accessibilityHidden(true)
    }
}

/// One row of the menu; the pointer lights it.
struct StripMenuRow: View {
    let title: String
    var key = ""
    var note = ""
    var noteSpoken = false
    var danger = false
    let action: () -> Void

    @State private var over = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: 12) {
                Text(title)
                    .lookFont(.body)
                    .foregroundStyle(danger ? Look.danger : Look.text)
                Spacer(minLength: 0)
                if !key.isEmpty { LookKeys(key) }
                if !note.isEmpty {
                    Text(note).lookFont(.detail).foregroundStyle(Look.muted)
                        .accessibilityHidden(!noteSpoken)
                }
            }
            .padding(.horizontal, 8)
            .frame(maxWidth: .infinity, minHeight: 28)
            .background(RoundedRectangle(cornerRadius: Look.Radius.field, style: .continuous)
                .fill(Look.selected).opacity(over ? 1 : 0))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .onHover { over = $0 }
    }
}
