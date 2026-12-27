import SwiftUI

/// The Ship panel's **Live** part (`board.live`, docs/deploy.md *Live*): the last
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
    @State private var asked: LookAsk?
    @State private var sending = false

    private var live: LiveGroup { feed.board.live }
    private var shown: [LiveCard] {
        live.cards.filter { state.showsProject($0.project) }
    }
    private var scopes: [LiveScope] {
        live.scopes.filter { state.showsProject($0.project) }
    }

    var body: some View {
        // The note outlives the rows its press took away.
        let rows = live.available && !shown.isEmpty
        if rows || state.shipNotes[ShipNote.live] != nil {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                if rows { heading }
                if rows && !folded {
                    LookCard {
                        VStack(alignment: .leading, spacing: 0) {
                            ForEach(shown) { card in row(card) }
                        }
                    }
                }
                ShipNote(key: ShipNote.live, notes: $state.shipNotes)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .onChange(of: live.cards.map(\.id)) { _, _ in asked = nil }
            .onChange(of: scopes) { _, _ in asked = nil }
        }
    }

    private var heading: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            VStack(alignment: .leading, spacing: 1) {
                ShipFold(words: "\(LiveRules.title) \u{00B7} \(shown.count)", open: !folded,
                         strong: true) { folded.toggle() }
                    .accessibilityAddTraits(.isHeader)
                Text(LiveRules.caption(days: live.days))
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 4)
            if !folded { clear }
        }
        .padding(.top, 6)
    }

    /// One project's rows or every project's, each asked once.
    private var clear: some View {
        Menu {
            ForEach(scopes) { scope in
                let name = DoneScopeMenu.name(scope.project, root: scope.root,
                                              among: live.scopes.map { ($0.project, $0.root) })
                Button(LiveRules.clearProjectLabel(name, count: scope.count, armed: false)
                       + "\u{2026}") {
                    ask(LiveRules.clearProjectLabel(name, count: scope.count, armed: true),
                        root: scope.root)
                }
            }
            Button(LiveRules.clearEveryLabel(count: live.cards.count, armed: false)
                   + "\u{2026}") {
                ask(LiveRules.clearEveryLabel(count: live.cards.count, armed: true), root: nil)
            }
        } label: {
            Text("Clear")
        }
        .menuStyle(.button)
        .buttonStyle(.look(.quiet, .small))
        .menuIndicator(.hidden)
        .fixedSize()
        .disabled(sending)
        .accessibilityLabel("Clear Live")
        .lookAsk($asked)
    }

    /// A question still fading after the rows moved sends nothing.
    private func ask(_ title: String, root: String?) {
        let read = live.cards.map(\.id)
        asked = LookAsk(id: root ?? "every", title: title, detail: "No card is deleted.",
                        act: "Hide", keep: "Keep") {
            if live.cards.map(\.id) == read { hide(root: root) }
        }
    }

    private func row(_ card: LiveCard) -> some View {
        Button { onCard(card.id) } label: {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                ShipProjectTile(project: card.project)
                VStack(alignment: .leading, spacing: 1) {
                    Text(card.title)
                        .lookFont(.body)
                        .foregroundStyle(Look.text)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                    Text(card.project + " \u{00B7} "
                         + LiveRules.age(card.deployedAt, now: Date().timeIntervalSince1970))
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .padding(.vertical, 5)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityLabel("\(card.title), live, \(card.project)")
    }

    private func hide(root: String?) {
        sending = true
        state.shipNotes[ShipNote.live] = ""
        Task { @MainActor in
            let result = await client.clearLive(root: root)
            sending = false
            state.shipNotes[ShipNote.live] = result.detail.isEmpty ? nil : result.detail
            await client.refresh()
        }
    }
}
