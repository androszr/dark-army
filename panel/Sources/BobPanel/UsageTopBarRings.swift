import SwiftUI

/// The top bar's usage rings: one small ring per window — each account's five
/// hours and seven days — just left of Rebuild & Deploy, on every view.
/// Colour and thresholds are `UsageDialRules`'s only (`UsageDialRings.tint`);
/// the hover is the dial's own details box with the pointed-at window
/// highlighted (`UsageDialButton`, `UsageDialDetails(focus:)`).
///
/// When the bar is too narrow for every ring, `ViewThatFits` falls through
/// the candidates `UsageDialRules.topBarCandidates` names: all, the busiest
/// four, the busiest two, then "+n" alone. The row keeps the default layout
/// priority: a lower one would let the bar's spacer take its room and the row
/// would always fall to "+n".
struct UsageTopBarRings: View {
    @ObservedObject var client: DaemonClient

    private var rings: [UsageDialRules.WindowRing] {
        UsageDialRules.windowRings(UsageDialRules.dials(UsageRow.collect(client)))
    }

    private func emails(for rings: [UsageDialRules.WindowRing]) -> [String: String] {
        var out: [String: String] = [:]
        for ring in rings where ring.dial.provider == "claude" {
            if let bar = ring.dial.outer {
                out[ring.dial.id] = client.context.accountEmails[UsageAccountRules.accountKey(bar)] ?? ""
            }
        }
        return out
    }

    var body: some View {
        let all = rings
        if all.isEmpty {
            EmptyView()
        } else {
            let emails = emails(for: all)
            let candidates = Array(UsageDialRules.topBarCandidates(all).enumerated())
            ViewThatFits(in: .horizontal) {
                ForEach(candidates, id: \.offset) { _, candidate in
                    Self.row(shown: candidate.shown, more: candidate.more, emails: emails,
                             hidden: all.filter { ring in
                                 !candidate.shown.contains { $0.id == ring.id }
                             })
                    .fixedSize()
                }
            }
        }
    }

    static let windowSpacing: CGFloat = 6
    static let accountSpacing: CGFloat = 12

    /// One candidate: each account's rings together (`windowSpacing` apart),
    /// accounts `accountSpacing` apart, then "+n" for what is left out.
    @ViewBuilder
    static func row(shown: [UsageDialRules.WindowRing], more: Int,
                    emails: [String: String],
                    hidden: [UsageDialRules.WindowRing] = []) -> some View {
        let groups = groups(shown)
        HStack(spacing: accountSpacing) {
            ForEach(groups, id: \.id) { group in
                HStack(spacing: windowSpacing) {
                    ForEach(group.rings) { ring in
                        UsageBarRing(ring: ring, email: emails[ring.dial.id] ?? "")
                    }
                }
            }
            if more > 0 {
                Text("+\(more)")
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.dim)
                    // No tooltip (the panel keeps a closed list of them): the
                    // hidden windows are spoken instead.
                    .accessibilityLabel("\(more) more usage windows: "
                        + hidden.map(hiddenWords).joined(separator: ", "))
            }
        }
        .frame(height: UsageBarRing.height)
    }

    private static func hiddenWords(_ ring: UsageDialRules.WindowRing) -> String {
        let figure = UsageChipText.figure(percent: ring.bar.percent, stale: ring.bar.stale)
        return "\(ring.dial.name) \(UsageDialRules.tag(ring.bar)) \(figure)"
    }

    private static func groups(_ rings: [UsageDialRules.WindowRing])
        -> [(id: String, rings: [UsageDialRules.WindowRing])] {
        var out: [(id: String, rings: [UsageDialRules.WindowRing])] = []
        for ring in rings {
            if let last = out.last, last.id == ring.dial.id {
                out[out.count - 1].rings.append(ring)
            } else {
                out.append((ring.dial.id, [ring]))
            }
        }
        return out
    }
}

/// One window as a 14pt ring with its figure beside it, wrapped in the shared
/// hover-and-pin button. The elapsed time is a small dot on the ring's edge.
struct UsageBarRing: View {
    let ring: UsageDialRules.WindowRing
    var email = ""

    static let side: CGFloat = 14
    static let stroke: CGFloat = 2
    static let height: CGFloat = 14
    static let dot: CGFloat = 3
    static let figureGap: CGFloat = 2
    static let figureFont = Theme.mono(10, weight: .medium).monospacedDigit()

    var body: some View {
        let live = UsageDialRules.live(ring.bar)
        UsageDialButton(dial: ring.dial, email: email, place: .topBar,
                        focus: ring.bar.id, spokenLabel: spoken) { lit, pinned in
            HStack(spacing: Self.figureGap) {
                glyph
                    .frame(width: Self.side, height: Self.side)
                Text(live.map { "\(Int($0))" } ?? "–")
                    .font(Self.figureFont)
                    .foregroundStyle(UsageDialRings.tint(live))
                    .lineLimit(1)
                    .fixedSize()
            }
            // The shapes carry the padding, never the label, so the fitted
            // size stays ring + gap + figure.
            .background(Capsule().fill(lit ? SignalTokens.raised : Color.clear).padding(-2))
            .overlay(Capsule().stroke(pinned ? Theme.hair : Color.clear, lineWidth: 1).padding(-2))
            .contentShape(Capsule())
        }
    }

    private var glyph: some View {
        let bar = ring.bar
        let live = UsageDialRules.live(bar)
        let inset = Self.stroke / 2
        return ZStack {
            Circle()
                .inset(by: inset)
                .stroke(live == nil ? Theme.hair.opacity(0.45) : UsageDialRings.tint(live).opacity(0.25),
                        style: StrokeStyle(lineWidth: Self.stroke,
                                           dash: live == nil ? [1.5, 2] : []))
            if let live, live > 0 {
                Circle()
                    .inset(by: inset)
                    .trim(from: 0, to: max(0.015, live / 100))
                    .stroke(UsageDialRings.tint(live),
                            style: StrokeStyle(lineWidth: Self.stroke, lineCap: .round))
                    .rotationEffect(.degrees(270))  // start at 12 o'clock
            }
            if let elapsed = UsageDialRules.elapsed(bar) {
                Circle()
                    .fill(Theme.phosphorBright)
                    .frame(width: Self.dot, height: Self.dot)
                    .offset(y: -(Self.side / 2 - inset))
                    .rotationEffect(.degrees(elapsed * 360))
            }
        }
    }

    /// "Main, 5 hours, 78% used, resets 19:20".
    private var spoken: String {
        let bar = ring.bar
        var words = "\(ring.dial.name), \(UsageDialRules.longName(bar))"
        if let live = UsageDialRules.live(bar) {
            words += ", \(Int(live))% used"
            if let at = bar.resetsAt {
                words += ", " + UsageDialRules.shortReset(at: Date(timeIntervalSince1970: at))
            }
        } else {
            words += ", no live figure"
        }
        return words
    }
}
