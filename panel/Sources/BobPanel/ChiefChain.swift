import Foundation

/// `mission.chief_chain` (`chief_chain.py`): the cards the Chief Agent or one
/// of his Leads started on his hand-off. Every key through the tolerant
/// helpers; a malformed entry is skipped, never the section.
struct ChiefChain: Decodable, Equatable {
    struct Card: Decodable, Equatable {
        var cardId = ""
        /// `chief` (he started it) or `lead` (a Lead did, on his hand-off).
        var by = ""
        /// The tab id of the Lead, `""` when unknown.
        var tab = ""
        var at: Double = 0

        enum CodingKeys: String, CodingKey { case by, tab, at; case cardId = "card_id" }

        init(cardId: String = "", by: String = "", tab: String = "", at: Double = 0) {
            self.cardId = cardId
            self.by = by
            self.tab = tab
            self.at = at
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            cardId = c.value(.cardId, "")
            by = c.value(.by, "")
            tab = c.value(.tab, "")
            at = c.value(.at, 0)
        }
    }

    private struct Lossy<T: Decodable>: Decodable {
        let value: T?
        init(from decoder: Decoder) throws { value = try? T(from: decoder) }
    }

    var cards: [Card] = []

    enum CodingKeys: String, CodingKey { case cards }

    init() {}

    init(cards: [Card]) {
        self.cards = cards
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let rawCards: [Lossy<Card>] = c.value(.cards, [])
        cards = rawCards.compactMap(\.value).filter { !$0.cardId.isEmpty }
    }
}
