import SwiftUI

/// The chat's line while its agent compacts, in the working line's place and
/// shaped like it (two lines mid-turn), so nothing in the chat moves.
struct CompactingLine: View {
    let name: String
    /// When the compaction began, epoch seconds.
    let since: Double
    var midTurn: Bool = false
    var ticking: Bool = true
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            TimelineView(.animation(minimumInterval: CompactingRule.tick, paused: !ticking)) { context in
                Self.painted(context.date.timeIntervalSince1970 - since, still: reduceMotion)
            }
            if midTurn {
                // One line at ordinary sizes, so the row keeps the working
                // line's height; it wraps, never cuts.
                Text(CompactingRule.carries)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(ChatInk.faint)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.leading, CompactingFold.size.width + 8)
            }
        }
        .padding(.top, 2)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(CompactingRule.spoken(name: name, midTurn: midTurn))
    }

    /// The folding lines, the words and the clock, `t` seconds in.
    static func painted(_ t: Double, still: Bool) -> some View {
        HStack(spacing: 8) {
            CompactingFold(gap: CompactingRule.gap(at: t, still: still), color: ChatInk.dim)
            Text(CompactingRule.line(t))
                .font(Theme.Text.meta.mono().monospacedDigit())
                .foregroundStyle(ChatInk.dim)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}
