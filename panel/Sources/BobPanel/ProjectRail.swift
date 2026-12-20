import AppKit
import SwiftUI

/// The project rail down the window's left edge: one tile per project on the
/// board's list, an **ALL** tile on top and **+** at the foot (1 Dec 2026).
/// It is the window's project selection — the board shows what it selects,
/// and Fleet's project tab follows a single choice (`PanelView`).
///
/// The rail exists because the prompt's scope stopped being legible once
/// several projects ran in parallel: `{dark-army,model-trains,+2}` hid the
/// projects added on purpose, showed no state, and ⌘1…⌘9 followed a list
/// that re-sorted by activity. So, three rules:
///
/// - **Order is the board's own list order and never activity.** A tile's
///   place, and so its ⌘ number, changes only when the list does — the
///   person's muscle memory is the point.
/// - **State rides on the tile** as the shared state mark (`StateMarkView`):
///   `!` beside the count of sessions waiting on a person, `▸` while any
///   session works.
/// - **Two verbs, two gestures**: a click shows that project alone (a click
///   on the one already shown alone goes back to all); ⇧- or ⌘-click adds it
///   to, or takes it from, what is shown.
///
/// **+** opens the existing picker (`ProjectPickerView`): search, Hidden,
/// the folders not yet enrolled, Add a project.
enum ProjectRailRules {
    struct Tile: Equatable, Identifiable {
        var name: String
        var root: String
        var monogram: String
        var working = 0
        var needsYou = 0
        var selected = false
        /// 1…9 for the first nine tiles, nil after.
        var number: Int?
        var id: String { name }
    }

    /// One tile per named project on the list, first occurrence wins, in the
    /// list's own order. `waiting` and `working` are one entry per session,
    /// named by its project.
    static func tiles(onBoard: [BoardProject], waiting: [String],
                      working: [String], selected: Set<String>) -> [Tile] {
        func count(_ list: [String], _ name: String) -> Int {
            list.reduce(0) { $0 + ($1 == name ? 1 : 0) }
        }
        var seen = Set<String>()
        var out: [Tile] = []
        for project in onBoard where !project.name.isEmpty && !seen.contains(project.name) {
            seen.insert(project.name)
            out.append(Tile(name: project.name, root: project.root,
                            monogram: monogram(project.name),
                            working: count(working, project.name),
                            needsYou: count(waiting, project.name),
                            selected: selected.contains(project.name),
                            number: out.count < 9 ? out.count + 1 : nil))
        }
        return out
    }

    /// One bucket's sessions split between the project tiles and the
    /// **Mission Control** tile (7 Dec 2026). Mission Control lives in Dark
    /// Army's own checkout, so its row names that project; counted there,
    /// its question lit the project's red badge while the work waiting was
    /// Mission Control's. Matched by `CommRules.isMissionRow`, the rule the
    /// Fleet lists already use to keep it out of the project.
    ///
    /// The **Support Control** tab's session (2026-12-20) counts on its own
    /// tile above, never on Mission Control's.
    static func split(_ rows: [Agent], mission: MissionSection)
        -> (projects: [String], mission: Int, support: Int) {
        let tabIds = mission.tabs.map(\.sessionId)
        let supportIds = Set(mission.tabs.filter(\.support).map(\.sessionId)
            .filter { !$0.isEmpty })
        var projects: [String] = []
        var missionCount = 0
        var supportCount = 0
        for row in rows {
            if supportIds.contains(row.sessionId) {
                supportCount += 1
            } else if CommRules.isMissionRow(sessionId: row.sessionId, originBy: row.originBy,
                                      missionSessionId: mission.sessionId,
                                      tabSessionIds: tabIds) {
                missionCount += 1
            } else {
                projects.append(row.project)
            }
        }
        return (projects, missionCount, supportCount)
    }

    /// The live **Support Control** tab, if one is open.
    static func supportTab(in mission: MissionSection) -> MissionTab? {
        mission.tabs.first { $0.support && $0.alive }
    }

    /// Whether Support Control is the conversation on show: Mission
    /// Control's terminals fill the window and the chosen tab is a support
    /// one.
    static func supportShown(missionShown: Bool, selected: String,
                             mission: MissionSection) -> Bool {
        missionShown && isSupport(selected, mission: mission)
    }

    /// Whether the chosen tab is one of Support Control's.
    static func isSupport(_ selected: String, mission: MissionSection) -> Bool {
        let id = MissionTabRules.selection(selected, tabs: mission.tabs)
        return !id.isEmpty && mission.tabs.contains { $0.id == id && $0.support }
    }

    /// The tabs Comm's strip draws: Support Control's own while one of
    /// them is chosen, else main and Mission Control's extras — the two
    /// never share a strip, as they never share a tab budget.
    static func stripIds(selected: String, mission: MissionSection) -> [String] {
        if isSupport(selected, mission: mission) {
            return mission.tabs.filter(\.support).map(\.id)
        }
        return [""] + mission.tabs.filter { !$0.support }.map(\.id)
    }

    /// Support Control's own budget, the daemon's `MAX_SUPPORT_TABS`.
    static let maxSupportTabs = 2

    /// Two capitals: the first letters of the first two words (split on
    /// `-`, `_`, `.` and spaces), or the first two letters of a one-word
    /// name. `dark-army` → `DA`, `fit-app` → `FA`, `jar` → `JA`.
    static func monogram(_ name: String) -> String {
        let words = name.split(whereSeparator: { "-_. ".contains($0) })
            .map(String.init).filter { !$0.isEmpty }
        let letters: String
        if words.count >= 2 {
            letters = String(words[0].prefix(1)) + String(words[1].prefix(1))
        } else {
            letters = String((words.first ?? name).prefix(2))
        }
        return letters.uppercased()
    }

    /// Open the **+** tile's picker from elsewhere — the ⌘K palette's
    /// *More projects…*, the same list ⌘P opens.
    static let openPicker = Foundation.Notification.Name("bob.panelOpenProjectPicker")
    static func requestPicker() {
        NotificationCenter.default.post(name: openPicker, object: nil)
    }

    enum Press: Equatable { case solo, toggle }

    /// What a press on a tile does to the selection. `solo` on the project
    /// already shown alone clears the selection (back to all); `toggle` adds
    /// or removes it, and removing the last one is all again.
    static func selection(after press: Press, on name: String,
                          current: Set<String>) -> Set<String> {
        switch press {
        case .solo:
            return current == [name] ? [] : [name]
        case .toggle:
            var next = current
            if next.contains(name) { next.remove(name) } else { next.insert(name) }
            return next
        }
    }

    /// Whether the ALL tile is lit: nothing narrows the board, or every
    /// project on the list is selected.
    static func allLit(selected: Set<String>, names: [String]) -> Bool {
        projectFilterShowsAll(selected: selected, allNames: names)
    }

    /// The Fleet tab a rail selection turns to: the one project chosen, when
    /// Fleet has a tab for it; nil for several, for all, or for a project
    /// with nothing on Fleet.
    static func fleetTab(for selected: Set<String>, in tabs: [ProjectTab]) -> ProjectTab? {
        guard selected.count == 1, let name = selected.first else { return nil }
        let tab = ProjectTab.project(name)
        return tabs.contains(tab) ? tab : nil
    }

    /// What the other views turn to when the rail's selection changes
    /// (1 Dec 2026): the rail is the window's project, not the board's
    /// alone. A nil field leaves that view where it is.
    struct Follow: Equatable {
        /// The Terminals view's project tab.
        var terminalsProject: String?
        /// The Reports tab's project row; "" is ALL.
        var reportsProject: String?
        /// History's project; "" is All.
        var historyRoot: String?
    }

    /// One project chosen turns every view that has it to it; ALL turns the
    /// views that have an "all" back to it; several leave everything be —
    /// none of those views shows a set. A view never turns to a project it
    /// cannot show: Terminals needs a hosted session there.
    static func follow(selected: Set<String>, projects: [BoardProject],
                       terminalProjects: [String]) -> Follow {
        if selected.isEmpty {
            return Follow(reportsProject: "", historyRoot: "")
        }
        guard selected.count == 1, let name = selected.first else { return Follow() }
        let root = projects.first { $0.name == name }?.root ?? ""
        return Follow(
            terminalsProject: terminalProjects.contains(name) ? name : nil,
            reportsProject: name,
            historyRoot: root.isEmpty ? nil : root)
    }

    /// The terminals the Terminals view lists under a rail choice (1 Dec
    /// 2026): only the chosen projects' terminals, every one under ALL.
    /// Mission Control is never among them — it has its own tile at the
    /// rail's foot.
    static func terminalsInScope(_ entries: [TerminalTabs.Entry],
                                 selected: Set<String>) -> [TerminalTabs.Entry] {
        selected.isEmpty ? entries : entries.filter { selected.contains($0.project) }
    }

    /// The git switch's folders under a rail choice, the same way.
    static func gitRootsInScope(_ roots: [String: String],
                                selected: Set<String>) -> [String: String] {
        selected.isEmpty ? roots : roots.filter { selected.contains($0.key) }
    }

    /// What a press on the **Mission Control** tile does: opens the
    /// Terminals view on Mission Control's own terminals, and a press while
    /// they already show closes the view back to the board.
    static func missionPress(terminalsOpen: Bool, missionShown: Bool)
        -> (terminalsOpen: Bool, missionShown: Bool) {
        terminalsOpen && missionShown ? (false, false) : (true, true)
    }

    /// A tile's hover words (Q4): the project's whole name — the caption
    /// under the square is cut to the rail's width — and its key while it
    /// has one, `dark-army — ⌘1`.
    static func tooltip(_ tile: Tile) -> String {
        tile.number.map { "\(tile.name) — ⌘\($0)" } ?? tile.name
    }

    /// The rail's captions, never below the `micro` role (Q4).
    static let captionSize: CGFloat = Theme.Text.micro.size

    /// What VoiceOver says for a tile.
    static func spoken(_ tile: Tile) -> String {
        var parts = [tile.name]
        if tile.needsYou > 0 {
            parts.append("\(tile.needsYou) need\(tile.needsYou == 1 ? "s" : "") you")
        }
        if tile.working > 0 { parts.append("\(tile.working) working") }
        if tile.selected { parts.append("shown") }
        return parts.joined(separator: ", ")
    }
}

/// The rail itself. Fixed width, scrolls when the list outgrows the window.
struct ProjectRail: View {
    @ObservedObject var client: DaemonClient
    /// Not observed whole: the rail reads the project choice only, through
    /// `BoardPanelMirror`; its presses call `board` directly.
    let board: BoardState
    @ObservedObject private var boardMirror: BoardPanelMirror
    /// Mission Control's terminals fill the window: its tile is lit.
    var missionShown = false
    /// The **Mission Control** tile at the rail's foot was pressed.
    var onMission: () -> Void = {}
    /// The **Support Control** tile resolved: a tab id to show it, nil to
    /// close the view (a press while it already shows).
    var onSupport: (String?) -> Void = { _ in }

    init(client: DaemonClient, board: BoardState, missionShown: Bool = false,
         onMission: @escaping () -> Void = {},
         onSupport: @escaping (String?) -> Void = { _ in }) {
        self.client = client
        self.board = board
        _boardMirror = ObservedObject(wrappedValue: board.panelMirror)
        self.missionShown = missionShown
        self.onMission = onMission
        self.onSupport = onSupport
    }
    @ObservedObject private var tabChoice = MissionTabChoice.shared
    /// Support Control's open is in flight.
    @State private var supportOpening = false
    /// The daemon's refusal of a Support Control open, in its words.
    @State private var supportNote = ""
    @State private var pickerOpen = false
    /// The tile whose context menu asked to un-enrol, awaiting the confirm.
    @State private var unenrolAsked: ProjectRailRules.Tile?
    @State private var unenrolNote = ""

    static let width: CGFloat = 58

    private var tiles: [ProjectRailRules.Tile] {
        let snap = client.snapshot
        return ProjectRailRules.tiles(
            onBoard: snap.board.projects,
            waiting: ProjectRailRules.split(snap.agents.waiting, mission: snap.mission).projects,
            working: ProjectRailRules.split(snap.agents.running, mission: snap.mission).projects,
            selected: boardMirror.projectFilter)
    }

    /// Mission Control's own sessions waiting on a person and working.
    private var missionState: (needsYou: Int, working: Int) {
        let snap = client.snapshot
        return (ProjectRailRules.split(snap.agents.waiting, mission: snap.mission).mission,
                ProjectRailRules.split(snap.agents.running, mission: snap.mission).mission)
    }

    /// Support Control's session waiting on a person and working.
    private var supportState: (needsYou: Int, working: Int) {
        let snap = client.snapshot
        return (ProjectRailRules.split(snap.agents.waiting, mission: snap.mission).support,
                ProjectRailRules.split(snap.agents.running, mission: snap.mission).support)
    }

    private var supportLit: Bool {
        ProjectRailRules.supportShown(missionShown: missionShown,
                                      selected: tabChoice.selected,
                                      mission: client.snapshot.mission)
    }

    var body: some View {
        let tiles = tiles
        VStack(spacing: 0) {
            ScrollView(.vertical, showsIndicators: false) {
                VStack(spacing: 10) {
                    allTile(lit: ProjectRailRules.allLit(
                        selected: boardMirror.projectFilter,
                        names: client.snapshot.board.openProjectNames))
                    Rectangle().fill(Theme.rule).frame(width: 28, height: 1)
                    ForEach(tiles) { tile in
                        projectTile(tile)
                    }
                    addTile
                }
                .padding(.vertical, 10)
                .frame(maxWidth: .infinity)
            }
            // Pinned at the foot, apart from the projects: Mission Control is
            // nobody's project, so its terminals have a door of their own.
            Rectangle().fill(Theme.rule).frame(width: 28, height: 1)
            // Support Control sits right above: Mission Control on the
            // local model, one conversation (`plans/2026-12-20-support-control.md`).
            supportTile
                .padding(.top, 10)
            missionTile
                .padding(.vertical, 10)
        }
        .frame(maxHeight: .infinity, alignment: .top)
        // Glass on: an inset glass pane inside the rail's own width; off:
        // today's flat bar.
        .glassInsetPane(fallback: Theme.bar, inset: 3, width: Self.width)
        .background(numberShortcuts(tiles))
        .confirmationDialog("Un-enrol \(unenrolAsked?.name ?? "this project")?",
                            isPresented: unenrolDialogShown, titleVisibility: .visible,
                            presenting: unenrolAsked) { tile in
            Button("Un-enrol", role: .destructive) { unenrol(tile) }
            Button("Cancel", role: .cancel) {}
        } message: { _ in
            Text("Dark Army stops watching this project and it leaves the list. Its cards stay on the board; enrol it again from + or Settings.")
        }
        .alert("Could not open Support Control", isPresented: Binding(
            get: { !supportNote.isEmpty }, set: { if !$0 { supportNote = "" } })) {
            Button("OK", role: .cancel) {}
        } message: {
            Text(supportNote)
        }
        .alert("Could not un-enrol", isPresented: Binding(
            get: { !unenrolNote.isEmpty }, set: { if !$0 { unenrolNote = "" } })) {
            Button("OK", role: .cancel) {}
        } message: {
            Text(unenrolNote)
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Projects")
    }

    // MARK: tiles

    private func allTile(lit: Bool) -> some View {
        Button { board.clearProjectFilter() } label: {
            VStack(spacing: 3) {
                square(text: "ALL", lit: lit, size: 10)
                caption("all", lit: lit)
            }
            .contentShape(Rectangle())
        }
        .railPress()
        .help("All projects")
        .accessibilityLabel("All projects")
        .accessibilityAddTraits(lit ? .isSelected : [])
    }

    private func projectTile(_ tile: ProjectRailRules.Tile) -> some View {
        Button { press(tile.name) } label: {
            VStack(spacing: 3) {
                square(text: tile.monogram, lit: tile.selected, size: 12)
                    .overlay(alignment: .topTrailing) {
                        if tile.needsYou > 0 {
                            waitingBadge(Text("\(tile.needsYou)"))
                        }
                    }
                    .overlay(alignment: .bottomTrailing) {
                        if tile.working > 0 {
                            busyMark
                        }
                    }
                caption(tile.name, lit: tile.selected)
            }
            .contentShape(Rectangle())
        }
        .railPress()
        .help(ProjectRailRules.tooltip(tile))
        .accessibilityLabel(ProjectRailRules.spoken(tile))
        .accessibilityHint(hint(tile))
        .accessibilityAddTraits(tile.selected ? .isSelected : [])
        .contextMenu {
            Button("Show only \(tile.name)") { board.soloProjectFilter(tile.name) }
            Button(tile.selected ? "Take out of the view" : "Add to the view") {
                board.toggleProjectFilter(tile.name)
            }
            Divider()
            Button("Hide from this list") { hide(tile) }
            Button("Un-enrol \(tile.name)…", role: .destructive) { unenrolAsked = tile }
                .disabled(tile.root.isEmpty)
        }
    }

    /// Un-enrolling stops Dark Army watching the project, so the context
    /// menu's press asks once more — the same verb Settings arms twice.
    private var unenrolDialogShown: Binding<Bool> {
        Binding(get: { unenrolAsked != nil }, set: { if !$0 { unenrolAsked = nil } })
    }

    /// The shared `!` mark beside a plain count, on the rail's own colour so
    /// it reads as a notch in the tile, not a signal: the mark alone is red.
    /// One drawing for the project tiles and Mission Control's.
    private func waitingBadge(_ count: Text) -> some View {
        HStack(spacing: 1) {
            StateMarkView(mark: .waiting, size: 10)
            count
                .font(Theme.mono(9, weight: .semibold))
                .foregroundStyle(Theme.text)
        }
        .padding(.horizontal, 3)
        .frame(minHeight: 15)
        .background(Capsule().fill(Theme.bar))
        .offset(x: 6, y: -6)
    }

    /// The shared `▸` working mark on the same notch.
    private var busyMark: some View {
        StateMarkView(mark: .working, size: 10)
            .frame(minWidth: 12, minHeight: 12)
            .background(Circle().fill(Theme.bar))
            .offset(x: 4, y: 4)
    }

    /// Mission Control's door: an icon in a box, lit while its terminals
    /// show.
    private var missionTile: some View {
        let lit = missionShown && !supportLit
        let state = missionState
        return Button(action: pressMission) {
            VStack(spacing: 3) {
                RoundedRectangle(cornerRadius: 8)
                    .fill(lit ? Theme.phosphor.opacity(0.18) : Theme.card)
                    .overlay(RoundedRectangle(cornerRadius: 8)
                        .stroke(lit ? Theme.phosphor : Theme.rule, lineWidth: lit ? 1.5 : 1))
                    .frame(width: 34, height: 34)
                    .overlay(Image(systemName: "antenna.radiowaves.left.and.right")
                        .font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(lit ? Theme.phosphorBright : Theme.dim))
                    .overlay(alignment: .topTrailing) {
                        if state.needsYou > 0 {
                            waitingBadge(Text("\(state.needsYou)"))
                        }
                    }
                    .overlay(alignment: .bottomTrailing) {
                        if state.working > 0 {
                            busyMark
                        }
                    }
                Text("mission\ncontrol")
                    .font(Theme.mono(ProjectRailRules.captionSize))
                    .multilineTextAlignment(.center)
                    .foregroundStyle(lit ? Theme.phosphorBright : Theme.dim)
                    .lineLimit(2)
                    .frame(width: Self.width - 6)
            }
            .contentShape(Rectangle())
        }
        .railPress()
        .help("Mission Control")
        .accessibilityLabel(state.needsYou > 0
                            ? "Mission Control, \(state.needsYou) need\(state.needsYou == 1 ? "s" : "") you"
                            : "Mission Control")
        .accessibilityHint(lit ? "Closes Mission Control's terminals and shows the board"
                               : "Opens Mission Control's terminals")
        .accessibilityAddTraits(lit ? .isSelected : [])
    }

    /// Support Control's door: Mission Control on the local model, lit
    /// while its conversation shows.
    private var supportTile: some View {
        let lit = supportLit
        let state = supportState
        return Button(action: pressSupport) {
            VStack(spacing: 3) {
                RoundedRectangle(cornerRadius: 8)
                    .fill(lit ? Theme.phosphor.opacity(0.18) : Theme.card)
                    .overlay(RoundedRectangle(cornerRadius: 8)
                        .stroke(lit ? Theme.phosphor : Theme.rule, lineWidth: lit ? 1.5 : 1))
                    .frame(width: 34, height: 34)
                    // Dimmed while the open is in flight: nothing spins.
                    .overlay(Image(systemName: "lifepreserver")
                        .font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(lit ? Theme.phosphorBright : Theme.dim)
                        .opacity(supportOpening ? 0.4 : 1))
                    .overlay(alignment: .topTrailing) {
                        if state.needsYou > 0 {
                            waitingBadge(Text("\(state.needsYou)"))
                        }
                    }
                    .overlay(alignment: .bottomTrailing) {
                        if state.working > 0 {
                            busyMark
                        }
                    }
                Text("support\ncontrol")
                    .font(Theme.mono(ProjectRailRules.captionSize))
                    .multilineTextAlignment(.center)
                    .foregroundStyle(lit ? Theme.phosphorBright : Theme.dim)
                    .lineLimit(2)
                    .frame(width: Self.width - 6)
            }
            .contentShape(Rectangle())
        }
        .railPress()
        .disabled(supportOpening)
        .help("Support Control — Mission Control on the local model")
        .accessibilityLabel(state.needsYou > 0
                            ? "Support Control, \(state.needsYou) need\(state.needsYou == 1 ? "s" : "") you"
                            : "Support Control")
        .accessibilityHint(lit ? "Closes Support Control and shows the board"
                               : "Opens Mission Control on the local model")
        .accessibilityAddTraits(lit ? .isSelected : [])
    }

    /// Mission Control's tile while Support Control shows turns to the
    /// main conversation, view kept open; otherwise the usual press.
    private func pressMission() {
        if supportLit {
            tabChoice.selected = ""
            return
        }
        onMission()
    }

    /// Show Support Control's conversation, opening it first when none is
    /// alive; a press while it shows closes the view.
    private func pressSupport() {
        if supportLit {
            onSupport(nil)
            return
        }
        if let tab = ProjectRailRules.supportTab(in: client.snapshot.mission) {
            onSupport(tab.id)
            return
        }
        supportOpening = true
        Task { @MainActor in
            defer { supportOpening = false }
            let result = await client.supportOpen()
            guard result.ok else {
                supportNote = result.detail.isEmpty
                    ? "Dark Army refused to open Support Control." : result.detail
                return
            }
            let id = result.detail
            for _ in 0..<16 {
                await client.refresh()
                if client.snapshot.mission.tabs.contains(where: { $0.id == id }) { break }
                try? await Task.sleep(nanoseconds: 250_000_000)
            }
            onSupport(id)
        }
    }

    private var addTile: some View {
        Button { pickerOpen.toggle() } label: {
            RoundedRectangle(cornerRadius: 8)
                .stroke(Theme.rule, style: StrokeStyle(lineWidth: 1, dash: [3, 3]))
                .frame(width: 34, height: 34)
                .overlay(Text("+").font(Theme.mono(14)).foregroundStyle(Theme.dim))
                .contentShape(Rectangle())
        }
        .railPress()
        // ⌘P lives here since the top bar's path stopped being a picker
        // (5 Dec 2026): the rail is where the project is chosen.
        .keyboardShortcut("p", modifiers: .command)
        .help("More projects — ⌘P")
        .accessibilityLabel("More projects")
        .accessibilityHint("Find, bring back or add a project")
        .popover(isPresented: $pickerOpen, arrowEdge: .trailing) {
            ProjectPickerView(client: client, board: board, close: { pickerOpen = false })
        }
        .onChange(of: pickerOpen) { _, shown in ProjectPickerKeys.isOpen = shown }
        .onReceive(NotificationCenter.default.publisher(for: ProjectRailRules.openPicker)) { _ in
            pickerOpen = true
        }
    }

    private func square(text: String, lit: Bool, size: CGFloat) -> some View {
        RoundedRectangle(cornerRadius: 8)
            .fill(lit ? Theme.phosphor.opacity(0.18) : Theme.card)
            .overlay(RoundedRectangle(cornerRadius: 8)
                .stroke(lit ? Theme.phosphor : Theme.rule, lineWidth: lit ? 1.5 : 1))
            .frame(width: 34, height: 34)
            .overlay(Text(text)
                .font(Theme.mono(size, weight: .semibold))
                .foregroundStyle(lit ? Theme.phosphorBright : Theme.dim))
    }

    private func caption(_ text: String, lit: Bool) -> some View {
        Text(text)
            .font(Theme.mono(ProjectRailRules.captionSize))
            .foregroundStyle(lit ? Theme.phosphorBright : Theme.dim)
            .lineLimit(1)
            .truncationMode(.tail)
            .frame(width: Self.width - 6)
    }

    private func hint(_ tile: ProjectRailRules.Tile) -> String {
        let key = tile.number.map { " Command \($0) does the same." } ?? ""
        return "Shows this project alone; shift-click adds it to the view." + key
    }

    // MARK: verbs

    private func press(_ name: String) {
        let shown = tiles.first { $0.name == name }
        PanelAnalytics.track("project_selected", [
            "waiting": (shown?.needsYou ?? 0) > 0,
            "working": (shown?.working ?? 0) > 0,
        ])
        let flags = NSEvent.modifierFlags
        let kind: ProjectRailRules.Press =
            flags.contains(.shift) || flags.contains(.command) ? .toggle : .solo
        let next = ProjectRailRules.selection(after: kind, on: name, current: board.projectFilter)
        if next.isEmpty {
            board.clearProjectFilter()
        } else if next.count == 1, let only = next.first {
            board.soloProjectFilter(only)
        } else {
            board.toggleProjectFilter(name)
        }
    }

    private func hide(_ tile: ProjectRailRules.Tile) {
        guard !tile.root.isEmpty else { return }
        Task { @MainActor in
            let result = await client.boardSetProjectShown(root: tile.root, show: false)
            if result.ok, board.projectFilter.contains(tile.name) {
                board.toggleProjectFilter(tile.name)
            }
        }
    }

    private func unenrol(_ tile: ProjectRailRules.Tile) {
        guard !tile.root.isEmpty else { return }
        Task { @MainActor in
            let result = await client.unenrollProject(tile.root)
            if result.ok {
                if board.projectFilter.contains(tile.name) {
                    board.toggleProjectFilter(tile.name)
                }
                await client.refresh()
            } else {
                unenrolNote = result.detail.isEmpty ? "Dark Army refused the un-enrolment." : result.detail
            }
        }
    }

    /// ⌘1…⌘9, invisible: each shows the n-th tile alone. Moved here from the
    /// prompt's scope button so the number follows a place that only moves
    /// when the list does.
    private func numberShortcuts(_ tiles: [ProjectRailRules.Tile]) -> some View {
        ZStack {
            ForEach(tiles.filter { $0.number != nil }) { tile in
                Button("") { board.soloProjectFilter(tile.name) }
                    .keyboardShortcut(KeyEquivalent(Character("\(tile.number ?? 0)")),
                                      modifiers: .command)
                    .opacity(0)
                    .frame(width: 0, height: 0)
                    .accessibilityHidden(true)
            }
        }
        .allowsHitTesting(false)
    }
}

private extension View {
    /// Every press on the rail: plain, with the pointing hand.
    func railPress() -> some View {
        buttonStyle(.plain).clickable()
    }
}
