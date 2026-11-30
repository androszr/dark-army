import SwiftUI

/// Every terminal Dark Army hosts, from the Menu: project chips on top, one
/// row per session under them saying whether it needs you, is working or is
/// idle. A tap opens that agent straight on its live terminal, and the
/// terminal's own switcher strip (`TerminalSwitcherStrip`) jumps to the next
/// one without coming back here. The rules are `TerminalTabs`, byte-equal
/// with the Mac's Terminals view.
struct TerminalsView: View {
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @ObservedObject var client: PhoneClient
    @State private var project: String?

    private var entries: [TerminalTabs.Entry] {
        TerminalSwitcher.entries(client.snapshot)
    }

    private var shownProject: String? {
        TerminalTabs.project(selected: project, in: entries)
    }

    var body: some View {
        List {
            if entries.isEmpty {
                Text("No terminals Dark Army hosts are open. Start a card and it appears here.")
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.dim)
                    .listRowBackground(Theme.bg)
            } else {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 6) {
                        ForEach(TerminalTabs.projects(entries)) { item in
                            projectChip(item)
                        }
                    }
                    .padding(.horizontal, 14)
                }
                .listRowInsets(EdgeInsets())
                .listRowSeparator(.hidden)
                .listRowBackground(Theme.bg)
                ForEach(entries.filter { $0.project == shownProject }) { entry in
                    DecryptButton(action: { TerminalSwitcher.open(entry.sessionId, client: client, sheets: sheets) }) {
                        TerminalEntryRow(entry: entry)
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(TerminalTabs.spoken(entry, selected: false))
                    .accessibilityHint("Opens its terminal")
                    .listRowBackground(Theme.bg)
                }
            }
        }
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
        .background(Theme.bg)
        .overlay(ScanlineOverlay())
    }

    private func projectChip(_ item: TerminalTabs.Project) -> some View {
        let on = item.name == shownProject
        return DecryptButton(action: { project = item.name }) {
            HStack(spacing: 5) {
                if item.waiting > 0 {
                    Circle().fill(Color.red).frame(width: 7, height: 7)
                        .accessibilityHidden(true)
                }
                Text(TerminalTabs.label(item.name))
                    .font(Theme.mono(12, weight: on ? .semibold : .regular))
                Text("\(item.count)")
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
            }
            .padding(.horizontal, 10)
            .frame(minHeight: 44)
            .foregroundStyle(on ? Theme.phosphorBright : Theme.dim)
            .overlay(Rectangle().stroke(on ? Theme.phosphor : Theme.hair, lineWidth: 1)
                        .padding(.vertical, 6))
        }
        .buttonStyle(.plain)
        .accessibilityLabel("\(TerminalTabs.label(item.name)), \(item.count) terminals"
                            + (item.waiting > 0 ? ", \(item.waiting) need you" : ""))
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
                                   bucket: bucket, startedAt: $0.startedAt)
            }
        }
        return TerminalTabs.entries(rows, mission: snapshot.mission.sessionId)
    }

    /// Open the agent on its live terminal. `replacing` swaps the top rung
    /// (a jump from one terminal to the next) rather than stacking another.
    @MainActor
    static func open(_ sessionId: String, client: PhoneClient,
                     sheets: PhoneSheetRouter, replacing: Bool = false) {
        guard let (agent, bucket) = client.snapshot.agents.row(session: sessionId) else { return }
        let entry = PhoneSheet.agent(agent, Category(rawValue: bucket) ?? .running)
        sheets.terminalRequest = sessionId
        if replacing { sheets.replaceTop(entry) } else { sheets.show(entry) }
    }

    static func colour(_ state: TerminalTabs.State) -> Color {
        switch state {
        case .waiting: return .red
        case .working: return Theme.phosphor
        case .idle: return Theme.faint
        }
    }
}

/// Inside the full-screen terminal: every other hosted terminal, one tap
/// away. The current one is marked; a tap on another asks for it.
struct TerminalSwitcherStrip: View {
    let entries: [TerminalTabs.Entry]
    let current: String
    let pick: (String) -> Void

    var body: some View {
        if entries.count > 1 {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 6) {
                    ForEach(entries) { entry in
                        let on = entry.sessionId == current
                        DecryptButton(action: { if !on { pick(entry.sessionId) } }) {
                            HStack(spacing: 5) {
                                Circle().fill(TerminalSwitcher.colour(entry.state))
                                    .frame(width: 7, height: 7)
                                    .accessibilityHidden(true)
                                Text(entry.title)
                                    .font(Theme.mono(11, weight: on ? .semibold : .regular))
                                    .lineLimit(1)
                                    .frame(maxWidth: 160, alignment: .leading)
                            }
                            .padding(.horizontal, 8)
                            .frame(minHeight: 36)
                            .foregroundStyle(on ? Theme.phosphorBright : Theme.dim)
                            .overlay(Rectangle().stroke(on ? Theme.phosphor : Theme.hair, lineWidth: 1))
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel(TerminalTabs.spoken(entry, selected: on))
                    }
                }
                .padding(.horizontal, 14)
            }
            .accessibilityLabel("Other terminals")
        }
    }
}
