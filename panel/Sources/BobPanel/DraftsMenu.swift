import SwiftUI

/// The arrow beside New card: the cards somebody started and closed without
/// saving, kept on this Mac only, and the ways to be rid of them.
struct BoardDraftsMenu: View {
    @ObservedObject var state: BoardState
    @ObservedObject private var presses = LookPresses.shared
    let newCard: () -> Void

    init(state: BoardState, newCard: @escaping () -> Void) {
        _state = ObservedObject(wrappedValue: state)
        self.newCard = newCard
    }

    var body: some View {
        let shown = state.shownDrafts(held: presses.current?.id)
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
                    Button(BoardDraftWords.line(draft)) { state.dropDraft(draft) }
                        .clickable()
                }
            }
            Button("Clear All Drafts") { state.dropAllDrafts() }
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

    static let changed = "The list of drafts changed, so nothing was deleted."
}
