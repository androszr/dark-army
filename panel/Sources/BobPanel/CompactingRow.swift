import SwiftUI

/// The chat's line while its agent compacts, in the working line's place and
/// at its height, so nothing in the chat moves. A tick paints and never lays
/// out (`CommWorkingRow.words`), and it stops while the panel is hidden.
struct CompactingRow: View {
    let name: String
    /// When the compaction began, epoch seconds.
    let since: Double
    var midTurn: Bool = false
    var ticking: Bool = true
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    /// Wide enough for "Compacting its memory · 59:59" at this size.
    static let wordsWidth: CGFloat = 200

    var body: some View {
        HStack(spacing: 8) {
            TimelineView(AnimationTimelineSchedule(minimumInterval: CompactingRule.tick, paused: !ticking)) { context in
                Self.painted(context.date.timeIntervalSince1970 - since, still: reduceMotion)
            }
            if midTurn {
                // Left out where the chat is too narrow; it is still in the
                // help and the VoiceOver label.
                ViewThatFits(in: .horizontal) {
                    Text(CompactingRule.carries)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.faint)
                        .lineLimit(1)
                        .fixedSize()
                    Color.clear.frame(width: 0, height: 0)
                }
            }
        }
        .padding(.top, 4)
        .help(CompactingRule.spoken(name: name, midTurn: midTurn))
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(CompactingRule.spoken(name: name, midTurn: midTurn))
    }

    /// The folding lines, the words and the clock, `t` seconds in.
    static func painted(_ t: Double, still: Bool) -> some View {
        HStack(spacing: 8) {
            CompactingFold(gap: CompactingRule.gap(at: t, still: still), color: Theme.dim)
            Canvas { ctx, size in
                ctx.draw(Text(CompactingRule.line(t))
                            .font(Theme.mono(11).monospacedDigit())
                            .foregroundColor(Theme.dim),
                         at: CGPoint(x: 0, y: size.height / 2), anchor: .leading)
            }
            .frame(width: wordsWidth, height: CommWorkingRow.wordsHeight)
        }
        .accessibilityHidden(true)
    }
}
