import SwiftUI

// The History page's lower panels: By project, By model, Helpers, Skills,
// Rhythm and Limits. Every figure and word is `HistoryDesk`'s (and through it
// `LedgerFold`'s); this only decides where it sits. The page's insights are
// `HistoryInsightsViews`.

/// How many columns the page has room for.
enum HistoryDeskLayout {
    static let twoFrom: CGFloat = 700
    static let threeFrom: CGFloat = 1_000

    static func columns(_ width: CGFloat) -> Int {
        if width >= threeFrom { return 3 }
        return width >= twoFrom ? 2 : 1
    }
}

/// Equal columns; every panel of a row is as tall as the tallest.
struct DeskColumns: Layout {
    let columns: Int
    var gap: CGFloat = Look.Size.gap

    private func width(_ proposal: ProposedViewSize) -> CGFloat {
        let whole = proposal.width ?? 600
        return max((whole - gap * CGFloat(columns - 1)) / CGFloat(columns), 1)
    }

    private func rows(_ subviews: Subviews, width: CGFloat) -> [CGFloat] {
        stride(from: 0, to: subviews.count, by: columns).map { start in
            subviews[start..<min(start + columns, subviews.count)]
                .map { $0.sizeThatFits(.init(width: width, height: nil)).height }.max() ?? 0
        }
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews,
                      cache: inout ()) -> CGSize {
        let width = width(proposal)
        let rows = rows(subviews, width: width)
        return CGSize(width: width * CGFloat(columns) + gap * CGFloat(columns - 1),
                      height: rows.reduce(0, +) + gap * CGFloat(max(rows.count - 1, 0)))
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews,
                       cache: inout ()) {
        let width = width(.init(width: bounds.width, height: nil))
        let rows = rows(subviews, width: width)
        var y = bounds.minY
        for (row, height) in rows.enumerated() {
            for column in 0..<columns where row * columns + column < subviews.count {
                subviews[row * columns + column].place(
                    at: CGPoint(x: bounds.minX + CGFloat(column) * (width + gap), y: y),
                    proposal: .init(width: width, height: height))
            }
            y += height + gap
        }
    }
}

/// One card of the page: a title, what it is about, and its content.
struct DeskPanel<Content: View>: View {
    let title: String
    var aside: String = ""
    @ViewBuilder var content: Content

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
        VStack(alignment: .leading, spacing: 8) {
            VStack(alignment: .leading, spacing: 1) {
                Text(title)
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                    .accessibilityAddTraits(.isHeader)
                if !aside.isEmpty {
                    Text(aside)
                        .lookFont(.fine)
                        .foregroundStyle(Look.muted)
                }
            }
            .fixedSize(horizontal: false, vertical: true)
            content
        }
        .padding(.horizontal, Look.Size.edge)
        .padding(.vertical, Look.Size.gap)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(shape.fill(Look.card))
        .lookContrastEdge(shape)
    }
}

// MARK: - The panels

/// A bar list: By project (a click chooses it in the sidebar, a second shows
/// all), Helpers and Skills.
struct DeskBars: View {
    let rows: [DeskBar]
    var selected: String = ""
    var pressed: ((DeskBar) -> Void)?
    var onBoard: ((DeskBar) -> Void)?

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 8, style: .continuous)
        VStack(spacing: 2) {
            if rows.isEmpty {
                Text("Nothing in these days.")
                    .lookFont(.body)
                    .foregroundStyle(Look.muted)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            ForEach(rows) { row in
                if let pressed {
                    let on = !selected.isEmpty && selected == row.root
                    DecryptButton { pressed(row) } label: {
                        content(row).background(shape.fill(on ? Look.selected : Look.card))
                    }
                    .buttonStyle(LookBareStyle(shape: shape))
                    .contextMenu {
                        DecryptButton { pressed(row) } label: {
                            Text(on ? "Show All Projects" : "Show Only \(row.name)")
                        }
                        if let onBoard {
                            DecryptButton { onBoard(row) } label: {
                                Text("Show \(row.name) on the Board")
                            }
                        }
                    }
                    .accessibilityLabel("\(row.name), \(row.value)")
                    .accessibilityHint(on ? "Shows every project" : "Shows only this project")
                    .accessibilityAddTraits(on ? .isSelected : [])
                } else {
                    content(row)
                        .accessibilityElement(children: .combine)
                }
            }
        }
        // The rows' own inset keeps their words on the panel's edge.
        .padding(.horizontal, -8)
    }

    private func content(_ row: DeskBar) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                Text(row.name)
                    .foregroundStyle(Look.text)
                    .lineLimit(1)
                Spacer(minLength: 6)
                if !row.detail.isEmpty {
                    Text(row.detail).lookFont(.fine).foregroundStyle(Look.muted)
                }
                Text(row.value).monospacedDigit().foregroundStyle(Look.text)
            }
            .lookFont(.detail)
            Capsule().fill(Look.track).frame(height: 5)
                .overlay(alignment: .leading) {
                    GeometryReader { geo in
                        Capsule().fill(Look.accent)
                            .frame(width: geo.size.width * CGFloat(min(max(row.share, 0), 1)))
                    }
                }
        }
        .padding(.vertical, 4)
        .padding(.horizontal, 8)
    }
}

struct DeskModelMix: View {
    let rows: [DeskBar]

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 2) {
                ForEach(rows.filter { $0.share > 0 }) { row in
                    Rectangle().fill(tone(row))
                        .frame(maxWidth: .infinity)
                        .layoutPriority(row.share)
                        .frame(height: 12)
                }
            }
            .clipShape(Capsule())
            .accessibilityHidden(true)
            ForEach(rows) { row in
                HStack(spacing: 8) {
                    Circle().fill(tone(row)).frame(width: 8, height: 8)
                    Text(row.name).foregroundStyle(Look.text).lineLimit(1)
                    Spacer(minLength: 6)
                    Text(row.value).monospacedDigit().foregroundStyle(Look.text)
                    Text(row.detail).lookFont(.fine).foregroundStyle(Look.muted)
                        .frame(width: 34, alignment: .trailing)
                }
                .lookFont(.detail)
                .accessibilityElement(children: .combine)
            }
        }
    }

    /// The name stands beside each dot, so colour only separates the
    /// assistants: Claude green, Grok grey, Codex bright.
    private func tone(_ row: DeskBar) -> LookColor {
        let lower = row.id.lowercased()
        if lower.hasPrefix("grok") { return Look.subtle }
        if lower.hasPrefix("gpt") || lower.contains("codex") { return Look.text }
        return Look.accent
    }
}

struct DeskHeat: View {
    let hours: [Int]
    let peak: Int?

    var body: some View {
        let top = max(hours.max() ?? 0, 1)
        VStack(alignment: .leading, spacing: 6) {
            Text(peak.map { "Most work lands at \(String(format: "%02d", $0)):00. Brighter means more turns." }
                 ?? "No turns in these days.")
                .lookFont(.detail).foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 3) {
                ForEach(0..<24, id: \.self) { hour in
                    RoundedRectangle(cornerRadius: 3)
                        .fill(Look.accent)
                        .opacity(hours[hour] > 0 ? 0.12 + 0.88 * Double(hours[hour]) / Double(top) : 0.05)
                        .aspectRatio(1 / 1.6, contentMode: .fit)
                        .frame(maxWidth: .infinity)
                }
            }
            HStack {
                ForEach(["00", "06", "12", "18"], id: \.self) { label in
                    Text(label).lookFont(.fine).foregroundStyle(Look.muted)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(peak.map { "Turns by hour of day, busiest at \(String(format: "%02d", $0)) hundred" }
                            ?? "Turns by hour of day, none")
    }
}

struct DeskLimitsBody: View {
    let limits: DeskLimits

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .top, spacing: 16) {
                now(limits.fiveHour, "5 hours now")
                now(limits.sevenDay, "7 days now")
                now(limits.burn, "burn rate")
                now(String(limits.full), "times full")
            }
            if let pressure = limits.pressure {
                LimitPressureView(picture: pressure)
            } else {
                Text("No limit readings in these days.")
                    .lookFont(.detail).foregroundStyle(Look.muted)
            }
        }
    }

    private func now(_ value: String, _ label: String) -> some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(value).lookFont(.strong).monospacedDigit().foregroundStyle(Look.text)
            Text(label).lookFont(.fine).foregroundStyle(Look.muted)
        }
        .accessibilityElement(children: .combine)
    }
}
