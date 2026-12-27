import Foundation

/// The board's filters and the card a jump named, as the labels in the
/// toolbar's search field, and back (`docs/panel-window-contract.md`,
/// *Searching and picking cards*). Pure.
enum BoardSearchTokens {
    enum Kind: Equatable {
        case facet(BoardFacets.Facet, String)
        case project(String)
        case goal
        case card
    }

    struct Token: Equatable {
        var kind: Kind
        var words: String

        var id: String {
            switch kind {
            case .facet(let facet, let value): return "\(facet.rawValue):\(value)"
            case .project(let name): return "project:\(name)"
            case .goal: return "goal"
            case .card: return "card"
            }
        }
    }

    /// Needs you, projects, the goal, kind, area, assistant, added by, and
    /// the card a jump named.
    static func tokens(facets: BoardFacets.Selection, projects: [String], goal: String,
                       query: String, cards: [BoardCard],
                       areaName: (String) -> String) -> [Token] {
        let chips = BoardFacets.chips(facets, areaName: areaName)
        func of(_ facet: BoardFacets.Facet) -> [Token] {
            chips.filter { $0.facet == facet }
                .map { Token(kind: .facet($0.facet, $0.value), words: $0.label) }
        }
        var out = of(.needsYou)
        out += projects.map { Token(kind: .project($0), words: $0.isEmpty ? "Other" : $0) }
        if !goal.isEmpty {
            let title = cards.first { $0.id == goal }?.title ?? ""
            out.append(Token(kind: .goal, words: title.isEmpty ? "Goal" : title))
        }
        for facet in [BoardFacets.Facet.kind, .area, .tool, .source] { out += of(facet) }
        if let words = cardWords(query, cards: cards) {
            out.append(Token(kind: .card, words: words))
        }
        return out
    }

    /// The card a `#card` search names, or how many; nil for ordinary words.
    static func cardWords(_ query: String, cards: [BoardCard]) -> String? {
        guard let named = CardToken.parseAll(query) else { return nil }
        if named.count > 1 { return "\(named.count) cards" }
        let title = cards.first { CardToken.matches(token: named[0], cardId: $0.id) }?.title ?? ""
        return title.isEmpty ? "Card not on the board" : title
    }

    /// What the field shows as typed text: a named card is a label instead.
    static func text(_ query: String) -> String {
        CardToken.parseAll(query) == nil ? query : ""
    }

    /// Whether somebody typed something to look for.
    static func typed(_ query: String) -> Bool {
        !text(query).trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    /// "2 cards match" while words or filters narrow the board, else nil.
    /// The project alone is the sidebar's choice and says nothing here.
    static func matchLine(_ count: Int, narrowed: Bool) -> String? {
        guard narrowed else { return nil }
        return count == 1 ? "1 card matches" : "\(count) cards match"
    }

    /// The labels the field took away.
    static func removed(_ all: [Token], left: Set<String>) -> [Token] {
        all.filter { !left.contains($0.id) }
    }
}
