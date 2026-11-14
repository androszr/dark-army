import SwiftUI

/// What the card window is editing, apart from `BoardState` (14 Nov 2026).
/// Every tile and row observes `BoardState`, so a draft living there made each
/// keystroke in the title, summary or instructions re-run the whole board
/// (about 270 cards). Here a keystroke publishes this object alone, and only
/// `BoardCardSheet` and `OutcomeEditor` observe it. The verbs that read and
/// write these slots stay on `BoardState` (`editor.draft`, …); this class has
/// no methods, and `BoardState` keeps no proxy for them on purpose — a proxy
/// would compile at every old call site while the view stopped refreshing.
@MainActor final class CardEditorState: ObservableObject {
    @Published var draft = BoardDraft()
    /// Relative paths (`<stagingId>/<name>`) of files copied for the open
    /// composer. Published so the sheet's list redraws as copies land.
    @Published var stagedAttachments: [String] = []
    /// Outstanding `CardAttachments.stage` copies for *this* `stagingId`.
    /// Save is held while this is > 0; Prepare joins them before sending
    /// the list. Published so the Save button redraws when a copy starts
    /// or lands. Counted per composer: a late `endStaging` from a closed
    /// sheet must not decrement the next one's count.
    @Published var stagingInFlight = 0
}
