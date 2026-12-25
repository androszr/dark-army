import SwiftUI

// The kept draft at the top of Prep, and the short word after the sheet
// closes.

/// Its own small view reading the draft: every keystroke publishes it, and
/// the Board behind the sheet must not redraw with each one.
struct IdeaDraftRow: View {
    @ObservedObject var client: PhoneClient
    @ObservedObject var outbox: OutboxStore
    /// The Board's chosen project, `""` for all.
    let project: String
    @ObservedObject private var presses = CardPress.presses
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    /// The draft this row draws: kept and closed, under All or its own
    /// project.
    static func shown(_ draft: ComposerDraft?, projects: [BoardProject],
                      project: String) -> (title: String, draft: ComposerDraft)? {
        guard let draft else { return nil }
        let own = projects.first { $0.root == draft.projectRoot }?.name ?? ""
        guard BoardProjects.matches(project: own, active: project) else { return nil }
        let typed = draft.title.trimmingCharacters(in: .whitespacesAndNewlines)
        let made = typed.isEmpty ? IdeaCard.title(from: draft.idea) : draft.title
        return (made.isEmpty ? "A new idea" : made, draft)
    }

    var body: some View {
        let projects = client.snapshot.board.available
            ? client.snapshot.board.projects : outbox.catalogueBoard().projects
        if let row = Self.shown(outbox.keptDraft, projects: projects,
                                project: project) {
            card(row.title, draft: row.draft)
                .modifier(BoardListRow())
        }
    }

    private func card(_ title: String, draft: ComposerDraft) -> some View {
        let landing = OutboxStore.landing(
            of: draft.id, receipts: client.receipts.receipts,
            cards: client.snapshot.board.cards,
            held: CardPress.held(card: draft.id) != nil)
        return LookCard {
            AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize,
                          spacing: Look.Size.gap) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(title)
                        .lookFont(.strong)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                    Text(detail(landing))
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityElement(children: .combine)
                trailing(landing)
            }
        }
        .accessibilityAction(named: "Delete draft") {
            guard !landing.locksThePage else { return }
            outbox.clearDraft(deletingPhotos: true)
        }
    }

    private func detail(_ landing: IdeaLanding) -> String {
        if case .refused = landing { return "Planning did not start" }
        return "Draft on this phone"
    }

    @ViewBuilder private func trailing(_ landing: IdeaLanding) -> some View {
        switch landing {
        case .waiting(let word):
            Text(client.queueMark(for: outbox.draft?.id ?? "") ?? word)
                .lookFont(.detail, .semibold)
                .foregroundStyle(Look.muted)
        case .held, .landed:
            EmptyView()
        case .none, .refused:
            DecryptButton("Finish") { PhoneRouter.shared.openComposer() }
                .buttonStyle(.look(.main, .small))
                .accessibilityHint("Opens the draft")
        }
    }
}

/// The word above the tab bar once the sheet has closed: five seconds, with
/// Delete beside "Draft kept". A Plan it now still held shows its Undo
/// instead.
struct IdeaNoteBar: View {
    let note: IdeaNote
    let delete: () -> Void
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        LookBarShell {
            AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize,
                          spacing: Look.Size.gap) {
                Text(note.words)
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.leading, 10)
                    .frame(maxWidth: .infinity, alignment: .leading)
                if note == .kept {
                    DecryptButton("Delete", action: delete)
                        .buttonStyle(.look(.destructive, .small))
                        .accessibilityHint("Throws the draft away")
                }
            }
            .frame(minHeight: Look.Size.main)
        }
    }
}
