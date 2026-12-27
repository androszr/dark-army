import SwiftUI

/// The **Delivery Agent** on the phone (`docs/delivery-lead.md`): one row at
/// the top of Agents, and its conversation, which the person only reads.
/// Anything for it goes through the Chief Agent.
enum DeliveryLead {
    static let title = "Delivery Agent"
    /// What its row in Agents is known by, open or not: never a tab id.
    static let rowTab = "delivery-lead"
    static let symbol = "gauge.with.needle"
    static let rowLine = "Watches how work flows"
    static let readOnly = "You only read here. The Chief Agent passes messages on, and brings you its questions."
    static let ask = "Ask the Chief Agent"
    static let watching = "Watches and proposes. Its own fixes on main are switched off on the Mac."
    static let noFixes = "No fixes yet."
    static let unread = "The Mac has not measured the work yet."
    static let older = "This Mac's Dark Army has no Delivery Agent yet."
    static let starting = "Opening it on the Mac…"
    static let start = "Open the Delivery Agent"
    static let shownFixes = 3

    /// The Agents row's second line: the slowest step while there is one.
    static func detail(_ factory: FactorySection) -> String {
        guard let worst = factory.stations.first(where: \.worst) else { return rowLine }
        return "Slowest: \(worst.label). \(worst.line)"
    }
}

/// Its page: the steps of the work, then the conversation, then the way to
/// the Chief Agent where a message field would stand.
struct DeliveryLeadView: View {
    @ObservedObject var client: PhoneClient
    /// Whether this page is the one on screen: only then is it watched.
    let selected: Bool
    let askChief: () -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var opening = false
    @State private var note = ""

    private var mission: MissionSection { client.snapshot.mission }
    private var factory: FactorySection { client.snapshot.factory }
    private var tab: MissionTab? { mission.tabs.first { $0.delivery && $0.alive } }

    private var status: String {
        guard let tab else { return opening ? "starting" : "off" }
        return CommRules.status(
            available: mission.available, alive: tab.alive, exited: false,
            sessionId: tab.sessionId,
            rowState: client.snapshot.agents.row(session: tab.sessionId)?.1 ?? "")
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            LookTopBar(lead: .back({ dismiss() }), title: DeliveryLead.title)
            if let tab, !tab.sessionId.isEmpty {
                DeliveryStrip(factory: factory)
                CommChatView(client: client, session: tab.sessionId, selected: selected,
                             status: status, echoes: [], name: DeliveryLead.title,
                             followsLook: true)
                    .id(tab.sessionId)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: Look.Size.gap) {
                        DeliveryStrip(factory: factory)
                        closed
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
            foot
        }
        .background(ChatInk.bg)
        .onAppear { open() }
    }

    @ViewBuilder
    private var closed: some View {
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            if !note.isEmpty {
                words(note, ink: Look.warning)
            } else if !mission.available {
                words(DeliveryLead.older, ink: Look.muted)
            } else {
                words(DeliveryLead.starting, ink: Look.muted)
            }
            if mission.available, !opening {
                LookVerbButton(verb: LookVerb(id: "delivery.open", title: DeliveryLead.start,
                                              role: .plain) { open() })
            }
        }
        .padding(.horizontal, Look.Size.edge)
    }

    private var foot: some View {
        VStack(alignment: .leading, spacing: 8) {
            words(DeliveryLead.readOnly, ink: Look.muted)
            LookVerbButton(verb: LookVerb(id: "delivery.ask", title: DeliveryLead.ask,
                                          role: .plain) {
                dismiss()
                askChief()
            }, wide: true)
        }
        .padding(.horizontal, Look.Size.edge)
        .padding(.vertical, 10)
    }

    private func words(_ text: String, ink: LookColor) -> some View {
        Text(text)
            .lookFont(.detail)
            .foregroundStyle(ink)
            .fixedSize(horizontal: false, vertical: true)
    }

    /// Opens it on the Mac, or finds it alive.
    private func open() {
        guard mission.available, !opening else { return }
        opening = true
        note = ""
        Task { @MainActor in
            let result = await client.post(action: PhoneActions.deliveryOpen)
            opening = false
            if !result.ok { note = result.detail }
        }
    }
}

/// Each step of the work with the Mac's own line, the slowest marked, then
/// the newest fixes.
struct DeliveryStrip: View {
    let factory: FactorySection

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if !factory.available { line(DeliveryLead.unread) }
            ForEach(factory.stations) { station in
                VStack(alignment: .leading, spacing: 2) {
                    HStack(spacing: 8) {
                        Text(station.label)
                            .lookFont(.detail, .semibold)
                            .foregroundStyle(Look.text)
                        if station.worst { LookTag(words: "Slowest", tone: .warning) }
                    }
                    line(station.line)
                }
                .accessibilityElement(children: .combine)
            }
            if factory.available {
                if !factory.landing { line(DeliveryLead.watching) }
                if factory.fixes.isEmpty { line(DeliveryLead.noFixes) }
                ForEach(factory.fixes.prefix(DeliveryLead.shownFixes)) { fix in
                    line("\(fix.title): \(fix.line)")
                }
            }
        }
        .padding(.horizontal, Look.Size.edge)
        .padding(.vertical, 10)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func line(_ words: String) -> some View {
        Text(words)
            .lookFont(.detail)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
    }
}

/// Its page pushed over Agents.
struct DeliveryPush: ViewModifier {
    @Binding var open: Bool
    @ObservedObject var client: PhoneClient
    let front: Bool
    let askChief: () -> Void

    func body(content: Content) -> some View {
        content.navigationDestination(isPresented: $open) {
            DeliveryLeadView(client: client, selected: front && open, askChief: askChief)
                .toolbar(.hidden, for: .navigationBar)
        }
    }
}
