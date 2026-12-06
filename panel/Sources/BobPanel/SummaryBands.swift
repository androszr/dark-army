import SwiftUI

/// Summary's first band when the session is waiting on a person: amber, at
/// the top, naming what kind of ask it is and holding the ask's own bars —
/// the permission bar, the answer buttons, the reply box — drawn by
/// `StdoutPane` with its message hidden, exactly as the Terminal tab's strip
/// draws them. The pane below it then skips those bars (`barsAbove`), so
/// nothing is offered twice.
struct NeedsYouBand<Bars: View>: View {
    let agent: Agent
    let prompt: PermissionPrompt?
    let card: Notification?
    @ViewBuilder var bars: () -> Bars

    /// The band's heading word for what is being asked.
    static func kind(permission: Bool, choices: Bool) -> String {
        if permission { return "PERMISSION" }
        if choices { return "QUESTION" }
        return "YOUR TURN"
    }

    /// The ask's own words, when the bars below do not already carry them:
    /// the notification's sentence, else a single question's text. Several
    /// questions draw their own headings in the bars.
    static func ask(notice: String, questions: Int, question: String) -> String {
        let notice = notice.trimmingCharacters(in: .whitespacesAndNewlines)
        if !notice.isEmpty { return notice }
        guard questions <= 1 else { return "" }
        return question.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private var askText: String {
        let notice = (card.map { $0.isGenericWait ? "" : $0.message }) ?? ""
        return Self.ask(notice: notice, questions: agent.questionList.count,
                        question: agent.question.text)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("NEEDS YOU · " + Self.kind(permission: prompt != nil,
                                            choices: !agent.question.options.isEmpty))
                .font(Theme.mono(10, weight: .semibold))
                .tracking(0.8)
                .foregroundStyle(Theme.needsYou)
                .accessibilityAddTraits(.isHeader)
            if !askText.isEmpty {
                MemoizedCodexOutput(source: askText).equatable()
                    .foregroundStyle(Theme.text)
                    .fixedSize(horizontal: false, vertical: true)
            }
            bars()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
        .background(Theme.needsYou.opacity(0.08))
        .overlay(Rectangle().strokeBorder(Theme.needsYou, lineWidth: 1))
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
    }
}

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

    /// The dim words after it: the usual length and the basis.
    static func detail(_ e: RunEstimate.Estimate) -> String {
        var parts: [String] = []
        if e.expectedSeconds >= 60 {
            parts.append("usually ~\(RunFigures.duration(e.expectedSeconds))")
        }
        parts.append(RunEstimate.basisWords(e))
        return parts.joined(separator: RunFigures.separator)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .center, spacing: 14) {
                if let estimate {
                    ZStack {
                        EstimateRing(fraction: RunEstimate.fraction(estimate),
                                     over: estimate.over, size: 48, lineWidth: 5)
                        Text(RunEstimate.percent(estimate).replacingOccurrences(of: "~", with: ""))
                            .font(Theme.mono(11, weight: .semibold))
                            .foregroundStyle(Theme.text)
                    }
                    .accessibilityHidden(true)
                }
                VStack(alignment: .leading, spacing: 4) {
                    if let estimate, let headline = Self.headline(estimate) {
                        HStack(alignment: .firstTextBaseline, spacing: 8) {
                            Text(headline)
                                .font(Theme.prose(18, weight: .semibold))
                                .foregroundStyle(estimate.over ? Theme.amber : Theme.text)
                            Text(Self.detail(estimate))
                                .font(Theme.mono(11))
                                .foregroundStyle(Theme.dim)
                        }
                        .accessibilityElement(children: .ignore)
                        .accessibilityLabel(RunEstimate.spoken(estimate))
                    }
                    nowLine
                }
                Spacer(minLength: 0)
            }
            if let estimate {
                GeometryBar(fraction: RunEstimate.fraction(estimate), over: estimate.over)
            }
            rail()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
        .background(Theme.bar)
        .overlay(alignment: .bottom) { Rectangle().fill(Theme.hair).frame(height: 1) }
    }

    @ViewBuilder private var nowLine: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Text("Now:").foregroundStyle(Theme.faint)
            if ticking {
                TimelineView(Clocks.SecondHand()) { context in
                    happening(now: context.date.timeIntervalSince1970)
                }
            } else {
                happening(now: Date().timeIntervalSince1970)
            }
            if let onHelpers, agent.subagents > 0 {
                Button(action: onHelpers) {
                    Text("helper map →")
                        .foregroundStyle(Theme.phosphor)
                        .quietHover()
                }
                .buttonStyle(.plain)
                .clickable()
                .accessibilityLabel("Show who this session works with, on the Card tab")
            }
        }
        .font(Theme.mono(11))
    }

    private func happening(now: Double) -> some View {
        Text(AgentFacts.happening(agent: agent, category: category, asOf: asOf, now: now))
            .foregroundStyle(Theme.phosphorBright)
            .fixedSize(horizontal: false, vertical: true)
    }
}

/// A wide progress bar that fills its row without measuring anything: the
/// fill is the track's own capsule, scaled from the leading edge.
struct GeometryBar: View {
    let fraction: Double
    var over = false

    var body: some View {
        Capsule()
            .fill(Theme.rule)
            .frame(height: 6)
            .overlay(alignment: .leading) {
                Capsule()
                    .fill(over ? Theme.amber : Theme.phosphor)
                    .scaleEffect(x: max(0.02, min(1, fraction)), y: 1, anchor: .leading)
            }
            .accessibilityHidden(true)
    }
}

/// Summary's last line about the card: its column, its one-line summary,
/// and the way to the Card tab where the rest of it lives.
struct CardFootnote: View {
    let card: BoardCard
    var onOpen: () -> Void = {}

    private var columnTitle: String {
        BoardColumn(rawValue: card.column)?.title ?? card.column
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                Text("# card").foregroundStyle(Theme.faint)
                Text("·").foregroundStyle(Theme.faint)
                Text(columnTitle).foregroundStyle(Theme.dim)
                Spacer(minLength: 4)
                Button(action: onOpen) {
                    Text("full card on the Card tab →")
                        .font(Theme.mono(10, weight: .medium))
                        .foregroundStyle(Theme.phosphor)
                        .quietHover()
                }
                .buttonStyle(.plain)
                .clickable()
                .accessibilityLabel("Open the Card tab")
            }
            .font(Theme.mono(10))
            let summary = card.summary.trimmingCharacters(in: .whitespacesAndNewlines)
            if !summary.isEmpty {
                Text(summary)
                    .font(Theme.prose(13))
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .overlay(alignment: .top) { Rectangle().fill(Theme.hair).frame(height: 1) }
    }
}
