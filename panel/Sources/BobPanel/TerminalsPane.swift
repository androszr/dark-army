import SwiftUI

/// Every terminal Dark Army hosts, in the board's place: project tabs on top,
/// one tab per session under them, and the chosen session's own pane —
/// `AgentDetailPane` opened on its Terminal tab, handed in by `PanelView` —
/// filling the rest. The rail stays beside it, so Inbox and Agents remain one
/// click away (`RailLayout.LeftPane.terminals`).
///
/// **Mission Control is not a project tab** (1 Dec 2026): its door is the
/// tile at the foot of the project rail (`ProjectRail`). Opened from there,
/// this pane draws Mission Control's own terminal and tabs
/// (`MissionTerminalColumn`, handed in by `PanelView` as `mission`) under a
/// strip naming it, with no project tabs. This is the only place it is
/// drawn, so the pty keeps one width owner. The project tabs list only the
/// projects the rail has chosen (`ProjectRailRules.terminalsInScope`).
///
/// **No project tabs over the terminals** (19 Dec 2026): the rail's
/// project choice scopes `entries`, and every terminal in scope is one
/// session tab. Project tabs show only with git on, which needs one folder.
///
/// The rules — who is listed, the order, which project and tab are chosen —
/// are `TerminalTabs`, shared byte-equal with the phone. This view only draws
/// them and writes the two choices back.
struct TerminalsPane<Content: View, Mission: View>: View {
    let entries: [TerminalTabs.Entry]
    @Binding var project: String?
    @Binding var session: String?
    /// The **git** switch: the chosen project's own git state and diffs
    /// (`ProjectGitPane`) in the session strip's place.
    @Binding var showGit: Bool
    /// Mission Control's terminals fill the pane (the rail's tile).
    @Binding var missionShown: Bool
    /// The rail's chosen projects; empty is all. Only words for the empty
    /// state — `entries` and `gitRoots` arrive already scoped.
    var scope: Set<String> = []
    /// Every open project's folder, by name — the git switch lists them
    /// all, terminals or not.
    let gitRoots: [String: String]
    let client: DaemonClient
    var onClose: () -> Void
    /// Comm: Mission Control's composer beside its terminal.
    @ViewBuilder var mission: () -> Mission
    @ViewBuilder var content: (String) -> Content

    /// The project tabs: projects with a hosted terminal; with git showing,
    /// every open project too (counted 0 where none runs).
    private var projectTabs: [TerminalTabs.Project] {
        let hosted = TerminalTabs.projects(entries)
        guard showGit else { return hosted }
        let names = Set(hosted.map(\.name)).union(gitRoots.keys)
        return names.sorted(by: TerminalTabs.projectOrder).map { name in
            hosted.first { $0.name == name }
                ?? TerminalTabs.Project(name: name, count: 0, waiting: 0)
        }
    }

    private var shownProject: String? {
        if showGit {
            let tabs = projectTabs
            if let project, tabs.contains(where: { $0.name == project }) { return project }
            return TerminalTabs.project(selected: project, in: entries) ?? tabs.first?.name
        }
        return TerminalTabs.project(selected: project, in: entries)
    }

    /// With git off there are no project tabs: the rail's choice is the
    /// project filter, and every terminal in scope is one session tab.
    private var shownSession: String? {
        TerminalsScope.session(selected: session, in: entries)
    }

    var body: some View {
        VStack(spacing: 0) {
            projectStrip
            Rectangle().fill(Theme.hair).frame(height: 1)
            if missionShown {
                mission()
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else if showGit {
                if let name = shownProject, let root = gitRoots[name] {
                    ProjectGitPane(client: client, root: root)
                        .id(root)
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    Text("This project's folder is not known to Dark Army here.")
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.dim)
                        .padding(16)
                        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                }
            } else if entries.isEmpty {
                // The one empty state (Q9).
                Blankslate(mark: .symbol("terminal"),
                           heading: scope.isEmpty
                               ? "No terminals Dark Army hosts are open"
                               : "No terminals Dark Army hosts are open in "
                                 + scope.sorted().joined(separator: ", "),
                           line: BlankslateCopy.terminalsLine)
            } else {
                sessionStrip
                Rectangle().fill(Theme.hair).frame(height: 1)
                if let sid = shownSession {
                    content(sid)
                        .id(sid)
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Theme.bg)
    }

    // MARK: the strips

    private var projectStrip: some View {
        HStack(spacing: 6) {
            Text(missionShown ? "MISSION CONTROL" : "TERMINALS")
                .font(Theme.mono(11, weight: .semibold))
                .foregroundStyle(Theme.phosphor)
                .accessibilityAddTraits(.isHeader)
                .padding(.trailing, 6)
            // Project tabs only for git, which shows one project's folder:
            // the terminals follow the rail's project choice and draw no
            // second chooser of their own (19 Dec 2026).
            if !missionShown && showGit {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 4) {
                        ForEach(projectTabs) { item in
                            projectTab(item)
                        }
                    }
                }
            }
            Spacer(minLength: 8)
            // Terminals or the project's files and git: a two-way switch
            // with the side that is on lit, never a button naming the other.
            // Mission Control has no project, so no git.
            if !missionShown { modeSwitch }
            // Leaves the pane for the board. It reads as the way back, never
            // "close": the tab row under Mission Control has its own per-tab
            // ×, and two "close" buttons stacked read as the same verb.
            Button("\u{2039} board", action: onClose)
                .buttonStyle(AlarmOutline(color: Theme.dim, size: 10))
                .clickable()
                .accessibilityLabel("Close the terminals and show the board")
        }
        .padding(.horizontal, 12)
        .frame(height: 34)
    }

    /// The **terminals | git** switch: both sides always drawn, the one on
    /// filled and bright, so what the pane shows is never a guess.
    private var modeSwitch: some View {
        HStack(spacing: 0) {
            modeSegment("terminals", on: !showGit,
                        voiceOver: "Terminals") { showGit = false }
            Rectangle().fill(Theme.rule).frame(width: 1, height: 16)
                .accessibilityHidden(true)
            modeSegment("git", on: showGit,
                        voiceOver: "The project's files and git") { showGit = true }
        }
        .overlay(
            RoundedRectangle(cornerRadius: 6, style: .continuous)
                .strokeBorder(Theme.phosphor.opacity(0.5), lineWidth: 1))
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Show terminals or git")
    }

    private func modeSegment(_ word: String, on: Bool, voiceOver: String,
                             pick: @escaping () -> Void) -> some View {
        Button {
            missionShown = false
            pick()
        } label: {
            Text(word)
                .font(Theme.mono(10, weight: on ? .semibold : .regular))
                .padding(.horizontal, 10)
                .padding(.vertical, 5)
                .background(on ? Theme.phosphor.opacity(0.22) : .clear)
                .foregroundStyle(on ? Theme.phosphorBright : Theme.dim)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .reportsKeyboardFocus()
        .accessibilityLabel(voiceOver)
        .accessibilityValue(on ? "shown" : "hidden")
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    private func projectTab(_ item: TerminalTabs.Project) -> some View {
        let on = item.name == shownProject && !missionShown
        return Button {
            missionShown = false
            project = item.name
            session = nil
        } label: {
            HStack(spacing: 5) {
                if item.waiting > 0 {
                    StateMarkView(mark: .waiting, size: 10)
                }
                Text(TerminalTabs.label(item.name))
                    .font(Theme.mono(11, weight: on ? .semibold : .regular))
                Text("\(item.count)")
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
            }
            .padding(.horizontal, 9)
            .padding(.vertical, 5)
            .background(
                RoundedRectangle(cornerRadius: 6, style: .continuous)
                    .fill(on ? Color.primary.opacity(0.10) : .clear))
            .foregroundStyle(on ? Theme.phosphorBright : Theme.dim)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityLabel("\(TerminalTabs.label(item.name)), \(item.count) terminals"
                            + (item.waiting > 0 ? ", \(item.waiting) need you" : ""))
    }

    private var sessionStrip: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 4) {
                ForEach(entries) { entry in
                    sessionTab(entry)
                }
            }
            .padding(.horizontal, 12)
        }
        .frame(height: 40)
    }

    private func sessionTab(_ entry: TerminalTabs.Entry) -> some View {
        let on = entry.sessionId == shownSession
        return Button {
            missionShown = false
            project = entry.project
            session = entry.sessionId
        } label: {
            HStack(spacing: 6) {
                Text(entry.state.glyph)
                    .font(Theme.mono(11, weight: .bold))
                    .foregroundStyle(Self.colour(entry.state))
                    .frame(width: 10)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 1) {
                    Text(entry.title)
                        .font(Theme.mono(11, weight: on ? .semibold : .regular))
                        .foregroundStyle(on ? Theme.phosphorBright : Theme.phosphor)
                        .lineLimit(1)
                        .truncationMode(.tail)
                    Text(entry.nickname.isEmpty || entry.nickname == entry.title
                         ? entry.state.word
                         : "\(entry.nickname) · \(entry.state.word)")
                        .font(Theme.mono(9))
                        .foregroundStyle(Self.colour(entry.state))
                        .lineLimit(1)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            // Every tab is one width, whatever its title; the full words
            // are on the hover tip below.
            .frame(width: Self.sessionTabWidth, alignment: .leading)
            .padding(.horizontal, 9)
            .padding(.vertical, 4)
            .background(
                RoundedRectangle(cornerRadius: 6, style: .continuous)
                    .fill(on ? Color.primary.opacity(0.10) : .clear))
            .overlay(
                RoundedRectangle(cornerRadius: 6, style: .continuous)
                    .strokeBorder(on ? Self.colour(entry.state).opacity(0.6) : Theme.hair,
                                  lineWidth: 1))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .help(Self.sessionTabTip(entry))
        .accessibilityLabel(TerminalTabs.spoken(entry, selected: on))
    }

    /// The fixed width of a session tab (the content, before padding).
    static var sessionTabWidth: CGFloat { 170 }

    /// The hover tip: the whole title, then who and what state, untruncated.
    static func sessionTabTip(_ entry: TerminalTabs.Entry) -> String {
        let who = entry.nickname.isEmpty || entry.nickname == entry.title
            ? entry.state.word
            : "\(entry.nickname) · \(entry.state.word)"
        return "\(entry.title)\n\(who)"
    }

    static func colour(_ state: TerminalTabs.State) -> Color {
        StateMarkView.colour(state.mark)
    }
}

/// Which terminal the pane shows with the project tabs gone: the chosen one
/// while it is still in scope, else the first waiting on a person, else the
/// first. `PanelView.shownDetail` reads the same rule, so the keys and the
/// pane never disagree.
enum TerminalsScope {
    static func session(selected: String?, in entries: [TerminalTabs.Entry]) -> String? {
        if let selected, entries.contains(where: { $0.sessionId == selected }) {
            return selected
        }
        return (entries.first { $0.state == .waiting } ?? entries.first)?.sessionId
    }
}
