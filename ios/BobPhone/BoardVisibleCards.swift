import Foundation

/// The Board tab's cards after the project filter and the search, partitioned
/// for every column **once** at the top of a redraw and handed down to the
/// rows, headings and select-mode gates, which used to filter the whole board
/// again each (eight call sites, several per column per body).
///
/// Foundation-only and generic over the card, so the host pin runs it under
/// `swiftc` on plain values; `BoardView` supplies `BoardCard` and the two
/// predicates (`BoardProjects.matches`, then `BoardSearch.matches`), so each
/// rule is written exactly once, in `BoardView.swift`. The project filter
/// runs first and its result is kept apart: a row that the project hides
/// says so in words, one that only the search hides says "no cards match".
struct BoardVisibleCards<Card> {
    private var byProject: [String: [Card]] = [:]
    private var bySearch: [String: [Card]] = [:]

    /// `cards` is the raw list for a column id (`Board.cards(in:)`), asked
    /// once per column. Both predicates are applied in one pass per column.
    init(columns: [String], cards: (String) -> [Card],
         keepProject: (Card) -> Bool, keepSearch: (Card) -> Bool) {
        for id in columns {
            let inProject = cards(id).filter(keepProject)
            byProject[id] = inProject
            bySearch[id] = inProject.filter(keepSearch)
        }
    }

    /// What the project filter leaves of a column.
    func projectCards(in id: String) -> [Card] { byProject[id] ?? [] }

    /// What the project filter and then the search leave of a column.
    func visible(in id: String) -> [Card] { bySearch[id] ?? [] }

    /// True when any column draws a card.
    var anyVisible: Bool { bySearch.values.contains { !$0.isEmpty } }
}
