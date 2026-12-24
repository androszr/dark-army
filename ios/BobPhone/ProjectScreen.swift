import SwiftUI

/// One project's home: its numbers, who works there, and one row each for its
/// changes, plans and reports, notes, results and separate work folders.
/// Pushed on whichever tab was in front when the chosen chip was pressed
/// again (`PhoneProjectChoice.open`); the back button returns there. Not a
/// sheet kind: `PhoneSheetKind` stays at six.
///
/// Everything is the Mac's own word, read where the other tabs read it: the
/// agents are Fleet's rows (`FleetView.rows`), the numbers are the board's
/// cards, a terminal with no agent in the list is the Terminals screen's
/// entry. The five small reads run one after another when the page appears
/// and on a pull — never by the poll, the background refresh or the widget —
/// and one that fails never hides the others.
///
/// The menu holds *New idea here* and **Hide from the list**, held with Undo;
/// the Mac's refusal is drawn at the top.
struct ProjectScreen: View {
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @EnvironmentObject private var choice: PhoneProjectChoice
    @ObservedObject var client: PhoneClient
    @ObservedObject private var presses = LookPresses.shared
    let name: String

    @Environment(\.dismiss) private var dismiss
    @State private var facts: [ProjectRow: ProjectFact]
    @State private var worktrees: [WorktreeRow] = []
    @State private var pushed: ProjectRow?
    /// The paused projects whose Resume press is in flight, and the Mac's
    /// refusal in its own words under the line it was about.
    @State private var resumingRoots: Set<String> = []
    @State private var tripRefusals: [String: String] = [:]
    @State private var wasListed = false
    /// A picture or a test hands the rows in and nothing is read.
    private let handed: Bool
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    init(client: PhoneClient, name: String, facts: [ProjectRow: ProjectFact]? = nil) {
        self.client = client
        self.name = name
        self.handed = facts != nil
        _facts = State(initialValue: facts ?? [:])
    }

    private var snapshot: Snapshot { client.snapshot }
    private var board: Board { snapshot.board }

    /// The board's listing of this project: its folder, for the reads and
    /// the hide.
    private var listed: BoardProject? {
        board.projects.first { $0.name == name }
    }

    private var root: String { listed?.root ?? "" }

    /// The enrolled project in the same folder; its notes are its own.
    private var enrolled: Bool {
        snapshot.enrollment.enrolled.contains { $0.root == root }
    }

    private var markers: ProjectMarkers {
        ProjectMarkers(
            git: board.projectGitSupported && !root.isEmpty,
            plans: board.plansSupported,
            reports: board.scoutReportsSupported,
            notes: board.knowledgeSupported && enrolled,
            outcomes: board.outcomesSupported && !root.isEmpty,
            workFolders: folders.count)
    }

    private var folders: [WorktreeRow] { worktrees.filter { $0.project == name } }

    /// An agent that waits first, then the working, then the sleeping ones.
    private var sessions: [FleetView.Row] {
        let mine = FleetView.rows(snapshot: snapshot).filter { $0.agent.project == name }
        return [Category.waiting, .running, .sleeping].flatMap { kind in
            mine.filter { $0.category == kind }
        }
    }

    /// Terminals without an agent in the list keep a row of their own.
    private var spareTerminals: [TerminalTabs.Entry] {
        let shown = Set(sessions.map(\.agent.sessionId))
        return TerminalSwitcher.entries(snapshot)
            .filter { $0.project == name && !shown.contains($0.sessionId) }
    }

    private var working: Int { sessions.filter { $0.category == .running }.count }

    private var hideId: String { "project:hide:\(root)" }
    private var surface: String { "project:\(name)" }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                refusal
                tripGroup
                numbers
                people
                about
            }
            .padding(Look.Size.edge)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(Look.canvas)
        .lookBars(top: {
            LookTopBar(lead: .back { dismiss() }, title: name,
                       detail: ProjectRules.agentsWorking(working), menu: menu)
        }, bottom: { undoBar })
        // The bar is this page's own; the title names the page on its stack.
        .navigationTitle("project")
        .toolbar(.hidden, for: .navigationBar)
        .decryptSurface("ProjectScreen")
        .navigationDestination(item: $pushed) { row in destination(row) }
        .refreshable {
            PhoneAnalytics.shared.pulled()
            await client.refreshNow()
            await load()
        }
        .task(id: root) { await load() }
        .onAppear {
            wasListed = listed != nil
            PhoneAnalytics.shared.pushOverlay("project")
        }
        .onDisappear { PhoneAnalytics.shared.popOverlay("project") }
        // The project left the board's list: this screen has nothing left
        // to gather, so the way back is taken for the person.
        .onChange(of: listed == nil) { _, gone in
            if gone && wasListed { dismiss() }
        }
        .onChange(of: client.queueNote(for: surface), initial: true) { _, note in
            guard let note else { return }
            choice.refused(root: root, surface: surface, detail: note.text)
            client.readQueueNote(for: surface)
        }
    }

    private var menu: [LookVerb] {
        var verbs = [LookVerb(id: "idea", title: "New idea here", symbol: "plus",
                              role: .plain) {
            choice.name = name
            PhoneRouter.shared.openComposer()
        }]
        if board.projectShowWritable, listed != nil, choice.settlingProjects[root] == nil {
            verbs.append(LookVerb(id: "hide", title: "Hide from the list",
                                  symbol: "eye.slash", role: .plain) { hide() })
        }
        return verbs
    }

    private func hide() {
        let client = client, choice = choice, root = root, surface = surface
        choice.clearRefusal()
        Task {
            let held = await HeldPress.hold(id: hideId, words: "Hiding \(name)",
                                            client: client) {
                choice.sendHeldHide(root: root, client: client, surface: surface)
            }
            if !held {
                choice.refused(root: root, surface: surface,
                               detail: ReceiptLedger.faceNeededLine)
            }
        }
    }

    @ViewBuilder
    private var undoBar: some View {
        if let press = HeldPress.current(hideId) {
            let id = hideId
            LookActionBar(state: .holding(words: press.words, since: press.since) {
                HeldPress.undo(id, action: "hide_project")
            })
        }
    }

    @ViewBuilder
    private var refusal: some View {
        let words = choice.refusal(on: surface)
        if !words.isEmpty {
            Text(words)
                .lookFont(.body)
                .foregroundStyle(Look.warning)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityLabel("Dark Army says: \(words)")
        }
    }

    // MARK: a pause

    /// The project's paused-starts line — the Mac's own, verbatim — and, where
    /// the Mac honours it (`merge_trip_resume_writable`), a **Resume** button.
    /// Absent where nothing is paused; the button is absent, never inert,
    /// against an older Mac. The press goes through `post` (it reads the
    /// refusal), never banked.
    @ViewBuilder
    private var tripGroup: some View {
        ForEach(board.mergeTrips.filter { $0.project == name }) { trip in
            LookCard {
                VStack(alignment: .leading, spacing: 8) {
                    LookTag(words: "Automatic starts paused", symbol: "pause.fill",
                            tone: .warning)
                        .accessibilityAddTraits(.isHeader)
                    Text(trip.line)
                        .lookFont(.body)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                    if board.mergeTripResumeWritable {
                        let busy = resumingRoots.contains(trip.root)
                        DecryptButton(busy ? "Resuming…" : "Resume") { resume(trip) }
                            .buttonStyle(.look(.main))
                            .disabled(busy)
                            .accessibilityLabel("Resume automatic starts in \(name)")
                    }
                    if let words = tripRefusals[trip.root], !words.isEmpty {
                        Text(words)
                            .lookFont(.body)
                            .foregroundStyle(Look.warning)
                            .fixedSize(horizontal: false, vertical: true)
                            .accessibilityLabel("Dark Army says: \(words)")
                    }
                }
            }
            .accessibilityElement(children: .contain)
        }
    }

    private func resume(_ trip: MergeTrip) {
        guard !resumingRoots.contains(trip.root) else { return }
        resumingRoots.insert(trip.root)
        tripRefusals[trip.root] = ""
        Task { @MainActor in
            let result = await client.post(
                action: PhoneActions.boardMergeTripResume,
                fields: ["root": trip.root])
            if !result.ok { tripRefusals[trip.root] = result.detail }
            // `post` reads the board again after a write, so the line goes
            // on the next refresh without a poll of this screen's own.
            resumingRoots.remove(trip.root)
        }
    }

    // MARK: numbers

    /// The three numbers, counted as the Board's stages are.
    private var numbers: some View {
        let count = { (column: String) in
            board.projectScreenCards(in: column).filter { $0.project == name }.count
        }
        let items = [(title: "Active", column: "in_progress"),
                     (title: "Planned", column: "backlog"),
                     (title: "Done", column: "done")]
        let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
        // One under another at the largest text: a word never breaks in two.
        return AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: 8) {
            ForEach(items, id: \.column) { item in
                let number = count(item.column)
                DecryptButton { openBoard(item.column) } label: {
                    VStack(spacing: 2) {
                        Text("\(number)")
                            .lookFont(.headline)
                            .foregroundStyle(Look.text)
                        Text(item.title)
                            .lookFont(.fine)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .frame(maxWidth: .infinity, minHeight: Look.Size.row)
                    .background(shape.fill(Look.card))
                    .lookContrastEdge(shape)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityElement(children: .combine)
                .accessibilityLabel("\(item.title): \(number)")
                .accessibilityHint("Opens the Board on this project")
            }
        }
    }

    /// The Board with this project chosen and that stage open.
    private func openBoard(_ column: String) {
        choice.name = name
        dismiss()
        BoardStage.open(column)
    }

    // MARK: who works here

    @ViewBuilder
    private var people: some View {
        heading("Working here")
        if sessions.isEmpty && spareTerminals.isEmpty {
            Text("Nobody is working here right now.")
                .lookFont(.body)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
        } else {
            LookCard {
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(sessions) { row in person(row) }
                    ForEach(spareTerminals) { entry in
                        DecryptButton(action: {
                            TerminalSwitcher.open(entry.sessionId, client: client,
                                                  sheets: sheets)
                        }) {
                            TerminalEntryRow(entry: entry)
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel(TerminalTabs.spoken(entry, selected: false))
                        .accessibilityHint("Opens its terminal")
                    }
                }
            }
        }
    }

    private func person(_ row: FleetView.Row) -> some View {
        let waiting = row.category == .waiting
        let state: LookFace.State = waiting ? .needsYou
            : (row.category == .running ? .working : .quiet)
        let who = row.agent.nickname.isEmpty
            ? String(row.agent.sessionId.prefix(6)) : row.agent.nickname
        let card = AgentDetailView.cardLine(
            card: board.card(forSession: row.agent.sessionId),
            sessionId: row.agent.sessionId)
        let word = waiting ? "Needs you" : (row.category == .running ? "Working" : "Sleeping")
        return LookRow(symbol: "person", title: who,
                       detail: [word, card].filter { !$0.isEmpty }.joined(separator: " · "),
                       opens: { sheets.show(.agent(row.agent, row.category)) },
                       face: (Cast.character(for: row.agent), state),
                       detailInk: waiting ? Look.needsYou : Look.muted)
    }

    private func heading(_ words: String) -> some View {
        Text(words)
            .lookFont(.lead)
            .foregroundStyle(Look.text)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
    }

    // MARK: about

    @ViewBuilder
    private var about: some View {
        let rows = ProjectRules.rows(markers)
        if !rows.isEmpty {
            heading("About this project")
            LookCard {
                VStack(spacing: 0) {
                    ForEach(rows, id: \.self) { row in
                        LookRow(symbol: Self.symbol(row), title: ProjectRules.title(row),
                                detail: row == .workFolders
                                    ? ProjectRules.detail(row, .count(folders.count))
                                    : ProjectRules.detail(row, facts[row] ?? .loading),
                                opens: { pushed = row },
                                tone: facts[row] == .failed ? .warning : .good)
                    }
                }
            }
        }
    }

    private static func symbol(_ row: ProjectRow) -> String {
        switch row {
        case .changes: return "doc.text.below.ecg"
        case .plans: return "books.vertical"
        case .notes: return "note.text"
        case .results: return "chart.bar"
        case .workFolders: return "folder"
        }
    }

    @ViewBuilder
    private func destination(_ row: ProjectRow) -> some View {
        switch row {
        case .changes: ProjectGitView(client: client, root: root, name: name)
        case .plans: LibraryView(client: client, project: name, root: root)
        case .notes: KnowledgeView(client: client, root: root, name: name)
        case .results: PhoneResultsPage(client: client, root: root, name: name)
        case .workFolders: ProjectFoldersView(rows: folders, name: name)
        }
    }

    // MARK: the reads

    /// One after another: away they share one mailbox. The first rows first,
    /// and the task goes with the page.
    private func load() async {
        guard !handed else { return }
        if markers.git {
            let page = await client.fetchProjectGit(root: root)
            guard !Task.isCancelled else { return }
            facts[.changes] = page?.available == true
                ? .count(page?.filesTotal ?? 0) : .failed
        }
        if markers.plans || markers.reports {
            var total = 0
            var failed = false
            var cut = false
            if markers.plans {
                let asked = enrolled ? root : ""
                let index = await client.plansIndex(root: asked)
                failed = index?.available != true
                cut = index?.truncated == true
                total += index?.rows.filter { !asked.isEmpty || $0.project == name }.count ?? 0
            }
            if markers.reports {
                let index = await client.scoutReportsIndex()
                failed = failed || index?.available != true
                cut = cut || index?.truncated == true
                total += index?.rows.filter { $0.project == name }.count ?? 0
            }
            guard !Task.isCancelled else { return }
            facts[.plans] = failed ? .failed : (cut ? .atLeast(total) : .count(total))
        }
        if markers.notes {
            let report = await client.knowledgeReport(root: root)
            guard !Task.isCancelled else { return }
            facts[.notes] = report?.available == true
                ? .count(report?.entries.count ?? 0) : .failed
        }
        if markers.outcomes {
            let report = await client.outcomeReport(root: root)
            guard !Task.isCancelled else { return }
            if let summary = report?.summary, report?.available == true {
                facts[.results] = .count(summary.submitted)
            } else {
                facts[.results] = .failed
            }
        }
        if let page = await client.fetchWorktrees() {
            guard !Task.isCancelled else { return }
            worktrees = page.rows
        }
    }
}

/// The Board with one stage unfolded, from a page that counts its cards.
@MainActor
enum BoardStage {
    static func open(_ column: String) {
        let key = "board.rowFlips"
        let flips = BoardRowFold.decode(joined: UserDefaults.standard.string(forKey: key) ?? "")
        if BoardRowFold.folded(column, flipped: flips) {
            UserDefaults.standard.set(
                BoardRowFold.encode(joined: BoardRowFold.toggled(column, flipped: flips)),
                forKey: key)
        }
        PhoneRouter.shared.go(.board)
    }
}

/// The project's separate work folders, as the Mac words them.
struct ProjectFoldersView: View {
    let rows: [WorktreeRow]
    let name: String
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                ForEach(rows) { row in
                    LookCard {
                        VStack(alignment: .leading, spacing: 4) {
                            Text(row.title.isEmpty ? row.branch : row.title)
                                .lookFont(.strong)
                                .foregroundStyle(Look.text)
                            if !row.branch.isEmpty && row.branch != row.title {
                                Text(row.branch)
                                    .font(Theme.mono(12))
                                    .foregroundStyle(Look.muted)
                            }
                            ForEach([row.word, row.line].filter { !$0.isEmpty }, id: \.self) {
                                Text($0)
                                    .lookFont(.detail)
                                    .foregroundStyle(Look.muted)
                            }
                        }
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityElement(children: .combine)
                    }
                }
            }
            .padding(Look.Size.edge)
        }
        .background(Look.canvas)
        .lookBars(top: { LookTopBar(lead: .back { dismiss() }, title: "Work folders",
                                    detail: name) },
                  bottom: { EmptyView() })
        .toolbar(.hidden, for: .navigationBar)
    }
}
