import Foundation

/// The Done column's Review & merge all: which cards one press reaches,
/// what its button says and how far a press has come. One rule the Mac's
/// board and the phone's Done page both read; the two copies
/// (`panel/Sources/BobPanel/ReviewMergeAll.swift`,
/// `ios/BobPhone/ReviewMergeAll.swift`) are byte-equal from
/// `enum ReviewMergeAll {` down (`test_review_merge_all_rule.py`).
enum ReviewMergeAll {
    /// Review & merge all: every card the board offers Review & merge on and
    /// nobody holds in line, in the order the board draws them. The column header's bulk button
    /// presses each in turn; the daemon queues the ones whose project is
    /// already starting a helper, so the presses never race each other.
    static func ids(_ cards: [BoardCard]) -> [String] {
        cards.filter {
            CardMerge.reviewMergeOffered(column: $0.column, branch: $0.worktreeBranch,
                               running: $0.reviewMergeRunning,
                               daemonOffers: $0.reviewMergeOffered)
                && CardStateRule.offersReviewMerge($0)
        }.map(\.id)
    }

    /// The bulk button's words: the count, then the confirming question.
    static func label(count: Int, armed: Bool) -> String {
        armed ? "Review and merge all \(count) into main?"
              : "REVIEW & MERGE ALL (\(count))"
    }

    /// A card of a pressed batch that is still at work: its review runs or
    /// waits its turn (`review_merge_running`), or its merge is under way.
    static func busy(_ card: BoardCard) -> Bool {
        card.reviewMergeRunning || card.mergeState == "merging"
            || card.mergeState == "queued"
    }

    /// How far one press has come: the cards of the batch that are finished,
    /// out of the batch. A card is finished once it was refused, left the
    /// board or the Done column, or is no longer at work — having been seen
    /// at work (`seenBusy`), or no longer offered (merged). A card the daemon
    /// has accepted but not yet reported as working is still offered and
    /// idle, so it is not yet counted.
    static func progress(batch: [String], cards: [BoardCard],
                         seenBusy: Set<String>,
                         refused: Set<String>) -> (done: Int, total: Int) {
        let byId = Dictionary(cards.map { ($0.id, $0) },
                              uniquingKeysWith: { a, _ in a })
        let offered = Set(ids(cards))
        let done = batch.filter { id in
            if refused.contains(id) { return true }
            guard let card = byId[id], card.column == "done" else { return true }
            if busy(card) { return false }
            return seenBusy.contains(id) || !offered.contains(id)
        }.count
        return (done, batch.count)
    }

    /// How long a press's refusal lines stay under the button before they
    /// fade away on their own; a newer press replaces them sooner.
    static let refusalsHoldSeconds: UInt64 = 12

    /// The line under the disabled button while a batch is in flight.
    static func progressLine(done: Int, total: Int) -> String {
        "Reviewing and merging — \(done) of \(total) done"
    }
}
