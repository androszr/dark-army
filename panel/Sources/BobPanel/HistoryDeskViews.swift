import SwiftUI

// The History page's lower panels: By project, By model, Helpers, Skills,
// Rhythm and Limits. Every figure and word is `HistoryDesk`'s (and through it
// `LedgerFold`'s); this only decides where it sits. Colours are the panel's
// own tokens — Claude's green, Grok's dim, Codex's bright text; amber is
// "your turn" and never money. The page's insights are `HistoryInsightsViews`.

/// A provider's ink on the chart and in the swatches.
enum DeskInk {
    static func color(provider: String) -> Color {
        switch provider {
        case "grok": return Theme.dim
        case "codex": return Theme.phosphorBright
        default: return Theme.phosphor
        }
    }

    /// A phase dot. Never amber (your turn); the name sits beside the dot so
    /// the ink is not the only signal.
    static func color(phase: String) -> Color {
        switch phase {
        case "refinement": return Theme.dim
        case "implementation": return Theme.phosphor
        case "review": return Theme.phosphorBright
        case "verification": return Theme.control
        default: return Theme.faint
        }
    }
}

/// Where the page's two-column layouts begin.
enum HistoryDeskLayout {
    /// The width below which the panels stack in one column.
    static let wideThreshold: CGFloat = 880
}

struct DeskPanel<Content: View>: View {
    let title: String
    var aside: String = ""
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(title)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(Theme.phosphorBright)
                    .accessibilityAddTraits(.isHeader)
                if !aside.isEmpty {
                    Text(aside)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.faint)
                }
            }
            content
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .topLeading)
        .background(RoundedRectangle(cornerRadius: Theme.cardRadius).fill(Theme.bar))
        .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius)
            .strokeBorder(Theme.hair, lineWidth: 1))
    }
}

// MARK: - The panels below the grid

/// A bar list: By project (pressing one sets the project filter), By model.
struct DeskBars: View {
    let rows: [DeskBar]
    var selected: String = ""
    var pressed: ((DeskBar) -> Void)?

    var body: some View {
        VStack(spacing: 6) {
            ForEach(rows) { row in
                if let pressed {
                    Button { pressed(row) } label: { content(row) }
                        .buttonStyle(.plain)
                        .clickable()
                        .accessibilityLabel("\(row.name), \(row.value)")
                        .accessibilityHint("Filters History to this project")
                        .accessibilityAddTraits(selected == row.root ? .isSelected : [])
                } else {
                    content(row)
                        .accessibilityElement(children: .combine)
                }
            }
        }
    }

    private func content(_ row: DeskBar) -> some View {
        let on = !selected.isEmpty && selected == row.root
        return VStack(alignment: .leading, spacing: 3) {
            HStack {
                Text(row.name)
                    .font(.system(size: 12, weight: on ? .semibold : .regular))
                    .foregroundStyle(on ? Theme.phosphor : Theme.phosphorBright)
                    .lineLimit(1)
                Spacer(minLength: 6)
                if !row.detail.isEmpty {
                    Text(row.detail).font(Theme.mono(10)).foregroundStyle(Theme.faint)
                }
                Text(row.value).font(Theme.mono(11)).foregroundStyle(Theme.dim)
            }
            Rectangle().fill(Theme.well).frame(height: 5)
                .overlay(alignment: .leading) {
                    GeometryReader { geo in
                        Rectangle().fill(Theme.phosphor)
                            .frame(width: geo.size.width * CGFloat(row.share))
                    }
                }
        }
        .padding(.vertical, 2)
        .padding(.horizontal, 4)
        .background(on ? Theme.phosphor.opacity(0.10) : Color.clear)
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
            .accessibilityHidden(true)
            ForEach(rows) { row in
                HStack(spacing: 8) {
                    Rectangle().fill(tone(row)).frame(width: 8, height: 8)
                    Text(row.name).font(.system(size: 12))
                        .foregroundStyle(Theme.phosphorBright).lineLimit(1)
                    Spacer(minLength: 6)
                    Text(row.value).font(Theme.mono(11)).foregroundStyle(Theme.dim)
                    Text(row.detail).font(Theme.mono(10)).foregroundStyle(Theme.faint)
                        .frame(width: 34, alignment: .trailing)
                }
                .accessibilityElement(children: .combine)
            }
        }
    }

    /// The mix is told apart by the name beside each swatch, so ink only has
    /// to separate the providers.
    private func tone(_ row: DeskBar) -> Color {
        let lower = row.id.lowercased()
        if lower.hasPrefix("grok") { return DeskInk.color(provider: "grok") }
        if lower.hasPrefix("gpt") || lower.contains("codex") { return DeskInk.color(provider: "codex") }
        return Theme.phosphor
    }
}

struct DeskHeat: View {
    let hours: [Int]
    let peak: Int?

    var body: some View {
        let top = max(hours.max() ?? 0, 1)
        VStack(alignment: .leading, spacing: 6) {
            Text(peak.map { "Most work lands at \(String(format: "%02d", $0)):00. Brighter means more turns." }
                 ?? "No turns in this range.")
                .font(.system(size: 12)).foregroundStyle(Theme.dim)
            HStack(spacing: 3) {
                ForEach(0..<24, id: \.self) { hour in
                    RoundedRectangle(cornerRadius: 3)
                        .fill(Theme.phosphor)
                        .opacity(hours[hour] > 0 ? 0.12 + 0.88 * Double(hours[hour]) / Double(top) : 0.05)
                        .aspectRatio(1 / 1.6, contentMode: .fit)
                        .frame(maxWidth: .infinity)
                }
            }
            .accessibilityHidden(true)
            HStack {
                ForEach(["00", "06", "12", "18"], id: \.self) { label in
                    Text(label).font(Theme.mono(9)).foregroundStyle(Theme.faint)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            .accessibilityHidden(true)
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
            HStack(spacing: 18) {
                now(limits.fiveHour, "5-hour now")
                now(limits.sevenDay, "7-day now")
                now(limits.burn, "burn rate")
                now(String(limits.full), "times at 100%")
            }
            if let pressure = limits.pressure {
                LimitPressureView(picture: pressure)
            } else {
                Text("No limit readings in this range.")
                    .font(.system(size: 12)).foregroundStyle(Theme.faint)
            }
        }
    }

    private func now(_ value: String, _ label: String) -> some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(value).font(.system(size: 16, weight: .semibold).monospacedDigit())
                .foregroundStyle(Theme.phosphorBright)
            Text(label).font(Theme.mono(9)).foregroundStyle(Theme.faint)
        }
        .accessibilityElement(children: .combine)
    }
}
