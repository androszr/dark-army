import SwiftUI

/// The two standing agents with a page of their own beside the Chief Agent's
/// (`docs/phone-contract.md`, *The Scout Agent and the Delivery Agent*): one
/// table of their words, their draft keys and what opens them. `CommView`
/// draws the page, `FleetView` the rows.
enum StandingAgent: String, Identifiable, CaseIterable {
    case scout, delivery

    var id: String { rawValue }

    var title: String { self == .scout ? "Scout Agent" : DeliveryLead.title }

    /// What the row in Agents is known by, open or not: never a tab id.
    var rowTab: String { self == .scout ? "scout-agent" : DeliveryLead.rowTab }

    var draftKey: String { self == .scout ? ChatDrafts.scoutKey : ChatDrafts.deliveryKey }

    var openAction: String {
        self == .scout ? PhoneActions.scoutOpen : PhoneActions.deliveryOpen
    }

    /// The sheet: what the Mac shows in the panel beside the chat.
    var sideTitle: String { self == .scout ? "Scouting" : "How the work flows" }
    var sideSymbol: String { self == .scout ? "binoculars" : DeliveryLead.symbol }

    var openVerb: String { "Open the \(title)" }
    var offTitle: String { "The \(title) is not running" }
    var offLine: String {
        self == .scout ? "He reads the field every day and keeps the ideas worth borrowing."
            : "It watches how work flows and repairs small causes."
    }
    static let startingTitle = "Opening on your Mac"

    /// The Mac's own words above its message field (`AgentSide.advice`).
    static let advice = "You can write here. Going through the Chief Agent is the better way."
    static let ask = "Ask the Chief Agent"
    static let scoutLine = "Reads the field every day"

    /// Which of the two a tab is, `nil` for a lead's or the Chief Agent's. The
    /// Scout Agent is one only where the Mac says the person may write to
    /// both: before that his tab is one of the leads', as it always was.
    static func of(_ tab: MissionTab, in mission: MissionSection) -> StandingAgent? {
        if tab.delivery { return .delivery }
        return tab.scout && mission.agentsWritable ? .scout : nil
    }

    /// The rows Agents always draws, in order: the Delivery Agent last.
    static func rows(in mission: MissionSection) -> [StandingAgent] {
        guard mission.available else { return [] }
        return mission.agentsWritable ? [.scout, .delivery] : [.delivery]
    }

    static func row(_ tab: String) -> StandingAgent? { allCases.first { $0.rowTab == tab } }

    /// Its open tab, `nil` while it is not running.
    func tab(in mission: MissionSection) -> MissionTab? {
        mission.tabs.first { $0.alive && Self.of($0, in: mission) == self }
    }

    /// The row's second line while it asks nothing.
    func line(_ snapshot: Snapshot) -> String {
        if self == .delivery { return DeliveryLead.detail(snapshot.factory) }
        let day = snapshot.mission.scoutLine
        return day.isEmpty ? Self.scoutLine : day
    }
}

/// One quiet line over the message field, with the way to the Chief Agent. It
/// stops nothing.
struct AskChiefLine: View {
    let ask: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(StandingAgent.advice)
                .lookFont(.fine)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
            DecryptButton(action: ask) {
                Text(StandingAgent.ask)
                    .lookFont(.fine, .semibold)
                    .foregroundStyle(Look.accent)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(minHeight: Look.Size.target, alignment: .leading)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
        }
        .padding(.horizontal, Look.Size.edge)
        .padding(.top, 6)
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// The side content as a sheet: the ideas for the Scout Agent, the steps of
/// the work for the Delivery Agent. A card opened in it closes the sheet
/// first and opens where every card opens.
struct AgentSideSheet: View {
    let agent: StandingAgent
    @ObservedObject var client: PhoneClient
    /// What the sheet hands on once it has gone.
    let handOff: (PhoneSheet) -> Void
    @StateObject private var own = PhoneSheetRouter()

    static let screen = "sheet_agent_side"

    var body: some View {
        Group {
            switch agent {
            case .scout:
                NavigationStack { ScoutingScreen(client: client) }
            case .delivery:
                ScrollView {
                    VStack(alignment: .leading, spacing: 0) {
                        Text(agent.sideTitle)
                            .lookFont(.headline)
                            .foregroundStyle(Look.text)
                            .accessibilityAddTraits(.isHeader)
                            .padding(.horizontal, Look.Size.edge)
                            .padding(.top, Look.Size.edge)
                        DeliveryStrip(factory: client.snapshot.factory)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
        .environmentObject(own)
        .onAppear {
            own.handOff = handOff
            PhoneAnalytics.shared.pushOverlay(Self.screen)
        }
        .onDisappear { PhoneAnalytics.shared.popOverlay(Self.screen) }
    }
}

/// Either agent's page pushed over Agents. A Mac that does not take the
/// person's words for the Delivery Agent keeps the page that only reads.
struct StandingPush: ViewModifier {
    @Binding var open: StandingAgent?
    @ObservedObject var client: PhoneClient
    /// Whether Agents is the tab in front: only then is the chat watched.
    let front: Bool
    let askChief: () -> Void

    func body(content: Content) -> some View {
        content.navigationDestination(item: $open) { agent in
            Group {
                if agent == .delivery, !client.snapshot.mission.agentsWritable {
                    DeliveryLeadView(client: client, selected: front && open != nil,
                                     askChief: askChief)
                } else {
                    CommView(client: client, selected: front && open != nil,
                             standing: agent, askChief: askChief)
                }
            }
            .toolbar(.hidden, for: .navigationBar)
        }
    }
}
