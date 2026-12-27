import SwiftUI

/// Every terminal Dark Army hosts: one row of tabs, and right under it the
/// chosen session's terminal (`TerminalPane`, handed in by `PanelView`).
/// The toolbar's Git button shows that tab's project's file changes instead
/// (`ProjectGitPane`), under the same tabs. The sidebar's project choice
/// scopes `entries`, so nothing here chooses a project.
///
/// **Lead Agents is not a tab here** (1 Dec 2026): the agent places are drawn
/// on this frame, whole, by `mission`. This is the only place they are drawn,
/// so the pty keeps one width owner.
///
/// Who is listed and which tab is chosen are `TerminalTabs`' rules, shared
/// byte-equal with the phone. This view draws them and writes the choice back.
struct TerminalsPane<Content: View, Mission: View>: View {
    let entries: [TerminalTabs.Entry]
    @Binding var session: String?
    @Binding var showGit: Bool
    /// One of the agent places fills the pane.
    let missionShown: Bool
    /// The sidebar's chosen projects; empty is all.
    var scope: Set<String> = []
    /// What the tab row holds between presses, and how each tab is drawn;
    /// the presses themselves are `PanelView`'s.
    @ObservedObject var tabDesk: TerminalTabDesk
    let tabItem: (TerminalTabs.Entry) -> TerminalTabItem
    var daemonRefusal: TerminalTabRefusal?
    var onNewTerminal: (() -> Void)?
    var onTabAction: (String, TerminalTabMenu.Action) -> Void = { _, _ in }
    var onTabRename: (String, String) -> Void = { _, _ in }
    var onTabConfirm: (TerminalTabQuestion) -> Void = { _ in }
    var onTabRetry: (String) -> Void = { _ in }
    var onTabRenaming: (Bool) -> Void = { _ in }
    var onTabKeyboard: (Bool) -> Void = { _ in }
    /// A terminal asked for from here whose row has not come yet.
    @Binding var arrival: AdhocArrival?
    /// Every open project's folder in scope, by name.
    let gitRoots: [String: String]
    let client: DaemonClient
    /// Terminals in scope that stand in windows of their own.
    var windowed = 0
    var onShowProject: () -> Void = {}
    @ViewBuilder var mission: () -> Mission
    @ViewBuilder var content: (String) -> Content

    private var shownSession: String? {
        TerminalsScope.session(selected: session, in: entries)
    }

    private var page: TerminalsPage {
        TerminalsPage.of(shown: entries.first { $0.sessionId == shownSession }?.project,
                         session: shownSession, git: showGit, scope: scope, roots: gitRoots,
                         heard: client.snapshot.generatedAt != 0, windowed: windowed)
    }

    var body: some View {
        VStack(spacing: 0) {
            if missionShown {
                mission()
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                if !entries.isEmpty { tabRow }
                shown
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Look.canvas)
        .onChange(of: entries.map(\.sessionId), initial: true) { old, new in
            followLost(old, new)
            land()
            if !missionShown, !showGit { pin() }
        }
        .onChange(of: session) { _, now in
            if now == nil, !missionShown, !showGit { pin() }
        }
    }

    @ViewBuilder
    private var shown: some View {
        switch page {
        case .terminal(let sid):
            content(sid).id(sid)
        case .git(let name, let root):
            ProjectGitPane(client: client, root: root, project: name).id(root)
        case .connecting:
            LookLoading("Reading the terminals")
        case .empty(let title, let detail):
            LookEmptyPage(symbol: "terminal", title: title, detail: detail,
                          verb: onNewTerminal.map {
                              LookVerb(id: "new_terminal", title: "New terminal",
                                       role: .main, key: WindowCommands.glyph(.newTerminal),
                                       action: $0)
                          })
                .stalePicture(client.link)
        case .folder(let name):
            LookEmptyPage(symbol: "questionmark.folder",
                          title: "Dark Army doesn't know where \(name) lives on this Mac",
                          detail: "Its terminals can't open until the project has a folder here.",
                          verb: LookVerb(id: "show_project", title: "Show the project",
                                         role: .outlined, action: onShowProject))
                .stalePicture(client.link)
        case .choose:
            LookEmptyPage(symbol: "arrow.triangle.branch", title: "No project chosen",
                          detail: "Choose one project in the sidebar to see its files.")
        }
    }

    /// The waiting tabs first (`TerminalsScope.ordered`); the row holds the
    /// drawn order while the pointer or a question is on it.
    private var tabRow: some View {
        TerminalTabRow(
            items: TerminalsScope.ordered(entries).map(tabItem),
            selected: shownSession,
            desk: tabDesk,
            daemonRefusal: daemonRefusal,
            newTab: onNewTerminal.map {
                .button(label: "New terminal", busy: false, press: $0)
            },
            onSelect: { sid in
                guard entries.contains(where: { $0.sessionId == sid }) else { return }
                arrival = nil
                showGit = false
                session = sid
            },
            onAction: onTabAction,
            onRename: onTabRename,
            onConfirm: onTabConfirm,
            onRetry: onTabRetry,
            onRenaming: onTabRenaming,
            onKeyboard: onTabKeyboard)
    }

    /// A terminal started from here is shown when its row comes.
    private func land() {
        guard let asked = arrival, let sid = asked.arrived(in: entries) else { return }
        arrival = nil
        showGit = false
        session = sid
    }

    /// The shown terminal is written down as soon as it is drawn, so an agent
    /// that starts waiting later does not take the page.
    private func pin() {
        if session == nil, let shown = shownSession { session = shown }
    }

    /// The shown tab left: after a close the tab to its right is shown, else
    /// its left; a session that ended by itself falls to the usual rule.
    private func followLost(_ old: [String], _ new: [String]) {
        guard let shown = session, old.contains(shown), !new.contains(shown) else { return }
        if tabDesk.closedHere[shown] != nil {
            session = TerminalTabOrder.neighbor(of: shown, old: tabDesk.drawn, new: new)
        } else {
            session = TerminalsScope.session(selected: nil, in: entries)
        }
    }

    static func colour(_ state: TerminalTabs.State) -> Color {
        StateMarkView.colour(state.mark)
    }
}

/// What the Terminals view shows under its tabs: one of six, each with its own
/// words, so "not heard yet" never reads as "there are none".
enum TerminalsPage: Equatable {
    case terminal(String)
    case git(project: String, root: String)
    case connecting
    case empty(title: String, detail: String)
    /// A project whose folder is not known on this Mac.
    case folder(String)
    case choose

    static let start =
        "Start a card, or open a terminal in a project. It shows up here as a tab."

    static func of(shown project: String?, session: String?, git: Bool, scope: Set<String>,
                   roots: [String: String], heard: Bool, windowed: Int) -> TerminalsPage {
        let one = scope.count == 1 ? scope.first : nil
        if git {
            guard let name = [project, one].compactMap({ $0 }).first(where: { !$0.isEmpty })
            else { return heard ? .choose : .connecting }
            guard let root = roots[name] else { return heard ? .folder(name) : .connecting }
            return .git(project: name, root: root)
        }
        if let session { return .terminal(session) }
        guard heard else { return .connecting }
        if windowed > 0 {
            return .empty(title: "Every open terminal is in its own window",
                          detail: "Close a window to bring its tab back here.")
        }
        if let one, roots[one] == nil { return .folder(one) }
        return .empty(title: scope.isEmpty ? "No terminals open"
                          : "No terminals open in " + scope.sorted().joined(separator: ", "),
                      detail: start)
    }

    /// The toolbar's line: "6 open · 2 wait for you" after what is chosen.
    static func detail(_ entries: [TerminalTabs.Entry], windowed: Int, place: String,
                       heard: Bool) -> String {
        guard heard else { return place }
        // The counts say it is live; an old picture still says since when.
        let place = place.hasSuffix(" \u{00B7} live") ? String(place.dropLast(7)) : place
        let waiting = entries.filter { $0.state == .waiting }.count
        let open = "\(entries.count) open"
        return [place, open, windowed > 0 ? "\(windowed) in a window of its own" : "",
                waiting == 0 ? "" : waiting == 1 ? "1 waits for you" : "\(waiting) wait for you"]
            .filter { !$0.isEmpty }.joined(separator: " \u{00B7} ")
    }
}

/// Which terminal the pane shows with the project tabs gone: the chosen one
/// while it is still in scope, else the first waiting on a person, else the
/// first. `PanelView.shownDetail` reads the same rule, so the keys and the
/// pane never disagree.
enum TerminalsScope {
    /// The tabs in the order the Mac draws them: the ones waiting on a person
    /// first (a failed turn and a question included), then the rest, each in
    /// `TerminalTabs.entries`' order. The phone's order is its own.
    static func ordered(_ entries: [TerminalTabs.Entry]) -> [TerminalTabs.Entry] {
        entries.filter { $0.state == .waiting } + entries.filter { $0.state != .waiting }
    }

    static func session(selected: String?, in entries: [TerminalTabs.Entry]) -> String? {
        if let selected, entries.contains(where: { $0.sessionId == selected }) {
            return selected
        }
        return (entries.first { $0.state == .waiting } ?? entries.first)?.sessionId
    }
}
