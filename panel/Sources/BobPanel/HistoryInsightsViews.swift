import SwiftUI

// The History page's insights, drawn: the headline, the three figures, the
// trend, the throughput strip, What to do next, where an average card's time
// goes and the tokens per finished card. Every word and number is the daemon's
// (`Insights.Report`, composed in `insights.py`) and is drawn verbatim — this
// only decides where it sits. Colours are the panel's own tokens; amber is
// "your turn" and never money. Loading and failure are the page's.

/// A tone word from the daemon, as the panel's ink.
enum InsightsInk {
    static func color(tone: String) -> Color {
        switch tone {
        case "green": return Theme.phosphor
        case "red": return Theme.alarm
        case "blue": return Theme.control
        default: return Theme.amber
        }
    }

    static func color(segment: String) -> Color {
        switch segment {
        case "queue": return Theme.faint
        case "execution": return Theme.phosphor
        case "rework": return Theme.alarm
        case "manual_check": return Theme.control
        default: return Theme.amber
        }
    }
}

/// The whole insights block, top to bottom, in the approved mock-up's order.
struct InsightsBlock: View {
    let report: Insights.Report
    let wide: Bool
    /// Which finding's card list is unfolded; empty for none.
    let findingOpen: String
    let onFinding: (Insights.Finding) -> Void
    let onOpenCard: (String) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 20) {
            InsightsHeadline(headline: report.headline, sub: report.sub)
            InsightsFigures(figures: report.figures, wide: wide)
            VStack(alignment: .leading, spacing: 6) {
                Text(report.chart.caption)
                    .font(.system(size: 12)).foregroundStyle(Theme.dim)
                InsightsChart(chart: report.chart).equatable()
                Text("Cards finished per day")
                    .font(.system(size: 12)).foregroundStyle(Theme.dim)
                    .padding(.top, 4)
                InsightsThroughput(days: report.chart.days).equatable()
                Text(report.chart.source)
                    .font(Theme.mono(10)).foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 6)
            }
            InsightsFindings(findings: report.findings, open: findingOpen,
                             onFinding: onFinding, onOpenCard: onOpenCard)
            let layout = wide ? AnyLayout(HStackLayout(alignment: .top, spacing: 24))
                              : AnyLayout(VStackLayout(alignment: .leading, spacing: 20))
            layout {
                InsightsBreakdown(breakdown: report.breakdown)
                InsightsTokens(tokens: report.tokens, kept: report.tokensKeptSince)
            }
        }
    }
}

struct InsightsHeadline: View {
    let headline: String
    let sub: String

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(headline)
                .font(.system(size: 30, weight: .bold))
                .foregroundStyle(Theme.phosphorBright)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            Text(sub)
                .font(Theme.mono(11)).foregroundStyle(Theme.dim)
        }
    }
}

struct InsightsFigures: View {
    let figures: [Insights.Figure]
    let wide: Bool

    var body: some View {
        let layout = wide ? AnyLayout(HStackLayout(alignment: .top, spacing: 0))
                          : AnyLayout(VStackLayout(alignment: .leading, spacing: 0))
        layout {
            ForEach(Array(figures.enumerated()), id: \.element.id) { index, figure in
                VStack(alignment: .leading, spacing: 2) {
                    Text(figure.valueText)
                        .font(.system(size: 44, weight: .bold))
                        .foregroundStyle(InsightsInk.color(tone: figure.tone))
                        .minimumScaleFactor(0.6).lineLimit(1)
                    Text(figure.label)
                        .font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(Theme.phosphorBright)
                    if !figure.detail.isEmpty {
                        Text(figure.detail)
                            .font(.system(size: 12)).foregroundStyle(Theme.dim)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if !figure.changeText.isEmpty {
                        Text(figure.changeText)
                            .font(.system(size: 12)).foregroundStyle(Theme.faint)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .topLeading)
                .padding(.vertical, 12)
                .padding(.leading, index == 0 || !wide ? 0 : 16)
                .padding(.trailing, wide ? 12 : 0)
                .overlay(alignment: .trailing) {
                    if wide && index < figures.count - 1 {
                        Rectangle().fill(Theme.hair).frame(width: 1)
                    }
                }
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(figure.spoken)
            }
        }
        .overlay(alignment: .top) { Rectangle().fill(Theme.phosphorBright).frame(height: 1) }
        .overlay(alignment: .bottom) { Rectangle().fill(Theme.hair).frame(height: 1) }
    }
}

// MARK: - The trend

/// Waiting for you against agent working, a day's median each, with shaded
/// spans where a rule fired and dotted lines at releases. A day without three
/// finished cards breaks the line (`Insights.Layout.points`).
struct InsightsChart: View, Equatable {
    let chart: Insights.Chart

    private static let height: CGFloat = 300

    var body: some View {
        Canvas { context, size in
            draw(&context, size: size)
        }
        .frame(height: Self.height)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(spoken)
    }

    private var spoken: String {
        let first = chart.days.first?.label ?? ""
        let last = chart.days.last?.label ?? ""
        return "Line chart: hours a finished card waited for review against hours its "
            + "agent worked, \(first) to \(last). Waiting \(chart.reviewText), "
            + "working \(chart.workText)."
    }

    private func draw(_ context: inout GraphicsContext, size: CGSize) {
        let left: Double = 40
        let right: Double = size.width < 560 ? 70 : 140
        let top: Double = 28
        let bottom: Double = 26
        let width = max(Double(size.width) - left - right, 1)
        let height = max(Double(size.height) - top - bottom, 1)
        let days = chart.days
        guard !days.isEmpty else { return }
        let count = days.count
        func x(_ index: Int) -> Double {
            left + (count > 1 ? Double(index) * width / Double(count - 1) : 0)
        }
        func text(_ string: String, _ point: CGPoint, size fontSize: CGFloat = 11,
                  weight: Font.Weight = .regular, color: Color = Theme.faint,
                  anchor: UnitPoint = .center) {
            context.draw(Text(string).font(.system(size: fontSize, weight: weight))
                            .foregroundColor(color), at: point, anchor: anchor)
        }
        let index = Dictionary(days.enumerated().map { ($1.day, $0) },
                               uniquingKeysWith: { first, _ in first })
        // Where a rule fired.
        for span in chart.spans {
            guard let a = index[span.fromDay], let b = index[span.toDay] else { continue }
            let rect = CGRect(x: x(a) - 6, y: top, width: x(b) - x(a) + 12, height: height)
            context.fill(Path(rect), with: .color(Theme.amber.opacity(0.08)))
            text(span.label, CGPoint(x: rect.midX, y: top + height - 8), size: 10)
        }
        // The grid and the hour axis.
        let peak = max(chart.maxHours, 1)
        for tick in chart.ticks {
            let y = top + height - tick / peak * height
            var line = Path()
            line.move(to: CGPoint(x: left, y: y))
            line.addLine(to: CGPoint(x: left + width, y: y))
            context.stroke(line, with: .color(Theme.hair), lineWidth: 1)
            text("\(Int(tick)) h", CGPoint(x: left - 8, y: y), anchor: .trailing)
        }
        let stride = Insights.Layout.xLabelStride(width: width, count: count)
        for (i, day) in days.enumerated() where i % stride == 0 || i == count - 1 {
            text(day.label, CGPoint(x: x(i), y: Double(size.height) - 8))
        }
        // Releases: dotted lines, the version beside each.
        var lastLabelX = -1000.0
        for marker in chart.markers {
            guard let i = index[marker.day] else { continue }
            var line = Path()
            line.move(to: CGPoint(x: x(i), y: top - 8))
            line.addLine(to: CGPoint(x: x(i), y: top + height))
            context.stroke(line, with: .color(Theme.phosphorBright.opacity(0.6)),
                           style: StrokeStyle(lineWidth: 1, dash: [2, 4]))
            if x(i) - lastLabelX > 56 {
                text(marker.label, CGPoint(x: x(i), y: top - 16), size: 11, weight: .semibold,
                     color: Theme.phosphorBright)
                lastLabelX = x(i)
            }
        }
        // The two lines.
        func series(_ pick: (Insights.ChartDay) -> Double?, _ color: Color) -> Path {
            var path = Path()
            let runs = Insights.Layout.points(days: days.map(pick), width: width,
                                              height: height, maxHours: peak)
            for run in runs {
                for (n, point) in run.enumerated() {
                    let p = CGPoint(x: left + point.x, y: top + point.y)
                    if n == 0 { path.move(to: p) } else { path.addLine(to: p) }
                }
            }
            context.stroke(path, with: .color(color),
                           style: StrokeStyle(lineWidth: 2.5, lineJoin: .round))
            return path
        }
        _ = series({ $0.reviewHours }, Theme.amber)
        _ = series({ $0.workHours }, Theme.phosphor)
        // The last drawn point of each, labelled.
        func endpoint(_ pick: (Insights.ChartDay) -> Double?, _ color: Color,
                      _ name: String, _ words: String, below: Bool) {
            guard let i = days.lastIndex(where: { pick($0) != nil }), let v = pick(days[i])
            else { return }
            let y = top + height - min(max(v, 0), peak) / peak * height
            context.fill(Path(ellipseIn: CGRect(x: x(i) - 4.5, y: y - 4.5, width: 9, height: 9)),
                         with: .color(color))
            let labelX = x(count - 1) + 10
            let shift: Double = below ? 14 : -14
            text(name, CGPoint(x: labelX, y: y + shift - 2), size: 13, weight: .bold,
                 color: color, anchor: .leading)
            text(words, CGPoint(x: labelX, y: y + shift + 12), color: Theme.dim, anchor: .leading)
        }
        let reviewLast = days.last(where: { $0.reviewHours != nil })?.reviewHours ?? 0
        let workLast = days.last(where: { $0.workHours != nil })?.workHours ?? 0
        endpoint({ $0.reviewHours }, Theme.amber, "Waiting for you", chart.reviewText,
                 below: reviewLast < workLast)
        endpoint({ $0.workHours }, Theme.phosphor, "Agent working", chart.workText,
                 below: workLast <= reviewLast)
    }
}

/// Cards finished per day, small bars under the trend.
struct InsightsThroughput: View, Equatable {
    let days: [Insights.ChartDay]

    var body: some View {
        Canvas { context, size in
            let peak = Double(days.map(\.finished).max() ?? 0)
            guard !days.isEmpty, peak > 0 else { return }
            let left: Double = 40
            let slot = max((Double(size.width) - left - 8) / Double(days.count), 1)
            let usable = Double(size.height) - 14
            for (i, day) in days.enumerated() where day.finished > 0 {
                let h = Insights.Layout.barHeight(value: Double(day.finished), max: peak,
                                                  height: usable)
                let rect = CGRect(x: left + Double(i) * slot + 1.5, y: 14 + usable - h,
                                  width: max(slot - 3, 2), height: h)
                context.fill(Path(roundedRect: rect, cornerRadius: 2),
                             with: .color(Theme.phosphor.opacity(0.55)))
                if slot > 26 || Double(day.finished) == peak {
                    context.draw(Text("\(day.finished)").font(.system(size: 10))
                                    .foregroundColor(Theme.dim),
                                 at: CGPoint(x: rect.midX, y: rect.minY - 6), anchor: .center)
                }
            }
        }
        .frame(height: 64)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Bar chart of cards finished per day")
    }
}

// MARK: - What to do next

struct InsightsFindings: View {
    let findings: [Insights.Finding]
    let open: String
    let onFinding: (Insights.Finding) -> Void
    let onOpenCard: (String) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("What to do next")
                .font(.system(size: 20, weight: .semibold))
                .foregroundStyle(Theme.phosphorBright)
                .accessibilityAddTraits(.isHeader)
            Text("Each line is a rule the daemon checks against the same numbers, with the "
                 + "one button that handles it. Nothing here moves on its own.")
                .font(.system(size: 12)).foregroundStyle(Theme.dim)
            if findings.isEmpty {
                Text("Nothing to do: no rule fired for this range.")
                    .font(.system(size: 13)).foregroundStyle(Theme.faint)
                    .padding(.vertical, 8)
            }
            ForEach(Array(findings.enumerated()), id: \.element.id) { index, finding in
                row(finding, primary: index == 0 && finding.verb == "review_merge_all")
            }
        }
    }

    private func row(_ finding: Insights.Finding, primary: Bool) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .center, spacing: 14) {
                Rectangle().fill(InsightsInk.color(tone: finding.tone)).frame(width: 5)
                VStack(alignment: .leading, spacing: 2) {
                    Text(finding.title)
                        .font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(Theme.phosphorBright)
                        .fixedSize(horizontal: false, vertical: true)
                    Text(finding.detail)
                        .font(.system(size: 12)).foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 8)
                if !finding.verb.isEmpty, !finding.verbLabel.isEmpty {
                    Button { onFinding(finding) } label: {
                        Text(finding.verbLabel)
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(primary ? Theme.accentInk : Theme.phosphor)
                            .padding(.horizontal, 12).padding(.vertical, 7)
                            .background(RoundedRectangle(cornerRadius: Theme.controlRadius)
                                .fill(primary ? Theme.phosphor : Color.clear))
                            .overlay(RoundedRectangle(cornerRadius: Theme.controlRadius)
                                .strokeBorder(Theme.phosphor, lineWidth: 1))
                    }
                    .buttonStyle(.plain)
                    .clickable()
                    .accessibilityLabel(finding.verbLabel)
                }
            }
            .padding(.vertical, 10).padding(.trailing, 12)
            if finding.verb == "show_cards", open == finding.id {
                cards(finding)
            }
        }
        .background(RoundedRectangle(cornerRadius: Theme.cardRadius).fill(Theme.card))
        .clipShape(RoundedRectangle(cornerRadius: Theme.cardRadius))
        .accessibilityElement(children: .contain)
    }

    private func cards(_ finding: Insights.Finding) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            if finding.cards.isEmpty {
                Text("These cards are no longer listed.")
                    .font(.system(size: 12)).foregroundStyle(Theme.faint)
            }
            ForEach(finding.cards) { card in
                if card.onBoard {
                    Button { onOpenCard(card.cardId) } label: {
                        Text(card.title.isEmpty ? card.cardId : card.title)
                            .font(.system(size: 12)).foregroundStyle(Theme.phosphor)
                            .lineLimit(1)
                    }
                    .buttonStyle(.plain).clickable()
                    .accessibilityLabel("Open card \(card.title)")
                } else {
                    Text(card.title.isEmpty ? card.cardId : card.title)
                        .font(.system(size: 12)).foregroundStyle(Theme.dim).lineLimit(1)
                }
            }
        }
        .padding(.leading, 19).padding(.bottom, 10).padding(.trailing, 12)
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

// MARK: - Where the time goes

struct InsightsBreakdown: View {
    let breakdown: Insights.Breakdown

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Where an average card's time goes")
                .font(.system(size: 20, weight: .semibold))
                .foregroundStyle(Theme.phosphorBright)
                .accessibilityAddTraits(.isHeader)
            Text(breakdown.lead.isEmpty ? "No finished cards in this range." : breakdown.lead)
                .font(.system(size: 12)).foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
            if !breakdown.segments.isEmpty {
                let total = max(breakdown.segments.reduce(0) { $0 + $1.minutes }, 0.0001)
                GeometryReader { geo in
                    HStack(spacing: 0) {
                        ForEach(breakdown.segments) { segment in
                            let share = segment.minutes / total
                            ZStack {
                                Rectangle().fill(InsightsInk.color(segment: segment.key))
                                if Insights.Layout.segmentShowsText(share: share) {
                                    Text(segment.text)
                                        .font(.system(size: 12, weight: .semibold))
                                        .foregroundStyle(Theme.bg).lineLimit(1)
                                }
                            }
                            .frame(width: max(geo.size.width * share, share > 0 ? 2 : 0))
                        }
                    }
                }
                .frame(height: 40)
                .clipShape(RoundedRectangle(cornerRadius: 8))
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(breakdown.segments
                    .map { "\($0.label) \($0.text)" }.joined(separator: ", "))
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 190), alignment: .leading)],
                          alignment: .leading, spacing: 4) {
                    ForEach(breakdown.segments) { segment in
                        HStack(spacing: 6) {
                            Text("■").foregroundStyle(InsightsInk.color(segment: segment.key))
                            Text(segment.label).foregroundStyle(Theme.dim)
                            Text(segment.text).fontWeight(.semibold)
                                .foregroundStyle(Theme.phosphorBright)
                        }
                        .font(.system(size: 12))
                    }
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .topLeading)
    }
}

// MARK: - Tokens per finished card

struct InsightsTokens: View {
    let tokens: Insights.Tokens
    let kept: String

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Tokens per finished card")
                .font(.system(size: 20, weight: .semibold))
                .foregroundStyle(Theme.phosphorBright)
                .accessibilityAddTraits(.isHeader)
            Text(tokens.lead.isEmpty
                 ? "No token detail for this range. It is kept for about two weeks."
                 : tokens.lead)
                .font(.system(size: 12)).foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
            if !tokens.days.isEmpty {
                let days = tokens.days
                Canvas { context, size in
                    let peak = days.map(\.tokensK).max() ?? 0
                    guard peak > 0 else { return }
                    let slot = max((Double(size.width) - 8) / Double(days.count), 1)
                    let usable = Double(size.height) - 34
                    for (i, day) in days.enumerated() {
                        let h = Insights.Layout.barHeight(value: day.tokensK, max: peak,
                                                          height: usable)
                        let rect = CGRect(x: 4 + Double(i) * slot + 2, y: 16 + usable - h,
                                          width: max(slot - 4, 2), height: h)
                        context.fill(Path(roundedRect: rect, cornerRadius: 2),
                                     with: .color(Theme.control.opacity(0.8)))
                        if slot > 26 || day.tokensK == peak {
                            context.draw(Text(day.text).font(.system(size: 10))
                                            .foregroundColor(Theme.dim),
                                         at: CGPoint(x: rect.midX, y: rect.minY - 7),
                                         anchor: .center)
                        }
                        if slot > 20 || i % 2 == 0 {
                            context.draw(Text(day.label).font(.system(size: 10))
                                            .foregroundColor(Theme.faint),
                                         at: CGPoint(x: rect.midX, y: Double(size.height) - 8),
                                         anchor: .center)
                        }
                    }
                }
                .frame(height: 170)
                .accessibilityElement(children: .ignore)
                .accessibilityLabel("Bar chart of output tokens per finished card per day")
            }
        }
        .frame(maxWidth: .infinity, alignment: .topLeading)
    }
}
