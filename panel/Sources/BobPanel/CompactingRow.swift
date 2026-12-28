import SwiftUI

/// The chat's line while its agent compacts: under the working line while the
/// turn runs, alone under an idle agent. A tick paints and never lays out
/// (`CommWorkingRow.words`), and it stops while the panel is hidden.
struct CompactingRow: View {
    let name: String
    /// When the compaction began, epoch seconds.
    let since: Double
    var ticking: Bool = true
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.self) private var environment

    /// Wide enough for "Compacting its memory · 59:59" at this size.
    static let wordsWidth: CGFloat = 220

    var body: some View {
        TimelineView(AnimationTimelineSchedule(minimumInterval: CompactingRule.tick, paused: !ticking)) { context in
            if let t = CompactingRule.elapsed(since: since, now: context.date.timeIntervalSince1970) {
                Self.painted(t, still: reduceMotion, lines: Look.muted.color(in: environment))
                    .padding(.top, 4)
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel(CompactingRule.spoken(name: name))
            }
        }
    }

    /// The folding lines, the words and the clock, `t` seconds in.
    static func painted(_ t: Double, still: Bool, lines: Color) -> some View {
        HStack(spacing: 8) {
            CompactingFold(gap: CompactingRule.gap(at: t, still: still), color: lines)
                // As wide as the working row's face and its ring, so the words line up.
                .frame(width: 25)
            Canvas { ctx, size in
                ctx.draw(Text(CompactingRule.line(t))
                            .font(LookType.detail.font().monospacedDigit())
                            .foregroundStyle(Look.muted),
                         at: CGPoint(x: 0, y: size.height / 2), anchor: .leading)
            }
            .frame(width: wordsWidth, height: CommWorkingRow.wordsHeight)
        }
        .accessibilityHidden(true)
    }
}
