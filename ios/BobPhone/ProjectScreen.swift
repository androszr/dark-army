import SwiftUI

/// One project, gathered: its live sessions, its cards grouped by column, its
/// hosted terminals and its worktrees, each row opening what it names. Pushed
/// on whichever tab was in front when the chosen chip was pressed again
/// (`PhoneProjectChoice.open`); the back button returns there. Not a sheet
/// kind: `PhoneSheetKind` stays at six.
///
/// Everything is the Mac's own word, read where the other tabs read it: the
/// sessions are Fleet's rows (`FleetView.rows`, Lead Agents dropped), the
/// cards and their columns are the board's, the terminals are the Terminals
/// screen's entries, and the worktrees are the sealed `worktrees` read, asked
/// for when the screen appears and on a pull — never by the poll, the
/// background refresh or the widget.
///
/// At the foot, where the Mac says it honours it (`project_show_writable`)
/// and the project is on the board's list: **Hide from the list**, armed then
/// confirmed, with the Mac's refusal drawn under it.
struct ProjectScreen: View {
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @EnvironmentObject private var choice: PhoneProjectChoice
    @ObservedObject var client: PhoneClient
    let name: String

    @Environment(\.dismiss) private var dismiss
    @StateObject private var arm = Arm()
    @State private var worktrees: [WorktreeRow] = []
    @State private var worktreesLoaded = false
    @State private var worktreesFailed = false
    /// A pull is out: the one line that says so while the worktrees read runs.
    @State private var refreshing = false
    /// The paused projects whose Resume press is in flight, and the Mac's
    /// refusal in its own words under the line it was about.
    @State private var resumingRoots: Set<String> = []
    @State private var tripRefusals: [String: String] = [:]

    private var snapshot: Snapshot { client.snapshot }
    private var board: Board { snapshot.board }

    /// The board's listing of this project: its folder, for the hide.
    private var listed: BoardProject? {
        board.projects.first { $0.name == name }
    }

    private var sessions: [FleetView.Row] {
        FleetView.rows(snapshot: snapshot).filter {
            $0.agent.project == name
                && ($0.category == .waiting || $0.category == .running
                    || $0.category == .sleeping)
        }
    }

    private var terminals: [TerminalTabs.Entry] {
        TerminalSwitcher.entries(snapshot).filter { $0.project == name }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                if refreshing {
                    AgentChatterView(.line, wait: .refreshing, seed: "refresh",
                                     spoken: "Checking with the Mac")
                        .id("refresh")
                }
                header
                tripGroup
                sessionsGroup
                cardsGroup
                terminalsGroup
                worktreesGroup
                if board.outcomesSupported {
                    PhoneOutcomeProjects(client: client, preset: listed?.root ?? "")
                }
                hideFooter
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(Theme.bg)
        .overlay(ScanlineOverlay())
        .navigationTitle("project")
        // The one read this screen makes itself: the worktrees, on appear
        // and on a pull. The rest is the snapshot the poll already keeps.
        .tint(Theme.phosphor)
        .refreshable {
            PhoneAnalytics.shared.pulled()
            refreshing = true
            // The whole screen: the poll's picture (chips, sessions, cards,
            // settings) and the one read the screen makes itself.
            await client.refreshNow()
            await loadWorktrees()
            refreshing = false
        }
        .task { await loadWorktrees() }
        .onDisappear { arm.disarm() }
        // The project left the board's list: this screen has nothing left
        // to gather, so the way back is taken for the person.
        .onChange(of: listed == nil) { _, gone in
            if gone && wasListed { dismiss() }
        }
        .onAppear { wasListed = listed != nil }
    }

    @State private var wasListed = false

    // MARK: the header

    private var header: some View {
        let facts = snapshot.projectChipFacts
        let branch = snapshot.agents.checkoutBranch(name)
        return VStack(alignment: .leading, spacing: 4) {
            Text(name)
                .font(Theme.mono(15, weight: .semibold))
                .foregroundStyle(Theme.phosphorBright)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            if !branch.isEmpty {
                Text("branch \(branch)")
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Text(ProjectChipFacts.spoken(
                title: name, count: sessions.count, noun: (one: "agent", many: "agents"),
                waiting: facts.waiting[name, default: 0],
                working: facts.working.contains(name)))
                .font(Theme.mono(11))
                .foregroundStyle(Theme.faint)
                .fixedSize(horizontal: false, vertical: true)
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
            VStack(alignment: .leading, spacing: 6) {
                Text("AUTOMATIC STARTS PAUSED")
                    .font(Theme.mono(11, weight: .semibold))
                    .foregroundStyle(Theme.attention)
                    .accessibilityAddTraits(.isHeader)
                Text(trip.line)
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.phosphorBright)
                    .fixedSize(horizontal: false, vertical: true)
                if board.mergeTripResumeWritable {
                    let busy = resumingRoots.contains(trip.root)
                    DecryptButton(action: { resume(trip) }) {
                        Text(busy ? "Resuming…" : "Resume")
                            .font(Theme.mono(13, weight: .semibold))
                            .foregroundStyle(Theme.phosphor)
                            .frame(minHeight: 44)
                    }
                    .disabled(busy)
                    .accessibilityLabel("Resume automatic starts in \(name)")
                }
                if let refusal = tripRefusals[trip.root], !refusal.isEmpty {
                    Text(refusal)
                        .font(Theme.mono(12))
                        .foregroundStyle(Theme.attention)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityLabel("Dark Army says: \(refusal)")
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

    // MARK: sessions

    @ViewBuilder
    private var sessionsGroup: some View {
        PhoneSectionHeader(title: "SESSIONS")
        if sessions.isEmpty {
            CommentLine(text: "no live sessions here")
        }
        ForEach(sessions) { row in
            DecryptButton(action: { sheets.show(.agent(row.agent, row.category)) }) {
                PhoneProcessRow(
                    agent: row.agent, category: row.category,
                    cardLine: AgentDetailView.cardLine(
                        card: board.card(forSession: row.agent.sessionId),
                        sessionId: row.agent.sessionId),
                    estimate: board.card(forSession: row.agent.sessionId)?.runEstimate)
            }
            .buttonStyle(.plain)
        }
    }

    // MARK: cards

    @ViewBuilder
    private var cardsGroup: some View {
        PhoneSectionHeader(title: "CARDS")
        let groups = BoardRowFold.rows.map { column in
            (column: column, cards: board.projectScreenCards(in: column).filter { $0.project == name })
        }
        if groups.allSatisfy({ $0.cards.isEmpty }) {
            CommentLine(text: "no cards here")
        }
        ForEach(groups.filter { !$0.cards.isEmpty }, id: \.column) { group in
            Text(Self.columnTitle(group.column))
                .font(Theme.mono(11, weight: .semibold))
                .foregroundStyle(Theme.dim)
                .accessibilityAddTraits(.isHeader)
            ForEach(group.cards) { card in
                DecryptButton(action: { sheets.show(.card(card)) }) {
                    ProjectCardRow(card: card)
                }
                .buttonStyle(.plain)
            }
        }
    }

    private static func columnTitle(_ column: String) -> String {
        switch column {
        case "prep": return "PREP"
        case "backlog": return "BACKLOG"
        case "queue": return "QUEUE"
        case "in_progress": return "IN PROGRESS"
        case "done": return "DONE"
        default: return column.uppercased()
        }
    }

    // MARK: terminals

    @ViewBuilder
    private var terminalsGroup: some View {
        PhoneSectionHeader(title: "TERMINALS")
        if terminals.isEmpty {
            CommentLine(text: "no hosted terminals here")
        }
        ForEach(terminals) { entry in
            DecryptButton(action: {
                TerminalSwitcher.open(entry.sessionId, client: client, sheets: sheets)
            }) {
                TerminalEntryRow(entry: entry)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(TerminalTabs.spoken(entry, selected: false))
            .accessibilityHint("Opens its terminal")
        }
    }

    // MARK: worktrees

    @ViewBuilder
    private var worktreesGroup: some View {
        PhoneSectionHeader(title: "WORKTREES")
        let mine = worktrees.filter { $0.project == name }
        if worktreesFailed {
            CommentLine(text: "The Mac did not answer the worktrees read.")
            RetryButton { Task { await loadWorktrees() } }
        } else if worktreesLoaded && mine.isEmpty {
            CommentLine(text: "no worktrees here")
        }
        ForEach(mine) { row in
            VStack(alignment: .leading, spacing: 2) {
                Text(row.title.isEmpty ? row.branch : row.title)
                    .font(Theme.mono(13, weight: .medium))
                    .foregroundStyle(Theme.phosphorBright)
                    .fixedSize(horizontal: false, vertical: true)
                if !row.branch.isEmpty && row.branch != row.title {
                    Text(row.branch)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if !row.word.isEmpty {
                    Text(row.word)
                        .font(Theme.mono(11, weight: .semibold))
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if !row.line.isEmpty {
                    Text(row.line)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.faint)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(minHeight: 44, alignment: .leading)
            .accessibilityElement(children: .combine)
        }
    }

    @MainActor
    private func loadWorktrees() async {
        if let page = await client.fetchWorktrees() {
            worktrees = page.rows
            worktreesFailed = false
        } else {
            worktreesFailed = true
        }
        worktreesLoaded = true
    }

    // MARK: hide

    /// Armed then confirmed, and only where the Mac honours it and lists the
    /// project. Absent otherwise — never inert.
    @ViewBuilder
    private var hideFooter: some View {
        if board.projectShowWritable, let project = listed {
            let armed = arm.projectHide == project.root
            let pending = choice.settlingProjects[project.root] != nil
            VStack(alignment: .leading, spacing: 6) {
                Rectangle().fill(Theme.hair).frame(height: 1)
                DecryptButton(role: armed ? .destructive : nil, action: { hide(project) }) {
                    Text(pending ? "Hiding…" : (armed ? "Really hide?" : "Hide from the list"))
                        .font(Theme.mono(13))
                        .foregroundStyle(armed ? Theme.alarm : Theme.dim)
                        .frame(minHeight: 44)
                }
                .disabled(pending)
                .accessibilityLabel(armed
                    ? "Confirm hide \(name) from the list, step two of two"
                    : "Hide \(name) from the list, step one of two")
                if !choice.refusal(on: "project:\(name)").isEmpty {
                    Text(choice.refusal(on: "project:\(name)"))
                        .font(Theme.mono(12))
                        .foregroundStyle(Theme.attention)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityLabel("Dark Army says: \(choice.refusal(on: "project:\(name)"))")
                }
            }
        }
    }

    private func hide(_ project: BoardProject) {
        guard arm.confirm(.projectHide, id: project.root) else {
            arm.arm(.projectHide, id: project.root)
            return
        }
        choice.send(root: project.root, show: false, client: client,
                    surface: "project:\(name)")
    }
}

/// One card on the project screen: priority, the title in full, and the
/// merge's word where the card is Done. A row that opens the card, not the
/// Board tab's swipeable line.
struct ProjectCardRow: View {
    let card: BoardCard

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                if !card.priority.isEmpty {
                    Text("P \(card.priority)")
                        .font(Theme.mono(10, weight: .semibold))
                        .foregroundStyle(Theme.faint)
                }
                Text(card.title)
                    .font(Theme.mono(13, weight: .medium))
                    .foregroundStyle(Theme.phosphorBright)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if card.column == "done",
               let word = CardMerge.statusWord(mergeState: card.mergeState) {
                Text(word)
                    .font(Theme.mono(11, weight: .semibold))
                    .foregroundStyle(Theme.dim)
            }
        }
        .frame(minHeight: 44, alignment: .leading)
        .frame(maxWidth: .infinity, alignment: .leading)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }
}
