import SwiftUI

/// Which sessions the Agents page lists, and in which group
/// (`docs/panel-window-contract.md`, *The Agents page*). Pure over the rows
/// `FleetFold` already folded, so Lead Agents' own sessions are out of it by
/// the one rule that keeps them off every list of project work.
enum AgentsPageRules {
    struct Group: Identifiable {
        let section: PanelSection
        let rows: [SectionRow]
        var id: PanelSection { section }
    }

    /// The rows in the sidebar's projects; none chosen is all of them.
    static func inScope(_ rows: [SectionRow], projects: Set<String>) -> [SectionRow] {
        projects.isEmpty ? rows : rows.filter { projects.contains($0.agent.project) }
    }

    /// Autopilot, Active, Recently finished, Abandoned; an empty one is left
    /// out. Live rows stand in start order, so nothing moves while you read;
    /// the records stand newest first.
    static func groups(live: [SectionRow], finished: [SectionRow], abandoned: [SectionRow],
                       projects: Set<String>) -> [Group] {
        let live = FleetFold.byStart(inScope(live, projects: projects))
        func newest(_ rows: [SectionRow]) -> [SectionRow] {
            inScope(rows, projects: projects).sorted { a, b in
                let (ka, kb) = (ended(a.agent), ended(b.agent))
                return ka != kb ? ka > kb : a.agent.sessionId < b.agent.sessionId
            }
        }
        return [
            Group(section: .pilot, rows: live.filter { $0.agent.goalPilot }),
            Group(section: .active, rows: live.filter { !$0.agent.goalPilot }),
            Group(section: .category(.finished), rows: newest(finished)),
            Group(section: .category(.abandoned), rows: newest(abandoned)),
        ].filter { !$0.rows.isEmpty }
    }

    private static func ended(_ agent: Agent) -> Double {
        agent.finishedAt > 0 ? agent.finishedAt : agent.startedAt ?? 0
    }

    /// A row names its project only where the list mixes several.
    static func namesProjects(_ groups: [Group]) -> Bool {
        Set(groups.flatMap { $0.rows.map(\.agent.project) }).count > 1
    }

    /// What VoiceOver says for a finished row's button.
    static func openLabel(_ nickname: String) -> String {
        "Open \(nickname) in a terminal"
    }
}

/// Every session of the projects shown, by group. The rows are the panel's
/// one process row, handed in by `PanelView`, which owns the presses.
struct AgentsPage<Row: View>: View {
    let groups: [AgentsPageRules.Group]
    let collapsed: (PanelSection) -> Bool
    let toggle: (AgentsPageRules.Group) -> Void
    @ObservedObject var actions: RowActions
    let client: DaemonClient
    /// Opens the New terminal sheet; nil where Dark Army may not start one.
    var onNewTerminal: (() -> Void)?
    /// The agent just closed: the list comes back with its row in view.
    var returnTo: String?
    let onScroller: (ScrollViewProxy) -> Void
    @ViewBuilder let row: (SectionRow) -> Row

    /// Kept beside every row of a group that has one Open in terminal, so
    /// the columns stay straight.
    private let reopenWidth: CGFloat = 138

    var body: some View {
        if groups.isEmpty {
            LookEmptyPage(symbol: WindowPlace.sessions.symbol, title: "No agents here",
                          detail: "Sessions of the projects you chose are listed here while they work and for half an hour after they end.",
                          verb: onNewTerminal.map {
                              LookVerb(id: "new_terminal", title: "New terminal",
                                       symbol: "plus", role: .quiet, action: $0)
                          })
        } else {
            ScrollViewReader { scroll in
                ScrollView {
                    VStack(alignment: .leading, spacing: 0) {
                        ForEach(groups) { group($0) }
                    }
                    .padding(.vertical, 8)
                }
                .onAppear {
                    onScroller(scroll)
                    if let returnTo { scroll.scrollTo(returnTo, anchor: .center) }
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Theme.bg)
        }
    }

    @ViewBuilder
    private func group(_ group: AgentsPageRules.Group) -> some View {
        let folded = collapsed(group.section)
        let reopens = group.rows.contains { $0.agent.canReopen }
        SectionHeader(title: group.section.title, count: group.rows.count,
                      collapsed: folded, toggle: { toggle(group) })
        if !folded {
            ProcessTableHeader()
                .padding(.trailing, reopens ? reopenWidth : 0)
            ForEach(group.rows) { item in
                HStack(spacing: 0) {
                    row(item)
                    if reopens { reopen(item.agent) }
                }
                let refusal = actions.refusal(for: item.agent)
                if !refusal.isEmpty {
                    LookRefused(words: refusal)
                        .padding(.horizontal, ProcessRow.tileMargin + ProcessRow.tilePadding)
                        .padding(.bottom, 4)
                }
            }
        }
    }

    @ViewBuilder
    private func reopen(_ agent: Agent) -> some View {
        Group {
            if agent.canReopen {
                let opening = actions.reopening == agent.id
                LookVerbButton(
                    verb: LookVerb(id: "reopen", title: opening ? "Opening\u{2026}" : "Open in terminal",
                                   role: .outlined,
                                   spoken: AgentsPageRules.openLabel(agent.nickname),
                                   action: { actions.reopen(agent, client: client) }),
                    size: .small)
                    .disabled(actions.reopening != nil)
            } else {
                Color.clear.frame(height: 1)
            }
        }
        .frame(width: reopenWidth)
    }
}
