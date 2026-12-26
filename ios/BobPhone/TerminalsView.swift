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

    static func colour(_ state: TerminalTabs.State) -> Color {
        switch state {
        case .waiting: return Theme.needsYou
        case .working: return Theme.phosphor
        case .idle: return Theme.faint
        }
    }
}

/// The band above the full-screen terminal: the lead (the agent's face and
/// name), then the shown terminal's state dot and name, then one dot per open
/// terminal (a count past `TerminalPages.dotCap`). A tap on a dot, a sideways
/// swipe anywhere on the band and VoiceOver's step all call `pick`; the
/// terminal screen below is a sibling and keeps its own scrolling and
/// selection.
struct TerminalPagesHeader<Lead: View>: View {
    let entries: [TerminalTabs.Entry]
    let current: String
    let fallbackTitle: String
    @ViewBuilder let lead: () -> Lead
    let pick: (String) -> Void

    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        let ids = entries.map(\.sessionId)
        let shown = entries.first { $0.sessionId == current }
        let position = TerminalPages.position(of: current, in: ids)
        let title = shown?.title ?? fallbackTitle
        VStack(spacing: 0) {
            lead()
            AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: 4) {
                HStack(spacing: 6) {
                    Circle().fill(TerminalSwitcher.colour(shown?.state ?? .idle))
                        .frame(width: 7, height: 7)
                        .accessibilityHidden(true)
                    Text(title)
                        .font(Theme.mono(13, weight: .semibold))
                        .foregroundStyle(Theme.phosphorBright)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .frame(minHeight: 44)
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
                if !dynamicTypeSize.isAccessibilitySize { Spacer(minLength: 0) }
                if TerminalPages.showsDots(count: entries.count) {
                    HStack(spacing: 0) {
                        ForEach(entries) { entry in
                            let on = entry.sessionId == current
                            DecryptButton(action: { if !on { pick(entry.sessionId) } }) {
                                Circle()
                                    .fill(on ? Theme.phosphorBright : Theme.faint)
                                    .frame(width: 7, height: 7)
                                    .frame(minWidth: 44, minHeight: 44)
                                    .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                            // The name's adjustable action covers the dots.
                            .accessibilityHidden(true)
                        }
                    }
                } else if TerminalPages.showsCount(count: entries.count) {
                    Text(TerminalPages.mark(position, count: entries.count))
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.dim)
                        .frame(minHeight: 44)
                        .accessibilityHidden(true)
                }
            }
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
