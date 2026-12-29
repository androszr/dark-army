import SwiftUI

/// The arrow beside New card: the cards somebody started and closed without
/// saving, kept on this Mac only, and the ways to be rid of them.
struct BoardDraftsMenu: View {
    @ObservedObject var state: BoardState
    let newCard: () -> Void

    var body: some View {
        let shown = state.drafts
        Button("New Card", action: newCard)
            .clickable()
        Section(BoardDraftWords.heading(shown.count)) {
            ForEach(shown) { draft in
                Button(BoardDraftWords.line(draft)
                       + (draft.id == state.stagingId ? " \u{00B7} open now" : "")) {
                    state.resumeDraft(draft)
                }
                    .clickable()
            }
            if !state.draftNotice.isEmpty { Text(state.draftNotice) }
        }
        let going = shown.filter { $0.id != state.stagingId }
        if !going.isEmpty {
            Menu("Delete a Draft") {
                ForEach(going) { draft in
                    Button(BoardDraftWords.line(draft)) { state.askDropDraft(draft) }
                        .clickable()
                }
            }
            Button("Clear All Drafts\u{2026}") { state.askDropAllDrafts() }
                .clickable()
        }
    }
}

enum BoardDraftWords {
    static func heading(_ count: Int) -> String {
        "\(count) \(count == 1 ? "draft" : "drafts") \u{2014} closed without saving"
    }

    /// "Bird song when a link is saved \u{00B7} magpie \u{00B7} 2m ago".
    static func line(_ draft: CardDraft, now: Date = Date()) -> String {
        let project = draft.project.trimmingCharacters(in: .whitespacesAndNewlines)
        return [draft.displayTitle, project.isEmpty ? "Other" : project,
                Format.duration(now.timeIntervalSince1970 - draft.updatedAt) + " ago"]
            .joined(separator: " \u{00B7} ")
    }

    static func question(_ count: Int, title: String,
                         perform: @escaping () -> Void) -> LookAsk {
        let one = count == 1
        return LookAsk(
            id: "drafts",
            title: one ? "Delete the draft \u{201C}\(title)\u{201D}?" : "Delete \(count) drafts?",
            detail: (one ? "Its words and attached files are" : "Their words and attached files are")
                + " removed from this Mac. This cannot be undone.",
            act: one ? "Delete draft" : "Delete \(count) drafts",
            keep: one ? "Keep it" : "Keep them", perform: perform)
    }

    static let changed = "The list of drafts changed, so nothing was deleted."
}
