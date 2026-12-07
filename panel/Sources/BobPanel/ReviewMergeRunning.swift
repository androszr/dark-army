import SwiftUI

/// A running Review & merge, in one place for every surface: the ring of how
/// far the review probably is (`review_merge_estimate`, against earlier
/// Review & merge runs) beside `CardMerge`'s words — `Reviewing… · ~6 min
/// left`, or `Queued · 2nd in line` while it waits its turn. No guess draws
/// the words alone. The caller's font and colour reach the words.
struct ReviewMergeRunning: View {
    let card: BoardCard
    var ring: CGFloat = 11

    var body: some View {
        let estimate = card.reviewMergePlace > 0 ? nil : card.reviewMergeEstimate
        HStack(spacing: 5) {
            if let estimate {
                EstimateRing(fraction: RunEstimate.fraction(estimate),
                             over: estimate.over, size: ring)
            }
            Text(CardMerge.reviewMergeRunningLabel(place: card.reviewMergePlace,
                                                   timeLeft: estimate.map(RunEstimate.timeLeft)))
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(estimate.map { "Review and merge, " + RunEstimate.spoken($0) }
                            ?? CardMerge.reviewMergeRunningLabel(place: card.reviewMergePlace))
    }
}
