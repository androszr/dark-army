import Foundation

/// One press of Review & merge for several cards, and what became of each.
/// In memory only: every card keeps its own state on the board. It stays
/// until the person closes it (`docs/panel-window-contract.md`, *Above,
/// beside and at the end of the columns*).
struct BoardMergeRun: Equatable {
    /// This press's cards first, then an earlier run's that are not merged.
    var ids: [String]
    /// The cards this press sends, in order, and how many have gone.
    var batch: [String]
    var sent = 0
    var sending = true
    /// *Stop*: the rest of the batch is not sent.
    var stopped = false
    /// Why a card was turned down, in the daemon's words.
    var notes: [String: String] = [:]
    /// Sent and not yet picked up: the card's facts as they were
    /// (`BoardState.verbMark`), by id.
    var waiting: [String: String] = [:]
    /// Kept for a card that has left the board.
    var titles: [String: String] = [:]

    struct Row: Equatable, Identifiable {
        let id: String
        let title: String
        let words: String
        let outcome: MergeRunRule.Outcome
    }

    /// "1 of 3 sent".
    var sendingWords: String { "\(sent) of \(batch.count) sent" }

    /// The cards something is still going to happen to by itself.
    func active(_ cards: [String: BoardCard],
                reading: (BoardCard) -> CardStateReading) -> Set<String> {
        var out = Set(waiting.keys)
        if sending && !stopped { out.formUnion(batch.dropFirst(sent)) }
        for id in ids {
            if let card = cards[id], MergeRunRule.underWay(reading(card).kind) { out.insert(id) }
        }
        return out
    }

    func rows(_ cards: [String: BoardCard], archiveReady: Bool, refusals: [String: String] = [:],
              reading: (BoardCard) -> CardStateReading) -> [Row] {
        let active = active(cards, reading: reading)
        return ids.map { id in
            let card = cards[id]
            let now = card.map(reading)
            let note = active.contains(id) ? ""
                : [notes[id] ?? "", refusals[id] ?? ""].first { !$0.isEmpty } ?? ""
            let outcome = MergeRunRule.outcome(MergeRunRule.Card(
                present: card?.column == "done", merged: card?.mergeState == "merged" || now?.kind == .live,
                needsYou: !active.contains(id)
                    && (now.map { $0.waitsOnPerson && $0.kind != .ready } ?? false),
                note: note,
                // Nothing under way, no press on its way and not merged:
                // nothing is going to happen to it by itself.
                idle: !active.contains(id), archiveReady: archiveReady))
            var words = note
            if words.isEmpty, let now, now.kind != .ready {
                words = now.detail.isEmpty ? now.headline : now.detail
            }
            if words.isEmpty { words = card?.mergeLine ?? "" }
            if words.isEmpty {
                words = batch.dropFirst(sent).contains(id) ? "It was not sent."
                    : "It was not merged. Try again."
            }
            return Row(id: id, title: card?.title ?? titles[id] ?? "", words: words,
                       outcome: outcome)
        }
    }

    /// The board as it is now: a press that was picked up no longer waits,
    /// and a card at work again keeps no old refusal.
    mutating func note(_ cards: [String: BoardCard]) {
        for (id, mark) in waiting {
            guard let card = cards[id], BoardState.verbMark(card) == mark else {
                waiting[id] = nil
                continue
            }
        }
        for id in ids where cards[id].map(ReviewMergeAll.busy) == true { notes[id] = nil }
    }
}
