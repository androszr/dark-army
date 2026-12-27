import Foundation

/// Which board rows draw their cards as one line each, as one pure rule.
///
/// A tile shows a card's whole summary, which is the right face for a row
/// of a handful and the wrong one for a pile: with 48 cards in Backlog,
/// deciding what is worth starting meant scrolling through paragraphs
/// (13 Nov 2026). A compact row draws every card as a single line in the
/// column's own order — importance first — and a click opens that card's
/// window at once (13 Dec 2026: the in-between tile opened in place was
/// taken away; a reveal glows the line itself).
///
/// Queue is lines whatever the choice (`compact`).
///
/// **One choice for the whole board, made in Settings** (Board ▸ Compact
/// cards, the `board_compact` preference, off by default): every row draws
/// lines or every row draws tiles. A row-by-row switch on the headings was
/// tried the same day and taken back — a board half lines and half tiles
/// has two reading rhythms.
///
/// Foundation only. The phone draws lines too, always and with no choice,
/// by its own smaller rule (`PhoneCardLine`): there is nothing to pin.
enum BoardRowDensity {
    /// The rows that draw as lines while the choice is on: every row the
    /// board has. An id it does not have draws tiles.
    static let rows = ["prep", "backlog", "queue", "in_progress", "done"]

    /// Drawn as lines right now, given the Settings choice. Queue always
    /// draws one card per line: "lowest" means nothing in a grid.
    static func compact(_ id: String, enabled: Bool) -> Bool {
        id == "queue" || (enabled && rows.contains(id))
    }

    /// How one card is drawn.
    enum Face: Equatable {
        /// The full tile, in a row that draws tiles.
        case tile
        /// One line, in a compact row.
        case line
    }

    static func face(compact: Bool) -> Face {
        compact ? .line : .tile
    }

    /// The room a tray of lines takes, known without drawing it; nil where a
    /// line carries a refusal, whose height only a layout can say.
    static func trayHeight(_ items: [BoardTileItem]) -> CGFloat? {
        items.contains { !$0.facts.refusal.isEmpty }
            ? nil : CGFloat(items.count) * BoardCardView.lineHeight
    }
}
