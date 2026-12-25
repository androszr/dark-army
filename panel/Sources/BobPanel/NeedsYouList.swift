import SwiftUI

/// The list under the coral label: every entry of `NeedsYou` in inbox order,
/// drawn as its `AskCard`. What can be answered is answered here; the rest
/// opens the way the inbox does.
struct NeedsYouList: View {
    let needs: NeedsYou
    let agents: Agents
    let open: (InboxItem) -> Void
    let close: () -> Void
    /// Dismiss and Dismiss all; nil from a Mac that publishes no dismissals.
    var dismiss: NeedsDismissControls? = nil
    /// The picture the cards are read from; `agents` is its fleet.
    var snapshot = Snapshot()
    @ObservedObject var presses: AskPresses = .shared

    static let width: CGFloat = 380
    static let maxHeight: CGFloat = 420

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text(LookWords.needYou(needs.count))
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                    .accessibilityAddTraits(.isHeader)
                Spacer(minLength: 8)
                if let dismiss, !Inbox.dismissable(needs.items).isEmpty {
                    NeedsDismissAllButton(items: needs.items, controls: dismiss)
                }
                LookKeys(WindowCommands.glyph(.nextWaiting))
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            if needs.items.isEmpty {
                Text("Nothing is waiting on you.")
                    .lookFont(.body)
                    .foregroundStyle(Look.muted)
                    .padding(.horizontal, 12)
                    .padding(.bottom, 12)
            } else {
                ScrollView {
                    VStack(spacing: 8) {
                        ForEach(asks) { ask in entry(ask) }
                    }
                    .padding(.horizontal, 6)
                    .padding(.bottom, 6)
                }
                .frame(maxHeight: Self.maxHeight)
            }
        }
        .frame(width: Self.width)
        .onChange(of: needs.items.map { [$0.id, $0.fp] }) { _, _ in dismiss?.listChanged(needs.items) }
        .onDisappear {
            dismiss?.close()
            presses.showing(.list, false)
        }
        .onAppear { presses.showing(.list, true) }
        // A popover is its own window, so it binds ⌘Z for itself.
        .background {
            if !presses.held.isEmpty { LookUndoChord() }
        }
    }

    /// Every entry as its card, then what was answered and has left.
    private var asks: [Ask] {
        var picture = snapshot
        picture.agents = agents
        let live = AskModel.asks(needs.items, in: picture)
        return live + presses.kept(besides: Set(live.map(\.id)))
    }

    /// One entry, answered in place or opened, with a refused Dismiss's words
    /// under it. Opening closes the list; answering keeps it open. It takes no
    /// keyboard: the keys are the Dashboard's.
    private func entry(_ ask: Ask) -> some View {
        let item = needs.items.first { $0.id == ask.itemID }
        var corner: AnyView?
        if let dismiss, let item, item.wire.dismissable {
            corner = AnyView(NeedsDismissButton(title: item.title) { dismiss.dismiss(item) })
        }
        return VStack(alignment: .leading, spacing: 1) {
            AskCard(ask: ask, from: .list, keyboard: false, wire: item?.wire,
                    live: item != nil, dismiss: corner,
                    open: item.map { item in
                        { _ in
                            close()
                            open(item)
                        }
                    },
                    presses: presses)
            .id(ask.proof)
            if let item, let refusal = dismiss?.refusal(for: item) {
                Text(refusal)
                    .lookFont(.fine)
                    .foregroundStyle(Look.danger)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 8)
            }
        }
    }

    static func age(since: Double, now: Date) -> String {
        let seconds = max(0, Int(now.timeIntervalSince1970 - since))
        if seconds < 60 { return "now" }
        if seconds < 3_600 { return "\(seconds / 60)m" }
        if seconds < 86_400 { return "\(seconds / 3_600)h" }
        return "\(seconds / 86_400)d"
    }
}
