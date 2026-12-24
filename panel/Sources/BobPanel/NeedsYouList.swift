import SwiftUI

/// The list under the coral label: every entry of `NeedsYou` in inbox order,
/// with the agent's face, the inbox's words and how long it has waited. A
/// press opens it the way the inbox does; the list answers nothing.
struct NeedsYouList: View {
    let needs: NeedsYou
    let agents: Agents
    let open: (InboxItem) -> Void
    let close: () -> Void
    /// Dismiss and Dismiss all; nil from a Mac that publishes no dismissals.
    var dismiss: NeedsDismissControls? = nil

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
                    VStack(spacing: 2) {
                        ForEach(needs.items) { item in entry(item) }
                    }
                    .padding(.horizontal, 6)
                    .padding(.bottom, 6)
                }
                .frame(maxHeight: Self.maxHeight)
            }
        }
        .frame(width: Self.width)
        .onChange(of: needs.items.map { [$0.id, $0.fp] }) { _, _ in dismiss?.listChanged(needs.items) }
        .onDisappear { dismiss?.close() }
    }

    /// The row's open button, its Dismiss beside it, and a refusal under
    /// both.
    private func entry(_ item: InboxItem) -> some View {
        VStack(alignment: .leading, spacing: 1) {
            HStack(spacing: 2) {
                if let dismiss, item.wire.dismissable {
                    row(item)
                        .accessibilityAction(named: "Dismiss") { dismiss.dismiss(item) }
                    NeedsDismissButton(title: item.title) { dismiss.dismiss(item) }
                } else {
                    row(item)
                }
            }
            if let refusal = dismiss?.refusal(for: item) {
                Text(refusal)
                    .lookFont(.fine)
                    .foregroundStyle(Look.danger)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 8)
            }
        }
    }

    private func row(_ item: InboxItem) -> some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.icon, style: .continuous)
        return Button {
            close()
            open(item)
        } label: {
            HStack(spacing: 10) {
                face(item)
                VStack(alignment: .leading, spacing: 1) {
                    Text(item.title)
                        .lookFont(.body, .semibold)
                        .foregroundStyle(Look.text)
                        .lineLimit(1)
                    Text([item.kind.word, item.detail].filter { !$0.isEmpty }
                            .joined(separator: " · "))
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .lineLimit(2)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                if item.since > 0 {
                    TimelineView(.periodic(from: .now, by: 60)) { context in
                        Text(Self.age(since: item.since, now: context.date))
                            .lookFont(.fine)
                            .monospacedDigit()
                            .foregroundStyle(Look.muted)
                    }
                }
            }
            .padding(.horizontal, 8)
            .padding(.vertical, 6)
            .contentShape(shape)
        }
        .buttonStyle(LookBareStyle(shape: shape))
        .clickable()
        .accessibilityElement(children: .combine)
    }

    @ViewBuilder
    private func face(_ item: InboxItem) -> some View {
        if let (agent, _) = agents.row(session: item.sessionId) {
            LookFace(slug: Cast.character(for: agent), state: .needsYou, size: 28)
        } else {
            Image(systemName: "hand.raised.fill")
                .foregroundStyle(Look.needsYou)
                .frame(width: 35, height: 35)
                .accessibilityHidden(true)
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
