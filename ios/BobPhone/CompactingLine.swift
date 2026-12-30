import SwiftUI

/// The chat's line while its agent compacts: under the working line while the
/// turn runs, alone under an idle agent.
struct CompactingLine: View {
    let name: String
    /// When the compaction began, epoch seconds.
    let since: Double
    var ticking: Bool = true
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        TimelineView(.animation(minimumInterval: CompactingRule.tick, paused: !ticking || scenePhase != .active)) { context in
            let _ = CommChatView.tick()
            if let t = CompactingRule.elapsed(since: since, now: context.date.timeIntervalSince1970) {
                Self.painted(t, still: reduceMotion)
                    .padding(.top, 2)
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel(CompactingRule.spoken(name: name))
            }
        }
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
