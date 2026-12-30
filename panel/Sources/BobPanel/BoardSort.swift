import Foundation

/// How the cards stand inside each column of the board. Only what is seen:
/// the Queue's places and what starts next are the daemon's and never read
/// this.
///
/// Plain strings and numbers, Foundation only: the phone carries a byte copy
/// in `ios/BobPhone/BoardSort.swift` from the enum down, and
/// `test_mac_board_columns.py` holds the two equal.
enum BoardSort: String, CaseIterable {
    case score, epic, name, added, project

    /// What one card is sorted on.
    struct Card: Equatable {
        var id: String
        var title: String
        /// An epic the board knows; "" for none.
        var epic: String
        var epicTitle: String
        var project: String
        /// 0 for unscored.
        var score: Int
        var addedAt: Double
    }

    /// The stored name; anything unknown is Score.
    static func named(_ raw: String) -> BoardSort {
        BoardSort(rawValue: raw) ?? .score
    }

    /// The word the menu and Settings show.
    var word: String {
        switch self {
        case .score: return "Score"
        case .epic: return "Epic"
        case .name: return "Name"
        case .added: return "Date added"
        case .project: return "Project"
        }
    }

    /// What the title line says; "" for the usual order.
    static func words(_ sort: BoardSort, turned: Bool) -> String {
        if ranksByHand(sort, turned: turned) { return "" }
        return "sorted by " + sort.word.lowercased() + (turned ? ", turned round" : "")
    }

    /// A drag inside a column ranks only under Score, the usual way round.
    static func ranksByHand(_ sort: BoardSort, turned: Bool) -> Bool {
        sort == .score && !turned
    }

    /// Why a card stays where it was.
    static func refusal(_ sort: BoardSort, turned: Bool) -> String {
        if sort == .score {
            return "The board is turned round. Turn it back to rank cards by hand."
        }
        return "The board is sorted by " + sort.word.lowercased()
            + ". Choose Score to rank cards by hand."
    }

    /// The ids in the order to draw them. `cards` come in the board's own
    /// order (score, place, date, id), which ties keep, turned round or not.
    /// A card with nothing to sort by stands last either way.
    static func order(_ cards: [Card], by sort: BoardSort, turned: Bool) -> [String] {
        if ranksByHand(sort, turned: turned) { return cards.map(\.id) }
        let keyed = cards.enumerated().map { Key(card: $0.element, at: $0.offset, sort: sort) }
        return keyed.sorted { a, b in
            if a.missing != b.missing { return b.missing }
            if !a.missing {
                if a.number != b.number { return turned != (a.number < b.number) }
                if a.text != b.text { return turned != (a.text < b.text) }
                if a.apart != b.apart { return turned != (a.apart < b.apart) }
            }
            return a.at < b.at
        }.map(\.id)
    }

    /// One card's key, worked out once before the sort.
    private struct Key {
        var id: String
        var at: Int
        var missing = false
        var number = 0.0
        var text = ""
        /// Keeps two epics of one name apart.
        var apart = ""

        init(card: Card, at: Int, sort: BoardSort) {
            id = card.id
            self.at = at
            switch sort {
            case .score:
                missing = card.score <= 0
                number = -Double(card.score)
            case .epic:
                missing = card.epic.isEmpty
                text = Self.folded(card.epicTitle)
                apart = card.epic
            case .name:
                missing = card.title.isEmpty
                text = Self.folded(card.title)
            case .added:
                missing = card.addedAt <= 0
                number = -card.addedAt
            case .project:
                missing = card.project.isEmpty
                text = Self.folded(card.project)
            }
        }

        /// No locale, so the Mac and the phone order alike in any language.
        static func folded(_ words: String) -> String {
            words.folding(options: [.caseInsensitive, .diacriticInsensitive], locale: nil)
        }
    }

    /// The last answer, held while the cards, the choice and the direction
    /// are equal, so a redraw compares and does not sort.
    final class Memo {
        private var cards: [Card] = []
        private var sort = BoardSort.score
        private var turned = false
        private var held: [String]?
        /// The sorts actually run.
        private(set) var sorts = 0

        func order(_ cards: [Card], by sort: BoardSort, turned: Bool) -> [String] {
            if let held, sort == self.sort, turned == self.turned, cards == self.cards {
                return held
            }
            let out = BoardSort.order(cards, by: sort, turned: turned)
            if !BoardSort.ranksByHand(sort, turned: turned) { sorts += 1 }
            (self.cards, self.sort, self.turned, held) = (cards, sort, turned, out)
            return out
        }
    }
}
