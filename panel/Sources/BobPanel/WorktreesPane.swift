import SwiftUI

/// What the Worktrees tab holds between its two views: the page the wide
/// pane draws, the ticks, the two armed presses and the replies. Constructed
/// once in `PanelView` (`@StateObject`), so a rail rebuild never wipes a tick
/// or a half-made press (`ReviewState`'s shape).
///
/// The read runs in an **owned** task, so neither `.task(id:)` restarting nor
/// Refresh can cancel it and lose both reads; a second request while one is in
/// flight is remembered and runs once the first lands. Nothing here polls: the
/// one repeat is the bounded follow-up while a merge on a shown row moves.
@MainActor
final class WorktreesState: ObservableObject {
    @Published var page = WorktreesPage()
    @Published var loaded = false
    @Published var loading = false
    @Published var failed = false
    /// The ticked row ids (card ids: only a row with a card can be ticked).
    @Published var ticked: Set<String> = []
    /// MERGE pressed once: the joined ordered ids it will send.
    @Published var armedKey: String?
    /// DELETE pressed once: the row id it will remove.
    @Published var removeArmed: String?
    @Published var removing: Set<String> = []
    /// DELETE's refusals, drawn under the row they came from.
    @Published var rowNotes: [String: String] = [:]
    @Published var sending = false
    /// The daemon's report of the last press, and its refusal in its own words.
    @Published var report = "" {
        didSet {
            if !report.isEmpty {
                reportSawMerging = false
                reportIsBatch = false
                batchIds = []
                batchHeld = 0
                reportMark = readsStarted
            }
        }
    }
    /// The report names a MERGE batch (set by the press after `report`), the
    /// only kind `settle` may clear; a DELETE's reply stays until replaced.
    var reportIsBatch = false
    /// The card ids the batch sent. The daemon takes a card off its queue a
    /// moment before it records it as merging, so a read in that gap shows the
    /// row mergeable with neither word: the report stays, and a read comes back.
    var batchIds: Set<String> = []
    private var batchHeld = 0
    private static let batchHeldLimit = 3
    @Published var refusal = ""

    private var readTask: Task<Void, Never>?
    private var followTask: Task<Void, Never>?
    private var reloadPending = false
    /// Whether the pane is on screen, live: written by `setShowing`, by
    /// `request` and cleared by `stop`. Every deferred read consults this, never
    /// a value captured at a press.
    private var showingNow = false
    /// A shown row read merging or queued since `report` was last set.
    private var reportSawMerging = false
    /// Reads started so far, and the count when `report` was last set: a read
    /// numbered above the mark began after the daemon had queued the batch.
    private var readsStarted = 0
    private var reportMark = 0
    /// A re-read was skipped while hidden; the next showing owes one.
    private var stalePending = false

    /// A re-read (a press's completion, the follow-up) may run only on screen.
    var rereadAllowed: Bool { showingNow }
    var followScheduled: Bool { followTask != nil }

    /// The pane's live visibility. Hiding cancels the pending follow-up.
    /// Returns whether a read is owed: one was skipped while hidden.
    @discardableResult
    func setShowing(_ now: Bool) -> Bool {
        showingNow = now
        if !now {
            followTask?.cancel()
            followTask = nil
            return false
        }
        let owed = stalePending
        stalePending = false
        return owed
    }

    /// A read after a press finished: skipped while the pane is hidden.
    func reread(client: DaemonClient, board: BoardState) {
        guard showingNow else {
            stalePending = true
            return
        }
        request(client: client, board: board, showing: true)
    }

    /// What a landed read leaves behind: an armed DELETE whose row is no longer
    /// shown, and a batch report once the merges it named have finished.
    func settle(shown: [WorktreeRow], started: Int? = nil) {
        if let armed = removeArmed {
            let row = shown.first(where: { $0.id == armed })
            if row == nil
                || !WorktreeRows.removable(rowRemovable: row!.removable,
                                           status: row!.status, writable: true) {
                removeArmed = nil
            }
        }
        guard reportIsBatch, !report.isEmpty else { return }
        if shown.contains(where: { $0.status == "merging" || $0.status == "queued" }) {
            reportSawMerging = true
        } else if reportSawMerging {
            report = ""
            reportSawMerging = false
        } else if (started ?? 0) > reportMark {
            if batchUnsettled(shown: shown), batchHeld < Self.batchHeldLimit {
                batchHeld += 1
            } else {
                report = ""
                reportSawMerging = false
            }
        }
    }

    /// A batched row still reads mergeable (and nothing merging or queued): the
    /// daemon has not yet recorded it, so the report is kept and a read wanted.
    func batchUnsettled(shown: [WorktreeRow]) -> Bool {
        guard reportIsBatch, !report.isEmpty, !batchIds.isEmpty,
              batchHeld < Self.batchHeldLimit else { return false }
        return shown.contains { batchIds.contains($0.id) && $0.mergeable }
    }

    /// Forget every armed press; a tick change, another verb arming and
    /// leaving the tab all call this.
    func disarm() {
        armedKey = nil
        removeArmed = nil
    }

    /// Keep only the ticks that are still shown and still tickable.
    func prune(rows: [WorktreeRow], tickable: (WorktreeRow) -> Bool) {
        let keep = ticked.filter { id in
            rows.first(where: { $0.id == id }).map(tickable) ?? false
        }
        if keep != ticked {
            ticked = keep
            disarm()
        }
    }

    /// Start a read, or mark one more as wanted when one is in flight. Never
    /// cancels the running read.
    func request(client: DaemonClient, board: BoardState, showing: Bool) {
        showingNow = showing
        if readTask != nil {
            reloadPending = true
            return
        }
        followTask?.cancel()
        followTask = nil
        if showing { stalePending = false }
        loading = true
        readsStarted += 1
        let started = readsStarted
        readTask = Task { @MainActor in
            let fetched = await client.worktreesPage()
            // A cancelled read (the pane went away) is neither a page nor a
            // failure.
            guard !Task.isCancelled else { return }
            readTask = nil
            loading = false
            if let fetched {
                page = fetched
                failed = false
            } else {
                failed = true
            }
            loaded = true
            let shown = WorktreesPane.shown(rows: page.rows,
                                            showsProject: board.showsProject)
            let cards = client.boardFeed.board.cards
            prune(rows: shown) { WorktreesPane.tickable(row: $0, cards: cards) }
            settle(shown: shown, started: started)
            let listed = Set(page.rows.map(\.id))
            rowNotes = rowNotes.filter { listed.contains($0.key) }
            if reloadPending {
                reloadPending = false
                request(client: client, board: board, showing: showingNow)
                return
            }
            if WorktreesPane.followUpWanted(rows: shown, showing: showingNow)
                || (showingNow && batchUnsettled(shown: shown)) {
                followTask = Task { @MainActor in
                    try? await Task.sleep(for: .seconds(WorktreesPane.followUpSeconds))
                    guard !Task.isCancelled else { return }
                    followTask = nil
                    guard showingNow else { return }
                    request(client: client, board: board, showing: true)
                }
            }
        }
    }

    /// The pane went away: stop reading and forget what was armed.
    func stop() {
        readTask?.cancel()
        readTask = nil
        followTask?.cancel()
        followTask = nil
        loading = false
        reloadPending = false
        showingNow = false
        report = ""
        reportSawMerging = false
        disarm()
    }
}

/// The Worktrees tab's wide pane: every card's side folder and branch, grouped
/// by project and narrowed by the board's own project picker, with the
/// daemon's status word on each, one MERGE for the ticked finished cards and a
/// confirmed DELETE for a folder left behind. The words are the daemon's,
/// drawn verbatim; the tick rule is `WorktreeRows`, the phone's own.
struct WorktreesPane: View {
    let client: DaemonClient
    @ObservedObject var board: BoardState
    @ObservedObject var state: WorktreesState
    @ObservedObject private var feed: BoardFeed
    let showing: Bool

    init(client: DaemonClient, board: BoardState, state: WorktreesState,
         showing: Bool) {
        self.client = client
        self.board = board
        self.state = state
        self.showing = showing
        _feed = ObservedObject(wrappedValue: client.boardFeed)
    }

    /// The seconds between a page that shows a merge moving and the next read.
    static let followUpSeconds = 3

    // MARK: pure rules

    /// The rows the board's project picker admits.
    static func shown(rows: [WorktreeRow],
                      showsProject: (String) -> Bool) -> [WorktreeRow] {
        rows.filter { showsProject($0.project) }
    }

    /// The projects the rows name, in first-seen order.
    static func projects(of rows: [WorktreeRow]) -> [String] {
        var seen: [String] = []
        for row in rows where !seen.contains(row.project) { seen.append(row.project) }
        return seen
    }

    /// A merge on a shown row is moving, and the pane is on screen: read once
    /// more shortly. `merging` and `queued` ride the snapshot only, so the
    /// board's own cards do not move until the merge lands.
    static func followUpWanted(rows: [WorktreeRow], showing: Bool) -> Bool {
        showing && rows.contains { $0.status == "merging" || $0.status == "queued" }
    }

    /// The row's detail line: project when several, branch, commits ahead,
    /// commits behind main, uncommitted files, the folder for an orphan.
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

    /// A row may be ticked where the daemon says it is mergeable **and** the
    /// tile's own MERGE rule holds over the live card.
    static func tickable(row: WorktreeRow, cards: [BoardCard]) -> Bool {
        let live = row.cardId.isEmpty ? nil : cards.first(where: { $0.id == row.cardId })
        let facts = live.map {
            WorktreeRows.CardFacts(column: $0.column, branch: $0.worktreeBranch,
                                   mergeState: $0.mergeState,
                                   manualDue: $0.needsManualCheck,
                                   mergeOffered: $0.mergeOffered)
        }
        return WorktreeRows.tickable(rowMergeable: row.mergeable,
                                     branchTip: row.branchTip, card: facts,
                                     mergeWritable: true, status: row.status)
    }

    /// The session a row's card is being worked in, when that session is in
    /// the fleet — the Agents tab can only show a row it has. `nil` for a row
    /// with no card, a card nobody has started, or a session that is gone.
    static func agentSession(row: WorktreeRow, cards: [BoardCard],
                             fleet: Set<String>) -> String? {
        guard !row.cardId.isEmpty,
              let card = cards.first(where: { $0.id == row.cardId }),
              !card.sessionId.isEmpty, fleet.contains(card.sessionId)
        else { return nil }
        return card.sessionId
    }

    static func statusColour(_ status: String) -> Color {
        switch status {
        case "conflict", "checks_failed", "blocked", "unreadable": return Theme.amber
        case "done", "nothing": return Theme.phosphorBright
        default: return Theme.dim
        }
    }

    // MARK: derived

    private var cards: [BoardCard] { feed.board.cards }

    private var shownRows: [WorktreeRow] {
        Self.shown(rows: state.page.rows, showsProject: board.showsProject)
    }

    private func isTickable(_ row: WorktreeRow) -> Bool {
        Self.tickable(row: row, cards: cards)
    }

    /// Every session id the Agents tab can show, finished and abandoned
    /// included (`PanelView.focusableRow`'s three lists).
    private var fleetSessions: Set<String> {
        let a = client.snapshot.agents
        return Set((a.running + a.waiting + a.sleeping + a.finished + a.abandoned)
            .map(\.sessionId).filter { !$0.isEmpty })
    }

    private func agentSession(_ row: WorktreeRow) -> String? {
        Self.agentSession(row: row, cards: cards, fleet: fleetSessions)
    }

    /// Show the card's agent on the Agents tab — the same request the board
    /// tile's Jump makes for a hosted terminal, without asking for the
    /// terminal: the agent's pane opens on its default tab.
    private func showAgent(_ sessionId: String) {
        requestShowSession(sessionId)
    }

    private func live(_ row: WorktreeRow) -> BoardCard? {
        row.cardId.isEmpty ? nil : cards.first(where: { $0.id == row.cardId })
    }

    private var orderedTicked: [String] {
        WorktreeRows.orderedIds(ticked: state.ticked, listed: shownRows.map(\.id))
    }

    private var entries: [WorktreeRows.Entry] {
        shownRows.map { WorktreeRows.Entry(id: $0.id, branchTip: $0.branchTip,
                                           mergeable: $0.mergeable) }
    }

    private var fetchKey: String {
        WorktreeRows.fetchKey(
            cards: cards.map { (id: $0.id, column: $0.column,
                                mergeState: $0.mergeState, mergeLine: $0.mergeLine) },
            listed: state.page.rows.map(\.cardId).filter { !$0.isEmpty })
    }

    private func request() {
        state.request(client: client, board: board, showing: showing)
    }

    private func prune() {
        state.prune(rows: shownRows) { isTickable($0) }
    }

    // MARK: body

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            PromptLine(path: "~/worktrees")
                .padding(.horizontal, 16)
                .padding(.vertical, 10)
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    content
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 16)
                .padding(.bottom, 16)
            }
        }
        .background(Theme.bg)
        .task(id: fetchKey) { request() }
        .onChange(of: feed.board.cards) { _, _ in prune() }
        .onChange(of: board.projectFilter) { _, _ in prune(); state.disarm() }
        .onChange(of: showing) { _, now in
            let owed = state.setShowing(now)
            if now, owed || Self.followUpWanted(rows: shownRows, showing: true) {
                request()
            }
        }
        .onDisappear { state.stop() }
    }

    @ViewBuilder
    private var content: some View {
        if !state.loaded {
            AgentChatterView(.line, wait: .refreshing, seed: "worktrees",
                             spoken: "Checking with Dark Army")
                .id("worktrees")
        } else if state.failed {
            failure
        } else if !state.page.available {
            note(state.page.reason.isEmpty ? WorktreesPage.unavailableLine
                                           : state.page.reason)
        } else if state.page.rows.isEmpty {
            VStack(alignment: .leading, spacing: 8) {
                reply
                note("no worktrees yet")
            }
        } else if shownRows.isEmpty {
            VStack(alignment: .leading, spacing: 8) {
                reply
                note(WorktreeRows.filterLine(project: board.singleProject ?? ""))
            }
        } else {
            list
        }
    }

    private func note(_ text: String) -> some View {
        Text(text)
            .font(Theme.mono(11))
            .foregroundStyle(Theme.dim)
            .fixedSize(horizontal: false, vertical: true)
    }

    private var failure: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Dark Army did not answer, so the list is not shown.")
                .font(Theme.mono(11))
                .foregroundStyle(Theme.amber)
            textButton("Retry", says: "Read the worktrees again") { request() }
        }
    }

    private var list: some View {
        VStack(alignment: .leading, spacing: 14) {
            if shownRows.contains(where: isTickable) { mergeBar }
            reply
            ForEach(Self.projects(of: shownRows), id: \.self) { project in
                section(project)
            }
            if state.page.truncated {
                note("The list is cut short; some rows are not shown.")
            }
        }
    }

    // MARK: MERGE

    private var mergeBar: some View {
        let count = orderedTicked.count
        let armed = state.armedKey != nil
            && state.armedKey == orderedTicked.joined(separator: ",")
        let tooMany = count > WorktreeRows.maximum
        let words = state.sending ? "MERGING…"
            : (tooMany ? WorktreeRows.tooManyLine
               : (armed ? WorktreeRows.armedVerb(count: count)
                        : count == 0 ? "MERGE · tick a card first"
                        : WorktreeRows.verb(count: count)))
        return WorktreesButton(label: words, says: words,
                               colour: armed ? Theme.alarm : Theme.phosphorBright,
                               size: 12, weight: .semibold,
                               enabled: !(count == 0 || tooMany || state.sending)) {
            pressMerge()
        }
    }

    /// The daemon's report or refusal, drawn whenever there is one: after a
    /// batch every finished card may have left the tickable set, and the
    /// button with it, but the words stay.
    @ViewBuilder
    private var reply: some View {
        if !state.refusal.isEmpty {
            Text(state.refusal)
                .font(Theme.mono(11))
                .foregroundStyle(Theme.amber)
                .fixedSize(horizontal: false, vertical: true)
        } else if !state.report.isEmpty {
            Text(state.report)
                .font(Theme.mono(11))
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func pressMerge() {
        let ids = orderedTicked
        guard !ids.isEmpty, ids.count <= WorktreeRows.maximum,
              !state.sending else { return }
        let key = ids.joined(separator: ",")
        if state.armedKey == key {
            let tips = WorktreeRows.tips(for: ids, entries: entries)
            state.armedKey = nil
            state.sending = true
            Task { @MainActor in
                let result = await client.boardMergeBatch(ids, tips: tips)
                state.sending = false
                if result.ok {
                    state.report = result.detail
                    state.reportIsBatch = true
                    state.batchIds = Set(ids)
                    state.ticked = []
                    state.reread(client: client, board: board)
                    await client.refresh()
                } else {
                    state.refusal = result.detail
                }
            }
        } else {
            board.disarm()
            state.removeArmed = nil
            state.report = ""
            state.refusal = ""
            state.armedKey = key
        }
    }

    // MARK: rows

    private func section(_ project: String) -> some View {
        let rows = shownRows.filter { $0.project == project }
        return VStack(alignment: .leading, spacing: 8) {
            Text(project.isEmpty ? "NO PROJECT" : project.uppercased())
                .font(Theme.mono(11, weight: .semibold))
                .foregroundStyle(Theme.phosphor)
                .accessibilityAddTraits(.isHeader)
            ForEach(rows) { row in
                rowView(row)
            }
        }
    }

    private func rowView(_ row: WorktreeRow) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            tickButton(row)
            actions(row)
            if let note = state.rowNotes[row.id], !note.isEmpty {
                Text(note)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.amber)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let refused = board.refusals[row.cardId], !row.cardId.isEmpty,
               !refused.isEmpty {
                Text(refused)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.amber)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(.bottom, 4)
    }

    private func detail(_ row: WorktreeRow) -> String {
        Self.detailLine(row: row,
                        severalProjects: Self.projects(of: shownRows).count > 1)
    }

    private func spoken(_ row: WorktreeRow, canTick: Bool, isTicked: Bool) -> String {
        var words = (row.title.isEmpty ? row.folder : row.title) + ". " + row.word
        if !row.line.isEmpty { words += ". " + row.line }
        let more = detail(row)
        if !more.isEmpty { words += ". " + more }
        words += canTick ? (isTicked ? ". Ticked" : ". Not ticked")
                         : ". Cannot be ticked"
        return words
    }

    private func tickButton(_ row: WorktreeRow) -> some View {
        let canTick = isTickable(row)
        let isTicked = state.ticked.contains(row.id)
        let glyph = canTick ? (isTicked ? "[x]" : "[ ]") : "[-]"
        let more = detail(row)
        // A row that cannot be ticked but whose card is being worked opens
        // that agent instead — "Work in progress" is a place to go.
        let session = canTick ? nil : agentSession(row)
        return Button {
            if let session { showAgent(session) } else { toggle(row, canTick: canTick) }
        } label: {
            HStack(alignment: .top, spacing: 8) {
                Text(glyph)
                    .font(Theme.mono(12, weight: .semibold))
                    .foregroundStyle(canTick ? Theme.phosphor : Theme.faint)
                VStack(alignment: .leading, spacing: 2) {
                    Text(row.title.isEmpty ? row.folder : row.title)
                        .font(Theme.mono(12, weight: .medium))
                        .foregroundStyle(Theme.phosphorBright)
                        .fixedSize(horizontal: false, vertical: true)
                    Text(row.word)
                        .font(Theme.mono(11, weight: .medium))
                        .foregroundStyle(Self.statusColour(row.status))
                    if !row.line.isEmpty {
                        Text(row.line)
                            .font(Theme.mono(11))
                            .foregroundStyle(Theme.dim)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if !more.isEmpty {
                        Text(more)
                            .font(Theme.mono(11))
                            .foregroundStyle(Theme.faint)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                Spacer(minLength: 0)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable(canTick || session != nil)
        .accessibilityElement(children: .combine)
        .accessibilityLabel(spoken(row, canTick: canTick, isTicked: isTicked)
                            + (session != nil ? ". Opens its agent" : ""))
    }

    private func toggle(_ row: WorktreeRow, canTick: Bool) {
        guard canTick, !state.sending else { return }
        state.disarm()
        state.refusal = ""
        if state.ticked.contains(row.id) {
            state.ticked.remove(row.id)
        } else if state.ticked.count < WorktreeRows.maximum {
            state.ticked.insert(row.id)
        }
    }

    // MARK: under the row

    private func actions(_ row: WorktreeRow) -> some View {
        HStack(spacing: 14) {
            if let card = live(row) {
                textButton("CARD · \(card.title)", says: "Open the card") {
                    board.openEditor(card, client: client)
                }
                if let session = agentSession(row) {
                    textButton("AGENT ↗", says: "Show this card's agent") {
                        showAgent(session)
                    }
                }
                if CardMerge.reviewMergeOffered(column: card.column,
                                                branch: card.worktreeBranch,
                                                running: card.reviewMergeRunning,
                                                daemonOffers: card.reviewMergeOffered) {
                    reviewMergeButton(card)
                }
                if CardMerge.fixOffered(mergeState: card.mergeState,
                                    daemonOffers: card.mergeOffered,
                                    fixRunning: card.mergeFixRunning) {
                    fixButton(card)
                }
            }
            if WorktreeRows.removable(rowRemovable: row.removable,
                                      status: row.status, writable: true) {
                deleteButton(row)
            }
        }
        .padding(.leading, 28)
    }

    private func reviewMergeButton(_ card: BoardCard) -> some View {
        let armed = board.reviewMergeArmed == card.id
        return textButton(CardMerge.reviewMergeLabel(running: false, armed: armed),
                          says: "Review and merge this card",
                          colour: armed ? Theme.alarm : Theme.phosphor) {
            if armed {
                board.disarm()
                board.refusals[card.id] = ""
                Task { @MainActor in
                    let result = await client.boardReviewMerge(card.id)
                    if !result.ok { board.refusals[card.id] = result.detail }
                    await client.refresh()
                }
            } else {
                state.disarm()
                board.armReviewMerge(card.id)
            }
        }
    }

    private func fixButton(_ card: BoardCard) -> some View {
        let armed = board.fixArmed == card.id
        return textButton(CardMerge.fixLabel(armed: armed),
                          says: "Fix the merge",
                          colour: armed ? Theme.alarm : Theme.phosphor) {
            if armed {
                board.disarm()
                board.refusals[card.id] = ""
                Task { @MainActor in
                    let result = await client.boardMergeFix(card.id)
                    if !result.ok { board.refusals[card.id] = result.detail }
                    await client.refresh()
                }
            } else {
                state.disarm()
                board.armFix(card.id)
            }
        }
    }

    private func deleteButton(_ row: WorktreeRow) -> some View {
        let armed = state.removeArmed == row.id
        let busy = state.removing.contains(row.id)
        let words = busy ? "DELETING…" : WorktreeRows.removeVerb(armed: armed)
        return textButton(words, says: words,
                          colour: armed ? Theme.alarm : Theme.faint) {
            pressDelete(row)
        }
        .disabled(busy)
    }

    private func pressDelete(_ row: WorktreeRow) {
        guard !state.removing.contains(row.id) else { return }
        if state.removeArmed == row.id {
            state.removeArmed = nil
            state.removing.insert(row.id)
            Task { @MainActor in
                let result = await client.boardWorktreeRemove(
                    cardId: row.cardId, folder: row.folder, project: row.project)
                state.removing.remove(row.id)
                if result.ok {
                    state.report = result.detail
                    state.refusal = ""
                    state.reread(client: client, board: board)
                    await client.refresh()
                } else {
                    state.rowNotes[row.id] = result.detail
                }
            }
        } else {
            board.disarm()
            state.armedKey = nil
            state.rowNotes[row.id] = nil
            state.removeArmed = row.id
        }
    }

    private func textButton(_ label: String, says: String,
                            colour: Color = Theme.faint,
                            action: @escaping () -> Void) -> some View {
        WorktreesButton(label: label, says: says, colour: colour, action: action)
    }
}

/// The tab's one button shape — a word in the monospace with one cursor
/// affordance — shared by the pane's verbs and the rail's two presses, so the
/// tab adds a single cursor-affordance site beside the tick row's own.
struct WorktreesButton: View {
    let label: String
    /// What a screen reader says, where the word alone is not enough.
    let says: String
    var colour: Color = Theme.faint
    var size: CGFloat = 11
    var weight: Font.Weight = .medium
    /// Fill the rail's width and centre the word (the rail's buttons).
    var fill = false
    var enabled = true
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Text(label)
                .font(Theme.mono(size, weight: weight))
                .foregroundStyle(colour)
                .lineLimit(1)
                .frame(maxWidth: fill ? .infinity : nil, alignment: .center)
                .padding(.horizontal, fill ? 6 : 0)
                .padding(.vertical, fill ? 6 : 0)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(!enabled)
        .clickable(enabled)
        .accessibilityLabel(says)
    }
}
