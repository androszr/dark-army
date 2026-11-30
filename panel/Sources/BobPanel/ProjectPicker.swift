import AppKit
import SwiftUI
import UniformTypeIdentifiers

/// The board's project picker, drawn **in the top bar's prompt**: on the
/// board the prompt reads `root@darkarmy:~/board/<scope>$`, and the scope is
/// a button that opens this list (⌘P opens it too). It replaced the chip row
/// under the bar (30 Nov 2026), which mixed three ideas in one row — enrolled,
/// on the list, ticked — and could not add a new folder.
///
/// One list, three groups: projects with something happening (sorted so the
/// one waiting on you is first), the quiet ones, and the enrolled projects a
/// person hid. Below them, folders Dark Army has seen sessions in but not
/// enrolled, and **Add a project…** (or a folder dropped on the list).
///
/// A row's name shows that project alone; its box adds it to, or takes it
/// from, what is shown. ⌘1 to ⌘9 show the first nine rows alone. Hiding
/// starts, closes and moves nothing — the project drops to Hidden, one click
/// from coming back.
enum ProjectPickerRules {
    struct Row: Equatable, Identifiable {
        var name: String
        var root: String
        var working = 0
        var needsYou = 0
        var cards = 0
        var ticked = false
        var id: String { root.isEmpty ? name : root }
        var active: Bool { working > 0 || needsYou > 0 }
    }

    struct Groups: Equatable {
        var active: [Row] = []
        var quiet: [Row] = []
        var hidden: [Row] = []
        /// The rows ⌘1…⌘9 reach, in that order: active, then quiet.
        var numbered: [Row] { Array((active + quiet).prefix(9)) }
        var isEmpty: Bool { active.isEmpty && quiet.isEmpty && hidden.isEmpty }
    }

    /// Case-insensitive substring match; an empty query keeps everything.
    static func matches(_ name: String, query: String) -> Bool {
        let q = query.trimmingCharacters(in: .whitespaces)
        return q.isEmpty || name.localizedCaseInsensitiveContains(q)
    }

    /// The picker's rows. `waiting` and `working` are one entry per session,
    /// named by its project; `cardProjects` one entry per card not in Done.
    /// Active rows sort by sessions waiting, then working, then the board's
    /// own order; quiet rows keep the board's order; hidden rows arrive
    /// sorted by name from the daemon and keep that.
    static func groups(onBoard: [BoardProject], hidden: [BoardProject],
                       waiting: [String], working: [String],
                       cardProjects: [String], selected: Set<String>,
                       query: String) -> Groups {
        func count(_ list: [String], _ name: String) -> Int {
            list.reduce(0) { $0 + ($1 == name ? 1 : 0) }
        }
        var seen = Set<String>()
        var listed: [(Int, Row)] = []
        for (index, project) in onBoard.enumerated()
        where !project.name.isEmpty && !seen.contains(project.name) {
            seen.insert(project.name)
            guard matches(project.name, query: query) else { continue }
            listed.append((index, Row(
                name: project.name, root: project.root,
                working: count(working, project.name),
                needsYou: count(waiting, project.name),
                cards: count(cardProjects, project.name),
                ticked: selected.contains(project.name))))
        }
        let active = listed.filter { $0.1.active }.sorted { a, b in
            if a.1.needsYou != b.1.needsYou { return a.1.needsYou > b.1.needsYou }
            if a.1.working != b.1.working { return a.1.working > b.1.working }
            return a.0 < b.0
        }.map(\.1)
        let quiet = listed.filter { !$0.1.active }.map(\.1)
        let hiddenRows = hidden.filter { project in
            let name = displayName(project)
            return !seen.contains(name) && matches(name, query: query)
        }.map { Row(name: displayName($0), root: $0.root,
                    cards: count(cardProjects, displayName($0))) }
        return Groups(active: active, quiet: quiet, hidden: hiddenRows)
    }

    static func displayName(_ project: BoardProject) -> String {
        if !project.name.isEmpty { return project.name }
        return (project.root as NSString).lastPathComponent
    }

    /// What the prompt says after `~/board/`: `all` when nothing narrows the
    /// board, the one name when one is shown, shell braces for a few, and
    /// the first two plus a count beyond that — the prompt stays short.
    static func scope(selected: Set<String>, allNames: [String]) -> String {
        if projectFilterShowsAll(selected: selected, allNames: allNames) { return "all" }
        let names = (allNames.filter { selected.contains($0) }
                     + selected.subtracting(allNames).sorted())
            .map(projectFilterDisplayName)
        switch names.count {
        case 0: return "all"
        case 1: return names[0]
        case 2: return "{\(names[0]),\(names[1])}"
        default: return "{\(names[0]),\(names[1]),+\(names.count - 2)}"
        }
    }

    /// A row's state words, or nil for a quiet row with nothing on the board.
    static func stateWords(_ row: Row) -> String? {
        var parts: [String] = []
        if row.needsYou > 0 { parts.append("\(row.needsYou) need\(row.needsYou == 1 ? "s" : "") you") }
        if row.working > 0 { parts.append("\(row.working) working") }
        if parts.isEmpty, row.cards > 0 { parts.append("\(row.cards) card\(row.cards == 1 ? "" : "s")") }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }

    /// The name a freshly enrolled folder appears under on the board — the
    /// daemon's own rule (`_board_projects`): the folder's last component.
    static func boardName(forRoot root: String) -> String {
        let trimmed = root.hasSuffix("/") ? String(root.dropLast()) : root
        let last = (trimmed as NSString).lastPathComponent
        return last.isEmpty ? root : last
    }
}

/// The picker's window, so the key monitor can hand it every key: typing a
/// name in the search box must never fire a board verb, and Escape must close
/// the list rather than hide the panel. The same two-test shape as the other
/// window guards in `KeyMonitor.swift`.
enum ProjectPickerKeys {
    static weak var window: NSWindow?
    static var isOpen = false

    static func owns(_ candidate: NSWindow?) -> Bool {
        guard let candidate, let window else { return false }
        return candidate === window
    }
}

/// Records the window it lands in as the picker's.
private struct PickerWindowReader: NSViewRepresentable {
    final class Probe: NSView {
        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            if let window { ProjectPickerKeys.window = window }
        }
    }
    func makeNSView(context: Context) -> Probe { Probe() }
    func updateNSView(_ nsView: Probe, context: Context) {}
}

/// The prompt's scope: `<scope> ▾`, a button that opens the picker. ⌘P opens
/// it from anywhere in the panel, and ⌘1…⌘9 show one project alone without
/// opening anything.
struct ProjectScopeButton: View {
    @ObservedObject var client: DaemonClient
    @ObservedObject var board: BoardState
    var size: CGFloat = 12
    @State private var open = false

    private var names: [String] { client.snapshot.board.openProjectNames }

    private var groups: ProjectPickerRules.Groups {
        ProjectPickerView.groups(client: client, board: board, query: "")
    }

    var body: some View {
        Button { open.toggle() } label: {
            HStack(spacing: 3) {
                Text(ProjectPickerRules.scope(selected: board.projectFilter, allNames: names))
                    .foregroundStyle(Theme.phosphorBright)
                    .underline(true, pattern: .dot, color: Theme.phosphor.opacity(0.6))
                Text("▾")
                    .font(Theme.mono(size - 3))
                    .foregroundStyle(Theme.dim)
            }
            .font(Theme.mono(size))
            .lineLimit(1)
            .contentShape(Rectangle())
        }
        .pickerPress()
        .keyboardShortcut("p", modifiers: .command)
        .reportsKeyboardFocus()
        .accessibilityLabel("Projects shown: \(ProjectPickerRules.scope(selected: board.projectFilter, allNames: names))")
        .accessibilityHint("Opens the project list")
        .popover(isPresented: $open, arrowEdge: .bottom) {
            ProjectPickerView(client: client, board: board, close: { open = false })
        }
        .onChange(of: open) { _, shown in ProjectPickerKeys.isOpen = shown }
        .background(numberShortcuts)
    }

    /// ⌘1…⌘9, invisible: each shows the n-th row alone.
    private var numberShortcuts: some View {
        let rows = groups.numbered
        return ZStack {
            ForEach(Array(rows.enumerated()), id: \.element.id) { index, row in
                Button("") { board.soloProjectFilter(row.name) }
                    .keyboardShortcut(KeyEquivalent(Character("\(index + 1)")),
                                      modifiers: .command)
                    .opacity(0)
                    .frame(width: 0, height: 0)
                    .accessibilityHidden(true)
            }
        }
        .allowsHitTesting(false)
    }
}

/// The list itself.
struct ProjectPickerView: View {
    @ObservedObject var client: DaemonClient
    @ObservedObject var board: BoardState
    let close: () -> Void
    @State private var query = ""
    @State private var refusal = ""
    @State private var dropTargeted = false
    @FocusState private var searchFocused: Bool

    static func groups(client: DaemonClient, board: BoardState,
                       query: String) -> ProjectPickerRules.Groups {
        let snap = client.snapshot
        return ProjectPickerRules.groups(
            onBoard: snap.board.projects,
            hidden: snap.board.addableProjects,
            waiting: snap.agents.waiting.map(\.project),
            working: snap.agents.running.map(\.project),
            cardProjects: snap.board.cards.filter { $0.column != "done" }.map(\.project),
            selected: board.projectFilter,
            query: query)
    }

    private var groups: ProjectPickerRules.Groups {
        Self.groups(client: client, board: board, query: query)
    }

    private var suggestions: [EnrolledProject] {
        client.snapshot.enrollment.pending.filter {
            ProjectPickerRules.matches($0.label.isEmpty ? $0.root : $0.label, query: query)
        }
    }

    private var showsAll: Bool {
        projectFilterShowsAll(selected: board.projectFilter,
                              allNames: client.snapshot.board.openProjectNames)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            searchField
            Divider().overlay(Theme.rule)
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    allRow
                    let g = groups
                    if !g.active.isEmpty { section("Something happening", g.active, numbered: g.numbered) }
                    if !g.quiet.isEmpty { section("Quiet", g.quiet, numbered: g.numbered) }
                    if !g.hidden.isEmpty { hiddenSection(g.hidden) }
                    if !suggestions.isEmpty { suggestionSection }
                    if g.isEmpty && suggestions.isEmpty && !query.isEmpty {
                        Text("No project matches “\(query)”.")
                            .font(Theme.mono(11))
                            .foregroundStyle(Theme.dim)
                            .padding(.horizontal, 12)
                            .padding(.vertical, 8)
                    }
                }
                .padding(.vertical, 4)
            }
            .frame(maxHeight: 380)
            Divider().overlay(Theme.rule)
            addRow
            if !refusal.isEmpty {
                Text(refusal)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.alarm)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 12)
                    .padding(.bottom, 8)
            }
        }
        .frame(width: 340)
        .background(Theme.bar)
        .overlay(
            RoundedRectangle(cornerRadius: 4)
                .stroke(Theme.phosphor, style: StrokeStyle(lineWidth: 1, dash: [4, 3]))
                .opacity(dropTargeted ? 1 : 0)
                .padding(2)
        )
        .background(PickerWindowReader())
        .onDrop(of: [UTType.fileURL], isTargeted: $dropTargeted, perform: dropFolders)
        .onAppear { searchFocused = true }
    }

    // MARK: rows

    private var searchField: some View {
        HStack(spacing: 6) {
            Text("›").foregroundStyle(Theme.phosphor)
            TextField("type to filter…", text: $query)
                .textFieldStyle(.plain)
                .focused($searchFocused)
                .onSubmit(pickFirstMatch)
            Text("⌘P").font(Theme.mono(9)).foregroundStyle(Theme.dim)
        }
        .font(Theme.mono(12))
        .padding(.horizontal, 12)
        .padding(.vertical, 9)
    }

    private var allRow: some View {
        Button {
            board.clearProjectFilter()
            close()
        } label: {
            HStack(spacing: 8) {
                checkBox(showsAll)
                Text("All projects").foregroundStyle(Theme.phosphorBright)
                Spacer(minLength: 4)
            }
            .rowChrome(lit: showsAll)
        }
        .pickerPress()
        .accessibilityLabel("All projects")
        .accessibilityValue(showsAll ? "shown" : "")
    }

    private func section(_ title: String, _ rows: [ProjectPickerRules.Row],
                         numbered: [ProjectPickerRules.Row]) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            groupLabel(title)
            ForEach(rows) { row in
                projectRow(row, number: numbered.firstIndex(of: row).map { $0 + 1 })
            }
        }
    }

    private func projectRow(_ row: ProjectPickerRules.Row, number: Int?) -> some View {
        HStack(spacing: 8) {
            Button { board.toggleProjectFilter(row.name) } label: {
                checkBox(row.ticked).contentShape(Rectangle())
            }
            .pickerPress()
            .accessibilityLabel(row.ticked ? "Take \(row.name) out of the view" : "Add \(row.name) to the view")
            Button {
                board.soloProjectFilter(row.name)
                close()
            } label: {
                HStack(spacing: 8) {
                    Circle()
                        .fill(row.needsYou > 0 ? Theme.amber : row.working > 0 ? Theme.phosphor : Theme.hair)
                        .frame(width: 7, height: 7)
                    Text(row.name)
                        .foregroundStyle(Theme.phosphorBright)
                        .lineLimit(1)
                        .truncationMode(.middle)
                    Spacer(minLength: 4)
                    if let words = ProjectPickerRules.stateWords(row) {
                        Text(words)
                            .font(Theme.mono(10))
                            .foregroundStyle(row.needsYou > 0 ? Theme.amber
                                             : row.working > 0 ? Theme.phosphor : Theme.dim)
                            .lineLimit(1)
                    }
                    if let number {
                        Text("⌘\(number)")
                            .font(Theme.mono(9))
                            .foregroundStyle(Theme.dim)
                            .frame(width: 22, alignment: .trailing)
                    }
                }
                .contentShape(Rectangle())
            }
            .pickerPress()
            .accessibilityLabel("Show only \(row.name)")
            .accessibilityValue(ProjectPickerRules.stateWords(row) ?? "")
        }
        .rowChrome(lit: row.ticked)
        .contextMenu {
            Button("Show only \(row.name)") { board.soloProjectFilter(row.name); close() }
            Button(row.ticked ? "Take out of the view" : "Add to the view") {
                board.toggleProjectFilter(row.name)
            }
            Divider()
            Button("Hide from this list") { setShown(row, show: false) }
        }
    }

    private func hiddenSection(_ rows: [ProjectPickerRules.Row]) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            groupLabel("Hidden")
            ForEach(rows) { row in
                Button { setShown(row, show: true, solo: true) } label: {
                    HStack(spacing: 8) {
                        Text("+").foregroundStyle(Theme.phosphor).frame(width: 13)
                        Text(row.name).foregroundStyle(Theme.dim).lineLimit(1)
                        Spacer(minLength: 4)
                        Text("show").font(Theme.mono(10)).foregroundStyle(Theme.dim)
                    }
                    .rowChrome(lit: false)
                }
                .pickerPress()
                .accessibilityLabel("Bring \(row.name) back and show it")
            }
        }
    }

    private var suggestionSection: some View {
        VStack(alignment: .leading, spacing: 0) {
            groupLabel("Sessions seen here, not enrolled")
            ForEach(suggestions) { folder in
                Button { enrol(folder.root) } label: {
                    HStack(spacing: 8) {
                        Text("+").foregroundStyle(Theme.phosphor).frame(width: 13)
                        Text(folder.label.isEmpty
                             ? ProjectPickerRules.boardName(forRoot: folder.root) : folder.label)
                            .foregroundStyle(Theme.phosphorBright)
                            .lineLimit(1)
                        Spacer(minLength: 4)
                        Text("enrol").font(Theme.mono(10)).foregroundStyle(Theme.phosphor)
                    }
                    .rowChrome(lit: false)
                }
                .pickerPress()
                .accessibilityLabel("Enrol \(folder.root)")
            }
        }
    }

    private var addRow: some View {
        Button(action: chooseFolder) {
            HStack(spacing: 8) {
                Text("+").foregroundStyle(Theme.phosphor).frame(width: 13)
                Text("Add a project…").foregroundStyle(Theme.phosphor)
                Spacer(minLength: 4)
                Text("or drop a folder here").font(Theme.mono(9)).foregroundStyle(Theme.dim)
            }
            .rowChrome(lit: false)
            .padding(.vertical, 3)
        }
        .pickerPress()
        .reportsKeyboardFocus()
        .accessibilityLabel("Add a project folder")
    }

    private func groupLabel(_ title: String) -> some View {
        Text(title.uppercased())
            .font(Theme.mono(9))
            .tracking(0.8)
            .foregroundStyle(Theme.dim)
            .padding(.horizontal, 12)
            .padding(.top, 8)
            .padding(.bottom, 2)
            .accessibilityAddTraits(.isHeader)
    }

    private func checkBox(_ on: Bool) -> some View {
        RoundedRectangle(cornerRadius: 2)
            .stroke(on ? Theme.phosphor : Theme.hair)
            .background(RoundedRectangle(cornerRadius: 2).fill(on ? Theme.phosphor : Color.clear))
            .overlay(Text(on ? "✓" : "").font(Theme.mono(9, weight: .semibold)).foregroundStyle(Theme.bg))
            .frame(width: 13, height: 13)
    }

    // MARK: verbs

    /// Return in the search box: show the first row that matches alone, or
    /// bring back the first hidden one.
    private func pickFirstMatch() {
        let g = groups
        if let row = (g.active + g.quiet).first {
            board.soloProjectFilter(row.name)
            close()
        } else if let row = g.hidden.first {
            setShown(row, show: true, solo: true)
        }
    }

    private func setShown(_ row: ProjectPickerRules.Row, show: Bool, solo: Bool = false) {
        guard !row.root.isEmpty else { return }
        refusal = ""
        Task { @MainActor in
            let result = await client.boardSetProjectShown(root: row.root, show: show)
            if !result.ok {
                refusal = result.detail.isEmpty ? "Dark Army did not change \(row.name)." : result.detail
                return
            }
            if show, solo {
                board.soloProjectFilter(row.name)
                close()
            } else if !show, board.projectFilter.contains(row.name) {
                board.toggleProjectFilter(row.name)
            }
        }
    }

    /// Enrol a folder, put it on the list and show it alone.
    private func enrol(_ root: String) {
        refusal = ""
        Task { @MainActor in
            let result = await client.enrollProject(root)
            guard result.ok else {
                refusal = result.detail.isEmpty ? "Dark Army could not enrol \(root)." : result.detail
                return
            }
            let shown = await client.boardSetProjectShown(root: root, show: true)
            guard shown.ok else {
                refusal = shown.detail.isEmpty ? "Enrolled, but not put on the list." : shown.detail
                return
            }
            board.soloProjectFilter(ProjectPickerRules.boardName(forRoot: root))
            close()
        }
    }

    private func chooseFolder() {
        close()
        // The chooser is modal; open it after the popover has gone so the two
        // never fight over the key window.
        DispatchQueue.main.async {
            guard let url = SettingsActions.folderPicker() else { return }
            enrol(url.path)
        }
    }

    private func dropFolders(_ providers: [NSItemProvider]) -> Bool {
        guard let provider = providers.first(where: {
            $0.hasItemConformingToTypeIdentifier(UTType.fileURL.identifier)
        }) else { return false }
        _ = provider.loadObject(ofClass: URL.self) { url, _ in
            guard let url else { return }
            var isDir: ObjCBool = false
            guard FileManager.default.fileExists(atPath: url.path, isDirectory: &isDir),
                  isDir.boolValue else {
                Task { @MainActor in refusal = "Drop a folder, not a file." }
                return
            }
            Task { @MainActor in enrol(url.path) }
        }
        return true
    }
}

private extension View {
    /// Every press in the picker: plain, with the pointing hand.
    func pickerPress() -> some View {
        buttonStyle(.plain).clickable()
    }

    func rowChrome(lit: Bool) -> some View {
        self
            .font(Theme.mono(12))
            .padding(.horizontal, 12)
            .padding(.vertical, 4)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(lit ? Theme.phosphor.opacity(0.08) : Color.clear)
    }
}
