import SwiftUI

/// The board's **Live** group (`board.live`, docs/deploy.md *Live*): the last
/// stage of a card's road. A merged Done card whose merge reached the remote
/// lands here for `days` days, then drops out on its own; **Clear** retires
/// every card shown at once. The daemon decides membership; this draws it.
/// The model and its words are in `DeployGroup.swift`, shared with the phone.
struct LiveGroupView: View {
    let client: DaemonClient
    @ObservedObject var feed: BoardFeed
    @ObservedObject var state: BoardState
    var onCard: (String) -> Void = { _ in }

    @State private var folded = false
    @State private var armed = false
    @State private var sending = false
    @State private var report = ""

    private var live: LiveGroup { feed.board.live }
    private var shown: [LiveCard] {
        live.cards.filter { state.showsProject($0.project) }
    }

    var body: some View {
        if live.available && !shown.isEmpty {
            VStack(alignment: .leading, spacing: 0) {
                heading
                if !folded {
                    VStack(alignment: .leading, spacing: 4) {
                        ForEach(shown) { card in row(card) }
                    }
                    .padding(.horizontal, 12)
                    .padding(.vertical, 8)
                }
                Rectangle().fill(Theme.hair).frame(height: 1)
            }
            .padding(.bottom, 6)
            .frame(maxWidth: .infinity, alignment: .leading)
            .onChange(of: shown.map(\.id)) { _, _ in armed = false }
        }
    }

    private var heading: some View {
        VStack(alignment: .leading, spacing: 1) {
            HStack(spacing: 6) {
                Image(systemName: "chevron.down")
                    .font(.system(size: 8, weight: .semibold))
                    .rotationEffect(.degrees(folded ? -90 : 0))
                    .foregroundStyle(Theme.subtle)
                    .accessibilityHidden(true)
                Text("\(LiveRules.title)  \(shown.count)")
                    .font(Theme.prose(11, weight: .semibold))
                    .foregroundStyle(Theme.text)
                Spacer()
            }
            .contentShape(Rectangle())
            .onTapGesture { folded.toggle() }
            .clickable()
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("\(LiveRules.title), \(shown.count) cards, "
                                + (folded ? "folded" : "open"))
            .accessibilityAddTraits([.isHeader, .isButton])
            .accessibilityAction { folded.toggle() }
            Text(LiveRules.caption(days: live.days))
                .font(Theme.prose(10))
                .foregroundStyle(Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
            if !folded {
                HStack(spacing: 8) {
                    Button(LiveRules.clearLabel(count: shown.count, armed: armed)) {
                        if armed { clearAll() } else { armed = true }
                    }
                    .buttonStyle(AlarmOutline(color: Theme.accent))
                    .clickable()
                    .disabled(sending)
                    if armed {
                        Button("Cancel") { armed = false }
                            .buttonStyle(AlarmOutline(variant: .quiet))
                            .clickable()
                    }
                }
                .padding(.top, 10)
            }
            if !report.isEmpty {
                Text(report)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 4)
            }
        }
        .padding(.horizontal, 12)
        .padding(.top, 8)
        .padding(.bottom, 6)
        .frame(maxWidth: .infinity, alignment: .topLeading)
        .background(Theme.bar)
        .overlay(alignment: .bottom) {
            Rectangle().fill(Theme.hair).frame(height: 1)
        }
    }

    private func row(_ card: LiveCard) -> some View {
        Button { onCard(card.id) } label: {
            HStack(spacing: 8) {
                Text(card.title)
                    .font(Theme.prose(12, weight: .semibold))
                    .foregroundStyle(Theme.text)
                    .lineLimit(1)
                Spacer()
                Text("LIVE")
                    .font(Theme.mono(9, weight: .semibold))
                    .foregroundStyle(Theme.phosphor)
                Text(card.project)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
                    .lineLimit(1)
                Text(LiveRules.age(card.deployedAt,
                                   now: Date().timeIntervalSince1970))
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityLabel("\(card.title), live, \(card.project)")
    }

    private func clearAll() {
        armed = false
        sending = true
        report = ""
        Task { @MainActor in
            let result = await client.clearLive()
            sending = false
            report = result.detail
            await client.refresh()
        }
    }
}
