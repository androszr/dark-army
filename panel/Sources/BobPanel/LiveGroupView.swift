import SwiftUI

/// The board's **Live** group (`board.live`, docs/deploy.md *Live*): the last
/// stage of a card's road. A merged Done card whose merge reached the remote
/// lands here for `days` days, then drops out on its own; **Clear** retires
/// one project's rows, or every project's, and deletes no card. The daemon decides membership; this draws it.
/// The model and its words are in `DeployGroup.swift`, shared with the phone.
struct LiveGroupView: View {
    let client: DaemonClient
    @ObservedObject var feed: BoardFeed
    @ObservedObject var state: BoardState
    var onCard: (String) -> Void = { _ in }

    @State private var folded = false
    /// The armed button: a project's root, or `every`.
    @State private var armed: String?
    private static let every = "*every*"
    @State private var sending = false
    @State private var report = ""

    private var live: LiveGroup { feed.board.live }
    private var shown: [LiveCard] {
        live.cards.filter { state.showsProject($0.project) }
    }
    private var scopes: [LiveScope] {
        live.scopes.filter { state.showsProject($0.project) }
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
            .onChange(of: live.cards.map(\.id)) { _, _ in armed = nil }
            .onChange(of: scopes) { _, _ in armed = nil }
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
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(scopes) { scope in
                        clearRow(scope.root, root: scope.root,
                                 label: LiveRules.clearProjectLabel(
                                    DoneScopeMenu.name(
                                        scope.project, root: scope.root,
                                        among: live.scopes.map {
                                            ($0.project, $0.root)
                                        }),
                                    count: scope.count,
                                    armed: armed == scope.root))
                    }
                    clearRow(Self.every, root: nil,
                             label: LiveRules.clearEveryLabel(
                                count: live.cards.count,
                                armed: armed == Self.every))
                    if armed != nil {
                        Text("No card is deleted.")
                            .font(Theme.prose(10))
                            .foregroundStyle(Theme.muted)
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

    /// One armed-then-confirmed clear.
    private func clearRow(_ id: String, root: String?,
                          label: String) -> some View {
        HStack(spacing: 8) {
            Button(label) {
                if armed == id { clear(root: root) } else { armed = id }
            }
            .buttonStyle(AlarmOutline(color: Theme.accent))
            .clickable()
            .disabled(sending)
            if armed == id {
                Button("Cancel") { armed = nil }
                    .buttonStyle(AlarmOutline(variant: .quiet))
                    .clickable()
            }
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

    private func clear(root: String?) {
        armed = nil
        sending = true
        report = ""
        Task { @MainActor in
            let result = await client.clearLive(root: root)
            sending = false
            report = result.detail
            await client.refresh()
        }
    }
}
