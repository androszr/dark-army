import SwiftUI

/// The Menu's Worktrees screen: every card's side folder across the watched
/// projects, each with the Mac's own status word and line, grouped by
/// project. A finished card whose hand-check is settled can be ticked
/// (`WorktreeRows.tickable`, the card screen's MERGE rule); ticking several
/// and pressing MERGE, then confirming, lands them on main one after
/// another through the Mac's single-card merge.
///
/// The list is asked for when the screen appears, on pull and when a merge
/// on it moves (`WorktreeRows.fetchKey`) — never on a timer, the poll, the
/// background refresh or the widget. The batch is sent by `post`, never
/// banked: it moves main up to eight times, so it happens at the press or
/// not at all (`board_start_batch`'s rule).
struct WorktreesView: View {
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @ObservedObject var client: PhoneClient
    @StateObject private var arm = Arm()

    @State private var page = WorktreesPage()
    @State private var loaded = false
    @State private var loading = false
    @State private var failed = false
    @State private var ticked: Set<String> = []
    @State private var sending = false
    @State private var report = ""
    @State private var refusal = ""
    /// A read asked for while one was in flight: one more runs when it ends.
    @State private var reloadPending = false
    /// The read in flight, an unstructured task the screen owns: neither
    /// `.task(id:)` restarting nor a pull ending cancels it, so a change of
    /// `fetchKey` mid-read can never lose both reads.
    @State private var readTask: Task<Void, Never>?
    /// The finished group (merged, gone, no card) is folded by default: it
    /// holds nothing to do.
    @State private var showFinished = false
    /// The one project choice every tab reads (`PhoneProjectChoice`), `""`
    /// for ALL, resolved through `FleetProjects.resolve` on every read.
    @EnvironmentObject private var choice: PhoneProjectChoice
    /// DELETE's refusals, drawn under the row they came from.
    @State private var rowNotes: [String: String] = [:]
    @State private var removing: Set<String> = []
    /// The `>` line's words (`ListSearch`) over the rows drawn; ticks, the
    /// MERGE bar and its batch always read the whole filtered list.
    @State private var query = ""
    /// When the last read landed, for "read Ns ago" beside Refresh.
    @State private var readAt: Date?
    /// DELETE ALL's loop is running (serial, one folder at a time).
    @State private var deletingAll = false
    /// The card whose Review & merge was sent from this screen and the Mac
    /// has not yet reported running: shows the running words, blocks a re-send.
    @State private var reviewMergeSentFor: String?

    private var board: Board { client.snapshot.board }

    /// Every row the Mac listed, before the project filter.
    private var allRows: [WorktreeRow] { page.rows }

    /// The rows drawn, ticked and merged: the filter's survivors only.
    private var rows: [WorktreeRow] {
        let active = activeProject
        return allRows.filter { WorktreeRows.matches(project: $0.project, active: active) }
    }

    private func card(for row: WorktreeRow) -> BoardCard? {
        guard !row.cardId.isEmpty else { return nil }
        return client.boardCard(id: row.cardId)
    }

    private func isTickable(_ row: WorktreeRow) -> Bool {
        let live = card(for: row)
        let facts = live.map {
            WorktreeRows.CardFacts(column: $0.column, branch: $0.worktreeBranch,
                                   mergeState: $0.mergeState,
                                   manualDue: !$0.manualSteps.isEmpty,
                                   mergeOffered: $0.mergeOffered)
        }
        return WorktreeRows.tickable(rowMergeable: row.mergeable,
                                     branchTip: row.branchTip, card: facts,
                                     mergeWritable: board.mergeWritable,
                                     status: row.status)
    }

    private var entries: [WorktreeRows.Entry] {
        rows.map { WorktreeRows.Entry(id: $0.id, branchTip: $0.branchTip,
                                      mergeable: $0.mergeable) }
    }

    private var orderedTicked: [String] {
        WorktreeRows.orderedIds(ticked: ticked, listed: rows.map(\.id))
    }

    private var fetchKey: String {
        WorktreeRows.fetchKey(
            cards: board.cards.map { (id: $0.id, column: $0.column, mergeState: $0.mergeState,
                                      mergeLine: $0.mergeLine) },
            listed: allRows.map(\.cardId).filter { !$0.isEmpty })
    }

    // MARK: project filter

    /// The chips: the board's open projects, the same on every tab. A
    /// folder left behind for a project that is not on that list is drawn
    /// under ALL only.
    private var projects: [String] {
        choice.names(board: board)
    }

    /// The shared choice resolved against the board's names, on every read.
    private var activeProject: String {
        choice.active(board: board)
    }

    private var projectStrip: some View {
        PhoneProjectStrip(names: projects, active: activeProject,
                          total: allRows.count,
                          counts: WorktreeRows.counts(allRows.map(\.project)),
                          live: client.snapshot.projectChipFacts,
                          noun: (one: "worktree", many: "worktrees"),
                          addable: PhoneProjectShow.addable(board: board, choice: choice),
                          onShow: PhoneProjectShow.onShow(board: board, client: client,
                                                          choice: choice,
                                                          surface: PhoneTab.menu.rawValue),
                          surface: PhoneTab.menu.rawValue,
                          press: { choice.handle($0, on: .menu) })
    }

    private func bucket(_ row: WorktreeRow) -> WorktreeRows.Group {
        WorktreeRows.group(status: row.status, tickable: isTickable(row))
    }

    private func rows(in bucket: WorktreeRows.Group) -> [WorktreeRow] {
        ListSearch.filter(rows.filter { self.bucket($0) == bucket }, query: query) {
            [$0.title, $0.project, $0.branch, $0.folder, $0.word, $0.status]
        }
    }

    /// Nothing drawn though the Mac listed rows: the search ate them all.
    private var searchLeftNothing: Bool {
        ListSearch.isSearching(query) && !rows.isEmpty
            && WorktreeRows.Group.allCases.allSatisfy { rows(in: $0).isEmpty }
    }

    private func canRemove(_ row: WorktreeRow) -> Bool {
        WorktreeRows.removable(rowRemovable: row.removable, status: row.status,
                               writable: board.worktreeRemoveWritable)
    }

    /// The leftover folders in view (the rows drawn, search included) that
    /// DELETE would take: the same `canRemove` rule as each row's own button.
    private var leftovers: [WorktreeRow] {
        WorktreeRows.Group.allCases.flatMap { rows(in: $0) }.filter(canRemove)
    }

    /// "read Ns ago" / "reading…", the Mac column's words
    /// (`PageFreshness.words`), counted on the phone's own clock.
    static func readWords(readAt: Date?, loading: Bool, now: Date) -> String {
        if loading { return "reading…" }
        guard let readAt else { return "" }
        let seconds = max(0, Int(now.timeIntervalSince(readAt)))
        if seconds < 5 { return "read just now" }
        if seconds < 60 { return "read \(seconds)s ago" }
        let minutes = seconds / 60
        if minutes < 60 { return "read \(minutes) min ago" }
        return "read \(minutes / 60) h ago"
    }

    private var freshnessLine: some View {
        HStack(alignment: .center, spacing: 12) {
            if readAt != nil || loading {
                TimelineView(.periodic(from: .now, by: 5)) { context in
                    Text(Self.readWords(readAt: readAt, loading: loading,
                                        now: context.date))
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.faint)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 0)
            DecryptButton("Refresh") { Task { await load() } }
                .font(Theme.mono(11, weight: .medium))
                .foregroundStyle(Theme.phosphor)
                .frame(minWidth: 44, minHeight: 44)
                .contentShape(Rectangle())
                .buttonStyle(.plain)
                .disabled(loading)
                .accessibilityLabel("Read the worktrees again")
        }
    }

    /// The one sentence under the prompt that says what this screen is for
    /// right now.
    private var guide: String {
        let ready = rows(in: .ready).count
        if ready > 0 {
            return "Tick the finished cards you want on main, then press MERGE. "
                + "They land one after another; a conflict stops only that card."
        }
        if !rows(in: .attention).isEmpty {
            return "Nothing is ready to merge. A merge below stopped: "
                + "press Fix to send a helper, then merge it again."
        }
        return "Nothing is ready to merge yet. A card can merge once it is in "
            + "Done, its work is committed and its hand-check is settled."
    }

    /// What to do next with one row, in the person's words.
    private func nextStep(_ row: WorktreeRow, canTick: Bool, isTicked: Bool) -> String {
        if canTick {
            return isTicked ? "→ Ticked. Press MERGE above." : "→ Tap to tick it for the merge."
        }
        switch row.status {
        case "working":
            return "→ Finish it on the board first. It can merge once it is in Done."
        case "waiting":
            return "→ Settle what the line above says, then come back."
        case "merging", "queued":
            return "→ Nothing to do. It is on its way to main."
        case "conflict", "checks_failed", "blocked":
            if let live = card(for: row), showsFix(live) {
                return "→ Press Fix to send a helper. Once fixed, merge it again."
            }
            return "→ Open the card to see what stopped it."
        case "unreadable":
            return "→ Pull down to read again. If it stays, open the card."
        case "nothing":
            return "→ Main already has it, so there is nothing to merge."
        case "done":
            return "→ Open the card. Something must be settled first."
        default:
            return ""
        }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                PromptLine(path: "~/worktrees")
                freshnessLine
                if loading && rows.isEmpty {
                    AgentChatterView(.line, wait: .refreshing, seed: "worktrees",
                                     spoken: "Checking with the Mac")
                        .id("worktrees")
                } else if failed && rows.isEmpty {
                    failure
                } else if loaded && !page.available {
                    CommentLine(text: page.reason.isEmpty
                                ? "The Mac could not list its worktrees."
                                : page.reason)
                } else if loaded && rows.isEmpty {
                    CommentLine(text: "no worktrees yet")
                }
                if failed && !rows.isEmpty {
                    CommentLine(text: "Could not reach the Mac — this list may be out of date.")
                }
                if loaded && !rows.isEmpty {
                    Text(guide)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if !projects.isEmpty || !activeProject.isEmpty {
                    projectStrip
                        .padding(.horizontal, -12)
                }
                if !activeProject.isEmpty && rows.isEmpty && loaded {
                    CommentLine(text: WorktreeRows.filterLine(project: activeProject))
                }
                if loaded && !rows.isEmpty {
                    ListSearchLine(query: $query, label: "Search the worktrees",
                                   hint: "Narrows the worktrees to those whose card, project, branch or state contain the words")
                        .padding(.horizontal, -12)
                    if searchLeftNothing {
                        CommentLine(text: ListSearch.noMatchLine(query: query))
                    }
                }
                if showsMerge { mergeBar }
                if leftovers.count > 1 { deleteAllBar }
                pressReply
                ForEach(WorktreeRows.Group.allCases, id: \.self) { bucket in
                    bucketSection(bucket)
                }
                if page.truncated {
                    CommentLine(text: "The list is cut short; some rows are not shown.")
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(Theme.bg)
        .tint(Theme.phosphor)
        .decryptSurface("WorktreesView")
        .refreshable { await load() }
        // The Mac reports the run: the sent flag has done its work.
        .onChange(of: reviewMergeSentFor.flatMap { id in
            board.cards.first { $0.id == id }?.reviewMergeRunning
        }) { _, running in
            if running == true { reviewMergeSentFor = nil }
        }
        .task(id: fetchKey) { request() }
        .rereadWhileShowing { await load() }
        // `prune` reads one thing of the board: whether each listed row is
        // still tickable. Key on that, not on the whole card array.
        .onChange(of: rows.map { isTickable($0) }) { _, _ in prune() }
        // A choice made here or on another tab drops the ticks and disarms:
        // the batch is a different press over a different list.
        .onChange(of: choice.name) { _, _ in
            ticked = []
            arm.disarm()
        }
        .onDisappear {
            arm.disarm()
            readTask?.cancel()
            readTask = nil
            loading = false
            reloadPending = false
        }
    }

    private var failure: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("The Mac did not answer, so the list is not shown.")
                .font(Theme.mono(12))
                .foregroundStyle(Theme.amber)
                .fixedSize(horizontal: false, vertical: true)
            DecryptButton("Retry") { Task { await load() } }
                .font(Theme.mono(12, weight: .semibold))
                .foregroundStyle(Theme.phosphor)
                .frame(minWidth: 44, minHeight: 44)
                .contentShape(Rectangle())
                .buttonStyle(.plain)
                .accessibilityLabel("Retry reading the worktrees")
        }
    }

    // MARK: rows

    @ViewBuilder
    private func bucketSection(_ bucket: WorktreeRows.Group) -> some View {
        let members = rows(in: bucket)
        if !members.isEmpty {
            VStack(alignment: .leading, spacing: 8) {
                Text("\(bucket.heading) · \(members.count)")
                    .font(Theme.mono(12, weight: .semibold))
                    .foregroundStyle(bucket == .attention ? Theme.amber
                                     : bucket == .finished ? Theme.dim
                                     : Theme.phosphorBright)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                Text(bucket.blurb)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
                if bucket == .finished && !showFinished {
                    DecryptButton("SHOW \(members.count)") { showFinished = true }
                        .font(Theme.mono(11, weight: .medium))
                        .foregroundStyle(Theme.phosphor)
                        .frame(minWidth: 44, minHeight: 44, alignment: .leading)
                        .contentShape(Rectangle())
                        .buttonStyle(.plain)
                        .accessibilityLabel("Show \(members.count) finished worktrees")
                } else {
                    ForEach(members) { row in
                        rowView(row)
                    }
                }
            }
            .padding(.top, 6)
        }
    }

    /// The agent a row's card is being worked by, while the fleet has it —
    /// the Mac's Worktrees row opens the same agent.
    private func agent(for row: WorktreeRow) -> (Agent, Category)? {
        guard let live = card(for: row), !live.sessionId.isEmpty,
              let (agent, bucket) = client.snapshot.agents.row(session: live.sessionId)
        else { return nil }
        return (agent, Category(rawValue: bucket) ?? .running)
    }

    private func rowView(_ row: WorktreeRow) -> some View {
        let canTick = isTickable(row)
        let worker = canTick ? nil : agent(for: row)
        let reviewMerge = card(for: row).flatMap { showsReviewMerge($0) ? $0 : nil }
        let isTicked = ticked.contains(row.id)
        let box = canTick ? (isTicked ? "[x]" : "[ ]") : "[-]"
        let spoken = spokenRow(row, canTick: canTick, isTicked: isTicked)
        return VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .top, spacing: 8) {
                // One press, one meaning: the row only ticks. An untickable row
                // does nothing here; its agent has its own OPEN AGENT button.
                DecryptButton(action: {
                    toggle(row, canTick: canTick)
                }) {
                    HStack(alignment: .top, spacing: 8) {
                        Text(box)
                            .font(Theme.mono(13, weight: .semibold))
                            .foregroundStyle(canTick ? Theme.phosphor : Theme.faint)
                            .accessibilityHidden(true)
                        VStack(alignment: .leading, spacing: 3) {
                            Text(row.title.isEmpty ? row.folder : row.title)
                                .font(Theme.mono(12, weight: .semibold))
                                .foregroundStyle(canTick ? Theme.phosphorBright : Theme.dim)
                                .fixedSize(horizontal: false, vertical: true)
                            Text(row.word)
                                .font(Theme.mono(12, weight: .medium))
                                .foregroundStyle(statusColour(row))
                                .fixedSize(horizontal: false, vertical: true)
                            if !row.line.isEmpty {
                                Text(row.line)
                                    .font(Theme.mono(11))
                                    .foregroundStyle(Theme.dim)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                            let step = nextStep(row, canTick: canTick, isTicked: isTicked)
                            if !step.isEmpty {
                                Text(step)
                                    .font(Theme.mono(11, weight: .medium))
                                    .foregroundStyle(canTick ? Theme.phosphor : Theme.dim)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                            if !detailLine(row).isEmpty {
                                Text(detailLine(row))
                                    .font(Theme.mono(11))
                                    .foregroundStyle(Theme.faint)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .frame(minHeight: 44, alignment: .topLeading)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityElement(children: .combine)
                .accessibilityLabel(spoken)
                .accessibilityHint(canTick ? "Ticks this card for the merge" : "")
            }
            HStack(spacing: 14) {
                if let live = card(for: row) {
                    DecryptButton("OPEN CARD") { sheets.show(.card(live)) }
                        .font(Theme.mono(11, weight: .medium))
                        .foregroundStyle(Theme.phosphor)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(minHeight: 44, alignment: .leading)
                        .contentShape(Rectangle())
                        .buttonStyle(.plain)
                        .accessibilityLabel("Open the card \(live.title)")
                    if let (agent, category) = agent(for: row) {
                        DecryptButton("OPEN AGENT") { sheets.show(.agent(agent, category)) }
                            .font(Theme.mono(11, weight: .medium))
                            .foregroundStyle(Theme.phosphor)
                            .frame(minHeight: 44, alignment: .leading)
                            .contentShape(Rectangle())
                            .buttonStyle(.plain)
                            .accessibilityLabel("Open the agent working \(live.title)")
                    }
                    if showsFix(live) { fixButton(live) }
                    if let reviewMerge { reviewMergeButton(reviewMerge) }
                }
                if canRemove(row) { removeButton(row) }
            }
            if let live = card(for: row) { fixNote(live) }
            if let note = rowNotes[row.id], !note.isEmpty {
                Text(note)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.amber)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(.vertical, 4)
        // Long press: Open, Open card, Open agent and the row's own verbs.
        // Fix and Delete only *arm* here — the row's own button then reads
        // "Really…?" and the second press is the one that sends.
        .contextMenu {
            if let (agent, category) = worker {
                DecryptButton("Open") { sheets.show(.agent(agent, category)) }
            } else if canTick {
                DecryptButton(isTicked ? "Untick" : "Tick for merge") {
                    toggle(row, canTick: canTick)
                }
            }
            if let live = card(for: row) {
                DecryptButton("Open card") { sheets.show(.card(live)) }
                if showsFix(live) && client.queueMark(for: live.id) == nil {
                    DecryptButton(CardMerge.fixLabel(armed: arm.mergeFix == live.id)) {
                        pressFix(live)
                    }
                }
            }
            if canRemove(row) {
                DecryptButton(WorktreeRows.removeVerb(armed: arm.worktreeRemove == row.id),
                              role: .destructive) { pressRemove(row) }
            }
            if let live = card(for: row), showsReviewMerge(live) {
                DecryptButton(reviewMergeWords(live)) { pressReviewMerge(live) }
            }
        }
    }

    // MARK: Review & merge (the board's own route)

    /// The Mac takes the verb and says this card offers it
    /// (`BoardView.showsReviewMerge`'s rule, `CardMerge.reviewMergeOffered`).
    private func showsReviewMerge(_ live: BoardCard) -> Bool {
        board.mergeWritable
            && CardMerge.reviewMergeOffered(
                column: live.column, branch: live.worktreeBranch,
                running: live.reviewMergeRunning || live.reviewRunning,
                daemonOffers: live.reviewMergeOffered)
    }

    private func reviewMergeButton(_ live: BoardCard) -> some View {
        let armed = arm.reviewMerge == live.id
        let words = reviewMergeWords(live)
        return DecryptButton(words) { pressReviewMerge(live) }
            .font(Theme.mono(11, weight: .semibold))
            .foregroundStyle(armed ? Theme.alarm : Theme.phosphor)
            .multilineTextAlignment(.leading)
            .fixedSize(horizontal: false, vertical: true)
            .frame(minWidth: 44, minHeight: 44)
            .contentShape(Rectangle())
            .buttonStyle(.plain)
            .accessibilityLabel(armed ? "Really review and merge \(live.title) into main?"
                                      : "Review and merge \(live.title)")
    }

    /// Armed on the first press, sent on the second: it ends in a merge onto
    /// main. The Mac re-checks at the press and answers in its own words.
    private func pressReviewMerge(_ live: BoardCard) {
        if ReviewMergePress.blocksPress(sentFor: reviewMergeSentFor, cardId: live.id,
                                        running: live.reviewMergeRunning) { return }
        if arm.confirm(.reviewMerge, id: live.id) {
            rowNotes[row(of: live)] = nil
            reviewMergeSentFor = live.id
            Task { @MainActor in
                let result = await client.enqueue(
                    action: PhoneActions.boardReviewMerge,
                    fields: ["card_id": live.id], scope: live.id)
                if !result.ok {
                    rowNotes[row(of: live)] = result.detail
                    reviewMergeSentFor = nil
                }
            }
        } else {
            arm.arm(.reviewMerge, id: live.id)
        }
    }

    /// The button's words: the queued press's own mark while it waits, the
    /// running words once sent, else the armed / resting words.
    private func reviewMergeWords(_ live: BoardCard) -> String {
        let queued = client.queuedAction(for: live.id) == PhoneActions.boardReviewMerge
        return ReviewMergePress.words(
            armed: arm.reviewMerge == live.id,
            sent: ReviewMergePress.blocksPress(
                sentFor: reviewMergeSentFor, cardId: live.id,
                running: live.reviewMergeRunning),
            queueMark: queued ? client.queueMark(for: live.id) : nil)
    }

    /// The row id a card's notes are kept under (its own id: a row with a
    /// card is keyed by it).
    private func row(of live: BoardCard) -> String { live.id }

    // MARK: DELETE (a leftover folder)

    private func removeButton(_ row: WorktreeRow) -> some View {
        let armed = arm.worktreeRemove == row.id
        let words = removing.contains(row.id) ? "DELETING…"
                                              : WorktreeRows.removeVerb(armed: armed)
        return DecryptButton(words) { pressRemove(row) }
            .font(Theme.mono(11, weight: .semibold))
            .foregroundStyle(armed ? Theme.alarm : Theme.phosphor)
            .frame(minWidth: 44, minHeight: 44)
            .contentShape(Rectangle())
            .buttonStyle(.plain)
            .disabled(removing.contains(row.id))
            .accessibilityLabel(armed ? "Really delete this folder?" : "Delete this folder")
    }

    /// Armed on the first press, sent on the second, in its own slot keyed on
    /// the row. Sent by `post`, never banked: it happens at the press or not
    /// at all, and the Mac decides again as it fires.
    private func pressRemove(_ row: WorktreeRow) {
        if arm.confirm(.worktreeRemove, id: row.id) {
            Task { @MainActor in await sendRemove(row) }
        } else {
            rowNotes[row.id] = nil
            arm.arm(.worktreeRemove, id: row.id)
        }
    }

    private func sendRemove(_ row: WorktreeRow) async {
        removing.insert(row.id)
        rowNotes[row.id] = nil
        report = ""
        refusal = ""
        let result = await client.post(
            action: PhoneActions.boardWorktreeRemove,
            fields: ["card_id": row.cardId, "folder": row.folder,
                     "project": row.project],
            scope: "worktree:" + row.id)
        removing.remove(row.id)
        if result.ok {
            report = result.detail
            await load()
        } else {
            rowNotes[row.id] = result.detail
        }
    }

    /// The Mac tab's `WorktreesPane.detailLine`, byte for byte from the signature
    /// to the closing brace (`host/tests/test_phone_worktrees.py`); edit both copies together.
    static func detailLine(row: WorktreeRow, severalProjects: Bool) -> String {
        var parts: [String] = []
        if severalProjects && !row.project.isEmpty { parts.append(row.project) }
        if !row.branch.isEmpty { parts.append(row.branch) }
        if !row.branch.isEmpty && row.ahead >= 0
            && (row.ahead > 0 || row.status == "nothing") {
            parts.append(row.ahead == 1 ? "1 commit" : "\(row.ahead) commits")
        }
        if row.behind > 0 { parts.append("\(row.behind) behind main") }
        if row.uncommitted > 0 { parts.append("\(row.uncommitted) not committed") }
        if row.branch.isEmpty && !row.folder.isEmpty { parts.append(row.folder) }
        return parts.joined(separator: " · ")
    }

    private func detailLine(_ row: WorktreeRow) -> String {
        Self.detailLine(row: row, severalProjects: projects.count > 1)
    }

    private func spokenRow(_ row: WorktreeRow, canTick: Bool, isTicked: Bool) -> String {
        var words = (row.title.isEmpty ? row.folder : row.title) + ". " + row.word
        if !row.line.isEmpty { words += ". " + row.line }
        let step = nextStep(row, canTick: canTick, isTicked: isTicked)
        if !step.isEmpty { words += ". " + step.replacingOccurrences(of: "→ ", with: "") }
        let detail = detailLine(row)
        if !detail.isEmpty { words += ". " + detail }
        words += canTick ? (isTicked ? ". Ticked" : ". Not ticked")
                         : ". Cannot be ticked"
        return words
    }

    private func statusColour(_ row: WorktreeRow) -> Color {
        switch row.status {
        case "conflict", "checks_failed", "blocked", "unreadable": return Theme.amber
        case "done", "nothing": return Theme.phosphorBright
        default: return Theme.dim
        }
    }

    private func toggle(_ row: WorktreeRow, canTick: Bool) {
        guard canTick, !sending else { return }
        arm.disarm()
        refusal = ""
        if ticked.contains(row.id) {
            ticked.remove(row.id)
        } else if ticked.count < WorktreeRows.maximum {
            ticked.insert(row.id)
        }
    }

    /// Ticks follow the live snapshot: a card that stopped being mergeable
    /// loses its tick.
    private func prune() {
        let keep = ticked.filter { id in
            rows.first(where: { $0.id == id }).map { isTickable($0) } ?? false
        }
        if keep != ticked {
            ticked = keep
            arm.disarm()
        }
    }

    // MARK: Fix (the card screen's own route)

    private func showsFix(_ live: BoardCard) -> Bool {
        board.mergeWritable
            && !live.mergeFixRunning
            && CardMerge.fixOffered(mergeState: live.mergeState,
                                    daemonOffers: live.mergeOffered)
    }

    private func fixButton(_ live: BoardCard) -> some View {
        let armed = arm.mergeFix == live.id
        let mark = client.queueMark(for: live.id)
        let words = mark.map { Receipt.spoken(mark: $0) } ?? CardMerge.fixLabel(armed: armed)
        return DecryptButton(mark ?? CardMerge.fixLabel(armed: armed)) { pressFix(live) }
            .font(Theme.mono(11, weight: .semibold))
            .foregroundStyle(armed ? Theme.alarm : Theme.phosphor)
            .frame(minWidth: 44, minHeight: 44)
            .contentShape(Rectangle())
            .buttonStyle(.plain)
            .disabled(mark != nil)
            .accessibilityLabel(words)
    }

    @ViewBuilder
    private func fixNote(_ live: BoardCard) -> some View {
        if let note = client.queueNote(for: live.id) {
            Text(note.text)
                .font(Theme.mono(11))
                .foregroundStyle(note.refused ? Theme.amber : Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func pressFix(_ live: BoardCard) {
        if arm.confirm(.mergeFix, id: live.id) {
            Task {
                _ = await client.enqueue(action: PhoneActions.boardMergeFix,
                                         fields: ["card_id": live.id],
                                         scope: live.id)
            }
        } else {
            arm.arm(.mergeFix, id: live.id)
        }
    }

    // MARK: DELETE ALL (leftover folders in view)

    /// The ids the loop would take, joined: the arm's key, so a list that
    /// changed between the two presses re-arms rather than fires.
    private var deleteAllKey: String {
        "all:" + leftovers.map(\.id).joined(separator: ",")
    }

    private var deleteAllBar: some View {
        let count = leftovers.count
        let armed = arm.worktreeRemove == deleteAllKey
        let words = deletingAll ? "DELETING…"
                                : WorktreeRows.deleteAllVerb(count: count, armed: armed)
        return DecryptButton(words) { pressDeleteAll() }
            .font(Theme.mono(12, weight: .semibold))
            .foregroundStyle(armed ? Theme.alarm : Theme.phosphor)
            .multilineTextAlignment(.leading)
            .fixedSize(horizontal: false, vertical: true)
            .frame(minWidth: 44, minHeight: 44, alignment: .leading)
            .contentShape(Rectangle())
            .buttonStyle(.plain)
            .disabled(deletingAll || sending)
            .accessibilityLabel(armed ? "Really delete \(count) leftover folders?"
                                      : "Delete all \(count) leftover folders")
    }

    /// One two-press confirm, then the existing one-folder remove over each
    /// leftover row in order. No batch verb: each is its own `post`.
    private func pressDeleteAll() {
        guard !deletingAll else { return }
        if arm.confirm(.worktreeRemove, id: deleteAllKey) {
            let batch = leftovers
            Task { @MainActor in await sendDeleteAll(batch) }
        } else {
            report = ""
            refusal = ""
            arm.arm(.worktreeRemove, id: deleteAllKey)
        }
    }

    /// Serial, stopping at the first refusal and saying so in the Mac's words.
    private func sendDeleteAll(_ batch: [WorktreeRow]) async {
        deletingAll = true
        report = ""
        refusal = ""
        var deleted = 0
        var stoppedWith: String?
        for row in batch {
            removing.insert(row.id)
            rowNotes[row.id] = nil
            let result = await client.post(
                action: PhoneActions.boardWorktreeRemove,
                fields: ["card_id": row.cardId, "folder": row.folder,
                         "project": row.project],
                scope: "worktree:" + row.id)
            removing.remove(row.id)
            if result.ok {
                deleted += 1
            } else {
                rowNotes[row.id] = result.detail
                stoppedWith = result.detail
                break
            }
        }
        deletingAll = false
        let words = WorktreeRows.deleteAllReport(deleted: deleted, total: batch.count,
                                                 refusal: stoppedWith)
        if stoppedWith == nil { report = words } else { refusal = words }
        await load()
    }

    // MARK: MERGE

    private var showsMerge: Bool {
        board.mergeBatchWritable && board.mergeWritable
            && rows.contains(where: isTickable)
    }

    private var mergeBar: some View {
        let count = orderedTicked.count
        let armed = arm.mergeBatch != nil
        let tooMany = count > WorktreeRows.maximum
        let words = sending ? "MERGING…"
            : (tooMany ? WorktreeRows.tooManyLine
               : (armed ? WorktreeRows.armedVerb(count: count)
                        : count == 0 ? "MERGE · tick a card first"
                        : WorktreeRows.verb(count: count)))
        return VStack(alignment: .leading, spacing: 6) {
            DecryptButton(words) { pressMerge() }
                .font(Theme.mono(12, weight: .semibold))
                .foregroundStyle(armed ? Theme.alarm : Theme.phosphorBright)
                .frame(minWidth: 44, minHeight: 44)
                .contentShape(Rectangle())
                .buttonStyle(.plain)
                .disabled(count == 0 || tooMany || sending)
                .accessibilityLabel(words)
        }
    }

    /// The Mac's report or refusal, drawn whenever there is one — after a
    /// batch every finished card may have left the tickable set, and the
    /// button with it, but the words stay.
    @ViewBuilder
    private var pressReply: some View {
        if !refusal.isEmpty {
            Text(refusal)
                .font(Theme.mono(11))
                .foregroundStyle(.orange)
                .fixedSize(horizontal: false, vertical: true)
        } else if !report.isEmpty {
            Text(report)
                .font(Theme.mono(11))
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    /// Armed on the first press, sent on the second, keyed on the joined
    /// ordered list — a tick changed between the two disarms.
    private func pressMerge() {
        let ids = orderedTicked
        let key = ids.joined(separator: ",")
        if arm.confirm(.mergeBatch, id: key) {
            Task { @MainActor in await sendMerge(ids) }
        } else {
            refusal = ""
            report = ""
            arm.arm(.mergeBatch, id: key)
        }
    }

    /// Sent synchronously and never banked. The reply's `detail` is the
    /// Mac's report, drawn verbatim: amber with the ticks kept on a refusal,
    /// plain with the ticks cleared on success.
    private func sendMerge(_ ids: [String]) async {
        arm.disarm()
        refusal = ""
        report = ""
        sending = true
        let tips = WorktreeRows.tips(for: ids, entries: entries)
        let result = await client.post(
            action: PhoneActions.boardMergeBatch,
            fields: ["card_ids": ids.joined(separator: ","),
                     "expected_tips": tips.joined(separator: ",")],
            scope: "batch:merge")
        sending = false
        if result.ok {
            report = result.detail
            ticked = []
            await load()
        } else {
            refusal = result.detail
        }
    }

    // MARK: the read

    /// Start a read, or mark one more as wanted when one is in flight. Never
    /// cancels the running read.
    private func request() {
        if readTask != nil {
            reloadPending = true
            return
        }
        loading = true
        readTask = Task { @MainActor in
            let fetched = await client.fetchWorktrees()
            // A cancelled read (the screen went away) is neither a page nor
            // a failure.
            guard !Task.isCancelled else { return }
            readTask = nil
            loading = false
            if let fetched {
                page = fetched
                failed = false
                readAt = Date()
            } else {
                failed = true
            }
            loaded = true
            prune()
            if reloadPending {
                reloadPending = false
                request()
            }
        }
    }

    /// The pull's read: starts or joins the running one and waits for it.
    private func load() async {
        request()
        await readTask?.value
    }
}

/// The words over each group. The grouping itself is `WorktreeRows.group`,
/// the pure rule the host pins and the XCTest table runs.
private extension WorktreeRows.Group {
    var heading: String {
        switch self {
        case .ready: return "READY TO MERGE"
        case .attention: return "NEEDS A FIX"
        case .notReady: return "NOT READY YET"
        case .finished: return "ALREADY MERGED OR GONE"
        }
    }

    var blurb: String {
        switch self {
        case .ready: return "Tick the ones you want on main."
        case .attention: return "A merge stopped. Fix it, then merge again."
        case .notReady: return "Still being worked on, or waiting on something."
        case .finished: return "Nothing to merge here. Delete a folder left behind once you are sure."
        }
    }
}


/// Review & merge from a worktree row: what the button says and when a press
/// is refused, pure so the rule is tested without a screen.
enum ReviewMergePress {
    /// A press already sent for this card, not yet reported running by the
    /// Mac: the second press is refused.
    static func blocksPress(sentFor: String?, cardId: String, running: Bool) -> Bool {
        sentFor == cardId && !running
    }

    static func words(armed: Bool, sent: Bool, queueMark: String?) -> String {
        if let queueMark { return queueMark }
        return CardMerge.reviewMergeLabel(running: sent, armed: armed && !sent)
    }
}
