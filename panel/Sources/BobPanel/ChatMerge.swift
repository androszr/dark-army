import Combine
import SwiftUI

/// *Review & merge* under a report on exactly one card, where the card itself
/// offers it. The press is the card's own (`BoardCardActions`), with its Undo
/// and its guards, on the card as it is at the press.
@MainActor
final class ChatMerge {
    static let shared = ChatMerge()

    private(set) weak var board: BoardState?
    private(set) weak var client: DaemonClient?

    /// The window's own board and client; once.
    func attach(board: BoardState, client: DaemonClient) {
        self.board = board
        self.client = client
    }

    /// The one card a report is about, where it can be reviewed and merged.
    static func offered(_ cards: [CommChat.ShapeCard], on board: Board) -> String? {
        guard cards.count == 1, let id = cards.first?.id,
              let card = board.cards.first(where: { $0.id == id }),
              CardOffers(card: card, board: BoardChrome(board)).reviewMerge else { return nil }
        return id
    }

    func press(_ cards: [CommChat.ShapeCard]) {
        guard let board, let client,
              let id = Self.offered(cards, on: client.snapshot.board),
              let card = client.snapshot.board.cards.first(where: { $0.id == id }) else { return }
        trackCard("report", "merge")
        BoardCardActions(state: board, client: client).press(.reviewMerge, card, via: .chat)
    }
}

struct ChatMergeVerb: View {
    let cards: [CommChat.ShapeCard]
    @State private var offered = false
    @State private var refusal = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if offered {
                LookVerbButton(verb: LookVerb(id: "merge", title: CardVerbWords.title(.reviewMerge),
                                              role: .outlined,
                                              action: { ChatMerge.shared.press(cards) }), size: .small)
            }
            if !refusal.isEmpty { LookRefused(words: refusal) }
        }
        // Only its own two facts, never the whole board.
        .onReceive(offers) { offered = $0 }
        .onReceive(refusals) { refusal = $0 }
    }

    private var offers: AnyPublisher<Bool, Never> {
        guard cards.count == 1, let client = ChatMerge.shared.client else {
            return Just(false).eraseToAnyPublisher()
        }
        return client.$snapshot.map { [cards] in ChatMerge.offered(cards, on: $0.board) != nil }
            .removeDuplicates().eraseToAnyPublisher()
    }

    private var refusals: AnyPublisher<String, Never> {
        guard cards.count == 1, let id = cards.first?.id, let board = ChatMerge.shared.board else {
            return Just("").eraseToAnyPublisher()
        }
        return board.$refusals.map { $0[id] ?? "" }.removeDuplicates().eraseToAnyPublisher()
    }
}
