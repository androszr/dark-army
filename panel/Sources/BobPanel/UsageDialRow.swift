import SwiftUI

/// The right column's usage band as **one dial per account**
/// (`UsageDialRules`): the 5-hour window as the outer ring, the 7-day window
/// as the inner one, the fuller of the two in the centre, and a white tick on
/// each ring at how far through its window the clock is — colour past the
/// tick means the window is being spent faster than time passes. The
/// per-model week (Fable) is one quiet line under the name.
///
/// Hovering a dial opens its details; a click pins them open until the next
/// click or a click elsewhere. Colour keeps the strip's tiers: green, amber
/// from 75%, red from 90%. A window that has already reset draws a dashed
/// track and no arc, never a zero.
///
/// The Dashboard's limits panel keeps the wide chips (`UsageRow`); both read
/// the same list (`UsageRow.collect`).
struct UsageDialRow: View {
    @ObservedObject var client: DaemonClient

    private var dials: [UsageDialRules.Dial] {
        UsageDialRules.dials(UsageRow.collect(client))
    }

    var body: some View {
        let list = dials
        if list.isEmpty {
            Text("No usage reading yet")
                .font(Theme.Text.micro.prose())
                .foregroundStyle(Theme.subtle)
                .frame(maxWidth: .infinity, alignment: .leading)
        } else {
            // Wraps to a second line rather than squeezing: five dials need
            // more than the column's width at its narrowest.
            LazyVGrid(columns: [GridItem(.adaptive(minimum: UsageDialView.width,
                                                   maximum: UsageDialView.width + 12),
                                         spacing: 4, alignment: .top)],
                      alignment: .leading, spacing: 6) {
                ForEach(list) { dial in
                    UsageDialView(dial: dial, email: email(for: dial))
                }
            }
        }
    }

    private func email(for dial: UsageDialRules.Dial) -> String {
        guard dial.provider == "claude", let bar = dial.outer else { return "" }
        return client.context.accountEmails[UsageAccountRules.accountKey(bar)] ?? ""
    }
}

/// One account's dial, with its details on hover and pinned on click.
struct UsageDialView: View {
    let dial: UsageDialRules.Dial
    var email = ""

    static let width: CGFloat = 92
    static let ring: CGFloat = 58

    @State private var hovering = false
    @State private var shown = false
    @State private var pinned = false
    @State private var hoverTask: Task<Void, Never>?

    var body: some View {
        Button {
            pinned.toggle()
            if pinned {
                if !shown { opened(pinned: true) }
                shown = true
            } else {
                shown = hovering
            }
        } label: {
            VStack(spacing: 3) {
                UsageDialRings(dial: dial)
                    .frame(width: Self.ring, height: Self.ring)
                HStack(spacing: 4) {
                    ProviderMark(provider: dial.provider, size: 9)
                    Text(dial.name)
                        .font(Theme.Text.meta.prose(.medium))
                        .foregroundStyle(Theme.phosphorBright)
                        .lineLimit(1)
                        .truncationMode(.tail)
                }
                Text(UsageDialRules.subline(dial))
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.dim)
                    .lineLimit(1)
                    .truncationMode(.tail)
                let minor = UsageDialRules.minorLine(dial)
                if !minor.isEmpty {
                    Text(minor)
                        .font(Theme.Text.micro.mono())
                        .foregroundStyle(Theme.subtle)
                        .lineLimit(1)
                        .truncationMode(.tail)
                }
            }
            .padding(.vertical, 6)
            .padding(.horizontal, 4)
            .frame(width: Self.width)
            .background(
                RoundedRectangle(cornerRadius: 8)
                    .fill(shown || hovering ? SignalTokens.raised : Color.clear))
            .overlay(
                RoundedRectangle(cornerRadius: 8)
                    .stroke(pinned ? Theme.hair : Color.clear, lineWidth: 1))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .onHover { inside in
            hovering = inside
            hoverTask?.cancel()
            if inside {
                // A short wait, so sweeping the pointer across the band does
                // not flash a popover under every dial it crosses.
                hoverTask = Task { @MainActor in
                    try? await Task.sleep(nanoseconds: 350_000_000)
                    guard !Task.isCancelled, hovering, !shown else { return }
                    opened(pinned: false)
                    shown = true
                }
            } else if !pinned {
                shown = false
            }
        }
        .popover(isPresented: Binding(
            get: { shown },
            set: { open in
                shown = open
                if !open { pinned = false }
            }), arrowEdge: .bottom) {
            UsageDialDetails(dial: dial, email: email, pinned: pinned)
        }
        .accessibilityLabel(spoken)
        .accessibilityHint("Shows this account's usage windows")
    }

    private func opened(pinned: Bool) {
        PanelAnalytics.track("usage_dial_opened", [
            "provider": ["claude", "codex", "grok"].contains(dial.provider) ? dial.provider : "other",
            "pinned": pinned,
            "worst": UsageDialRules.worst(dial).rawValue,
        ])
    }

    private var spoken: String {
        let parts = (dial.rings + dial.minor).map { bar in
            "\(UsageDialRules.longName(bar)) \(UsageChipText.figure(percent: bar.percent, stale: bar.stale))"
        }
        return "\(dial.name) usage: " + parts.joined(separator: ", ")
    }
}

/// The two rings, the time ticks and the centre figure.
struct UsageDialRings: View {
    let dial: UsageDialRules.Dial

    static let outerWidth: CGFloat = 5
    static let innerWidth: CGFloat = 3.5
    /// The gap between the two rings.
    static let gap: CGFloat = 3

    static func tint(_ percent: Double?) -> Color {
        switch UsageDialRules.tier(percent) {
        case .critical: return Theme.danger
        case .tight: return Theme.attention
        case .calm: return Theme.phosphor
        case .unknown: return Theme.faint
        }
    }

    var body: some View {
        GeometryReader { geo in
            let side = min(geo.size.width, geo.size.height)
            let outerInset = Self.outerWidth / 2
            let innerInset = Self.outerWidth + Self.gap + Self.innerWidth / 2
            ZStack {
                if let outer = dial.outer {
                    ring(outer, width: Self.outerWidth, inset: outerInset,
                         thick: dial.inner == nil, side: side)
                }
                if let inner = dial.inner {
                    ring(inner, width: Self.innerWidth, inset: innerInset,
                         thick: false, side: side)
                }
                centre
            }
            .frame(width: side, height: side)
        }
    }

    @ViewBuilder
    private func ring(_ bar: UsageBar, width: CGFloat, inset: CGFloat,
                      thick: Bool, side: CGFloat) -> some View {
        let w = thick ? width + 1 : width
        let live = UsageDialRules.live(bar)
        ZStack {
            Circle()
                .inset(by: inset)
                .stroke(Theme.hair.opacity(0.45),
                        style: StrokeStyle(lineWidth: w,
                                           dash: live == nil ? [2, 3] : []))
            if let live, live > 0 {
                Circle()
                    .inset(by: inset)
                    .trim(from: 0, to: max(0.015, live / 100))
                    .stroke(Self.tint(live),
                            style: StrokeStyle(lineWidth: w, lineCap: .round))
                    .rotationEffect(.degrees(-90))
            }
            if let elapsed = UsageDialRules.elapsed(bar) {
                // The clock's position in the window: a short white tick
                // across the ring, from 12 o'clock clockwise.
                Rectangle()
                    .fill(Theme.phosphorBright)
                    .frame(width: 1.5, height: w + 3)
                    .offset(y: -(side / 2 - inset))
                    .rotationEffect(.degrees(elapsed * 360))
            }
        }
    }

    private var centre: some View {
        let bar = UsageDialRules.centre(dial)
        let live = bar.flatMap(UsageDialRules.live)
        return VStack(spacing: 0) {
            Text(live.map { "\(Int($0))%" } ?? "–")
                .font(Theme.mono(12, weight: .semibold).monospacedDigit())
                .foregroundStyle(Self.tint(live))
            Text(bar.map(UsageDialRules.tag) ?? "no read")
                .font(Theme.Text.micro.mono())
                .foregroundStyle(Theme.subtle)
                .lineLimit(1)
                .minimumScaleFactor(0.8)
        }
        .frame(width: 34)
    }
}

/// The popover: one row per window — its bar with the time tick, when it
/// resets, the pace, and how old the figure is — then where it came from.
struct UsageDialDetails: View {
    let dial: UsageDialRules.Dial
    var email = ""
    var pinned = false

    private var title: String {
        switch dial.provider {
        case "claude": return "Claude · \(dial.name)"
        case "grok": return "Grok Build"
        default: return dial.name
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline) {
                ProviderMark(provider: dial.provider, size: 10)
                Text(title)
                    .font(Theme.Text.body.prose(.semibold))
                    .foregroundStyle(Theme.phosphorBright)
                Spacer(minLength: 12)
                Text(pinned ? "pinned" : "click to pin")
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.subtle)
            }
            if !email.isEmpty {
                Text(email)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.subtle)
            }
            ForEach(dial.rings) { bar in
                row(bar, minor: false)
            }
            if !dial.minor.isEmpty {
                Divider()
                ForEach(dial.minor) { bar in
                    row(bar, minor: true)
                }
            }
            if dial.provider == "grok", dial.inner == nil {
                Text("Grok has no 5-hour window.")
                    .font(Theme.Text.micro.prose())
                    .foregroundStyle(Theme.subtle)
            }
        }
        .padding(14)
        .frame(width: 300)
        .background(SignalTokens.raised)
    }

    @ViewBuilder
    private func row(_ bar: UsageBar, minor: Bool) -> some View {
        let live = UsageDialRules.live(bar)
        let tint = UsageDialRings.tint(live)
        VStack(alignment: .leading, spacing: 5) {
            HStack {
                Text(UsageDialRules.longName(bar))
                    .font((minor ? Theme.Text.micro : Theme.Text.meta).prose())
                    .foregroundStyle(Theme.dim)
                Spacer()
                Text(UsageChipText.figure(percent: bar.percent, stale: bar.stale))
                    .font((minor ? Theme.Text.micro : Theme.Text.meta).mono(.semibold))
                    .foregroundStyle(tint)
            }
            if !minor {
                GeometryReader { geo in
                    ZStack(alignment: .leading) {
                        Capsule().fill(Theme.hair.opacity(0.45))
                        if let live {
                            Capsule().fill(tint)
                                .frame(width: max(3, geo.size.width * live / 100))
                        }
                        if let elapsed = UsageDialRules.elapsed(bar) {
                            Rectangle().fill(Theme.phosphorBright)
                                .frame(width: 1.5, height: 11)
                                .offset(x: geo.size.width * elapsed - 0.75)
                        }
                    }
                }
                .frame(height: 5)
            }
            HStack(alignment: .firstTextBaseline) {
                Text(resetWords(bar))
                    .foregroundStyle(Theme.subtle)
                Spacer(minLength: 8)
                let pace = UsageDialRules.pace(bar)
                Text(UsageDialRules.paceWords(pace))
                    .foregroundStyle(paceTint(pace))
            }
            .font(Theme.Text.micro.prose())
            .lineLimit(1)
            if let note = UsageChipText.ageNote(asOf: bar.asOf, source: bar.source) {
                Text(note + sourceSuffix(bar))
                    .font(Theme.Text.micro.prose())
                    .foregroundStyle(Theme.subtle)
            } else if !minor, !UsageDialRules.sourceWords(bar.source).isEmpty {
                Text("from " + UsageDialRules.sourceWords(bar.source))
                    .font(Theme.Text.micro.prose())
                    .foregroundStyle(Theme.subtle)
            }
        }
    }

    private func sourceSuffix(_ bar: UsageBar) -> String {
        let words = UsageDialRules.sourceWords(bar.source)
        return words.isEmpty ? "" : " · from \(words)"
    }

    private func resetWords(_ bar: UsageBar) -> String {
        if bar.stale { return "already reset — the figure held is wrong" }
        guard let at = bar.resetsAt else { return "no reset time" }
        let when = UsageResetText.label(at: Date(timeIntervalSince1970: at))
        return "\(when) · \(UsageDialRules.countdown(to: at))"
    }

    private func paceTint(_ pace: UsageDialRules.Pace?) -> Color {
        switch pace {
        case .ahead?: return Theme.attention
        case .behind?: return Theme.phosphor
        default: return Theme.subtle
        }
    }
}
