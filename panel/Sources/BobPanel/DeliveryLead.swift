import SwiftUI

/// The **Delivery Agent** on the Mac (`docs/delivery-lead.md`): its row under
/// Agents, and its conversation, which the person only reads. Anything for it
/// goes through the Chief Agent.
enum DeliveryLead {
    static let title = "Delivery Agent"
    static let symbol = "gauge.with.needle"
    static let refusedNote = "Dark Army refused to open the Delivery Agent."
    static let readOnly = "You only read here. The Chief Agent passes messages on, and brings you its questions."
    static let ask = "Ask the Chief Agent"
    static let watching = "Watches and proposes. Its own fixes on main are switched off in Settings."
    static let noFixes = "No fixes yet."
    static let unread = "Dark Army has not measured the work yet."
    /// The newest fixes the strip lists.
    static let shownFixes = 3
}

/// Above its conversation: each step of the work with its daemon-made line,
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
        .overlay(alignment: .bottom) { Rectangle().fill(Theme.hair).frame(height: 1) }
    }

    private func line(_ words: String, ink: LookColor) -> some View {
        Text(words)
            .lookFont(.detail)
            .foregroundStyle(ink)
            .fixedSize(horizontal: false, vertical: true)
    }
}

/// Where a message box would stand.
struct DeliveryFoot: View {
    let ask: () -> Void

    var body: some View {
        HStack(spacing: 12) {
            Text(DeliveryLead.readOnly)
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            LookVerbButton(verb: LookVerb(id: "delivery.ask", title: DeliveryLead.ask,
                                          role: .outlined, action: ask))
        }
        .padding(12)
    }
}
