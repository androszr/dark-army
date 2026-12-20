import SwiftUI

/// The top of the phone's History screen: the headline sentence, the three
/// figures, the trend, a 7 / 30 / 90 day switch, What to do next and where an
/// average card's time goes — the Mac's History page, drawn read-only from
/// the sealed `history_insights` read. The daemon composes every word and
/// number (`Insights.Report`, byte-pinned with the Mac); this only decides
/// where they sit. A to-do line has a button only where the phone can already
/// do the thing — Open the board, which brings the Board tab forward; every
/// other line reads as text. No card names, ids or folders ride the read.
/// Rides `HistoryWeekView`'s own load and pull: nothing here refreshes.
struct HistoryInsightsSection: View {
    let report: Insights.Report?
    @Binding var range: String
    /// An ask is out and nothing is held yet.
    let loading: Bool
    /// The last ask got no answer.
    let failed: Bool

    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            rangeSwitch
            if let report {
                headline(report)
                figures(report)
                trend(report)
                findings(report)
                breakdown(report)
                Text(report.footnote)
                    .font(Theme.mono(10)).foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
            } else if loading {
                CommentLine(text: "reading the Mac's cards…")
            } else if failed {
                CommentLine(text: "the Mac could not read the insights")
            }
        }
        .padding(.horizontal, 14)
    }

    private func ink(_ tone: String) -> Color {
        switch tone {
        case "green": return Theme.phosphor
        case "red": return Theme.alarm
        case "blue": return Theme.control
        default: return Theme.amber
        }
    }

    // MARK: - The switch

    private var rangeSwitch: some View {
        HStack(spacing: 8) {
            ForEach(Insights.ranges, id: \.self) { key in
                let active = range == key
                DecryptButton {
                    guard range != key else { return }
                    range = key
                    PhoneAnalytics.shared.historyRangeChanged(range: key)
                } label: {
                    Text(Insights.rangeLabel(key))
                        .font(Theme.mono(12, weight: active ? .semibold : .regular))
                        .foregroundStyle(active ? Theme.phosphor : Theme.dim)
                        .padding(.horizontal, 12)
                        .frame(minHeight: 44)
                        .overlay(Capsule().strokeBorder(active ? Theme.phosphor : Theme.line,
                                                        lineWidth: 1))
                }
                .accessibilityLabel(Insights.rangeLabel(key))
                .accessibilityAddTraits(active ? .isSelected : [])
            }
        }
    }

    // MARK: - The sentence and the figures

    private func headline(_ report: Insights.Report) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(report.headline)
                .font(.system(size: 26, weight: .bold))
                .foregroundStyle(Theme.phosphorBright)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            Text(report.sub)
                .font(Theme.mono(11)).foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func figures(_ report: Insights.Report) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(report.figures) { figure in
                VStack(alignment: .leading, spacing: 2) {
                    Text(figure.valueText)
                        .font(.system(size: 40, weight: .bold))
                        .foregroundStyle(ink(figure.tone))
                        .minimumScaleFactor(0.6).lineLimit(1)
                    Text(figure.label)
                        .font(.system(size: 15, weight: .semibold))
                        .foregroundStyle(Theme.phosphorBright)
                    if !figure.detail.isEmpty {
                        Text(figure.detail)
                            .font(.system(size: 13)).foregroundStyle(Theme.dim)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if !figure.changeText.isEmpty {
                        Text(figure.changeText)
                            .font(.system(size: 13)).foregroundStyle(Theme.faint)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.vertical, 12)
                .overlay(alignment: .bottom) { Rectangle().fill(Theme.line).frame(height: 1) }
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(figure.spoken)
            }
        }
        .overlay(alignment: .top) { Rectangle().fill(Theme.phosphorBright).frame(height: 1) }
    }

    // MARK: - The trend

    private func trend(_ report: Insights.Report) -> some View {
        let chart = report.chart
        return VStack(alignment: .leading, spacing: 6) {
            Text(chart.caption)
                .font(.system(size: 13)).foregroundStyle(Theme.dim)
            Canvas { context, size in
                draw(chart, in: &context, size: size)
            }
            .frame(height: 220)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(
                "Waiting for review \(chart.reviewText), agent working \(chart.workText), "
                + "a day's median, \(chart.days.first?.label ?? "") to "
                + "\(chart.days.last?.label ?? "").")
            Text(chart.source)
                .font(Theme.mono(10)).foregroundStyle(Theme.faint)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func draw(_ chart: Insights.Chart, in context: inout GraphicsContext, size: CGSize) {
        let left = 34.0, right = 8.0, top = 22.0, bottom = 22.0
        let width = max(Double(size.width) - left - right, 1)
        let height = max(Double(size.height) - top - bottom, 1)
        let days = chart.days
        guard !days.isEmpty else { return }
        let peak = max(chart.maxHours, 1)
        func x(_ i: Int) -> Double {
            left + (days.count > 1 ? Double(i) * width / Double(days.count - 1) : 0)
        }
        func label(_ s: String, _ p: CGPoint, color: Color = Theme.faint,
                   anchor: UnitPoint = .center) {
            context.draw(Text(s).font(.system(size: 10)).foregroundColor(color),
                         at: p, anchor: anchor)
        }
        for tick in chart.ticks {
            let y = top + height - tick / peak * height
            var line = Path()
            line.move(to: CGPoint(x: left, y: y))
            line.addLine(to: CGPoint(x: left + width, y: y))
            context.stroke(line, with: .color(Theme.line), lineWidth: 1)
            label("\(Int(tick))h", CGPoint(x: left - 6, y: y), anchor: .trailing)
        }
        let stride = Insights.Layout.xLabelStride(width: width, count: days.count)
        for (i, day) in days.enumerated() where i % stride == 0 || i == days.count - 1 {
            label(day.label, CGPoint(x: x(i), y: Double(size.height) - 8))
        }
        let index = Dictionary(days.enumerated().map { ($1.day, $0) },
                               uniquingKeysWith: { a, _ in a })
        for marker in chart.markers {
            guard let i = index[marker.day] else { continue }
            var line = Path()
            line.move(to: CGPoint(x: x(i), y: top - 6))
            line.addLine(to: CGPoint(x: x(i), y: top + height))
            context.stroke(line, with: .color(Theme.phosphorBright.opacity(0.6)),
                           style: StrokeStyle(lineWidth: 1, dash: [2, 4]))
            label(marker.label, CGPoint(x: x(i), y: top - 14), color: Theme.phosphorBright)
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
        line({ $0.reviewHours }, Theme.amber)
        line({ $0.workHours }, Theme.phosphor)
    }

    // MARK: - What to do next

    private func findings(_ report: Insights.Report) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("What to do next")
                .font(.system(size: 20, weight: .semibold))
                .foregroundStyle(Theme.phosphorBright)
                .accessibilityAddTraits(.isHeader)
            if report.findings.isEmpty {
                CommentLine(text: "nothing to do: no rule fired for this range")
            }
            ForEach(report.findings) { finding in
                VStack(alignment: .leading, spacing: 8) {
                    HStack(alignment: .top, spacing: 12) {
                        Rectangle().fill(ink(finding.tone)).frame(width: 5)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(finding.title)
                                .font(.system(size: 15, weight: .semibold))
                                .foregroundStyle(Theme.phosphorBright)
                                .fixedSize(horizontal: false, vertical: true)
                            Text(finding.detail)
                                .font(.system(size: 13)).foregroundStyle(Theme.dim)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                    if finding.verb == "open_board" {
                        DecryptButton {
                            PhoneAnalytics.shared.historyFindingPressed(kind: finding.kind)
                            if let url = URL(string: "bobphone://board") {
                                PhoneRouter.shared.open(url)
                            }
                        } label: {
                            Text(finding.verbLabel.isEmpty ? "Open the board" : finding.verbLabel)
                                .font(Theme.mono(12, weight: .semibold))
                                .foregroundStyle(Theme.phosphor)
                                .padding(.horizontal, 14)
                                .frame(minHeight: 44)
                                .overlay(RoundedRectangle(cornerRadius: Theme.controlRadius)
                                    .strokeBorder(Theme.phosphor, lineWidth: 1))
                        }
                        .padding(.leading, 17)
                        .accessibilityLabel(finding.verbLabel.isEmpty
                                            ? "Open the board" : finding.verbLabel)
                    }
                }
                .padding(.vertical, 10).padding(.trailing, 10)
                .background(RoundedRectangle(cornerRadius: Theme.cardRadius).fill(Theme.card))
                .clipShape(RoundedRectangle(cornerRadius: Theme.cardRadius))
                .accessibilityElement(children: .contain)
            }
        }
    }

    // MARK: - Where the time goes

    private func breakdown(_ report: Insights.Report) -> some View {
        let b = report.breakdown
        return VStack(alignment: .leading, spacing: 8) {
            Text("Where an average card's time goes")
                .font(.system(size: 20, weight: .semibold))
                .foregroundStyle(Theme.phosphorBright)
                .accessibilityAddTraits(.isHeader)
            Text(b.lead.isEmpty ? "No finished cards in this range." : b.lead)
                .font(.system(size: 13)).foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
            if !b.segments.isEmpty {
                let total = max(b.segments.reduce(0) { $0 + $1.minutes }, 0.0001)
                GeometryReader { geo in
                    HStack(spacing: 0) {
                        ForEach(b.segments) { segment in
                            Rectangle().fill(segmentInk(segment.key))
                                .frame(width: max(geo.size.width * segment.minutes / total,
                                                  segment.minutes > 0 ? 2 : 0))
                        }
                    }
                }
                .frame(height: 28)
                .clipShape(RoundedRectangle(cornerRadius: 6))
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(b.segments.map { "\($0.label) \($0.text)" }
                    .joined(separator: ", "))
                VStack(alignment: .leading, spacing: 4) {
                    ForEach(b.segments) { segment in
                        HStack(spacing: 6) {
                            Text("■").foregroundStyle(segmentInk(segment.key))
                            Text(segment.label).foregroundStyle(Theme.dim)
                            Text(segment.text).fontWeight(.semibold)
                                .foregroundStyle(Theme.phosphorBright)
                        }
                        .font(.system(size: 13))
                    }
                }
                .accessibilityHidden(true)
            }
        }
    }

    private func segmentInk(_ key: String) -> Color {
        switch key {
        case "queue": return Theme.faint
        case "execution": return Theme.phosphor
        case "rework": return Theme.alarm
        case "manual_check": return Theme.control
        default: return Theme.amber
        }
    }
}
