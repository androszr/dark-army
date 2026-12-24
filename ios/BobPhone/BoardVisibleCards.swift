import Foundation

/// The Board's cards after the project filter, partitioned for the columns
/// asked for, **once** at the top of a redraw and handed down.
///
/// Foundation-only and generic over the card, so the host pin runs it under
/// `swiftc` on plain values; `BoardView` supplies `BoardCard` and the
/// predicate (`BoardProjects.matches`), so the rule is written once.
struct BoardVisibleCards<Card> {
    private var byProject: [String: [Card]] = [:]

    /// `cards` is the raw list for a column id (`Board.shownCards(in:)`),
    /// asked once per column.
    init(columns: [String], cards: (String) -> [Card], keepProject: (Card) -> Bool) {
        for id in columns {
            byProject[id] = cards(id).filter(keepProject)
        }
    }

    /// What the project filter leaves of a column.
    func visible(in id: String) -> [Card] { byProject[id] ?? [] }

    /// True when any column draws a card.
    var anyVisible: Bool { byProject.values.contains { !$0.isEmpty } }
}
