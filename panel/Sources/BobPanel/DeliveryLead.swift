import SwiftUI

/// The **Delivery Agent** on the Mac (`docs/delivery-lead.md`): its row under
/// Agents, and what its side panel holds.
enum DeliveryLead {
    static let title = "Delivery Agent"
    static let symbol = "gauge.with.needle"
    static let refusedNote = "Dark Army refused to open the Delivery Agent."
    static let watching = "Watches and proposes. Its own fixes on main are switched off in Settings."
    static let noFixes = "No fixes yet."
    static let unread = "Dark Army has not measured the work yet."
    /// The newest fixes the strip lists.
    static let shownFixes = 3
}

/// In its side panel: each step of the work with its daemon-made line,
/// the slowest marked, then its newest fixes.
struct DeliveryStrip: View {
    let factory: FactorySection

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if !factory.available {
                line(DeliveryLead.unread, ink: Look.muted)
            }
            ForEach(factory.stations) { station in
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(station.label)
                        .lookFont(.detail, .semibold)
                        .foregroundStyle(Look.text)
                        .frame(width: 90, alignment: .leading)
                    line(station.line, ink: station.worst ? Look.text : Look.muted)
                    Spacer(minLength: 0)
                    if station.worst {
                        LookTag(words: "Slowest", tone: .warning)
                    }
                }
                .accessibilityElement(children: .combine)
            }
            if factory.available {
                if !factory.landing { line(DeliveryLead.watching, ink: Look.muted) }
                if factory.fixes.isEmpty {
                    line(DeliveryLead.noFixes, ink: Look.muted)
                }
                ForEach(factory.fixes.prefix(DeliveryLead.shownFixes)) { fix in
                    line("\(fix.title): \(fix.line)", ink: Look.muted)
                }
            }
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func line(_ words: String, ink: LookColor) -> some View {
        Text(words)
            .lookFont(.detail)
            .foregroundStyle(ink)
            .fixedSize(horizontal: false, vertical: true)
    }
}
