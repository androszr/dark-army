import SwiftUI

/// Every terminal Dark Army hosts, from the Menu: project chips on top, one
/// row per session under them saying whether it needs you, is working or is
/// idle. A tap opens that agent on its Terminal tab; inside the full-screen
/// terminal the header band (`TerminalPagesHeader`) swipes between terminals
/// without coming back here. The rules are `TerminalTabs`, byte-equal with
/// the Mac's Terminals view.
struct TerminalsView: View {
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @EnvironmentObject private var choice: PhoneProjectChoice
    @ObservedObject var client: PhoneClient

    private var board: Board { client.snapshot.board }

    private var entries: [TerminalTabs.Entry] {
        TerminalSwitcher.entries(client.snapshot)
    }

    /// The one shared choice, resolved against the board's open projects.
    private var active: String { choice.active(board: board) }

    /// Terminals per project, for the chips. Its list is of terminals, so it
    /// offers no + (the board's list is not this screen's).
    private var counts: [String: Int] {
        TerminalTabs.projects(entries).reduce(into: [:]) { $0[$1.name] = $1.count }
    }

    /// The `>` line's words (`ListSearch`), over the rows already held.
    @State private var query = ""
    /// The + Terminal sheet (`NewTerminalSheet`).
    @State private var startingTerminal = false

    /// Whether + Terminal is drawn: absent, never inert (`PhoneAdhocTerminal`).
    private var offersTerminal: Bool {
        PhoneAdhocTerminal.shouldOffer(
            parityWritable: board.parityVerbsWritable,
            dispatchEnabled: board.dispatchEnabled,
            enrollmentAvailable: client.snapshot.enrollment.available,
            enrolled: client.snapshot.enrollment.enrolled,
            tools: board.tools)
    }

    private var shown: [TerminalTabs.Entry] {
        let inProject = entries.filter {
            BoardProjects.matches(project: $0.project, active: active)
        }
        return ListSearch.filter(inProject, query: query) { entry in
            [entry.title, entry.nickname, entry.project, entry.state.word]
        }
    }

    /// The agent behind a terminal, for its verbs and its card.
    private func agentRow(_ entry: TerminalTabs.Entry) -> (Agent, Category)? {
        guard let (agent, bucket) = client.snapshot.agents.row(session: entry.sessionId)
        else { return nil }
        return (agent, Category(rawValue: bucket) ?? .running)
    }

    var body: some View {
        List {
            if client.refreshing {
                AgentChatterView(.line, wait: .refreshing, seed: "refresh",
                                 spoken: "Checking with the Mac")
                    .id("refresh")
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            }
            if offersTerminal {
                HStack {
                    DecryptButton("+ Terminal") { startingTerminal = true }
                        .buttonStyle(AlarmOutline(size: 12))
                        .accessibilityHint("Starts an assistant in one of your projects with no card behind it")
                    Spacer(minLength: 0)
                }
                .listRowInsets(EdgeInsets(top: 4, leading: 14, bottom: 4, trailing: 14))
                .listRowSeparator(.hidden)
                .listRowBackground(Theme.bg)
            }
            if entries.isEmpty {
                Text("No terminals Dark Army hosts are open. Start a card and it appears here.")
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.dim)
                    .listRowBackground(Theme.bg)
            } else {
                PhoneProjectStrip(names: choice.names(board: board), active: active,
                                  total: entries.count, counts: counts,
                                  live: client.snapshot.projectChipFacts,
                                  noun: (one: "terminal", many: "terminals"),
                                  press: { choice.handle($0, on: .menu) })
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
                ListSearchLine(query: $query, label: "Search the terminals",
                               hint: "Narrows the terminals to those whose card, name, project or state contain the words")
                    .listRowInsets(EdgeInsets(top: 8, leading: 0, bottom: 4, trailing: 0))
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
                if shown.isEmpty {
                    CommentLine(text: ListSearch.isSearching(query)
                                ? ListSearch.noMatchLine(query: query)
                                : "No terminals in \(TerminalTabs.label(active)).")
                        .listRowInsets(EdgeInsets())
                        .listRowSeparator(.hidden)
                        .listRowBackground(Theme.bg)
                }
                // Under ALL, one heading per project; one project, none.
                ForEach(TerminalTabs.projects(shown)) { group in
                    if active.isEmpty {
                        PhoneSectionHeader(title: TerminalTabs.label(group.name))
                            .listRowInsets(EdgeInsets())
                            .listRowSeparator(.hidden)
                            .listRowBackground(Theme.bg)
                    }
                    ForEach(shown.filter { $0.project == group.name }) { entry in
                        DecryptButton(action: { TerminalSwitcher.open(entry.sessionId, client: client, sheets: sheets) }) {
                            TerminalEntryRow(entry: entry)
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel(TerminalTabs.spoken(entry, selected: false))
                        .accessibilityHint("Opens its terminal")
                        .modifier(TerminalRowMenu(client: client, entry: entry,
                                                  agent: agentRow(entry),
                                                  onOpen: { TerminalSwitcher.open(entry.sessionId, client: client, sheets: sheets) }))
                        .listRowBackground(Theme.bg)
                    }
                }
            }
        }
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
        .refreshable { PhoneAnalytics.shared.pulled(); await client.refreshNow() }
        .tint(Theme.phosphor)
        .background(Theme.bg)
        .overlay(ScanlineOverlay())
        // A pushed screen, not a sheet: the phone keeps exactly one sheet
        // (`BobPhoneApp`), and Back is the way out of this one.
        .navigationDestination(isPresented: $startingTerminal) {
            NewTerminalSheet(client: client, sheets: sheets, activeProject: active)
        }
        // The second press on the chosen chip: pushed from this page, which
        // already sits above the Menu.
        .navigationDestination(item: choice.binding(for: .menu)) { name in
            ProjectScreen(client: client, name: name)
        }
    }
}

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

/// The phone half of the Terminals view: building the entries from the
/// snapshot and opening one.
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
        let entry = PhoneSheet.agent(agent, Category(rawValue: bucket) ?? .running)
        sheets.terminalRequest = sessionId
        if replacing { sheets.replaceTop(entry) } else { sheets.show(entry) }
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

/// Long press on a terminal's row: Open, Open card where the session works
/// one, then the agent's own verbs — the same `AgentRowActions` menu Fleet
/// draws, without its swipe.
private struct TerminalRowMenu: ViewModifier {
    @ObservedObject var client: PhoneClient
    let entry: TerminalTabs.Entry
    let agent: (Agent, Category)?
    /// Long-press Open lands on the terminal, as a tap on the row does.
    let onOpen: () -> Void

    @ViewBuilder
    func body(content: Content) -> some View {
        if let (agent, category) = agent {
            content.modifier(AgentRowActions(
                client: client, agent: agent, category: category,
                card: client.snapshot.board.card(forSession: entry.sessionId),
                swipe: false, onOpen: onOpen))
        } else {
            content
        }
    }
}
