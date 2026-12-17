import SwiftUI

/// The board's banner for one project whose automatic starts are paused
/// because its merges keep stopping (`MergeTrip`, the daemon's
/// `merge_trip.py`). Drawn above the column rows for each tripped project the
/// filter shows. The daemon's `line` verbatim — the panel counts nothing —
/// and one **Resume** button: one press, it lets Dark Army's automatic starts
/// carry on at once and starts the count afresh, and nothing but the next trip
/// undoes it. Disabled while the press is in flight; the daemon's refusal, if
/// any, reads under the line.
struct MergeTripBanner: View {
    let trip: MergeTrip
    var refusal: String = ""
    var busy: Bool = false
    let onResume: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .top, spacing: 10) {
                Image(systemName: "pause.circle")
                    .font(.system(size: 12))
                    .foregroundStyle(Theme.attention)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(trip.project.isEmpty ? "Automatic starts paused"
                                              : "\(trip.project) · automatic starts paused")
                        .font(Theme.prose(11, weight: .semibold))
                        .foregroundStyle(Theme.attention)
                    Text(trip.line)
                        .font(Theme.prose(11))
                        .foregroundStyle(Theme.text)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 8)
                Button(busy ? "Resuming…" : "Resume", action: onResume)
                    .buttonStyle(AlarmOutline(variant: .primary, size: 11))
                    .disabled(busy)
                    .clickable(!busy)
                    .reportsKeyboardFocus()
                    .accessibilityLabel("Resume automatic starts in \(trip.project)")
            }
            if !refusal.isEmpty {
                Text(refusal)
                    .font(Theme.prose(11))
                    .foregroundStyle(Theme.attention)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.attention.opacity(0.08))
        .overlay(alignment: .bottom) {
            Rectangle().fill(Theme.hair).frame(height: 1)
        }
        .accessibilityElement(children: .contain)
    }
}
