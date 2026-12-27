import SwiftUI

/// Summary's progress band: how far along the run is and what it is doing
/// now. The ring and bar are the board's own estimate (`RunEstimate`, the
/// daemon's figure from past runs, drawn verbatim and never aged here); the
/// Now line is `AgentFacts.happening`; the card's journey rail sits under
/// them. With no estimate (fewer than three past runs) the band says so in
/// words and draws no ring.
struct AgentProgressBand<Rail: View>: View {
    let agent: Agent
    let category: Category
    let estimate: RunEstimate.Estimate?
    var asOf: Double = 0
    var ticking: Bool = true
    /// Opens the Card tab, where the helper map lives. nil draws the
    /// helper count as plain words.
    var onHelpers: (() -> Void)? = nil
    @ViewBuilder var rail: () -> Rail

    /// The large line beside the ring: the time left, or "longer than
    /// usual", or nil with no estimate.
    static func headline(_ e: RunEstimate.Estimate?) -> String? {
        guard let e else { return nil }
        return RunEstimate.timeLeft(e)
    }

    /// The dim words under the bar: how far, the usual length and the basis.
    static func detail(_ e: RunEstimate.Estimate) -> String {
        var parts = [RunEstimate.percent(e)]
        if e.expectedSeconds >= 60 {
            parts.append("usually ~\(RunFigures.duration(e.expectedSeconds))")
        }
        parts.append(RunEstimate.basisWords(e))
        return parts.joined(separator: RunFigures.separator)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let estimate, let headline = Self.headline(estimate) {
                Text(headline)
                    .lookFont(.lead)
                    .foregroundStyle(estimate.over ? Look.warning : Look.text)
                    .accessibilityLabel(RunEstimate.spoken(estimate))
                LookProgressBar(value: RunEstimate.fraction(estimate),
                                spoken: RunEstimate.percent(estimate),
                                fill: estimate.over ? Look.warning : Look.accent)
                Text(Self.detail(estimate))
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
            } else if category == .running {
                Text("No estimate yet")
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
            }
            nowLine
            rail()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder private var nowLine: some View {
        if ticking {
            TimelineView(Clocks.SecondHand()) { context in
                happening(now: context.date.timeIntervalSince1970)
            }
        } else {
            happening(now: Date().timeIntervalSince1970)
        }
        if let onHelpers, agent.subagents > 0 {
            LookVerbButton(verb: LookVerb(
                id: "helpers", title: "Show its helpers", role: .plain,
                action: onHelpers), size: .small)
        }
    }

    private func happening(now: Double) -> some View {
        Text("Now: " + AgentFacts.happening(agent: agent, category: category,
                                            asOf: asOf, now: now))
            .lookFont(.detail)
            .foregroundStyle(Look.text)
            .fixedSize(horizontal: false, vertical: true)
    }
}
