import SwiftUI

/// Scan-form age for a fleet row (`12s` / `5m` / `1h`); minutes past the
/// hour are dropped so the figure fits the column. Not `Format.duration`.
enum FleetAge {
    static let width: CGFloat = 36

    static func text(startedAt: Double?, now: Double) -> String {
        guard let start = startedAt, start > 0 else { return "—" }
        let s = Int(max(0, now - start))
        if s < 60 { return "\(s)s" }
        if s < 3600 { return "\(s / 60)m" }
        return "\(s / 3600)h"
    }

    static func spoken(startedAt: Double?, now: Double) -> String {
        guard let start = startedAt, start > 0 else { return "" }
        let s = Int(max(0, now - start))
        if s < 60 { return s == 1 ? "1 second" : "\(s) seconds" }
        if s < 3600 { return s / 60 == 1 ? "1 minute" : "\(s / 60) minutes" }
        return s / 3600 == 1 ? "1 hour" : "\(s / 3600) hours"
    }

    /// Where a row's age counts from: a finished row from the moment it
    /// finished (`finished_at`), every other row, and a finished row an older
    /// Mac sent no stamp for, from its start. Byte-equal in both apps.
    static func anchor(startedAt: Double?, finishedAt: Double, finished: Bool) -> Double? {
        finished && finishedAt > 0 ? finishedAt : startedAt
    }
}

/// A group heading on the list screens that keep the old look.
/// With a `provider` set it opens with that brand's mark, so a heading can
/// say whose readings sit under it.
struct PhoneSectionHeader: View {
    let title: String
    var provider: String? = nil

    var body: some View {
        HStack(spacing: 6) {
            if let provider = provider {
                PhoneProviderMark(provider: provider, size: 10)
                    // The heading beside it already says the name; without
                    // this the row reads "Claude, CLAUDE · SPENDERS".
                    .accessibilityHidden(true)
            }
            Text(title)
                .font(Theme.Text.micro.mono(.semibold))
                .tracking(0.8)
                .foregroundStyle(Theme.faint)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 12)
        .padding(.top, 14)
        .padding(.bottom, 4)
        // A heading is a landmark: the rotor's heading jump is how a screen
        // reader skips a group rather than swiping through it.
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }
}


/// A thin ring filled to an estimated fraction — never a measurement, so it
/// is drawn faint and never closes while the run is still going (the daemon
/// caps the fill). Amber once the run is longer than similar ones took.
struct EstimateRing: View {
    let fraction: Double
    var over = false
    var size: CGFloat = 13
    var lineWidth: CGFloat = 2

    var body: some View {
        ZStack {
            Circle()
                .stroke(Theme.hair, lineWidth: lineWidth)
            Circle()
                .trim(from: 0, to: max(0.02, min(1, fraction)))
                .stroke(over ? Theme.amber : Theme.phosphor,
                        style: StrokeStyle(lineWidth: lineWidth, lineCap: .round))
                .rotationEffect(.degrees(-90))
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}
