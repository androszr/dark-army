import SwiftUI

/// One terminal's line: the state dot, the card or agent, and the state.
struct TerminalEntryRow: View {
    let entry: TerminalTabs.Entry
    var current = false

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            Circle().fill(TerminalSwitcher.colour(entry.state))
                .frame(width: 8, height: 8)
                .padding(.top, 5)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(entry.title)
                    .font(Theme.mono(13, weight: current ? .semibold : .medium))
                    .foregroundStyle(Theme.phosphorBright)
                    .fixedSize(horizontal: false, vertical: true)
                Text(entry.nickname.isEmpty || entry.nickname == entry.title
                     ? entry.state.word : "\(entry.nickname) · \(entry.state.word)")
                    .font(Theme.mono(11))
                    .foregroundStyle(TerminalSwitcher.colour(entry.state))
            }
            Spacer(minLength: 0)
        }
        .frame(minHeight: 44)
        .contentShape(Rectangle())
    }
}

/// The hosted terminals: building the entries from the snapshot (Agents'
/// *Only with a terminal*) and opening one.
enum TerminalSwitcher {
    @MainActor
    static func entries(_ snapshot: Snapshot) -> [TerminalTabs.Entry] {
        let a = snapshot.agents
        let buckets: [(String, [Agent])] = [("waiting", a.waiting), ("running", a.running),
                                            ("sleeping", a.sleeping)]
        let rows = buckets.flatMap { bucket, agents in
            agents.filter { $0.ownTerminal }.map {
                TerminalTabs.Entry(sessionId: $0.sessionId, project: $0.project,
                                   cardTitle: $0.cardTitle, nickname: $0.nickname,
                                   bucket: bucket, startedAt: $0.startedAt,
                                   originBy: $0.originBy)
            }
        }
        return TerminalTabs.entries(rows, mission: snapshot.mission.sessionId,
                                    tabs: snapshot.mission.tabs.map(\.sessionId))
    }

    /// Open the agent on its Terminal tab — the chat, with the raw screen
    /// one press away. `replacing` swaps the top rung (the raw screen's
    /// cover coming down on another agent) rather than stacking another.
    /// False when the agent's row is gone and nothing opened.
    @MainActor
    @discardableResult
    static func open(_ sessionId: String, client: PhoneClient,
                     sheets: PhoneSheetRouter, replacing: Bool = false) -> Bool {
        guard let (agent, bucket) = client.snapshot.agents.row(session: sessionId) else { return false }
        open(agent, category: Category(rawValue: bucket) ?? .running, sheets: sheets,
             replacing: replacing)
        return true
    }

    /// The same for a row already held, which may be in a bucket
    /// `Agents.row(session:)` leaves out.
    @MainActor
    static func open(_ agent: Agent, category: Category, sheets: PhoneSheetRouter,
                     replacing: Bool = false) {
        let entry = PhoneSheet.agent(agent, category)
        sheets.terminalRequest = agent.sessionId
        if replacing { sheets.replaceTop(entry) } else { sheets.show(entry) }
    }

    /// Another agent's sheet in place of the top one, on the sheet itself:
    /// the terminal's *Answer*, which must not land on a remembered page.
    @MainActor
    @discardableResult
    static func answer(_ sessionId: String, client: PhoneClient,
                      sheets: PhoneSheetRouter) -> Bool {
        guard let (agent, bucket) = client.snapshot.agents.row(session: sessionId) else { return false }
        sheets.terminalRequest = nil
        sheets.replaceTop(.agent(agent, Category(rawValue: bucket) ?? .waiting))
        sheets.topState?.opensFromMemory = false
        sheets.topState?.agentScreen = .main
        return true
    }

    static func colour(_ state: TerminalTabs.State) -> Color {
        switch state {
        case .waiting: return Theme.needsYou
        case .working: return Theme.phosphor
        case .idle: return Theme.faint
        }
    }
}

/// The one slim bar over a live terminal: Close, the face with the shown
/// terminal's name and place ("2 of 4"), and the menu. A sideways swipe on
/// the bar, or VoiceOver's up and down, pages to another terminal in place.
struct TerminalPagesHeader: View {
    let entries: [TerminalTabs.Entry]
    let current: String
    let fallbackTitle: String
    let slug: String
    let face: LookFace.State
    let words: String
    let close: () -> Void
    let menu: [LookVerb]
    let pick: (String) -> Void

    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        let ids = entries.map(\.sessionId)
        let shown = entries.first { $0.sessionId == current }
        let position = TerminalPages.position(of: current, in: ids)
        let title = shown?.title ?? fallbackTitle
        let place = entries.count > 1
            ? TerminalPages.mark(position, count: entries.count) : ""
        let state = [words, place].filter { !$0.isEmpty }.joined(separator: " \u{00B7} ")
        HStack(spacing: Look.Size.gap) {
            LookRoundButton(symbol: "xmark", label: "Close", action: close)
            AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: 8) {
                LookFace(slug: slug, state: face, size: 32)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 0) {
                    Text(title)
                        .lookFont(.strong)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                    if !state.isEmpty {
                        Text(state)
                            .lookFont(.fine)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
            .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
            .accessibilityElement(children: .combine)
            .accessibilityLabel(TerminalPages.spoken(title: title, position: position))
            .accessibilityAdjustableAction { direction in
                switch direction {
                case .increment:
                    step(forward: true, in: ids)
                case .decrement:
                    step(forward: false, in: ids)
                @unknown default:
                    break
                }
            }
            LookMoreMenu(more: menu, round: true)
        }
        .contentShape(Rectangle())
        .simultaneousGesture(DragGesture(minimumDistance: 24, coordinateSpace: .local)
            .onEnded { drag in
                switch AgentSheetSwipe.direction(dx: drag.translation.width,
                                                 dy: drag.translation.height) {
                case .next: step(forward: true, in: ids)
                case .previous: step(forward: false, in: ids)
                case nil: break
                }
            })
    }

    private func step(forward: Bool, in ids: [String]) {
        if let next = TerminalPages.neighbour(of: current, in: ids, forward: forward) {
            pick(next)
        }
    }
}

extension View {
    /// The bar's own ground on a light phone, where the page under it is
    /// dark; in dark the bar lies on the page as it is.
    @ViewBuilder
    func terminalBar(app: ColorScheme) -> some View {
        if app == .light {
            padding(8).lookGlass(in: RoundedRectangle(cornerRadius: Look.Radius.option,
                                                      style: .continuous))
        } else {
            self
        }
    }
}
