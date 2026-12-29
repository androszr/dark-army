import SwiftUI

// The History page's insights, drawn: the headline, What to do next, the
// figures, the cards finished per day, the trend, where an average card's time
// goes and the tokens per finished card. Every word and number is the daemon's
// (`Insights.Report`, composed in `insights.py`) and is drawn verbatim — this
// only decides where it sits. Coral is "waiting for you" and nothing else.
// Loading and failure are the page's.

/// A tone or segment word from the daemon, as the page's ink.
enum InsightsInk {
    static let waiting = Look.needsYou
    static let working = Look.accent

    static func color(tone: String) -> LookColor {
        switch tone {
        case "green": return Look.accent
        case "red": return Look.danger
        case "blue": return Look.subtle
        default: return Look.warning
        }
    }

    static func color(segment: String) -> LookColor {
        switch segment {
        case "queue": return Look.track
        case "execution": return working
        case "rework": return Look.warning
        case "manual_check": return Look.subtle
        default: return waiting
        }
    }
}

/// What a finding draws and offers; `PanelView.mainPress` reads the same.
enum InsightsFindingRules {
    /// The cards the first finding shows before it is opened.
    static let shown = 3

    /// The first finding shows its cards; a click opens any other.
    static func cards(_ finding: Insights.Finding, first: Bool, open: String)
        -> [Insights.FindingCard] {
        if open == finding.id { return finding.cards }
        return first ? Array(finding.cards.prefix(shown)) : []
    }

    /// A *Show the cards* press with every card already on screen does
    /// nothing, so it is not drawn.
    static func offers(_ finding: Insights.Finding, first: Bool, open: String) -> Bool {
        guard !finding.verb.isEmpty, !finding.verbLabel.isEmpty else { return false }
        return finding.verb != "show_cards"
            || cards(finding, first: first, open: open).count < finding.cards.count
    }

    /// The page's one filled button: the first one drawn, whatever its verb.
    static func filled(_ findings: [Insights.Finding], open: String) -> Insights.Finding? {
        findings.enumerated().first { offers($1, first: $0 == 0, open: open) }?.element
    }
}

/// The whole insights block, top to bottom: what to do next stands above
/// every chart.
struct InsightsBlock: View {
    let report: Insights.Report
    let wide: Bool
    /// Which finding's cards are all open; empty for none.
    let findingOpen: String
    let onFinding: (Insights.Finding) -> Void
    let onOpenCard: (String) -> Void
    var onShowCard: (String) -> Void = { _ in }
    var onToggle: (Insights.Finding) -> Void = { _ in }

    var body: some View {
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            InsightsHeadline(headline: report.headline, sub: report.sub)
            // Nothing found: the headline says it alone.
            if !report.findings.isEmpty {
                InsightsFindings(findings: report.findings, open: findingOpen,
                                 range: report.range, onFinding: onFinding,
                                 onOpenCard: onOpenCard, onShowCard: onShowCard,
                                 onToggle: onToggle)
            }
            InsightsFigures(figures: report.figures)
            DeskPanel(title: "Cards finished per day", aside: Insights.rangeLabel(report.range)) {
                InsightsThroughput(days: report.chart.days)
            }
            DeskPanel(title: "Waiting for you and agents working", aside: report.chart.caption) {
                InsightsChart(chart: report.chart).equatable()
                Text(report.chart.source)
                    .lookFont(.fine).foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            DeskColumns(columns: wide ? 2 : 1) {
                InsightsBreakdown(breakdown: report.breakdown)
                InsightsTokens(tokens: report.tokens)
            }
        }
    }
}

struct InsightsHeadline: View {
    let headline: String
    let sub: String

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(headline)
                .lookFont(.headline)
                .foregroundStyle(Look.text)
                .accessibilityAddTraits(.isHeader)
            Text(sub)
                .lookFont(.body).foregroundStyle(Look.muted)
        }
        .fixedSize(horizontal: false, vertical: true)
        .padding(.top, 4)
    }
}

struct InsightsFigures: View {
    let figures: [Insights.Figure]

    var body: some View {
        DeskColumns(columns: max(figures.count, 1)) {
            ForEach(figures) { figure in
                let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
                VStack(alignment: .leading, spacing: 2) {
                    Text(figure.label)
                        .lookFont(.detail, .semibold)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                    Text(figure.valueText)
                        .lookFont(.headline)
                        .foregroundStyle(Look.text)
                        .minimumScaleFactor(0.6).lineLimit(1)
                    ForEach([figure.detail, figure.changeText].filter { !$0.isEmpty },
                            id: \.self) { line in
                        Text(line)
                            .lookFont(.fine).foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .padding(.horizontal, Look.Size.edge)
                .padding(.vertical, Look.Size.gap)
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                .background(shape.fill(Look.card))
                .lookContrastEdge(shape)
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(figure.spoken)
            }
        }
    }
}

// MARK: - What to do next

struct InsightsFindings: View {
    let findings: [Insights.Finding]
    let open: String
    let range: String
    let onFinding: (Insights.Finding) -> Void
    let onOpenCard: (String) -> Void
    let onShowCard: (String) -> Void
    let onToggle: (Insights.Finding) -> Void

    var body: some View {
        let filled = InsightsFindingRules.filled(findings, open: open)?.id
        LookCard {
            VStack(alignment: .leading, spacing: 6) {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Image(systemName: "lightbulb.fill")
                        .foregroundStyle(Look.accent)
                        .accessibilityHidden(true)
                    Text("What to do next")
                        .foregroundStyle(Look.text)
                        .accessibilityAddTraits(.isHeader)
                    Text("\(findings.count) for the last \(Insights.rangeLabel(range))")
                        .lookFont(.fine)
                        .foregroundStyle(Look.muted)
                }
                .lookFont(.strong)
                Text("Each line is a rule Dark Army checks against the same numbers. "
                     + "Nothing here moves on its own.")
                    .lookFont(.fine)
                    .foregroundStyle(Look.subtle)
                    .fixedSize(horizontal: false, vertical: true)
                ForEach(Array(findings.enumerated()), id: \.element.id) { index, finding in
                    row(finding, first: index == 0, main: finding.id == filled)
                }
            }
        }
    }

    private func row(_ finding: Insights.Finding, first: Bool, main: Bool) -> some View {
        let cards = InsightsFindingRules.cards(finding, first: first, open: open)
        let more = finding.cards.count - cards.count
        let shape = RoundedRectangle(cornerRadius: 10, style: .continuous)
        return VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .top, spacing: Look.Size.gap) {
                heading(finding, folds: !finding.cards.isEmpty && (!first || more > 0
                                                                   || open == finding.id))
                if InsightsFindingRules.offers(finding, first: first, open: open) {
                    LookVerbButton(verb: LookVerb(id: finding.id, title: finding.verbLabel,
                                                  role: main ? .main : .plain,
                                                  key: main ? "⌘↩" : nil) { onFinding(finding) })
                        .fixedSize()
                }
            }
            if open == finding.id, finding.cards.isEmpty {
                Text("These cards are no longer listed.")
                    .lookFont(.detail).foregroundStyle(Look.muted)
            }
            ForEach(cards) { card in cardRow(card) }
            if more > 0, first {
                Text("and \(more) more")
                    .lookFont(.detail).foregroundStyle(Look.muted)
                    .padding(.leading, 8)
            }
        }
        .padding(.leading, 14)
        .padding(.trailing, 8)
        .padding(.vertical, 8)
        .background(alignment: .leading) {
            ZStack(alignment: .leading) {
                if first { shape.fill(Look.raised) }
                Capsule().fill(InsightsInk.color(tone: finding.tone))
                    .frame(width: 3)
                    .padding(.vertical, 8)
                    .padding(.leading, 5)
            }
        }
        .accessibilityElement(children: .contain)
    }

    @ViewBuilder
    private func heading(_ finding: Insights.Finding, folds: Bool) -> some View {
        let words = VStack(alignment: .leading, spacing: 2) {
            Text(finding.title)
                .lookFont(.body, .semibold)
                .foregroundStyle(Look.text)
            Text(finding.detail)
                .lookFont(.detail).foregroundStyle(Look.muted)
        }
        .multilineTextAlignment(.leading)
        .fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: .infinity, alignment: .leading)
        if folds {
            DecryptButton { onToggle(finding) } label: { words }
                .buttonStyle(LookBareStyle(shape: RoundedRectangle(cornerRadius: 6)))
                .accessibilityHint(open == finding.id ? "Folds its cards" : "Shows its cards")
        } else {
            words
        }
    }

    @ViewBuilder
    private func cardRow(_ card: Insights.FindingCard) -> some View {
        let title = Text(card.title.isEmpty ? card.cardId : card.title)
            .lookFont(.detail)
            .lineLimit(1)
        if card.onBoard {
            DecryptButton { onOpenCard(card.cardId) } label: {
                HStack(spacing: 6) {
                    title.foregroundStyle(Look.text)
                    Image(systemName: "arrow.up.forward.square")
                        .lookFont(.fine)
                        .foregroundStyle(Look.muted)
                        .accessibilityHidden(true)
                }
                .padding(.horizontal, 8)
                .frame(minHeight: Look.Size.small)
            }
            .buttonStyle(LookBareStyle(shape: RoundedRectangle(cornerRadius: 6)))
            .contextMenu {
                DecryptButton { onOpenCard(card.cardId) } label: { Text("Open Card") }
                DecryptButton { onShowCard(card.cardId) } label: { Text("Show on Board") }
            }
            .accessibilityLabel("Open card \(card.title)")
        } else {
            title.foregroundStyle(Look.muted)
                .padding(.horizontal, 8)
        }
    }
}

// MARK: - Cards finished per day

/// One bar a day. Pointing at one lights it and says its day; the bars stay
/// one still canvas under that one leaf.
struct InsightsThroughput: View {
    let days: [Insights.ChartDay]
    static let height: CGFloat = 84
    /// Over the bars, for the count of a day.
    static let numberRoom = 14.0

    static func words(_ day: Insights.ChartDay) -> String {
        "\(day.label) · \(day.finished) finished"
    }

    /// The day under the pointer.
    static func index(x: CGFloat, width: CGFloat, count: Int) -> Int? {
        guard count > 0, width > 0, x >= 0, x < width else { return nil }
        return min(Int(x / (width / CGFloat(count))), count - 1)
    }

    static func bar(_ index: Int, days: [Insights.ChartDay], size: CGSize) -> CGRect {
        let slot = size.width / CGFloat(max(days.count, 1))
        let peak = Double(days.map(\.finished).max() ?? 0)
        let height = max(Insights.Layout.barHeight(value: Double(days[index].finished), max: peak,
                                                   height: Double(size.height) - numberRoom), 1.5)
        let gap = min(slot * 0.15, 4)
        return CGRect(x: CGFloat(index) * slot + gap / 2, y: size.height - height,
                      width: max(slot - gap, 1), height: height)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            ThroughputBars(days: days).equatable()
                .frame(height: Self.height)
                .overlay { ThroughputPointer(days: days) }
                .padding(.top, 26)
            if let first = days.first, let last = days.last {
                HStack {
                    Text(first.label)
                    Spacer(minLength: 8)
                    if days.count > 8 { Text(days[days.count / 2].label) }
                    Spacer(minLength: 8)
                    Text(last.label)
                }
                .lookFont(.fine)
                .foregroundStyle(Look.muted)
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Bar chart of cards finished per day")
        .accessibilityValue(days.filter { $0.finished > 0 }.map(Self.words)
            .joined(separator: ", "))
    }
}

private struct ThroughputBars: View, Equatable {
    let days: [Insights.ChartDay]
    @Environment(\.self) private var environment

    static func == (a: ThroughputBars, b: ThroughputBars) -> Bool { a.days == b.days }

    var body: some View {
        Canvas { context, size in
            let ink = Look.accent.color(in: environment).opacity(0.6)
            let quiet = Look.muted.color(in: environment)
            let peak = days.map(\.finished).max() ?? 0
            let slot = size.width / CGFloat(max(days.count, 1))
            for index in days.indices {
                context.fill(Path(roundedRect: InsightsThroughput.bar(index, days: days, size: size),
                                  cornerRadius: 2), with: .color(ink))
                let finished = days[index].finished
                if finished > 0, slot > 26 || finished == peak {
                    let bar = InsightsThroughput.bar(index, days: days, size: size)
                    context.draw(Text("\(finished)").font(LookType.fine.font())
                                    .foregroundColor(quiet),
                                 at: CGPoint(x: bar.midX, y: bar.minY - 7), anchor: .center)
                }
            }
        }
    }
}

private struct ThroughputPointer: View {
    let days: [Insights.ChartDay]
    @State private var at: Int?

    var body: some View {
        GeometryReader { geo in
            ZStack(alignment: .topLeading) {
                Color.clear.contentShape(Rectangle())
                if let at, days.indices.contains(at) {
                    let bar = InsightsThroughput.bar(at, days: days, size: geo.size)
                    RoundedRectangle(cornerRadius: 2).fill(Look.accent)
                        .frame(width: bar.width, height: bar.height)
                        .offset(x: bar.minX, y: bar.minY)
                    Text(InsightsThroughput.words(days[at]))
                        .lookFont(.fine, .semibold)
                        .foregroundStyle(Look.text)
                        .padding(.horizontal, 8)
                        .frame(width: 150, height: Look.Size.tag)
                        .background(Capsule().fill(Look.raised))
                        .offset(x: min(max(bar.midX - 75, 0), max(geo.size.width - 150, 0)),
                                y: -24)
                }
            }
            .onContinuousHover { phase in
                var next: Int?
                if case .active(let point) = phase {
                    next = InsightsThroughput.index(x: point.x, width: geo.size.width,
                                                    count: days.count)
                }
                if next != at { at = next }
            }
        }
        .accessibilityHidden(true)
    }
}

// MARK: - The trend

/// Waiting for you against agent working, a day's median each, with shaded
/// spans where a rule fired and dotted lines at releases. A day without three
/// finished cards breaks the line (`Insights.Layout.points`).
struct InsightsChart: View, Equatable {
    let chart: Insights.Chart
    @Environment(\.self) private var environment

    private static let height: CGFloat = 180

    static func == (a: InsightsChart, b: InsightsChart) -> Bool { a.chart == b.chart }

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
        let waiting = InsightsInk.waiting.color(in: environment)
        let working = InsightsInk.working.color(in: environment)
        let words = Look.text.color(in: environment)
        let quiet = Look.muted.color(in: environment)
        let left: Double = 40
        let right: Double = size.width < 560 ? 84 : 140
        let top: Double = 24
        let bottom: Double = 22
        let width = max(Double(size.width) - left - right, 1)
        let height = max(Double(size.height) - top - bottom, 1)
        let days = chart.days
        guard !days.isEmpty else { return }
        let count = days.count
        func x(_ index: Int) -> Double {
            left + (count > 1 ? Double(index) * width / Double(count - 1) : 0)
        }
        func text(_ string: String, _ point: CGPoint, weight: Font.Weight = .regular,
                  color: Color, anchor: UnitPoint = .center) {
            context.draw(Text(string).font(LookType.fine.font(weight)).foregroundColor(color),
                         at: point, anchor: anchor)
        }
        let index = Dictionary(days.enumerated().map { ($1.day, $0) },
                               uniquingKeysWith: { first, _ in first })
        // Where a rule fired.
        for span in chart.spans {
            guard let a = index[span.fromDay], let b = index[span.toDay] else { continue }
            let rect = CGRect(x: x(a) - 6, y: top, width: x(b) - x(a) + 12, height: height)
            context.fill(Path(rect), with: .color(Look.warningSoft.color(in: environment)))
            text(span.label, CGPoint(x: rect.midX, y: top + height - 8), color: quiet)
        }
        // The grid and the hour axis.
        let peak = max(chart.maxHours, 1)
        for tick in chart.ticks {
            let y = top + height - tick / peak * height
            var line = Path()
            line.move(to: CGPoint(x: left, y: y))
            line.addLine(to: CGPoint(x: left + width, y: y))
            context.stroke(line, with: .color(Look.line.color(in: environment)), lineWidth: 1)
            text("\(Int(tick)) h", CGPoint(x: left - 8, y: y), color: quiet, anchor: .trailing)
        }
        let stride = Insights.Layout.xLabelStride(width: width, count: count)
        for (i, day) in days.enumerated() where i % stride == 0 || i == count - 1 {
            text(day.label, CGPoint(x: x(i), y: Double(size.height) - 8), color: quiet)
        }
        // Releases: dotted lines, the version beside each.
        var lastLabelX = -1000.0
        for marker in chart.markers {
            guard let i = index[marker.day] else { continue }
            var line = Path()
            line.move(to: CGPoint(x: x(i), y: top - 6))
            line.addLine(to: CGPoint(x: x(i), y: top + height))
            context.stroke(line, with: .color(words.opacity(0.6)),
                           style: StrokeStyle(lineWidth: 1, dash: [2, 4]))
            if x(i) - lastLabelX > 56 {
                text(marker.label, CGPoint(x: x(i), y: top - 14), weight: .semibold, color: words)
                lastLabelX = x(i)
            }
        }
        // The two lines.
        func series(_ pick: (Insights.ChartDay) -> Double?, _ color: Color) {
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
        }
        series({ $0.reviewHours }, waiting)
        series({ $0.workHours }, working)
        // The last drawn point of each, labelled.
        func endpoint(_ pick: (Insights.ChartDay) -> Double?, _ color: Color,
                      _ name: String, _ value: String, below: Bool) {
            guard let i = days.lastIndex(where: { pick($0) != nil }), let v = pick(days[i])
            else { return }
            let y = top + height - min(max(v, 0), peak) / peak * height
            context.fill(Path(ellipseIn: CGRect(x: x(i) - 4.5, y: y - 4.5, width: 9, height: 9)),
                         with: .color(color))
            let labelX = x(count - 1) + 10
            let shift: Double = below ? 10 : -22
            let labelY = min(max(y + shift, 8), Double(size.height) - 22)
            text(name, CGPoint(x: labelX, y: labelY), weight: .bold, color: color, anchor: .leading)
            text(value, CGPoint(x: labelX, y: labelY + 14), color: quiet, anchor: .leading)
        }
        let reviewLast = days.last(where: { $0.reviewHours != nil })?.reviewHours ?? 0
        let workLast = days.last(where: { $0.workHours != nil })?.workHours ?? 0
        endpoint({ $0.reviewHours }, waiting, "Waiting for you", chart.reviewText,
                 below: reviewLast < workLast)
        endpoint({ $0.workHours }, working, "Agent working", chart.workText,
                 below: workLast <= reviewLast)
    }
}

// MARK: - Where the time goes

struct InsightsBreakdown: View {
    let breakdown: Insights.Breakdown

    var body: some View {
        DeskPanel(title: "Where an average card's time goes",
                  aside: breakdown.lead.isEmpty ? "No finished cards in these days."
                      : breakdown.lead) {
            if !breakdown.segments.isEmpty {
                let total = max(breakdown.segments.reduce(0) { $0 + $1.minutes }, 0.0001)
                GeometryReader { geo in
                    HStack(spacing: 0) {
                        ForEach(breakdown.segments) { segment in
                            let share = segment.minutes / total
                            Rectangle().fill(InsightsInk.color(segment: segment.key))
                                .frame(width: max(geo.size.width * share, share > 0 ? 2 : 0))
                        }
                    }
                }
                .frame(height: 16)
                .clipShape(RoundedRectangle(cornerRadius: 5))
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(breakdown.segments
                    .map { "\($0.label) \($0.text)" }.joined(separator: ", "))
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 190), spacing: 16)],
                          alignment: .leading, spacing: 6) {
                    ForEach(breakdown.segments) { segment in
                        HStack(spacing: 6) {
                            RoundedRectangle(cornerRadius: 2)
                                .fill(InsightsInk.color(segment: segment.key))
                                .frame(width: 9, height: 9)
                            Text(segment.label).foregroundStyle(Look.muted)
                                .lineLimit(1)
                            Spacer(minLength: 4)
                            Text(segment.text).fontWeight(.semibold)
                                .foregroundStyle(Look.text)
                        }
                        .lookFont(.detail)
                    }
                }
                // The bar above speaks them.
                .accessibilityHidden(true)
            }
        }
    }
}

// MARK: - Tokens per finished card

struct InsightsTokens: View {
    let tokens: Insights.Tokens
    @Environment(\.self) private var environment

    var body: some View {
        DeskPanel(title: "Tokens per finished card",
                  aside: tokens.lead.isEmpty
                      ? "No token detail for these days. It is kept for about two weeks."
                      : tokens.lead) {
            if !tokens.days.isEmpty {
                let days = tokens.days
                Canvas { context, size in
                    let peak = days.map(\.tokensK).max() ?? 0
                    guard peak > 0 else { return }
                    let ink = Look.accent.color(in: environment)
                    let quiet = Look.muted.color(in: environment)
                    let slot = max(Double(size.width) / Double(days.count), 1)
                    let usable = Double(size.height) - 34
                    for (i, day) in days.enumerated() {
                        let h = Insights.Layout.barHeight(value: day.tokensK, max: peak,
                                                          height: usable)
                        let rect = CGRect(x: Double(i) * slot + 2, y: 16 + usable - h,
                                          width: max(slot - 4, 2), height: h)
                        context.fill(Path(roundedRect: rect, cornerRadius: 2),
                                     with: .color(ink))
                        if slot > 34 || day.tokensK == peak {
                            context.draw(Text(day.text).font(LookType.fine.font())
                                            .foregroundColor(quiet),
                                         at: CGPoint(x: rect.midX, y: rect.minY - 7),
                                         anchor: .center)
                        }
                        let every = max(Int((44 / slot).rounded(.up)), 1)
                        if i % every == 0 {
                            context.draw(Text(day.label).font(LookType.fine.font())
                                            .foregroundColor(quiet),
                                         at: CGPoint(x: rect.midX, y: Double(size.height) - 8),
                                         anchor: .center)
                        }
                    }
                }
                .frame(height: 120)
                .accessibilityElement(children: .ignore)
                .accessibilityLabel("Bar chart of output tokens per finished card per day")
                .accessibilityValue(days.map { "\($0.label) \($0.text)" }
                    .joined(separator: ", "))
            }
        }
    }
}
