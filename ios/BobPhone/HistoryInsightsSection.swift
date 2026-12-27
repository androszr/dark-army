import SwiftUI

/// What History draws from the Mac's insights (`Insights.Report`, byte-pinned
/// with the Mac): the headline and trend for Month and 3 months, and for every
/// time the Mac's three figures, the slowest part, who did the work and What
/// to do next. The daemon composes every word and number; this only decides
/// where they sit. A to-do line has a button only where the phone can already
/// do the thing — Open the board, which brings the Board tab forward and
/// merges nothing. No card names, ids or folders ride the read.
struct HistoryInsightsHeadline: View {
    let report: Insights.Report

    var body: some View {
        LookCard {
            VStack(alignment: .leading, spacing: 8) {
                Text(report.headline)
                    .lookFont(.lead, .bold)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                Text(report.sub)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                trend
            }
        }
    }

    private var trend: some View {
        let chart = report.chart
        return VStack(alignment: .leading, spacing: 6) {
            Text(chart.caption)
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityLabel(spokenTrend(chart))
            Canvas { context, size in
                draw(chart, in: &context, size: size)
            }
            .frame(height: 200)
            .accessibilityHidden(true)
            Text(chart.source)
                .lookFont(.fine)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    /// The drawing is hidden from VoiceOver; the caption says what it shows.
    private func spokenTrend(_ chart: Insights.Chart) -> String {
        "\(chart.caption) Waiting for review \(chart.reviewText), agent working "
            + "\(chart.workText), a day's median, \(chart.days.first?.label ?? "") to "
            + "\(chart.days.last?.label ?? "")."
    }

    private func draw(_ chart: Insights.Chart, in context: inout GraphicsContext, size: CGSize) {
        let left = 34.0, right = 20.0, top = 22.0, bottom = 22.0
        let width = max(Double(size.width) - left - right, 1)
        let height = max(Double(size.height) - top - bottom, 1)
        let days = chart.days
        guard !days.isEmpty else { return }
        let peak = max(chart.maxHours, 1)
        let muted = Look.muted.adaptive
        let rule = Look.line.adaptive
        let mark = Look.text.adaptive
        func x(_ i: Int) -> Double {
            left + (days.count > 1 ? Double(i) * width / Double(days.count - 1) : 0)
        }
        func label(_ s: String, _ p: CGPoint, color: Color, anchor: UnitPoint = .center) {
            context.draw(Text(s).font(.caption2).foregroundColor(color),
                         at: p, anchor: anchor)
        }
        for tick in chart.ticks {
            let y = top + height - tick / peak * height
            var line = Path()
            line.move(to: CGPoint(x: left, y: y))
            line.addLine(to: CGPoint(x: left + width, y: y))
            context.stroke(line, with: .color(rule), lineWidth: 1)
            label("\(Int(tick))h", CGPoint(x: left - 6, y: y), color: muted, anchor: .trailing)
        }
        let stride = Insights.Layout.xLabelStride(width: width, count: days.count)
        for (i, day) in days.enumerated() where i % stride == 0 || i == days.count - 1 {
            label(day.label, CGPoint(x: x(i), y: Double(size.height) - 8), color: muted)
        }
        let index = Dictionary(days.enumerated().map { ($1.day, $0) },
                               uniquingKeysWith: { a, _ in a })
        for marker in chart.markers {
            guard let i = index[marker.day] else { continue }
            var line = Path()
            line.move(to: CGPoint(x: x(i), y: top - 6))
            line.addLine(to: CGPoint(x: x(i), y: top + height))
            context.stroke(line, with: .color(mark.opacity(0.6)),
                           style: StrokeStyle(lineWidth: 1, dash: [2, 4]))
            label(marker.label, CGPoint(x: x(i), y: top - 14), color: mark)
        }
        func line(_ pick: (Insights.ChartDay) -> Double?, _ color: Color) {
            var path = Path()
            for run in Insights.Layout.points(days: days.map(pick), width: width,
                                              height: height, maxHours: peak) {
                for (n, pt) in run.enumerated() {
                    let p = CGPoint(x: left + pt.x, y: top + pt.y)
                    if n == 0 { path.move(to: p) } else { path.addLine(to: p) }
                }
            }
            context.stroke(path, with: .color(color),
                           style: StrokeStyle(lineWidth: 2.5, lineJoin: .round))
        }
        line({ $0.reviewHours }, Look.warning.adaptive)
        line({ $0.workHours }, Look.accent.adaptive)
    }
}

/// The three figures, the two ways into the reports and What to do next —
/// the same for Week, Month and 3 months.
struct HistoryInsightsSection: View {
    let report: Insights.Report?
    /// The phone's own report pages exist on this Mac.
    let lifecycle: Bool
    let agents: Bool
    let open: (HistoryReportPage) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            if let report {
                figures(report)
            }
            rows
            if let report {
                findings(report)
                Text(report.footnote)
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func ink(_ tone: String) -> LookColor {
        switch tone {
        case "green": return Look.accent
        case "red": return Look.needsYou
        case "blue": return Look.text
        default: return Look.warning
        }
    }

    private func figures(_ report: Insights.Report) -> some View {
        LookCard {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                ForEach(report.figures) { figure in
                    VStack(alignment: .leading, spacing: 2) {
                        Text(figure.valueText)
                            .lookFont(.headline, .bold)
                            .foregroundStyle(ink(figure.tone))
                            .fixedSize(horizontal: false, vertical: true)
                        Text(figure.label)
                            .lookFont(.strong)
                            .foregroundStyle(Look.text)
                            .fixedSize(horizontal: false, vertical: true)
                        if !figure.detail.isEmpty {
                            Text(figure.detail)
                                .lookFont(.detail)
                                .foregroundStyle(Look.muted)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        if !figure.changeText.isEmpty {
                            Text(figure.changeText)
                                .lookFont(.detail)
                                .foregroundStyle(Look.muted)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel(figure.spoken)
                }
            }
        }
    }

    /// The longest part of a card's time, when the Mac sent parts with time.
    private var slowest: Insights.Segment? {
        guard let segments = report?.breakdown.segments,
              let index = HistoryRules.longest(segments.map(\.minutes)) else { return nil }
        return segments[index]
    }

    @ViewBuilder
    private var rows: some View {
        let part = slowest
        if part != nil || lifecycle || agents {
            LookCard {
                VStack(alignment: .leading, spacing: 0) {
                    if let part {
                        LookRow(symbol: "clock", title: "Slowest part",
                                detail: "\(part.label), \(part.text)",
                                opens: lifecycle ? { open(.lifecycle) } : nil)
                    } else if lifecycle {
                        LookRow(symbol: "clock", title: "Where time went",
                                detail: "Queue, execution, review and rework",
                                opens: { open(.lifecycle) })
                    }
                    if agents {
                        LookRow(symbol: "person.2", title: "Who did the work",
                                detail: "What each kind of helper cost",
                                opens: { open(.agents) })
                    }
                }
            }
        }
    }

    private func findings(_ report: Insights.Report) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("What to do next")
                .lookFont(.lead)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            if report.findings.isEmpty {
                Text("Nothing to do: no rule fired for this time.")
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            ForEach(report.findings) { finding in
                LookCard {
                    VStack(alignment: .leading, spacing: 6) {
                        Text(finding.title)
                            .lookFont(.strong)
                            .foregroundStyle(Look.text)
                            .fixedSize(horizontal: false, vertical: true)
                        Text(finding.detail)
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                        if finding.verb == "open_board" {
                            LookVerbButton(verb: LookVerb(
                                id: "open-board",
                                title: finding.verbLabel.isEmpty
                                    ? "Open the board" : finding.verbLabel,
                                role: .plain) {
                                PhoneAnalytics.shared.historyFindingPressed(kind: finding.kind)
                                if let url = URL(string: "bobphone://board") {
                                    PhoneRouter.shared.open(url)
                                }
                            }, size: .small)
                        }
                    }
                }
                .accessibilityElement(children: .contain)
            }
        }
    }
}
