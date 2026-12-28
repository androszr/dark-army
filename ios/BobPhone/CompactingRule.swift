import SwiftUI

// What a chat shows while its agent compacts (`compacting_since` on the row):
// the words, the clock and the folding lines. Byte-equal on the Mac and the
// iPhone; each draws its own line round them.
enum CompactingRule {
    static let title = "Compacting its memory"
    /// The daemon drops a compaction after this (`compaction.LIMIT_SECONDS`);
    /// a client that lost the Mac holds the old start, so it stops here too.
    static let limit: Double = 300
    /// How often the lines and the clock are painted.
    static let tick: TimeInterval = 0.5
    /// The room between the three lines, tick by tick: it folds and opens.
    static let gaps: [CGFloat] = [5, 4, 3, 2, 3, 4]
    static let stillGap: CGFloat = 4

    /// Seconds the line has run; nil when there is nothing to show. A start
    /// ahead of this clock reads as just begun.
    static func elapsed(since: Double, now: Double) -> Double? {
        guard since > 0, now - since < limit else { return nil }
        return max(0, now - since)
    }

    static func clock(_ seconds: Double) -> String {
        let s = Int(max(0, seconds))
        return String(format: "%d:%02d", s / 60, s % 60)
    }

    static func line(_ seconds: Double) -> String { "\(title) · \(clock(seconds))" }

    static func gap(at seconds: Double, still: Bool) -> CGFloat {
        still ? stillGap : gaps[Int(max(0, seconds) / tick) % gaps.count]
    }

    /// The one VoiceOver label, with no clock in it, so it is not read again
    /// every second.
    static func spoken(name: String) -> String { "\(name) is compacting its memory" }
}

/// Three short lines folding together, painted in a fixed frame.
struct CompactingFold: View {
    let gap: CGFloat
    let color: Color

    static let size = CGSize(width: 12, height: 14)

    var body: some View {
        Canvas { ctx, size in
            for step in -1...1 {
                let y = size.height / 2 + CGFloat(step) * gap
                ctx.fill(Path(roundedRect: CGRect(x: 0, y: y - 0.75, width: size.width, height: 1.5),
                              cornerRadius: 0.75), with: .color(color))
            }
        }
        .frame(width: Self.size.width, height: Self.size.height)
        .accessibilityHidden(true)
    }
}
